"""The box for the text to translate: grows with its content, Enter submits."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent, QTextOption
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from ..i18n import tr


class InputEdit(QPlainTextEdit):
    submitted = Signal()
    escaped = Signal()

    MIN_LINES, MAX_LINES = 2, 8

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("InputEdit")
        self.setPlaceholderText(tr("输入文字，Enter 翻译，Shift+Enter 换行"))
        self.setAccessibleName(tr("要翻译的文字"))
        self.setTabChangesFocus(True)       # Tab reaches the buttons instead of typing a tab
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self._fit()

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
        line = self.fontMetrics().lineSpacing()
        doc_lines = max(1, int(self.document().size().height()))
        lines = min(max(doc_lines, self.MIN_LINES), self.MAX_LINES)
        margins = self.contentsMargins()
        self.setFixedHeight(int(lines * line + self.document().documentMargin() * 2 + margins.top() + margins.bottom() + 2))
