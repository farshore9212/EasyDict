import httpx
import respx

from easydict_win.query import QueryController
from easydict_win.services import QueryResult
from easydict_win.services.base import Definition, Phonetic
from easydict_win.ui.result_card import ResultCard, render_result_html
from easydict_win.ui.query_window import QueryWindow
from easydict_win.ui.settings_dialog import SettingsDialog
from easydict_win.ui.theme import DARK, LIGHT, icon, stylesheet
from easydict_win.ui.tts import Speaker
from easydict_win.query import build_http_client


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
    assert w.source == "zh-Hans" and w.target == "en"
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
    dlg = SettingsDialog(store.settings, lambda: build_http_client("", 5))
    qtbot.addWidget(dlg)
    dlg.first_lang.setCurrentIndex(dlg.first_lang.findData("ja"))
    dlg.editors["deepl"].widgets["api_key"].setText("k:fx")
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
