"""Boot the complete application (regression: startup crash in apply_palette)."""

import pytest

from easydict_win.app import EasydictApp
from easydict_win.platform.ocr import qimage_to_png
from easydict_win.services import QueryResult


@pytest.fixture
def app(store, qtbot, qapp):
    store.settings.enabled_services = []
    store.settings.show_window_on_startup = False
    a = EasydictApp(qapp, store, background=True)
    yield a
    a._cleanup()
    a.window.hide()


def test_app_boots_and_switches_theme(app):
    for theme in ("dark", "light", "system"):
        app.store.settings.theme = theme
        app.apply_settings()
    assert app.palette.name in ("light", "dark")


def test_theme_change_rerenders_cards_without_requery(app, qtbot):
    w = app.window
    app.controller.query("hello")
    w._on_finished(app.controller.current_id, "google", QueryResult("google", translation="你好")) \
        if "google" in w.cards else None
    qid = app.controller.current_id
    app.store.settings.theme = "dark"
    app.apply_settings()
    assert app.controller.current_id == qid  # no new query was started


def test_input_and_clipboard_translate(app, qtbot, qapp):
    app.input_translate()
    assert app.window.isVisible()
    qapp.clipboard().setText("clipboard text")
    app.capture.clipboard_translate()
    assert app.window.input.toPlainText() == "clipboard text"
    app.toggle_window()  # just activated -> hides
    app.handle_message("query:from another instance")
    assert app.window.input.toPlainText() == "from another instance"


def test_ocr_result_routing(app, qapp):
    app.capture._ocr_done("recognised text", silent=True)
    assert qapp.clipboard().text() == "recognised text"
    app.capture._ocr_done("shown text", silent=False)
    assert app.window.isVisible() and app.window.input.toPlainText() == "shown text"
    app.capture._ocr_done(RuntimeError("boom"), silent=False)  # error path only notifies


def test_image_to_png_upscales_small_captures():
    from PySide6.QtGui import QImage
    small = QImage(50, 20, QImage.Format.Format_RGB32)
    small.fill(0xFFFFFF)
    png = qimage_to_png(small)
    big = QImage.fromData(png)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and big.width() == 100


def test_query_settings_change_detection():
    old = {"first_language": "zh-Hans", "theme": "light"}
    assert not EasydictApp._query_settings_changed(old, {**old, "theme": "dark"})
    assert EasydictApp._query_settings_changed(old, {**old, "first_language": "ja"})


def test_ocr_prefers_first_language(app, qtbot, monkeypatch):
    from PySide6.QtGui import QImage

    from easydict_win import capture
    from easydict_win.platform import ocr
    seen = []
    monkeypatch.setattr(ocr, "recognize",
                        lambda png, engine="auto", lang=None, langs=None, **kw: seen.append((engine, langs)) or "文字")
    monkeypatch.setattr(capture.ScreenshotSession, "start", lambda self: None)  # no real overlay
    app.store.settings.first_language = "ja"
    app.capture.snip_translate(silent=True)
    img = QImage(200, 60, QImage.Format.Format_RGB32)
    img.fill(0xFFFFFF)
    app.capture.session.finished.emit(img)
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert seen == [("auto", ["ja", "en"])]


def _white_image(width=200, height=60):
    from PySide6.QtGui import QImage
    img = QImage(width, height, QImage.Format.Format_RGB32)
    img.fill(0xFFFFFF)
    return img


def test_ocr_settings_reach_the_engine(app, qtbot, monkeypatch):
    from easydict_win.platform import ocr
    seen = []
    monkeypatch.setattr(ocr, "recognize", lambda png, engine="auto", **kw: seen.append(kw) or "x")
    s = app.store.settings
    s.ocr_language, s.ocr_merge_lines = "ja", False
    app.capture._ocr_image(_white_image(), silent=True)
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert seen[0] == {"langs": ["zh-Hans", "en"], "merge": False, "language": "ja"}


def test_clipboard_translate_recognises_images(app, qtbot, monkeypatch, tmp_path):
    from PySide6.QtCore import QMimeData, QUrl
    from PySide6.QtGui import QGuiApplication

    from easydict_win.platform import ocr

    pngs = []
    monkeypatch.setattr(ocr, "recognize", lambda png, engine="auto", **kw: pngs.append(png) or "图片里的字")
    queried = []
    monkeypatch.setattr(app.window, "query", lambda text: queried.append(text))
    clipboard = QGuiApplication.clipboard()

    clipboard.setImage(_white_image())                       # a bitmap (screenshot tool, browser "copy image")
    app.capture.clipboard_translate()
    qtbot.waitUntil(lambda: queried == ["图片里的字"], timeout=3000)

    path = tmp_path / "shot.PNG"                             # an image file copied in Explorer
    assert _white_image(300, 90).save(str(path))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    clipboard.setMimeData(mime)
    app.capture.clipboard_translate()
    qtbot.waitUntil(lambda: len(queried) == 2, timeout=3000)
    from PySide6.QtGui import QImage
    assert isinstance(pngs[1], QImage) and pngs[1].width() == 300

    mime = QMimeData()                                       # text wins over an image (e.g. cells copied from Excel)
    mime.setText("plain words")
    mime.setImageData(_white_image())
    clipboard.setMimeData(mime)
    app.capture.clipboard_translate()
    assert queried[-1] == "plain words" and len(pngs) == 2

    mime = QMimeData()                                       # other files are not read
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "notes.docx"))])
    clipboard.setMimeData(mime)
    app.capture.clipboard_translate()
    assert len(pngs) == 2
    clipboard.clear()
    app.window.hide()


def test_huge_images_are_scaled_down_for_ocr():
    from PySide6.QtGui import QImage

    from easydict_win.platform import ocr

    png = ocr.qimage_to_png(_white_image(ocr.MAX_DIMENSION + 2000, 100))
    assert QImage.fromData(png).width() == ocr.MAX_DIMENSION


def test_enabled_services_preloaded_after_startup(store, qtbot, qapp, monkeypatch):
    from easydict_win import app as app_module
    from easydict_win.services.llm import ClaudeService
    calls = []
    monkeypatch.setattr(ClaudeService, "preload", classmethod(lambda cls: calls.append("claude")))
    monkeypatch.setattr(app_module, "PRELOAD_DELAY_MS", 10)
    store.settings.enabled_services = ["google", "claude"]
    store.settings.show_window_on_startup = False
    a = EasydictApp(qapp, store, background=True)
    qtbot.waitUntil(lambda: calls == ["claude"], timeout=3000)   # at startup, without any query
    store.settings.enabled_services = ["google"]
    a.apply_settings()
    qtbot.wait(50)
    assert calls == ["claude"]                                     # disabled services are not loaded
    a._cleanup()


def test_background_message_does_not_show_window(app):
    app.handle_message("noop")
    assert not app.window.isVisible()
    app.handle_message("show")
    assert app.window.isVisible()


def test_snip_session_closed_externally_resets_app(app, qapp, monkeypatch):
    app.capture.snip_translate(False)
    from PySide6.QtCore import QTimer  # noqa: F401
    qapp.processEvents()
    import time
    end = time.monotonic() + 2
    while app.capture.session is not None and not app.capture.session.overlays and time.monotonic() < end:
        qapp.processEvents()
    app.capture.session.overlays[0].close()                   # Alt+F4 instead of Esc
    qapp.processEvents()
    assert app.capture.session is None and not app.window.suppress_auto_hide


def test_tray_double_click_leaves_window_open(app, qapp):
    from PySide6.QtWidgets import QSystemTrayIcon
    R = QSystemTrayIcon.ActivationReason
    app._on_tray_activated(R.Trigger)              # 1st click: show
    assert app.window.isVisible()
    app.on_mouse_pressed(0, 0)                      # 2nd press lands outside the window
    app.window.maybe_auto_hide()                    # ...and deactivates it
    app._on_tray_activated(R.DoubleClick)           # 2nd click
    assert app.window.isVisible()
    app.window.no_auto_hide_until = 0
    app.window.deactivated_at = __import__("time").monotonic()
    app._on_tray_activated(R.Trigger)               # a later single click hides it again
    assert not app.window.isVisible()


def test_log_file_does_not_contain_queries_or_keys(store, qtbot, qapp, tmp_path, monkeypatch):
    """httpx logs each request URL at INFO; GET-based services put the user's text there."""
    import logging

    import httpx
    import respx

    from easydict_win.logs import quiet_network_loggers
    from easydict_win.query import QueryController
    log_file = tmp_path / "test.log"
    handler = logging.FileHandler(log_file, encoding="utf-8")
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for name in ("httpx", "httpcore"):          # as if nothing had configured them yet
        monkeypatch.setattr(logging.getLogger(name), "level", logging.NOTSET)
    quiet_network_loggers()
    try:
        s = store.settings
        s.enabled_services = ["google", "youdao_dict"]
        s.set_service_option("google", "api_key", "SECRET-KEY-123")
        ctrl = QueryController(store)
        done = []
        ctrl.finished.connect(lambda *a: done.append(1))
        ctrl.failed.connect(lambda *a: done.append(1))
        with respx.mock:
            route = respx.post("https://translation.googleapis.com/language/translate/v2").mock(
                return_value=httpx.Response(200, json={"data": {"translations": [{"translatedText": "x"}]}}))
            respx.get("https://dict.youdao.com/jsonapi").mock(return_value=httpx.Response(200, json={}))
            ctrl.query("confidential")
            qtbot.waitUntil(lambda: len(done) == 2, timeout=5000)
            request = route.calls[0].request
        ctrl.shutdown()
        assert "key" not in request.url.params and request.headers["X-goog-api-key"] == "SECRET-KEY-123"
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
        handler.close()
    text = log_file.read_text(encoding="utf-8")
    assert "confidential" not in text and "SECRET-KEY-123" not in text
    assert "HTTP Request" not in text


def test_slow_tray_click_hides_instead_of_flickering(app):
    """Pressing the tray icon deactivates the window, which auto-hides after 150 ms; a slow
    click's release (Trigger) must not show it again."""
    from PySide6.QtWidgets import QSystemTrayIcon
    app.input_translate()
    assert app.window.isVisible()
    app.window.maybe_auto_hide()                  # what _check_deactivated does 150 ms after the press
    assert not app.window.isVisible()
    app._on_tray_activated(QSystemTrayIcon.ActivationReason.Trigger)
    assert not app.window.isVisible()
    app.window.auto_hidden_at = 0                 # later, a click shows it again
    app._on_tray_activated(QSystemTrayIcon.ActivationReason.Trigger)
    assert app.window.isVisible()


def test_screenshot_sessions_are_freed(app, qapp):
    import time

    from PySide6.QtCore import QCoreApplication, QEvent

    from easydict_win.ui.screenshot import ScreenshotSession
    for _ in range(3):
        app.capture.snip_translate(False)
        end = time.monotonic() + 2
        while not (app.capture.session and app.capture.session.overlays) and time.monotonic() < end:
            qapp.processEvents()
        app.capture.session._cancel()
    qapp.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert app.findChildren(ScreenshotSession) == []


def test_autostart_sync_rewrites_stale_command(monkeypatch):
    from easydict_win.platform import autostart
    calls = []
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    monkeypatch.setattr(autostart, "launch_command", lambda: '"C:\\new\\Easydict.exe" --background')
    monkeypatch.setattr(autostart, "set_enabled", lambda on: calls.append(on) or True)
    state = {"cmd": '"C:\\old\\Easydict.exe" --background'}
    monkeypatch.setattr(autostart, "current_command", lambda: state["cmd"])
    autostart.sync(True)                          # moved portable folder: path is rewritten
    assert calls == [True]
    state["cmd"] = '"C:\\new\\Easydict.exe" --background'
    autostart.sync(True)                          # already correct: registry untouched
    assert calls == [True]
    autostart.sync(False)
    assert calls == [True, False]
    state["cmd"] = None
    autostart.sync(False)
    assert calls == [True, False]


def test_click_on_non_activating_surface_keeps_active_window(app, qtbot, qapp, monkeypatch):
    """Picking an IME candidate with the mouse (a no-activate window outside ours) must not hide
    the query window; an inactive window is still hidden by an outside click."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QCursor
    app.input_translate()
    qtbot.waitUntil(app.window.isActiveWindow, timeout=2000)
    outside = app.window.frameGeometry().bottomRight() + QPoint(40, 40)
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda: outside))
    app.on_mouse_pressed(outside.x(), outside.y())
    assert app.window.isVisible()                       # still typing: focus was not taken away
    monkeypatch.setattr(app.window, "isActiveWindow", lambda: False)
    app.on_mouse_pressed(outside.x(), outside.y())
    assert not app.window.isVisible()


def test_history_is_recorded_and_reopened_from_the_app(app, qtbot):
    from easydict_win.services import QueryRequest
    req = QueryRequest("hello", "auto", "zh-Hans", "en")
    app.controller.started.emit(7, req, ["google"], [])
    app.controller.finished.emit(7, "google", QueryResult("google", translation="你好"))
    entry = app.history.find("hello", "zh-Hans")
    assert entry is not None and (entry.result, entry.service) == ("你好", "Google 翻译")
    assert (app.store.directory / "history.db").exists()
    # tray menu / Ctrl+H / title bar button open one window, which can send a query back
    assert any(a.text().startswith("查询历史") for a in app.tray.contextMenu().actions())
    app.window.open_history.emit()
    win = app.history_window
    assert win is not None and win.isVisible() and win.tree.topLevelItemCount() == 1
    app.open_history()
    assert app.history_window is win
    queried = []
    app.window.query = lambda text: queried.append(text)
    win.tree.topLevelItem(0).setSelected(True)
    win.requery_selected()
    assert queried == ["hello"] and app.window.isVisible()
    # an open history window follows new queries
    app.controller.started.emit(8, QueryRequest("world", "auto", "zh-Hans", "en"), ["google"], [])
    assert win.tree.topLevelItemCount() == 2
    win.close()


def test_wide_strips_stay_within_the_ocr_size_limit():
    from easydict_win.platform import ocr
    """Regression: the 2x upscale for small captures skipped the size cap (a 5120x60 strip
    became 10240 px wide, over what Windows OCR accepts)."""
    from PySide6.QtGui import QImage

    png = qimage_to_png(_white_image(5120, 60))
    img = QImage.fromData(png)
    assert img.width() == ocr.MAX_DIMENSION and img.height() >= 60


def test_system_ui_language_prefers_the_display_language(monkeypatch):
    from PySide6.QtCore import QLocale

    from easydict_win import i18n, startup

    class Chinese:  # Chinese Windows with English (United States) regional formats
        def uiLanguages(self):
            return ["zh-Hans-CN", "zh-CN"]

        def name(self):
            return "en_US"

    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: Chinese()))
    assert startup.system_ui_language() == "zh-Hans-CN"
    assert i18n.resolve("system", startup.system_ui_language()) == "zh"

    class NoList(Chinese):
        def uiLanguages(self):
            return []

    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: NoList()))
    assert i18n.resolve("system", startup.system_ui_language()) == "en"


def test_image_to_png_flattens_alpha_onto_white_and_respects_max_dim():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    img = QImage(200, 100, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.fillRect(0, 0, 20, 20, QColor(0, 0, 0, 255))
    p.end()
    png = qimage_to_png(img, max_dim=150)
    out = QImage.fromData(png)
    assert out.width() == 150
    # Transparent background became white (not black), while opaque black stayed dark
    assert out.pixelColor(out.width() - 1, out.height() - 1) == QColor(255, 255, 255)
    assert out.pixelColor(5, 5).red() < 32


def test_popup_timer_cancelled_by_actions_and_mouse_press(app):
    app.store.settings.mouse_select_translate = True
    app.store.settings.popup_require_text_cursor = False
    app.selection_popup.on_gesture(10, 10, True)
    assert app.selection_popup.timer.isActive()
    app.on_mouse_pressed(10, 10)
    assert not app.selection_popup.timer.isActive()
    app.selection_popup.on_gesture(10, 10, True)
    assert app.selection_popup.timer.isActive()
    app.input_translate()
    assert not app.selection_popup.timer.isActive()


def test_history_window_star_syncs_query_window(app):
    from easydict_win.services import QueryRequest
    req = QueryRequest("hello", "auto", "zh-Hans", "en")
    app.controller.started.emit(1, req, ["google"], [])
    assert not app.window.favorite
    app.open_history()
    win = app.history_window
    assert win is not None
    win._on_item_clicked(win.tree.topLevelItem(0), 0)
    assert app.window.favorite
    win._on_item_clicked(win.tree.topLevelItem(0), 0)
    assert not app.window.favorite
    win.close()


def test_saving_settings_while_hidden_does_not_requery(app, monkeypatch):
    from easydict_win.ui.settings_dialog import SettingsDialog
    app.window.set_text("hello")
    app.window.hide()
    queried = []
    monkeypatch.setattr(app.window, "requery", lambda: queried.append(1))
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: True)

    def changed_settings(self):
        s = self.s
        s.timeout = s.timeout + 1.0
        return s

    monkeypatch.setattr(SettingsDialog, "result_settings", changed_settings)
    app.open_settings()
    assert queried == []
    app.window.show()
    app.open_settings()
    assert queried == [1]


def test_quit_saves_visible_window_size(app, monkeypatch):
    monkeypatch.setattr(app.qapp, "quit", lambda: None)
    app.window.show()
    app.store.settings.window_auto_height = False
    app.window.resize(555, 666)
    app.quit()
    assert (app.store.settings.window_width, app.store.settings.window_height) == (555, 666)


def test_read_message_handles_already_disconnected_socket():
    from PySide6.QtCore import QByteArray
    from PySide6.QtNetwork import QLocalSocket

    from easydict_win.single_instance import read_message

    class FakeSignal:
        def __init__(self):
            self.slots = []

        def connect(self, fn):
            self.slots.append(fn)

    class AlreadyClosedSocket:
        def __init__(self):
            self.readyRead = FakeSignal()
            self.disconnected = FakeSignal()
            self._buf = b"query:fast"
            self.deleted = False

        def state(self):
            return QLocalSocket.LocalSocketState.UnconnectedState

        def bytesAvailable(self):
            return len(self._buf)

        def readAll(self):
            data, self._buf = self._buf, b""
            return QByteArray(data)

        def deleteLater(self):
            self.deleted = True

    sock = AlreadyClosedSocket()
    received = []
    read_message(sock, received.append)
    # Even if disconnected fires later too, the message is delivered exactly once
    for fn in sock.disconnected.slots:
        fn()
    assert received == ["query:fast"] and sock.deleted


def test_apply_settings_skips_stylesheet_when_theme_and_font_unchanged(app, monkeypatch):
    calls = []
    orig = app.qapp.setStyleSheet
    monkeypatch.setattr(app.qapp, "setStyleSheet", lambda qss: calls.append(qss) or orig(qss))
    app.apply_settings()
    assert calls == []
    app.store.settings.font_size += 1
    app.apply_settings()
    assert len(calls) == 1


def test_ocr_seq_drops_stale_result(app, monkeypatch):
    shown = []
    monkeypatch.setattr(app, "show_for_text", lambda text, query=True: shown.append(text))
    app.capture._ocr_seq = 2
    app.capture._ocr_done("stale", silent=False, seq=1)
    assert shown == []
    app.capture._ocr_done("fresh", silent=False, seq=2)
    assert shown == ["fresh"]


def test_server_name_isolated_by_config_dir_and_quit_ipc(app, monkeypatch, tmp_path):
    from easydict_win import single_instance, startup
    monkeypatch.setenv("EASYDICT_CONFIG_DIR", str(tmp_path / "a"))
    name_a = single_instance.server_name()
    monkeypatch.setenv("EASYDICT_CONFIG_DIR", str(tmp_path / "b"))
    name_b = single_instance.server_name()
    assert name_a != name_b
    assert startup.parse_args(["--quit"]).quit is True

    quit_called = []
    monkeypatch.setattr(app.qapp, "quit", lambda: quit_called.append(1))
    app.handle_message("quit")
    assert quit_called == [1] and app._cleaned_up is True


def test_history_requery_preserves_target_and_nested_suppress_auto_hide(app):
    queried = []
    app.window.query = lambda text: queried.append((text, app.window.languages.source, app.window.languages.target))
    app._show_for_history("bonjour", "ja")
    assert queried == [("bonjour", "auto", "ja")]

    # Nested suppress_auto_hide does not clear until both owners release
    assert not app.window.suppress_auto_hide
    app.window.suppress_auto_hide = True
    app.window.suppress_auto_hide = True
    app.window.suppress_auto_hide = False
    assert app.window.suppress_auto_hide
    app.window.suppress_auto_hide = False
    assert not app.window.suppress_auto_hide


def test_open_settings_preserves_live_geometry_and_clears_cache(app, monkeypatch):
    from easydict_win.ui.settings_dialog import SettingsDialog

    app.store.settings.window_width = 420
    app.store.settings.collapsed_services = ["deepl"]
    app.controller._cache.put(("k",), QueryResult("google", translation="cached"))

    def fake_exec(self):
        # Simulate live geometry & card collapse changes while dialog was open
        app.store.settings.window_width = 580
        app.store.settings.collapsed_services = ["deepl", "openai"]
        self.s.timeout += 1.0
        self.services.removed_services.add("deepl")
        return True

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    app.open_settings()
    assert app.store.settings.window_width == 580
    assert app.store.settings.collapsed_services == ["openai"]
    assert app.controller._cache.get(("k",)) is None


def test_snip_translate_after_quit_does_not_open_overlays(app, qtbot, monkeypatch):
    started = []
    from easydict_win.ui.screenshot import ScreenshotSession
    monkeypatch.setattr(ScreenshotSession, "start", lambda self: started.append(1))
    app.capture.snip_translate(False)
    app._cleanup()
    qtbot.wait(60)
    assert started == []


def test_open_history_hides_or_demotes_query_window_and_restores_topmost(app, monkeypatch):
    from easydict_win.platform import win32

    topmost_calls: list[bool] = []
    monkeypatch.setattr(win32, "set_topmost", lambda _hwnd, flag: topmost_calls.append(flag))

    # Unpinned QueryWindow with hide_on_deactivate=True hides when HistoryWindow opens
    app.store.settings.hide_on_deactivate = True
    app.window.set_pinned(False)
    app.window.show_at(None)
    assert app.window.isVisible()
    app.open_history()
    assert not app.window.isVisible() and topmost_calls == []
    assert app.history_window is not None
    app.history_window.close()

    # Pinned QueryWindow stays visible but temporarily drops topmost until HistoryWindow closes
    app.window.set_pinned(True)
    app.window.show_at(None)
    app.open_history()
    assert app.window.isVisible() and topmost_calls == [False]
    app.history_window.close()
    assert topmost_calls == [False, True]
    app.window.set_pinned(False)
    app.window.hide()


def test_on_gesture_suppresses_fullscreen_and_ignored_apps(app, monkeypatch):
    from easydict_win.platform import win32

    app.store.settings.mouse_select_translate = True
    app.store.settings.popup_require_text_cursor = False
    app.store.settings.popup_ignored_apps = ["WindowsTerminal.exe"]

    # Fullscreen window suppresses popup
    monkeypatch.setattr(win32, "root_window_at", lambda x, y: (100, (0, 0, 1920, 1080), 42))
    monkeypatch.setattr(win32, "is_fullscreen_window", lambda hwnd: True)
    app.selection_popup.on_gesture(50, 50, True)
    assert not app.selection_popup.timer.isActive()

    # Ignored process name suppresses popup
    monkeypatch.setattr(win32, "is_fullscreen_window", lambda hwnd: False)
    monkeypatch.setattr(win32, "process_name", lambda pid: "windowsterminal.exe")
    app.selection_popup.on_gesture(50, 50, True)
    assert not app.selection_popup.timer.isActive()

    # Normal app allows popup
    monkeypatch.setattr(win32, "process_name", lambda pid: "notepad.exe")
    app.selection_popup.on_gesture(50, 50, True)
    assert app.selection_popup.timer.isActive()
    app.selection_popup.timer.stop()


def test_run_bg_swallows_bridge_runtime_error_and_deferred_file_logging(app, monkeypatch, tmp_path):
    import logging
    import threading
    from logging.handlers import RotatingFileHandler

    from easydict_win import logs

    # Bridge signal raising RuntimeError during teardown must not bubble out of daemon thread
    errors: list[BaseException] = []
    orig_hook = threading.excepthook
    threading.excepthook = lambda args: errors.append(args.exc_value)
    try:
        class DeadBridge:
            class _Sig:
                def emit(self, *_a):
                    raise RuntimeError("C++ object already deleted")

            call = _Sig()

        monkeypatch.setattr(app, "_bridge", DeadBridge())
        done_evt = threading.Event()

        def work():
            done_evt.set()
            return "val"

        app.run_bg(work, lambda _v: None)
        assert done_evt.wait(2)
        import time
        time.sleep(0.05)
        assert errors == []
    finally:
        threading.excepthook = orig_hook

    # setup_logging(..., file_logging=False) creates no log file until enable_file_logging()
    monkeypatch.setenv("EASYDICT_CONFIG_DIR", str(tmp_path / "logtest"))
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    try:
        root.handlers.clear()
        logs.setup_logging(verbose=False, file_logging=False)
        assert not (tmp_path / "logtest" / "logs" / "easydict.log").exists()
        assert not any(isinstance(h, RotatingFileHandler) for h in root.handlers)
        logs.enable_file_logging(verbose=False)
        assert (tmp_path / "logtest" / "logs" / "easydict.log").exists()
        assert any(isinstance(h, RotatingFileHandler) for h in root.handlers)
    finally:
        for h in list(root.handlers):
            if h not in saved_handlers:
                root.removeHandler(h)
                h.close()
        root.handlers[:] = saved_handlers


def test_clipboard_translate_missing_image_file_stats_off_gui_thread(app, qtbot, monkeypatch, tmp_path):
    import os
    import threading

    from PySide6.QtCore import QMimeData, QUrl
    from PySide6.QtGui import QGuiApplication

    gui_tid = threading.get_ident()
    stat_threads: list[int] = []
    orig_isfile = os.path.isfile

    def spy_isfile(p):
        stat_threads.append(threading.get_ident())
        return orig_isfile(p)

    queried: list[str] = []
    monkeypatch.setattr(os.path, "isfile", spy_isfile)
    monkeypatch.setattr(app.window, "query", lambda text: queried.append(text))

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "missing.png"))])
    mime.setText("fallback words")
    clipboard = QGuiApplication.clipboard()
    clipboard.setMimeData(mime)
    app.capture.clipboard_translate()
    qtbot.waitUntil(lambda: queried == ["fallback words"], timeout=3000)
    assert stat_threads and all(tid != gui_tid for tid in stat_threads)
    clipboard.clear()
    app.window.hide()


def test_unreadable_config_changes_nothing_until_it_is_recovered(store, qtbot, qapp, monkeypatch):
    from easydict_win import app as app_module
    synced = []
    monkeypatch.setattr(app_module.autostart, "sync", synced.append)
    monkeypatch.setattr(app_module, "CONFIG_RETRY_MS", 10)
    store.settings.launch_at_login = True
    store.settings.font_size = 18
    store.settings.enabled_services = []
    store.settings.show_window_on_startup = False
    store.save()
    locked = {"on": True}
    real_load = type(store).load

    def load(self):
        settings = real_load(self)
        if locked["on"]:
            self.unreadable = True
            return type(settings)()
        return settings

    monkeypatch.setattr(type(store), "load", load)
    locked_store = type(store)(store.directory)
    a = EasydictApp(qapp, locked_store, background=True)
    try:
        assert synced == []                     # the default (off) must not remove the autostart entry
        a.controller.query("hello")
        assert a.history.count() == 0           # recording may be turned off in the file
        locked["on"] = False
        qtbot.waitUntil(lambda: a.store.settings.font_size == 18 and synced == [True], timeout=3000)
        assert a._applied_theme[1] == 18
        a.controller.query("hello again")
        assert a.history.count() == 1
    finally:
        a._cleanup()


def _run_dialog(app, monkeypatch, interact, result=True):
    """open_settings() with ``interact(dialog)`` in place of the modal loop."""
    from easydict_win.ui.settings_dialog import SettingsDialog

    def fake_exec(self):
        interact(self)
        if result:
            assert self.collect() is not None
        return result

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    app.open_settings()


def test_closed_settings_dialogs_are_destroyed(app, qapp, monkeypatch):
    from PySide6.QtCore import QEvent
    counts = []
    for _ in range(3):
        _run_dialog(app, monkeypatch, lambda dlg: None, result=False)
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        counts.append(len(qapp.allWidgets()))
    assert counts[0] == counts[1] == counts[2]


def test_changes_made_while_the_settings_are_open_survive_saving(app, monkeypatch):
    s = app.store.settings
    s.mouse_select_translate = True
    registered = []
    monkeypatch.setattr(app.hotkeys, "set_bindings", lambda b: registered.append("set") or {})
    monkeypatch.setattr(app.hotkeys, "stop", lambda: registered.append("stop"))

    def interact(dlg):
        app._toggle_mouse_select(False)                     # from the tray menu
        assert registered == ["stop"]                       # shortcuts can still be recorded
        app.open_settings()                                 # "设置…" again: raises the open one
        s.window_width = 555
        s.service_options["openai"] = {"api_key": "late"}   # e.g. the file could only be read now
        dlg.general.font_size.setValue(19)
        dlg.services.editor("deepl").widgets["api_key"].setText("typed")

    _run_dialog(app, monkeypatch, interact)
    assert registered == ["stop", "set"]
    assert (s.mouse_select_translate, s.window_width, s.font_size) == (False, 555, 19)
    assert s.service_option("openai", "api_key") == "late" and s.service_option("deepl", "api_key") == "typed"


def test_history_target_applies_to_that_text_only(app):
    w = app.window
    app._show_for_history("你好", "ja")
    assert app.controller.current_request.target == "ja" == w.languages.target
    w.submit()                                              # Enter on the same text keeps it
    assert app.controller.current_request.target == "ja"
    app.show_for_text("今天天气很好")
    assert w.languages.target == "auto" and app.controller.current_request.target == "en"

    app._show_for_history("你好", "ja")
    w.input.setPlainText("typed something else")
    w.submit()
    assert w.languages.target == "auto"

    app._show_for_history("你好", "ja")                      # chosen by hand: stays
    w.languages.target_combo.setCurrentIndex(w.languages.target_combo.findData("fr"))
    w.languages.target_combo.activated.emit(w.languages.target_combo.currentIndex())
    app.show_for_text("今天天气很好")
    assert w.languages.target == "fr"


def test_window_hidden_for_a_screenshot_comes_back(app, qtbot, monkeypatch):
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtGui import QImage

    from easydict_win import capture
    from easydict_win.platform import ocr
    img = QImage(200, 100, QImage.Format.Format_RGB32)
    img.fill(0xFFFFFF)
    outcome = {}

    class Session(QObject):
        finished = Signal(QImage)
        cancelled = Signal()

        def __init__(self, *_args):
            super().__init__()

        def start(self):
            assert not app.window.isVisible()               # not part of the screenshot
            if outcome["grabbed"]:
                self.finished.emit(img)
            else:
                self.cancelled.emit()

    def recognize(*_args, **_kwargs):
        if isinstance(outcome["text"], Exception):
            raise outcome["text"]
        return outcome["text"]

    monkeypatch.setattr(capture, "ScreenshotSession", Session)
    monkeypatch.setattr(ocr, "preload", lambda *_: None)
    monkeypatch.setattr(ocr, "recognize", recognize)
    notes = []
    monkeypatch.setattr(app, "notify", notes.append)
    for silent, grabbed, text in ((False, True, ""), (False, True, RuntimeError("x")), (True, True, "text"),
                                  (True, False, ""), (False, False, "")):
        outcome.update(grabbed=grabbed, text=text)
        for visible in (True, False):
            app.window.show_at(None) if visible else app.window.hide()
            notes.clear()
            app.capture.snip_translate(silent)
            qtbot.waitUntil(lambda: app.capture.session is None, timeout=2000)
            if grabbed:
                qtbot.waitUntil(lambda: bool(notes), timeout=2000)
            assert app.window.isVisible() is visible, (silent, grabbed, text)


def test_crashes_and_thread_exceptions_reach_the_log(monkeypatch, tmp_path, caplog):
    import faulthandler
    import gc
    import sys
    import threading

    from easydict_win import logs
    monkeypatch.setenv("EASYDICT_CONFIG_DIR", str(tmp_path))
    for name in ("excepthook", "unraisablehook"):
        monkeypatch.setattr(sys, name, getattr(sys, name))
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    logs.setup_logging(file_logging=False)

    def fail():
        raise ValueError("from a thread")

    t = threading.Thread(target=fail, name="worker-7")
    t.start()
    t.join()
    assert "uncaught exception in thread worker-7" in caplog.text and "from a thread" in caplog.text

    class Bad:
        def __repr__(self):
            return "the user's text"

        def __del__(self):
            raise ValueError("from __del__")

    Bad()
    gc.collect()
    assert "from __del__" in caplog.text and "the user's text" not in caplog.text

    was_enabled = faulthandler.is_enabled()
    crash_log = tmp_path / "logs" / "crash.log"
    try:
        file = logs.enable_crash_log()
        assert file is not None and faulthandler.is_enabled()
        faulthandler.dump_traceback(file, all_threads=False)
        file.close()
        assert "test_crashes_and_thread_exceptions" in crash_log.read_text("utf-8")
        caplog.clear()
        file = logs.enable_crash_log()        # the next start moves it into the log
        assert "previous run" in caplog.text and "test_crashes_and_thread_exceptions" in caplog.text
        assert crash_log.read_text("utf-8") == ""
        caplog.clear()
        file.close()
        logs.enable_crash_log().close()
        assert caplog.text == ""
    finally:
        faulthandler.disable()
        if was_enabled:
            faulthandler.enable(sys.__stderr__)
