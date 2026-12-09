"""Pure text layout, OCR line normalisation and paragraph-merging heuristics.

Kept independent of OS/OCR backends so both OCR results and clipboard selection
processing can reuse these helpers without importing native OCR bindings.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

# Han, kana and full-width punctuation: scripts written without spaces between words.
# (Not Hangul: Korean separates words with spaces, and the recognizer returns them.)
# Escapes on purpose: a literal U+F900 is easily normalised to U+8C48 by editors, which
# silently widened the range to include Hangul.
_NOSPACE = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f"
_CJK_SPACE_RE = re.compile(rf"(?<=[{_NOSPACE}])\s+(?=[{_NOSPACE}])")
_NOSPACE_RE = re.compile(rf"[{_NOSPACE}]")


def _clean(text: str) -> str:
    """Remove the spaces Windows OCR inserts between CJK characters."""
    return _CJK_SPACE_RE.sub("", text.strip())


def normalize_ocr_text(lines: list[str]) -> str:
    """Join OCR lines one per line (no paragraph merging)."""
    return "\n".join(c for c in map(_clean, lines) if c)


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
