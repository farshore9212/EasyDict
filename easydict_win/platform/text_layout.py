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


_MULTI_WORD_RE = re.compile(r"\S\s+\S")
_HYPHEN_END_RE = re.compile(r"(\S*[A-Za-z])-$")


def _tail(parts: list[str], limit: int = 64) -> str:
    """Return up to the last ``limit`` characters across ``parts`` in O(1) time."""
    if not parts:
        return ""
    if len(parts[-1]) >= limit:
        return parts[-1][-limit:]
    chunks: list[str] = []
    need = limit
    for p in reversed(parts):
        if len(p) >= need:
            chunks.append(p[-need:])
            break
        chunks.append(p)
        need -= len(p)
    chunks.reverse()
    return "".join(chunks)


def _append_wrapped(parts: list[str], b: str) -> None:
    """Append wrapped continuation ``b`` to ``parts`` in O(1) amortized time."""
    if not parts:
        parts.append(b)
        return
    tail = _tail(parts)
    if tail.endswith("-"):
        hyphenated = _HYPHEN_END_RE.search(tail)
        if hyphenated and b and "a" <= b[0] <= "z":
            # "transla-" + "tion"; a compound that was broken at its own hyphen keeps it
            if "-" not in hyphenated.group(1):
                for idx in range(len(parts) - 1, -1, -1):
                    if parts[idx]:
                        parts[idx] = parts[idx][:-1]
                        break
            parts.append(b)
            return
    if _NOSPACE_RE.match(tail[-1]) or _NOSPACE_RE.match(b[0]):
        parts.append(b)
        return
    parts.append(" ")
    parts.append(b)


def _join_wrapped(a: str, b: str) -> str:
    parts = [a]
    _append_wrapped(parts, b)
    return "".join(parts)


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
    return end is not prev or bool(_MULTI_WORD_RE.search(prev))


# Lines that strongly signal source code rather than wrapped prose.
_CODE_LINE_RE = re.compile(
    r"[{}=]$|\s=\s|"
    r"^\s*(?:"
    r"def\s+[A-Za-z_]\w*\s*\(|"
    r"class\s+[A-Za-z_]\w*(?:\s*\([^)]*\))?\s*[:{]|"
    r"import\s+[A-Za-z_][\w.]*(?:\s+as\s+[A-Za-z_]\w*)?\s*$|"
    r"from\s+[A-Za-z_.][\w.]*\s+import\s+|"
    r"(?:async\s+)?function\s+[A-Za-z_$]\w*\s*\(|"
    r"(?:const|let|var)\s+[A-Za-z_$]\w*\s*(?::[^=]+)?=|"
    r"#include\s*[<\"])|"
    r"^[ \t]+return(?:\s|;|$)|"
    r"^return(?:\s*(?:\(|\[|\{|;|$)|(?:\s+(?:None|True|False|null|true|false|self|this|-?\d+)\b))"
)
_CODE_SEMICOLON_RE = re.compile(r"(?:[()\[\]{}=]|->|::|\b(?:return|int|float|double|char|void|const|let|var|auto|import|using)\b).*;[ \t]*$")


def _looks_like_code(lines: list[str]) -> bool:
    """True when ``lines`` look like source code (keep original line breaks).

    Unlike a single global regex, this avoids treating prose with a single line-ending
    semicolon or a single first-line paragraph indent as code.
    """
    indented = 0
    semicolons = 0
    prev_opened = False
    for line in lines:
        if _CODE_LINE_RE.search(line):
            return True
        stripped = line.rstrip()
        if stripped.endswith(";"):
            if _CODE_SEMICOLON_RE.search(stripped):
                return True
            semicolons += 1
            if semicolons >= 2:
                return True
        is_indented = bool(stripped) and line[0] in (" ", "\t")
        if is_indented:
            if prev_opened:
                return True
            indented += 1
            if indented >= 2:
                return True
        prev_opened = stripped.endswith((":", "{", "(", "\\"))
    return False


def join_soft_breaks(text: str) -> str:
    """Join lines of copied text that continue the sentence of the previous line (see
    ``continues_sentence``): text selected in PDFs and web pages often carries the visual
    line breaks, which translation services translate as separate segments. Text that
    looks like code is returned unchanged; empty lines (paragraphs) are kept."""
    if "\n" not in text:
        return text
    raw_lines = text.splitlines()
    if _looks_like_code(raw_lines):
        return text
    paragraphs: list[str] = []
    cur_parts: list[str] = []
    cur_has_multiword = False

    def flush() -> None:
        nonlocal cur_has_multiword
        if cur_parts:
            paragraphs.append("".join(cur_parts))
            cur_parts.clear()
            cur_has_multiword = False

    for line in raw_lines:
        stripped = line.strip()
        if cur_parts and stripped and stripped[0].islower() and not _LIST_RE.match(stripped):
            tail = _tail(cur_parts)
            # If the paragraph already spans multiple words (or multiple joined pieces), we only
            # need to check the trailing characters instead of rescanning the entire paragraph.
            end = tail[:-1] if tail[-1] in ",-" else tail
            if end and end[-1].isalpha() and not _NOSPACE_RE.match(end[-1]):
                if end is not tail or cur_has_multiword or _MULTI_WORD_RE.search(tail):
                    _append_wrapped(cur_parts, stripped)
                    cur_has_multiword = True
                    continue
        flush()
        rstripped = line.rstrip()
        if rstripped:
            cur_parts.append(rstripped)
            cur_has_multiword = bool(_MULTI_WORD_RE.search(rstripped))
        else:
            paragraphs.append("")
    flush()
    return "\n".join(paragraphs)


class _Page:
    """Measurements of the recognized lines, and how each line relates to the next one."""

    def __init__(self, lines: list[OcrLine]) -> None:
        self.lines = lines
        self.widths = [_units(ln.text) for ln in lines]
        self.line_h = median(ln.h for ln in lines) or 1.0
        self.unit = median(ln.w / max(1, w) for ln, w in zip(lines, self.widths, strict=True)) or 1.0
        self.right_edge = max(ln.right for ln in lines)
        # The longest line always "reaches" the right edge, so a single long label in a menu
        # would look wrapped: trust the edge when several lines reach it or there are only two.
        reaching = sum(1 for ln in lines if self.right_edge - ln.right < 3 * self.unit)
        self.margin_known = reaching >= 2 or len(lines) == 2
        gaps = [b.y - a.bottom for a, b in pairwise(lines) if b.y >= a.y + a.h * 0.5]
        self.typical_gap = median(gaps) if len(gaps) >= 3 else None
        # Verse, lyrics, one sentence per line: (nearly) every line ends with punctuation;
        # wrapped prose only does by chance.
        ends = [ln.text[-1] in _PUNCT_END for ln in lines[:-1]]
        self.verse = len(ends) >= 2 and sum(ends) >= (len(ends) if len(ends) < 4 else 0.75 * len(ends))

    def relations(self) -> list[str]:
        """``row``, ``para``, ``wrap`` or ``line`` for each pair of neighbours."""
        found = [self._relation(i) for i in range(len(self.lines) - 1)]
        if all(r == "para" for r in found):
            return ["line"] * len(found)         # evenly spaced lines (menus, lists): no empty lines
        return found

    def _relation(self, i: int) -> str:
        prev, cur = self.lines[i], self.lines[i + 1]
        if abs((cur.y + cur.h / 2) - (prev.y + prev.h / 2)) < 0.5 * max(prev.h, cur.h):
            return "row"                         # same visual row (table cells, columns)
        if self._new_paragraph(prev, cur):
            return "para"
        if not self.verse and continues_sentence(prev.text, cur.text):
            return "wrap"                        # "meet" / "your bridge to the": language says so
        return "wrap" if self._wrapped(i) else "line"

    def _new_paragraph(self, prev: OcrLine, cur: OcrLine) -> bool:
        gap = cur.y - prev.bottom
        if gap < -prev.h:                        # jumped back up: next column
            return True
        # Boxes hug the glyphs, so the gap between lines of one paragraph is already 0.5-1.5
        # line heights depending on the line spacing: compare with the usual gap when known.
        if self.typical_gap is None:
            return gap > 1.6 * self.line_h
        return gap > 2.0 * self.line_h or (gap > 1.6 * self.typical_gap and gap > 0.6 * self.line_h)

    def _wrapped(self, i: int) -> bool:
        """Whether the layout broke line ``i``: the start of the next one did not fit any more."""
        prev, cur, width, unit = self.lines[i], self.lines[i + 1], self.widths[i], self.unit
        if self.verse or _LIST_RE.match(cur.text) or width < MIN_WRAPPED_UNITS:
            return False
        if not self.margin_known and width < 2 * MIN_WRAPPED_UNITS:
            return False
        indent, short = cur.x - prev.x, prev.right - cur.right
        if abs(indent) > 2 * unit and abs(indent - short) < max(2 * unit, 0.25 * abs(indent)):
            return False                         # centred lines (titles)
        ended = prev.text[-1] in _SENTENCE_END
        if ended and indent > 3 * unit:
            return False                         # first-line indent of a new paragraph
        cur_unit = cur.w / max(1, self.widths[i + 1]) or unit
        needed = _first_token_units(cur.text) * cur_unit
        # Glyph widths vary, so be lenient in the middle of a sentence.
        return self.right_edge - prev.right < needed * (1.0 if ended else 1.5)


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
    separators = {"row": " ", "line": "\n", "para": "\n\n"}
    parts: list[str] = [lines[0].text]
    for line, relation in zip(lines[1:], _Page(lines).relations(), strict=True):
        if relation == "wrap":
            _append_wrapped(parts, line.text)
        else:
            parts.append(separators[relation])
            parts.append(line.text)
    return "".join(parts)
