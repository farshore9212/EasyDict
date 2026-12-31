"""Small building blocks shared by the windows."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QIcon, QPainter, QPaintEvent, QShowEvent
from PySide6.QtWidgets import QAbstractButton, QFrame, QLabel, QLayout, QLayoutItem, QMenu, QToolButton, QWidget

from .theme import Palette, icon

DONE_MS = 1200


def menu_icon(name: str, palette: Palette, size: int = 14) -> QIcon:
    """Menu action icon that switches to ``accent_text`` when its row is hovered."""
    normal = icon(name, palette.secondary, size)
    active = icon(name, palette.accent_text, size)
    ic = QIcon()
    for dpr in (1.0, 2.0):
        ic.addPixmap(normal.pixmap(QSize(size, size), dpr, QIcon.Mode.Normal), QIcon.Mode.Normal)
        ic.addPixmap(active.pixmap(QSize(size, size), dpr, QIcon.Mode.Normal), QIcon.Mode.Active)
    return ic


class TrayMenu(QMenu):
    """QMenu that paints right-aligned muted shortcut hints stored on actions as ``edShortcut``."""

    def __init__(self, palette: Palette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette

    def add_shortcut_action(self, label: str, shortcut: str = "", icon_name: str = "") -> QAction:
        act = QAction(label, self)
        if icon_name:
            act.setIcon(menu_icon(icon_name, self._palette, 14))
        if shortcut:
            act.setProperty("edShortcut", shortcut)
        self.addAction(act)
        return act

    def _shortcut_font(self) -> QFont:
        f = QFont(self.font())
        px = f.pixelSize()
        if px > 0:
            f.setPixelSize(max(10, px - 1))
        return f

    def _required_width(self) -> int:
        fm_label = QFontMetrics(self.font())
        fm_seq = QFontMetrics(self._shortcut_font())
        needed = 0
        for act in self.actions():
            if act.isSeparator():
                continue
            lw = fm_label.horizontalAdvance(act.text())
            seq = act.property("edShortcut")
            sw = (fm_seq.horizontalAdvance(seq) + 38) if isinstance(seq, str) and seq else 0
            # 28px left gutter + 16px right margin + 10px menu frame padding
            needed = max(needed, 56 + lw + sw)
        return needed

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        hint.setWidth(max(hint.width(), self._required_width()))
        return hint

    def ensurePolished(self) -> None:
        super().ensurePolished()
        self.setMinimumWidth(self._required_width())

    def showEvent(self, e: QShowEvent) -> None:
        self.setMinimumWidth(self._required_width())
        super().showEvent(e)

    def paintEvent(self, e: QPaintEvent) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setFont(self._shortcut_font())
        active = self.activeAction()
        for act in self.actions():
            seq = act.property("edShortcut")
            if not isinstance(seq, str) or not seq:
                continue
            rect = self.actionGeometry(act)
            if not rect.isValid():
                continue
            selected = act is active and act.isEnabled()
            p.setPen(QColor(self._palette.accent_text if selected else self._palette.secondary))
            p.drawText(rect.adjusted(0, 0, -14, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, seq)
        p.end()


def repolish(widget: QWidget) -> None:
    """Refresh QSS rules that depend on a dynamic property (e.g. ``edFocused``, ``edStatus``)."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def divider(name: str = "Divider") -> QFrame:
    """A crisp 1 px horizontal hairline styled by the theme."""
    line = QFrame()
    line.setObjectName(name)
    line.setFixedHeight(1)
    return line


def keycap_label(text: str) -> QLabel:
    """A tactile rounded shortcut keycap badge styled by ``QLabel#Keycap``."""
    lbl = QLabel(text)
    lbl.setObjectName("Keycap")
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return lbl


class FlowLayout(QLayout):
    """Horizontal wrapping layout with vertical centering per row (for chips and tags)."""

    def __init__(self, parent: QWidget | None = None, h_spacing: int = 6, v_spacing: int = 4) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_space = h_spacing
        self._v_space = v_spacing

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), dry_run=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, dry_run=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect: QRect, dry_run: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        rows: list[list[tuple[QLayoutItem, QSize]]] = []
        cur_row: list[tuple[QLayoutItem, QSize]] = []
        x = area.x()
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            hint = item.sizeHint()
            if cur_row and x + hint.width() > area.right() + 1:
                rows.append(cur_row)
                cur_row = []
                x = area.x()
            cur_row.append((item, hint))
            x += hint.width() + self._h_space
        if cur_row:
            rows.append(cur_row)
        y = area.y()
        for row_idx, row in enumerate(rows):
            row_h = max(hint.height() for _, hint in row)
            if not dry_run:
                rx = area.x()
                for item, hint in row:
                    item.setGeometry(QRect(QPoint(rx, y + (row_h - hint.height()) // 2), hint))
                    rx += hint.width() + self._h_space
            y += row_h + (self._v_space if row_idx + 1 < len(rows) else 0)
        return (y - rect.y()) + m.bottom()


class Hint(QLabel):
    """Small gray explanation, wrapped to the width of the form.

    ``QFormLayout`` reserves the size hint's height, which Qt computes for a much narrower
    label: without the overrides every hint is followed by one or two empty lines."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.setObjectName("Secondary")
        self.setWordWrap(True)

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self.fontMetrics().height())

    def minimumSizeHint(self) -> QSize:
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
    button.setIcon(icon("check", palette.success, button.property("edIconSize")))
    QTimer.singleShot(DONE_MS, button, lambda: set_icon(
        button, button.property("edIconName"), button.property("edIconColor")))
