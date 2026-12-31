"""Source and target language of the query window."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QWidget

from ..i18n import tr
from ..languages import AUTO, LANGUAGE_CODES, display_name
from ..services import QueryRequest
from .shortcuts import shortcut_of
from .theme import Palette
from .widgets import set_icon, tool_button


def _language_combo(auto_label: str, accessible_name: str) -> QComboBox:
    c = QComboBox()
    c.setAccessibleName(accessible_name)
    c.addItem(auto_label, AUTO)
    for code in LANGUAGE_CODES:
        c.addItem(display_name(code), code)
    c.setMaxVisibleItems(16)
    return c


class LanguageBar(QWidget):
    #: the user chose or swapped languages
    changed = Signal()

    def __init__(self, palette: Palette) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.source_combo = _language_combo(display_name(AUTO), tr("源语言"))
        self.target_combo = _language_combo(tr("自动选择"), tr("目标语言"))
        self.target_combo.setToolTip(tr("“自动选择”按设置里的第一、第二语言决定译成哪种语言"))
        self.swap_btn = tool_button("swap", tr("交换语言"), palette, size=16, shortcut=shortcut_of("swap_languages"))
        self.swap_btn.setObjectName("SwapBtn")
        row.addWidget(self.source_combo, 1)
        row.addWidget(self.swap_btn)
        row.addWidget(self.target_combo, 1)
        self._override: tuple[str, str, str] | None = None     # text, source, target to go back to
        self.source_combo.activated.connect(lambda _: self._on_chosen())
        self.target_combo.activated.connect(lambda _: self._on_chosen())

    def set_palette(self, palette: Palette) -> None:
        set_icon(self.swap_btn, "swap", palette.secondary)

    @property
    def source(self) -> str:
        return str(self.source_combo.currentData())

    @property
    def target(self) -> str:
        return str(self.target_combo.currentData())

    def override_target(self, text: str, target: str) -> None:
        """Select a history entry's target language for ``text`` only; the next text gets the
        user's own choice back (it used to stay, and translated everything into e.g. Japanese)."""
        if self.target_combo.findData(target) < 0:
            return
        self._override = (text.strip(), self.source, self.target)
        self._select(AUTO, target)

    def end_override(self, unless_text: str | None = None) -> None:
        if self._override is None or self._override[0] == unless_text:
            return
        _text, source, target = self._override
        self._override = None
        self._select(source, target)

    def swap(self, last: QueryRequest | None) -> None:
        """Exchange the languages; an automatic one counts as what ``last`` resolved it to."""
        source = self.source if self.source != AUTO else (last.detected if last else AUTO)
        target = self.target if self.target != AUTO else (last.target if last else AUTO)
        if source == AUTO or target == AUTO:
            return
        if self.source_combo.findData(target) < 0 or self.target_combo.findData(source) < 0:
            return
        self._select(target, source)
        self._on_chosen()

    def _select(self, source: str, target: str) -> None:
        for combo, code in ((self.source_combo, source), (self.target_combo, target)):
            index = combo.findData(code)
            if index >= 0:
                combo.setCurrentIndex(index)

    def _on_chosen(self) -> None:
        self._override = None      # the user's own choice now
        self.changed.emit()
