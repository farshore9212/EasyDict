"""Full-screen region selector used for OCR (one overlay per monitor)."""

from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QKeyEvent, QPainter, QPen, QPixmap, QScreen
from PySide6.QtWidgets import QWidget

from ..i18n import tr


class _Overlay(QWidget):
    selected = Signal(QImage)
    cancelled = Signal()
    closed = Signal()

    def __init__(self, screen: QScreen, shot: QPixmap, accent: str) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.screen_ = screen
        self.shot = shot
        self.accent = QColor(accent)
        self.origin: QPoint | None = None
        self.current: QPoint | None = None
        self.setScreen(screen)
        self.setGeometry(screen.geometry())

    def selection(self) -> QRect:
        if self.origin is None or self.current is None:
            return QRect()
        return QRect(self.origin, self.current).normalized()

    def paintEvent(self, _):  # noqa: N802
        p = QPainter(self)
        p.drawPixmap(self.rect(), self.shot)
        sel = self.selection()
        dim = QColor(0, 0, 0, 110)
        if sel.isNull() or sel.width() < 2:
            p.fillRect(self.rect(), dim)
            p.setPen(QColor(255, 255, 255))
            p.drawText(self.rect().adjusted(0, 40, 0, 0), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                       tr("拖动鼠标选择要识别的区域，Esc 或右键取消"))
            return
        r = self.rect()
        p.fillRect(QRect(r.left(), r.top(), r.width(), sel.top() - r.top()), dim)
        p.fillRect(QRect(r.left(), sel.bottom() + 1, r.width(), r.bottom() - sel.bottom()), dim)
        p.fillRect(QRect(r.left(), sel.top(), sel.left() - r.left(), sel.height()), dim)
        p.fillRect(QRect(sel.right() + 1, sel.top(), r.right() - sel.right(), sel.height()), dim)
        p.setPen(QPen(self.accent, 2))
        p.drawRect(sel)
        scale = self._scale()
        label = f"{int(sel.width() * scale)} × {int(sel.height() * scale)}"
        p.setPen(QColor(255, 255, 255))
        p.fillRect(QRect(sel.left(), max(sel.top() - 22, 0), 90, 20), QColor(0, 0, 0, 160))
        p.drawText(QRect(sel.left() + 4, max(sel.top() - 22, 0), 86, 20), Qt.AlignmentFlag.AlignVCenter, label)

    def _scale(self) -> float:
        return self.shot.width() / max(1, self.width())

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.RightButton:
            self.cancelled.emit()
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self.origin = self.current = e.position().toPoint()
            self.update()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self.origin is not None:
            self.current = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() != Qt.MouseButton.LeftButton or self.origin is None:
            return
        self.current = e.position().toPoint()
        sel = self.selection()
        if sel.width() < 4 or sel.height() < 4:
            self.origin = self.current = None
            self.update()
            return
        s = self._scale()
        src = QRect(int(sel.x() * s), int(sel.y() * s), int(sel.width() * s), int(sel.height() * s))
        img = self.shot.toImage().copy(src)
        self.selected.emit(img)

    def keyPressEvent(self, e: QKeyEvent):  # noqa: N802
        if e.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()

    def closeEvent(self, e):  # noqa: N802
        self.closed.emit()  # Alt+F4 or the system closing it: the session must still end
        super().closeEvent(e)


class ScreenshotSession(QObject):
    """Usage: ``session.finished.connect(...)``; ``session.start()``."""

    finished = Signal(QImage)
    cancelled = Signal()

    def __init__(self, accent: str = "#2f6fed", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.accent = accent
        self.overlays: list[_Overlay] = []

    def start(self) -> None:
        cursor_screen = QGuiApplication.screenAt(QCursor.pos())
        for screen in QGuiApplication.screens():
            shot = screen.grabWindow(0)
            ov = _Overlay(screen, shot, self.accent)
            ov.selected.connect(self._done)
            ov.cancelled.connect(self._cancel)
            ov.closed.connect(self._cancel)
            self.overlays.append(ov)
            ov.show()
            if screen is cursor_screen:
                ov.raise_()
                ov.activateWindow()
                try:
                    from ..platform.win32 import force_foreground
                    force_foreground(int(ov.winId()))
                except Exception:
                    pass

    def _close_all(self) -> bool:
        """Close every overlay once; False if the session had already ended."""
        overlays, self.overlays = self.overlays, []
        for ov in overlays:
            ov.closed.disconnect(self._cancel)
            ov.close()
        return bool(overlays)

    def _done(self, img: QImage) -> None:
        if self._close_all():
            self.finished.emit(img)

    def _cancel(self) -> None:
        if self._close_all():
            self.cancelled.emit()
