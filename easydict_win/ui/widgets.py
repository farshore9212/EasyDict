"""Small building blocks shared by the windows."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QAbstractButton, QLabel, QToolButton

from .theme import Palette, icon

DONE_MS = 1200


class Hint(QLabel):
    """Small gray explanation, wrapped to the width of the form.

    ``QFormLayout`` reserves the size hint's height, which Qt computes for a much narrower
    label: without the overrides every hint is followed by one or two empty lines."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.setObjectName("Secondary")
        self.setWordWrap(True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(super().sizeHint().width(), self.fontMetrics().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, self.fontMetrics().height())


def set_tip(button: QAbstractButton, tip: str, shortcut: str = "") -> None:
    """Tooltip, also used as the name screen readers announce for an icon-only button."""
    button.setToolTip(f"{tip} ({shortcut})" if shortcut else tip)
    button.setAccessibleName(tip)


def set_icon(button: QAbstractButton, name: str, color: str) -> None:
    button.setProperty("edIconName", name)
    button.setProperty("edIconColor", color)
    button.setIcon(icon(name, color, button.property("edIconSize")))


def tool_button(name: str, tip: str, palette: Palette, size: int = 16, shortcut: str = "") -> QToolButton:
    b = QToolButton()
    b.setProperty("edIconSize", size)
    b.setIconSize(QSize(size, size))
    set_icon(b, name, palette.secondary)
    set_tip(b, tip, shortcut)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def flash_done(button: QAbstractButton, palette: Palette) -> None:
    """Turn the icon into a check mark for a moment: copying has no other visible effect."""
    button.setIcon(icon("check", palette.accent, button.property("edIconSize")))
    QTimer.singleShot(DONE_MS, button, lambda: set_icon(
        button, button.property("edIconName"), button.property("edIconColor")))
