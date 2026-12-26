"""Full-screen region selector used for OCR (one overlay per monitor)."""

from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QScreen,
)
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

    def paintEvent(self, _: QPaintEvent) -> None:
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
        sx, sy = self._scale()
        label = f"{int(sel.width() * sx)} × {int(sel.height() * sy)}"
        fm = p.fontMetrics()
        bw = fm.horizontalAdvance(label) + 12
        bh = max(20, fm.height() + 4)
        bx = min(sel.left(), max(0, r.width() - bw))
        by = max(sel.top() - bh - 2, 0)
        p.setPen(QColor(255, 255, 255))
        p.fillRect(QRect(bx, by, bw, bh), QColor(0, 0, 0, 160))
        p.drawText(QRect(bx + 6, by, bw - 12, bh), Qt.AlignmentFlag.AlignVCenter, label)

    def _scale(self) -> tuple[float, float]:
        return self.shot.width() / max(1, self.width()), self.shot.height() / max(1, self.height())

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.RightButton:
            self.cancelled.emit()
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self.origin = self.current = e.position().toPoint()
            self.update()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self.origin is not None:
            self.current = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        if e.button() != Qt.MouseButton.LeftButton or self.origin is None:
            return
        self.current = e.position().toPoint()
        sel = self.selection()
        if sel.width() < 4 or sel.height() < 4:
            self.origin = self.current = None
            self.update()
            return
        sx, sy = self._scale()
        img = self.shot.toImage()
        src = QRect(
            int(sel.x() * sx), int(sel.y() * sy),
            max(1, int(sel.width() * sx)), max(1, int(sel.height() * sy)),
        ).intersected(img.rect())
        if src.isEmpty():
            self.origin = self.current = None
            self.update()
            return
        self.selected.emit(img.copy(src))

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()

    def closeEvent(self, e: QCloseEvent) -> None:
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
        target: _Overlay | None = None
        for screen in QGuiApplication.screens():
            shot = screen.grabWindow(0)
            ov = _Overlay(screen, shot, self.accent)
            ov.selected.connect(self._done)
            ov.cancelled.connect(self._cancel)
            ov.closed.connect(self._cancel)
            self.overlays.append(ov)
            ov.show()
            # Re-apply geometry after show() so mixed-DPI secondary monitors cover the full screen.
            ov.setGeometry(screen.geometry())
            if screen is cursor_screen:
                target = ov
        if not self.overlays:
            self.cancelled.emit()
            return
        if target is None:
            target = self.overlays[0]
        target.raise_()
        target.activateWindow()
        try:
            from ..platform.win32 import force_foreground
            force_foreground(int(target.winId()))
        except Exception:
            pass

    def _close_all(self) -> bool:
        """Close every overlay once; False if the session had already ended."""
        overlays, self.overlays = self.overlays, []
        for ov in overlays:
            try:
                ov.closed.disconnect(self._cancel)
            except (RuntimeError, TypeError):
                pass
            try:
                ov.close()
            except RuntimeError:
                pass
        return bool(overlays)

    def close(self) -> None:
        """Silently close all overlays without emitting ``cancelled`` (for app shutdown)."""
        self._close_all()

    def cancel(self) -> None:
        """Cancel the active session and emit ``cancelled`` if overlays were open."""
        self._cancel()

    def _done(self, img: QImage) -> None:
        if self._close_all():
            self.finished.emit(img)

    def _cancel(self) -> None:
        if self._close_all():
            self.cancelled.emit()
