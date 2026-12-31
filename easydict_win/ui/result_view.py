"""The text of a result: sizes itself to its content and renders streamed Markdown incrementally."""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QTextCursor,
    QTextDocument,
    QTextDocumentFragment,
    QTextFormat,
    QTextOption,
    QWheelEvent,
)
from PySide6.QtWidgets import QFrame, QSizePolicy, QTextBrowser, QWidget

from .markdown_fmt import find_safe_commit_offset, markdown_with_line_breaks
from .markdown_style import INDENT_WIDTH, style_markdown
from .theme import Palette


class ResultView(QTextBrowser):
    """Auto-sizing, fixed-width QTextBrowser with cached heightForWidth and incremental streaming."""

    linkActivated = Signal(str)

    def __init__(self, palette: Palette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ResultContent")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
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
        self._height_cache: dict[tuple[int, int, str], int] = {}     # (content, width, font) -> height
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

    def textFormat(self) -> Qt.TextFormat:
        return self._format

    def setTextFormat(self, fmt: Qt.TextFormat) -> None:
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

    def setText(self, text: str) -> None:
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

        safe = find_safe_commit_offset(raw_text, self._commit_len)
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

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        if not self._raw_text:
            return 0
        w = max(1, width)
        doc = self.document()
        key = (self._doc_rev, w, doc.defaultFont().key())
        cached = self._height_cache.get(key)
        if cached is not None:
            return cached
        if doc.textWidth() != float(w):
            doc.setTextWidth(float(w))
        h = math.ceil(doc.size().height())
        if self._format == Qt.TextFormat.MarkdownText:
            last = doc.lastBlock()
            if last.isValid() and last.blockFormat().hasProperty(QTextFormat.Property.BlockCodeFence):
                h += 5  # room for bottom padding of trailing rounded code box
        if len(self._height_cache) > 8:
            self._height_cache.clear()
        self._height_cache[key] = h
        return h

    def sizeHint(self) -> QSize:
        w = self._effective_width()
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:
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

    def resizeEvent(self, e: QResizeEvent) -> None:
        super().resizeEvent(e)
        self.verticalScrollBar().setValue(0)
        h = self.heightForWidth(self._effective_width())
        if h != self._last_height:
            self._last_height = h
            self.updateGeometry()

    def changeEvent(self, e: QEvent) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            # One stylesheet change sends dozens of these, switching back and forth between fonts:
            # measure nothing here, the layout asks for the height (cached per font) afterwards.
            self._scratch.setDefaultFont(self.document().defaultFont())
            self.updateGeometry()

    def paintEvent(self, e: QPaintEvent) -> None:
        vw = self.viewport().width()
        if vw > 1 and self.document().textWidth() != float(vw):
            self.document().setTextWidth(float(vw))
        quote_runs: list[tuple[float, float]] = []
        code_runs: list[tuple[float, float]] = []
        if self._format == Qt.TextFormat.MarkdownText and self._raw_text and vw > 4:
            quote_runs, code_runs = self._decoration_runs(self.document(), self.document().documentLayout())
            if code_runs:
                self._paint_code_backgrounds(code_runs, vw)
        super().paintEvent(e)
        if quote_runs or code_runs:
            self._paint_markdown_foreground(quote_runs, code_runs, vw)

    @staticmethod
    def _code_box(top: float, bottom: float, vw: int) -> QRectF:
        box_top = max(0.5, top - 4.0)
        box_bottom = bottom + 4.0
        return QRectF(0.5, box_top, vw - 1.0, max(6.0, box_bottom - box_top))

    def _paint_code_backgrounds(self, code_runs: list[tuple[float, float]], vw: int) -> None:
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._palette.code_bg))
        for top, bottom in code_runs:
            painter.drawRoundedRect(self._code_box(top, bottom, vw), 6.0, 6.0)
        painter.end()

    def _paint_markdown_foreground(
        self, quote_runs: list[tuple[float, float]], code_runs: list[tuple[float, float]], vw: int
    ) -> None:
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if quote_runs:
            bar_color = QColor(self._palette.accent)
            bar_color.setAlphaF(0.72)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bar_color)
            for top, bottom in quote_runs:
                painter.drawRoundedRect(QRectF(2.0, top + 1.5, 3.0, max(6.0, bottom - top - 3.0)), 1.5, 1.5)
        if code_runs:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(self._palette.border), 1.0))
            for top, bottom in code_runs:
                painter.drawRoundedRect(self._code_box(top, bottom, vw), 6.0, 6.0)
        painter.end()

    @staticmethod
    def _decoration_runs(doc: QTextDocument, layout: object) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
        quotes: list[tuple[float, float]] = []
        codes: list[tuple[float, float]] = []
        block = doc.begin()
        while block.isValid():
            fmt = block.blockFormat()
            is_code = fmt.hasProperty(QTextFormat.Property.BlockCodeFence)
            is_quote = not is_code and fmt.hasProperty(QTextFormat.Property.BlockQuoteLevel) and bool(block.text())
            if is_code or is_quote:
                # blockBoundingRect() already excludes topMargin/bottomMargin and matches line extents.
                rect = layout.blockBoundingRect(block)  # type: ignore[attr-defined]
                top, bottom = rect.top(), rect.bottom()
                target = codes if is_code else quotes
                if target and abs(top - target[-1][1]) <= 2.5:
                    target[-1] = (target[-1][0], bottom)
                else:
                    target.append((top, bottom))
            block = block.next()
        return quotes, codes

    def event(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.Wheel:
            e.ignore()
            return False
        return super().event(e)

    def viewportEvent(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.Wheel:
            e.ignore()
            return False
        return super().viewportEvent(e)

    def wheelEvent(self, e: QWheelEvent) -> None:
        e.ignore()
