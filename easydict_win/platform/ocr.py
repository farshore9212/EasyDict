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
import threading
import unicodedata
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

from ..i18n import tr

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


def merge_lines(lines: list[OcrLine]) -> str:
    """Join OCR lines into paragraphs.

    A line continues the previous one when the layout wrapped it: the previous line
    reaches the right edge of the text (the next word would not have fit), is long
    enough to be prose, and the next line is not a list item, a new indented paragraph,
    a centred line or separated by a larger gap. Wrapped lines are joined with a space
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
    if (engine == "rapidocr" or (engine == "auto" and not windows_ocr_available())) and rapidocr_available():
        try:
            # Force top-level RapidOCR dependencies (cv2, onnxruntime, numpy, yaml) to import
            # on the GUI thread rather than lazily on the OCR worker thread.
            from rapidocr_onnxruntime import RapidOCR  # noqa: F401
        except Exception:  # pragma: no cover
            log.debug("rapidocr preload failed", exc_info=True)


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
_rapid_engine = None
_rapid_lock = threading.Lock()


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


def rapid_lines(result: list) -> list[OcrLine]:
    """RapidOCR output ``[[box, text, score], ...]`` (box = four corner points) as lines:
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
    global _rapid_engine
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as e:
        raise OCRError(tr("未安装 RapidOCR：pip install rapidocr_onnxruntime")) from e
    with _rapid_lock:
        if _rapid_engine is None:
            _rapid_engine = RapidOCR()
        engine = _rapid_engine
    result, _ = engine(png)
    if not result:
        return ""
    lines = rapid_lines(result)
    return merge_lines(lines) if merge else normalize_ocr_text([ln.text for ln in lines])


# --------------------------------------------------------------------- API ----
def recognize(png: bytes, engine: str = "auto", lang: str | None = None,
              langs: list[str] | None = None, *, merge: bool = True, language: str | None = None) -> str:
    """Recognise text in a PNG image. Blocking; run in a worker thread.

    ``langs``: the user's languages, most preferred first (see choose_ocr_language);
    ``lang`` is shorthand for a single one. ``language``: a Windows recognizer tag chosen
    in the settings ("auto"/None = pick from ``langs``). ``merge``: join wrapped lines
    into paragraphs (see merge_lines)."""
    preferred = list(langs or ([lang] if lang else []))
    if engine in ("auto", "windows") and windows_ocr_available():
        try:
            return windows_ocr(png, preferred, merge, language)
        except OCRError:
            if engine == "windows" or not rapidocr_available():
                raise
        except Exception as e:
            log.exception("Windows OCR failed")
            if engine == "windows" or not rapidocr_available():
                raise OCRError(tr("Windows OCR 失败：{e}").format(e=e)) from e
    if engine in ("auto", "rapidocr") and rapidocr_available():
        return rapid_ocr(png, merge)
    raise OCRError(tr("没有可用的 OCR 引擎。Windows 10/11 请安装 winrt 依赖；或 pip install rapidocr_onnxruntime"))
