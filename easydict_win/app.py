"""Application entry point: tray icon, hotkeys and wiring of all features."""

from __future__ import annotations

import argparse
import copy
import faulthandler
import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import fields
from logging.handlers import RotatingFileHandler
from typing import Any, TextIO

from PySide6.QtCore import (
    QLibraryInfo,
    QLocale,
    QLockFile,
    QObject,
    Qt,
    QTimer,
    QTranslator,
    Signal,
)
from PySide6.QtGui import QAction, QCursor, QGuiApplication, QImage
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import APP_NAME, __version__, i18n
from .config import ConfigStore, Settings, config_dir
from .history import HistoryRecorder, HistoryStore
from .i18n import tr
from .platform import autostart, ocr, selection, win32
from .platform.hotkey import HotkeyManager
from .platform.mouse_hook import MouseSelectionWatcher
from .query import QueryController
from .services import service_class, service_name
from .single_instance import (
    accept_messages as _accept_messages,
)
from .single_instance import (
    read_message as _read_message,  # noqa: F401
)
from .single_instance import (
    send_to_running_instance as send_to_running_instance,
)
from .single_instance import (
    server_name as _server_name,
)
from .ui.history_window import HistoryWindow
from .ui.popup_button import PopupButton
from .ui.query_window import QueryWindow
from .ui.screenshot import ScreenshotSession
from .ui.settings_dialog import HOTKEY_LABELS, SettingsDialog
from .ui.theme import app_icon, current_palette, qt_palette, stylesheet, sync_color_scheme
from .ui.tts import Speaker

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


OCR_MAX_DIMENSION = 8000    # Windows OCR rejects images larger than 10000 px on a side
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff")


def image_to_png(img: QImage, max_dim: int = OCR_MAX_DIMENSION) -> bytes:
    """Flatten alpha, upscale small captures, clamp max_dim, and encode as PNG bytes."""
    return ocr.qimage_to_png(img, max_dim=max_dim)


class EasydictApp(QObject):
    def __init__(self, qapp: QApplication, store: ConfigStore, background: bool = False) -> None:
        super().__init__()
        self.qapp, self.store = qapp, store
        sync_color_scheme(store.settings.theme)
        self.palette = current_palette(store.settings.theme)
        self._bridge = _Bridge()
        self._bridge.call.connect(self._deliver_bg)
        self._capturing = False
        self._snip: ScreenshotSession | None = None
        self._settings_open = False
        self._settings_dialog: SettingsDialog | None = None
        self._history_demoted_window = False
        self._restore_after_ocr = False     # the window was hidden for a screenshot
        self._quitting = False
        self._cleaned_up = False
        self._ocr_seq = 0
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
        self.window = QueryWindow(store, self.controller, self.speaker, self.palette)
        self.window.open_settings.connect(lambda: self.open_settings())
        self.window.configure_service.connect(self.open_service_settings)
        self.history = HistoryStore(store.directory / "history.db")
        self.recorder = HistoryRecorder(store, self.history, self.controller, self)
        self.window.recorder = self.recorder
        self.window.open_history.connect(self.open_history)
        self.history_window: HistoryWindow | None = None
        self.window.request_snip.connect(lambda: self.snip_translate(False))
        self.window.font_size_step.connect(self.step_font_size)
        self.popup = PopupButton(self.palette)
        self.popup.triggered.connect(lambda: self.select_translate(from_popup=True))
        # a short delay lets the selection settle; cancellable, see _hide_popup
        self._popup_timer = QTimer(self)
        self._popup_timer.setSingleShot(True)
        self._popup_timer.setInterval(60)
        self._popup_timer.timeout.connect(self._show_popup)

        self.hotkeys = HotkeyManager(self)
        self.hotkeys.activated.connect(self.on_hotkey)
        self.watcher = MouseSelectionWatcher(self)
        self.watcher.gesture.connect(self.on_gesture)
        self.watcher.pressed.connect(self.on_mouse_pressed)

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
        if store.undecryptable:
            names = tr("、").join(dict.fromkeys(service_name(sid, store.settings) for sid, _ in store.undecryptable))
            QTimer.singleShot(1500, self, lambda: self.notify(
                tr("无法解密已保存的密钥（配置来自其他电脑或 Windows 用户？），请在设置中重新填写：{names}").format(names=names)))
        store.on_recovered = self._on_settings_recovered
        self._config_retry_ms = CONFIG_RETRY_MS
        if store.unreadable:
            QTimer.singleShot(self._config_retry_ms, self, self._retry_config)
            QTimer.singleShot(1500, self, self._notify_unreadable_config)
        elif store.restored_from_backup:
            QTimer.singleShot(1500, self, lambda: self.notify(
                tr("设置文件已损坏，已恢复为最近一次正常启动时的设置。")))
        if not background and store.settings.show_window_on_startup:
            QTimer.singleShot(0, self, self.input_translate)
        # Imports must happen on this thread (see BaseService.preload); doing them while
        # the app is idle after launch keeps the first query from freezing the window.
        QTimer.singleShot(PRELOAD_DELAY_MS, self, self.preload_services)

    def _notify_unreadable_config(self) -> None:
        if self.store.unreadable:       # not when it could be read in the meantime
            self.notify(tr("暂时无法读取设置文件，正在使用默认设置。可以读取后会自动恢复，期间不会改动原文件。"))

    def _retry_config(self) -> None:
        if self._quitting or not self.store.unreadable or self.store.recover():
            return
        self._config_retry_ms = min(self._config_retry_ms * 2, CONFIG_RETRY_MAX_MS)
        QTimer.singleShot(self._config_retry_ms, self, self._retry_config)

    def _on_settings_recovered(self) -> None:
        # Deferred: recover() also runs inside save(), e.g. from the window's hideEvent. The
        # settings dialog applies everything itself when it closes.
        def apply() -> None:
            if not self._quitting and not self._settings_open:
                self.apply_settings()
        QTimer.singleShot(0, self, apply)

    def preload_services(self) -> None:
        if self._quitting:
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
        if not self._quitting:
            cb(value)

    def run_bg(self, fn: Callable[[], Any], done: Callable[[Any], None]) -> None:
        def work():
            try:
                value = fn()
            except Exception as e:  # delivered to the callback
                log.exception("background task failed")
                value = e
            if not self._quitting:
                try:
                    self._bridge.call.emit(done, value)
                except RuntimeError:  # Qt C++ bridge already destroyed during teardown
                    pass
        threading.Thread(target=work, daemon=True).start()

    def notify(self, message: str, title: str = APP_NAME) -> None:
        if not self._quitting and self.tray.isVisible():
            self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 3000)

    def _hk(self, key: str) -> str:
        seq = getattr(self.store.settings.hotkeys, key, "")
        return f"\t{seq}" if seq else ""

    def _hotkey_bindings(self) -> dict[str, str]:
        hk = self.store.settings.hotkeys
        return {f.name: getattr(hk, f.name) for f in fields(hk)}

    def _build_tray_menu(self) -> None:
        menu = QMenu()
        entries = [
            (tr("输入翻译"), "input_translate", self.input_translate),
            (tr("截图翻译"), "snip_translate", lambda: self.snip_translate(False)),
            (tr("静默截图 OCR"), "silent_ocr", lambda: self.snip_translate(True)),
            (tr("翻译剪贴板"), "clipboard_translate", self.clipboard_translate),
        ]
        for label, key, slot in entries:
            act = QAction(label + self._hk(key), menu)
            act.triggered.connect(slot)
            menu.addAction(act)
        history = QAction(tr("查询历史…"), menu)
        history.triggered.connect(self.open_history)
        menu.addAction(history)
        menu.addSeparator()
        self.mouse_action = QAction(tr("鼠标划词查询"), menu, checkable=True)
        self.mouse_action.setChecked(self.store.settings.mouse_select_translate)
        self.mouse_action.toggled.connect(self._toggle_mouse_select)
        menu.addAction(self.mouse_action)
        settings = QAction(tr("设置…"), menu)
        settings.triggered.connect(lambda: self.open_settings())
        menu.addAction(settings)
        menu.addSeparator()
        quit_action = QAction(tr("退出"), menu)
        quit_action.triggered.connect(self.quit)
        menu.addAction(quit_action)
        old = self.tray.contextMenu()
        self.tray.setContextMenu(menu)
        self._menu = menu
        self._applied_tray_hotkeys = self._hotkey_bindings()
        if old is not None:
            old.deleteLater()

    def _on_tray_activated(self, reason) -> None:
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
        self._applied_theme = key
        self.palette = palette
        self.qapp.setPalette(qt_palette(palette))
        self.qapp.setStyleSheet(stylesheet(self.palette, s.font_size))
        self.window.apply_palette(self.palette)
        self.window.refresh_height()
        self.popup.set_palette(self.palette)

    def apply_settings(self, initial: bool = False) -> None:
        s = self.store.settings
        self.apply_theme(force=initial)
        bindings = self._hotkey_bindings()
        # not while the settings dialog is open: it needs the key presses to record shortcuts
        if self._settings_dialog is None and (
                initial or not self._hotkeys_active or bindings != self._applied_hotkeys):
            self._register_hotkeys()
        if s.mouse_select_translate:
            self.watcher.start()
        else:
            self.watcher.stop()
            self._hide_popup()
        self.popup.hover_mode = s.popup_query_on_hover
        self.window.refresh_hotkeys()
        if hasattr(self, "mouse_action"):
            self.mouse_action.blockSignals(True)
            self.mouse_action.setChecked(s.mouse_select_translate)
            self.mouse_action.blockSignals(False)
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
        if self._settings_open:
            if self._settings_dialog is not None:   # may be buried under other windows
                if prepare is not None:
                    prepare(self._settings_dialog)
                self._settings_dialog.raise_()
                self._settings_dialog.activateWindow()
            return
        self._settings_open = True
        self.window.suppress_auto_hide = True
        # Registered hotkeys are swallowed system-wide, so the shortcut editors could
        # not record them (e.g. to move a combination to another action).
        self.hotkeys.stop()
        self._hotkeys_active = False
        demoted = False
        if self.window.isVisible():
            win32.set_topmost(int(self.window.winId()), False)
            demoted = True
        accepted = False
        dlg: SettingsDialog | None = None
        try:
            before = copy.deepcopy(self.store.settings)
            dlg = SettingsDialog(self.store.settings, self.hotkey_errors, async_runner=self.controller.async_runner)
            dlg.setWindowIcon(app_icon())
            self._settings_dialog = dlg
            if prepare is not None:
                prepare(dlg)
            result = dlg.exec()
            self._settings_dialog = None
            if result:
                accepted = True
                old = self.store.settings.to_dict()
                merge_edited_settings(self.store.settings, before, dlg.result_settings())
                if dlg.services.removed_services:
                    self.store.settings.collapsed_services = [
                        x for x in self.store.settings.collapsed_services if x not in dlg.services.removed_services
                    ]
                if not self.store.save():
                    self.notify(tr("设置未能保存到文件，重新启动后会丢失：{path}").format(path=self.store.path))
                self.apply_settings()
                if old.get("ui_language") != self.store.settings.ui_language:
                    self.notify(tr("界面语言将在重新启动 Easydict 后生效。"))
                if self._query_settings_changed(old, self.store.settings.to_dict()):
                    self.controller.clear_cache()
                    if self.window.isVisible():
                        self.window.requery()
        finally:
            self._settings_open = False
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

    def open_history(self) -> None:
        if self.history_window is None:
            win = HistoryWindow(self.history)
            win.setWindowIcon(app_icon())
            win.requery_entry.connect(self._show_for_history)
            win.changed.connect(self.window.refresh_favorite)
            win.closed.connect(self._restore_topmost_after_history)
            self.recorder.changed.connect(win.refresh_if_visible)
            self.history_window = win
        self._hide_popup()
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
        if self._history_demoted_window and not self._settings_open and not self._quitting:
            self._history_demoted_window = False
            if self.window.isVisible():
                win32.set_topmost(int(self.window.winId()), True)

    def _show_for_history(self, text: str, target: str = "") -> None:
        self.window.end_language_override()
        if target:
            self.window.override_target(text, target)
        self.window.show_at(None)
        self._restore_topmost_after_history()
        self.window.query(text)

    @staticmethod
    def _query_settings_changed(old: dict, new: dict) -> bool:
        keys = ("first_language", "second_language", "service_order", "enabled_services", "service_options",
                "proxy", "timeout")
        return any(old.get(k) != new.get(k) for k in keys)

    # -------------------------------------------------------------- actions
    def on_hotkey(self, action: str) -> None:
        log.debug("hotkey %s", action)
        {
            "input_translate": self.input_translate,
            "select_translate": self.select_translate,
            "snip_translate": lambda: self.snip_translate(False),
            "silent_ocr": lambda: self.snip_translate(True),
            "show_window": self.toggle_window,
            "clipboard_translate": self.clipboard_translate,
        }.get(action, lambda: None)()

    def input_translate(self) -> None:
        if self._quitting:
            return
        self._hide_popup()
        self.window.end_language_override()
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

    def _show_for_text(self, text: str, query: bool = True) -> None:
        self._hide_popup()
        self.window.end_language_override()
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

    def clipboard_translate(self) -> None:
        """Translate the clipboard: text as is, an image (bitmap or a copied image file) via OCR."""
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData()
        urls = mime.urls() if mime is not None and mime.hasUrls() else []
        text = clipboard.text().strip()
        image = clipboard.image() if mime is not None and mime.hasImage() else QImage()
        # A file copied in Explorer also shows up as text (its URL): check for it first,
        # moving the filesystem stat off the GUI thread so offline UNC paths cannot block UI.
        if len(urls) == 1 and urls[0].isLocalFile():
            local_path = urls[0].toLocalFile()
            if local_path.lower().endswith(IMAGE_SUFFIXES):
                self._hide_popup()
                self._ocr_clipboard_file(local_path, fallback_text=text, fallback_image=image)
                return
        self._translate_clipboard_fallback(text, image)

    def _translate_clipboard_fallback(self, text: str, image: QImage) -> None:
        if text:
            self._show_for_text(ocr.join_soft_breaks(text))
            return
        if image.isNull():
            self.input_translate()
        else:
            self._hide_popup()
            self._ocr_image(image, silent=False)

    def select_translate(self, from_popup: bool = False) -> None:
        if self._capturing:
            return
        self._capturing = True
        self._hide_popup()
        restore = self.store.settings.restore_clipboard

        def done(text) -> None:
            self._capturing = False
            if isinstance(text, Exception) or not text:
                if not from_popup:
                    self.input_translate()  # nothing selected: fall back to input translate
                return
            self._show_for_text(ocr.join_soft_breaks(text))

        self.run_bg(lambda: selection.get_selected_text(restore=restore), done)

    def snip_translate(self, silent: bool = False) -> None:
        if self._snip is not None or self._quitting:
            return
        self._hide_popup()
        was_visible = self.window.isVisible()
        # still pending: an earlier screenshot is being recognised, and this one supersedes it
        self._restore_after_ocr = was_visible or self._restore_after_ocr
        self.window.suppress_auto_hide = True
        self.window.hide()
        session = ScreenshotSession(self.palette.accent, self)
        self._snip = session

        def finished(img: QImage) -> None:
            self._snip = None
            session.deleteLater()
            self.window.suppress_auto_hide = False
            if silent:      # its result goes to the clipboard: nothing else brings the window back
                self._restore_window()
            self._ocr_image(img, silent)

        def cancelled() -> None:
            self._snip = None
            session.deleteLater()
            self.window.suppress_auto_hide = False
            self._restore_window(activate=not silent)

        def start_snip() -> None:
            if not self._quitting and self._snip is session:
                session.start()

        session.finished.connect(finished)
        session.cancelled.connect(cancelled)
        # give the window time to disappear before grabbing the screen
        QTimer.singleShot(150 if was_visible else 10, self, start_snip)

    def _restore_window(self, activate: bool = False) -> None:
        """Show the window again if a screenshot hid it."""
        restore, self._restore_after_ocr = self._restore_after_ocr, False
        if restore and not self._quitting and not self.window.isVisible():
            if activate:
                self.window.show_at(None)
            else:
                self.window.show_inactive()

    def _ocr_image(self, img: QImage, silent: bool) -> None:
        s = self.store.settings
        # The user's languages choose the engine (RapidOCR when its model reads them) and the
        # Windows recognizer (a CJK one wins: it also reads Latin) unless one is chosen.
        engine, langs, merge, language = s.ocr_engine, [s.first_language, s.second_language], s.ocr_merge_lines, s.ocr_language
        ocr.preload(engine)  # imports on the GUI thread, not in run_bg's worker
        self._ocr_seq += 1
        seq = self._ocr_seq
        # Pass QImage directly so RapidOCR reads RGB888 without PNG encode/decode and
        # image prep/scaling runs off the GUI thread.
        self.run_bg(lambda: ocr.recognize(img, engine, langs=langs, merge=merge, language=language),
                    lambda r: self._ocr_done(r, silent, seq))

    def _ocr_clipboard_file(self, path: str, fallback_text: str, fallback_image: QImage) -> None:
        s = self.store.settings
        engine, langs, merge, language = s.ocr_engine, [s.first_language, s.second_language], s.ocr_merge_lines, s.ocr_language
        ocr.preload(engine)  # imports on the GUI thread, not in run_bg's worker
        self._ocr_seq += 1
        seq = self._ocr_seq

        def work() -> tuple[bool, str]:
            if not os.path.isfile(path):
                return False, ""
            img = QImage(path)
            if img.isNull():
                return True, ""
            return True, ocr.recognize(img, engine, langs=langs, merge=merge, language=language)

        def done(res: Any) -> None:
            if seq != self._ocr_seq:
                return
            if isinstance(res, Exception):
                self._ocr_done(res, False, seq)
                return
            exists, text = res
            if not exists:
                self._translate_clipboard_fallback(fallback_text, fallback_image)
                return
            self._ocr_done(text, False, seq)

        self.run_bg(work, done)

    def _ocr_done(self, result, silent: bool, seq: int | None = None) -> None:
        if seq is not None and seq != self._ocr_seq:
            return
        if isinstance(result, Exception):
            self._restore_window()
            self.notify(tr("文字识别失败：{result}").format(result=result))
            return
        text = (result or "").strip()
        if not text:
            self._restore_window()
            self.notify(tr("没有识别到文字"))
            return
        self._restore_after_ocr = False
        s = self.store.settings
        if silent:
            QGuiApplication.clipboard().setText(text)
            self.notify(tr("识别的文字已复制到剪贴板：\n") + text[:80])
            return
        if s.auto_copy_ocr_text:
            QGuiApplication.clipboard().setText(text)
        self._show_for_text(text, query=s.auto_query_ocr)

    # ---------------------------------------------------------- mouse hook
    def on_gesture(self, x: int, y: int, ibeam: bool) -> None:
        s = self.store.settings
        if not s.mouse_select_translate or self._snip is not None or self._capturing:
            return
        # Drags in file lists, scrollbars, canvases... are not text selections; hovering
        # the icon there would send Ctrl+C (SIGINT in a terminal without selection).
        if s.popup_require_text_cursor and not ibeam:
            return
        pos = QCursor.pos()
        if self.window.isVisible() and self.window.frameGeometry().contains(pos):
            return
        if self._popup_suppressed_at(x, y):
            return
        self._popup_timer.start()

    def _popup_suppressed_at(self, x: int, y: int) -> bool:
        hwnd, _rect, pid = win32.root_window_at(x, y)
        if not hwnd:
            return False
        if win32.is_fullscreen_window(hwnd):
            return True
        ignored = self.store.settings.popup_ignored_apps
        if ignored and pid:
            proc = win32.process_name(pid)
            if selection.is_app_ignored(proc, ignored):
                return True
        return False

    def _popup_allowed(self) -> bool:
        return (self.store.settings.mouse_select_translate and self._snip is None and not self._capturing
                and not self._settings_open)

    def _show_popup(self) -> None:
        if self._popup_allowed():  # anything may have happened during the delay
            self.popup.popup()

    def _hide_popup(self) -> None:
        self._popup_timer.stop()
        self.popup.hide()

    def on_mouse_pressed(self, _x: int, _y: int) -> None:
        self._popup_timer.stop()  # e.g. the second click of a double click
        pos = QCursor.pos()
        if self.popup.isVisible() and not self.popup.contains_global(pos):
            self._hide_popup()
        w = self.window
        # While the window is active, losing activation is what hides it (changeEvent): a click
        # that does not take the focus away -- an IME candidate list, the on-screen keyboard --
        # must not. This hook path only covers a window that was shown without becoming active.
        if w.isActiveWindow():
            return
        # Clicks on our own windows (combo-box lists, menus, dialogs) are not "outside".
        ours = (QApplication.widgetAt(pos) is not None or QApplication.activePopupWidget() is not None
                or self.tray.geometry().contains(pos))  # tray clicks are handled by _on_tray_activated
        if (w.isVisible() and not ours and not w.frameGeometry().contains(pos) and not self._settings_open
                and self._snip is None and not self._capturing):
            w.maybe_auto_hide()

    # ----------------------------------------------------------- lifecycle
    def handle_message(self, message: str) -> None:
        log.info("message from another instance: %s", message.split(":", 1)[0])
        if message.startswith("query:"):
            text = message[6:]
            self._hide_popup()
            self.window.show_at(None)
            self._restore_topmost_after_history()
            self.window.query(text)
        elif message == "ocr":
            self.snip_translate(False)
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
        self._quitting = True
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
        self._hide_popup()
        if self._snip is not None:
            self._snip.close()
            self._snip = None
        self.speaker.close()
        self.window.save_size()  # hideEvent does this too, but a visible (pinned) window never gets one
        self.hotkeys.stop()
        self._hotkeys_active = False
        self.watcher.stop()
        self.controller.shutdown()
        ocr.unload_rapidocr()
        if self.history_window is not None:
            self.history_window.close()
        self.history.close()
        self.tray.hide()

    def quit(self) -> None:
        self._cleanup()
        self.qapp.quit()


# =============================================================== bootstrap ===
CRASH_LOG_TAIL = 6000        # characters of the previous run's crash.log copied into the log
_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _make_file_handler() -> RotatingFileHandler | None:
    log_dir = config_dir() / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_dir / "easydict.log", maxBytes=1_000_000, backupCount=2,
                                      encoding="utf-8")
        handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        return handler
    except OSError:
        return None


def setup_logging(verbose: bool = False, file_logging: bool = True) -> None:
    handlers: list[logging.Handler] = []
    if file_logging:
        fh = _make_file_handler()
        if fh is not None:
            handlers.append(fh)
    if sys.stderr is not None:
        if hasattr(sys.stderr, "reconfigure"):
            # Chinese log messages must not raise on a cp1252/cp936 console
            sys.stderr.reconfigure(errors="backslashreplace")
        handlers.append(logging.StreamHandler())
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format=_LOG_FORMAT, handlers=handlers)
    quiet_network_loggers(verbose)

    def excepthook(exc_type, exc, tb):
        log.critical("uncaught exception", exc_info=(exc_type, exc, tb))
    sys.excepthook = excepthook

    # The packaged app has no console, so what Python prints by default would be lost.
    def thread_excepthook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is not SystemExit:
            log.critical("uncaught exception in thread %s", args.thread.name if args.thread else "?",
                         exc_info=(args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback))
    threading.excepthook = thread_excepthook

    def unraisablehook(args: Any) -> None:
        # only the type of the object: its repr may contain the user's text
        log.error("%s in %s", args.err_msg or "exception ignored", type(args.object).__name__,
                  exc_info=(args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback))
    sys.unraisablehook = unraisablehook


def enable_file_logging(verbose: bool = False) -> None:
    """Attach the rotating log file handler once this process owns the single-instance lock."""
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    fh = _make_file_handler()
    if fh is not None:
        root.addHandler(fh)
    quiet_network_loggers(verbose)


def enable_crash_log() -> TextIO | None:
    """Write the Python stack to ``logs/crash.log`` on a native crash (Qt, COM, the OCR library), and
    move what the previous run left there into the normal log. Primary process only, like the log.

    Windows also reports native exceptions that COM handles by itself, so an entry is not always a
    crash. For the same reason only the current thread is dumped: the others keep running then."""
    path = config_dir() / "logs" / "crash.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            left = path.read_text("utf-8", "replace").strip()
            if left:
                log.warning("native exceptions in the previous run (it crashed if it ended there):\n%s",
                            left[-CRASH_LOG_TAIL:])
        file = path.open("w", encoding="utf-8")
        faulthandler.enable(file, all_threads=False)
        return file         # must stay open: faulthandler keeps the descriptor
    except (OSError, RuntimeError):
        log.warning("cannot write %s", path, exc_info=True)
        return None


#: HTTP libraries log every request line at INFO, including the full URL. For GET-based
#: services that URL contains the text being translated, which must not be persisted.
NETWORK_LOGGERS = ("httpx", "httpcore")


def quiet_network_loggers(verbose: bool = False) -> None:
    """Keep request URLs (= the user's text) out of the log file unless --verbose is given."""
    for name in NETWORK_LOGGERS:
        logging.getLogger(name).setLevel(logging.INFO if verbose else logging.WARNING)


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="easydict", description="Easydict for Windows")
    p.add_argument("--background", action="store_true", help="start minimized to the tray")
    p.add_argument("--text", help="translate this text (sent to the running instance if any)")
    p.add_argument("--ocr", action="store_true", help="start a screenshot translation")
    p.add_argument("--quit", action="store_true", help="ask the running instance to exit")
    p.add_argument("--selftest", nargs="?", const="-", metavar="REPORT", help="run platform checks and exit")
    p.add_argument("--verbose", action="store_true")
    return p.parse_args(argv)


def _set_app_user_model_id() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Easydict.Windows")
        except Exception:
            pass


def system_ui_language() -> str:
    """The Windows display language. ``QLocale.system().name()`` is the regional *format*,
    which differs for e.g. a Chinese Windows set to English (United States) formats."""
    languages = QLocale.system().uiLanguages()
    return languages[0] if languages else QLocale.system().name()


def install_qt_translation(qapp: QApplication) -> bool:
    """Qt's own strings (standard dialog buttons such as Yes/No, context menus of text
    boxes) in Chinese when the interface is Chinese; Qt's source strings are English."""
    if i18n.language() != "zh":
        return False
    translator = QTranslator(qapp)
    if not translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        log.warning("Qt translation qtbase_zh_CN not found")
        return False
    return qapp.installTranslator(translator)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # Defer opening RotatingFileHandler until after the single-instance lock is won, so
    # secondary launches never contend with the primary's log rotation on Windows.
    setup_logging(args.verbose, file_logging=False)
    _set_app_user_model_id()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    existing = QApplication.instance()
    qapp = existing if isinstance(existing, QApplication) else QApplication(sys.argv[:1])
    qapp.setApplicationName(APP_NAME)
    qapp.setApplicationVersion(__version__)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setWindowIcon(app_icon())

    if args.selftest:
        from .selftest import run_selftest
        return run_selftest(qapp, args.selftest)

    server_name = _server_name()
    if args.quit:
        message = "quit"
    elif args.text:
        message = f"query:{args.text}"
    elif args.ocr:
        message = "ocr"
    else:  # --background (e.g. the autostart entry) must not pop up a running instance
        message = "noop" if args.background else "show"
    # A lock file decides which process is the primary instance, so two launches at
    # the same moment (autostart + manual start) cannot both become servers.
    lock_dir = config_dir()
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(lock_dir / "easydict.lock"))
    lock.setStaleLockTime(0)  # a crashed instance's lock is detected via its PID
    if not lock.tryLock(200):
        for _ in range(20):  # the primary may still be starting its server
            if send_to_running_instance(message, server_name):
                log.info("another instance is running; message sent")
                return 0
            time.sleep(0.25)
        log.error("another instance holds the lock but does not answer")
        return 1

    if args.quit:
        lock.unlock()
        return 0

    enable_file_logging(args.verbose)
    crash_log = enable_crash_log()
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)  # only this user may connect
    if not server.listen(server_name):
        log.warning("single-instance server failed: %s", server.errorString())

    store = ConfigStore()
    i18n.set_language(i18n.resolve(store.settings.ui_language, system_ui_language()))
    install_qt_translation(qapp)
    app = EasydictApp(qapp, store, background=args.background or bool(args.text) or args.ocr)

    server.newConnection.connect(lambda: _accept_messages(server, app.handle_message))

    if args.text:
        QTimer.singleShot(0, lambda: app.handle_message(f"query:{args.text}"))
    elif args.ocr:
        QTimer.singleShot(300, lambda: app.snip_translate(False))
    if not QSystemTrayIcon.isSystemTrayAvailable():
        log.warning("system tray not available")
    log.info("Easydict %s started (config: %s)", __version__, store.path)
    try:
        return qapp.exec()
    finally:
        app._cleanup()
        ocr.shutdown_rapidocr()
        server.close()
        if crash_log is not None:
            crash_log.flush()       # keeps it referenced (and open) until here
        lock.unlock()
