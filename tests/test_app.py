"""Boot the complete application (regression: startup crash in apply_palette)."""

import pytest

from easydict_win.app import EasydictApp, image_to_png
from easydict_win.services import QueryResult


@pytest.fixture
def app(store, qtbot, qapp):
    store.settings.enabled_services = []
    store.settings.show_window_on_startup = False
    a = EasydictApp(qapp, store, background=True)
    yield a
    a.hotkeys.stop()
    a.watcher.stop()
    a.controller.shutdown()
    a.tray.hide()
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
    app.clipboard_translate()
    assert app.window.input.toPlainText() == "clipboard text"
    app.toggle_window()  # just activated -> hides
    app.handle_message("query:from another instance")
    assert app.window.input.toPlainText() == "from another instance"


def test_ocr_result_routing(app, qapp):
    app._ocr_done("recognised text", silent=True)
    assert qapp.clipboard().text() == "recognised text"
    app._ocr_done("shown text", silent=False)
    assert app.window.isVisible() and app.window.input.toPlainText() == "shown text"
    app._ocr_done(RuntimeError("boom"), silent=False)  # error path only notifies


def test_image_to_png_upscales_small_captures():
    from PySide6.QtGui import QImage
    small = QImage(50, 20, QImage.Format.Format_RGB32)
    small.fill(0xFFFFFF)
    png = image_to_png(small)
    big = QImage.fromData(png)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and big.width() == 100


def test_query_settings_change_detection():
    old = {"first_language": "zh-Hans", "theme": "light"}
    assert not EasydictApp._query_settings_changed(old, {**old, "theme": "dark"})
    assert EasydictApp._query_settings_changed(old, {**old, "first_language": "ja"})


def test_ocr_prefers_first_language(app, qtbot, monkeypatch):
    from PySide6.QtGui import QImage

    from easydict_win import app as app_module
    seen = []
    monkeypatch.setattr(app_module.ocr, "recognize",
                        lambda png, engine="auto", lang=None: seen.append((engine, lang)) or "文字")
    monkeypatch.setattr(app_module.ScreenshotSession, "start", lambda self: None)  # no real overlay
    app.store.settings.first_language = "ja"
    app.snip_translate(silent=True)
    img = QImage(200, 60, QImage.Format.Format_RGB32)
    img.fill(0xFFFFFF)
    app._snip.finished.emit(img)
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert seen == [("auto", "ja")]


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
    a.hotkeys.stop()
    a.tray.hide()


def test_background_message_does_not_show_window(app):
    app.handle_message("noop")
    assert not app.window.isVisible()
    app.handle_message("show")
    assert app.window.isVisible()
