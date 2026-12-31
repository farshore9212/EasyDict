import httpx
import respx

from easydict_win.query import QueryController
from easydict_win.services import QueryRequest, QueryResult
from easydict_win.services.base import Definition, Phonetic
from easydict_win.ui.markdown_fmt import render_result_html
from easydict_win.ui.query_window import QueryWindow
from easydict_win.ui.result_card import ResultCard
from easydict_win.ui.settings_dialog import SettingsDialog
from easydict_win.ui.theme import DARK, LIGHT, icon, stylesheet
from easydict_win.ui.tts import Speaker


def make_window(store, qtbot):
    ctrl = QueryController(store)
    w = QueryWindow(store, ctrl, Speaker(store.settings), LIGHT)
    qtbot.addWidget(w)
    return w, ctrl


@respx.mock
def test_query_flow(store, qtbot):
    store.settings.enabled_services = ["google", "youdao_dict", "deepl"]
    respx.get("https://translate.googleapis.com/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "你好"}], "src": "en"}))
    respx.get("https://dict.youdao.com/jsonapi").mock(return_value=httpx.Response(200, json={
        "ec": {"word": [{"usphone": "x", "trs": [{"tr": [{"l": {"i": ["int. 喂"]}}]}]}]}}))
    w, ctrl = make_window(store, qtbot)
    w.show()
    w.query("hello")
    assert set(w.cards) == {"google", "youdao_dict", "deepl"}
    qtbot.waitUntil(lambda: w.cards["google"].result is not None, timeout=5000)
    qtbot.waitUntil(lambda: w.cards["youdao_dict"].result is not None, timeout=5000)
    qtbot.waitUntil(lambda: w.cards["deepl"].status.text() == "失败", timeout=5000)
    assert "你好" in w.cards["google"].content.text()
    assert "英语 → 简体中文" in w.detected_label.text()
    # sentence: dictionary card disappears
    w.query("How are you doing today?")
    assert "youdao_dict" not in w.cards
    ctrl.shutdown()


def test_swap_and_collapse(store, qtbot):
    store.settings.enabled_services = []
    w, ctrl = make_window(store, qtbot)
    w.query("hello")
    w.swap_languages()
    assert w.languages.source == "zh-Hans" and w.languages.target == "en"
    card = ResultCard("google", "Google", LIGHT)
    qtbot.addWidget(card)
    seen = []
    card.toggled.connect(lambda sid, c: seen.append((sid, c)))
    card.toggle()
    assert seen == [("google", True)] and card.body.isHidden()


def test_render_result():
    r = QueryResult("x", translation="a<b\nc", definitions=[Definition("n.", "苹果")],
                    phonetics=[Phonetic("美", "/x/")], forms=[("复数", "apples")], tags=["CET4"])
    html = render_result_html(r, DARK)
    assert "a&lt;b<br>c" in html and "苹果" in html and "apples" in html and "CET4" in html


def test_settings_dialog_collect(store, qtbot):
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    dlg.general.first_lang.setCurrentIndex(dlg.general.first_lang.findData("ja"))
    dlg.services.editor("deepl").widgets["api_key"].setText("k:fx")
    s = dlg.collect()
    assert s is not None
    assert s.first_language == "ja"
    assert s.service_option("deepl", "api_key") == "k:fx"
    assert store.settings.first_language == "zh-Hans"  # original untouched until applied
    # duplicate hotkeys are rejected
    from PySide6.QtGui import QKeySequence
    dlg.hotkey_edits["snip_translate"].setKeySequence(QKeySequence("Ctrl+Alt+E"))
    assert dlg.collect() is None


def test_theme_assets():
    assert "QToolButton" in stylesheet(LIGHT)
    assert not icon("copy", "#000000").isNull()


def test_popup_button(qtbot):
    from easydict_win.ui.popup_button import PopupButton
    p = PopupButton(LIGHT)
    qtbot.addWidget(p)
    fired = []
    p.triggered.connect(lambda: fired.append(1))
    p.popup()
    assert p.isVisible()
    p._hover_timer.start()
    qtbot.waitUntil(lambda: fired == [1], timeout=2000)
    assert not p.isVisible()
    p.popup()
    p._hide_timer.start(30)
    qtbot.waitUntil(lambda: not p.isVisible(), timeout=2000)


def test_window_retry_and_expand_collapsed(store, qtbot, monkeypatch):
    store.settings.enabled_services = ["deepl", "baidu"]
    store.settings.collapsed_services = ["baidu"]
    w, ctrl = make_window(store, qtbot)
    calls = []
    real = ctrl.run_service
    monkeypatch.setattr(ctrl, "run_service", lambda sid, force=False: calls.append((sid, force)) or real(sid, force))
    w.query("hello")
    assert w.cards["baidu"].is_pending() and calls == [("deepl", False)]
    qtbot.waitUntil(lambda: w.cards["deepl"].status.text() == "失败", timeout=5000)
    w.cards["deepl"].retry.emit("deepl")
    assert calls[-1] == ("deepl", True)
    w.cards["baidu"].toggle()  # expand -> query now
    assert calls[-1] == ("baidu", False)
    assert not w.cards["baidu"].is_pending()
    ctrl.shutdown()


def test_in_app_shortcuts(store, qtbot, qapp, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QDesktopServices

    from easydict_win.ui.query_window import IN_APP_SHORTCUTS
    store.settings.enabled_services = []
    w, ctrl = make_window(store, qtbot)
    w.show()
    w.activateWindow()
    qtbot.waitUntil(w.isActiveWindow, timeout=2000)
    # every table entry is bound to an existing method
    assert set(w.shortcuts) == {m for _, _, m in IN_APP_SHORTCUTS}
    ctrl_mod = Qt.KeyboardModifier.ControlModifier
    shift_ctrl = ctrl_mod | Qt.KeyboardModifier.ShiftModifier

    w.query("hello")
    qtbot.keyClick(w.input, Qt.Key.Key_T, ctrl_mod)           # swap
    assert (w.languages.source, w.languages.target) == ("zh-Hans", "en")
    qtbot.keyClick(w.input, Qt.Key.Key_C, shift_ctrl)         # copy query
    assert qapp.clipboard().text() == "hello"
    qtbot.keyClick(w.input, Qt.Key.Key_P, ctrl_mod)           # pin
    assert w.pinned
    steps = []
    w.font_size_step.connect(steps.append)
    qtbot.keyClick(w.input, Qt.Key.Key_Equal, ctrl_mod)
    qtbot.keyClick(w.input, Qt.Key.Key_Minus, ctrl_mod)
    assert steps == [1, -1]
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    qtbot.keyClick(w.input, Qt.Key.Key_Return, ctrl_mod)       # search, not a query
    assert opened and opened[0].startswith("https://www.google.com/search?q=hello")
    qtbot.keyClick(w.input, Qt.Key.Key_K, ctrl_mod)           # clear input only
    assert w.input.toPlainText() == ""
    qtbot.keyClick(w.input, Qt.Key.Key_W, ctrl_mod)           # hide
    assert not w.isVisible()
    ctrl.shutdown()


def test_copy_first_result_skips_empty_cards(store, qtbot, qapp):
    store.settings.enabled_services = ["youdao_dict", "google"]
    w, ctrl = make_window(store, qtbot)
    req = ctrl.make_request("hello")
    ctrl.current_id, ctrl.current_request = 1, req
    w._on_started(1, req, ["youdao_dict", "google"], [])
    w._on_finished(1, "youdao_dict", QueryResult("youdao_dict"))            # empty
    w._on_finished(1, "google", QueryResult("google", translation="你好"))
    w.copy_first_result()
    assert qapp.clipboard().text() == "你好"


def test_font_size_step(store, qtbot, qapp):
    from easydict_win.app import EasydictApp
    store.settings.enabled_services = []
    store.settings.show_window_on_startup = False
    a = EasydictApp(qapp, store, background=True)
    start = store.settings.font_size
    a.step_font_size(1)
    assert store.settings.font_size == start + 1
    for _ in range(30):
        a.step_font_size(1)
    assert store.settings.font_size == 22
    a.hotkeys.stop()
    a.tray.hide()


def _md_blocks(md_text):
    """(text, list item number or None) for each block Qt builds from Markdown."""
    from PySide6.QtGui import QTextDocument
    doc = QTextDocument()
    doc.setMarkdown(md_text)
    out, block = [], doc.begin()
    while block.isValid():
        lst = block.textList()
        out.append((block.text().strip(), lst.itemNumber(block) + 1 if lst else None))
        block = block.next()
    return out


def test_markdown_line_breaks(qapp):
    from easydict_win.ui.markdown_fmt import markdown_with_line_breaks as md
    # dictionary-style lines keep their line breaks
    assert md("hello [həˈləʊ]\nint. 你好\nn. 招呼") == "hello [həˈləʊ]  \nint. 你好  \nn. 招呼"
    assert [t for t, _ in _md_blocks(md("hello [x]\nint. 你好\nn. 招呼"))] == ["hello [x]", "int. 你好", "n. 招呼"]
    # paragraphs and the last line are untouched
    assert md("a\n\nb") == "a\n\nb"
    # fenced code is left exactly as is
    code = "```\nx = 1\ny = 2\n```"
    assert md(code) == code
    # table rows are not broken
    table = "| a | b |\n|---|---|\n| 1 | 2 |"
    assert md(table) == table


def test_markdown_list_continuation_keeps_numbering(qapp):
    from easydict_win.ui.markdown_fmt import markdown_with_line_breaks as md
    text = "例句\n1. Can you translate this?\n   你能翻译这个吗？\n2. Second one\n   第二个"
    blocks = _md_blocks(md(text))
    assert blocks == [("例句", None), ("Can you translate this?", 1), ("你能翻译这个吗？", None),
                      ("Second one", 2), ("第二个", None)]


def test_ai_card_renders_markdown(qtbot):
    from PySide6.QtCore import Qt

    from easydict_win.ui.result_card import ResultCard
    ai = ResultCard("openai", "OpenAI", LIGHT, markdown=True)
    plain = ResultCard("google", "Google", LIGHT)
    qtbot.addWidget(ai)
    qtbot.addWidget(plain)
    text = "**你好**\nint. 喂"
    ai.set_partial(text)
    assert ai.content.textFormat() == Qt.TextFormat.MarkdownText
    ai.set_result(QueryResult("openai", translation=text), "zh-Hans")
    assert ai.content.textFormat() == Qt.TextFormat.MarkdownText
    ai._copy()
    from PySide6.QtGui import QGuiApplication
    assert QGuiApplication.clipboard().text() == text  # copy stays plain text
    ai.set_error("boom")                                  # errors are rich text again
    assert ai.content.textFormat() == Qt.TextFormat.RichText
    plain.set_result(QueryResult("google", translation="**x**"), "en")
    assert plain.content.textFormat() == Qt.TextFormat.RichText and "**x**" in plain.content.text()


def test_streamed_partials_are_coalesced_and_never_overwrite_the_result(qtbot, monkeypatch):
    from easydict_win.ui import result_card
    monkeypatch.setattr(result_card, "PARTIAL_MIN_INTERVAL", 0.3)
    card = ResultCard("openai", "OpenAI", LIGHT, markdown=True)
    qtbot.addWidget(card)
    card.set_partial("one")
    assert "one" in card.content.text()                       # the first one shows at once
    card.set_partial("one two")
    card.set_partial("one two three")
    assert card.content.text().strip() == "one"               # coalesced while rendering is paced
    qtbot.waitUntil(lambda: "three" in card.content.text(), timeout=2000)
    card.set_partial("one two three four")                    # pending again ...
    card.set_result(QueryResult("openai", translation="final"), "zh-Hans")
    qtbot.wait(500)                                           # ... and dropped by the result
    assert card.content.text().strip() == "final" and card.status.text() == ""
    card.set_loading()                                        # retry / next query: no pacing carried over
    card.set_partial("again")
    assert "again" in card.content.text()


def _settle(qtbot, qapp, ms=50):
    for _ in range(5):
        qapp.processEvents()
        qtbot.wait(ms // 5)


def test_auto_height_follows_content_up_to_cap(store, qtbot, qapp):
    store.settings.enabled_services = []
    store.settings.window_height = 600
    w, ctrl = make_window(store, qtbot)
    w.show_at(None)
    _settle(qtbot, qapp)
    empty_height = w.height()
    assert empty_height < 600                      # only input + language bar

    req = ctrl.make_request("hello")
    ctrl.current_id, ctrl.current_request = 1, req
    sids = ["google", "deepl", "baidu", "caiyun", "niutrans", "tencent", "azure"]
    w._on_started(1, req, sids, [])
    w._on_finished(1, "google", QueryResult("google", translation="短"))
    _settle(qtbot, qapp)
    assert empty_height < w.height() <= 600        # grew with the cards
    for sid in sids:
        w._on_finished(1, sid, QueryResult(sid, translation="很长的结果。" * 80))
    _settle(qtbot, qapp)
    assert w.height() == 600                       # capped

    # the user drags the size grip: that becomes the new cap
    w.resize(w.width(), 450)
    _settle(qtbot, qapp)
    assert w.height() == 450 and w._height_cap == 450
    w.hide()
    assert store.settings.window_height == 450     # the cap is what gets saved
    ctrl.shutdown()


def test_auto_height_can_be_disabled(store, qtbot, qapp):
    store.settings.enabled_services = []
    store.settings.window_height = 520
    store.settings.window_auto_height = False
    w, ctrl = make_window(store, qtbot)
    w.show_at(None)
    _settle(qtbot, qapp)
    assert w.height() == 520                       # fixed height
    store.settings.window_auto_height = True
    w.refresh_height()
    _settle(qtbot, qapp)
    assert w.height() < 520
    store.settings.window_auto_height = False
    w.refresh_height()
    assert w.height() == 520
    ctrl.shutdown()


def test_native_frame_path(store, qtbot, monkeypatch):
    """Windows 11 path (DWM mocked): no translucency, painted frame off, border follows theme."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor

    from easydict_win.platform import win32
    calls = []
    monkeypatch.setattr(win32, "supports_native_corners", lambda: True)
    monkeypatch.setattr(win32, "apply_native_frame", lambda hwnd, rgb=None: calls.append(rgb) or True)
    store.settings.enabled_services = []
    w, ctrl = make_window(store, qtbot)
    assert w.native_frame and not w.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert w.root.property("nativeFrame") is True
    w.show()
    assert calls == [QColor(LIGHT.border).getRgb()[:3]]
    w.apply_palette(DARK)
    assert calls[-1] == QColor(DARK.border).getRgb()[:3]
    ctrl.shutdown()


def test_painted_frame_fallback(store, qtbot, monkeypatch):
    """Windows 10 / non-Windows path (forced, so the test also holds on Windows 11 runners)."""
    from PySide6.QtCore import Qt

    from easydict_win.platform import win32
    monkeypatch.setattr(win32, "supports_native_corners", lambda: False)
    store.settings.enabled_services = []
    w, ctrl = make_window(store, qtbot)
    assert not w.native_frame and w.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert w.apply_native_frame() is False
    ctrl.shutdown()


def test_settings_test_button_uses_typed_proxy(store, qtbot, monkeypatch):
    from easydict_win.services.llm import ClaudeService
    from easydict_win.ui import settings_dialog
    seen = []
    real_build = settings_dialog.build_async_http_client

    def spy_build(proxy, timeout, transport=None):
        seen.append((proxy, timeout))
        return real_build("", timeout, transport)

    async def answer(self, req, ctx):
        return QueryResult("claude", translation="ok")

    monkeypatch.setattr(settings_dialog, "build_async_http_client", spy_build)
    monkeypatch.setattr(ClaudeService, "aquery", answer)
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    dlg.general.proxy.setText("127.0.0.1:7890")                    # typed, not saved yet
    editor = dlg.services.editor("claude")
    editor.widgets["api_key"].setText("k")
    editor.run_test()
    qtbot.waitUntil(lambda: editor.test_btn.isEnabled(), timeout=3000)
    assert seen == [("127.0.0.1:7890", store.settings.timeout)] and editor.test_result.text().startswith("✔")
    assert store.settings.proxy == ""                       # the real settings are untouched


# ---- regressions from the UI review ------------------------------------------
def test_width_only_resize_keeps_height_cap(store, qtbot, qapp):
    store.settings.enabled_services = []
    store.settings.window_height = 560
    w, ctrl = make_window(store, qtbot)
    w.show_at(None)
    _settle(qtbot, qapp)
    assert w.height() < 560                         # shrunk to the (empty) content
    w.resize(w.width() + 80, w.height())            # user widens it with the size grip
    _settle(qtbot, qapp)
    assert w._height_cap == 560
    w.hide()
    assert store.settings.window_height == 560
    ctrl.shutdown()


def test_clamp_keeps_title_bar_on_screen(store, qtbot, qapp):
    from PySide6.QtCore import QPoint
    store.settings.window_auto_height = False
    w, ctrl = make_window(store, qtbot)
    area = (w.screen() or qapp.primaryScreen()).availableGeometry()
    w.resize(w.width(), area.height() + 300)        # taller than the work area
    p = w._clamp(QPoint(area.left() + 10, area.top() + 50))
    assert p.y() == area.top()
    ctrl.shutdown()


def test_input_height_follows_font(store, qtbot, qapp):
    from PySide6.QtGui import QFont
    w, ctrl = make_window(store, qtbot)
    before = w.input.height()
    f = QFont(w.input.font())
    f.setPixelSize(30)
    w.input.setFont(f)                              # like Ctrl+= / a stylesheet font change
    qapp.processEvents()
    assert w.input.height() > before + 10
    ctrl.shutdown()


def test_markdown_links_open_only_web_urls(qtbot, monkeypatch):
    from PySide6.QtGui import QDesktopServices

    from easydict_win.ui.result_card import ResultCard
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    card = ResultCard("openai", "OpenAI", LIGHT, markdown=True)
    qtbot.addWidget(card)
    card.content.linkActivated.emit("https://example.com/a")
    card.content.linkActivated.emit("file:///C:/Windows/system32/calc.exe")
    assert opened == ["https://example.com/a"]


def test_popup_timeout_not_shortened_by_leave(qtbot):
    from easydict_win.ui.popup_button import POPUP_TIMEOUT_MS, PopupButton
    p = PopupButton(LIGHT)
    qtbot.addWidget(p)
    p.popup()
    p.leaveEvent(None)                              # mouse passed over without triggering
    p.hide()
    p.popup()
    assert p._hide_timer.interval() == POPUP_TIMEOUT_MS


def test_closing_a_screenshot_overlay_ends_the_session(qtbot, qapp):
    from easydict_win.ui.screenshot import ScreenshotSession
    session = ScreenshotSession()
    ended = []
    session.cancelled.connect(lambda: ended.append("cancelled"))
    session.finished.connect(lambda img: ended.append("finished"))
    session.start()
    assert session.overlays
    session.overlays[0].close()                     # e.g. Alt+F4
    qapp.processEvents()
    assert ended == ["cancelled"] and session.overlays == []


def _md_text(md_text):
    from PySide6.QtGui import QTextDocument

    from easydict_win.ui.markdown_fmt import markdown_with_line_breaks
    doc = QTextDocument()
    doc.setMarkdown(markdown_with_line_breaks(md_text))
    return doc.toPlainText()


def test_markdown_keeps_angle_bracket_text(qapp):
    """Qt's Markdown importer treats raw HTML as markup: tags vanished and swallowed the rest."""
    assert _md_text('使用 <input> 元素和 <div class="a">容器</div> 结束') == '使用 <input> 元素和 <div class="a">容器</div> 结束'
    assert _md_text("泛型 List<String> 和 Map<K, V>") == "泛型 List<String> 和 Map<K, V>"
    assert _md_text("<script>alert(1)</script> 之后的文字") == "<script>alert(1)</script> 之后的文字"
    assert _md_text("a < b 且 c > d") == "a < b 且 c > d"
    # code keeps its exact text (entities are literal inside code)
    assert _md_text("行内代码 `<div>` 保持") == "行内代码 <div> 保持"
    assert _md_text("```\n<html>\n</html>\n```") == "<html>\n</html>"
    # autolinks still work; images are not loaded (no object-replacement character)
    assert _md_text("见 <https://example.com> 链接") == "见 https://example.com 链接"
    assert "￼" not in _md_text("图 ![x](file:///etc/hostname) 与 <img src='file:///etc/passwd'>")


def test_tts_falls_back_to_system_voice_when_online_audio_fails(settings, monkeypatch):
    sp = Speaker(settings)
    spoken = []
    monkeypatch.setattr(sp, "play_url", lambda url: True)          # "started", then fails asynchronously
    monkeypatch.setattr(sp, "speak_system", lambda text, lang: spoken.append((text, lang)))
    sp.speak("hello", "en")
    assert spoken == []
    sp._on_media_error()                                           # QMediaPlayer.errorOccurred
    assert spoken == [("hello", "en")]
    sp._on_media_error()                                           # a second error does not repeat it
    assert len(spoken) == 1
    sp.speak("bye", "en")
    sp.stop()                                                      # the user stopped playback: no fallback
    sp._on_media_error()
    assert len(spoken) == 1


def test_redetected_language_updates_label_without_requery(store, qtbot):
    import httpx
    import respx
    store.settings.enabled_services = ["google"]
    w, ctrl = make_window(store, qtbot)
    started = []
    ctrl.started.connect(lambda *a: started.append(1))
    with respx.mock:
        # offline guess for "no problem at all" is Spanish; Google says English -> same target (zh-Hans)
        respx.get("https://translate.googleapis.com/translate_a/single").mock(
            return_value=httpx.Response(200, json={"sentences": [{"trans": "没问题"}], "src": "en"}))
        w.query("no problem at all")
        assert "西班牙语" in w.detected_label.text()
        qtbot.waitUntil(lambda: "英语 → 简体中文" in w.detected_label.text(), timeout=5000)
    assert len(started) == 1                                        # corrected in place, no second query
    assert w._last_request.detected == "en" and ctrl.current_request.detected == "en"
    assert "没问题" in w.cards["google"].content.text()
    ctrl.shutdown()


def test_rapidocr_only_offered_when_installed(store, qtbot, monkeypatch):
    from easydict_win.platform import ocr
    monkeypatch.setattr(ocr, "rapidocr_installed", lambda: False)      # like the packaged app
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    assert dlg.general.ocr.findData("rapidocr") == -1
    monkeypatch.setattr(ocr, "rapidocr_installed", lambda: True)
    dlg2 = SettingsDialog(store.settings)
    qtbot.addWidget(dlg2)
    assert dlg2.general.ocr.findData("rapidocr") != -1


def test_settings_ocr_language_choices(qtbot, store, monkeypatch):
    from easydict_win.platform import ocr
    from easydict_win.ui.settings_dialog import SettingsDialog
    from easydict_win.ui.settings_general import ocr_language_choices
    monkeypatch.setattr(ocr, "windows_ocr_languages", lambda: ["en-US", "zh-Hans-CN"])
    choices = ocr_language_choices("auto")
    assert [v for v, _ in choices] == ["auto", "en-US", "zh-Hans-CN"]
    assert "中文" in choices[2][1] and choices[2][1].endswith("(zh-Hans-CN)")
    # a recognizer that is no longer installed stays selectable until the user changes it
    assert ocr_language_choices("ja")[-1] == ("ja", "ja（未安装）")
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    dlg.general.ocr_language.setCurrentIndex(dlg.general.ocr_language.findData("zh-Hans-CN"))
    dlg.general.checks["ocr_merge_lines"].setChecked(False)
    s = dlg.collect()
    assert s.ocr_language == "zh-Hans-CN" and s.ocr_merge_lines is False


def test_settings_add_and_remove_custom_services(qtbot, store):
    from PySide6.QtCore import Qt
    store.settings.collapsed_services = ["custom_openai:2"]
    store.settings.service_order.append("custom_openai:2")
    store.settings.service_options["custom_openai:2"] = {"name": "Old one", "base_url": "https://old.host/v1"}
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    assert "custom_openai:2" in dlg.services._service_items
    sid = dlg.services.add_custom_service("Groq", "https://api.groq.com/openai/v1")
    assert sid == "custom_openai:3"
    item = dlg.services.service_list.currentItem()
    assert item.text() == "Groq" and item.checkState() == Qt.CheckState.Checked
    assert dlg.services.remove_custom_btn.isEnabled()
    editor = dlg.services.editor(sid)
    assert editor.widgets["base_url"].text() == "https://api.groq.com/openai/v1"
    editor.widgets["name"].setText("My Groq")                   # the list follows the typed name
    assert item.text() == "My Groq"
    editor.widgets["model"].setCurrentText("some-model")
    editor.widgets["api_key"].setText("gsk")
    # remove the older instance; built-in services cannot be removed
    dlg.services.service_list.setCurrentItem(next(dlg.services.service_list.item(i) for i in range(dlg.services.service_list.count())
                                         if dlg.services.service_list.item(i).data(Qt.ItemDataRole.UserRole) == "custom_openai:2"))
    dlg.services.remove_current_service()
    dlg.services.service_list.setCurrentRow(0)
    assert not dlg.services.remove_custom_btn.isEnabled()
    count = dlg.services.service_list.count()
    dlg.services.remove_current_service()
    assert dlg.services.service_list.count() == count
    s = dlg.collect()
    assert "custom_openai:2" not in s.service_order and "custom_openai:2" not in s.service_options
    assert s.collapsed_services == []
    assert sid in s.service_order and sid in s.enabled_services
    # only what differs from the defaults is stored (so later versions can change the defaults)
    assert s.service_options[sid] == {
        "name": "My Groq", "api_key": "gsk", "base_url": "https://api.groq.com/openai/v1", "model": "some-model"}
    assert "openai" not in s.service_options and "google" not in s.service_options
    # a new one does not reuse the id that was removed in this session
    assert dlg.services.add_custom_service("", "") == "custom_openai:4"


def test_cards_use_the_custom_service_name(qtbot, store):
    ctrl = QueryController(store)
    win = QueryWindow(store, ctrl, Speaker(store.settings), LIGHT)
    qtbot.addWidget(win)
    store.settings.service_options["custom_openai:2"] = {"name": "Groq"}
    req = ctrl.make_request("hello")
    win._on_started(1, req, ["custom_openai:2", "google"], [])
    assert win.cards["custom_openai:2"].name_label.text() == "Groq"
    assert win.cards["custom_openai:2"].markdown and not win.cards["google"].markdown
    store.settings.service_options["custom_openai:2"]["name"] = "Groq 2"     # renamed in the settings
    win._on_started(2, req, ["custom_openai:2", "google"], [])
    assert win.cards["custom_openai:2"].name_label.text() == "Groq 2"
    ctrl.shutdown()


def test_query_window_star_and_history_shortcut(qtbot, store):
    from PySide6.QtCore import Qt

    from easydict_win.history import HistoryRecorder, HistoryStore
    ctrl = QueryController(store)
    win = QueryWindow(store, ctrl, Speaker(store.settings), LIGHT)
    qtbot.addWidget(win)
    history = HistoryStore(None)
    win.recorder = HistoryRecorder(store, history, ctrl)
    win.toggle_favorite()                                    # nothing queried yet: no-op
    assert history.count() == 0
    req = ctrl.make_request("hello")
    win.set_text("hello")
    ctrl.started.emit(1, req, [], [])
    assert not win.favorite
    win.favorite_btn.click()
    assert win.favorite and history.find("hello", req.target).favorite
    assert win.favorite_btn.property("edIconName") == "star-filled"
    win.apply_palette(DARK)                                  # the theme change keeps the filled star
    assert win.favorite_btn.property("edIconName") == "star-filled"
    ctrl.started.emit(2, ctrl.make_request("other"), [], [])
    assert not win.favorite                                  # another query: not starred
    ctrl.started.emit(3, req, [], [])
    assert win.favorite                                      # back to the starred one
    win.input.setPlainText("edited but not queried")
    win.toggle_favorite()                                    # the star belongs to the query on screen
    assert history.find("hello", req.target).favorite
    win.clear()
    assert not win.favorite
    opened = []
    win.open_history.connect(lambda: opened.append(1))
    win.show()
    win.activateWindow()
    qtbot.waitUntil(win.isActiveWindow, timeout=2000)
    qtbot.keyClick(win.input, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
    win.history_btn.click()
    assert len(opened) == 2
    win.query = lambda text: None
    win.set_text("hello")
    ctrl.started.emit(4, req, [], [])
    qtbot.keyClick(win.input, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)   # Ctrl+D: unstar
    assert not win.favorite and not history.find("hello", req.target).favorite
    ctrl.shutdown()


def test_stylesheet_styles_history_window_and_tree():
    from easydict_win.ui.theme import stylesheet
    qss = stylesheet(DARK)
    assert "#HistoryWindow" in qss
    assert "QTreeWidget {" in qss and "alternate-background-color" in qss
    assert "QHeaderView::section" in qss


def test_tts_system_mode_never_uses_online_audio_url_and_sync_error_falls_back(settings, monkeypatch):
    sp = Speaker(settings)
    played, spoken = [], []
    settings.tts_engine = "system"
    monkeypatch.setattr(sp, "play_url", lambda url: played.append(url) or True)
    monkeypatch.setattr(sp, "speak_system", lambda text, lang: spoken.append((text, lang)))
    sp.speak("hello", "en", audio_url="https://dict.youdao.com/dictvoice?audio=hello")
    assert played == [] and spoken == [("hello", "en")]

    # Synchronous error inside play_url must still fall back to system voice
    settings.tts_engine = "youdao"
    spoken.clear()

    def sync_fail(url):
        sp._on_media_error()
        return True

    monkeypatch.setattr(sp, "play_url", sync_fail)
    sp.speak("hello", "en")
    assert spoken == [("hello", "en")]


def test_hidden_window_skips_auto_copy_and_auto_play(store, qtbot, monkeypatch):
    from PySide6.QtGui import QGuiApplication

    from easydict_win.services import Definition, Phonetic
    store.settings.auto_copy_first_result = True
    store.settings.auto_play_word_audio = True
    w, ctrl = make_window(store, qtbot)
    spoken = []
    monkeypatch.setattr(w.speaker, "speak", lambda *a: spoken.append(a))
    QGuiApplication.clipboard().setText("keep-me")
    req = ctrl.make_request("hello")
    ctrl.current_id, ctrl.current_request = 1, req
    w._on_started(1, req, ["youdao_dict"], [])
    w.hide()
    res = QueryResult("youdao_dict", word="hello",
                      phonetics=[Phonetic("美", "/həˈloʊ/", "https://example.com/a.mp3", speak_text="hello")],
                      definitions=[Definition("int.", "你好")])
    w._on_finished(1, "youdao_dict", res)
    assert QGuiApplication.clipboard().text() == "keep-me" and spoken == []

    # When visible, even a definitions-only result (no translation) is auto-copied
    w.show()
    w._on_finished(1, "youdao_dict", res)
    assert QGuiApplication.clipboard().text() == "int. 你好" and len(spoken) == 1
    ctrl.shutdown()


def test_phonetics_only_card_and_size_grip_drag_cap(store, qtbot):
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QResizeEvent

    from easydict_win.services import Phonetic
    w, ctrl = make_window(store, qtbot)
    w.show()
    req = ctrl.make_request("hello")
    ctrl.current_id, ctrl.current_request = 1, req
    w._on_started(1, req, ["youdao_dict", "google"], [])
    w._on_finished(1, "youdao_dict", QueryResult("youdao_dict", phonetics=[Phonetic("音标", "/həˈloʊ/")]))
    assert not w.cards["youdao_dict"].copy_btn.isVisible()
    w._on_finished(1, "google", QueryResult("google", translation="你好"))
    assert w.first_result_card().result.copy_text() == "你好"

    # A size-grip drag updates _height_cap even while a LayoutRequest (_fit_pending) is queued
    w._fit_pending = True
    w._grip_held = True
    w.resize(w.width(), 420)
    w.resizeEvent(QResizeEvent(QSize(w.width(), 420), QSize(w.width(), 300)))
    assert w._height_cap == 420
    w._grip_held = False
    ctrl.shutdown()


def test_markdown_hardened_fences_code_spans_and_images(qapp):
    # Inline triple-backtick code span at start of line must not open a fence
    text = "```inline```\n<script>alert(1)</script> visible"
    assert "<script>alert(1)</script> visible" in _md_text(text)
    # 4-backtick outer fence is not closed by inner 3-backtick or ~~~ fences
    nested = "````markdown\n```\n<tag>\n```\n~~~\n````\n<after>"
    rendered = _md_text(nested)
    assert "<tag>" in rendered and "<after>" in rendered
    # Unclosed 2-backtick span must not pair with a single backtick and skip HTML escaping
    assert "<input>" in _md_text("``<input>` tail")
    # Already-escaped image syntax stays escaped (no local image load / object replacement char)
    assert "￼" not in _md_text(r"\![x](file:///etc/passwd) and \\![y](file:///etc/hosts)")


def test_settings_hotkey_tab_switch_dedup_html_escape_and_deleted_editor(qtbot, store):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeySequence
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    dlg.tabs.setCurrentIndex(0)
    # Equivalent hotkeys (Ctrl+Shift+1 vs Ctrl+Shift+!) fail validation and jump to Hotkeys tab
    dlg.hotkey_edits["input_translate"].setKeySequence(QKeySequence("Ctrl+Shift+1"))
    dlg.hotkey_edits["select_translate"].setKeySequence(QKeySequence("Ctrl+Shift+!"))
    assert dlg.collect() is None
    assert dlg.tabs.currentIndex() == 1
    assert dlg.hotkey_status.text()

    # Custom service names are HTML-escaped; test_result is PlainText; _test_done survives deletion
    sid = dlg.services.add_custom_service("<b>Groq</b>", "https://api.groq.com/openai/v1")
    editor = dlg.services.editor(sid)
    assert "&lt;b&gt;Groq&lt;/b&gt;" in editor.title.text()
    assert editor.test_result.textFormat() == Qt.TextFormat.PlainText
    editor.widgets["name"].setText("A < B")
    assert "A &lt; B" in editor.title.text()
    editor.deleteLater()
    qtbot.wait(10)
    editor._test_done("ok", True)  # must not raise RuntimeError


def test_markdown_indented_paragraph_continuation_escapes_html(qapp):
    # A 4-space indented line immediately following a paragraph is a continuation, not code,
    # so raw HTML tags on it must still be neutralized.
    text = "First line\n    <script>x</script> kept"
    rendered = _md_text(text)
    assert "<script>x</script> kept" in rendered
    # After a blank line, a 4-space indented code block stays literal (no double-escaping)
    code_block = "Intro\n\n    List<String> x;"
    assert "List<String> x;" in _md_text(code_block)


def test_ai_card_keeps_retry_button_and_blocks_non_http_links(qtbot, monkeypatch):
    from PySide6.QtGui import QDesktopServices

    from easydict_win.ui.result_card import ResultCard
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)

    ai_card = ResultCard("openai", "OpenAI", LIGHT, markdown=True)
    qtbot.addWidget(ai_card)
    ai_card.set_result(QueryResult("openai", translation="你好", link="file:///etc/passwd"), "zh-Hans")
    assert not ai_card.retry_btn.isHidden()
    ai_card._open_link()
    assert opened == []

    ai_card.set_result(QueryResult("openai", translation="你好", link="https://example.com"), "zh-Hans")
    ai_card._open_link()
    assert opened == ["https://example.com"]

    dict_card = ResultCard("google", "Google", LIGHT, markdown=False)
    qtbot.addWidget(dict_card)
    dict_card.set_result(QueryResult("google", translation="你好"), "zh-Hans")
    assert dict_card.retry_btn.isHidden()


def test_settings_lazy_editors_and_enable_checkbox_sync(qtbot, store):
    from PySide6.QtCore import Qt
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    # Only the initially selected row's editor is created on open
    assert len(dlg.services._editors) == 1
    assert "openai" in dlg.services._service_items

    # Accessing openai creates it with enable_check matching the list item
    ed = dlg.services.editor("openai")
    row = next(i for i in range(dlg.services.service_list.count())
               if dlg.services.service_list.item(i).data(Qt.ItemDataRole.UserRole) == "openai")
    item = dlg.services.service_list.item(row)
    assert ed.enable_check.isChecked() == (item.checkState() == Qt.CheckState.Checked)

    # Toggling the editor checkbox updates the list item
    ed.enable_check.setChecked(True)
    assert item.checkState() == Qt.CheckState.Checked
    # Toggling the list item updates the editor checkbox
    item.setCheckState(Qt.CheckState.Unchecked)
    assert not ed.enable_check.isChecked()
    # WindowStaysOnTopHint is not set so users can switch to a browser for API keys
    assert not (dlg.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)


def test_auto_copy_follows_service_order_and_auto_play_falls_back_without_audio_url(store, qtbot, monkeypatch):
    from PySide6.QtGui import QGuiApplication

    from easydict_win.services import Phonetic
    store.settings.auto_copy_first_result = True
    store.settings.auto_play_word_audio = True
    w, ctrl = make_window(store, qtbot)
    w.show()
    spoken = []
    monkeypatch.setattr(w.speaker, "speak", lambda *a: spoken.append(a))
    QGuiApplication.clipboard().setText("initial")
    req = ctrl.make_request("hello")
    ctrl.current_id, ctrl.current_request = 1, req
    w._on_started(1, req, ["youdao_dict", "google"], [])

    # Second service finishes first -> waits for #1 service
    w._on_finished(1, "google", QueryResult("google", translation="谷歌结果"))
    assert QGuiApplication.clipboard().text() == "initial"
    # First service finishes with a phonetic that has no audio_url -> copies #1 and speaks via TTS fallback
    w._on_finished(1, "youdao_dict", QueryResult(
        "youdao_dict", word="hello", translation="有道结果",
        phonetics=[Phonetic("音标", "/həˈloʊ/", "", lang="en", speak_text="hello")]))
    assert QGuiApplication.clipboard().text() == "有道结果"
    assert spoken == [("hello", "en", "")]

    # If #1 fails, #2 is copied automatically
    ctrl.current_id = 2
    QGuiApplication.clipboard().setText("initial2")
    w._on_started(2, req, ["youdao_dict", "google"], [])
    w._on_finished(2, "google", QueryResult("google", translation="备选结果"))
    assert QGuiApplication.clipboard().text() == "initial2"
    w._on_failed(2, "youdao_dict", "err")
    assert QGuiApplication.clipboard().text() == "备选结果"
    ctrl.shutdown()


def test_popup_button_and_query_window_clamp_near_screen_edges(store, qtbot, qapp, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QCursor

    from easydict_win.ui.popup_button import SIZE, PopupButton
    area = qapp.primaryScreen().availableGeometry()
    popup = PopupButton(LIGHT)
    qtbot.addWidget(popup)
    # Cursor near bottom-right corner: popup stays inside availableGeometry
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda: QPoint(area.right() - 2, area.bottom() - 2)))
    popup.popup()
    assert area.left() <= popup.x() <= area.right() - SIZE + 1
    assert area.top() <= popup.y() <= area.bottom() - SIZE + 1

    # QueryWindow flips left/above when cursor is near bottom-right corner
    w, ctrl = make_window(store, qtbot)
    w.resize(300, 200)
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda: QPoint(area.right() - 10, area.bottom() - 10)))
    w.show_near_cursor()
    assert w.x() < area.right() - 10 and w.y() < area.bottom() - 10
    assert w.x() >= area.left() and w.y() >= area.top()
    ctrl.shutdown()


def test_result_view_incremental_markdown_streaming_speed_and_wheel_propagation(qtbot, qapp):
    import time

    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    card = ResultCard("openai", "OpenAI", LIGHT, markdown=True)
    qtbot.addWidget(card)
    card.resize(400, 300)
    card.show()
    qapp.processEvents()

    # Build ~18K Markdown document with headings, paragraphs, code fences, and lists
    sections = [
        f"### Section {i}\n\nParagraph {i} with **bold**, `code`, and <tag>.\nSecond line.\n\n- item a\n- item b"
        for i in range(95)
    ]
    full = "\n\n".join(sections)
    split = full.rfind("\n\n### Section 94")
    card.content.set_streaming_markdown(full[:split])
    tail = full[split:]

    start = time.perf_counter()
    steps = 0
    for k in range(15, len(tail) + 1, 15):
        card.content.set_streaming_markdown(full[:split + k])
        steps += 1
    avg_ms = (time.perf_counter() - start) * 1000 / steps
    # Old QLabel re-parsed & re-laid out the whole 18K doc (~120 ms/update); incremental stays < 15 ms even on slow CI
    assert avg_ms < 15.0, f"incremental streaming too slow: {avg_ms:.2f} ms/update"
    assert "Section 0" in card.content.toPlainText() and "Section 94" in card.content.toPlainText()
    assert "<tag>" in card.content.toPlainText()

    # Wheel events arriving on ResultView's viewport must pass all the way to a parent QScrollArea
    from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.resize(400, 240)
    qtbot.addWidget(sa)
    holder = QWidget()
    lay = QVBoxLayout(holder)
    lay.addWidget(card)
    sa.setWidget(holder)
    sa.show()
    qapp.processEvents()
    assert sa.verticalScrollBar().maximum() > 0
    w_target: QWidget | None = card.content.viewport()
    while w_target is not None:
        ev = QWheelEvent(
            QPointF(20, 20), QPointF(20, 20), QPoint(0, 0), QPoint(0, -240),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
        )
        qapp.sendEvent(w_target, ev)
        if ev.isAccepted():
            break
        w_target = w_target.parentWidget()
    assert sa.verticalScrollBar().value() > 0


def test_query_window_screen_none_swap_guard_empty_hint_and_collapse_flag(store, qtbot, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication

    store.settings.enabled_services = []
    w, ctrl = make_window(store, qtbot)
    try:
        # No screens available (e.g. RDP disconnect): _clamp, height_limit, show_at must not raise
        monkeypatch.setattr(QGuiApplication, "screenAt", staticmethod(lambda _p: None))
        monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: None))
        monkeypatch.setattr(w, "screen", lambda: None)
        assert w._clamp(QPoint(10, 20)) == QPoint(10, 20)
        assert w.height_limit() >= 200
        w.show_at(None)

        # swap_languages ignores unknown language codes instead of selecting index -1
        from easydict_win.services import QueryRequest
        w._last_request = QueryRequest("x", "auto", "zh-Hans", "xx-unknown")
        w.swap_languages()
        assert w.languages.source_combo.currentIndex() >= 0 and w.languages.target_combo.currentIndex() >= 0

        # Empty-service hint survives redetected emitted after services_updated
        req = QueryRequest("hi", "auto", "zh-Hans", "en")
        ctrl.current_id, ctrl.current_request = 1, req
        w._on_services_updated(1, req, [], [], [])
        assert w.empty_state.button.isVisibleTo(w)
        w._on_redetected(1, req)
        assert w.empty_state.button.isVisibleTo(w)

        # Collapsing a card when skip_collapsed_services=False must not cancel the in-flight service
        store.settings.skip_collapsed_services = False
        cancelled = []
        monkeypatch.setattr(ctrl, "cancel_service", lambda sid: cancelled.append(sid) or True)
        w._on_started(2, req, ["google"], [])
        w.cards["google"].toggle()
        assert cancelled == [] and not w.cards["google"].is_pending()
    finally:
        ctrl.shutdown()


def test_speaker_clears_fallback_on_playback_and_settings_done_cancels_test(settings, store, qtbot):
    from types import SimpleNamespace

    try:
        from PySide6.QtMultimedia import QMediaPlayer
        playing: object = QMediaPlayer.PlaybackState.PlayingState
        loaded: object = QMediaPlayer.MediaStatus.LoadedMedia
    except ImportError:
        playing = SimpleNamespace(name="PlayingState")
        loaded = SimpleNamespace(name="LoadedMedia")

    sp = Speaker(settings)
    spoken = []
    sp.speak_system = lambda text, lang: spoken.append((text, lang))  # type: ignore[method-assign]
    sp._fallback = ("hello", "en")
    sp._on_playback_state(playing)
    sp._on_media_error()
    assert spoken == []

    sp._fallback = ("world", "en")
    sp._on_media_status(loaded)
    sp._on_media_error()
    assert spoken == []

    from easydict_win.services.base import CancelEvent
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    ed = dlg.services.editor("google")
    cancel = CancelEvent()
    ed._test_cancel = cancel
    dlg.reject()
    assert cancel.is_set()


def test_crlf_fenced_code_closes_and_neutralizes_following_html_and_images():
    from easydict_win.ui.markdown_fmt import markdown_with_line_breaks
    src = "```python\r\nx = 1\r\n```\r\n<script>alert(1)</script>\r\n![img](file:///etc/passwd)"
    out = markdown_with_line_breaks(src)
    assert "\r" not in out
    assert "&lt;script>alert(1)&lt;/script>" in out
    assert "\\![img](file:///etc/passwd)" in out


def test_streaming_markdown_scratch_link_color_and_incremental_set_result(qtbot):
    from PySide6.QtGui import QTextCursor

    card = ResultCard("openai", "OpenAI", LIGHT, markdown=True)
    qtbot.addWidget(card)
    assert LIGHT.accent in card.content._scratch.defaultStyleSheet()
    card.set_palette(DARK)
    assert DARK.accent in card.content._scratch.defaultStyleSheet()

    # Stream two paragraphs so the first is committed; user selects text in paragraph 1
    first = "First paragraph with [link](https://example.com)."
    second = "Second paragraph."
    card.content.set_streaming_markdown(f"{first}\n\n{second}")
    cur = card.content.textCursor()
    cur.setPosition(0)
    cur.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
    card.content.setTextCursor(cur)
    assert card.content.textCursor().selectedText() == "First"

    # Identical final result finishes incrementally (0 ms, selection intact) and leaves streaming mode
    card.set_result(QueryResult("openai", translation=f"{first}\n\n{second}"), "zh-Hans")
    assert card.content.textCursor().selectedText() == "First"
    assert not card.content._streaming

    # Reference link definitions fall back to full document re-parse so links resolve
    ref_md = "See [ref] above.\n\n[ref]: https://example.com"
    card.content.set_streaming_markdown(ref_md)
    card.set_result(QueryResult("openai", translation=ref_md), "zh-Hans")
    assert "https://example.com" in card.content.toHtml()


def test_screenshot_session_emits_cancelled_when_no_screens(monkeypatch):
    from PySide6.QtGui import QGuiApplication

    from easydict_win.ui.screenshot import ScreenshotSession

    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: []))
    session = ScreenshotSession()
    ended = []
    session.cancelled.connect(lambda: ended.append("cancelled"))
    session.start()
    assert ended == ["cancelled"] and session.overlays == []


def test_service_editor_cancel_button_aborts_slow_async_test(store, qtbot):
    import socket
    import threading

    from easydict_win.net import AsyncLoopThread

    accepted = threading.Event()
    release = threading.Event()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    def serve() -> None:
        try:
            conn, _ = srv.accept()
            accepted.set()
            release.wait(10)
            conn.close()
        except OSError:
            pass

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    runner = AsyncLoopThread(name="test-settings-io")
    try:
        store.settings.set_service_option("ollama", "base_url", f"http://127.0.0.1:{port}/v1")
        dlg = SettingsDialog(store.settings, async_runner=runner)
        qtbot.addWidget(dlg)
        dlg.general.popup_ignored_apps.setText("WindowsTerminal.exe, mstsc.exe; WindowsTerminal.exe")
        assert dlg.collect().popup_ignored_apps == ["WindowsTerminal.exe", "mstsc.exe"]

        ed = dlg.services.editor("ollama")
        ed.run_test()
        assert not ed.test_btn.isEnabled() and not ed.cancel_test_btn.isHidden()
        assert accepted.wait(5), "async test never connected to slow server"
        ed.cancel_test_btn.click()
        assert ed.test_btn.isEnabled() and ed.cancel_test_btn.isHidden()
        assert ed.test_result.text() == ""
    finally:
        release.set()
        srv.close()
        runner.shutdown()
        t.join(2)


def test_query_window_clamp_prefers_center_screen(store, qtbot, monkeypatch):
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QGuiApplication

    class FakeScreen:
        def __init__(self, rect: QRect) -> None:
            self._rect = rect

        def availableGeometry(self) -> QRect:
            return self._rect

    left = FakeScreen(QRect(0, 0, 1920, 1040))
    right = FakeScreen(QRect(1920, 0, 1920, 1040))

    def fake_screen_at(pt: QPoint):
        if left.availableGeometry().contains(pt):
            return left
        if right.availableGeometry().contains(pt):
            return right
        return None

    monkeypatch.setattr(QGuiApplication, "screenAt", staticmethod(fake_screen_at))
    w, ctrl = make_window(store, qtbot)
    try:
        w.resize(420, 300)
        # Top-left x=1850 is on left monitor, but center x=2060 is on right monitor -> clamps onto right monitor
        clamped = w._clamp(QPoint(1850, 100))
        assert clamped.x() == 1920 and clamped.y() == 100
    finally:
        ctrl.shutdown()


def test_history_window_coalesces_burst_live_refreshes_with_leading_edge(qtbot, monkeypatch):
    from easydict_win.history import HistoryStore
    from easydict_win.ui.history_window import HistoryWindow

    h = HistoryStore(None)
    h.add("hello", "en", "zh-Hans")
    win = HistoryWindow(h)
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)

    calls = 0
    orig_refresh = win.refresh

    def spy_refresh() -> None:
        nonlocal calls
        calls += 1
        orig_refresh()

    monkeypatch.setattr(win, "refresh", spy_refresh)
    for _ in range(5):
        win.refresh_if_visible()
    assert calls == 1  # leading edge ran synchronously once; 4 follow-up bursts coalesced
    qtbot.waitUntil(lambda: calls == 2, timeout=1500)
    win.close()
    h.close()


def test_speaker_caches_tts_locales_and_detaches_media_before_buffer_release(settings):
    from PySide6.QtCore import QLocale

    sp = Speaker(settings)

    class FakeTTS:
        def __init__(self) -> None:
            self.locale_queries = 0
            self.said: list[str] = []

        def availableLocales(self):
            self.locale_queries += 1
            return [QLocale("en_US")]

        def setLocale(self, _loc) -> None:
            pass

        def say(self, text: str) -> None:
            self.said.append(text)

        def stop(self) -> None:
            pass

    fake_tts = FakeTTS()
    sp._tts = fake_tts
    sp.speak_system("one", "en")
    sp.speak_system("two", "en")
    assert fake_tts.locale_queries == 1 and fake_tts.said == ["one", "two"]

    events: list[str] = []

    class FakePlayer:
        def stop(self) -> None:
            events.append("stop")

        def setSource(self, _url) -> None:
            events.append("clear_source")

        def setSourceDevice(self, _buf, _url) -> None:
            events.append("set_device")

        def play(self) -> None:
            events.append("play")

    sp._player = FakePlayer()
    orig_release = sp._release_buffer
    sp._release_buffer = lambda: (events.append("release_buf"), orig_release())  # type: ignore[method-assign]
    sp._on_audio_fetched(sp._play_seq, b"ID3fake")
    assert events[:3] == ["stop", "clear_source", "release_buf"]
    sp.close()


def test_card_keeps_the_streamed_text_when_the_answer_breaks_off(qtbot):
    card = ResultCard("openai", "OpenAI", LIGHT, markdown=True)
    qtbot.addWidget(card)
    card.set_partial("first half")
    card.set_error("网络错误：reset")
    assert "first half" in card.content.toPlainText() and "网络错误：reset" in card.notice.text()
    assert card.notice.isVisibleTo(card) and card.retry_btn.isVisibleTo(card) and card.copy_btn.isVisibleTo(card)
    assert card.status.text() == "不完整" and card.result.incomplete
    card.set_palette(DARK)                                          # a theme switch re-renders the same state
    assert "first half" in card.content.toPlainText() and card.notice.isVisibleTo(card)
    card.set_loading()                                              # retry
    assert not card.notice.isVisibleTo(card)
    card.set_error("boom")                                          # nothing was streamed: as before
    assert "boom" in card.content.toPlainText() and card.result is None and not card.notice.isVisibleTo(card)
    card.set_result(QueryResult("openai", translation="cut", incomplete="已达到模型的输出长度上限"), "en")
    assert card.notice.isVisibleTo(card)
    card.set_result(QueryResult("openai", translation="whole"), "en")
    assert not card.notice.isVisibleTo(card) and card.status.text() == ""


def test_complete_answers_are_preferred_for_copy_and_history(store, qtbot):
    from easydict_win.history import HistoryRecorder, HistoryStore
    store.settings.enabled_services = []
    ctrl = QueryController(store)
    history = HistoryStore(None)
    recorder = HistoryRecorder(store, history, ctrl)
    try:
        ctrl.started.emit(7, QueryRequest("hello", "auto", "zh-Hans", "en"), ["openai", "google"], [])
        ctrl.finished.emit(7, "openai", QueryResult("openai", translation="半", incomplete="x"))
        assert history.search()[0].result == "半\n（译文不完整）"
        ctrl.finished.emit(7, "google", QueryResult("google", translation="完整"))
        assert history.search()[0].result == "完整"
        assert recorder._best_sid == "google"
    finally:
        ctrl.shutdown()
        history.close()


def test_pronunciation_is_fetched_through_the_proxy(qtbot, monkeypatch):
    import http.server
    import threading

    from easydict_win.config import Settings
    requested = []

    class Proxy(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requested.append(self.path)
            self.send_response(200 if "good" in self.path else 404)
            self.end_headers()
            self.wfile.write(b"mp3 data")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    class Player:
        def stop(self):
            pass

    settings = Settings()
    settings.proxy = f"127.0.0.1:{server.server_port}"
    sp = Speaker(settings)                                  # no shared runner: it starts its own
    monkeypatch.setattr(sp, "_media", Player)
    fetched = []
    sp._bridge.ready.disconnect()
    sp._bridge.ready.connect(lambda seq, data: fetched.append(data))
    try:
        assert sp.play_url("http://voice.test/good") and sp.play_url("http://voice.test/missing")
        qtbot.waitUntil(lambda: len(fetched) == 2, timeout=5000)
    finally:
        sp.close()
        server.shutdown()
        server.server_close()
    assert sorted(fetched, key=str) == [None, b"mp3 data"]
    assert sorted(requested) == ["http://voice.test/good", "http://voice.test/missing"]
    assert sp._runner.closed and not sp.play_url("http://voice.test/good")


def test_ui_polish_invariants_across_cards_icons_settings_history_and_tray(store, qtbot, qapp):
    from PySide6.QtGui import QTextDocument, QTextFormat
    from PySide6.QtWidgets import QLabel, QLineEdit

    from easydict_win.config import DEFAULT_SERVICE_ORDER
    from easydict_win.history import HistoryStore
    from easydict_win.services import Definition
    from easydict_win.ui.history_window import NO_STAR, STAR, HistoryWindow
    from easydict_win.ui.markdown_style import style_markdown
    from easydict_win.ui.service_icons import service_icon, service_pixmap
    from easydict_win.ui.theme import DARK
    from easydict_win.ui.widgets import TrayMenu

    # Service brand badges render cleanly for every built-in, custom, and unknown service id
    for dark in (False, True):
        for sid in (*DEFAULT_SERVICE_ORDER, "custom_openai:2", "unknown_plugin"):
            pm = service_pixmap(sid, 18, dark=dark)
            assert not pm.isNull() and not service_icon(sid, 16, dark=dark).isNull()

    # Markdown code blocks wrap (nonBreakableLines disabled) and consecutive heading levels stay distinct
    doc = QTextDocument()
    doc.setMarkdown("# One\n\n## Two\n\n### Three\n\n#### Four\n\n```python\n" + "x" * 120 + "\n```")
    style_markdown(doc, 0, DARK)
    by_text = {b.text(): b for b in (doc.findBlockByNumber(i) for i in range(doc.blockCount())) if b.text()}
    adj = QTextFormat.Property.FontSizeAdjustment
    assert by_text["One"].begin().fragment().charFormat().property(adj) == 2
    assert by_text["Two"].begin().fragment().charFormat().property(adj) == 1
    assert by_text["Three"].begin().fragment().charFormat().property(adj) == 1
    assert by_text["Four"].begin().fragment().charFormat().property(adj) == 0
    assert not by_text["x" * 120].blockFormat().nonBreakableLines()

    # QueryWindow hides dead input buttons when empty and tracks #InputCard focus
    w, ctrl = make_window(store, qtbot)
    w.show()
    assert not w.copy_input_btn.isVisible() and not w.clear_btn.isVisible() and w.ocr_btn.isVisible()
    w._on_input_focus(True)
    assert w.input_card.property("edFocused") is True
    w.set_text("ephemeral")
    assert w.copy_input_btn.isVisible() and w.clear_btn.isVisible()

    # ResultCard renders native #TagChip pills, hides tools while loading, and sets semantic edStatus
    card = ResultCard("youdao_dict", "有道词典", LIGHT)
    qtbot.addWidget(card)
    card.show()
    assert card.status.property("edStatus") == "loading" and not card.tools_row.isVisible()
    card.set_result(QueryResult("youdao_dict", word="ephemeral", definitions=[Definition("adj.", "短暂的")],
                                tags=["CET6", "GRE"]), "zh-Hans")
    tag_labels = [lbl.text() for lbl in card.tags_row.findChildren(QLabel) if lbl.objectName() == "TagChip"]
    assert tag_labels == ["CET6", "GRE"] and card.tags_row.isVisible() and card.tools_row.isVisible()
    card.set_error("missing key", configurable=True)
    assert card.status.property("edStatus") == "error" and card.configure_btn.isVisible()
    ctrl.shutdown()

    # ServiceEditor secret visibility toggle and semantic #TestResult status pill
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    ed = dlg.services.editor("openai")
    api_field = ed.widgets["api_key"]
    assert isinstance(api_field, QLineEdit) and api_field.echoMode() == QLineEdit.EchoMode.PasswordEchoOnEdit
    api_field.actions()[0].trigger()
    assert api_field.echoMode() == QLineEdit.EchoMode.Normal
    api_field.actions()[0].trigger()
    assert api_field.echoMode() == QLineEdit.EchoMode.PasswordEchoOnEdit
    ed._test_done("✔ ok", True)
    assert ed.test_result.property("edStatus") == "success"
    ed._test_done("✘ err", False)
    assert ed.test_result.property("edStatus") == "error"

    # HistoryWindow disables export/clear when empty, keeps STAR/NO_STAR text with delegate, and supports apply_palette
    hist = HistoryStore(None)
    hwin = HistoryWindow(hist, palette=LIGHT)
    qtbot.addWidget(hwin)
    hwin.show()
    assert not hwin.export_btn.isEnabled() and not hwin.clear_btn.isEnabled()
    eid = hist.add("ephemeral", "en", "zh-Hans")
    hist.set_favorite(eid, True)
    hist.add("transient", "en", "zh-Hans")
    hwin.apply_palette(DARK)
    assert hwin.export_btn.isEnabled() and hwin.clear_btn.isEnabled()
    texts = {hwin.tree.topLevelItem(i).text(0) for i in range(hwin.tree.topLevelItemCount())}
    assert texts == {STAR, NO_STAR}
    hwin.grab()
    hist.close()

    # TrayMenu widens for right-aligned shortcut hints and paints cleanly
    menu = TrayMenu(DARK)
    menu.add_shortcut_action("输入翻译", "Ctrl+Alt+Shift+S", "translate")
    menu.ensurePolished()
    menu.adjustSize()
    assert menu.minimumWidth() > 140
    menu.grab()
    menu.deleteLater()

