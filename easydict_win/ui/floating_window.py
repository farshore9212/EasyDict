"""The frame around the query window: position, auto-hide, and a height that follows the content."""

from __future__ import annotations

import logging
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QEnterEvent,
    QGuiApplication,
    QHideEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import QApplication, QFrame, QScrollArea, QSizeGrip, QVBoxLayout, QWidget

from ..config import ConfigStore
from ..platform import win32
from .theme import Palette

log = logging.getLogger(__name__)


class _SubtleSizeGrip(QSizeGrip):
    """Minimal 2-stroke corner resize affordance instead of Fusion's heavy dotted triangle."""

    def __init__(self, parent: QWidget, color: str) -> None:
        super().__init__(parent)
        self._color = color
        self._hovered = False
        self.setFixedSize(14, 14)

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def enterEvent(self, e: QEnterEvent) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e: QEvent) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(self._color)
        c.setAlpha(185 if self._hovered else 105)
        p.setPen(QPen(c, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        w, h = float(self.width()), float(self.height())
        p.drawLine(QPointF(w - 8.5, h - 3.0), QPointF(w - 3.0, h - 8.5))
        p.drawLine(QPointF(w - 4.5, h - 3.0), QPointF(w - 3.0, h - 4.5))


class TitleBar(QFrame):
    """Drag area for the frameless window."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setObjectName("TitleBar")
        self._window = window
        self._drag: QPoint | None = None

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and handle.startSystemMove():
                return
            self._drag = e.globalPosition().toPoint() - self._window.frameGeometry().topLeft()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._drag is not None:
            self._window.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        self._drag = None


class FloatingWindow(QWidget):
    """A frameless tool window on top of the others. ``root_layout`` takes the fixed parts above
    :attr:`results_scroll`, whose content decides the height when that is automatic."""

    hidden = Signal()

    def __init__(self, store: ConfigStore, palette: Palette) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.store, self.palette_ = store, palette
        # Windows 11 draws rounded corners + shadow for us (decided before the native
        # window exists, because translucency cannot be toggled afterwards).
        self.native_frame = win32.supports_native_corners()
        if not self.native_frame:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.pinned = False
        self._suppress_auto_hide_count = 0
        self.deactivated_at = 0.0
        self.no_auto_hide_until = 0.0  # e.g. the 2nd click of a tray double-click
        self.auto_hidden_at = 0.0      # when focus loss / an outside click last hid the window
        s = store.settings
        self.resize(s.window_width, s.window_height)
        # Auto height: the window grows with the results up to this cap, which the
        # user sets by dragging the size grip (programmatic resizes don't count).
        self._height_cap = s.window_height
        self._auto_resizing = False
        self._fit_pending = False
        self._grip_held = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.root = QFrame()
        self.root.setObjectName("QueryRoot")
        self.root.setProperty("nativeFrame", self.native_frame)
        outer.addWidget(self.root)
        self.root_layout = QVBoxLayout(self.root)
        self.root_layout.setContentsMargins(12, 6, 12, 10)
        self.root_layout.setSpacing(8)
        self.results_scroll = QScrollArea()
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.size_grip = _SubtleSizeGrip(self.root, palette.control)
        self.size_grip.installEventFilter(self)

    def _add_results(self, holder: QWidget) -> None:
        """Finish the layout with the scrolling part and corner size grip."""
        self.results_scroll.setWidget(holder)
        self.root_layout.addWidget(self.results_scroll, 1)
        self.size_grip.raise_()
        self._place_grip()
        # Card updates, collapses and input growth all post LayoutRequest events.
        holder.installEventFilter(self)
        self.root.installEventFilter(self)

    def _place_grip(self) -> None:
        self.size_grip.move(
            max(0, self.root.width() - self.size_grip.width() - 3),
            max(0, self.root.height() - self.size_grip.height() - 3),
        )
        self.size_grip.raise_()

    @property
    def suppress_auto_hide(self) -> bool:
        return self._suppress_auto_hide_count > 0

    @suppress_auto_hide.setter
    def suppress_auto_hide(self, value: bool) -> None:
        if value:
            self._suppress_auto_hide_count += 1
        else:
            self._suppress_auto_hide_count = max(0, self._suppress_auto_hide_count - 1)

    def apply_native_frame(self) -> bool:
        """Apply DWM corners/shadow/border color; needs the native window handle."""
        if not self.native_frame:
            return False
        c = QColor(self.palette_.border)
        ok = win32.apply_native_frame(int(self.winId()), (c.red(), c.green(), c.blue()))
        if not ok:
            log.info("native window frame unavailable; using the painted frame")
        return ok

    def showEvent(self, e: QShowEvent) -> None:
        super().showEvent(e)
        self._place_grip()
        self.apply_native_frame()

    # --------------------------------------------------------- show / hide
    def show_at(self, pos: QPoint | None = None) -> None:
        if pos is None:
            pos = self.pos() if self.isVisible() else self._default_position()
        self.move(self._clamp(pos))
        self.show()
        self.schedule_fit()
        self.raise_()
        self.activateWindow()
        try:
            win32.force_foreground(int(self.winId()))
        except Exception:
            log.debug("force_foreground failed", exc_info=True)

    def _default_position(self) -> QPoint:
        """Centered in the upper part of the screen with the mouse."""
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return self.pos()
        area = screen.availableGeometry()
        return QPoint(area.center().x() - self.width() // 2, area.top() + area.height() // 6)

    def show_inactive(self) -> None:
        """Show the window where it was, without taking the focus from the program in use."""
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        try:
            self.show()
        finally:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.schedule_fit()

    def show_near_cursor(self) -> None:
        cur = QCursor.pos()
        screen = QGuiApplication.screenAt(cur) or QGuiApplication.primaryScreen()
        x, y = cur.x() + 12, cur.y() + 16
        if screen is not None:
            area = screen.availableGeometry()
            if x + self.width() > area.right():
                x = cur.x() - self.width() - 12
            if y + self.height() > area.bottom():
                y = cur.y() - self.height() - 12
            x = max(min(x, area.right() - self.width()), area.left())
            y = max(min(y, area.bottom() - self.height()), area.top())
        self.show_at(QPoint(x, y))

    def _clamp(self, pos: QPoint) -> QPoint:
        center = QPoint(pos.x() + self.width() // 2, pos.y() + self.height() // 2)
        screen = (
            QGuiApplication.screenAt(center)
            or QGuiApplication.screenAt(pos)
            or QGuiApplication.screenAt(QCursor.pos())
            or QGuiApplication.primaryScreen()
        )
        if screen is None:
            return pos
        area: QRect = screen.availableGeometry()
        # max() last: if the window is larger than the work area, keep its top-left (and
        # so the title bar, the only drag handle) on screen
        x = max(min(pos.x(), area.right() - self.width()), area.left())
        y = max(min(pos.y(), area.bottom() - self.height()), area.top())
        return QPoint(x, y)

    def maybe_auto_hide(self) -> None:
        s = self.store.settings
        if (self.isVisible() and not self.pinned and s.hide_on_deactivate and not self.suppress_auto_hide
                and time.monotonic() >= self.no_auto_hide_until):
            self.hide()
            self.auto_hidden_at = time.monotonic()

    def changeEvent(self, e: QEvent) -> None:
        if e.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self.deactivated_at = time.monotonic()
            # delay: a combo-box popup or our own dialogs may be taking focus
            QTimer.singleShot(150, self, self._check_deactivated)
        super().changeEvent(e)

    def _check_deactivated(self) -> None:
        if not self.isActiveWindow() and QApplication.activeWindow() is None:
            self.maybe_auto_hide()

    # ------------------------------------------------------------ auto height
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:
            self.schedule_fit()
        elif obj is self.size_grip and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            self._grip_held = event.type() == QEvent.Type.MouseButtonPress
        return super().eventFilter(obj, event)

    def schedule_fit(self) -> None:
        if self.store.settings.window_auto_height and not self._fit_pending:
            self._fit_pending = True
            QTimer.singleShot(0, self, self._fit_height)

    def desired_height(self) -> int:
        """Window height that shows all results without scrolling (uncapped)."""
        holder = self.results_scroll.widget()
        lay = holder.layout() if holder is not None else None
        if lay is None:
            return self.height()
        width = self.results_scroll.viewport().width()
        content = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        chrome = self.height() - self.results_scroll.viewport().height()
        return chrome + content + 4

    def height_limit(self) -> int:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return max(200, self._height_cap)
        return max(200, min(self._height_cap, screen.availableGeometry().height() - 40))

    def _fit_height(self) -> None:
        self._fit_pending = False
        if not self.store.settings.window_auto_height or not self.isVisible():
            return
        target = max(self.minimumSizeHint().height(), min(self.desired_height(), self.height_limit()))
        if abs(target - self.height()) > 1:
            self._resize_programmatically(self.width(), target)

    def refresh_height(self) -> None:
        """Apply a changed window_auto_height setting."""
        if self.store.settings.window_auto_height:
            self.schedule_fit()
        else:
            self._resize_programmatically(self.width(), self._height_cap)

    def _resize_programmatically(self, width: int, height: int) -> None:
        self._auto_resizing = True
        try:
            self.resize(width, height)
            if self.isVisible():
                self.move(self._clamp(self.pos()))  # keep the grown window on screen
        finally:
            self._auto_resizing = False

    def resizeEvent(self, e: QResizeEvent) -> None:
        # Only a user drag that changes the *height* sets the cap: widening a window that
        # auto-height has shrunk must not turn the shrunk height into the new maximum.
        # A size-grip drag also posts a LayoutRequest (_fit_pending) before the resize,
        # so while the grip is held the resize is the user's regardless.
        if (self.isVisible() and not self._auto_resizing and (self._grip_held or not self._fit_pending)
                and e.oldSize().isValid() and e.size().height() != e.oldSize().height()):
            self._height_cap = self.height()
        super().resizeEvent(e)
        self._place_grip()

    def save_size(self) -> None:
        s = self.store.settings
        height = self._height_cap if s.window_auto_height else self.height()
        if (self.width(), height) != (s.window_width, s.window_height):
            s.window_width, s.window_height = self.width(), height
            self._height_cap = height
            self.store.save()

    def hideEvent(self, e: QHideEvent) -> None:
        self._grip_held = False
        self.save_size()
        self.hidden.emit()
        super().hideEvent(e)

    def closeEvent(self, e: QCloseEvent) -> None:
        e.ignore()
        self.hide()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(e)
