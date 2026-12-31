"""Placeholder lines shown in a result card while its service has not answered yet."""

from __future__ import annotations

import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QHideEvent, QLinearGradient, QPainter, QPaintEvent, QShowEvent
from PySide6.QtWidgets import QSizePolicy, QStyle, QWidget

FRAME_MS = 40
PERIOD_S = 1.5
LINES = (0.88, 0.70, 0.44)    # widths, relative to the card


class Skeleton(QWidget):
    """Three softly shimmering placeholder bars. The timer runs only while on screen."""

    def __init__(self, color: str, parent: QWidget | None = None, peak_color: str = "") -> None:
        super().__init__(parent)
        self._color = color
        self._peak = peak_color
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.update)

    def set_color(self, color: str, peak_color: str = "") -> None:
        self._color = color
        self._peak = peak_color
        self.update()

    def is_animating(self) -> bool:
        return self._timer.isActive()

    def sizeHint(self) -> QSize:
        return QSize(120, int(self.fontMetrics().lineSpacing() * len(LINES)))

    def showEvent(self, e: QShowEvent) -> None:
        # 0 when "animation effects" are turned off in the system's accessibility settings
        if self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration, None, self) > 0:
            self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(e)

    def paintEvent(self, _: QPaintEvent) -> None:
        base = QColor(self._color)
        w = max(1, self.width())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        if self._timer.isActive():
            pos = (time.monotonic() % PERIOD_S) / PERIOD_S
            peak = QColor(self._peak) if self._peak else (
                base.lighter(128) if base.lightnessF() < 0.5 else base.lighter(108)
            )
            grad = QLinearGradient(-0.4 * w + pos * 1.8 * w, 0, pos * 1.8 * w, 0)
            grad.setColorAt(0.0, base)
            grad.setColorAt(0.5, peak)
            grad.setColorAt(1.0, base)
            p.setBrush(grad)
        else:
            p.setBrush(base)
        line = self.height() / len(LINES)
        bar = min(10.0, line * 0.52)
        for i, width in enumerate(LINES):
            p.drawRoundedRect(QRectF(0, i * line + (line - bar) / 2, w * width, bar), bar / 2, bar / 2)
