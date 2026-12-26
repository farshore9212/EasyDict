"""Colors, stylesheet and SVG icons."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..config import config_dir


@dataclass(frozen=True)
class Palette:
    name: str
    window: str
    card: str
    input: str
    text: str
    secondary: str
    border: str
    accent: str
    accent_text: str
    hover: str
    error: str
    badge: str
    accent_fill: str    # background under accent_text (buttons, selections); accent itself is for text
    control: str        # outline that must be seen: check boxes, scroll bar handles
    disabled: str


# Contrast is checked by tests/test_theme.py: 4.5:1 for text, 3:1 for control outlines (WCAG AA).
LIGHT = Palette("light", window="#f2f2f5", card="#ffffff", input="#ffffff", text="#1d1d1f",
                secondary="#66666b", border="#e1e1e6", accent="#2563eb", accent_text="#ffffff",
                hover="#e9e9ee", error="#d02a20", badge="#eef3fe",
                accent_fill="#2563eb", control="#85858b", disabled="#a9a9af")
DARK = Palette("dark", window="#1c1c1e", card="#2a2a2d", input="#232325", text="#f2f2f7",
               secondary="#a4a4aa", border="#3a3a3d", accent="#7aa5ff", accent_text="#ffffff",
               hover="#38383b", error="#ff7a6e", badge="#26324a",
               accent_fill="#3b6fe3", control="#7c7c82", disabled="#66666b")


def current_palette(theme: str) -> Palette:
    if theme == "dark":
        return DARK
    if theme == "light":
        return LIGHT
    try:
        scheme = QGuiApplication.styleHints().colorScheme()
        return DARK if scheme == Qt.ColorScheme.Dark else LIGHT
    except Exception:
        return LIGHT


def sync_color_scheme(theme: str) -> None:
    """Tell Qt which scheme the app uses, so what the stylesheet does not draw (window title bars,
    file dialogs, native arrows) matches it even when Windows itself is set to the other one."""
    hints = QGuiApplication.styleHints()
    if not hasattr(hints, "setColorScheme"):    # Qt < 6.8
        return
    if theme in ("light", "dark"):
        hints.setColorScheme(Qt.ColorScheme.Dark if theme == "dark" else Qt.ColorScheme.Light)
    else:
        hints.unsetColorScheme()


def qt_palette(p: Palette) -> QPalette:
    """The same colors as a ``QPalette``: widgets read some of them from there, whatever the QSS says."""
    pal = QPalette()
    role = QPalette.ColorRole
    for r, color in ((role.Window, p.window), (role.Base, p.input), (role.AlternateBase, p.window),
                     (role.Button, p.card), (role.WindowText, p.text), (role.Text, p.text),
                     (role.ButtonText, p.text), (role.ToolTipBase, p.card), (role.ToolTipText, p.text),
                     (role.Highlight, p.accent_fill), (role.HighlightedText, p.accent_text),
                     (role.Link, p.accent), (role.LinkVisited, p.accent), (role.PlaceholderText, p.secondary)):
        pal.setColor(r, QColor(color))
    for r in (role.WindowText, role.Text, role.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, r, QColor(p.disabled))
    return pal


def _icons_dir() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "easydict_win" / "resources" / "icons"
        if bundled.is_dir():
            return bundled
    return Path(__file__).resolve().parents[1] / "resources" / "icons"


def qss_icons(p: Palette) -> list[tuple[str, str]]:
    """(icon, color) of the SVG files the stylesheet refers to; scripts/make_icon.py bundles them."""
    return [("chevron-up", p.secondary), ("chevron-down", p.secondary), ("check", p.accent_text)]


def qss_icon_filename(name: str, color: str) -> str:
    return f"{name}-{color.lstrip('#')}.svg"


def qss_icon_markup(name: str, color: str) -> str:
    return svg_markup(name, color, 2.2)


def _asset(name: str, color: str) -> str:
    """Return a filesystem URL path for a QSS icon SVG (bundled first, else atomic cache)."""
    filename = qss_icon_filename(name, color)
    bundled = _icons_dir() / filename
    if bundled.is_file():
        return bundled.as_posix()
    folder = config_dir() / "cache" / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    if not path.is_file():
        tmp = path.with_suffix(".svg.tmp")
        tmp.write_text(qss_icon_markup(name, color), encoding="utf-8")
        tmp.replace(path)
    return path.as_posix()


def stylesheet(p: Palette, font_size: int = 14) -> str:
    up, down, check = (_asset(name, color) for name, color in qss_icons(p))
    small = font_size - 2
    return f"""
    * {{ font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", sans-serif; font-size: {font_size}px; color: {p.text}; }}
    #QueryWindow, #SettingsDialog, #HistoryWindow, QDialog {{ background: {p.window}; }}
    #QueryRoot {{ background: {p.window}; border: 1px solid {p.border}; border-radius: 10px; }}
    #QueryRoot[nativeFrame="true"] {{ border: none; border-radius: 0; }}
    #TitleBar QLabel#Title {{ color: {p.secondary}; font-weight: 600; font-size: {font_size - 1}px; }}
    #InputCard, #ResultCard {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 8px; }}
    #ResultHeader {{ border: 1px solid transparent; border-radius: 6px; }}
    #ResultHeader:hover {{ background: {p.hover}; }}
    #ResultHeader:focus {{ border-color: {p.accent}; }}

    QLabel#Secondary, QLabel#Status {{ color: {p.secondary}; font-size: {small}px; }}
    QLabel#ServiceName {{ font-weight: 600; }}
    QLabel#Section {{ font-weight: 600; font-size: {font_size + 1}px; padding-top: 10px; }}
    QLabel#Error {{ color: {p.error}; }}
    QLabel#Phonetic {{ color: {p.secondary}; }}
    QLabel#Notice {{ color: {p.error}; font-size: {small}px; }}

    QToolButton {{ border: 1px solid transparent; border-radius: 6px; padding: 2px; background: transparent; }}
    QToolButton:hover {{ background: {p.hover}; }}
    QToolButton:pressed, QToolButton:checked {{ background: {p.badge}; }}
    QToolButton:focus {{ border-color: {p.accent}; }}
    QPushButton {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 6px; padding: 5px 14px; }}
    QPushButton:hover, QPushButton:focus {{ border-color: {p.accent}; }}
    QPushButton:pressed {{ background: {p.hover}; }}
    QPushButton#Primary {{ background: {p.accent_fill}; color: {p.accent_text}; border-color: {p.accent_fill}; }}
    QPushButton#Primary:hover, QPushButton#Primary:focus {{ border-color: {p.text}; }}
    QPushButton:disabled, QPushButton#Primary:disabled {{ background: {p.window}; color: {p.disabled}; border-color: {p.border}; }}

    QPlainTextEdit#InputEdit {{ background: transparent; border: none; selection-background-color: {p.accent_fill}; selection-color: {p.accent_text}; }}
    QTextBrowser#ResultContent {{ background: transparent; border: none; padding: 0; selection-background-color: {p.accent_fill}; selection-color: {p.accent_text}; }}
    QLineEdit, QAbstractSpinBox {{ background: {p.input}; border: 1px solid {p.border}; border-radius: 6px; padding: 4px 6px; min-height: 20px; }}
    QLineEdit:focus, QAbstractSpinBox:focus {{ border-color: {p.accent}; }}
    QAbstractSpinBox {{ padding: 4px 0; }}
    QAbstractSpinBox QLineEdit {{ background: transparent; border: none; padding: 0 8px; }}
    QComboBox QLineEdit {{ background: transparent; border: none; padding: 0; }}
    QAbstractSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 20px; border: none; }}
    QAbstractSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 20px; border: none; }}
    QAbstractSpinBox::up-arrow {{ image: url("{up}"); width: 10px; height: 10px; }}
    QAbstractSpinBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}

    QComboBox {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 6px; padding: 3px 8px; min-height: 22px; }}
    QComboBox:hover, QComboBox:focus {{ border-color: {p.accent}; }}
    QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 20px; border: none; }}
    QComboBox::down-arrow {{ image: url("{down}"); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{ background: {p.card}; border: 1px solid {p.border}; selection-background-color: {p.accent_fill}; selection-color: {p.accent_text}; outline: none; }}

    QCheckBox {{ spacing: 8px; }}
    QCheckBox:disabled {{ color: {p.disabled}; }}
    QCheckBox::indicator, QListWidget::indicator {{ width: 14px; height: 14px; border: 1px solid {p.control}; border-radius: 4px; background: {p.input}; }}
    QCheckBox::indicator:hover, QListWidget::indicator:hover {{ border-color: {p.accent}; }}
    QCheckBox::indicator:checked, QListWidget::indicator:checked {{ background: {p.accent_fill}; border-color: {p.accent_fill}; image: url("{check}"); }}
    QCheckBox::indicator:focus {{ border: 2px solid {p.accent}; width: 12px; height: 12px; }}
    QCheckBox::indicator:checked:focus {{ border-color: {p.text}; }}
    QCheckBox::indicator:disabled {{ border-color: {p.border}; background: {p.window}; }}
    QCheckBox::indicator:checked:disabled {{ border-color: {p.disabled}; background: {p.disabled}; }}
    QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled {{ background: {p.window}; color: {p.disabled}; }}

    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
    QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
    QScrollBar::handle {{ background: {p.control}; border-radius: 2px; }}
    QScrollBar::handle:hover {{ background: {p.secondary}; }}
    QScrollBar::handle:vertical {{ min-height: 30px; }}
    QScrollBar::handle:horizontal {{ min-width: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    QTabWidget::pane {{ border: 1px solid {p.border}; border-radius: 8px; background: {p.card}; top: -1px; }}
    QTabBar::tab {{ padding: 6px 16px; border: none; border-bottom: 2px solid transparent; color: {p.secondary}; }}
    QTabBar::tab:hover {{ color: {p.text}; }}
    QTabBar::tab:selected {{ color: {p.accent}; border-bottom-color: {p.accent}; }}
    QTabBar::tab:selected:focus {{ background: {p.badge}; }}

    QListWidget, QTreeWidget {{ background: {p.input}; border: 1px solid {p.border}; border-radius: 6px; outline: none; }}
    QListWidget:focus, QTreeWidget:focus {{ border-color: {p.accent}; }}
    QListWidget::item {{ padding: 5px; border-radius: 4px; }}
    QListWidget::item:hover, QTreeWidget::item:hover {{ background: {p.hover}; }}
    QListWidget::item:selected, QTreeWidget::item:selected {{ background: {p.badge}; color: {p.text}; }}
    QTreeWidget {{ alternate-background-color: {p.window}; }}
    QTreeWidget::item {{ padding: 4px 6px; }}
    QHeaderView, QHeaderView::section {{ background: {p.card}; color: {p.secondary}; border: none; }}
    QHeaderView::section {{ border-bottom: 1px solid {p.border}; padding: 5px 6px; }}

    QMenu {{ background: {p.card}; border: 1px solid {p.border}; padding: 4px; }}
    QMenu::item {{ padding: 5px 24px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {p.accent_fill}; color: {p.accent_text}; }}
    QMenu::separator {{ height: 1px; background: {p.border}; margin: 4px 8px; }}
    QToolTip {{ background: {p.card}; color: {p.text}; border: 1px solid {p.border}; padding: 3px; }}
    """


# 24x24 stroke icons (drawn for this project). "currentColor" is replaced at render time.
_SVG = {
    "copy": '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h8"/>',
    "speaker": '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z" fill="currentColor"/><path d="M15.5 9a4 4 0 0 1 0 6"/><path d="M18 6.5a7.5 7.5 0 0 1 0 11"/>',
    "pin": '<path d="M9 4h6l-1 6 3.5 3.5h-11L10 10z"/><path d="M12 13.5V20"/>',
    "settings": '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    "swap": '<path d="M7 7h12l-3-3M17 17H5l3 3"/>',
    "check": '<path d="M5.5 12.5l4.5 4.5 8.5-9.5"/>',
    "chevron-down": '<path d="M6 9l6 6 6-6"/>',
    "chevron-up": '<path d="M6 15l6-6 6 6"/>',
    "chevron-right": '<path d="M9 6l6 6-6 6"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "clear": '<circle cx="12" cy="12" r="8"/><path d="M9.5 9.5l5 5M14.5 9.5l-5 5"/>',
    "camera": '<path d="M4 8h3l1.5-2h7L17 8h3v11H4z"/><circle cx="12" cy="13" r="3.2"/>',
    "link": '<path d="M14 5h5v5M19 5l-8 8"/><path d="M17 14v5H5V7h5"/>',
    "translate": '<path d="M4 6h9M8.5 4v2c0 4-2 7-4.5 8.5M6.5 10c1 2 3 3.5 5 4"/><path d="M13 20l3.5-8 3.5 8M14.2 17.5h4.6"/>',
    "history": '<path d="M4.5 12a7.5 7.5 0 1 0 2.4-5.5"/><path d="M4 4.5v3.5h3.5"/><path d="M12 8v4.2l2.8 1.8"/>',
    "star": '<path d="M12 4l2.4 5 5.4.7-4 3.8 1 5.4-4.8-2.6-4.8 2.6 1-5.4-4-3.8 5.4-.7z"/>',
    "star-filled": '<path d="M12 4l2.4 5 5.4.7-4 3.8 1 5.4-4.8-2.6-4.8 2.6 1-5.4-4-3.8 5.4-.7z" fill="currentColor"/>',
    "retry": '<path d="M19 12a7 7 0 1 1-2-4.9"/><path d="M19 4v4h-4"/>',
}


def svg_markup(name: str, color: str, stroke: float = 1.8) -> str:
    body = _SVG[name].replace("currentColor", color)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')


_cache: dict[tuple[object, ...], QIcon] = {}


def icon(name: str, color: str, size: int = 18) -> QIcon:
    key = (name, color, size)
    if key in _cache:
        return _cache[key]
    renderer = QSvgRenderer(QByteArray(svg_markup(name, color).encode()))
    ic = QIcon()
    for scale in (1, 2):
        img = QImage(QSize(size * scale, size * scale), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
        painter.end()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(scale)
        ic.addPixmap(pm)
    _cache[key] = ic
    return ic


APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#4f8cff"/><stop offset="1" stop-color="#2a5bd7"/></linearGradient></defs>
<rect x="12" y="12" width="232" height="232" rx="56" fill="url(#g)"/>
<path d="M70 70h70M105 58v12c0 30-14 52-34 64M90 104c8 16 22 28 38 34" fill="none" stroke="#fff" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M128 198l30-70 30 70M139 174h38" fill="none" stroke="#fff" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""


_app_icon: QIcon | None = None


def app_icon() -> QIcon:
    global _app_icon
    if _app_icon is not None:
        return _app_icon
    renderer = QSvgRenderer(QByteArray(APP_ICON_SVG.encode()))
    ic = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        ic.addPixmap(QPixmap.fromImage(img))
    _app_icon = ic
    return ic
