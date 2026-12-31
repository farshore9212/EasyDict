"""Crisp vector brand badges for translation, dictionary, and AI services."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# (light_bg, dark_bg, 24x24 inner SVG glyph in white)
_BADGES: dict[str, tuple[str, str, str]] = {
    "youdao_dict": (
        "#d9383a", "#c93b3e",
        '<path d="M6.2 6.5h3.5a2.3 2.3 0 0 1 2.3 2.3v9.2a1.7 1.7 0 0 0-1.7-1.7H6.2z" fill="none" stroke="#fff" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M17.8 6.5h-3.5a2.3 2.3 0 0 0-2.3 2.3v9.2a1.7 1.7 0 0 1 1.7-1.7h4.1z" fill="none" stroke="#fff" stroke-width="1.8" stroke-linejoin="round"/>',
    ),
    "google": (
        "#2f74f0", "#3a7cf2",
        '<path d="M17.2 12.2c0 3.1-2.1 5.3-5.2 5.3a5.5 5.5 0 1 1 3.7-9.6" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/>'
        '<path d="M12.2 12.2h5" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/>',
    ),
    "deepl": (
        "#0f2b46", "#1d4b75",
        '<path d="M7.5 6.5l5 3.2-5 3.2M12.5 9.7l4 2.6-4 2.6M10.5 14.5l4.2 2.8" fill="none" stroke="#fff" stroke-width="2.0" stroke-linecap="round" stroke-linejoin="round"/>',
    ),
    "openai": (
        "#108f72", "#149c7d",
        '<circle cx="12" cy="12" r="3.1" fill="none" stroke="#fff" stroke-width="1.9"/>'
        '<path d="M12 5.2v3.2M12 15.6v3.2M6.1 8.6l2.8 1.6M15.1 13.8l2.8 1.6M17.9 8.6l-2.8 1.6M8.9 13.8l-2.8 1.6" stroke="#fff" stroke-width="1.9" stroke-linecap="round"/>',
    ),
    "claude": (
        "#c96442", "#d1714f",
        '<path d="M12 5.5v13M5.5 12h13M7.4 7.4l9.2 9.2M16.6 7.4l-9.2 9.2" stroke="#fff" stroke-width="2.0" stroke-linecap="round"/>',
    ),
    "gemini": (
        "#6d5ce8", "#7c6cf0",
        '<path d="M12 5.2c.6 4.1 2.7 6.2 6.8 6.8-4.1.6-6.2 2.7-6.8 6.8-.6-4.1-2.7-6.2-6.8-6.8 4.1-.6 6.2-2.7 6.8-6.8z" fill="#fff"/>',
    ),
    "deepseek": (
        "#3b59f0", "#4c69f5",
        '<path d="M6.5 13.5c1.5-4 4.5-6 8.5-6-1 3 0 5.5 2.5 7-2.8 1.8-7.5 1.8-11-1z" fill="none" stroke="#fff" stroke-width="1.9" stroke-linejoin="round"/>'
        '<circle cx="13.2" cy="11.2" r="1.1" fill="#fff"/>',
    ),
    "ollama": (
        "#3f4451", "#545b6b",
        '<path d="M8 10V6.2c0-.9 1.6-.9 1.8 0l.4 2.4h3.6l.4-2.4c.2-.9 1.8-.9 1.8 0V10a4.6 4.6 0 0 1 1 2.8v1.2a4.5 4.5 0 0 1-4.5 4.5h-1A4.5 4.5 0 0 1 7 14v-1.2A4.6 4.6 0 0 1 8 10z" fill="none" stroke="#fff" stroke-width="1.8" stroke-linejoin="round"/>'
        '<circle cx="10.2" cy="13.5" r="1.15" fill="#fff"/><circle cx="13.8" cy="13.5" r="1.15" fill="#fff"/>',
    ),
    "custom_openai": (
        "#7856d9", "#8362e0",
        '<path d="M8.5 8.5L5.5 12l3 3.5M15.5 8.5l3 3.5-3 3.5M13.2 7.2l-2.4 9.6" fill="none" stroke="#fff" stroke-width="2.0" stroke-linecap="round" stroke-linejoin="round"/>',
    ),
    "azure": (
        "#0284c7", "#1694d6",
        '<rect x="6.2" y="6.2" width="5" height="5" rx="1" fill="#fff"/>'
        '<rect x="12.8" y="6.2" width="5" height="5" rx="1" fill="#fff" opacity="0.82"/>'
        '<rect x="6.2" y="12.8" width="5" height="5" rx="1" fill="#fff" opacity="0.82"/>'
        '<rect x="12.8" y="12.8" width="5" height="5" rx="1" fill="#fff"/>',
    ),
    "baidu": (
        "#2751d8", "#3963e8",
        '<circle cx="8.8" cy="9.2" r="1.5" fill="#fff"/><circle cx="15.2" cy="9.2" r="1.5" fill="#fff"/>'
        '<circle cx="12" cy="7.5" r="1.5" fill="#fff"/>'
        '<path d="M8 15.2c0-2 1.8-3.4 4-3.4s4 1.4 4 3.4c0 1.4-1.2 2.3-4 2.3s-4-.9-4-2.3z" fill="#fff"/>',
    ),
    "tencent": (
        "#0ea5e9", "#22b1f0",
        '<path d="M7 7.5h10M12 7.5v10" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/>',
    ),
    "caiyun": (
        "#14947a", "#1aa185",
        '<path d="M8.5 16.5h7.5a3 3 0 0 0 .4-5.9A4.2 4.2 0 0 0 8.3 9.8a3.2 3.2 0 0 0 .2 6.7z" fill="none" stroke="#fff" stroke-width="1.9" stroke-linejoin="round"/>',
    ),
    "niutrans": (
        "#d96c1f", "#df792d",
        '<path d="M8 17V7l8 10V7" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
    ),
    "youdao": (
        "#cc3b3b", "#d64949",
        '<path d="M7.5 7l4.5 5.5L16.5 7M12 12.5V17.5" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
    ),
}

_FALLBACK = (
    "#5b6476", "#6b7488",
    '<circle cx="12" cy="12" r="5.5" fill="none" stroke="#fff" stroke-width="1.8"/>'
    '<path d="M6.8 12h10.4M12 6.5c1.8 2 1.8 9 0 11M12 6.5c-1.8 2-1.8 9 0 11" fill="none" stroke="#fff" stroke-width="1.5"/>',
)

_icon_cache: dict[tuple[str, bool, int], QIcon] = {}
_pixmap_cache: dict[tuple[str, bool, int, int], QPixmap] = {}


def _base_id(service_id: str) -> str:
    return service_id.split(":", 1)[0]


def badge_svg(service_id: str, dark: bool = False) -> str:
    light_bg, dark_bg, glyph = _BADGES.get(_base_id(service_id), _FALLBACK)
    bg = dark_bg if dark else light_bg
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<rect x="1" y="1" width="22" height="22" rx="6.2" fill="{bg}"/>'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.7" fill="none" stroke="#ffffff" stroke-opacity="0.16" stroke-width="1"/>'
        f'{glyph}</svg>'
    )


def service_pixmap(service_id: str, size: int = 18, dark: bool = False, scale: int = 2) -> QPixmap:
    key = (_base_id(service_id), dark, size, scale)
    cached = _pixmap_cache.get(key)
    if cached is not None:
        return cached
    renderer = QSvgRenderer(QByteArray(badge_svg(service_id, dark).encode()))
    img = QImage(QSize(size * scale, size * scale), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(scale)
    _pixmap_cache[key] = pm
    return pm


def service_icon(service_id: str, size: int = 18, dark: bool = False) -> QIcon:
    key = (_base_id(service_id), dark, size)
    cached = _icon_cache.get(key)
    if cached is not None:
        return cached
    ic = QIcon()
    for scale in (1, 2):
        ic.addPixmap(service_pixmap(service_id, size=size, dark=dark, scale=scale))
    _icon_cache[key] = ic
    return ic
