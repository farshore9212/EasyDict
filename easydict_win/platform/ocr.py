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
import re
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from statistics import median

from ..i18n import tr
from . import win32

log = logging.getLogger(__name__)

# Han, kana and full-width punctuation: scripts written without spaces between words.
# (Not Hangul: Korean separates words with spaces, and the recognizer returns them.)
# Escapes on purpose: a literal U+F900 is easily normalised to U+8C48 by editors, which
# silently widened the range to include Hangul.
_NOSPACE = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f"
_CJK_SPACE_RE = re.compile(rf"(?<=[{_NOSPACE}])\s+(?=[{_NOSPACE}])")
_NOSPACE_RE = re.compile(rf"[{_NOSPACE}]")


class OCRError(Exception):
    pass


def _clean(text: str) -> str:
    """Remove the spaces Windows OCR inserts between CJK characters."""
    return _CJK_SPACE_RE.sub("", text.strip())


def normalize_ocr_text(lines: list[str]) -> str:
    """Join OCR lines one per line (no paragraph merging)."""
    return "\n".join(c for c in map(_clean, lines) if c)


# -------------------------------------------------------- paragraph merging ---
@dataclass
class OcrLine:
    """One recognised line and its bounding box in image pixels."""

    text: str
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h


# "- item", "• item", "1. item", "2) item", "(3) item", "(a) item", "① item", "一、item"
_LIST_RE = re.compile(r"(?:[-•·●○■□▪◦*+–—]\s|\d{1,3}[.)、）](?!\d)|[(（][0-9a-zA-Z]{1,3}[)）]|[a-zA-Z]\)\s"
                      r"|[①-⑳]|[一二三四五六七八九十]{1,3}[、.．])")
_SENTENCE_END = "。！？.!?…；;:：”’\"')）」』"
_PUNCT_END = _SENTENCE_END + ",，、"
_NO_LINE_START = "，。、；：！？）》」』”’,.;:!?)"   # punctuation that is never moved to a new line alone
MIN_WRAPPED_UNITS = 20    # a wrapped line of prose is at least this wide (half-width cells)


def _units(text: str) -> int:
    """Display width in half-width cells (East Asian wide characters count as two)."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _first_token_units(text: str) -> int:
    """Cells the layout needed to keep the start of ``text`` on the previous line."""
    if _NOSPACE_RE.match(text):
        n = 1
        while n < len(text) and text[n] in _NO_LINE_START:
            n += 1
        return _units(text[:n])
    word = re.match(rf"[^\s{_NOSPACE}]+", text)
    return min(20, _units(word.group(0)) if word else 1) + 1   # + the space before it


def _join_wrapped(a: str, b: str) -> str:
    # only the tail: this runs once per joined line, on the whole text so far
    hyphenated = re.search(r"(\S*[A-Za-z])-$", a[-64:]) if a.endswith("-") else None
    if hyphenated and re.match(r"[a-z]", b):
        # "transla-" + "tion"; a compound that was broken at its own hyphen keeps it
        return (a if "-" in hyphenated.group(1) else a[:-1]) + b
    if _NOSPACE_RE.match(a[-1]) or _NOSPACE_RE.match(b[0]):
        return a + b
    return a + " " + b


def continues_sentence(prev: str, cur: str) -> bool:
    """Whether ``cur`` obviously continues the sentence of ``prev`` in a script that has
    letter case (Latin, Greek, Cyrillic): ``prev`` stops mid-sentence, on a letter, comma or
    hyphen, and ``cur`` starts with a lowercase letter. Short ragged lines (headlines, PDF
    text, captions) wrap where the layout alone cannot tell a continuation from a new line.
    A single word does not count as a sentence (word lists keep one word per line)."""
    if not prev or not cur or not cur[0].islower() or _LIST_RE.match(cur):
        return False
    end = prev[:-1] if prev[-1] in ",-" else prev
    if not end or not end[-1].isalpha() or _NOSPACE_RE.match(end[-1]):
        return False
    return end is not prev or len(prev.split()) >= 2


# lines of code (indented, assignments, ending with a brace or semicolon) keep their breaks
_CODE_RE = re.compile(r"^[ \t]+\S|[{};=]$|\s=\s", re.M)


def join_soft_breaks(text: str) -> str:
    """Join lines of copied text that continue the sentence of the previous line (see
    ``continues_sentence``): text selected in PDFs and web pages often carries the visual
    line breaks, which translation services translate as separate segments. Text that
    looks like code is returned unchanged; empty lines (paragraphs) are kept."""
    if "\n" not in text or _CODE_RE.search(text):
        return text
    out: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if out and out[-1] and stripped and continues_sentence(out[-1], stripped):
            out[-1] = _join_wrapped(out[-1], stripped)
        else:
            out.append(line.rstrip())
    return "\n".join(out)


def merge_lines(lines: list[OcrLine]) -> str:
    """Join OCR lines into paragraphs.

    A line continues the previous one when the layout wrapped it: the previous line
    reaches the right edge of the text (the next word would not have fit), is long
    enough to be prose, and the next line is not a list item, a new indented paragraph,
    a centred line or separated by a larger gap -- or, whatever the layout, when the text
    itself shows the sentence goes on (``continues_sentence``). Wrapped lines are joined with a space
    (nothing for Chinese/Japanese, and a trailing hyphen is removed); other lines keep
    their line break, paragraphs are separated by an empty line.
    """
    lines = [OcrLine(_clean(ln.text), ln.x, ln.y, ln.w, ln.h) for ln in lines]
    lines = [ln for ln in lines if ln.text]
    if not lines:
        return ""
    line_h = median(ln.h for ln in lines) or 1.0
    unit = median(ln.w / max(1, _units(ln.text)) for ln in lines) or 1.0
    right_edge = max(ln.right for ln in lines)
    # The longest line always "reaches" the right edge, so a single long label in a menu
    # would look wrapped: trust the edge when several lines reach it or there are only two.
    reaching = sum(1 for ln in lines if right_edge - ln.right < 3 * unit)
    margin_known = reaching >= 2 or len(lines) == 2
    pairs = list(pairwise(lines))
    gaps = [b.y - a.bottom for a, b in pairs if b.y >= a.y + a.h * 0.5]
    typical_gap = median(gaps) if len(gaps) >= 3 else None
    # Verse, lyrics, one sentence per line: (nearly) every line ends with punctuation;
    # wrapped prose only does by chance.
    ends = [a.text[-1] in _PUNCT_END for a, _ in pairs]
    verse = len(ends) >= 2 and sum(ends) >= (len(ends) if len(ends) < 4 else 0.75 * len(ends))

    def relation(prev: OcrLine, cur: OcrLine) -> str:
        if abs((cur.y + cur.h / 2) - (prev.y + prev.h / 2)) < 0.5 * max(prev.h, cur.h):
            return "row"                         # same visual row (table cells, columns)
        gap = cur.y - prev.bottom
        if gap < -prev.h:                        # jumped back up: next column
            return "para"
        # Boxes hug the glyphs, so the gap between lines of one paragraph is already 0.5-1.5
        # line heights depending on the line spacing: compare with the usual gap when known.
        if typical_gap is None:
            if gap > 1.6 * line_h:
                return "para"
        elif gap > 2.0 * line_h or (gap > 1.6 * typical_gap and gap > 0.6 * line_h):
            return "para"
        if not verse and continues_sentence(prev.text, cur.text):
            return "wrap"                        # "meet" / "your bridge to the": language says so
        width = _units(prev.text)
        if verse or _LIST_RE.match(cur.text) or width < MIN_WRAPPED_UNITS:
            return "line"
        if not margin_known and width < 2 * MIN_WRAPPED_UNITS:
            return "line"
        indent, short = cur.x - prev.x, prev.right - cur.right
        if abs(indent) > 2 * unit and abs(indent - short) < max(2 * unit, 0.25 * abs(indent)):
            return "line"                        # centred lines (titles)
        ended = prev.text[-1] in _SENTENCE_END
        if ended and indent > 3 * unit:
            return "line"                        # first-line indent of a new paragraph
        cur_unit = cur.w / max(1, _units(cur.text)) or unit
        needed = _first_token_units(cur.text) * cur_unit
        # Glyph widths vary, so be lenient in the middle of a sentence.
        room = right_edge - prev.right
        return "wrap" if room < needed * (1.0 if ended else 1.5) else "line"

    relations = [relation(a, b) for a, b in pairs]
    if relations and all(r == "para" for r in relations):
        relations = ["line"] * len(relations)    # evenly spaced lines (menus, lists): no empty lines
    out = lines[0].text
    for (_prev, cur), rel in zip(pairs, relations, strict=True):
        if rel == "wrap":
            out = _join_wrapped(out, cur.text)
        else:
            out += {"row": " ", "line": "\n", "para": "\n\n"}[rel] + cur.text
    return out


# ------------------------------------------------------------------ Windows ---


def preload(engine: str = "auto") -> None:
    """Import the OCR engine modules on the calling (GUI) thread before recognising on
    a worker thread: first imports on worker threads raced with the GC under PySide.
    RapidOCRLite runs purely in C++ via ctypes + Qt QImage, so loading models lazily on
    the worker thread imports no Python modules."""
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
    if engine in ("auto", "rapidocr"):
        _get_qt_types()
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


def _load_rapid_lib() -> ctypes.CDLL | None:
    global _rapid_lib, _rapid_lib_dir
    base = rapidocr_dir()
    lib_path, det, rec, dct = rapidocr_files(base)
    if not (lib_path.is_file() and det.is_file() and rec.is_file() and dct.is_file()):
        return None
    with _rapid_lock:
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
    lib = _load_rapid_lib()
    if lib is None:
        return
    global _rapid_handle, _rapid_last_used
    with _rapid_lock:
        if _rapid_handle is None:
            _rapid_handle = _create_handle_locked(lib)
        _rapid_last_used = time.monotonic()
        _schedule_idle_unload_locked()


_qt_types: tuple[object, object] | None = None


def _get_qt_types():
    global _qt_types
    if _qt_types is None:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        _qt_types = (Qt, QImage)
    return _qt_types


def _decode_png_rgb(png: bytes, max_side: int = RAPIDOCR_MAX_SIDE) -> tuple[int, int, bytes]:
    """Decode PNG bytes into tightly packed row-major RGB888 using Qt's built-in libpng
    (thread-safe QImage; avoids Pillow, OpenCV and NumPy completely)."""
    Qt, QImage = _get_qt_types()

    img = QImage.fromData(png)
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


def _run_rapid(png: bytes) -> list[tuple[list[list[float]], str, float]]:
    lib = _load_rapid_lib()
    if lib is None:
        raise OCRError(tr("RapidOCR 不可用：请运行 python scripts/fetch_ocr_assets.py 下载离线模型"))
    w, h, raw = _decode_png_rgb(png)
    c_buf = ctypes.create_string_buffer(raw, len(raw))
    rimg = _RpocrImage(w, h, ctypes.cast(c_buf, ctypes.c_void_p))

    global _rapid_handle, _rapid_last_used
    with _rapid_lock:  # one recognition at a time: bounded memory and serialized C handle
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
    for b in boxes:
        last = rows[-1][-1] if rows else None
        if last is not None and abs((b.y + b.h / 2) - (last.y + last.h / 2)) < 0.5 * max(b.h, last.h):
            rows[-1].append(b)
        else:
            rows.append([b])
    lines = []
    for row in rows:
        row.sort(key=lambda b: b.x)
        x, y = min(b.x for b in row), min(b.y for b in row)
        lines.append(OcrLine(" ".join(b.text for b in row), x, y,
                             max(b.right for b in row) - x, max(b.bottom for b in row) - y))
    return lines


def rapid_ocr(png: bytes, merge: bool = True) -> str:
    if not rapidocr_available():
        raise OCRError(tr("RapidOCR 不可用：请运行 python scripts/fetch_ocr_assets.py 下载离线模型"))
    result = _run_rapid(png)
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


def recognize(png: bytes, engine: str = "auto", lang: str | None = None,
              langs: list[str] | None = None, *, merge: bool = True, language: str | None = None) -> str:
    """Recognise text in a PNG image. Blocking; run in a worker thread (after ``preload``
    on the GUI thread).

    ``langs``: the user's languages, most preferred first; ``lang`` is shorthand for a single
    one. ``language``: a Windows recognizer tag chosen in the settings ("auto"/None = pick
    from ``langs``). ``merge``: join wrapped lines into paragraphs (see merge_lines)."""
    preferred = list(langs or ([lang] if lang else []))
    available = {"windows": windows_ocr_available, "rapidocr": rapidocr_available}
    order = [e for e in ocr_order(engine, preferred, language) if available[e]()]
    error: OCRError | None = None
    for name in order:
        try:
            if name == "rapidocr":
                return rapid_ocr(png, merge)
            return windows_ocr(png, preferred, merge, language)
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
