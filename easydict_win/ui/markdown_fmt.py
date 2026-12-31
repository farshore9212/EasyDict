"""Pure-Python Markdown/HTML formatting helpers for result cards (no Qt dependency)."""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING

from ..services import QueryResult

if TYPE_CHECKING:
    from .theme import Palette

_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_LIST_RE = re.compile(r"^\s*([-*+]|\d+[.)])\s+")
_REF_DEF_RE = re.compile(r"^ {0,3}\[[^\]]+\]:\s*")
# CommonMark code span: opening and closing backtick runs must have the exact same length.
_CODE_SPAN_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
# "<" that could open an HTML tag/comment (but not an autolink such as <https://...>)
_HTML_OPEN_RE = re.compile(r"<(?!https?://)(?=[A-Za-z/!?])")
# Ensure an odd number of backslashes before "![", so "\![" does not become "\\![" (active image).
_IMAGE_OPEN_RE = re.compile(r"(\\*)(!\[)")


def _fence_open(line: str) -> tuple[str, int] | None:
    """If ``line`` opens a CommonMark fenced code block, return ``(char, length)``."""
    m = _FENCE_OPEN_RE.match(line)
    if not m:
        return None
    marker, info = m.group(1), m.group(2)
    # Backtick fence info strings may not contain backticks (so ```inline``` is a code span).
    if marker[0] == "`" and "`" in info:
        return None
    return marker[0], len(marker)


def _fence_close(line: str, char: str, length: int) -> bool:
    """CommonMark closing fence: up to 3 spaces, >= opening fence chars, then only whitespace."""
    stripped = line.lstrip(" ")
    if len(line) - len(stripped) > 3:
        return False
    rest = stripped.rstrip(" \t\r")
    return len(rest) >= length and set(rest) == {char}


def has_reference_definitions(text: str) -> bool:
    """Return True if ``text`` contains a Markdown reference link definition outside code fences."""
    fence: tuple[str, int] | None = None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if fence is not None:
            if _fence_close(line, *fence):
                fence = None
            continue
        opened = _fence_open(line)
        if opened is not None:
            fence = opened
            continue
        if _REF_DEF_RE.match(line):
            return True
    return False


def find_safe_commit_offset(text: str, start: int) -> tuple[int, int] | None:
    """Return ``(commit_end, next_start)`` for the latest safe top-level block boundary in ``text[start:]``.

    ``start`` must already sit at a clean top-level boundary (outside any fence). A boundary is
    committed only after a subsequent non-empty, non-indented top-level line arrives so loose
    lists, indented continuations, blockquotes, tables, and reference definitions are not split.
    """
    fence: tuple[str, int] | None = None
    prev_nonempty = ""
    saw_blank = False
    blank_start = -1
    last_safe: tuple[int, int] | None = None
    pos = start
    for raw_line in text[start:].splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        if fence is not None:
            if _fence_close(line, *fence):
                fence = None
            saw_blank = False
            prev_nonempty = line
            pos += len(raw_line)
            continue
        opened = _fence_open(line)
        if opened is not None:
            if saw_blank and blank_start > start and not _REF_DEF_RE.match(prev_nonempty):
                last_safe = (blank_start, pos)
            fence = opened
            saw_blank = False
            prev_nonempty = line
            pos += len(raw_line)
            continue
        if not line.strip():
            if not saw_blank and prev_nonempty:
                saw_blank = True
                blank_start = pos
            pos += len(raw_line)
            continue
        if (
            saw_blank
            and blank_start > start
            and line[0] not in (" ", "\t", ">", "|")
            and not _LIST_RE.match(line)
            and not _REF_DEF_RE.match(prev_nonempty)
            and not _REF_DEF_RE.match(line)
        ):
            last_safe = (blank_start, pos)
        saw_blank = False
        prev_nonempty = line
        pos += len(raw_line)
    return last_safe


def _neutralize_markup(line: str) -> str:
    """Keep angle-bracket text and image syntax literal outside inline code spans.

    Qt's Markdown importer interprets raw HTML: ``<input>`` or ``List<String>`` vanish
    and can swallow the rest of the text, and ``![](file:...)`` loads local images.
    Translations of code/HTML snippets must show these characters as they are.
    """
    def fix(text: str) -> str:
        text = _HTML_OPEN_RE.sub("&lt;", text)
        return _IMAGE_OPEN_RE.sub(
            lambda m: m.group(0) if len(m.group(1)) % 2 else m.group(1) + "\\" + m.group(2), text)

    out, pos = [], 0
    for m in _CODE_SPAN_RE.finditer(line):
        out.append(fix(line[pos:m.start()]))
        out.append(m.group(0))  # entities are literal inside code spans: leave as is
        pos = m.end()
    out.append(fix(line[pos:]))
    return "".join(out)


def _with_line_break(line: str, nxt: str, in_list: bool) -> list[str]:
    """``line`` and whatever makes Markdown start a new line before ``nxt``."""
    if not line.strip() or not nxt.strip() or _fence_open(nxt) is not None or line.lstrip().startswith("|"):
        return [line]
    if in_list:     # continuation -> paragraph inside the same list item
        return [line, ""] if nxt[:1] in (" ", "\t") and not _LIST_RE.match(nxt) else [line]
    if _LIST_RE.match(nxt):
        return [line]           # a list starts on the next line anyway
    return [line.rstrip() + "  "]


def markdown_with_line_breaks(text: str) -> str:
    """Prepare model output for Qt's Markdown renderer.

    1. CRLF/CR line endings are normalized so closing fences never carry trailing ``\\r``.
    2. Raw HTML and image syntax are neutralised (see ``_neutralize_markup``).
    3. Single newlines are made significant, as in the model's plain-text intent.

    Markdown joins consecutive lines into one paragraph, which would collapse
    dictionary-style answers ("word [phonetic]" / "n. meanings" / examples).
    Plain lines followed by another non-empty line get a hard break (two
    trailing spaces). Not inside fenced code or tables, and not in lists: Qt
    turns a hard break inside a list item into a new, separately *numbered*
    block, so an indented continuation line becomes a paragraph of the same
    item instead (blank line before it).
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    fence: tuple[str, int] | None = None
    in_list = False
    # CommonMark: an indented code block cannot interrupt a paragraph; it only starts after
    # a blank line (or at the start of the document) or continues an existing indented code block.
    allow_indented_code = True
    for i, line in enumerate(lines):
        if fence is not None:
            if _fence_close(line, *fence):
                fence = None
                allow_indented_code = True
            out.append(line)
            continue
        opened = _fence_open(line)
        if opened is not None:
            fence = opened
            in_list = False
            allow_indented_code = False
            out.append(line)
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        is_list = bool(_LIST_RE.match(line))
        indented = line[:1] in (" ", "\t")
        if is_list:
            in_list = True
        elif line.strip() and not indented:
            in_list = False
        # an indented code block (outside lists, not interrupting a paragraph) is literal already
        indented_code = (
            allow_indented_code and not in_list and bool(line.strip())
            and (line.startswith("    ") or line.startswith("\t"))
        )
        allow_indented_code = not line.strip() or indented_code
        if not indented_code:
            line = _neutralize_markup(line)
        out.extend(_with_line_break(line, nxt, in_list))
    return "\n".join(out)


def render_result_html(result: QueryResult, p: Palette, include_tags: bool = True) -> str:
    """Rich text for the definitions / translation part of a result."""
    out: list[str] = []
    if result.translation.strip():
        text = html.escape(result.translation.strip()).replace("\n", "<br>")
        out.append(f"<div style='margin:2px 0; line-height:150%;'>{text}</div>")
    if result.definitions:
        rows = []
        for d in result.definitions:
            pos = (
                f'<span style="color:{p.accent}; font-weight:700; font-style:italic;">'
                f"{html.escape(d.pos)}</span>&nbsp;&nbsp;"
                if d.pos else ""
            )
            rows.append(f"<div style='margin:3px 0; line-height:148%;'>{pos}{html.escape(d.meaning)}</div>")
        out.append("".join(rows))
    if result.forms:
        forms = "&nbsp;·&nbsp;".join(
            f"{html.escape(n)} <span style='color:{p.text}; font-weight:700;'>{html.escape(v)}</span>"
            for n, v in result.forms
        )
        out.append(
            f"<div style='color:{p.secondary}; font-size:90%; margin-top:8px; line-height:145%;'>{forms}</div>"
        )
    if include_tags and result.tags:
        tags = "&nbsp;&nbsp;".join(
            f"<span style='background:{p.badge}; color:{p.accent}; font-size:84%; font-weight:700;'>"
            f"&nbsp;{html.escape(t)}&nbsp;</span>"
            for t in result.tags
        )
        out.append(f"<div style='margin-top:8px;'>{tags}</div>")
    return "".join(out)
