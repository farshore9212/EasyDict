"""What the query window shows in place of result cards."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout

from ..config import Hotkeys
from ..i18n import tr
from .theme import LIGHT, Palette


class EmptyState(QFrame):
    """Before the first query: how to translate from other programs. When no enabled service
    can handle the text: a way to enable one."""

    open_services = Signal()

    def __init__(self, hotkeys: Hotkeys, palette: Palette = LIGHT) -> None:
        super().__init__()
        self.setObjectName("EmptyStateCard")
        self._palette = palette
        self._language = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        self.label = QLabel()
        self.label.setObjectName("Secondary")
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.button = QPushButton(tr("打开服务设置"))
        self.button.setObjectName("AccentBtn")
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self.open_services)
        lay.addWidget(self.label)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)
        self._guide = True
        self.set_hotkeys(hotkeys)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        if self._guide:
            self.show_guide()
        elif self._language:
            self.show_no_service(self._language)

    def set_hotkeys(self, hotkeys: Hotkeys) -> None:
        self._hotkeys = hotkeys
        if self._guide:
            self.show_guide()

    def _keycap(self, key: str) -> str:
        p = self._palette
        return (
            f"<span style='background:{p.chip_bg}; color:{p.text}; "
            f"font-family:Consolas,monospace;'>&nbsp;<b>{html.escape(key)}</b>&nbsp;</span>"
        )

    def show_guide(self) -> None:
        self._guide = True
        hk = self._hotkeys
        p = self._palette
        rows = [
            f"<div style='margin:3px 0; color:{p.secondary};'>"
            f"<span style='color:{p.accent};'>&#8226;</span>&nbsp;&nbsp;"
            f"{text.format(key=self._keycap(key))}</div>"
            for key, text in (
                (hk.select_translate, tr("在任意程序中选中文字，按 {key} 翻译")),
                (hk.snip_translate, tr("按 {key} 框选屏幕上的文字翻译")),
                (hk.input_translate, tr("按 {key} 随时打开这个窗口")),
            )
            if key
        ]
        self.label.setText("".join(rows))
        self.label.setVisible(bool(rows))
        self.button.hide()

    def show_no_service(self, language: str) -> None:
        self._guide = False
        self._language = language
        p = self._palette
        msg = html.escape(tr("已启用的服务都不支持翻译这段文字（{language}）。").format(language=language))
        self.label.setText(f"<span style='color:{p.text}; line-height:145%;'>{msg}</span>")
        self.label.show()
        self.button.show()
