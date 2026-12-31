"""Full-screen region selector used for OCR (one overlay per monitor)."""

from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QFont,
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
        self.shot = shot
        self.accent = QColor(accent)
        self.origin: QPoint | None = None
        self.current: QPoint | None = None
        self.hover_pos: QPoint | None = None
        self.setScreen(screen)
        self.setGeometry(screen.geometry())

    def selection(self) -> QRect:
        if self.origin is None or self.current is None:
            return QRect()
        return QRect(self.origin, self.current).normalized()

    def _paint_pill_frame(self, p: QPainter, rect: QRectF, radius: float = 7.0) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 82))
        p.drawRoundedRect(rect.translated(0, 2), radius, radius)
        p.setBrush(QColor(18, 20, 26, 244))
        p.setPen(QPen(QColor(255, 255, 255, 52), 1))
        p.drawRoundedRect(rect, radius, radius)

    def _paint_pill(self, p: QPainter, rect: QRectF, text: str, font: QFont | None = None,
                    radius: float = 7.0) -> None:
        p.save()
        if font is not None:
            p.setFont(font)
        self._paint_pill_frame(p, rect, radius)
        p.setPen(QColor(246, 248, 252))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()

    def _paint_idle(self, p: QPainter, dim: QColor) -> None:
        r = self.rect()
        p.fillRect(r, dim)
        if self.hover_pos is not None:
            hp = self.hover_pos
            gap = 8  # leave the exact pixel under the cursor tip unobstructed
            for color, width in ((QColor(0, 0, 0, 90), 2.0), (QColor(255, 255, 255, 160), 1.0)):
                p.setPen(QPen(color, width))
                if hp.x() - gap > r.left():
                    p.drawLine(r.left(), hp.y(), hp.x() - gap, hp.y())
                if hp.x() + gap < r.right():
                    p.drawLine(hp.x() + gap, hp.y(), r.right(), hp.y())
                if hp.y() - gap > r.top():
                    p.drawLine(hp.x(), r.top(), hp.x(), hp.y() - gap)
                if hp.y() + gap < r.bottom():
                    p.drawLine(hp.x(), hp.y() + gap, hp.x(), r.bottom())
        hint = tr("拖动鼠标选择要识别的区域，Esc 或右键取消")
        f = QFont(self.font())
        f.setPixelSize(13)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        fm = p.fontMetrics()
        pw = min(r.width() - 32, fm.horizontalAdvance(hint) + 32)
        ph = max(34, fm.height() + 14)
        self._paint_pill(p, QRectF((r.width() - pw) / 2, 30, pw, ph), hint, f)

    def _paint_corners(self, p: QPainter, frame: QRectF) -> None:
        arm = min(9.0, frame.width() / 3.0, frame.height() / 3.0)
        if arm < 3.0:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        outer = frame.adjusted(-0.5, -0.5, 0.5, 0.5)
        corners = (
            (outer.left(), outer.top(), arm, arm),
            (outer.right(), outer.top(), -arm, arm),
            (outer.left(), outer.bottom(), arm, -arm),
            (outer.right(), outer.bottom(), -arm, -arm),
        )
        # Dark outer halo behind pure white L-brackets so corners pop on both white and dark pages
        for color, width in ((QColor(0, 0, 0, 165), 3.6), (QColor(255, 255, 255, 245), 2.0)):
            p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for x, y, dx, dy in corners:
                p.drawLine(QPointF(x, y), QPointF(x + dx, y))
                p.drawLine(QPointF(x, y), QPointF(x, y + dy))
        p.restore()

    def _paint_size_badge(self, p: QPainter, sel: QRect, r: QRect) -> None:
        sx, sy = self._scale()
        dims = f"{int(sel.width() * sx)} × {int(sel.height() * sy)}"
        unit = " px"
        f_bold = QFont("Consolas", 11)
        f_bold.setStyleHint(QFont.StyleHint.Monospace)
        f_bold.setPixelSize(12)
        f_bold.setWeight(QFont.Weight.DemiBold)
        f_unit = QFont(f_bold)
        f_unit.setWeight(QFont.Weight.Normal)
        p.save()
        p.setFont(f_bold)
        dims_w = p.fontMetrics().horizontalAdvance(dims)
        p.setFont(f_unit)
        unit_w = p.fontMetrics().horizontalAdvance(unit)
        bw = dims_w + unit_w + 18
        bh = max(24, p.fontMetrics().height() + 8)
        bx = min(max(8, sel.left()), max(8, r.width() - bw - 8))
        by = sel.top() - bh - 10
        if by < 8:
            by = sel.top() + 10 if sel.height() > bh + 22 else min(r.height() - bh - 8, sel.bottom() + 10)
        rect = QRectF(bx, by, bw, bh)
        self._paint_pill_frame(p, rect, 6.0)
        tx = rect.left() + (rect.width() - (dims_w + unit_w)) / 2.0
        p.setFont(f_bold)
        p.setPen(QColor(246, 248, 252))
        p.drawText(QRectF(tx, rect.top(), dims_w + 1, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, dims)
        p.setFont(f_unit)
        p.setPen(QColor(168, 176, 194))
        p.drawText(QRectF(tx + dims_w, rect.top(), unit_w + 1, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, unit)
        p.restore()

    def paintEvent(self, _: QPaintEvent) -> None:
        p = QPainter(self)
        p.drawPixmap(self.rect(), self.shot)
        sel = self.selection()
        dim = QColor(8, 10, 16, 128)
        if sel.isNull() or sel.width() < 2:
            self._paint_idle(p, dim)
            return
        r = self.rect()
        p.fillRect(QRect(r.left(), r.top(), r.width(), sel.top() - r.top()), dim)
        p.fillRect(QRect(r.left(), sel.bottom() + 1, r.width(), r.bottom() - sel.bottom()), dim)
        p.fillRect(QRect(r.left(), sel.top(), sel.left() - r.left(), sel.height()), dim)
        p.fillRect(QRect(sel.right() + 1, sel.top(), r.right() - sel.right(), sel.height()), dim)
        # Draw border strictly outside the capture box so edge glyphs are never sliced
        frame = QRectF(sel).adjusted(-1.0, -1.0, 1.0, 1.0)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(0, 0, 0, 145), 2.5))
        p.drawRect(frame)
        p.setPen(QPen(self.accent, 1.5))
        p.drawRect(frame)
        self._paint_corners(p, frame)
        self._paint_size_badge(p, sel, r)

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
        pt = e.position().toPoint()
        if self.origin is not None:
            self.current = pt
        else:
            self.hover_pos = pt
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
