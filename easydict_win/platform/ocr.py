"""Text recognition facade: image preparation, engine routing, and backend re-exports.

Backends live in dedicated modules:
* :mod:`easydict_win.platform.ocr_rapid` — native RapidOCRLite C ABI with PP-OCRv6 models
* :mod:`easydict_win.platform.ocr_windows` — Windows.Media.Ocr via ``winrt-*``
* :mod:`easydict_win.platform.text_layout` — pure OCR line normalization and paragraph merging
"""

from __future__ import annotations

import logging
import sys
from typing import Any

from ..i18n import tr
from . import ocr_rapid, ocr_windows
from .ocr_rapid import (
    RAPIDOCR_DET_LIMIT_SIDE,
    RAPIDOCR_DET_MODEL,
    RAPIDOCR_DICT_FILE,
    RAPIDOCR_IDLE_UNLOAD_S,
    RAPIDOCR_LANGS,
    RAPIDOCR_MAX_SIDE,
    RAPIDOCR_REC_MODEL,
    RAPIDOCR_TEXT_SCORE,
    _c_path,
    _decode_png_rgb,
    _get_qt_types,
    _qimage_to_rgb,
    _RpocrOptions,
    _unload_if_idle,
    _win_short_path,
    rapid_lines,
    rapid_ocr,
    rapidocr_available,
    rapidocr_dir,
    rapidocr_files,
    rapidocr_installed,
    rapidocr_lib_name,
    rapidocr_loaded,
    shutdown_rapidocr,
    unload_rapidocr,
    warm_up_rapidocr,
)
from .ocr_windows import (
    MAX_DIMENSION,
    OCRError,
    choose_ocr_language,
    internal_code,
    max_image_dimension,
    preload_windows_ocr,
    resolve_ocr_tag,
    windows_ocr,
    windows_ocr_available,
    windows_ocr_languages,
)
from .text_layout import (
    MIN_WRAPPED_UNITS,
    OcrLine,
    _clean,
    _join_wrapped,
    _units,
    continues_sentence,
    join_soft_breaks,
    merge_lines,
    normalize_ocr_text,
)

__all__ = [
    "MAX_DIMENSION",
    "MIN_WRAPPED_UNITS",
    "OCRError",
    "OcrLine",
    "RAPIDOCR_DET_LIMIT_SIDE",
    "RAPIDOCR_DET_MODEL",
    "RAPIDOCR_DICT_FILE",
    "RAPIDOCR_IDLE_UNLOAD_S",
    "RAPIDOCR_LANGS",
    "RAPIDOCR_MAX_SIDE",
    "RAPIDOCR_REC_MODEL",
    "RAPIDOCR_TEXT_SCORE",
    "_RpocrOptions",
    "_c_path",
    "_clean",
    "_decode_png_rgb",
    "_join_wrapped",
    "_qimage_to_rgb",
    "_units",
    "_unload_if_idle",
    "_win_short_path",
    "choose_ocr_language",
    "continues_sentence",
    "join_soft_breaks",
    "max_image_dimension",
    "merge_lines",
    "normalize_ocr_text",
    "ocr_order",
    "preload",
    "prepare_image",
    "qimage_to_png",
    "rapid_lines",
    "rapid_ocr",
    "rapidocr_available",
    "rapidocr_dir",
    "rapidocr_files",
    "rapidocr_installed",
    "rapidocr_lib_name",
    "rapidocr_loaded",
    "recognize",
    "resolve_ocr_tag",
    "shutdown_rapidocr",
    "unload_rapidocr",
    "warm_up_rapidocr",
    "windows_ocr",
    "windows_ocr_available",
    "windows_ocr_languages",
]

log = logging.getLogger(__name__)


def preload(engine: str = "auto") -> None:
    """Import the OCR engine modules on the calling (GUI) thread before recognising on
    a worker thread: first imports on worker threads raced with the GC under PySide.
    RapidOCRLite runs purely in C++ via ctypes + Qt QImage, so loading models lazily on
    the worker thread imports no Python modules."""
    _get_qt_types()
    if engine in ("auto", "windows"):
        preload_windows_ocr()
    if engine in ("auto", "rapidocr"):
        if sys.platform == "win32":
            "".encode("mbcs")  # ensure encodings.mbcs is loaded on the GUI thread
        rapidocr_available()  # loads the tiny C shared library only (no model weights yet)


def prepare_image(img: Any, max_dim: int = MAX_DIMENSION) -> Any:
    """Flatten alpha onto white, upscale tiny captures, and cap maximum dimension.

    Safe to call on a worker thread (QImage + raster QPainter only; call ``preload()`` on
    the GUI thread first so Qt modules are already imported).
    """
    Qt, QImage, QPainter, *_ = _get_qt_types()
    if img.hasAlphaChannel():
        # OCR engines drop the alpha channel: dark text on a transparent background would turn
        # into dark text on black. Flatten onto white (pixel rect: ignores the device pixel ratio).
        flat = QImage(img.width(), img.height(), QImage.Format.Format_RGB32)
        flat.fill(Qt.GlobalColor.white)
        painter = QPainter(flat)
        painter.drawImage(flat.rect(), img)
        painter.end()
        img = flat
    # OCR engines struggle with tiny text: upscale small captures.
    if img.height() < 80 or img.width() < 120:
        img = img.scaled(img.width() * 2, img.height() * 2, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    if max(img.width(), img.height()) > max_dim:   # a huge clipboard image, a very wide strip
        img = img.scaled(max_dim, max_dim, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return img


def _encode_png(img: Any, max_dim: int | None = None) -> bytes:
    """Encode an already-prepared ``QImage`` to PNG bytes, clamping ``max_dim`` if needed."""
    Qt, _, _, QBuffer, QByteArray, QIODevice = _get_qt_types()
    if max_dim is not None and max(img.width(), img.height()) > max_dim:
        img = img.scaled(max_dim, max_dim, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    # PySide's stubs say ``bytes``, but at runtime only ``str`` is accepted here
    img.save(buf, "PNG")
    buf.close()
    return bytes(data.data())


def qimage_to_png(img: Any, max_dim: int = MAX_DIMENSION) -> bytes:
    """Prepare ``img`` for OCR and encode as PNG bytes."""
    return _encode_png(prepare_image(img, max_dim=max_dim))


def ocr_order(engine: str, langs: list[str], language: str | None = None) -> list[str]:
    """Engines to try, in order. ``auto``: RapidOCR first when its model reads the languages
    the user works with (the recognizer chosen for Windows OCR, else the first and second
    language), otherwise Windows OCR first; the other one is the fallback."""
    if engine in ("windows", "rapidocr"):
        return [engine]
    wanted = [internal_code(language)] if language and language != "auto" else [c for c in langs if c]
    rapid_first = all(code in RAPIDOCR_LANGS for code in wanted)
    return ["rapidocr", "windows"] if rapid_first else ["windows", "rapidocr"]


def recognize(image: bytes | Any, engine: str = "auto", lang: str | None = None,
              langs: list[str] | None = None, *, merge: bool = True, language: str | None = None,
              max_dim: int = MAX_DIMENSION) -> str:
    """Recognise text in a PNG ``bytes`` buffer or a ``QImage``. Blocking; run in a worker
    thread (after ``preload`` on the GUI thread).

    When given a ``QImage``, RapidOCR reads its RGB888 pixels directly without a PNG
    encode/decode roundtrip; Windows OCR encodes to PNG lazily on this worker thread
    without repeating ``prepare_image()`` (so tiny captures are never double-upscaled).
    """
    preferred = list(langs or ([lang] if lang else []))
    available = {"windows": windows_ocr_available, "rapidocr": rapidocr_available}
    order = [e for e in ocr_order(engine, preferred, language) if available[e]()]
    is_bytes = isinstance(image, (bytes, bytearray, memoryview))
    prepared = image if is_bytes else prepare_image(image, max_dim=max_dim)
    png_cache: bytes | None = bytes(image) if is_bytes else None
    error: OCRError | None = None
    for name in order:
        try:
            if name == "rapidocr":
                return rapid_ocr(prepared, merge)
            if png_cache is None:
                win_max = min(max_dim, max_image_dimension(max_dim))
                png_cache = _encode_png(prepared, max_dim=win_max)
            return windows_ocr(png_cache, preferred, merge, language)
        except OCRError as e:
            error = e
        except Exception as e:
            log.exception("%s OCR failed", name)
            error = OCRError(tr("{engine} 识别失败：{e}").format(
                engine="RapidOCR" if name == "rapidocr" else "Windows OCR", e=e))
        if name != order[-1]:
            log.warning("OCR engine %s failed (%s); trying the next one", name, error)
    if error is not None:
        raise error
    raise OCRError(tr("没有可用的 OCR 引擎。请运行 python scripts/fetch_ocr_assets.py 下载离线 RapidOCR 模型，"
                      "或在 Windows 10/11 上安装 winrt 依赖"))


# Keep submodules accessible for diagnostics/tests
_submodules = (ocr_rapid, ocr_windows)
