"""Guidance, feedback, undo and keyboard / screen reader access."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible, QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLineEdit, QPlainTextEdit, QTextBrowser, QTreeWidget, QWidget

from easydict_win.history import HistoryStore
from easydict_win.query import QueryController
from easydict_win.services import QueryResult
from easydict_win.ui import widgets
from easydict_win.ui.history_window import HistoryWindow
from easydict_win.ui.query_window import IN_APP_SHORTCUTS, QueryWindow
from easydict_win.ui.settings_dialog import HOTKEYS_TAB, SERVICES_TAB, SettingsDialog
from easydict_win.ui.theme import LIGHT, stylesheet
from easydict_win.ui.tts import Speaker


@pytest.fixture
def window(store, qtbot):
    ctrl = QueryController(store)
    ctrl._start_job = lambda *a: None       # no requests: the tests deliver the answers
    w = QueryWindow(store, ctrl, Speaker(store.settings), LIGHT)
    qtbot.addWidget(w)
    w.show()
    yield w
    ctrl.shutdown()


def test_empty_window_explains_the_hotkeys_until_the_first_query(window, store):
    guide = window.empty_state
    assert guide.isVisible() and not guide.button.isVisible()
    for key in ("Ctrl+Alt+D", "Ctrl+Alt+S", "Ctrl+Alt+E"):
        assert f"<b>{key}</b>" in guide.label.text()
    store.settings.hotkeys.snip_translate = "Ctrl+Shift+X"      # changed in the settings
    store.settings.hotkeys.select_translate = ""                # a removed one is not advertised
    window.refresh_hotkeys()
    assert "Ctrl+Shift+X" in guide.label.text() and guide.label.text().count("<b>") == 2
    assert window.ocr_btn.toolTip() == "截图翻译 (Ctrl+Shift+X)"
    window.query("good")
    assert window.cards and not guide.isVisible()
    window.clear()
    assert not window.cards and guide.isVisible()


def test_text_no_enabled_service_can_translate_offers_the_settings(window, store, qtbot):
    store.settings.enabled_services = ["youdao_dict"]           # English and Chinese only
    window.query("こんにちは、元気ですか")
    guide = window.empty_state
    assert not window.cards and guide.isVisible() and "日语" in guide.label.text()
    with qtbot.waitSignal(window.configure_service) as opened:
        guide.button.click()
    assert opened.args == [""]
    window.refresh_hotkeys()                                    # does not bring the guide back
    assert "日语" in guide.label.text()


def test_failed_service_leads_to_its_settings(window, store, qtbot):
    store.settings.enabled_services = ["youdao_dict", "deepl"]
    window.query("good")
    qid = window.controller.current_id
    for sid in ("youdao_dict", "deepl"):
        window.controller.failed.emit(qid, sid, "x")
    qtbot.waitUntil(lambda: all(c.isVisible() for c in window.cards.values()))  # shown by a queued call
    assert not window.cards["youdao_dict"].configure_btn.isVisible()    # nothing to configure
    card = window.cards["deepl"]
    assert card.configure_btn.isVisible()
    card.set_palette(LIGHT)                                             # kept by a theme change
    assert card.configure_btn.isVisible()
    with qtbot.waitSignal(window.configure_service) as opened:
        card.configure_btn.click()
    assert opened.args == ["deepl"]
    card.set_loading()
    assert not card.configure_btn.isVisible()


def test_settings_open_at_one_service(store, qtbot):
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.show_service("deepl")
    assert dlg.tabs.currentIndex() == SERVICES_TAB
    assert dlg.services.service_list.currentItem() is dlg.services._service_items["deepl"]
    assert dlg.focusWidget() is dlg.services.editor("deepl").widgets["api_key"]
    dlg.tabs.setCurrentIndex(HOTKEYS_TAB)
    dlg.show_service()
    assert dlg.tabs.currentIndex() == SERVICES_TAB


def test_app_opens_the_settings_of_a_service(store, qtbot, qapp, monkeypatch):
    from easydict_win.app import EasydictApp
    seen = []

    def fake_exec(dlg):
        seen.append(dlg.services.service_list.currentItem().data(Qt.ItemDataRole.UserRole))
        app.open_service_settings("openai")     # while it is open: the same dialog moves there
        seen.append(dlg.services.service_list.currentItem().data(Qt.ItemDataRole.UserRole))
        return 0
    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    app = EasydictApp(qapp, store, background=True)
    try:
        app.window.configure_service.emit("deepl")
        assert seen == ["deepl", "openai"]
    finally:
        app._cleanup()


def test_settings_that_need_another_one_are_grayed_out(store, qtbot):
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    dependent = [dlg.general.checks["popup_query_on_hover"], dlg.general.checks["popup_require_text_cursor"], dlg.general.popup_ignored_apps]
    assert all(w.isEnabled() for w in dependent) and dlg.general.history_limit.isEnabled()
    dlg.general.checks["mouse_select_translate"].setChecked(False)
    dlg.general.checks["history_enabled"].setChecked(False)
    assert not any(w.isEnabled() for w in dependent) and not dlg.general.history_limit.isEnabled()
    s = dlg.collect()       # their values are kept
    assert s.popup_query_on_hover and s.popup_require_text_cursor and s.history_limit == 2000


def _icon(button) -> object:
    return button.icon().pixmap(16, 16).toImage()


def test_copying_shows_a_check_mark(window, store, qtbot, monkeypatch):
    monkeypatch.setattr(widgets, "DONE_MS", 40)
    store.settings.enabled_services = ["google"]
    window.query("good")
    window.controller.finished.emit(window.controller.current_id, "google", QueryResult("google", translation="好"))
    card = window.cards["google"]
    for button, copy in ((card.copy_btn, window.copy_first_result), (window.copy_input_btn, window.copy_query)):
        before = _icon(button)
        copy()
        assert _icon(button) != before
        qtbot.waitUntil(lambda b=button, i=before: _icon(b) == i, timeout=2000)
    assert QGuiApplication.clipboard().text() == "good"


def test_deleted_history_can_be_restored(tmp_path, qtbot):
    store = HistoryStore(tmp_path / "h.db")
    for i, text in enumerate(("one", "two", "three")):
        entry = store.add(text, "en", "zh-Hans", 1000.0 + i)
        store.set_result(entry, "google", f"result {text}")
    store.set_favorite(1, True)
    before = store.search()
    win = HistoryWindow(store)
    qtbot.addWidget(win)
    win.show()
    assert not win.undo_btn.isVisible() and not win.empty.isVisible()
    win.tree.selectAll()
    win.delete_selected()
    assert store.count() == 0 and win.undo_btn.isVisible() and "3" in win.status.text() and win.empty.isVisible()
    win.undo_btn.click()
    assert store.search() == before and not win.undo_btn.isVisible() and not win.empty.isVisible()
    assert [e.text for e in store.search("thr")] == ["three"]       # the search index has them again

    win.tree.selectAll()
    win.delete_selected()
    store.add("two", "en", "zh-Hans", 5000.0)                       # queried again meanwhile: not overwritten
    win.undo_delete()
    assert {e.text: e.updated for e in store.search()} == {"one": 1000.0, "two": 5000.0, "three": 1002.0}

    win.tree.selectAll()
    win.delete_selected()
    win.close()                                                     # not kept in memory for longer
    assert win._deleted == [] and store.count() == 0
    win.show()
    assert not win.undo_btn.isVisible()
    store.close()


def test_history_says_why_the_list_is_empty(qtbot):
    store = HistoryStore(None)
    win = HistoryWindow(store)
    qtbot.addWidget(win)
    win.show()
    assert "还没有记录" in win.empty.text()
    store.add("one", "en", "zh-Hans")
    win.search.setText("zzz")
    win.refresh()
    assert win.empty.isVisible() and "没有符合条件" in win.empty.text()
    win.search.clear()
    win.refresh()
    assert not win.empty.isVisible()
    store.close()


def test_cards_and_input_box_work_with_the_keyboard(window, store, qtbot):
    store.settings.enabled_services = ["google"]
    window.query("good")
    card = window.cards["google"]
    assert card.header.focusPolicy() & Qt.FocusPolicy.TabFocus
    for key, collapsed in ((Qt.Key.Key_Return, True), (Qt.Key.Key_Space, False)):
        qtbot.keyClick(card.header, key)
        assert card._collapsed is collapsed
    window.input.setFocus()
    qtbot.keyClick(window.input, Qt.Key.Key_Tab)
    assert window.focusWidget() is not window.input and window.input.toPlainText() == "good"


def test_every_control_has_a_name_for_screen_readers(window, store, qtbot):
    store.settings.enabled_services = ["google", "deepl"]
    window.query("good")
    qid = window.controller.current_id
    window.controller.finished.emit(qid, "google", QueryResult("google", translation="好", link="https://x"))
    window.controller.failed.emit(qid, "deepl", "x")
    history = HistoryWindow(HistoryStore(None))
    qtbot.addWidget(history)
    history.show()
    qtbot.waitUntil(lambda: window.cards["google"].isVisible())
    unnamed = []
    for top in (window, history):
        for w in top.findChildren(QWidget):
            if (isinstance(w, QAbstractButton | QComboBox | QLineEdit | QPlainTextEdit | QTextBrowser | QTreeWidget)
                    and w.isVisible() and not w.objectName().startswith("qt_")
                    and not isinstance(w.parent(), QLineEdit | QTreeWidget)):
                interface = QAccessible.queryAccessibleInterface(w)
                if not interface.text(QAccessible.Text.Name):
                    unnamed.append(f"{type(w).__name__} {w.objectName()} {w.toolTip()}")
    assert not unnamed


def test_tooltips_show_the_shortcuts(window):
    keys = {method: sequences[0] for sequences, _, method in IN_APP_SHORTCUTS}
    for button, method in ((window.pin_btn, "toggle_pin"), (window.history_btn, "show_history"),
                           (window.settings_btn, "show_settings"), (window.copy_input_btn, "copy_query"),
                           (window.favorite_btn, "toggle_favorite"), (window.languages.swap_btn, "swap_languages")):
        assert button.toolTip().endswith(f"({keys[method]})"), method
        assert keys[method] not in button.accessibleName()
    assert window.languages.target_combo.itemText(0) == "自动选择" and window.languages.source_combo.itemText(0) == "自动检测"


def test_section_headings_are_styled():
    assert "QLabel#Section" in stylesheet(LIGHT)
