"""Text recognition for screenshot translation.

Backends:

* ``rapidocr``: native RapidOCRLite C ABI (``rapidocrlite.dll`` / ``librapidocrlite.so``)
  with Apache-2.0 PaddleOCR PP-OCRv6 models (``det_tiny`` + ``rec_small``, offline, no
  OpenCV / ONNX Runtime / NumPy / Pillow dependencies). Much better than Windows OCR for
  Chinese and mixed text; reads Chinese, English, Japanese and Latin-script languages (see
  ``RAPIDOCR_LANGS``). Unloads its models automatically after being idle so tray RAM stays low.
* ``windows``: Windows.Media.Ocr (Windows 10/11; one recognizer per installed OCR language
  pack), via the ``winrt-*`` projection packages. Used for the languages RapidOCR's model
  does not read (Korean, Cyrillic, Arabic, ...) and as a fallback.

``auto`` picks the order with ``ocr_order()``.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ..i18n import tr
from . import win32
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
    "_clean",
    "_join_wrapped",
    "_units",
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


class OCRError(Exception):
    pass


# ------------------------------------------------------------------ Windows ---


def preload(engine: str = "auto") -> None:
    """Import the OCR engine modules on the calling (GUI) thread before recognising on
    a worker thread: first imports on worker threads raced with the GC under PySide.
    RapidOCRLite runs purely in C++ via ctypes + Qt QImage, so loading models lazily on
    the worker thread imports no Python modules."""
    _get_qt_types()
    if engine in ("auto", "windows") and windows_ocr_available():
        try:
            # foundation(.collections) and asyncio's Windows proactor are loaded lazily while
            # awaiting results; import them here so the OCR worker triggers zero first-imports.
            if sys.platform == "win32":
                import asyncio.windows_events  # noqa: F401
            import winrt.windows.foundation  # noqa: F401
            import winrt.windows.foundation.collections  # noqa: F401
            import winrt.windows.globalization  # noqa: F401
            import winrt.windows.graphics.imaging  # noqa: F401
            import winrt.windows.media.ocr  # noqa: F401
            import winrt.windows.storage.streams  # noqa: F401
        except Exception:  # pragma: no cover
            log.debug("winrt preload failed", exc_info=True)
    if engine in ("auto", "rapidocr"):
        if sys.platform == "win32":
            "".encode("mbcs")  # ensure encodings.mbcs is loaded on the GUI thread
        rapidocr_available()  # loads the tiny C shared library only (no model weights yet)


def windows_ocr_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
        return True
    except Exception:
        return False


def max_image_dimension(default: int = 8000) -> int:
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


def _line_box(line) -> OcrLine:  # pragma: no cover - Windows only
    rects = [w.bounding_rect for w in line.words]
    if not rects:
        return OcrLine(line.text, 0, 0, 0, 0)
    x, y = min(r.x for r in rects), min(r.y for r in rects)
    return OcrLine(line.text, x, y, max(r.x + r.width for r in rects) - x, max(r.y + r.height for r in rects) - y)


def _close_winrt(obj) -> None:  # pragma: no cover - Windows only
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


# ----------------------------------------------------------------- RapidOCR ---
# Internal language codes the bundled PP-OCRv6 "small" recognition model reads
# (default_models.yaml, ppocrv6_langs). Not: Korean, Cyrillic, Greek, Arabic, Hebrew, Indic, Thai...
RAPIDOCR_LANGS = frozenset({
    "zh-Hans", "zh-Hant", "en", "ja", "fr", "de", "es", "it", "pt", "nl", "pl", "sv", "da", "fi", "no",
    "cs", "hu", "ro", "tr", "id", "ms", "vi", "fil",
})
RAPIDOCR_DET_MODEL = "PP-OCRv6_det_tiny.onnx"
RAPIDOCR_REC_MODEL = "PP-OCRv6_rec_small.onnx"
RAPIDOCR_DICT_FILE = "ppocrv6_dict.txt"
RAPIDOCR_DET_LIMIT_SIDE = 1600   # max long side: 736/min blew wide strips up ~10x; 960 lost small text
RAPIDOCR_MAX_SIDE = 4096
RAPIDOCR_TEXT_SCORE = 0.5
RAPIDOCR_IDLE_UNLOAD_S = 300.0   # free model memory after 5 min without OCR activity

_RPOCR_OK = 0
_RPOCR_BACKEND_CPU = 0


class _RpocrOptions(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_int),
        ("backend", ctypes.c_int),
        ("det_threshold", ctypes.c_float),
        ("det_box_threshold", ctypes.c_float),
        ("det_unclip_ratio", ctypes.c_float),
        ("det_limit_side_len", ctypes.c_int),
        ("rec_height", ctypes.c_int),
        ("rec_max_width", ctypes.c_int),
        ("rec_batch_size", ctypes.c_int),
        ("rec_batch_width_bucket", ctypes.c_int),
        ("rec_parallelism", ctypes.c_int),
        ("hybrid_graph_parallelism", ctypes.c_int),
        ("det_batch_size", ctypes.c_int),
        ("batch_preprocess_parallelism", ctypes.c_int),
        ("image_batch_parallelism", ctypes.c_int),
        ("det_limit_type", ctypes.c_int),
        ("det_mean", ctypes.c_float * 3),
        ("det_std", ctypes.c_float * 3),
        ("rec_mean", ctypes.c_float * 3),
        ("rec_std", ctypes.c_float * 3),
        ("det_use_dilation", ctypes.c_int),
        ("det_max_candidates", ctypes.c_int),
        ("vulkan_device_index", ctypes.c_int),
        ("rec_fast_mode", ctypes.c_int),
        ("model_type", ctypes.c_int),
        ("use_cls", ctypes.c_int),
        ("cls_thresh", ctypes.c_float),
        ("cls_batch_size", ctypes.c_int),
        ("cls_height", ctypes.c_int),
        ("cls_width", ctypes.c_int),
        ("cls_crop_long_lines", ctypes.c_int),
        ("cls_model", ctypes.c_char_p),
    ]


class _RpocrImage(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("rgb", ctypes.c_void_p)]


class _RpocrPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float)]


class _RpocrTextBox(ctypes.Structure):
    _fields_ = [
        ("text", ctypes.c_char_p),
        ("confidence", ctypes.c_float),
        ("bbox_x", ctypes.c_int),
        ("bbox_y", ctypes.c_int),
        ("bbox_w", ctypes.c_int),
        ("bbox_h", ctypes.c_int),
        ("box", _RpocrPoint * 4),
    ]


class _RpocrResult(ctypes.Structure):
    _fields_ = [("items", ctypes.POINTER(_RpocrTextBox)), ("count", ctypes.c_size_t)]


_rapid_lock = threading.Lock()
_rapid_lib: ctypes.CDLL | None = None
_rapid_lib_dir: Path | None = None
_rapid_handle: int | None = None
_rapid_last_used = 0.0
_rapid_timer: threading.Timer | None = None
_rapid_shutting_down = False
_libc: ctypes.CDLL | None = None


def rapidocr_lib_name() -> str:
    if sys.platform == "win32":
        return "rapidocrlite.dll"
    if sys.platform == "darwin":
        return "librapidocrlite.dylib"
    return "librapidocrlite.so"


def rapidocr_dir() -> Path:
    """Directory holding the native RapidOCRLite shared library and PP-OCRv6 models."""
    override = os.environ.get("EASYDICT_OCR_DIR")
    if override:
        return Path(override)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "easydict_win" / "resources" / "ocr"
        if bundled.is_dir():
            return bundled
    return Path(__file__).resolve().parents[1] / "resources" / "ocr"


def rapidocr_files(base: Path | None = None) -> tuple[Path, Path, Path, Path]:
    d = base or rapidocr_dir()
    return (
        d / rapidocr_lib_name(),
        d / RAPIDOCR_DET_MODEL,
        d / RAPIDOCR_REC_MODEL,
        d / RAPIDOCR_DICT_FILE,
    )


def rapidocr_installed() -> bool:
    """Cheap filesystem check without loading the shared library or models."""
    return all(p.is_file() for p in rapidocr_files())


def _bind_rapid_lib(lib: ctypes.CDLL) -> ctypes.CDLL:
    lib.rpocr_options_init_ex.argtypes = [ctypes.POINTER(_RpocrOptions), ctypes.c_size_t]
    lib.rpocr_options_init_ex.restype = None
    lib.rpocr_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(_RpocrOptions)]
    lib.rpocr_create.restype = ctypes.c_void_p
    lib.rpocr_destroy.argtypes = [ctypes.c_void_p]
    lib.rpocr_destroy.restype = None
    lib.rpocr_recognize.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RpocrImage), ctypes.POINTER(_RpocrResult)]
    lib.rpocr_recognize.restype = ctypes.c_int
    lib.rpocr_result_free.argtypes = [ctypes.POINTER(_RpocrResult)]
    lib.rpocr_result_free.restype = None
    lib.rpocr_last_error.argtypes = []
    lib.rpocr_last_error.restype = ctypes.c_char_p
    return lib


def _load_rapid_lib_locked() -> ctypes.CDLL | None:
    global _rapid_lib, _rapid_lib_dir
    base = rapidocr_dir()
    lib_path, det, rec, dct = rapidocr_files(base)
    if not (lib_path.is_file() and det.is_file() and rec.is_file() and dct.is_file()):
        return None
    if _rapid_lib is not None and _rapid_lib_dir == base:
        return _rapid_lib
    try:
        lib = _bind_rapid_lib(ctypes.CDLL(str(lib_path)))
    except Exception:
        log.warning("RapidOCRLite library could not be loaded from %s", lib_path, exc_info=True)
        return None
    _destroy_handle_locked()
    _rapid_lib, _rapid_lib_dir = lib, base
    return lib


def _load_rapid_lib() -> ctypes.CDLL | None:
    with _rapid_lock:
        return _load_rapid_lib_locked()


def rapidocr_available() -> bool:
    """True when the native RapidOCRLite library and PP-OCRv6 models are ready."""
    return _load_rapid_lib() is not None


def rapidocr_loaded() -> bool:
    """True while the native RapidOCRLite model handle is resident in memory."""
    with _rapid_lock:
        return _rapid_handle is not None


def _win_short_path(path_str: str) -> str:
    if not win32.IS_WINDOWS or win32.kernel32 is None:
        return ""
    needed = int(win32.kernel32.GetShortPathNameW(path_str, None, 0))
    if needed <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(needed)
    written = int(win32.kernel32.GetShortPathNameW(path_str, buf, needed))
    return buf.value if 0 < written < needed else ""


def _c_path(path: Path) -> bytes:
    """Encode a path for RapidOCRLite's narrow-char C API (``std::ifstream``).

    On Windows ``std::ifstream(const char*)`` uses the active ANSI code page (mbcs), not UTF-8.
    Prefer ASCII (or the 8.3 short path) so installations under non-ASCII user folders work
    regardless of the Windows system locale.
    """
    text = str(path)
    if sys.platform != "win32":
        return os.fsencode(path)
    try:
        return text.encode("ascii")
    except UnicodeEncodeError:
        pass
    short = _win_short_path(text)
    if short:
        try:
            return short.encode("ascii")
        except UnicodeEncodeError:
            pass
    try:
        return text.encode("mbcs", errors="strict")
    except (UnicodeEncodeError, LookupError):
        return text.encode("utf-8")


def _rapid_error(lib: ctypes.CDLL, fallback: str) -> str:
    raw = lib.rpocr_last_error()
    return raw.decode("utf-8", "replace") if raw else fallback


def _trim_native_heap() -> None:
    """Ask glibc to return freed C++ arenas on Linux (Windows VirtualFree returns large blocks automatically)."""
    global _libc
    if sys.platform != "linux":
        return
    try:
        if _libc is None:
            _libc = ctypes.CDLL("libc.so.6")
        _libc.malloc_trim(0)
    except Exception:
        pass


def _destroy_handle_locked() -> bool:
    global _rapid_handle, _rapid_timer
    if _rapid_timer is not None:
        _rapid_timer.cancel()
        _rapid_timer = None
    if _rapid_handle is None or _rapid_lib is None:
        _rapid_handle = None
        return False
    handle, _rapid_handle = _rapid_handle, None
    _rapid_lib.rpocr_destroy(handle)
    _trim_native_heap()
    return True


def _schedule_idle_unload_locked(delay: float | None = None) -> None:
    global _rapid_timer
    if _rapid_timer is not None:
        _rapid_timer.cancel()
        _rapid_timer = None
    if _rapid_shutting_down or sys.is_finalizing():
        return
    timeout = RAPIDOCR_IDLE_UNLOAD_S if delay is None else delay
    if timeout <= 0:
        return
    timer = threading.Timer(timeout, _unload_if_idle)
    timer.name = "ocr-idle-unload"
    timer.daemon = True
    timer.start()
    _rapid_timer = timer


def _unload_if_idle() -> None:
    with _rapid_lock:
        if _rapid_handle is None:
            return
        remaining = RAPIDOCR_IDLE_UNLOAD_S - (time.monotonic() - _rapid_last_used)
        if remaining > 0.05:
            _schedule_idle_unload_locked(remaining)
            return
        if _destroy_handle_locked():
            log.info("unloaded idle RapidOCR engine to free memory")


def unload_rapidocr() -> bool:
    """Release the loaded RapidOCRLite handle immediately (safe when already unloaded)."""
    with _rapid_lock:
        return _destroy_handle_locked()


def shutdown_rapidocr() -> bool:
    """Permanently unload RapidOCRLite at process exit so daemon threads cannot reload it."""
    global _rapid_shutting_down
    with _rapid_lock:
        _rapid_shutting_down = True
        return _destroy_handle_locked()


def _create_handle_locked(lib: ctypes.CDLL) -> int:
    _, det, rec, dct = rapidocr_files(_rapid_lib_dir)
    opts = _RpocrOptions()
    lib.rpocr_options_init_ex(ctypes.byref(opts), ctypes.sizeof(opts))
    opts.backend = _RPOCR_BACKEND_CPU
    # Match rapidocr 3.10 PP-OCRv6 detection settings; desktop screenshots are upright so
    # disable the 0/180° classifier (which also falsely flipped some small English lines).
    opts.det_threshold = 0.3
    opts.det_box_threshold = 0.5
    opts.det_unclip_ratio = 1.6
    opts.det_limit_type = 0  # max (long side)
    opts.det_limit_side_len = RAPIDOCR_DET_LIMIT_SIDE
    opts.det_mean = (ctypes.c_float * 3)(0.5, 0.5, 0.5)
    opts.det_std = (ctypes.c_float * 3)(0.5, 0.5, 0.5)
    opts.det_use_dilation = 1
    opts.rec_batch_size = 6
    opts.use_cls = 0
    opts.cls_model = None
    handle = lib.rpocr_create(_c_path(det), _c_path(rec), _c_path(dct), ctypes.byref(opts))
    if not handle:
        raise OCRError(_rapid_error(lib, "rpocr_create failed"))
    return int(handle)


def warm_up_rapidocr() -> None:
    """Optionally load the native RapidOCRLite models ahead of time (used by selftest/tests)."""
    global _rapid_handle, _rapid_last_used
    with _rapid_lock:
        if _rapid_shutting_down or sys.is_finalizing():
            return
        lib = _load_rapid_lib_locked()
        if lib is None:
            return
        if _rapid_handle is None:
            _rapid_handle = _create_handle_locked(lib)
        _rapid_last_used = time.monotonic()
        _schedule_idle_unload_locked()


_qt_types: tuple[Any, ...] | None = None


def _get_qt_types():
    global _qt_types
    if _qt_types is None:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
        from PySide6.QtGui import QImage, QPainter
        _qt_types = (Qt, QImage, QPainter, QBuffer, QByteArray, QIODevice)
    return _qt_types


def prepare_image(img: Any, max_dim: int = 8000) -> Any:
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


def qimage_to_png(img: Any, max_dim: int = 8000) -> bytes:
    """Prepare ``img`` for OCR and encode as PNG bytes."""
    _, _, _, QBuffer, QByteArray, QIODevice = _get_qt_types()
    img = prepare_image(img, max_dim=max_dim)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    # PySide's stubs say ``bytes``, but at runtime only ``str`` is accepted here
    img.save(buf, "PNG")
    buf.close()
    return bytes(data.data())


def _qimage_to_rgb(img: Any, max_side: int = RAPIDOCR_MAX_SIDE) -> tuple[int, int, bytes]:
    """Convert a QImage directly into tightly packed row-major RGB888 (zero PNG roundtrip)."""
    Qt, QImage, *_ = _get_qt_types()
    if img.isNull():
        raise OCRError(tr("无法解码图片数据"))
    if max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    rgb = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = rgb.width(), rgb.height(), rgb.bytesPerLine()
    stride = w * 3
    mv = memoryview(rgb.constBits())
    if bpl == stride:
        raw = bytes(mv[: h * stride])
    else:
        raw = b"".join(mv[y * bpl : y * bpl + stride] for y in range(h))
    return w, h, raw


def _decode_png_rgb(png: bytes, max_side: int = RAPIDOCR_MAX_SIDE) -> tuple[int, int, bytes]:
    """Decode PNG bytes into tightly packed row-major RGB888 using Qt's built-in libpng
    (thread-safe QImage; avoids Pillow, OpenCV and NumPy completely)."""
    _, QImage, *_ = _get_qt_types()
    img = QImage.fromData(png)
    return _qimage_to_rgb(img, max_side=max_side)


def _run_rapid(data: bytes | Any) -> list[tuple[list[list[float]], str, float]]:
    if isinstance(data, (bytes, bytearray, memoryview)):
        w, h, raw = _decode_png_rgb(bytes(data))
    else:
        w, h, raw = _qimage_to_rgb(data)
    # Zero-copy pointer into Python bytes; raw and c_buf stay alive across rpocr_recognize.
    c_buf = ctypes.c_char_p(raw)
    rimg = _RpocrImage(w, h, ctypes.cast(c_buf, ctypes.c_void_p))

    global _rapid_handle, _rapid_last_used
    with _rapid_lock:  # one recognition at a time: bounded memory and serialized C handle
        if _rapid_shutting_down or sys.is_finalizing():
            return []
        lib = _load_rapid_lib_locked()
        if lib is None:
            raise OCRError(tr("RapidOCR 不可用：请运行 python scripts/fetch_ocr_assets.py 下载离线模型"))
        if _rapid_handle is None:
            _rapid_handle = _create_handle_locked(lib)
        res = _RpocrResult()
        try:
            rc = lib.rpocr_recognize(_rapid_handle, ctypes.byref(rimg), ctypes.byref(res))
            if rc != _RPOCR_OK:
                raise OCRError(_rapid_error(lib, f"rpocr_recognize failed ({rc})"))
            out: list[tuple[list[list[float]], str, float]] = []
            for i in range(int(res.count)):
                item = res.items[i]
                text = item.text.decode("utf-8", "replace") if item.text else ""
                score = float(item.confidence)
                if text and score >= RAPIDOCR_TEXT_SCORE:
                    box = [[float(item.box[k].x), float(item.box[k].y)] for k in range(4)]
                    out.append((box, text, score))
            return out
        finally:
            lib.rpocr_result_free(ctypes.byref(res))
            _rapid_last_used = time.monotonic()
            _schedule_idle_unload_locked()


def rapid_lines(result: list) -> list[OcrLine]:
    """RapidOCR boxes ``[(box, text, score), ...]`` (box = four corner points) as lines:
    boxes on the same visual row are joined left to right."""
    boxes = []
    for box, text, *_ in result:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        boxes.append(OcrLine(str(text), min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)))
    boxes.sort(key=lambda b: (b.y + b.h / 2, b.x))
    rows: list[list[OcrLine]] = []
    row_centers: list[tuple[float, float]] = []  # (sum_cy, max_h)
    for b in boxes:
        cy = b.y + b.h / 2
        if rows:
            sum_cy, max_h = row_centers[-1]
            mean_cy = sum_cy / len(rows[-1])
            if abs(cy - mean_cy) < 0.5 * max(b.h, max_h):
                rows[-1].append(b)
                row_centers[-1] = (sum_cy + cy, max(max_h, b.h))
                continue
        rows.append([b])
        row_centers.append((cy, b.h))
    lines = []
    for row in rows:
        row.sort(key=lambda b: b.x)
        x, y = min(b.x for b in row), min(b.y for b in row)
        lines.append(OcrLine(" ".join(b.text for b in row), x, y,
                             max(b.right for b in row) - x, max(b.bottom for b in row) - y))
    return lines


def rapid_ocr(data: bytes | Any, merge: bool = True) -> str:
    if not rapidocr_available():
        raise OCRError(tr("RapidOCR 不可用：请运行 python scripts/fetch_ocr_assets.py 下载离线模型"))
    result = _run_rapid(data)
    if not result:
        return ""
    lines = rapid_lines(result)
    return merge_lines(lines) if merge else normalize_ocr_text([ln.text for ln in lines])


# --------------------------------------------------------------------- API ----
def _internal_code(tag: str) -> str:
    """A Windows recognizer tag ("zh-Hans-CN", "zh-TW", "ko-KR") as an internal language code."""
    low = tag.lower()
    for code, prefixes in _TAG_PREFIXES.items():
        if low.startswith(prefixes):
            return code
    return low.split("-")[0]


def ocr_order(engine: str, langs: list[str], language: str | None = None) -> list[str]:
    """Engines to try, in order. ``auto``: RapidOCR first when its model reads the languages
    the user works with (the recognizer chosen for Windows OCR, else the first and second
    language), otherwise Windows OCR first; the other one is the fallback."""
    if engine in ("windows", "rapidocr"):
        return [engine]
    wanted = [_internal_code(language)] if language and language != "auto" else [c for c in langs if c]
    rapid_first = all(code in RAPIDOCR_LANGS for code in wanted)
    return ["rapidocr", "windows"] if rapid_first else ["windows", "rapidocr"]


def recognize(image: bytes | Any, engine: str = "auto", lang: str | None = None,
              langs: list[str] | None = None, *, merge: bool = True, language: str | None = None,
              max_dim: int = 8000) -> str:
    """Recognise text in a PNG ``bytes`` buffer or a ``QImage``. Blocking; run in a worker
    thread (after ``preload`` on the GUI thread).

    When given a ``QImage``, RapidOCR reads its RGB888 pixels directly without a PNG
    encode/decode roundtrip; Windows OCR encodes to PNG lazily on this worker thread.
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
                png_cache = qimage_to_png(prepared, max_dim=win_max)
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
