"""The box for the text to translate: grows with its content, Enter submits."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QMimeData, Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent, QTextOption
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from ..i18n import tr


class InputEdit(QPlainTextEdit):
    submitted = Signal()
    escaped = Signal()
    focus_changed = Signal(bool)

    MIN_LINES, MAX_LINES = 1, 8
    LONG_TEXT = 20_000      # characters that never fit into MAX_LINES, however wide the window is

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("InputEdit")
        self.setPlaceholderText(tr("输入文字，Enter 翻译，Shift+Enter 换行"))
        self.setAccessibleName(tr("要翻译的文字"))
        self.setTabChangesFocus(True)       # Tab reaches the buttons instead of typing a tab
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._reserving = False
        self.document().setDocumentMargin(2)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self._fit()

    def setPlainText(self, text: str) -> None:
        if len(text) > self.LONG_TEXT:
            self.clear()        # replacing other text directly, Qt lays out the new one twice
        self._reserving = len(text) > self.LONG_TEXT
        try:
            self._reserve_scroll_bar(len(text))
            super().setPlainText(text)
        finally:
            self._reserving = False

    def insertFromMimeData(self, source: QMimeData) -> None:
        total = self.document().characterCount() + len(source.text())
        self._reserving = total > self.LONG_TEXT
        try:
            self._reserve_scroll_bar(total)
            super().insertFromMimeData(source)
        finally:
            self._reserving = False

    def _reserve_scroll_bar(self, length: int) -> None:
        """Show the scroll bar before a long text arrives. Appearing afterwards it narrows the view, and
        the whole text (a document of several 100,000 characters) is laid out a second time."""
        if length > self.LONG_TEXT:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)

    def focusInEvent(self, e: QFocusEvent) -> None:
        super().focusInEvent(e)
        self.focus_changed.emit(True)

    def focusOutEvent(self, e: QFocusEvent) -> None:
        super().focusOutEvent(e)
        self.focus_changed.emit(False)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        no_newline = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & no_newline):
            self.submitted.emit()
            return
        if e.key() == Qt.Key.Key_Escape:
            self.escaped.emit()
            return
        super().keyPressEvent(e)

    def changeEvent(self, e: QEvent) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()  # line height changed (stylesheet font, Ctrl+= / Ctrl+-)

    def _fit(self, *_: object) -> None:
        if not self._reserving and self.document().characterCount() <= self.LONG_TEXT:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        line = self.fontMetrics().lineSpacing()
        doc_lines = max(1, int(self.document().size().height()))
        lines = min(max(doc_lines, self.MIN_LINES), self.MAX_LINES)
        margins = self.contentsMargins()
        frame = self.frameWidth() * 2
        self.setFixedHeight(int(lines * line + self.document().documentMargin() * 2 + margins.top() + margins.bottom() + frame + 6))
