"""Windows.Media.Ocr backend (Windows 10/11 via ``winrt-*`` projections)."""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

from ..i18n import tr
from .text_layout import OcrLine, merge_lines, normalize_ocr_text

log = logging.getLogger(__name__)


class OCRError(Exception):
    pass


def preload_windows_ocr() -> None:
    """Import WinRT OCR modules and Windows asyncio proactor on the GUI thread."""
    if not windows_ocr_available():
        return
    try:
        if sys.platform == "win32":
            import asyncio.windows_events  # noqa: F401
        import winrt.windows.foundation
        import winrt.windows.foundation.collections
        import winrt.windows.globalization
        import winrt.windows.graphics.imaging
        import winrt.windows.media.ocr
        import winrt.windows.storage.streams  # noqa: F401
    except Exception:  # pragma: no cover
        log.debug("winrt preload failed", exc_info=True)


def windows_ocr_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
        return True
    except Exception:
        return False


#: images are scaled down to this: Windows OCR rejects more than 10000 px on a side
MAX_DIMENSION = 8000


def max_image_dimension(default: int = MAX_DIMENSION) -> int:
    """Maximum pixel side length accepted by Windows OCR (e.g. 4096 on older Windows 10
    builds, 10000 on newer builds), falling back to ``default`` when unavailable."""
    if sys.platform != "win32":
        return default
    try:
        from winrt.windows.media.ocr import OcrEngine
        dim = int(OcrEngine.max_image_dimension)
        return dim if dim > 0 else default
    except Exception:
        return default


# Recognizers for these scripts also read Latin text; Latin recognizers cannot read them.
_CJK_LANGS = ("zh-Hans", "zh-Hant", "ja", "ko")
_TAG_PREFIXES: dict[str, tuple[str, ...]] = {
    "zh-Hans": ("zh-hans", "zh-cn", "zh-sg"), "zh-Hant": ("zh-hant", "zh-tw", "zh-hk", "zh-mo"),
}


def internal_code(tag: str) -> str:
    """A Windows recognizer tag ("zh-Hans-CN", "zh-TW", "ko-KR") as an internal language code."""
    low = tag.lower()
    for code, prefixes in _TAG_PREFIXES.items():
        if low.startswith(prefixes):
            return code
    return low.split("-")[0]


def choose_ocr_language(preferred: list[str], installed: list[str]) -> str | None:
    """Pick an installed recognizer tag for the user's languages (internal codes, most
    preferred first). A CJK recognizer wins because it also reads Latin text, so with
    first language English and second Chinese, Chinese screenshots still work. None =
    use the Windows profile language."""
    def match(code: str) -> str | None:
        prefixes = _TAG_PREFIXES.get(code, (code.lower(),))
        return next((t for t in installed if t.lower().startswith(prefixes)), None)

    for code in [c for c in preferred if c in _CJK_LANGS] + [c for c in preferred if c not in _CJK_LANGS]:
        tag = match(code)
        if tag:
            return tag
    return None


def resolve_ocr_tag(setting: str | None, preferred: list[str], installed: list[str]) -> str | None:
    """The recognizer to use: the one chosen in the settings while it is still installed,
    otherwise picked from the user's languages."""
    if setting and setting != "auto":
        chosen = next((t for t in installed if t.lower() == setting.lower()), None)
        if chosen:
            return chosen
    return choose_ocr_language(preferred, installed)


def _line_box(line: Any) -> OcrLine:  # pragma: no cover - Windows only
    rects = [w.bounding_rect for w in line.words]
    if not rects:
        return OcrLine(line.text, 0, 0, 0, 0)
    x, y = min(r.x for r in rects), min(r.y for r in rects)
    return OcrLine(line.text, x, y, max(r.x + r.width for r in rects) - x, max(r.y + r.height for r in rects) - y)


def _close_winrt(obj: Any) -> None:  # pragma: no cover - Windows only
    if obj is not None:
        try:
            obj.close()
        except Exception:
            pass


async def _windows_recognize(png: bytes, langs: list[str], merge: bool = True,
                             language: str | None = None) -> str:  # pragma: no cover - Windows only
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    stream = None
    writer = None
    bitmap = None
    try:
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(png)
        await writer.store_async()
        writer.detach_stream()
        stream.seek(0)
        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()

        engine = None
        installed = [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
        tag = resolve_ocr_tag(language, langs, installed)
        if tag:
            engine = OcrEngine.try_create_from_language(Language(tag))
        if engine is None:
            engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            raise OCRError(tr("Windows OCR 不可用：请在 设置→时间和语言→语言 中安装带“光学字符识别”的语言包"))
        result = await engine.recognize_async(bitmap)
        lines = list(result.lines)
    finally:
        _close_winrt(bitmap)
        _close_winrt(writer)
        _close_winrt(stream)
    if merge:
        try:
            return merge_lines([_line_box(line) for line in lines])
        except Exception:  # geometry is a nicety: never lose the text over it
            log.exception("merging OCR lines failed")
    return normalize_ocr_text([line.text for line in lines])


def windows_ocr(png: bytes, langs: list[str], merge: bool = True,
                language: str | None = None) -> str:  # pragma: no cover - Windows only
    return asyncio.run(_windows_recognize(png, langs, merge, language))


def windows_ocr_languages() -> list[str]:  # pragma: no cover - Windows only
    try:
        from winrt.windows.media.ocr import OcrEngine
        return [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
    except Exception:
        return []
