"""A collapsible card showing one service's result."""

from __future__ import annotations

import html
import time
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..services import QueryResult
from .markdown_fmt import has_reference_definitions, markdown_with_line_breaks, render_result_html
from .result_view import ResultView
from .service_icons import service_pixmap
from .skeleton import Skeleton
from .theme import Palette, icon
from .widgets import FlowLayout, divider, flash_done, repolish, set_icon, tool_button


def _open_web_link(url: str) -> None:
    """Links in (Markdown) results: only http(s) is opened, never file:/custom schemes."""
    qurl = QUrl(url)
    if qurl.scheme() in ("http", "https"):
        QDesktopServices.openUrl(qurl)


#: Streaming answers are rendered incrementally by block via ResultView, and updates are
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

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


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
        root.setContentsMargins(10, 7, 10, 7)
        root.setSpacing(6)
        root.addWidget(self._create_header())
        root.addWidget(self._create_body(palette))

        self._partial_timer = QTimer(self)
        self._partial_timer.setSingleShot(True)
        self._partial_timer.timeout.connect(self._render_partial)
        self._partial_due = 0.0       # monotonic time before which no partial is rendered
        self._pending_partial: str | None = None

        self.set_name(service_name)
        self._state: tuple[Any, ...] = ("loading",)
        self.set_loading()
        self._apply_collapsed()

    def _create_header(self) -> _Header:
        self.header = _Header()
        row = QHBoxLayout(self.header)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(7)
        self.badge_label = QLabel()
        self.badge_label.setFixedSize(18, 18)
        self._refresh_badge()
        self.name_label = QLabel()
        self.name_label.setObjectName("ServiceName")
        self.status = QLabel("")
        self.status.setObjectName("Status")
        self.status.hide()
        self.chevron = QLabel()
        row.addWidget(self.badge_label)
        row.addWidget(self.name_label)
        row.addWidget(self.status)
        row.addStretch(1)
        row.addWidget(self.chevron)
        self.header.clicked.connect(self.toggle)
        return self.header

    def _refresh_badge(self) -> None:
        self.badge_label.setPixmap(service_pixmap(self.service_id, 18, dark=self.palette_.name == "dark"))

    def _set_status(self, text: str, kind: str = "") -> None:
        self.status.setText(text)
        if self.status.property("edStatus") != kind:
            self.status.setProperty("edStatus", kind)
            repolish(self.status)
        self.status.setVisible(bool(text))

    def _create_body(self, palette: Palette) -> QWidget:
        self.body = QWidget()
        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(6)
        lay.addWidget(divider("CardDivider"))
        self.word_row = QWidget()
        self.word_layout = FlowLayout(self.word_row, h_spacing=8, v_spacing=4)
        self.word_layout.setContentsMargins(0, 2, 0, 2)
        lay.addWidget(self.word_row)
        self.skeleton = Skeleton(palette.skeleton, peak_color=palette.skeleton_peak)
        lay.addWidget(self.skeleton)
        self.content = ResultView(palette)
        self.content.linkActivated.connect(_open_web_link)
        lay.addWidget(self.content)
        self.tags_row = QWidget()
        self.tags_layout = FlowLayout(self.tags_row, h_spacing=6, v_spacing=4)
        self.tags_layout.setContentsMargins(0, 2, 0, 0)
        self.tags_row.hide()
        lay.addWidget(self.tags_row)
        self.notice = QLabel()      # why the answer above is not complete
        self.notice.setObjectName("Notice")
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.notice.hide()
        lay.addWidget(self.notice)
        outer.addWidget(inner)
        self.tools_row = self._create_tools(palette)
        outer.addWidget(self.tools_row)
        return self.body

    def _create_tools(self, palette: Palette) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        # Left margin 0 offsets QToolButton's 5px internal padding+border so icons sit optically flush with text.
        row.setContentsMargins(0, 2, 4, 0)
        row.setSpacing(4)
        self.configure_btn = QPushButton(tr("设置此服务"))
        self.configure_btn.setObjectName("ConfigureServiceBtn")
        self.configure_btn.setProperty("edIconSize", 14)
        self.configure_btn.setIconSize(QSize(14, 14))
        set_icon(self.configure_btn, "settings", palette.accent)
        self.configure_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.speak_btn = tool_button("speaker", tr("朗读"), palette, 15)
        self.copy_btn = tool_button("copy", tr("复制"), palette, 15)
        self.link_btn = tool_button("link", tr("在网页中查看"), palette, 15)
        self.retry_btn = tool_button("retry", tr("重试"), palette, 15)
        self._tools: tuple[QAbstractButton, ...] = (
            self.configure_btn, self.speak_btn, self.copy_btn, self.link_btn, self.retry_btn
        )
        for b in self._tools:
            row.addWidget(b)
        row.addStretch(1)
        self.speak_btn.clicked.connect(self._speak_result)
        self.copy_btn.clicked.connect(self._copy)
        self.link_btn.clicked.connect(self._open_link)
        self.retry_btn.clicked.connect(lambda: self.retry.emit(self.service_id))
        self.configure_btn.clicked.connect(lambda: self.configure.emit(self.service_id))
        return holder

    def set_name(self, name: str) -> None:
        self.name_label.setText(name)
        self.header.setAccessibleName(name)
        self.content.setAccessibleName(name)

    # ------------------------------------------------------------- state
    def _show_tools(self, *shown: QAbstractButton) -> None:
        for b in self._tools:
            b.setVisible(b in shown)
        self.tools_row.setVisible(bool(shown))

    def _apply_collapsed(self) -> None:
        self.body.setVisible(not self._collapsed)
        self.chevron.setPixmap(icon("chevron-right" if self._collapsed else "chevron-down",
                                    self.palette_.secondary, 15).pixmap(15, 15))

    def toggle(self) -> None:
        self._collapsed = not self._collapsed
        self._apply_collapsed()
        self.toggled.emit(self.service_id, self._collapsed)

    @staticmethod
    def _clear_flow(layout: FlowLayout, container: QWidget) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        container.hide()

    def _clear_word_row(self) -> None:
        self._clear_flow(self.word_layout, self.word_row)
        self._clear_flow(self.tags_layout, self.tags_row)

    def set_palette(self, palette: Palette) -> None:
        """Re-render the current state with new theme colors (no re-query)."""
        self.palette_ = palette
        self._refresh_badge()
        self.content.set_palette(palette)
        self.skeleton.set_color(palette.skeleton, palette.skeleton_peak)
        for b in self.findChildren(QAbstractButton):
            if b.property("edIconName"):
                color = palette.accent if b is self.configure_btn else palette.secondary
                set_icon(b, b.property("edIconName"), color)
        self._apply_collapsed()
        kind, *args = self._state
        getattr(self, f"set_{kind}")(*args)

    def set_pending(self) -> None:
        """Collapsed service that was not queried; it runs when expanded."""
        self._state = ("pending",)
        self._drop_partial()
        self.result = None
        self._set_status(tr("已折叠，展开后查询"), "pending")
        self._clear_word_row()
        self._set_rich("")
        self._show_tools()

    def is_pending(self) -> bool:
        return bool(self._state[0] == "pending")

    def set_loading(self) -> None:
        self._state = ("loading",)
        self._drop_partial()
        self._partial_due = 0.0  # a new query (or retry): its first partial shows at once
        self.result = None
        self._set_status(tr("查询中…"), "loading")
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
        self._set_status(tr("生成中…"), "streaming")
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
        self._set_status(tr("失败"), "error")
        self._clear_word_row()
        self._set_rich(f"<span style='color:{self.palette_.error}'>{html.escape(message)}</span>")
        self._show_tools(*([self.configure_btn] if configurable else []), self.retry_btn)

    def _populate_word_row(self, result: QueryResult) -> None:
        if not (result.word or result.phonetics):
            return
        p = self.palette_
        if result.word:
            w = QLabel(result.word)
            w.setObjectName("Headword")
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.word_layout.addWidget(w)
        for ph in result.phonetics:
            chip = QFrame()
            chip.setObjectName("PhoneticChip")
            chip_lay = QHBoxLayout(chip)
            chip_lay.setContentsMargins(6, 2, 4, 2)
            chip_lay.setSpacing(4)
            if ph.label:
                tag = QLabel(ph.label)
                tag.setObjectName("PhoneticTag")
                chip_lay.addWidget(tag)
            lbl = QLabel(ph.text)
            lbl.setObjectName("Phonetic")
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            chip_lay.addWidget(lbl)
            speak_text = ph.speak_text or result.word
            if speak_text:  # nothing to say: no (dead) speaker button
                btn = tool_button("speaker", tr("朗读（{label}）").format(label=ph.label), p, 13)
                btn.setObjectName("PhoneticSpeakBtn")
                btn.clicked.connect(
                    lambda _=False, t=speak_text, lang=ph.lang, u=ph.audio_url: self.speak.emit(t, lang, u)
                )
                chip_lay.addWidget(btn)
            self.word_layout.addWidget(chip)
        self.word_row.show()

    def _populate_tags_row(self, tags: list[str]) -> None:
        if not tags:
            return
        for tag in tags:
            chip = QLabel(tag)
            chip.setObjectName("TagChip")
            self.tags_layout.addWidget(chip)
        self.tags_row.show()

    def set_result(self, result: QueryResult, target_lang: str) -> None:
        self._state = ("result", result, target_lang)
        self._drop_partial()
        self.result = result
        self.target_lang = target_lang
        self._set_status(tr("不完整") if result.incomplete else "", "warning" if result.incomplete else "")
        self._set_notice(result.incomplete)
        self._clear_word_row()
        p = self.palette_
        self._populate_word_row(result)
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
            self._set_rich(render_result_html(result, p, include_tags=False))
            self._populate_tags_row(result.tags)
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
