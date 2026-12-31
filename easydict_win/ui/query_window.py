"""The main query window (input box, language bar, result cards)."""

from __future__ import annotations

from urllib.parse import quote

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QHideEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from ..config import ConfigStore
from ..history import HistoryRecorder
from ..i18n import tr
from ..languages import AUTO, display_name
from ..query import QueryController
from ..services import QueryRequest, QueryResult, service_class, service_name
from .empty_state import EmptyState
from .floating_window import FloatingWindow, TitleBar
from .input_edit import InputEdit
from .language_bar import LanguageBar
from .result_card import ResultCard
from .shortcuts import IN_APP_SHORTCUTS, shortcut_of
from .theme import Palette, app_icon
from .tts import Speaker
from .widgets import divider, flash_done, repolish, set_icon, set_tip, tool_button


class QueryWindow(FloatingWindow):
    open_settings = Signal()
    open_history = Signal()
    #: "open this service in the settings" (a service id, or "" for the list)
    configure_service = Signal(str)
    request_snip = Signal()
    #: +1 / -1: the app changes Settings.font_size and re-applies the theme
    font_size_step = Signal(int)

    def __init__(self, store: ConfigStore, controller: QueryController, speaker: Speaker,
                 palette: Palette) -> None:
        super().__init__(store, palette)
        self.setObjectName("QueryWindow")
        self.setWindowTitle("Easydict")
        self.controller, self.speaker = controller, speaker
        self.cards: dict[str, ResultCard] = {}
        self._own_tools: list[QToolButton] = []
        self._service_order: list[str] = []
        self._deferred_services: set[str] = set()
        self._finished_copy: dict[str, str] = {}
        self._failed_services: set[str] = set()
        self._last_request: QueryRequest | None = None
        self.recorder: HistoryRecorder | None = None   # set by the app
        self.favorite = False          # the query on screen is starred
        self._copied_for: int = 0
        self._played_for: int = 0

        self.title_bar = self._create_title_bar()
        self.root_layout.addWidget(self.title_bar)
        self.root_layout.addWidget(self._create_input_card())
        self.languages = LanguageBar(palette)
        self.languages.swap_btn.clicked.connect(self.swap_languages)
        self.languages.changed.connect(self.requery)
        self.root_layout.addWidget(self.languages)
        self._add_results(self._create_results())

        self.shortcuts: dict[str, list[QShortcut]] = {}
        for sequences, _desc, method in IN_APP_SHORTCUTS:
            for seq in sequences:
                sc = QShortcut(QKeySequence(seq), self)
                sc.setContext(Qt.ShortcutContext.WindowShortcut)
                sc.activated.connect(getattr(self, method))
                self.shortcuts.setdefault(method, []).append(sc)

        self.refresh_hotkeys()
        self.input.setFocus()       # not the first button, however the window is shown

        controller.started.connect(self._on_started)
        controller.services_updated.connect(self._on_services_updated)
        controller.partial.connect(self._on_partial)
        controller.finished.connect(self._on_finished)
        controller.failed.connect(self._on_failed)
        controller.redetected.connect(self._on_redetected)

    # ------------------------------------------------------------- layout
    def _create_title_bar(self) -> TitleBar:
        bar = TitleBar(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(2, 2, 0, 0)
        row.setSpacing(4)
        brand = QLabel()
        brand.setPixmap(app_icon().pixmap(18, 18))
        brand.setFixedSize(18, 18)
        row.addWidget(brand)
        row.addSpacing(2)
        title = QLabel("Easydict")
        title.setObjectName("Title")
        row.addWidget(title)
        row.addStretch(1)
        self.pin_btn = self._tool("pin", tr("固定窗口（不自动隐藏）"), "toggle_pin", 16)
        self.pin_btn.setCheckable(True)
        self.pin_btn.toggled.connect(self.set_pinned)
        self.history_btn = self._tool("history", tr("查询历史"), "show_history", 16)
        self.history_btn.clicked.connect(self.open_history)
        self.settings_btn = self._tool("settings", tr("设置"), "show_settings", 16)
        self.settings_btn.clicked.connect(self.open_settings)
        self.close_btn = self._tool("close", tr("隐藏"), "", 16)
        self.close_btn.setObjectName("CloseBtn")
        set_tip(self.close_btn, tr("隐藏"), "Esc")
        self.close_btn.clicked.connect(self.hide)
        for b in (self.pin_btn, self.history_btn, self.settings_btn, self.close_btn):
            row.addWidget(b)
        return bar

    def _create_input_card(self) -> QFrame:
        self.input_card = QFrame()
        self.input_card.setObjectName("InputCard")
        self.input_card.setProperty("edFocused", False)
        lay = QVBoxLayout(self.input_card)
        lay.setContentsMargins(10, 8, 10, 6)
        lay.setSpacing(6)
        self.input = InputEdit()
        self.input.submitted.connect(self.submit)
        self.input.escaped.connect(self.hide)
        self.input.focus_changed.connect(self._on_input_focus)
        self.input.textChanged.connect(self._update_input_actions)
        lay.addWidget(self.input)
        lay.addWidget(divider("CardDivider"))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.detected_label = QLabel("")
        self.detected_label.setObjectName("DetectedBadge")
        self.detected_label.hide()
        row.addWidget(self.detected_label)
        row.addStretch(1)
        self.speak_input_btn = self._tool("speaker", tr("朗读输入"), "speak_input", 15)
        self.speak_input_btn.clicked.connect(self.speak_input)
        self.copy_input_btn = self._tool("copy", tr("复制输入"), "copy_query", 15)
        self.copy_input_btn.clicked.connect(self.copy_query)
        self.favorite_btn = self._tool("star", tr("收藏当前查询"), "toggle_favorite", 15)
        self.favorite_btn.clicked.connect(self.toggle_favorite)
        self.ocr_btn = self._tool("camera", tr("截图翻译"), "", 15)
        self.ocr_btn.clicked.connect(self.request_snip)
        self.clear_btn = self._tool("clear", tr("清空"), "clear", 15)
        self.clear_btn.clicked.connect(self.clear)
        self._text_actions = (self.speak_input_btn, self.copy_input_btn, self.favorite_btn, self.clear_btn)
        for b in (self.speak_input_btn, self.copy_input_btn, self.favorite_btn, self.ocr_btn, self.clear_btn):
            row.addWidget(b)
        lay.addLayout(row)
        self._update_input_actions()
        return self.input_card

    def _update_input_actions(self) -> None:
        has_text = bool(self.input.toPlainText().strip())
        for b in self._text_actions:
            b.setVisible(has_text)

    def _on_input_focus(self, focused: bool) -> None:
        if self.input_card.property("edFocused") != focused:
            self.input_card.setProperty("edFocused", focused)
            repolish(self.input_card)

    def _create_results(self) -> QWidget:
        holder = QWidget()
        self.results_layout = QVBoxLayout(holder)
        self.results_layout.setContentsMargins(0, 0, 4, 0)
        self.results_layout.setSpacing(8)
        self.empty_state = EmptyState(self.store.settings.hotkeys, self.palette_)
        self.empty_state.open_services.connect(lambda: self.configure_service.emit(""))
        self.results_layout.addWidget(self.empty_state)
        self.results_layout.addStretch(1)
        return holder

    def _tool(self, name: str, tip: str, method: str, size: int = 18) -> QToolButton:
        b = tool_button(name, tip, self.palette_, size, shortcut_of(method))
        self._own_tools.append(b)
        return b

    def refresh_hotkeys(self) -> None:
        """Show the current global hotkeys (they can be changed in the settings)."""
        hotkeys = self.store.settings.hotkeys
        set_tip(self.ocr_btn, tr("截图翻译"), hotkeys.snip_translate)
        self.empty_state.set_hotkeys(hotkeys)

    def _update_empty_state(self) -> None:
        req = self._last_request
        if not self.cards:
            if req is None:
                self.empty_state.show_guide()
            else:
                self.empty_state.show_no_service(f"{display_name(req.detected)} → {display_name(req.target)}")
        self.empty_state.setVisible(not self.cards)

    def apply_palette(self, palette: Palette) -> None:
        self.palette_ = palette
        if self.isVisible():
            self.apply_native_frame()  # border color follows the theme
        self.size_grip.set_color(palette.control)
        for b in self._own_tools:
            set_icon(b, b.property("edIconName"), palette.secondary)
        self.languages.set_palette(palette)
        self.empty_state.set_palette(palette)
        for card in self.cards.values():
            card.set_palette(palette)
        self._update_pin_icon()
        self._show_favorite(self.favorite)

    def _update_pin_icon(self) -> None:
        set_icon(self.pin_btn, "pin-filled" if self.pinned else "pin",
                 self.palette_.accent if self.pinned else self.palette_.secondary)

    def focus_input(self, select_all: bool = True) -> None:
        self.input.setFocus()
        if select_all:
            self.input.selectAll()

    def set_pinned(self, pinned: bool) -> None:
        self.pinned = pinned
        if self.pin_btn.isChecked() != pinned:
            self.pin_btn.setChecked(pinned)
        self._update_pin_icon()

    def hideEvent(self, e: QHideEvent) -> None:
        self.speaker.stop()
        super().hideEvent(e)

    # --------------------------------------------------------------- query
    def clear(self) -> None:
        self.controller.cancel()
        self.input.clear()
        self.detected_label.setText("")
        self.detected_label.hide()
        for sid in list(self.cards):
            self._remove_card(sid)
        self._service_order = []
        self._deferred_services = set()
        self._finished_copy = {}
        self._failed_services = set()
        self._last_request = None
        self._show_favorite(False)
        self._update_empty_state()
        self.input.setFocus()

    def set_text(self, text: str) -> None:
        self.input.setPlainText(text)
        cursor = self.input.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.input.setTextCursor(cursor)

    def query(self, text: str) -> None:
        self.set_text(text)
        self.submit()

    def submit(self) -> None:
        text = self.input.toPlainText().strip()
        if not text:
            return
        self.languages.end_override(unless_text=text)
        self.controller.query(text, self.languages.source, self.languages.target)

    def requery(self) -> None:
        text = self.input.toPlainText().strip()
        if text:
            self.controller.query(text, self.languages.source, self.languages.target, bypass_cache=True)

    def swap_languages(self) -> None:
        self.languages.swap(self._last_request)

    def _remove_card(self, sid: str) -> None:
        card = self.cards.pop(sid, None)
        if card is not None:
            self.results_layout.removeWidget(card)
            card.hide()             # it is deleted only when the event loop gets there
            card.deleteLater()

    def _ensure_card(self, sid: str, collapsed_set: set[str]) -> ResultCard:
        card = self.cards.get(sid)
        name = service_name(sid, self.store.settings)
        if card is None:
            cls = service_class(sid)
            card = ResultCard(sid, name, self.palette_, collapsed=sid in collapsed_set,
                              markdown=cls is not None and cls.kind == "ai")
            card.speak.connect(self.speaker.speak)
            card.toggled.connect(self._on_card_toggled)
            card.retry.connect(self.retry_service)
            card.configure.connect(self.configure_service)
            self.cards[sid] = card
        card.set_name(name)  # a custom service may have been renamed in the settings
        return card

    def _on_started(self, qid: int, req: QueryRequest, service_ids: list[str],
                    deferred: list[str] | None = None) -> None:
        self._last_request = req
        self._service_order = list(service_ids)
        self._deferred_services = set(deferred or ())
        self._finished_copy = {}
        self._failed_services = set()
        if self.input.toPlainText().strip() != req.text:
            self.set_text(req.text)
        self._show_languages(req)
        self._show_favorite(self.recorder is not None and self.recorder.is_favorite(req))
        for sid in list(self.cards):
            if sid not in service_ids:
                self._remove_card(sid)
        collapsed = set(self.store.settings.collapsed_services)
        for index, sid in enumerate(service_ids):
            card = self._ensure_card(sid, collapsed)
            self.results_layout.removeWidget(card)
            self.results_layout.insertWidget(index, card)
            if deferred and sid in deferred:
                card.set_pending()
            else:
                card.set_loading()
        self._update_empty_state()
        self.results_scroll.verticalScrollBar().setValue(0)

    def _on_services_updated(self, qid: int, req: QueryRequest, service_ids: list[str],
                             added: list[str], deferred: list[str]) -> None:
        """Incremental card update when language re-detection changes only the accepting services."""
        if qid != self.controller.current_id:
            return
        self._last_request = req
        self._service_order = list(service_ids)
        self._show_languages(req)
        added_set = set(added)
        deferred_set = set(deferred)
        self._deferred_services = (self._deferred_services & set(service_ids)) | deferred_set
        for sid in list(self.cards):
            if sid not in service_ids:
                self._remove_card(sid)
                self._finished_copy.pop(sid, None)
                self._failed_services.discard(sid)
        collapsed = set(self.store.settings.collapsed_services)
        for index, sid in enumerate(service_ids):
            card = self._ensure_card(sid, collapsed)
            self.results_layout.removeWidget(card)
            self.results_layout.insertWidget(index, card)
            if sid in added_set:
                if sid in deferred_set:
                    card.set_pending()
                else:
                    card.set_loading()
        self._update_empty_state()
        self._maybe_auto_copy(qid)

    def _show_languages(self, req: QueryRequest) -> None:
        prefix = tr("识别为 ") if req.source == AUTO else ""
        self.detected_label.setText(f"{prefix}{display_name(req.detected)} → {display_name(req.target)}")
        self.detected_label.show()

    def _on_redetected(self, qid: int, req: QueryRequest) -> None:
        """A translation service corrected the offline language guess (same target)."""
        if qid == self.controller.current_id:
            self._last_request = req
            self._show_languages(req)

    def _on_partial(self, qid: int, sid: str, text: str) -> None:
        if qid == self.controller.current_id and sid in self.cards:
            self.cards[sid].set_partial(text)

    def _maybe_auto_copy(self, qid: int) -> None:
        """Copy the highest-ranked active service's result once all earlier ones have settled."""
        if not self.store.settings.auto_copy_first_result or self._copied_for == qid or not self.isVisible():
            return
        for sid in self._service_order:
            if sid in self._deferred_services:
                continue
            if sid in self._finished_copy:
                text = self._finished_copy[sid]
                if text:
                    self._copied_for = qid
                    QGuiApplication.clipboard().setText(text)
                    self.cards[sid].show_copied()
                    return
                continue
            if sid in self._failed_services:
                continue
            return  # an earlier active service is still running

    def _on_finished(self, qid: int, sid: str, result: QueryResult) -> None:
        if qid != self.controller.current_id or sid not in self.cards:
            return
        req = self.controller.current_request
        self.cards[sid].set_result(result, req.target if req else "en")
        self._deferred_services.discard(sid)
        self._failed_services.discard(sid)
        # a cut-off answer is never put on the clipboard unasked
        self._finished_copy[sid] = "" if result.incomplete else result.copy_text()
        if not self.isVisible():  # hidden mid-query (Esc): no clipboard change or sound behind the user's back
            return
        self._maybe_auto_copy(qid)
        if self.store.settings.auto_play_word_audio and self._played_for != qid:
            self._play_word(qid, result)

    def _play_word(self, qid: int, result: QueryResult) -> None:
        """Speak a dictionary word once per query, with a recording if there is one."""
        recorded = (p for p in reversed(result.phonetics) if p.audio_url)
        spoken = (p for p in result.phonetics if p.speak_text or result.word)
        audio = next(recorded, None) or next(spoken, None)
        if audio is None:
            return
        req = self.controller.current_request
        text = audio.speak_text or result.word or (req.text if req else "")
        if text:
            self._played_for = qid
            self.speaker.speak(text, audio.lang, audio.audio_url)

    def _on_failed(self, qid: int, sid: str, message: str) -> None:
        if qid == self.controller.current_id and sid in self.cards:
            req = self.controller.current_request
            if req is not None:
                self.cards[sid].target_lang = req.target    # for reading a partial answer aloud
            cls = service_class(sid)
            self.cards[sid].set_error(message, configurable=cls is not None and bool(cls.config_fields))
            self._deferred_services.discard(sid)
            self._failed_services.add(sid)
            self._maybe_auto_copy(qid)

    def retry_service(self, sid: str) -> None:
        """Re-run a single service for the current query (not all of them)."""
        card = self.cards.get(sid)
        if card is not None and self.controller.run_service(sid, force=True):
            self._deferred_services.discard(sid)
            self._failed_services.discard(sid)
            self._finished_copy.pop(sid, None)
            card.set_loading()

    def _on_card_toggled(self, sid: str, collapsed: bool) -> None:
        s = self.store.settings
        items = set(s.collapsed_services)
        card = self.cards.get(sid)
        if collapsed:
            items.add(sid)
            if s.skip_collapsed_services and self.controller.cancel_service(sid):
                self._deferred_services.add(sid)
                if card is not None:
                    card.set_pending()
                self._maybe_auto_copy(self.controller.current_id)
        else:
            items.discard(sid)
        s.collapsed_services = sorted(items)
        self.store.save()
        # A service skipped while collapsed is queried when it is expanded.
        if not collapsed and card is not None and card.is_pending():
            if self.controller.run_service(sid):
                self._deferred_services.discard(sid)
                card.set_loading()

    # ------------------------------------------------------- shortcut actions
    def clear_input(self) -> None:
        self.input.clear()
        self.input.setFocus()

    def copy_query(self) -> None:
        text = self.input.toPlainText().strip()
        if text:
            QGuiApplication.clipboard().setText(text)
            flash_done(self.copy_input_btn, self.palette_)

    def first_result_card(self) -> ResultCard | None:
        incomplete = None     # used only when no service gave a complete answer
        for sid in self._service_order:
            card = self.cards.get(sid)
            if card is not None and card.result is not None and card.result.copy_text():
                if not card.result.incomplete:
                    return card
                incomplete = incomplete or card
        return incomplete

    def copy_first_result(self) -> None:
        card = self.first_result_card()
        if card is not None:
            card._copy()

    def toggle_pin(self) -> None:
        self.pin_btn.toggle()

    def show_history(self) -> None:
        self.open_history.emit()

    def show_settings(self) -> None:
        self.open_settings.emit()

    def toggle_favorite(self) -> None:
        """Star / unstar the query on screen (kept in the history even when it is cleared)."""
        req = self._last_request
        if self.recorder is None or req is None or self.input.toPlainText().strip() != req.text:
            return
        self._show_favorite(self.recorder.toggle_favorite(req))

    def refresh_favorite(self) -> None:
        """Re-read the star of the query on screen (it may have been changed in the history window)."""
        req = self._last_request
        self._show_favorite(self.recorder is not None and req is not None and self.recorder.is_favorite(req))

    def _show_favorite(self, favorite: bool) -> None:
        self.favorite = favorite
        set_icon(self.favorite_btn, "star-filled" if favorite else "star",
                 self.palette_.star if favorite else self.palette_.secondary)
        set_tip(self.favorite_btn, tr("取消收藏") if favorite else tr("收藏当前查询"), shortcut_of("toggle_favorite"))

    def increase_font(self) -> None:
        self.font_size_step.emit(1)

    def decrease_font(self) -> None:
        self.font_size_step.emit(-1)

    def search_web(self) -> None:
        text = self.input.toPlainText().strip()
        if text:
            QDesktopServices.openUrl(QUrl("https://www.google.com/search?q=" + quote(text)))

    def speak_input(self) -> None:
        text = self.input.toPlainText().strip()
        if not text:
            return
        req = self._last_request
        lang = req.detected if req and req.text == text else self.controller.make_request(text).detected
        self.speaker.speak(text, lang)
