"""The small floating "query" icon shown after selecting text with the mouse."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QEnterEvent, QGuiApplication, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from .theme import Palette, icon

SIZE = 30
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
        cur = QCursor.pos()
        pos = QPoint(cur.x() + 8, cur.y() - SIZE - 8)
        screen = QGuiApplication.screenAt(cur) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            if pos.y() < area.top():
                pos.setY(cur.y() + 12)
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
            self.hide()
            self.triggered.emit()

    def enterEvent(self, e: QEnterEvent) -> None:
        self._hide_timer.stop()
        if self.hover_mode:
            self._hover_timer.start()
        super().enterEvent(e)

    def leaveEvent(self, e: QEvent) -> None:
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
        p.setPen(QColor(self.palette_.border))
        p.setBrush(QColor(self.palette_.card))
        p.drawRoundedRect(QRectF(0.5, 0.5, SIZE - 1, SIZE - 1), 8, 8)
        icon("translate", self.palette_.accent, 20).paint(p, 5, 5, 20, 20)
