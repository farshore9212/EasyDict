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
    border_subtle: str
    accent_hover: str
    accent_pressed: str
    error_bg: str
    error_border: str
    success: str
    success_bg: str
    warning: str
    warning_bg: str
    warning_border: str
    star: str
    code_bg: str
    chip_bg: str
    btn_bg: str
    success_border: str
    skeleton: str
    skeleton_peak: str


# Contrast is checked by tests/test_theme.py: 4.5:1 for text, 3:1 for control outlines (WCAG AA).
LIGHT = Palette(
    name="light",
    window="#f4f5f8",
    card="#ffffff",
    input="#ffffff",
    text="#18181b",
    secondary="#5c606c",
    border="#dfe2ea",
    accent="#225ce0",
    accent_text="#ffffff",
    hover="#eaeef5",
    error="#c92a2a",
    badge="#eaf1ff",
    accent_fill="#2563eb",
    control="#777e8c",
    disabled="#9ea4b2",
    border_subtle="#ebedf3",
    accent_hover="#1d4ed8",
    accent_pressed="#1e40af",
    error_bg="#fef0f0",
    error_border="#f4c4c4",
    success="#16794b",
    success_bg="#eaf7f0",
    warning="#945700",
    warning_bg="#fff6e6",
    warning_border="#f0cf8c",
    star="#a85f00",
    code_bg="#f4f5f9",
    chip_bg="#f0f2f7",
    btn_bg="#f8f9fc",
    success_border="#b7e4cc",
    skeleton="#dfe3ec",
    skeleton_peak="#eef1f7",
)
DARK = Palette(
    name="dark",
    window="#16171b",
    card="#202228",
    input="#1b1d23",
    text="#f1f3f7",
    secondary="#9ea5b5",
    border="#323642",
    accent="#7aa8ff",
    accent_text="#ffffff",
    hover="#2b2e37",
    error="#ff8078",
    badge="#21304d",
    accent_fill="#3467db",
    control="#7c8396",
    disabled="#626878",
    border_subtle="#292c36",
    accent_hover="#3b6de0",
    accent_pressed="#2b58c2",
    error_bg="#361e20",
    error_border="#663438",
    success="#4ade80",
    success_bg="#183024",
    warning="#fbbf24",
    warning_bg="#332815",
    warning_border="#5e471e",
    star="#f5b82e",
    code_bg="#181a20",
    chip_bg="#292d38",
    btn_bg="#282b34",
    success_border="#27573f",
    skeleton="#383e4e",
    skeleton_peak="#4e566b",
)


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
    for r, color in ((role.Window, p.window), (role.Base, p.input), (role.AlternateBase, p.code_bg),
                     (role.Button, p.btn_bg), (role.WindowText, p.text), (role.Text, p.text),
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
    return [
        ("chevron-up", p.secondary),
        ("chevron-down", p.secondary),
        ("check", p.accent_text),
        ("check", p.accent),
    ]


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
    up, down, check, menu_check = (_asset(name, color) for name, color in qss_icons(p))
    small = max(10, font_size - 2)
    tiny = max(10, font_size - 3)
    return f"""
    * {{ font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif; font-size: {font_size}px; color: {p.text}; }}
    #QueryWindow, #SettingsDialog, #HistoryWindow, QDialog {{ background: {p.window}; }}
    #QueryRoot {{ background: {p.window}; border: 1px solid {p.border}; border-radius: 12px; }}
    #QueryRoot[nativeFrame="true"] {{ border: none; border-radius: 0; }}
    #TitleBar QLabel#Title {{ color: {p.text}; font-weight: 700; font-size: {font_size - 1}px; }}

    #InputCard {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 10px; }}
    #InputCard[edFocused="true"] {{ border-color: {p.accent}; }}
    #ResultCard {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 10px; }}
    #EmptyStateCard {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 10px; }}
    #InfoCard {{ background: {p.code_bg}; border: 1px solid {p.border_subtle}; border-radius: 8px; }}
    #CardDivider, #Divider {{ background: {p.border_subtle}; border: none; }}

    #ResultHeader {{ border: 1px solid transparent; border-radius: 7px; }}
    #ResultHeader:hover {{ background: {p.hover}; }}
    #ResultHeader:focus {{ border-color: {p.accent}; }}

    QLabel#Secondary {{ color: {p.secondary}; font-size: {small}px; }}
    QLabel#DetectedBadge {{ background: {p.chip_bg}; color: {p.secondary}; border-radius: 5px; padding: 2px 8px; font-size: {small}px; }}
    QLabel#ServiceName {{ font-weight: 700; color: {p.text}; }}
    QLabel#ServiceTitle {{ font-weight: 700; font-size: {font_size + 2}px; color: {p.text}; padding: 0; }}
    QLabel#Headword {{ font-weight: 700; font-size: {font_size + 3}px; color: {p.text}; }}
    QLabel#Section {{ font-weight: 700; font-size: {font_size + 1}px; color: {p.text}; padding-top: 6px; }}
    QLabel#KindPill {{ background: {p.chip_bg}; color: {p.secondary}; border: 1px solid {p.border_subtle}; border-radius: 5px; padding: 1px 7px; font-size: {tiny}px; font-weight: 700; }}
    QLabel#TagChip {{ background: {p.badge}; color: {p.accent}; border-radius: 5px; padding: 1px 7px; font-size: {tiny}px; font-weight: 700; }}
    QLabel#VersionPill {{ background: {p.badge}; color: {p.accent}; border-radius: 6px; padding: 2px 9px; font-size: {small}px; font-weight: 700; }}
    QLabel#Keycap {{ background: {p.chip_bg}; color: {p.text}; border: 1px solid {p.border}; border-radius: 5px; padding: 1px 6px; font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; font-size: {small}px; font-weight: 700; }}
    QLabel#Error {{ color: {p.error}; font-size: {small}px; }}
    QLabel#Success {{ color: {p.success}; font-size: {small}px; }}
    QLabel#Phonetic {{ color: {p.secondary}; font-size: {small}px; }}
    QLabel#PhoneticTag {{ color: {p.accent}; font-weight: 700; font-size: {tiny}px; }}
    QFrame#PhoneticChip {{ background: {p.chip_bg}; border: 1px solid {p.border_subtle}; border-radius: 6px; }}

    QLabel#Status {{ color: {p.secondary}; font-size: {tiny}px; padding: 1px 7px; border-radius: 5px; }}
    QLabel#Status[edStatus="loading"] {{ background: {p.chip_bg}; color: {p.secondary}; }}
    QLabel#Status[edStatus="streaming"] {{ background: {p.badge}; color: {p.accent}; font-weight: 700; }}
    QLabel#Status[edStatus="warning"] {{ background: {p.warning_bg}; color: {p.warning}; font-weight: 700; }}
    QLabel#Status[edStatus="error"] {{ background: {p.error_bg}; color: {p.error}; font-weight: 700; }}
    QLabel#Status[edStatus="pending"] {{ background: {p.chip_bg}; color: {p.secondary}; }}

    QLabel#TestResult {{ color: {p.secondary}; font-size: {small}px; padding: 4px 2px; }}
    QLabel#TestResult[edStatus="success"] {{ background: {p.success_bg}; color: {p.success}; border: 1px solid {p.success_border}; border-radius: 6px; padding: 4px 10px; }}
    QLabel#TestResult[edStatus="error"] {{ background: {p.error_bg}; color: {p.error}; border: 1px solid {p.error_border}; border-radius: 6px; padding: 4px 10px; }}

    QLabel#Notice {{ background: {p.warning_bg}; color: {p.warning}; border: 1px solid {p.warning_border}; border-radius: 7px; padding: 6px 10px; font-size: {small}px; }}

    QToolButton {{ border: 1px solid transparent; border-radius: 6px; padding: 4px; background: transparent; }}
    QToolButton:hover {{ background: {p.hover}; }}
    QToolButton:pressed, QToolButton:checked {{ background: {p.badge}; }}
    QToolButton:focus {{ border-color: {p.accent}; }}
    QToolButton:disabled {{ background: transparent; color: {p.disabled}; }}
    QToolButton#CloseBtn:hover {{ background: {p.error_bg}; border-color: {p.error_border}; }}
    QToolButton#SwapBtn {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 7px; padding: 4px; min-height: 22px; min-width: 22px; }}
    QToolButton#SwapBtn:hover {{ background: {p.hover}; border-color: {p.accent}; }}
    QToolButton#SwapBtn:pressed {{ background: {p.badge}; border-color: {p.accent}; }}
    QToolButton#SwapBtn:focus {{ border-color: {p.accent}; }}
    QToolButton#PhoneticSpeakBtn {{ border-radius: 4px; padding: 2px; }}
    QToolButton#ClearHotkeyBtn {{ background: {p.chip_bg}; color: {p.secondary}; border: 1px solid {p.border}; border-radius: 6px; padding: 5px 12px; min-height: 20px; font-size: {small}px; }}
    QToolButton#ClearHotkeyBtn:hover {{ color: {p.text}; border-color: {p.accent}; background: {p.hover}; }}
    QToolButton#ClearHotkeyBtn:focus {{ border-color: {p.accent}; }}
    QToolButton#ClearHotkeyBtn:disabled {{ background: {p.window}; color: {p.disabled}; border-color: {p.border_subtle}; }}

    QPushButton {{ background: {p.btn_bg}; color: {p.text}; border: 1px solid {p.border}; border-radius: 7px; padding: 5px 14px; min-height: 20px; }}
    QPushButton:hover {{ background: {p.hover}; border-color: {p.control}; }}
    QPushButton:focus {{ border-color: {p.accent}; }}
    QPushButton:pressed {{ background: {p.chip_bg}; border-color: {p.accent}; }}
    QPushButton#MenuBtn {{ padding-right: 26px; }}
    QPushButton::menu-indicator {{ image: url("{down}"); width: 12px; height: 12px; subcontrol-origin: padding; subcontrol-position: center right; right: 7px; }}
    QPushButton#Primary {{ background: {p.accent_fill}; color: {p.accent_text}; border-color: {p.accent_fill}; font-weight: 700; }}
    QPushButton#Primary:hover {{ background: {p.accent_hover}; border-color: {p.accent_hover}; }}
    QPushButton#Primary:focus {{ border-color: {p.text}; }}
    QPushButton#Primary:pressed {{ background: {p.accent_pressed}; border-color: {p.accent_pressed}; }}
    QPushButton#AccentBtn {{ background: {p.badge}; color: {p.accent}; border: 1px solid {p.border}; font-weight: 700; }}
    QPushButton#AccentBtn:hover, QPushButton#AccentBtn:focus {{ border-color: {p.accent}; background: {p.hover}; }}
    QPushButton#ConfigureServiceBtn {{ background: {p.badge}; color: {p.accent}; border: 1px solid {p.border}; border-radius: 6px; padding: 3px 11px; margin-left: 4px; min-height: 18px; font-size: {small}px; font-weight: 700; }}
    QPushButton#ConfigureServiceBtn:hover, QPushButton#ConfigureServiceBtn:focus {{ border-color: {p.accent}; background: {p.hover}; }}
    QPushButton:disabled, QPushButton#Primary:disabled, QPushButton#AccentBtn:disabled {{ background: {p.window}; color: {p.disabled}; border-color: {p.border_subtle}; }}

    QPlainTextEdit#InputEdit {{ background: transparent; border: none; selection-background-color: {p.accent_fill}; selection-color: {p.accent_text}; }}
    QTextBrowser#ResultContent {{ background: transparent; border: none; padding: 0; selection-background-color: {p.accent_fill}; selection-color: {p.accent_text}; }}

    QLineEdit, QAbstractSpinBox {{ background: {p.input}; border: 1px solid {p.border}; border-radius: 7px; padding: 5px 9px; min-height: 20px; }}
    QLineEdit:hover, QAbstractSpinBox:hover {{ border-color: {p.control}; }}
    QLineEdit:focus, QAbstractSpinBox:focus {{ border-color: {p.accent}; }}
    QLineEdit[edError="true"] {{ border-color: {p.error}; }}
    QAbstractSpinBox {{ padding: 4px 0; }}
    QAbstractSpinBox QLineEdit {{ background: transparent; border: none; padding: 0 9px; }}
    QComboBox QLineEdit {{ background: transparent; border: none; padding: 0; }}
    QAbstractSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; border-left: 1px solid {p.border_subtle}; border-top-right-radius: 6px; }}
    QAbstractSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; border-left: 1px solid {p.border_subtle}; border-bottom-right-radius: 6px; }}
    QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {p.hover}; }}
    QAbstractSpinBox::up-arrow {{ image: url("{up}"); width: 11px; height: 11px; }}
    QAbstractSpinBox::down-arrow {{ image: url("{down}"); width: 11px; height: 11px; }}

    QComboBox {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 7px; padding: 4px 10px; min-height: 22px; }}
    QComboBox:editable {{ background: {p.input}; }}
    QComboBox:hover {{ border-color: {p.control}; background: {p.hover}; }}
    QComboBox:editable:hover {{ background: {p.input}; border-color: {p.control}; }}
    QComboBox:focus, QComboBox:on {{ border-color: {p.accent}; }}
    QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 24px; border: none; }}
    QComboBox::down-arrow {{ image: url("{down}"); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 7px; padding: 3px; selection-background-color: {p.badge}; selection-color: {p.text}; outline: none; }}

    QCheckBox {{ spacing: 8px; }}
    QCheckBox:disabled {{ color: {p.disabled}; }}
    QCheckBox::indicator, QListWidget::indicator {{ width: 15px; height: 15px; border: 1px solid {p.control}; border-radius: 4px; background: {p.input}; }}
    QListWidget::indicator {{ margin-right: 4px; }}
    QCheckBox::indicator:hover, QListWidget::indicator:hover {{ border-color: {p.accent}; }}
    QCheckBox::indicator:checked, QListWidget::indicator:checked {{ background: {p.accent_fill}; border-color: {p.accent_fill}; image: url("{check}"); }}
    QCheckBox::indicator:focus {{ border: 2px solid {p.accent}; width: 13px; height: 13px; }}
    QCheckBox::indicator:checked:focus {{ border-color: {p.text}; }}
    QCheckBox::indicator:disabled {{ border-color: {p.border}; background: {p.window}; }}
    QCheckBox::indicator:checked:disabled {{ border-color: {p.disabled}; background: {p.disabled}; }}
    QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled {{ background: {p.window}; color: {p.disabled}; border-color: {p.border_subtle}; }}

    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 7px; margin: 4px 1px; }}
    QScrollBar:horizontal {{ background: transparent; height: 7px; margin: 1px 4px; }}
    QScrollBar::handle {{ background: {p.control}; border-radius: 3px; }}
    QScrollBar::handle:hover {{ background: {p.secondary}; }}
    QScrollBar::handle:vertical {{ min-height: 32px; }}
    QScrollBar::handle:horizontal {{ min-width: 32px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    QTabWidget::pane {{ border: 1px solid {p.border}; border-radius: 10px; background: {p.card}; margin-top: 0; }}
    QTabBar::tab {{ padding: 6px 16px; margin: 0 4px 6px 0; border: 1px solid transparent; border-radius: 7px; color: {p.secondary}; background: transparent; }}
    QTabBar::tab:hover {{ color: {p.text}; background: {p.hover}; }}
    QTabBar::tab:selected {{ color: {p.accent}; font-weight: 700; background: {p.badge}; border-color: transparent; }}
    QTabBar::tab:focus {{ border-color: {p.accent}; }}

    QListWidget, QTreeWidget {{ background: {p.input}; border: 1px solid {p.border}; border-radius: 8px; outline: none; }}
    QListWidget {{ padding: 4px; }}
    QListWidget:focus, QTreeWidget:focus {{ border-color: {p.accent}; }}
    QListWidget::item {{ padding: 6px 8px; border-radius: 6px; margin: 1px 5px 1px 0; }}
    QListWidget::item:hover, QTreeWidget::item:hover {{ background: {p.hover}; }}
    QListWidget::item:selected, QTreeWidget::item:selected {{ background: {p.badge}; color: {p.text}; }}
    QTreeWidget {{ alternate-background-color: {p.code_bg}; }}
    QTreeWidget::item {{ padding: 6px 8px; }}
    QHeaderView {{ background: transparent; border: none; }}
    QHeaderView::section {{ background: {p.card}; color: {p.secondary}; border: none; border-bottom: 1px solid {p.border}; padding: 7px 8px; font-weight: 700; font-size: {small}px; }}
    QHeaderView::section:first {{ border-top-left-radius: 7px; }}
    QHeaderView::section:last {{ border-top-right-radius: 7px; }}

    QMenu {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 8px; padding: 5px; }}
    QMenu::item {{ padding: 5px 14px 5px 28px; border-radius: 5px; margin: 1px 0; }}
    QMenu::item:selected {{ background: {p.accent_fill}; color: {p.accent_text}; }}
    QMenu::icon {{ left: 8px; }}
    QMenu::indicator {{ width: 14px; height: 14px; left: 8px; }}
    QMenu::indicator:checked {{ image: url("{menu_check}"); }}
    QMenu::indicator:checked:selected {{ image: url("{check}"); }}
    QMenu::separator {{ height: 1px; background: {p.border}; margin: 4px 10px; }}
    QToolTip {{ background: {p.card}; color: {p.text}; border: 1px solid {p.border}; border-radius: 6px; padding: 4px 8px; font-size: {small}px; }}
    """


# 24x24 stroke icons (drawn for this project). "currentColor" is replaced at render time.
_SVG = {
    "copy": '<rect x="9" y="9" width="11" height="11" rx="2.2"/><path d="M5 15V6.2A2.2 2.2 0 0 1 7.2 4H15"/>',
    "speaker": '<path d="M4 9.5v5h3.4L12 18.5v-13L7.4 9.5z"/><path d="M15.4 9.2a3.8 3.8 0 0 1 0 5.6"/><path d="M18 6.8a7.2 7.2 0 0 1 0 10.4"/>',
    "pin": '<path d="M14.8 4.2l5 5-1.5 1.5-1.2-.4-3.3 3.3.6 2.6-1.4 1.4-6.6-6.6 1.4-1.4 2.6.6 3.3-3.3-.4-1.2z"/><path d="M9.6 14.4L4.5 19.5"/>',
    "pin-filled": '<path d="M14.8 4.2l5 5-1.5 1.5-1.2-.4-3.3 3.3.6 2.6-1.4 1.4-6.6-6.6 1.4-1.4 2.6.6 3.3-3.3-.4-1.2z" fill="currentColor"/><path d="M9.6 14.4L4.5 19.5"/>',
    "settings": '<path d="M4 7h9M17 7h3M4 17h4M12 17h8"/><circle cx="15" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    "swap": '<path d="M5 8.5h14M15.5 5l3.5 3.5-3.5 3.5M19 15.5H5M8.5 12L5 15.5 8.5 19"/>',
    "check": '<path d="M5.5 12.5l4.2 4.3 8.8-9.3"/>',
    "chevron-down": '<path d="M6.5 9.5l5.5 5.5 5.5-5.5"/>',
    "chevron-up": '<path d="M6.5 14.5l5.5-5.5 5.5 5.5"/>',
    "chevron-right": '<path d="M9.5 6.5l5.5 5.5-5.5 5.5"/>',
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "clear": '<circle cx="12" cy="12" r="8"/><path d="M9.5 9.5l5 5M14.5 9.5l-5 5"/>',
    "camera": '<path d="M4 8.5h3l1.5-2.2h7L17 8.5h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13.5" r="3.1"/>',
    "clipboard": '<rect x="6" y="5" width="12" height="15" rx="2"/><path d="M9.5 3.5h5v3h-5z"/>',
    "folder": '<path d="M3.5 7.5a2 2 0 0 1 2-2h4.2l2 2h6.8a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "link": '<path d="M14 5h5v5M19 5l-8.5 8.5"/><path d="M17.5 14v4.2a1.3 1.3 0 0 1-1.3 1.3H5.8a1.3 1.3 0 0 1-1.3-1.3V7.8A1.3 1.3 0 0 1 5.8 6.5H10"/>',
    "translate": '<path d="M8.5 4v2.5M4 6.8h9M10.8 6.8c-.7 3.2-2.6 5.8-5.8 7.6M6.3 9c1.2 2.1 3 3.9 5.3 5.2"/><path d="M13.3 20l3.3-8.4L20 20M14.4 17.4h4.4"/>',
    "history": '<path d="M4.5 12a7.5 7.5 0 1 0 2.3-5.4"/><path d="M4 4.5v3.5h3.5"/><path d="M12 7.8v4.4l2.8 1.8"/>',
    "star": '<path d="M12 4.2l2.3 4.8 5.2.7-3.8 3.7.9 5.2-4.6-2.5-4.6 2.5.9-5.2-3.8-3.7 5.2-.7z"/>',
    "star-filled": '<path d="M12 4.2l2.3 4.8 5.2.7-3.8 3.7.9 5.2-4.6-2.5-4.6 2.5.9-5.2-3.8-3.7 5.2-.7z" fill="currentColor"/>',
    "retry": '<path d="M19 12a7 7 0 1 1-2.1-5"/><path d="M19 4.5v4h-4"/>',
    "search": '<circle cx="10.8" cy="10.8" r="6.2"/><path d="M15.4 15.4l4.1 4.1"/>',
    "eye": '<path d="M2.8 12s3.4-5.5 9.2-5.5S21.2 12 21.2 12s-3.4 5.5-9.2 5.5S2.8 12 2.8 12z"/><circle cx="12" cy="12" r="2.6"/>',
    "eye-off": '<path d="M3.5 3.5l17 17"/><path d="M9.9 6.7A9.4 9.4 0 0 1 12 6.5c5.8 0 9.2 5.5 9.2 5.5a16.8 16.8 0 0 1-3.1 3.7M6.3 8.1A16.5 16.5 0 0 0 2.8 12s3.4 5.5 9.2 5.5c1.1 0 2.1-.2 3-.5"/>',
}


def svg_markup(name: str, color: str, stroke: float = 1.75) -> str:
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
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
        painter.end()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(scale)
        ic.addPixmap(pm)
    _cache[key] = ic
    return ic


APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
<defs>
  <linearGradient id="bg" x1="0.1" y1="0" x2="0.9" y2="1">
    <stop offset="0" stop-color="#5c9bff"/>
    <stop offset="0.52" stop-color="#2e67ec"/>
    <stop offset="1" stop-color="#1e46be"/>
  </linearGradient>
  <linearGradient id="sheen" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#ffffff" stop-opacity="0.26"/>
    <stop offset="0.45" stop-color="#ffffff" stop-opacity="0.04"/>
    <stop offset="1" stop-color="#0b1e59" stop-opacity="0.16"/>
  </linearGradient>
</defs>
<rect x="10" y="10" width="236" height="236" rx="58" fill="url(#bg)"/>
<rect x="10" y="10" width="236" height="236" rx="58" fill="url(#sheen)"/>
<rect x="14" y="14" width="228" height="228" rx="54" fill="none" stroke="#ffffff" stroke-opacity="0.22" stroke-width="3"/>
<g transform="translate(0, 5)" opacity="0.22" stroke="#0b1e59" stroke-width="15" stroke-linecap="round" stroke-linejoin="round" fill="none">
  <path d="M98 54v19M60 75h76M116 75c-6 28-23 50-51 66M78 96c11 19 27 35 48 46"/>
  <path d="M130 198l31-76 31 76M141 173h40"/>
</g>
<g stroke="#ffffff" stroke-width="14.5" stroke-linecap="round" stroke-linejoin="round" fill="none">
  <path d="M98 54v19M60 75h76M116 75c-6 28-23 50-51 66M78 96c11 19 27 35 48 46"/>
  <path d="M130 198l31-76 31 76M141 173h40"/>
</g>
</svg>"""

_APP_ICON_SMALL_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
<defs>
  <linearGradient id="bg" x1="0.1" y1="0" x2="0.9" y2="1">
    <stop offset="0" stop-color="#5c9bff"/>
    <stop offset="0.52" stop-color="#2e67ec"/>
    <stop offset="1" stop-color="#1e46be"/>
  </linearGradient>
</defs>
<rect x="4" y="4" width="248" height="248" rx="60" fill="url(#bg)"/>
<g stroke="#ffffff" stroke-width="18" stroke-linecap="round" stroke-linejoin="round" fill="none">
  <path d="M96 50v20M54 74h84M116 74c-7 30-25 54-56 71M74 96c12 21 30 38 52 50"/>
  <path d="M128 202l33-80 33 80M140 175h42"/>
</g>
</svg>"""


_app_icon: QIcon | None = None


def app_icon() -> QIcon:
    global _app_icon
    if _app_icon is not None:
        return _app_icon
    large = QSvgRenderer(QByteArray(APP_ICON_SVG.encode()))
    small = QSvgRenderer(QByteArray(_APP_ICON_SMALL_SVG.encode()))
    ic = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        (small if size <= 24 else large).render(painter, QRectF(0, 0, size, size))
        painter.end()
        ic.addPixmap(QPixmap.fromImage(img))
    _app_icon = ic
    return ic


