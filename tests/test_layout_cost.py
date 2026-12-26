"""Work that must not be done twice, counted instead of timed so that slow machines do not matter."""

import pytest
from PySide6.QtCore import QEvent, QMimeData, QObject, Qt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QPlainTextDocumentLayout, QWidget

from easydict_win.services import QueryResult
from easydict_win.ui.input_edit import InputEdit
from easydict_win.ui.result_card import ResultCard
from easydict_win.ui.settings_dialog import SettingsDialog
from easydict_win.ui.theme import LIGHT, stylesheet


class _Counter(QObject):
    """Counts events of one type sent to the watched objects, if ``when(obj, event)`` holds."""

    def __init__(self, event_type, when=lambda obj, event: True):
        super().__init__()
        self.event_type, self.when, self.count = event_type, when, 0

    def eventFilter(self, obj, event):
        if event.type() == self.event_type and self.when(obj, event):
            self.count += 1
        return False


@pytest.fixture
def styled(qapp):
    before = qapp.styleSheet()
    qapp.setStyleSheet(stylesheet(LIGHT, 14))
    yield qapp
    qapp.setStyleSheet(before or " ")       # never "": see docs/ui-and-streaming.md


def _long_input(qtbot):
    edit = InputEdit()
    qtbot.addWidget(edit)
    edit.resize(400, 60)
    edit.show()
    qtbot.waitExposed(edit)
    narrowed = _Counter(QEvent.Type.Resize, lambda _, e: (
        edit.document().characterCount() > edit.LONG_TEXT and e.size().width() != e.oldSize().width()))
    edit.viewport().installEventFilter(narrowed)
    return edit, narrowed


@pytest.mark.parametrize("paste", [False, True])
def test_a_long_text_is_laid_out_once(qtbot, qapp, paste):
    """The scroll bar used to appear afterwards; the narrower view needed a second layout (100 ms for 420,000
    characters)."""
    edit, narrowed = _long_input(qtbot)
    text = "The quick brown fox. " * 2000
    if paste:
        data = QMimeData()
        data.setText(text)
        edit.insertFromMimeData(data)
    else:
        edit.setPlainText(text)
    qapp.processEvents()
    assert edit.toPlainText() == text
    assert edit.verticalScrollBar().isVisible() and narrowed.count == 0
    edit.setPlainText("short")
    qapp.processEvents()
    assert not edit.verticalScrollBar().isVisible()
    assert edit.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded


class _CountingLayout(QPlainTextDocumentLayout):
    """Counts how often a long paragraph is laid out: after a change, or because someone asks for its size."""

    passes = 0

    def documentChanged(self, position, removed, added):
        self.passes += added > InputEdit.LONG_TEXT
        super().documentChanged(position, removed, added)

    def blockBoundingRect(self, block):
        self.passes += block.length() > InputEdit.LONG_TEXT and block.layout().lineCount() == 0
        return super().blockBoundingRect(block)


@pytest.mark.parametrize("before", ["", "the previous query"])
def test_a_long_text_replacing_another_is_laid_out_once(qtbot, qapp, before):
    """``QPlainTextEdit.setPlainText()`` lays the new text out twice unless the box was empty (155 instead of
    85 ms for 420,000 characters)."""
    edit, _ = _long_input(qtbot)
    document = QTextDocument(edit)
    layout = _CountingLayout(document)
    document.setDocumentLayout(layout)
    edit.setDocument(document)
    edit.setPlainText(before)
    qapp.processEvents()
    text = "The quick brown fox. " * 2000
    edit.setPlainText(text)
    qapp.processEvents()
    assert edit.toPlainText() == text and layout.passes == 1


def test_another_font_size_does_not_render_results_again(store, qapp, monkeypatch):
    from easydict_win.app import EasydictApp
    rendered = []
    original = ResultCard.set_palette
    monkeypatch.setattr(ResultCard, "set_palette", lambda self, p: (rendered.append(p.name), original(self, p)))
    store.settings.theme, store.settings.show_window_on_startup = "light", False
    store.settings.enabled_services = []
    app = EasydictApp(qapp, store, background=True)
    try:
        app.window.show()
        app.window._on_started(1, app.controller.make_request("hello"), ["openai"], [])
        card = app.window.cards["openai"]
        card.set_result(QueryResult("openai", translation="# Title\n\nSome **bold** words.\n\n" * 20), "en")
        rendered.clear()
        heights = []
        for _ in range(2):
            app.step_font_size(2)
            for _ in range(5):
                qapp.processEvents()
            view = card.content
            heights.append(view.height())
            assert view.height() == view.heightForWidth(view.viewport().width())
            assert view.height() >= view.document().size().height()
        assert heights == sorted(set(heights)) and rendered == []
        store.settings.theme = "dark"       # colors are part of the rendered text
        app.apply_theme()
        assert rendered == ["dark"]
    finally:
        app._cleanup()


def test_settings_pages_are_built_from_the_outside_in(store, styled, qtbot):
    """Putting a filled page into its scroll area or tab styles every control in it again: that was most of the
    time it took to open the settings."""
    counter = _Counter(QEvent.Type.StyleChange, lambda obj, _: isinstance(obj, QWidget))
    styled.installEventFilter(counter)
    try:
        dlg = SettingsDialog(store.settings)
    finally:
        styled.removeEventFilter(counter)
    qtbot.addWidget(dlg)
    assert counter.count <= 3 * len(dlg.findChildren(QWidget))      # 887 for 200 widgets before, 544 now
