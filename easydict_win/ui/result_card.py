"""A collapsible card showing one service's result."""

from __future__ import annotations

import html
import math
import time
from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QDesktopServices,
    QGuiApplication,
    QKeyEvent,
    QTextCursor,
    QTextDocument,
    QTextDocumentFragment,
)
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
from .markdown_fmt import (
    _fence_close as _fence_close,
)
from .markdown_fmt import (
    _fence_open as _fence_open,
)
from .markdown_fmt import (
    _find_safe_commit_offset as _find_safe_commit_offset,
)
from .markdown_fmt import (
    _neutralize_markup as _neutralize_markup,
)
from .markdown_fmt import (
    has_reference_definitions as has_reference_definitions,
)
from .markdown_fmt import (
    markdown_with_line_breaks as markdown_with_line_breaks,
)
from .markdown_fmt import (
    render_result_html as render_result_html,
)
from .markdown_style import INDENT_WIDTH, style_markdown
from .skeleton import Skeleton
from .theme import Palette, icon
from .widgets import flash_done, set_icon, tool_button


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
    """Collapses / expands the card: by mouse, or with the keyboard once focused."""

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("ResultHeader")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleDescription(tr("按 Enter 折叠或展开"))

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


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
        self.document().setIndentWidth(INDENT_WIDTH)
        self.document().setUndoRedoEnabled(False)       # nothing to undo in a read-only view
        self._scratch = QTextDocument(self)
        self.set_palette(palette)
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

    def set_palette(self, palette: Palette) -> None:
        """Colors for what is rendered from now on; the owner renders the current state again."""
        self._palette = palette
        self._reset_stream()
        css = f"a {{ color: {palette.accent}; }}"
        self.document().setDefaultStyleSheet(css)
        self._scratch.setDefaultStyleSheet(css)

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

    def finish_streaming(self) -> None:
        """Keep the rendered document intact and leave streaming mode so later theme changes re-render."""
        self._reset_stream()

    def setText(self, text: str) -> None:  # noqa: N802
        self._reset_stream()
        self._raw_text = text
        doc = self.document()
        if not text:
            doc.clear()
        elif self._format == Qt.TextFormat.MarkdownText:
            doc.setMarkdown(text)
            style_markdown(doc, 0, self._palette)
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
            style_markdown(doc, 0, self._palette)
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
        style_markdown(doc, pos + 1, self._palette)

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
    """Signals: ``speak(text, lang, audio_url)``, ``toggled(service_id, collapsed)``, ``retry(service_id)``,
    ``configure(service_id)``."""

    speak = Signal(str, str, str)
    toggled = Signal(str, bool)
    retry = Signal(str)
    configure = Signal(str)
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
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(4, 2, 2, 2)
        self.name_label = QLabel()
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

        self.skeleton = Skeleton(palette.border)
        bl.addWidget(self.skeleton)
        self.content = _ResultView(palette)
        self.content.linkActivated.connect(_open_web_link)
        bl.addWidget(self.content)
        self.notice = QLabel()      # why the answer above is not complete
        self.notice.setObjectName("Notice")
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.notice.hide()
        bl.addWidget(self.notice)

        tools = QHBoxLayout()
        tools.setContentsMargins(0, 2, 0, 0)
        tools.setSpacing(2)
        self.speak_btn = tool_button("speaker", tr("朗读"), palette)
        self.copy_btn = tool_button("copy", tr("复制"), palette)
        self.link_btn = tool_button("link", tr("在网页中查看"), palette)
        self.retry_btn = tool_button("retry", tr("重试"), palette)
        self.configure_btn = tool_button("settings", tr("设置此服务"), palette)
        self.configure_btn.setText(tr("设置此服务"))
        self.configure_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._tools = (self.speak_btn, self.copy_btn, self.link_btn, self.retry_btn, self.configure_btn)
        for b in self._tools:
            tools.addWidget(b)
        tools.addStretch(1)
        self.speak_btn.clicked.connect(self._speak_result)
        self.copy_btn.clicked.connect(self._copy)
        self.link_btn.clicked.connect(self._open_link)
        self.retry_btn.clicked.connect(lambda: self.retry.emit(self.service_id))
        self.configure_btn.clicked.connect(lambda: self.configure.emit(self.service_id))
        bl.addLayout(tools)
        root.addWidget(self.body)

        self._partial_timer = QTimer(self)
        self._partial_timer.setSingleShot(True)
        self._partial_timer.timeout.connect(self._render_partial)
        self._partial_due = 0.0       # monotonic time before which no partial is rendered
        self._pending_partial: str | None = None

        self.set_name(service_name)
        self._state: tuple[Any, ...] = ("loading",)
        self.set_loading()
        self._apply_collapsed()

    def set_name(self, name: str) -> None:
        self.name_label.setText(name)
        self.header.setAccessibleName(name)
        self.content.setAccessibleName(name)

    # ------------------------------------------------------------- state
    def _show_tools(self, *shown: QToolButton) -> None:
        for b in self._tools:
            b.setVisible(b in shown)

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
        self.content.set_palette(palette)
        self.skeleton.set_color(palette.border)
        for b in self.findChildren(QToolButton):
            if b.property("edIconName"):
                set_icon(b, b.property("edIconName"), palette.secondary)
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
        self._show_tools()

    def is_pending(self) -> bool:
        return self._state[0] == "pending"

    def set_loading(self) -> None:
        self._state = ("loading",)
        self._drop_partial()
        self._partial_due = 0.0  # a new query (or retry): its first partial shows at once
        self.result = None
        self.status.setText(tr("查询中…"))
        self._clear_word_row()
        self._set_rich("")
        self.skeleton.show()
        self._show_tools()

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
        self.skeleton.hide()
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
        """Leave the previous state: called first by every ``set_*`` except ``set_partial``."""
        self.skeleton.hide()
        self._pending_partial = None
        self._partial_timer.stop()
        self._set_notice("")

    def _set_notice(self, reason: str) -> None:
        self.notice.setText(tr("译文不完整：{reason}").format(reason=reason) if reason else "")
        self.notice.setVisible(bool(reason))

    def set_error(self, message: str, configurable: bool = False) -> None:
        """``configurable``: the service has settings that may fix it, so offer to open them."""
        if self._state[0] == "partial" and self._state[1].strip():
            # keep what was already streamed (and maybe read) instead of replacing it
            self.set_result(QueryResult(self.service_id, translation=self._state[1], incomplete=message),
                            self.target_lang)
            return
        self._state = ("error", message, configurable)
        self._drop_partial()
        self.result = None
        self.status.setText(tr("失败"))
        self._clear_word_row()
        self._set_rich(f"<span style='color:{self.palette_.error}'>{html.escape(message)}</span>")
        self._show_tools(self.retry_btn, *([self.configure_btn] if configurable else []))

    def set_result(self, result: QueryResult, target_lang: str) -> None:
        self._state = ("result", result, target_lang)
        self._drop_partial()
        self.result = result
        self.target_lang = target_lang
        self.status.setText(tr("不完整") if result.incomplete else "")
        self._set_notice(result.incomplete)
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
                    btn = tool_button("speaker", tr("朗读（{label}）").format(label=ph.label), p, 14)
                    btn.clicked.connect(lambda _=False, t=speak_text, lang=ph.lang, u=ph.audio_url: self.speak.emit(t, lang, u))
                    self.word_layout.addWidget(btn)
            self.word_layout.addStretch(1)
            self.word_row.show()
        if result.is_empty():
            self._set_rich(f"<span style='color:{p.secondary}'>{tr('没有查询到结果')}</span>")
        elif self.markdown and not (result.definitions or result.forms or result.tags):
            final_text = result.translation.strip()
            if (
                self.content._streaming
                and not has_reference_definitions(final_text)
                and final_text.startswith(self.content._stream_prefix)
            ):
                if final_text != self.content._raw_text:
                    self.content.set_streaming_markdown(final_text)
                self.content.finish_streaming()
            else:
                self._set_markdown(final_text)
        else:
            self._set_rich(render_result_html(result, p))
        self._show_tools(*(button for button, useful in (
            (self.speak_btn, result.translation.strip()), (self.copy_btn, result.copy_text()),
            (self.link_btn, result.link), (self.retry_btn, self.markdown or result.incomplete)) if useful))

    # ----------------------------------------------------------- actions
    def _speak_result(self) -> None:
        if self.result and self.result.translation.strip():
            self.speak.emit(self.result.translation.strip(), self.target_lang, "")

    def _copy(self) -> None:
        if self.result:
            text = self.result.copy_text()
            QGuiApplication.clipboard().setText(text)
            self.show_copied()
            self.copied.emit(text)

    def show_copied(self) -> None:
        flash_done(self.copy_btn, self.palette_)

    def _open_link(self) -> None:
        if self.result and self.result.link:
            _open_web_link(self.result.link)
