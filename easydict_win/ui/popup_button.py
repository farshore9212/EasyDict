"""The small floating "query" icon shown after selecting text with the mouse."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QEnterEvent, QGuiApplication, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from .theme import Palette, icon

SIZE = 40
_PAD = 6
POPUP_TIMEOUT_MS = 4500


class PopupButton(QWidget):
    triggered = Signal()

    def __init__(self, palette: Palette) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(SIZE, SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("Easydict 查询"))
        self.palette_ = palette
        self.hover_mode = True
        self._hovered = False
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(4500)
        self._hide_timer.timeout.connect(self.hide)
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(150)
        self._hover_timer.timeout.connect(self._fire)
        self._no_activate_applied = False

    def set_palette(self, palette: Palette) -> None:
        self.palette_ = palette
        self.update()

    def popup(self) -> None:
        self._hovered = False
        cur = QCursor.pos()
        pos = QPoint(cur.x() + 6, cur.y() - SIZE - 4)
        screen = QGuiApplication.screenAt(cur) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            if pos.y() < area.top():
                pos.setY(cur.y() + 10)
            pos.setX(max(area.left(), min(pos.x(), area.right() - SIZE + 1)))
            pos.setY(max(area.top(), min(pos.y(), area.bottom() - SIZE + 1)))
        self.move(pos)
        self.show()
        self.raise_()
        if not self._no_activate_applied:
            from ..platform.win32 import make_no_activate
            make_no_activate(int(self.winId()))
            self._no_activate_applied = True
        self._hide_timer.start(POPUP_TIMEOUT_MS)  # explicit: start(ms) elsewhere changes the interval

    def contains_global(self, pos: QPoint) -> bool:
        return self.isVisible() and self.frameGeometry().contains(pos)

    def _fire(self) -> None:
        if self.isVisible():
            self._hovered = False
            self.hide()
            self.triggered.emit()

    def enterEvent(self, e: QEnterEvent) -> None:
        self._hovered = True
        self.update()
        self._hide_timer.stop()
        if self.hover_mode:
            self._hover_timer.start()
        super().enterEvent(e)

    def leaveEvent(self, e: QEvent) -> None:
        self._hovered = False
        self.update()
        self._hover_timer.stop()
        if self.isVisible():
            self._hide_timer.start(1500)
        super().leaveEvent(e)

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._fire()

    def paintEvent(self, _: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(_PAD, _PAD - 1.0, SIZE - _PAD * 2, SIZE - _PAD * 2)
        # Smooth 4-ring feathered shadow staying strictly within the 40px canvas
        p.setPen(Qt.PenStyle.NoPen)
        for expand, dy, alpha in ((3.8, 2.0, 8), (2.7, 1.5, 14), (1.7, 1.0, 21), (0.8, 0.5, 30)):
            p.setBrush(QColor(0, 0, 0, alpha))
            r = 8.5 + expand * 0.45
            p.drawRoundedRect(box.adjusted(-expand, -expand + dy, expand, expand + dy), r, r)
        bg = QColor(self.palette_.badge if self._hovered else self.palette_.card)
        border = QColor(self.palette_.accent if self._hovered else self.palette_.border)
        p.setPen(QPen(border, 1.2 if self._hovered else 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(box, 8.5, 8.5)
        ic_size = 18
        cx, cy = box.center().x(), box.center().y()
        icon("translate", self.palette_.accent, ic_size).paint(
            p, int(round(cx - ic_size / 2)), int(round(cy - ic_size / 2)), ic_size, ic_size
        )
