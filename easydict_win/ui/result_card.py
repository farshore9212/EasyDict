"""A collapsible card showing one service's result."""

from __future__ import annotations

import html
import re
import time
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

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


#: Streaming answers are re-rendered as a whole, and the GUI thread's cost grows with the
#: length (Markdown parsing plus several QLabel layout passes: ~120 ms for 18K characters,
#: while partial results arrive every 60 ms). Updates are coalesced, and the next one waits
#: PARTIAL_PACING times the measured cost, which keeps rendering to ~1/4 of the GUI thread's
#: time on any machine (the measured part is about half of the total, see _render_partial).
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

        self.content = QLabel()
        self.content.setWordWrap(True)
        self.content.setTextFormat(Qt.TextFormat.RichText)
        self.content.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                             | Qt.TextInteractionFlag.LinksAccessibleByMouse)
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
            self._set_markdown(text)
        else:
            self._set_rich(html.escape(text).replace("\n", "<br>"))
        # The layout needs both hints anyway and QLabel caches them: computing them here
        # costs nothing extra and measures about half of what this update costs in total.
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
