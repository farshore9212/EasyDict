"""Application entry point: tray icon, hotkeys and wiring of all features."""

from __future__ import annotations

import copy
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import fields
from typing import Any

from PySide6.QtCore import QObject, QSignalBlocker, QTimer, Signal
from PySide6.QtGui import QAction, QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from . import APP_NAME, __version__
from .capture import TextCapture
from .config import ConfigStore, Settings
from .history import HistoryRecorder, HistoryStore
from .i18n import tr
from .platform import autostart, ocr, win32
from .platform.hotkey import HotkeyManager
from .query import QueryController
from .selection_popup import SelectionPopup
from .services import service_class, service_name
from .ui.history_window import HistoryWindow
from .ui.query_window import QueryWindow
from .ui.settings_dialog import HOTKEY_LABELS, SettingsDialog
from .ui.theme import app_icon, current_palette, qt_palette, stylesheet, sync_color_scheme
from .ui.tts import Speaker
from .ui.widgets import TrayMenu

log = logging.getLogger("easydict")

PRELOAD_DELAY_MS = 1500
CONFIG_RETRY_MS, CONFIG_RETRY_MAX_MS = 2000, 60_000


def merge_edited_settings(live: Settings, before: Settings, edited: Settings) -> None:
    """Take over what the settings dialog changed (``before`` -> ``edited``), in place.

    ``live`` can change while the dialog is open: window size, collapsed cards, a tray toggle,
    the font size, or settings that could only be read now. Untouched fields keep those values."""
    for f in fields(Settings):
        old, new = getattr(before, f.name), getattr(edited, f.name)
        if f.name == "service_options":
            for sid in {*old, *new}:
                if sid not in new:
                    live.service_options.pop(sid, None)
                elif new[sid] != old.get(sid):
                    live.service_options[sid] = new[sid]
        elif f.name == "enabled_services" and set(old) == set(new):
            continue        # the dialog lists them in display order, which service_order keeps
        elif new != old:
            setattr(live, f.name, new)


class _Bridge(QObject):
    """Deliver results of background work to the GUI thread."""

    call = Signal(object, object)


class EasydictApp(QObject):
    def __init__(self, qapp: QApplication, store: ConfigStore, background: bool = False) -> None:
        super().__init__()
        self.qapp, self.store = qapp, store
        sync_color_scheme(store.settings.theme)
        self.palette = current_palette(store.settings.theme)
        self._bridge = _Bridge()
        self._bridge.call.connect(self._deliver_bg)
        self.settings_open = False
        self._settings_dialog: SettingsDialog | None = None
        self._history_demoted_window = False
        self.quitting = False
        self._cleaned_up = False
        self._applied_theme: tuple[str, int] | None = None
        self._applied_hotkeys: dict[str, str] | None = None
        self._applied_tray_hotkeys: dict[str, str] | None = None
        self._applied_autostart: bool | None = None
        self._applied_ocr_engine: str | None = None
        self._preloaded_services: set[str] = set()
        self._hotkeys_active = False
        self.hotkey_errors: dict[str, str] = {}

        self.controller = QueryController(store, self)
        self.speaker = Speaker(store.settings, self, runner=self.controller.async_runner)
        self.history = HistoryStore(store.directory / "history.db")
        self.recorder = HistoryRecorder(store, self.history, self.controller, self)
        self.history_window: HistoryWindow | None = None
        self.capture = TextCapture(self)
        self.window = self._create_window()
        self.selection_popup = SelectionPopup(self)
        self.selection_popup.watcher.pressed.connect(self.on_mouse_pressed)
        self.hotkeys = HotkeyManager(self)
        self.hotkeys.activated.connect(self.on_hotkey)

        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(f"{APP_NAME} {__version__}")
        self.tray.activated.connect(self._on_tray_activated)
        self._build_tray_menu()
        self.tray.show()

        self._color_scheme_slot: Callable[[Any], None] | None = lambda _: self.apply_theme()
        try:
            QGuiApplication.styleHints().colorSchemeChanged.connect(self._color_scheme_slot)
        except Exception:
            self._color_scheme_slot = None
        self.qapp.aboutToQuit.connect(self._cleanup)

        self.apply_settings(initial=True)
        self._config_retry_ms = CONFIG_RETRY_MS
        self._watch_settings_file()
        if not background and store.settings.show_window_on_startup:
            QTimer.singleShot(0, self, self.input_translate)
        # Imports must happen on this thread (see BaseService.preload); doing them while
        # the app is idle after launch keeps the first query from freezing the window.
        QTimer.singleShot(PRELOAD_DELAY_MS, self, self.preload_services)

    def _create_window(self) -> QueryWindow:
        window = QueryWindow(self.store, self.controller, self.speaker, self.palette)
        window.recorder = self.recorder
        window.open_settings.connect(lambda: self.open_settings())
        window.configure_service.connect(self.open_service_settings)
        window.open_history.connect(self.open_history)
        window.request_snip.connect(lambda: self.capture.snip_translate())
        window.font_size_step.connect(self.step_font_size)
        return window

    def _watch_settings_file(self) -> None:
        """Tell the user what could not be read at startup, and keep trying to read the file."""
        store = self.store
        if store.undecryptable:
            names = tr("、").join(dict.fromkeys(service_name(sid, store.settings) for sid, _ in store.undecryptable))
            QTimer.singleShot(1500, self, lambda: self.notify(
                tr("无法解密已保存的密钥（配置来自其他电脑或 Windows 用户？），请在设置中重新填写：{names}").format(names=names)))
        store.on_recovered = self._on_settings_recovered
        if store.unreadable:
            QTimer.singleShot(self._config_retry_ms, self, self._retry_config)
            QTimer.singleShot(1500, self, self._notify_unreadable_config)
        elif store.restored_from_backup:
            QTimer.singleShot(1500, self, lambda: self.notify(
                tr("设置文件已损坏，已恢复为最近一次正常启动时的设置。")))

    def _notify_unreadable_config(self) -> None:
        if self.store.unreadable:       # not when it could be read in the meantime
            self.notify(tr("暂时无法读取设置文件，正在使用默认设置。可以读取后会自动恢复，期间不会改动原文件。"))

    def _retry_config(self) -> None:
        if self.quitting or not self.store.unreadable or self.store.recover():
            return
        self._config_retry_ms = min(self._config_retry_ms * 2, CONFIG_RETRY_MAX_MS)
        QTimer.singleShot(self._config_retry_ms, self, self._retry_config)

    def _on_settings_recovered(self) -> None:
        # Deferred: recover() also runs inside save(), e.g. from the window's hideEvent. The
        # settings dialog applies everything itself when it closes.
        def apply() -> None:
            if not self.quitting and not self.settings_open:
                self.apply_settings()
        QTimer.singleShot(0, self, apply)

    def preload_services(self) -> None:
        if self.quitting:
            return
        s = self.store.settings
        for sid in s.ordered_enabled_services():
            if sid in self._preloaded_services:
                continue
            cls = service_class(sid)
            if cls is not None:
                cls.preload()
            self._preloaded_services.add(sid)
        if s.ocr_engine != self._applied_ocr_engine:
            ocr.preload(s.ocr_engine)
            self._applied_ocr_engine = s.ocr_engine

    # -------------------------------------------------------------- helpers
    def _deliver_bg(self, cb: Callable[[Any], None], value: Any) -> None:
        if not self.quitting:
            cb(value)

    def run_bg(self, fn: Callable[[], Any], done: Callable[[Any], None]) -> None:
        def work() -> None:
            try:
                value = fn()
            except Exception as e:  # delivered to the callback
                log.exception("background task failed")
                value = e
            if not self.quitting:
                try:
                    self._bridge.call.emit(done, value)
                except RuntimeError:  # Qt C++ bridge already destroyed during teardown
                    pass
        threading.Thread(target=work, daemon=True).start()

    def notify(self, message: str, title: str = APP_NAME) -> None:
        if not self.quitting and self.tray.isVisible():
            self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 3000)

    def _hk(self, key: str) -> str:
        return str(getattr(self.store.settings.hotkeys, key, ""))

    def _hotkey_bindings(self) -> dict[str, str]:
        hk = self.store.settings.hotkeys
        return {f.name: getattr(hk, f.name) for f in fields(hk)}

    def _build_tray_menu(self) -> None:
        menu = TrayMenu(self.palette)
        entries = [
            (tr("输入翻译"), "input_translate", "translate", self.input_translate),
            (tr("截图翻译"), "snip_translate", "camera", lambda: self.capture.snip_translate()),
            (tr("静默截图 OCR"), "silent_ocr", "camera", lambda: self.capture.snip_translate(silent=True)),
            (tr("翻译剪贴板"), "clipboard_translate", "clipboard", self.capture.clipboard_translate),
        ]
        for label, key, ic_name, slot in entries:
            act = menu.add_shortcut_action(label, self._hk(key), ic_name)
            act.triggered.connect(slot)
        history = menu.add_shortcut_action(tr("查询历史…"), "", "history")
        history.triggered.connect(self.open_history)
        menu.addSeparator()
        self.mouse_action = QAction(tr("鼠标划词查询"), menu, checkable=True)
        self.mouse_action.setChecked(self.store.settings.mouse_select_translate)
        self.mouse_action.toggled.connect(self._toggle_mouse_select)
        menu.addAction(self.mouse_action)
        settings = menu.add_shortcut_action(tr("设置…"), "", "settings")
        settings.triggered.connect(lambda: self.open_settings())
        menu.addSeparator()
        quit_action = menu.add_shortcut_action(tr("退出"), "", "close")
        quit_action.triggered.connect(self.quit)
        old = self.tray.contextMenu()
        self.tray.setContextMenu(menu)
        self._menu = menu
        self._applied_tray_hotkeys = self._hotkey_bindings()
        if old is not None:
            old.deleteLater()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        # Windows sends Trigger for the first click and DoubleClick for the second: only the
        # first toggles, and showing grants a grace period so the second click doesn't hide.
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            was_visible = self.window.isVisible()
            self.toggle_window()
            if not was_visible and self.window.isVisible():
                interval = QApplication.doubleClickInterval() / 1000
                self.window.no_auto_hide_until = time.monotonic() + interval + 0.3

    def _toggle_mouse_select(self, on: bool) -> None:
        self.store.settings.mouse_select_translate = on
        if self._settings_dialog is not None:   # keep the open dialog in step
            self._settings_dialog.general.checks["mouse_select_translate"].setChecked(on)
        self.store.save()
        self.apply_settings()

    # ------------------------------------------------------------- settings
    def apply_theme(self, force: bool = False) -> None:
        s = self.store.settings
        sync_color_scheme(s.theme)      # first: "system" reads the scheme back from Qt
        palette = current_palette(s.theme)
        key = (palette.name, s.font_size)
        if not force and key == self._applied_theme:
            self.window.refresh_height()
            return
        recolor = force or self.palette.name != palette.name
        self._applied_theme = key
        self.palette = palette
        if recolor:
            self.qapp.setPalette(qt_palette(palette))
        self.qapp.setStyleSheet(stylesheet(self.palette, s.font_size))
        if recolor:         # renders every result again; another font size only needs a new layout
            self.window.apply_palette(self.palette)
            self.selection_popup.button.set_palette(self.palette)
            if self.history_window is not None:
                self.history_window.apply_palette(self.palette)
            self._build_tray_menu()
        self.window.refresh_height()

    def apply_settings(self, initial: bool = False) -> None:
        s = self.store.settings
        self.apply_theme(force=initial)
        bindings = self._hotkey_bindings()
        # not while the settings dialog is open: it needs the key presses to record shortcuts
        if self._settings_dialog is None and (
                initial or not self._hotkeys_active or bindings != self._applied_hotkeys):
            self._register_hotkeys()
        self.selection_popup.apply_settings()
        self.window.refresh_hotkeys()
        with QSignalBlocker(self.mouse_action):
            self.mouse_action.setChecked(s.mouse_select_translate)
        if not initial:
            if bindings != self._applied_tray_hotkeys:
                self._build_tray_menu()
            QTimer.singleShot(0, self, self.preload_services)  # newly enabled services
        # Unreadable settings are defaults: launch_at_login=False there must not remove the entry.
        if not self.store.unreadable and (initial or s.launch_at_login != self._applied_autostart):
            autostart.sync(s.launch_at_login)
            self._applied_autostart = s.launch_at_login

    def step_font_size(self, delta: int) -> None:
        s = self.store.settings
        size = min(22, max(11, s.font_size + delta))
        if size != s.font_size:
            s.font_size = size
            self.store.save()
            self.apply_theme()

    def _register_hotkeys(self) -> None:
        bindings = self._hotkey_bindings()
        self._applied_hotkeys = bindings
        self._hotkeys_active = True
        self.hotkey_errors = self.hotkeys.set_bindings(bindings)
        if self.hotkey_errors and self.hotkeys.supported:
            msgs = [tr("{label}：{error}").format(label=tr(HOTKEY_LABELS.get(k, k)), error=v)
                    for k, v in self.hotkey_errors.items()]
            self.notify(tr("部分快捷键注册失败：\n") + "\n".join(msgs))

    def open_service_settings(self, service_id: str) -> None:
        """From a result card: straight to the service that needs an API key, for example."""
        self.open_settings(lambda dlg: dlg.show_service(service_id))

    def open_settings(self, prepare: Callable[[SettingsDialog], None] | None = None) -> None:
        if self.settings_open:
            if self._settings_dialog is not None:   # may be buried under other windows
                if prepare is not None:
                    prepare(self._settings_dialog)
                self._settings_dialog.raise_()
                self._settings_dialog.activateWindow()
            return
        self.settings_open = True
        self.window.suppress_auto_hide = True
        # Registered hotkeys are swallowed system-wide, so the shortcut editors could
        # not record them (e.g. to move a combination to another action).
        self.hotkeys.stop()
        self._hotkeys_active = False
        demoted = self.window.isVisible()
        if demoted:
            win32.set_topmost(int(self.window.winId()), False)
        accepted = False
        dlg: SettingsDialog | None = None
        try:
            before = copy.deepcopy(self.store.settings)
            dlg = SettingsDialog(self.store.settings, self.hotkey_errors, async_runner=self.controller.async_runner)
            dlg.setWindowIcon(app_icon())
            self._settings_dialog = dlg
            if prepare is not None:
                prepare(dlg)
            accepted = bool(dlg.exec())
            self._settings_dialog = None
            if accepted:
                self._take_over_settings(before, dlg)
        finally:
            self.settings_open = False
            self._settings_dialog = None
            if dlg is not None:
                # Its signal connections keep a closed dialog alive: ~190 widgets each time, all
                # of them re-polished on every theme or font size change.
                dlg.deleteLater()
            self.window.suppress_auto_hide = False
            if demoted and self.window.isVisible():
                win32.set_topmost(int(self.window.winId()), True)
            if not accepted:
                self.apply_settings()       # hotkeys again, and whatever changed in the meantime

    def _take_over_settings(self, before: Settings, dlg: SettingsDialog) -> None:
        """Save and apply what was changed in the dialog."""
        settings, removed = self.store.settings, dlg.services.removed_services
        old = settings.to_dict()
        merge_edited_settings(settings, before, dlg.result_settings())
        if removed:
            settings.collapsed_services = [x for x in settings.collapsed_services if x not in removed]
        if not self.store.save():
            self.notify(tr("设置未能保存到文件，重新启动后会丢失：{path}").format(path=self.store.path))
        self.apply_settings()
        if old.get("ui_language") != settings.ui_language:
            self.notify(tr("界面语言将在重新启动 Easydict 后生效。"))
        if self._query_settings_changed(old, settings.to_dict()):
            self.controller.clear_cache()
            if self.window.isVisible():
                self.window.requery()

    def open_history(self) -> None:
        if self.history_window is None:
            win = HistoryWindow(self.history, palette=self.palette)
            win.setWindowIcon(app_icon())
            win.requery_entry.connect(self._show_for_history)
            win.changed.connect(self.window.refresh_favorite)
            win.closed.connect(self._restore_topmost_after_history)
            self.recorder.changed.connect(win.refresh_if_visible)
            self.history_window = win
        self.selection_popup.hide()
        if self.window.isVisible():
            if not self.window.pinned and self.store.settings.hide_on_deactivate:
                self.window.hide()
            else:
                win32.set_topmost(int(self.window.winId()), False)
                self._history_demoted_window = True
        win = self.history_window
        win.show()
        win.raise_()
        win.activateWindow()

    def _restore_topmost_after_history(self) -> None:
        if self._history_demoted_window and not self.settings_open and not self.quitting:
            self._history_demoted_window = False
            if self.window.isVisible():
                win32.set_topmost(int(self.window.winId()), True)

    def _show_for_history(self, text: str, target: str = "") -> None:
        self.window.languages.end_override()
        if target:
            self.window.languages.override_target(text, target)
        self.window.show_at(None)
        self._restore_topmost_after_history()
        self.window.query(text)

    @staticmethod
    def _query_settings_changed(old: dict[str, Any], new: dict[str, Any]) -> bool:
        keys = ("first_language", "second_language", "service_order", "enabled_services", "service_options",
                "proxy", "timeout")
        return any(old.get(k) != new.get(k) for k in keys)

    # -------------------------------------------------------------- actions
    def on_hotkey(self, action: str) -> None:
        log.debug("hotkey %s", action)
        {
            "input_translate": self.input_translate,
            "select_translate": self.capture.select_translate,
            "snip_translate": self.capture.snip_translate,
            "silent_ocr": lambda: self.capture.snip_translate(silent=True),
            "show_window": self.toggle_window,
            "clipboard_translate": self.capture.clipboard_translate,
        }.get(action, lambda: None)()

    def input_translate(self) -> None:
        if self.quitting:
            return
        self.selection_popup.hide()
        self.window.languages.end_override()
        if self.store.settings.clear_input_on_show:
            self.window.clear()
        self.window.show_at(None)
        self._restore_topmost_after_history()
        self.window.focus_input()

    def toggle_window(self) -> None:
        if time.monotonic() - self.window.auto_hidden_at < 0.6:
            # The press that led here (on the tray icon) already made the window lose focus
            # and auto-hide; showing it again would turn "click to hide" into a flicker.
            return
        # Clicking the tray icon deactivates the window first, so "just deactivated"
        # counts as active here (needed when the mouse hook is off).
        recently_active = time.monotonic() - self.window.deactivated_at < 0.5
        if self.window.isVisible() and (self.window.isActiveWindow() or recently_active):
            self.window.hide()
        else:
            self.window.show_at(None)
            self._restore_topmost_after_history()
            self.window.focus_input()

    def show_for_text(self, text: str, query: bool = True) -> None:
        self.selection_popup.hide()
        self.window.languages.end_override()
        if self.store.settings.window_follows_cursor and not self.window.pinned:
            self.window.show_near_cursor()
        else:
            self.window.show_at(None)
        self._restore_topmost_after_history()
        if query:
            self.window.query(text)
        else:
            self.window.set_text(text)
            self.window.focus_input(select_all=False)

    def on_mouse_pressed(self, _x: int, _y: int) -> None:
        pos = QCursor.pos()
        self.selection_popup.on_pressed(pos)
        w = self.window
        # While the window is active, losing activation is what hides it (changeEvent): a click
        # that does not take the focus away -- an IME candidate list, the on-screen keyboard --
        # must not. This hook path only covers a window that was shown without becoming active.
        if w.isActiveWindow():
            return
        # Clicks on our own windows (combo-box lists, menus, dialogs) are not "outside".
        ours = (QApplication.widgetAt(pos) is not None or QApplication.activePopupWidget() is not None
                or self.tray.geometry().contains(pos))  # tray clicks are handled by _on_tray_activated
        if (w.isVisible() and not ours and not w.frameGeometry().contains(pos) and not self.settings_open
                and not self.capture.busy):
            w.maybe_auto_hide()

    # ----------------------------------------------------------- lifecycle
    def handle_message(self, message: str) -> None:
        log.info("message from another instance: %s", message.split(":", 1)[0])
        if message.startswith("query:"):
            text = message[6:]
            self.selection_popup.hide()
            self.window.show_at(None)
            self._restore_topmost_after_history()
            self.window.query(text)
        elif message == "ocr":
            self.capture.snip_translate()
        elif message == "quit":
            self.quit()
        elif message == "noop":
            pass
        else:
            self.input_translate()

    def _cleanup(self) -> None:
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self.quitting = True
        try:
            self.qapp.aboutToQuit.disconnect(self._cleanup)
        except (RuntimeError, TypeError):
            pass
        if self._color_scheme_slot is not None:
            try:
                QGuiApplication.styleHints().colorSchemeChanged.disconnect(self._color_scheme_slot)
            except (RuntimeError, TypeError):
                pass
            self._color_scheme_slot = None
        self.selection_popup.hide()
        self.capture.close()
        self.speaker.close()
        self.window.save_size()  # hideEvent does this too, but a visible (pinned) window never gets one
        self.hotkeys.stop()
        self._hotkeys_active = False
        self.selection_popup.watcher.stop()
        self.controller.shutdown()
        ocr.unload_rapidocr()
        if self.history_window is not None:
            self.history_window.close()
        self.history.close()
        self.tray.hide()

    def quit(self) -> None:
        self._cleanup()
        self.qapp.quit()
