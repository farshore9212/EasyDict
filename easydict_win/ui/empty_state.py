"""What the query window shows in place of result cards."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ..config import Hotkeys
from ..i18n import tr
from .widgets import Hint


class EmptyState(QWidget):
    """Before the first query: how to translate from other programs. When no enabled service
    can handle the text: a way to enable one."""

    open_services = Signal()

    def __init__(self, hotkeys: Hotkeys) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 0)
        lay.setSpacing(8)
        self.label = Hint()
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.button = QPushButton(tr("打开服务设置"))
        self.button.clicked.connect(self.open_services)
        lay.addWidget(self.label)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)
        self._guide = True
        self.set_hotkeys(hotkeys)

    def set_hotkeys(self, hotkeys: Hotkeys) -> None:
        self._hotkeys = hotkeys
        if self._guide:
            self.show_guide()

    def show_guide(self) -> None:
        self._guide = True
        hk = self._hotkeys
        lines = [text.format(key=f"<b>{html.escape(key)}</b>") for key, text in (
            (hk.select_translate, tr("在任意程序中选中文字，按 {key} 翻译")),
            (hk.snip_translate, tr("按 {key} 框选屏幕上的文字翻译")),
            (hk.input_translate, tr("按 {key} 随时打开这个窗口")),
        ) if key]
        self.label.setText("<br>".join(lines))
        self.label.setVisible(bool(lines))
        self.button.hide()

    def show_no_service(self, language: str) -> None:
        self._guide = False
        self.label.setText(html.escape(tr("已启用的服务都不支持翻译这段文字（{language}）。").format(language=language)))
        self.label.show()
        self.button.show()
