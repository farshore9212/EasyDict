"""A collapsible card showing one service's result."""

from __future__ import annotations

import html
import math
import re
import time
from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QTextCursor, QTextDocument, QTextDocumentFragment
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..services import QueryResult
from .theme import Palette, icon


def _tool(name: str, tip: str, p: Palette, size: int = 16) -> QToolButton:
    b = QToolButton()
    b.setProperty("edIconName", name)
    b.setProperty("edIconSize", size)
    b.setIcon(icon(name, p.secondary, size))
    b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def _open_web_link(url: str) -> None:
    """Links in (Markdown) results: only http(s) is opened, never file:/custom schemes."""
    qurl = QUrl(url)
    if qurl.scheme() in ("http", "https"):
        QDesktopServices.openUrl(qurl)


#: Streaming answers are rendered incrementally by block via _ResultView, and updates are
#: still coalesced and paced by PARTIAL_PACING times the measured render cost so even a
#: single huge unbreakable block (e.g. one giant code fence) cannot starve the GUI thread.
PARTIAL_PACING = 8.0
PARTIAL_MIN_INTERVAL = 0.05
PARTIAL_MAX_INTERVAL = 1.0


class _Header(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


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
    rest = stripped.rstrip(" \t")
    return len(rest) >= length and set(rest) == {char}


def _find_safe_commit_offset(text: str, start: int) -> tuple[int, int] | None:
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


def markdown_with_line_breaks(text: str) -> str:
    """Prepare model output for Qt's Markdown renderer.

    1. Raw HTML and image syntax are neutralised (see ``_neutralize_markup``).
    2. Single newlines are made significant, as in the model's plain-text intent.

    Markdown joins consecutive lines into one paragraph, which would collapse
    dictionary-style answers ("word [phonetic]" / "n. meanings" / examples).
    Plain lines followed by another non-empty line get a hard break (two
    trailing spaces). Not inside fenced code or tables, and not in lists: Qt
    turns a hard break inside a list item into a new, separately *numbered*
    block, so an indented continuation line becomes a paragraph of the same
    item instead (blank line before it).
    """
    lines = text.split("\n")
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
        if not line.strip() or not nxt.strip() or _fence_open(nxt) is not None or line.lstrip().startswith("|"):
            out.append(line)
        elif in_list:
            out.append(line)
            if nxt[:1] in (" ", "\t") and not _LIST_RE.match(nxt):
                out.append("")  # continuation -> paragraph inside the same list item
        elif _LIST_RE.match(nxt):
            out.append(line)    # a list starts on the next line anyway
        else:
            out.append(line.rstrip() + "  ")
    return "\n".join(out)


def render_result_html(result: QueryResult, p: Palette) -> str:
    """Rich text for the definitions / translation part of a result."""
    out: list[str] = []
    if result.translation.strip():
        text = html.escape(result.translation.strip()).replace("\n", "<br>")
        out.append(f"<div style='margin:2px 0;'>{text}</div>")
    if result.definitions:
        rows = []
        for d in result.definitions:
            pos = f'<span style="color:{p.secondary}; font-style:italic;">{html.escape(d.pos)}</span>&nbsp; ' if d.pos else ""
            rows.append(f"<div style='margin:2px 0;'>{pos}{html.escape(d.meaning)}</div>")
        out.append("".join(rows))
    if result.forms:
        forms = " · ".join(f"{html.escape(n)} <b>{html.escape(v)}</b>" for n, v in result.forms)
        out.append(f"<div style='color:{p.secondary}; margin-top:6px;'>{forms}</div>")
    if result.tags:
        tags = "&nbsp;".join(
            f"<span style='background:{p.badge}; color:{p.accent};'>&nbsp;{html.escape(t)}&nbsp;</span>"
            for t in result.tags)
        out.append(f"<div style='margin-top:6px;'>{tags}</div>")
    return "".join(out)


class _ResultView(QTextBrowser):
    """Auto-sizing, fixed-width QTextBrowser with cached heightForWidth and incremental streaming."""

    linkActivated = Signal(str)  # noqa: N815  (mirrors QLabel.linkActivated)

    def __init__(self, palette: Palette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ResultContent")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.viewport().setAutoFillBackground(False)
        self.document().setDocumentMargin(0)
        self.set_link_color(palette.accent)
        sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)
        self.anchorClicked.connect(lambda url: self.linkActivated.emit(url.toString()))

        self._format = Qt.TextFormat.RichText
        self._raw_text = ""
        self._doc_rev = 0
        self._height_cache: dict[tuple[int, int], int] = {}
        self._last_height = 0
        self._streaming = False
        self._stream_prefix = ""
        self._commit_len = 0
        self._commit_doc_pos = 0
        self._scratch = QTextDocument(self)

    def set_link_color(self, color: str) -> None:
        self.document().setDefaultStyleSheet(f"a {{ color: {color}; }}")

    def textFormat(self) -> Qt.TextFormat:  # noqa: N802
        return self._format

    def setTextFormat(self, fmt: Qt.TextFormat) -> None:  # noqa: N802
        self._format = fmt

    def text(self) -> str:
        return self._raw_text

    def _reset_stream(self) -> None:
        self._streaming = False
        self._stream_prefix = ""
        self._commit_len = 0
        self._commit_doc_pos = 0

    def setText(self, text: str) -> None:  # noqa: N802
        self._reset_stream()
        self._raw_text = text
        doc = self.document()
        if not text:
            doc.clear()
        elif self._format == Qt.TextFormat.MarkdownText:
            doc.setMarkdown(text)
        else:
            doc.setHtml(text)
        self._on_doc_changed()

    def _replace_markdown_tail(self, pos: int, md_text: str) -> None:
        doc = self.document()
        cur = QTextCursor(doc)
        cur.setPosition(pos)
        cur.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        cur.removeSelectedText()
        if not md_text:
            return
        prepared = markdown_with_line_breaks(md_text)
        if pos == 0:
            doc.setMarkdown(prepared)
            return
        # Prepend a sentinel block so every block in ``prepared`` (headings, lists, tables)
        # starts on its own fresh block inside the fragment rather than inheriting the tail block.
        self._scratch.setDefaultFont(doc.defaultFont())
        self._scratch.setMarkdown("_\n\n" + prepared)
        sc = QTextCursor(self._scratch)
        sc.setPosition(self._scratch.begin().length() - 1)
        sc.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        cur.setPosition(pos)
        cur.insertFragment(QTextDocumentFragment(sc))

    def set_streaming_markdown(self, raw_text: str) -> None:
        """Incrementally render streamed Markdown, committing finished top-level blocks once."""
        self._format = Qt.TextFormat.MarkdownText
        doc = self.document()
        max_pos = max(0, doc.characterCount() - 1)
        if (
            not self._streaming
            or not raw_text.startswith(self._stream_prefix)
            or self._commit_doc_pos > max_pos
        ):
            self._reset_stream()
            self._streaming = True
            doc.clear()

        safe = _find_safe_commit_offset(raw_text, self._commit_len)
        if safe is not None:
            commit_end, next_start = safe
            chunk = raw_text[self._commit_len:commit_end].rstrip("\r\n")
            if chunk:
                self._replace_markdown_tail(self._commit_doc_pos, chunk)
                end_cur = QTextCursor(doc)
                end_cur.movePosition(QTextCursor.MoveOperation.End)
                self._commit_doc_pos = end_cur.position()
            self._commit_len = next_start
            self._stream_prefix = raw_text[:next_start]

        tail = raw_text[self._commit_len:]
        self._replace_markdown_tail(self._commit_doc_pos, tail)
        self._raw_text = raw_text
        self._on_doc_changed()

    def set_streaming_plain(self, raw_text: str) -> None:
        """Incrementally append streamed plain text."""
        self._format = Qt.TextFormat.RichText
        doc = self.document()
        if self._streaming and raw_text.startswith(self._raw_text):
            delta = raw_text[len(self._raw_text):]
            if delta:
                cur = QTextCursor(doc)
                cur.movePosition(QTextCursor.MoveOperation.End)
                cur.insertText(delta)
            self._raw_text = raw_text
            self._on_doc_changed()
            return
        self._reset_stream()
        self._streaming = True
        self._raw_text = raw_text
        doc.setPlainText(raw_text)
        self._on_doc_changed()

    def _effective_width(self) -> int:
        w = self.viewport().width()
        return w if w > 1 else 360

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        if not self._raw_text:
            return 0
        w = max(1, width)
        key = (self._doc_rev, w)
        cached = self._height_cache.get(key)
        if cached is not None:
            return cached
        doc = self.document()
        if doc.textWidth() != float(w):
            doc.setTextWidth(float(w))
        h = math.ceil(doc.size().height())
        if len(self._height_cache) > 8:
            self._height_cache.clear()
        self._height_cache[key] = h
        return h

    def sizeHint(self) -> QSize:  # noqa: N802
        w = self._effective_width()
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, self.heightForWidth(self._effective_width()))

    def _on_doc_changed(self) -> None:
        self._doc_rev += 1
        self._height_cache.clear()
        self.verticalScrollBar().setValue(0)
        self.horizontalScrollBar().setValue(0)
        h = self.heightForWidth(self._effective_width())
        if h != self._last_height:
            self._last_height = h
            self.updateGeometry()

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self.verticalScrollBar().setValue(0)
        h = self.heightForWidth(self._effective_width())
        if h != self._last_height:
            self._last_height = h
            self.updateGeometry()

    def changeEvent(self, e: QEvent) -> None:  # noqa: N802
        super().changeEvent(e)
        if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._scratch.setDefaultFont(self.document().defaultFont())
            self._on_doc_changed()

    def paintEvent(self, e) -> None:  # noqa: N802
        vw = self.viewport().width()
        if vw > 1 and self.document().textWidth() != float(vw):
            self.document().setTextWidth(float(vw))
        super().paintEvent(e)

    def event(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.Wheel:
            e.ignore()
            return False
        return super().event(e)

    def viewportEvent(self, e: QEvent) -> bool:  # noqa: N802
        if e.type() == QEvent.Type.Wheel:
            e.ignore()
            return False
        return super().viewportEvent(e)

    def wheelEvent(self, e) -> None:  # noqa: N802
        e.ignore()


class ResultCard(QFrame):
    """Signals: ``speak(text, lang, audio_url)``, ``toggled(service_id, collapsed)``, ``retry(service_id)``."""

    speak = Signal(str, str, str)
    toggled = Signal(str, bool)
    retry = Signal(str)
    copied = Signal(str)

    def __init__(self, service_id: str, service_name: str, palette: Palette, collapsed: bool = False,
                 parent: QWidget | None = None, markdown: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("ResultCard")
        self.service_id = service_id
        self.palette_ = palette
        self.result: QueryResult | None = None
        self.target_lang = "en"
        self._collapsed = collapsed
        self.markdown = markdown  # AI services: render translation as Markdown

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 8)
        root.setSpacing(4)

        self.header = _Header()
        self.header.setObjectName("ResultHeader")
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(4, 2, 2, 2)
        self.name_label = QLabel(service_name)
        self.name_label.setObjectName("ServiceName")
        self.status = QLabel("")
        self.status.setObjectName("Status")
        self.chevron = QLabel()
        hl.addWidget(self.name_label)
        hl.addSpacing(6)
        hl.addWidget(self.status)
        hl.addStretch(1)
        hl.addWidget(self.chevron)
        self.header.clicked.connect(self.toggle)
        root.addWidget(self.header)

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(4, 0, 4, 0)
        bl.setSpacing(4)

        self.word_row = QWidget()
        self.word_layout = QHBoxLayout(self.word_row)
        self.word_layout.setContentsMargins(0, 0, 0, 0)
        self.word_layout.setSpacing(6)
        bl.addWidget(self.word_row)

        self.content = _ResultView(palette)
        self.content.linkActivated.connect(_open_web_link)
        bl.addWidget(self.content)

        tools = QHBoxLayout()
        tools.setContentsMargins(0, 2, 0, 0)
        tools.setSpacing(2)
        self.speak_btn = _tool("speaker", tr("朗读"), palette)
        self.copy_btn = _tool("copy", tr("复制"), palette)
        self.link_btn = _tool("link", tr("在网页中查看"), palette)
        self.retry_btn = _tool("retry", tr("重试"), palette)
        for b in (self.speak_btn, self.copy_btn, self.link_btn, self.retry_btn):
            tools.addWidget(b)
        tools.addStretch(1)
        self.speak_btn.clicked.connect(self._speak_result)
        self.copy_btn.clicked.connect(self._copy)
        self.link_btn.clicked.connect(self._open_link)
        self.retry_btn.clicked.connect(lambda: self.retry.emit(self.service_id))
        bl.addLayout(tools)
        root.addWidget(self.body)

        self._partial_timer = QTimer(self)
        self._partial_timer.setSingleShot(True)
        self._partial_timer.timeout.connect(self._render_partial)
        self._partial_due = 0.0       # monotonic time before which no partial is rendered
        self._pending_partial: str | None = None

        self._state: tuple[Any, ...] = ("loading",)
        self.set_loading()
        self._apply_collapsed()

    # ------------------------------------------------------------- state
    def _apply_collapsed(self) -> None:
        self.body.setVisible(not self._collapsed)
        self.chevron.setPixmap(icon("chevron-right" if self._collapsed else "chevron-down",
                                    self.palette_.secondary, 16).pixmap(16, 16))

    def toggle(self) -> None:
        self._collapsed = not self._collapsed
        self._apply_collapsed()
        self.toggled.emit(self.service_id, self._collapsed)

    def _clear_word_row(self) -> None:
        while self.word_layout.count():
            item = self.word_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self.word_row.hide()

    def set_palette(self, palette: Palette) -> None:
        """Re-render the current state with new theme colors (no re-query)."""
        self.palette_ = palette
        self.content.set_link_color(palette.accent)
        for b in self.findChildren(QToolButton):
            if b.property("edIconName"):
                b.setIcon(icon(b.property("edIconName"), palette.secondary, b.property("edIconSize") or 16))
        self._apply_collapsed()
        kind, *args = self._state
        getattr(self, f"set_{kind}")(*args)

    def set_pending(self) -> None:
        """Collapsed service that was not queried; it runs when expanded."""
        self._state = ("pending",)
        self._drop_partial()
        self.result = None
        self.status.setText(tr("已折叠，展开后查询"))
        self._clear_word_row()
        self._set_rich("")
        for b in (self.speak_btn, self.copy_btn, self.link_btn, self.retry_btn):
            b.hide()

    def is_pending(self) -> bool:
        return self._state[0] == "pending"

    def set_loading(self) -> None:
        self._state = ("loading",)
        self._drop_partial()
        self._partial_due = 0.0  # a new query (or retry): its first partial shows at once
        self.result = None
        self.status.setText(tr("查询中…"))
        self._clear_word_row()
        self._set_rich(f"<span style='color:{self.palette_.secondary}'>…</span>")
        for b in (self.speak_btn, self.copy_btn, self.link_btn, self.retry_btn):
            b.hide()

    def _set_rich(self, rich_text: str) -> None:
        self.content.setTextFormat(Qt.TextFormat.RichText)
        self.content.setText(rich_text)

    def _set_markdown(self, text: str) -> None:
        self.content.setTextFormat(Qt.TextFormat.MarkdownText)
        self.content.setText(markdown_with_line_breaks(text))

    def set_partial(self, text: str) -> None:
        """Show a streamed answer so far; rendered at once or coalesced with later ones."""
        self._state = ("partial", text)
        self._pending_partial = text
        wait = self._partial_due - time.monotonic()
        if wait <= 0:
            self._render_partial()
        elif not self._partial_timer.isActive():
            self._partial_timer.start(int(wait * 1000) + 1)

    def _render_partial(self) -> None:
        text, self._pending_partial = self._pending_partial, None
        if text is None or self._state[0] != "partial":
            return
        start = time.monotonic()
        self.status.setText(tr("生成中…"))
        if self.markdown:
            self.content.set_streaming_markdown(text)
        else:
            self.content.set_streaming_plain(text)
        self.content.sizeHint()
        self.content.minimumSizeHint()
        cost = time.monotonic() - start
        self._partial_due = start + min(PARTIAL_MAX_INTERVAL, max(PARTIAL_MIN_INTERVAL, cost * PARTIAL_PACING))

    def _drop_partial(self) -> None:
        self._pending_partial = None
        self._partial_timer.stop()

    def set_error(self, message: str) -> None:
        self._state = ("error", message)
        self._drop_partial()
        self.result = None
        self.status.setText(tr("失败"))
        self._clear_word_row()
        self._set_rich(f"<span style='color:{self.palette_.error}'>{html.escape(message)}</span>")
        for b in (self.speak_btn, self.copy_btn, self.link_btn):
            b.hide()
        self.retry_btn.show()

    def set_result(self, result: QueryResult, target_lang: str) -> None:
        self._state = ("result", result, target_lang)
        self._drop_partial()
        self.result = result
        self.target_lang = target_lang
        self.status.setText("")
        self._clear_word_row()
        p = self.palette_
        if result.word or result.phonetics:
            if result.word:
                w = QLabel(f"<b>{html.escape(result.word)}</b>")
                w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                self.word_layout.addWidget(w)
            for ph in result.phonetics:
                lbl = QLabel(f"{html.escape(ph.label)} {html.escape(ph.text)}")
                lbl.setObjectName("Phonetic")
                lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                self.word_layout.addWidget(lbl)
                speak_text = ph.speak_text or result.word
                if speak_text:  # nothing to say: no (dead) speaker button
                    btn = _tool("speaker", tr("朗读（{label}）").format(label=ph.label), p, 14)
                    btn.clicked.connect(lambda _=False, t=speak_text, lang=ph.lang, u=ph.audio_url: self.speak.emit(t, lang, u))
                    self.word_layout.addWidget(btn)
            self.word_layout.addStretch(1)
            self.word_row.show()
        if result.is_empty():
            self._set_rich(f"<span style='color:{p.secondary}'>{tr('没有查询到结果')}</span>")
        elif self.markdown and not (result.definitions or result.forms or result.tags):
            self._set_markdown(result.translation.strip())
        else:
            self._set_rich(render_result_html(result, p))
        has_text = bool(result.translation.strip())
        self.speak_btn.setVisible(has_text)
        self.copy_btn.setVisible(bool(result.copy_text()))
        self.link_btn.setVisible(bool(result.link))
        self.retry_btn.setVisible(self.markdown)

    # ----------------------------------------------------------- actions
    def _speak_result(self) -> None:
        if self.result and self.result.translation.strip():
            self.speak.emit(self.result.translation.strip(), self.target_lang, "")

    def _copy(self) -> None:
        if self.result:
            text = self.result.copy_text()
            QGuiApplication.clipboard().setText(text)
            self.copied.emit(text)

    def _open_link(self) -> None:
        if self.result and self.result.link:
            _open_web_link(self.result.link)
