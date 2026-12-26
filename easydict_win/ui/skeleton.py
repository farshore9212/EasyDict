"""Placeholder lines shown in a result card while its service has not answered yet."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QHideEvent, QPainter, QPaintEvent, QShowEvent
from PySide6.QtWidgets import QSizePolicy, QStyle, QWidget

FRAME_MS = 60
PERIOD_S = 1.4
LINES = (0.82, 0.55)    # widths, relative to the card


class Skeleton(QWidget):
    """Two softly pulsing bars. The timer runs only while they are on screen."""

    def __init__(self, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = color
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.update)

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def is_animating(self) -> bool:
        return self._timer.isActive()

    def sizeHint(self) -> QSize:
        return QSize(120, self.fontMetrics().lineSpacing() * len(LINES))

    def showEvent(self, e: QShowEvent) -> None:
        # 0 when "animation effects" are turned off in the system's accessibility settings
        if self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration, None, self) > 0:
            self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(e)

    def paintEvent(self, _: QPaintEvent) -> None:
        phase = math.sin(time.monotonic() * 2 * math.pi / PERIOD_S) if self._timer.isActive() else 0.0
        color = QColor(self._color)
        color.setAlphaF(0.65 + 0.35 * phase)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        line = self.height() / len(LINES)
        bar = min(11.0, line * 0.55)
        for i, width in enumerate(LINES):
            p.drawRoundedRect(QRectF(0, i * line + (line - bar) / 2, self.width() * width, bar), 4, 4)
