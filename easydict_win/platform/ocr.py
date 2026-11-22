"""Text recognition for screenshot translation.

Backends:

* ``windows``: Windows.Media.Ocr (built into Windows 10/11, uses the OCR
  language packs installed with the system display languages), via the
  ``winrt-*`` projection packages.
* ``rapidocr``: RapidOCR (ONNX, very good for Chinese). Optional:
  ``pip install rapidocr_onnxruntime``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sys

log = logging.getLogger(__name__)

_CJK = r"぀-ヿ㐀-䶿一-鿿豈-﫿가-힯＀-￯　-〿"
_CJK_SPACE_RE = re.compile(rf"(?<=[{_CJK}])\s+(?=[{_CJK}])")


class OCRError(Exception):
    pass


def normalize_ocr_text(lines: list[str]) -> str:
    """Join OCR lines; remove the spaces Windows OCR inserts between CJK characters."""
    cleaned = [_CJK_SPACE_RE.sub("", ln.strip()) for ln in lines if ln.strip()]
    return "\n".join(cleaned)


# ------------------------------------------------------------------ Windows ---


def preload(engine: str = "auto") -> None:
    """Import the OCR engine modules on the calling (GUI) thread before recognising on
    a worker thread: first imports on worker threads raced with the GC under PySide."""
    if engine in ("auto", "windows") and windows_ocr_available():
        try:
            # foundation(.collections) are loaded lazily by the projection while awaiting
            # results; the Windows e2e import audit caught them on the OCR worker thread
            import winrt.windows.foundation  # noqa: F401
            import winrt.windows.foundation.collections  # noqa: F401
            import winrt.windows.globalization  # noqa: F401
            import winrt.windows.graphics.imaging  # noqa: F401
            import winrt.windows.media.ocr  # noqa: F401
            import winrt.windows.storage.streams  # noqa: F401
        except Exception:  # pragma: no cover
            log.debug("winrt preload failed", exc_info=True)
    if engine in ("auto", "rapidocr") and rapidocr_available():
        pass  # rapidocr_available() already imported the package


def windows_ocr_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
        return True
    except Exception:
        return False


# Recognizers for these scripts also read Latin text; Latin recognizers cannot read them.
_CJK_LANGS = ("zh-Hans", "zh-Hant", "ja", "ko")
_TAG_PREFIXES: dict[str, tuple[str, ...]] = {
    "zh-Hans": ("zh-hans", "zh-cn", "zh-sg"), "zh-Hant": ("zh-hant", "zh-tw", "zh-hk", "zh-mo"),
}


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


async def _windows_recognize(png: bytes, langs: list[str]) -> str:  # pragma: no cover - Windows only
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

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
    tag = choose_ocr_language(langs, installed)
    if tag:
        engine = OcrEngine.try_create_from_language(Language(tag))
    if engine is None:
        engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise OCRError("Windows OCR 不可用：请在 设置→时间和语言→语言 中安装带“光学字符识别”的语言包")
    result = await engine.recognize_async(bitmap)
    return normalize_ocr_text([line.text for line in result.lines])


def windows_ocr(png: bytes, langs: list[str]) -> str:  # pragma: no cover - Windows only
    return asyncio.run(_windows_recognize(png, langs))


def windows_ocr_languages() -> list[str]:  # pragma: no cover - Windows only
    try:
        from winrt.windows.media.ocr import OcrEngine
        return [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
    except Exception:
        return []


# ----------------------------------------------------------------- RapidOCR ---
_rapid_engine = None


def rapidocr_installed() -> bool:
    """Cheap check without importing the (heavy) package; False in the packaged app,
    which cannot load extra pip packages."""
    import importlib.util
    try:
        return importlib.util.find_spec("rapidocr_onnxruntime") is not None
    except (ImportError, ValueError):
        return False


def rapidocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def rapid_ocr(png: bytes) -> str:
    global _rapid_engine
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as e:
        raise OCRError("未安装 RapidOCR：pip install rapidocr_onnxruntime") from e
    if _rapid_engine is None:
        _rapid_engine = RapidOCR()
    result, _ = _rapid_engine(png)
    if not result:
        return ""
    # result: [[box, text, score], ...] -> group boxes into lines by vertical position
    items = sorted(((box[0][1], box[0][0], text) for box, text, _ in result))
    lines: list[list[tuple[float, str]]] = []
    last_y = None
    for y, x, text in items:
        if last_y is None or abs(y - last_y) > 10:
            lines.append([])
        lines[-1].append((x, text))
        last_y = y
    return normalize_ocr_text([" ".join(t for _, t in sorted(line)) for line in lines])


# --------------------------------------------------------------------- API ----
def recognize(png: bytes, engine: str = "auto", lang: str | None = None,
              langs: list[str] | None = None) -> str:
    """Recognise text in a PNG image. Blocking; run in a worker thread.

    ``langs``: the user's languages, most preferred first (see choose_ocr_language);
    ``lang`` is shorthand for a single one."""
    preferred = list(langs or ([lang] if lang else []))
    if engine in ("auto", "windows") and windows_ocr_available():
        try:
            return windows_ocr(png, preferred)
        except OCRError:
            if engine == "windows" or not rapidocr_available():
                raise
        except Exception as e:
            log.exception("Windows OCR failed")
            if engine == "windows" or not rapidocr_available():
                raise OCRError(f"Windows OCR 失败：{e}") from e
    if engine in ("auto", "rapidocr") and rapidocr_available():
        return rapid_ocr(png)
    raise OCRError("没有可用的 OCR 引擎。Windows 10/11 请安装 winrt 依赖；或 pip install rapidocr_onnxruntime")
