"""The main query window (input box, language bar, result cards)."""

from __future__ import annotations

import logging
import time
from urllib.parse import quote

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QKeyEvent,
    QKeySequence,
    QShortcut,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QSizeGrip,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config import ConfigStore
from ..history import HistoryRecorder
from ..i18n import N_, tr
from ..languages import AUTO, LANGUAGE_CODES, display_name
from ..query import QueryController
from ..services import QueryRequest, QueryResult, service_class, service_name
from .empty_state import EmptyState
from .result_card import ResultCard
from .theme import Palette
from .tts import Speaker
from .widgets import flash_done, set_icon, set_tip, tool_button

log = logging.getLogger(__name__)

#: In-app shortcuts (active while the query window has focus), mirroring the
#: macOS app with Cmd -> Ctrl. Ctrl+Y is redo in the input box, so "hide" is Ctrl+W.
#: (key sequences, description, QueryWindow method)
IN_APP_SHORTCUTS: list[tuple[tuple[str, ...], str, str]] = [
    (("Ctrl+K",), N_("清空输入"), "clear_input"),
    (("Ctrl+Shift+K",), N_("清空输入和结果"), "clear"),
    (("Ctrl+Shift+C",), N_("复制查询文字"), "copy_query"),
    (("Ctrl+Shift+J",), N_("复制第一个结果"), "copy_first_result"),
    (("Ctrl+I",), N_("聚焦输入框"), "focus_input"),
    (("Ctrl+S",), N_("朗读查询文字"), "speak_input"),
    (("Ctrl+R",), N_("重新查询"), "requery"),
    (("Ctrl+T",), N_("交换源语言和目标语言"), "swap_languages"),
    (("Ctrl+P",), N_("固定 / 取消固定窗口"), "toggle_pin"),
    (("Ctrl+D",), N_("收藏 / 取消收藏当前查询"), "toggle_favorite"),
    (("Ctrl+H",), N_("打开查询历史"), "show_history"),
    (("Ctrl+,",), N_("打开设置"), "show_settings"),
    (("Ctrl+W",), N_("隐藏窗口（也可按 Esc）"), "hide"),
    (("Ctrl+=", "Ctrl++"), N_("增大字号"), "increase_font"),
    (("Ctrl+-",), N_("减小字号"), "decrease_font"),
    (("Ctrl+Return", "Ctrl+Enter"), N_("用 Google 搜索输入内容"), "search_web"),
]


def shortcut_of(method: str) -> str:
    """The first key sequence of a window action, for tooltips."""
    return next((keys[0] for keys, _desc, name in IN_APP_SHORTCUTS if name == method), "")


class InputEdit(QPlainTextEdit):
    submitted = Signal()
    escaped = Signal()

    MIN_LINES, MAX_LINES = 2, 8

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("InputEdit")
        self.setPlaceholderText(tr("输入文字，Enter 翻译，Shift+Enter 换行"))
        self.setAccessibleName(tr("要翻译的文字"))
        self.setTabChangesFocus(True)       # Tab reaches the buttons instead of typing a tab
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self._fit()

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        no_newline = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & no_newline):
            self.submitted.emit()
            return
        if e.key() == Qt.Key.Key_Escape:
            self.escaped.emit()
            return
        super().keyPressEvent(e)

    def changeEvent(self, e: QEvent) -> None:  # noqa: N802
        super().changeEvent(e)
        if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()  # line height changed (stylesheet font, Ctrl+= / Ctrl+-)

    def _fit(self, *_):
        line = self.fontMetrics().lineSpacing()
        doc_lines = max(1, int(self.document().size().height()))
        lines = min(max(doc_lines, self.MIN_LINES), self.MAX_LINES)
        margins = self.contentsMargins()
        self.setFixedHeight(int(lines * line + self.document().documentMargin() * 2 + margins.top() + margins.bottom() + 2))


class TitleBar(QFrame):
    """Drag area for the frameless window."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setObjectName("TitleBar")
        self._window = window
        self._drag: QPoint | None = None

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and handle.startSystemMove():
                return
            self._drag = e.globalPosition().toPoint() - self._window.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None:
            self._window.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):  # noqa: N802
        self._drag = None


class QueryWindow(QWidget):
    open_settings = Signal()
    open_history = Signal()
    #: "open this service in the settings" (a service id, or "" for the list)
    configure_service = Signal(str)
    request_snip = Signal()
    hidden = Signal()
    #: +1 / -1: the app changes Settings.font_size and re-applies the theme
    font_size_step = Signal(int)

    def __init__(self, store: ConfigStore, controller: QueryController, speaker: Speaker,
                 palette: Palette) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("QueryWindow")
        self.setWindowTitle("Easydict")
        # Windows 11 draws rounded corners + shadow for us (decided before the native
        # window exists, because translucency cannot be toggled afterwards).
        from ..platform.win32 import supports_native_corners
        self.native_frame = supports_native_corners()
        if not self.native_frame:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.store, self.controller, self.speaker, self.palette_ = store, controller, speaker, palette
        self.cards: dict[str, ResultCard] = {}
        self._own_tools: list[QToolButton] = []
        self._service_order: list[str] = []
        self._deferred_services: set[str] = set()
        self._finished_copy: dict[str, str] = {}
        self._failed_services: set[str] = set()
        self.pinned = False
        self._suppress_auto_hide_count = 0
        self.deactivated_at = 0.0
        self.no_auto_hide_until = 0.0  # e.g. the 2nd click of a tray double-click
        self.auto_hidden_at = 0.0      # when focus loss / an outside click last hid the window
        self._last_request: QueryRequest | None = None
        self.recorder: HistoryRecorder | None = None   # set by the app
        self.favorite = False          # the query on screen is starred
        self._copied_for: int = 0
        self._played_for: int = 0
        s = store.settings
        self.resize(s.window_width, s.window_height)
        # Auto height: the window grows with the results up to this cap, which the
        # user sets by dragging the size grip (programmatic resizes don't count).
        self._height_cap = s.window_height
        self._auto_resizing = False
        self._fit_pending = False
        self._grip_held = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.root = QFrame()
        self.root.setObjectName("QueryRoot")
        self.root.setProperty("nativeFrame", self.native_frame)
        outer.addWidget(self.root)
        lay = QVBoxLayout(self.root)
        lay.setContentsMargins(10, 4, 10, 6)
        lay.setSpacing(8)

        # --- title bar
        self.title_bar = TitleBar(self)
        tl = QHBoxLayout(self.title_bar)
        tl.setContentsMargins(2, 2, 0, 0)
        tl.setSpacing(2)
        title = QLabel("Easydict")
        title.setObjectName("Title")
        tl.addWidget(title)
        tl.addStretch(1)
        self.pin_btn = self._tool("pin", tr("固定窗口（不自动隐藏）"), "toggle_pin")
        self.pin_btn.setCheckable(True)
        self.pin_btn.toggled.connect(self.set_pinned)
        self.history_btn = self._tool("history", tr("查询历史"), "show_history")
        self.history_btn.clicked.connect(self.open_history)
        self.settings_btn = self._tool("settings", tr("设置"), "show_settings")
        self.settings_btn.clicked.connect(self.open_settings)
        self.close_btn = self._tool("close", tr("隐藏"), "")
        set_tip(self.close_btn, tr("隐藏"), "Esc")
        self.close_btn.clicked.connect(self.hide)
        for b in (self.pin_btn, self.history_btn, self.settings_btn, self.close_btn):
            tl.addWidget(b)
        lay.addWidget(self.title_bar)

        # --- input card
        input_card = QFrame()
        input_card.setObjectName("InputCard")
        il = QVBoxLayout(input_card)
        il.setContentsMargins(6, 6, 6, 4)
        il.setSpacing(2)
        self.input = InputEdit()
        self.input.submitted.connect(self.submit)
        self.input.escaped.connect(self.hide)
        il.addWidget(self.input)
        irow = QHBoxLayout()
        irow.setSpacing(2)
        self.detected_label = QLabel("")
        self.detected_label.setObjectName("Secondary")
        irow.addWidget(self.detected_label)
        irow.addStretch(1)
        self.speak_input_btn = self._tool("speaker", tr("朗读输入"), "speak_input", 16)
        self.speak_input_btn.clicked.connect(self._speak_input)
        self.copy_input_btn = self._tool("copy", tr("复制输入"), "copy_query", 16)
        self.copy_input_btn.clicked.connect(self.copy_query)
        self.favorite_btn = self._tool("star", tr("收藏当前查询"), "toggle_favorite", 16)
        self.favorite_btn.clicked.connect(self.toggle_favorite)
        self.ocr_btn = self._tool("camera", tr("截图翻译"), "", 16)
        self.ocr_btn.clicked.connect(self.request_snip)
        self.clear_btn = self._tool("clear", tr("清空"), "clear", 16)
        self.clear_btn.clicked.connect(self.clear)
        for b in (self.speak_input_btn, self.copy_input_btn, self.favorite_btn, self.ocr_btn, self.clear_btn):
            irow.addWidget(b)
        il.addLayout(irow)
        lay.addWidget(input_card)

        # --- language bar
        lrow = QHBoxLayout()
        lrow.setSpacing(6)
        self.source_combo = self._lang_combo(display_name(AUTO), tr("源语言"))
        self.target_combo = self._lang_combo(tr("自动选择"), tr("目标语言"))
        self.target_combo.setToolTip(tr("“自动选择”按设置里的第一、第二语言决定译成哪种语言"))
        self.swap_btn = self._tool("swap", tr("交换语言"), "swap_languages")
        self.swap_btn.clicked.connect(self.swap_languages)
        lrow.addWidget(self.source_combo, 1)
        lrow.addWidget(self.swap_btn)
        lrow.addWidget(self.target_combo, 1)
        self._language_override: tuple[str, str, str] | None = None     # text, source, target to go back to
        self.source_combo.activated.connect(lambda _: self._on_language_chosen())
        self.target_combo.activated.connect(lambda _: self._on_language_chosen())
        lay.addLayout(lrow)

        # --- results
        self.results_scroll = QScrollArea()
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        self.results_layout = QVBoxLayout(holder)
        self.results_layout.setContentsMargins(0, 0, 2, 0)
        self.results_layout.setSpacing(8)
        self.empty_state = EmptyState(s.hotkeys)
        self.empty_state.open_services.connect(lambda: self.configure_service.emit(""))
        self.results_layout.addWidget(self.empty_state)
        self.results_layout.addStretch(1)
        self.results_scroll.setWidget(holder)
        lay.addWidget(self.results_scroll, 1)

        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 0, 0)
        grip_row.addStretch(1)
        self.size_grip = QSizeGrip(self.root)
        self.size_grip.installEventFilter(self)
        grip_row.addWidget(self.size_grip, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        lay.addLayout(grip_row)

        # Card updates, collapses and input growth all post LayoutRequest events.
        holder.installEventFilter(self)
        self.root.installEventFilter(self)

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

    @property
    def suppress_auto_hide(self) -> bool:
        return self._suppress_auto_hide_count > 0

    @suppress_auto_hide.setter
    def suppress_auto_hide(self, value: bool) -> None:
        if value:
            self._suppress_auto_hide_count += 1
        else:
            self._suppress_auto_hide_count = max(0, self._suppress_auto_hide_count - 1)

    # ------------------------------------------------------------- helpers
    def _tool(self, name: str, tip: str, method: str, size: int = 18) -> QToolButton:
        b = tool_button(name, tip, self.palette_, size, shortcut_of(method))
        self._own_tools.append(b)
        return b

    def _lang_combo(self, auto_label: str, accessible_name: str) -> QComboBox:
        c = QComboBox()
        c.setAccessibleName(accessible_name)
        c.addItem(auto_label, AUTO)
        for code in LANGUAGE_CODES:
            c.addItem(display_name(code), code)
        c.setMaxVisibleItems(16)
        return c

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

    def apply_native_frame(self) -> bool:
        """Apply DWM corners/shadow/border color; needs the native window handle."""
        if not self.native_frame:
            return False
        from ..platform.win32 import apply_native_frame
        c = QColor(self.palette_.border)
        ok = apply_native_frame(int(self.winId()), (c.red(), c.green(), c.blue()))
        if not ok:
            log.info("native window frame unavailable; using the painted frame")
        return ok

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        self.apply_native_frame()

    def apply_palette(self, palette: Palette) -> None:
        self.palette_ = palette
        if self.isVisible():
            self.apply_native_frame()  # border color follows the theme
        for b in self._own_tools:
            set_icon(b, b.property("edIconName"), palette.secondary)
        for card in self.cards.values():
            card.set_palette(palette)
        self._show_favorite(self.favorite)

    @property
    def source(self) -> str:
        return self.source_combo.currentData()

    @property
    def target(self) -> str:
        return self.target_combo.currentData()

    # --------------------------------------------------------- show / hide
    def show_at(self, pos: QPoint | None = None) -> None:
        if pos is None:
            if not self.isVisible():
                screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
                if screen is not None:
                    area = screen.availableGeometry()
                    pos = QPoint(area.center().x() - self.width() // 2, area.top() + area.height() // 6)
                else:
                    pos = self.pos()
            else:
                pos = self.pos()
        self.move(self._clamp(pos))
        self.show()
        self.schedule_fit()
        self.raise_()
        self.activateWindow()
        try:
            from ..platform.win32 import force_foreground
            force_foreground(int(self.winId()))
        except Exception:
            log.debug("force_foreground failed", exc_info=True)

    def show_inactive(self) -> None:
        """Show the window where it was, without taking the focus from the program in use."""
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        try:
            self.show()
        finally:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.schedule_fit()

    def show_near_cursor(self) -> None:
        cur = QCursor.pos()
        screen = QGuiApplication.screenAt(cur) or QGuiApplication.primaryScreen()
        x, y = cur.x() + 12, cur.y() + 16
        if screen is not None:
            area = screen.availableGeometry()
            if x + self.width() > area.right():
                x = cur.x() - self.width() - 12
            if y + self.height() > area.bottom():
                y = cur.y() - self.height() - 12
            x = max(min(x, area.right() - self.width()), area.left())
            y = max(min(y, area.bottom() - self.height()), area.top())
        self.show_at(QPoint(x, y))

    def _clamp(self, pos: QPoint) -> QPoint:
        center = QPoint(pos.x() + self.width() // 2, pos.y() + self.height() // 2)
        screen = (
            QGuiApplication.screenAt(center)
            or QGuiApplication.screenAt(pos)
            or QGuiApplication.screenAt(QCursor.pos())
            or QGuiApplication.primaryScreen()
        )
        if screen is None:
            return pos
        area: QRect = screen.availableGeometry()
        # max() last: if the window is larger than the work area, keep its top-left (and
        # so the title bar, the only drag handle) on screen
        x = max(min(pos.x(), area.right() - self.width()), area.left())
        y = max(min(pos.y(), area.bottom() - self.height()), area.top())
        return QPoint(x, y)

    def focus_input(self, select_all: bool = True) -> None:
        self.input.setFocus()
        if select_all:
            self.input.selectAll()

    def set_pinned(self, pinned: bool) -> None:
        self.pinned = pinned
        if self.pin_btn.isChecked() != pinned:
            self.pin_btn.setChecked(pinned)

    def maybe_auto_hide(self) -> None:
        s = self.store.settings
        if (self.isVisible() and not self.pinned and s.hide_on_deactivate and not self.suppress_auto_hide
                and time.monotonic() >= self.no_auto_hide_until):
            self.hide()
            self.auto_hidden_at = time.monotonic()

    def changeEvent(self, e: QEvent) -> None:  # noqa: N802
        if e.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self.deactivated_at = time.monotonic()
            # delay: a combo-box popup or our own dialogs may be taking focus
            QTimer.singleShot(150, self, self._check_deactivated)
        super().changeEvent(e)

    def _check_deactivated(self) -> None:
        if not self.isActiveWindow() and QApplication.activeWindow() is None:
            self.maybe_auto_hide()

    # ------------------------------------------------------------ auto height
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.LayoutRequest:
            self.schedule_fit()
        elif obj is self.size_grip and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            self._grip_held = event.type() == QEvent.Type.MouseButtonPress
        return super().eventFilter(obj, event)

    def schedule_fit(self) -> None:
        if self.store.settings.window_auto_height and not self._fit_pending:
            self._fit_pending = True
            QTimer.singleShot(0, self, self._fit_height)

    def desired_height(self) -> int:
        """Window height that shows all results without scrolling (uncapped)."""
        holder = self.results_scroll.widget()
        lay = holder.layout() if holder is not None else None
        if lay is None:
            return self.height()
        width = self.results_scroll.viewport().width()
        content = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        chrome = self.height() - self.results_scroll.viewport().height()
        return chrome + content + 2

    def height_limit(self) -> int:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return max(200, self._height_cap)
        return max(200, min(self._height_cap, screen.availableGeometry().height() - 40))

    def _fit_height(self) -> None:
        self._fit_pending = False
        if not self.store.settings.window_auto_height or not self.isVisible():
            return
        target = max(self.minimumSizeHint().height(), min(self.desired_height(), self.height_limit()))
        if abs(target - self.height()) > 1:
            self._resize_programmatically(self.width(), target)

    def refresh_height(self) -> None:
        """Apply a changed window_auto_height setting."""
        if self.store.settings.window_auto_height:
            self.schedule_fit()
        else:
            self._resize_programmatically(self.width(), self._height_cap)

    def _resize_programmatically(self, width: int, height: int) -> None:
        self._auto_resizing = True
        try:
            self.resize(width, height)
            if self.isVisible():
                self.move(self._clamp(self.pos()))  # keep the grown window on screen
        finally:
            self._auto_resizing = False

    def resizeEvent(self, e) -> None:  # noqa: N802
        # Only a user drag that changes the *height* sets the cap: widening a window that
        # auto-height has shrunk must not turn the shrunk height into the new maximum.
        # A size-grip drag also posts a LayoutRequest (_fit_pending) before the resize,
        # so while the grip is held the resize is the user's regardless.
        if (self.isVisible() and not self._auto_resizing and (self._grip_held or not self._fit_pending)
                and e.oldSize().isValid() and e.size().height() != e.oldSize().height()):
            self._height_cap = self.height()
        super().resizeEvent(e)

    def save_size(self) -> None:
        s = self.store.settings
        height = self._height_cap if s.window_auto_height else self.height()
        if (self.width(), height) != (s.window_width, s.window_height):
            s.window_width, s.window_height = self.width(), height
            self._height_cap = height
            self.store.save()

    def hideEvent(self, e) -> None:  # noqa: N802
        self._grip_held = False
        self.save_size()
        self.speaker.stop()
        self.hidden.emit()
        super().hideEvent(e)

    def closeEvent(self, e) -> None:  # noqa: N802
        e.ignore()
        self.hide()

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(e)

    # --------------------------------------------------------------- query
    def clear(self) -> None:
        self.controller.cancel()
        self.input.clear()
        self.detected_label.setText("")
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
        if self._language_override is not None and self._language_override[0] != text:
            self.end_language_override()
        self.controller.query(text, self.source, self.target)

    def override_target(self, text: str, target: str) -> None:
        """Select a history entry's target language for ``text`` only; the next text gets the
        user's own choice back (it used to stay, and translated everything into e.g. Japanese)."""
        if self.target_combo.findData(target) < 0:
            return
        self._language_override = (text.strip(), self.source, self.target)
        self._select_languages(AUTO, target)

    def end_language_override(self) -> None:
        override, self._language_override = self._language_override, None
        if override is not None:
            self._select_languages(override[1], override[2])

    def _select_languages(self, source: str, target: str) -> None:
        for combo, code in ((self.source_combo, source), (self.target_combo, target)):
            index = combo.findData(code)
            if index >= 0:
                combo.setCurrentIndex(index)

    def _on_language_chosen(self) -> None:
        self._language_override = None      # the user's own choice now
        self.requery()

    def requery(self) -> None:
        text = self.input.toPlainText().strip()
        if text:
            self.controller.query(text, self.source, self.target, bypass_cache=True)

    def swap_languages(self) -> None:
        req = self._last_request
        src = self.source if self.source != AUTO else (req.detected if req else AUTO)
        tgt = self.target if self.target != AUTO else (req.target if req else AUTO)
        if src == AUTO or tgt == AUTO:
            return
        src_idx = self.source_combo.findData(tgt)
        tgt_idx = self.target_combo.findData(src)
        if src_idx < 0 or tgt_idx < 0:
            return
        self.source_combo.setCurrentIndex(src_idx)
        self.target_combo.setCurrentIndex(tgt_idx)
        self._on_language_chosen()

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
        s = self.store.settings
        if not self.isVisible():  # hidden mid-query (Esc): no clipboard change or sound behind the user's back
            return
        self._maybe_auto_copy(qid)
        if s.auto_play_word_audio and self._played_for != qid and result.phonetics:
            audio = next((p for p in reversed(result.phonetics) if p.audio_url), None)
            if audio is None:
                audio = next((p for p in result.phonetics if p.speak_text or result.word), None)
            if audio is not None:
                speak_text = audio.speak_text or result.word or (req.text if req else "")
                if speak_text:
                    self._played_for = qid
                    self.speaker.speak(speak_text, audio.lang, audio.audio_url)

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

    def speak_input(self) -> None:
        self._speak_input()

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
                 self.palette_.accent if favorite else self.palette_.secondary)
        set_tip(self.favorite_btn, tr("取消收藏") if favorite else tr("收藏当前查询"), shortcut_of("toggle_favorite"))

    def increase_font(self) -> None:
        self.font_size_step.emit(1)

    def decrease_font(self) -> None:
        self.font_size_step.emit(-1)

    def search_web(self) -> None:
        text = self.input.toPlainText().strip()
        if text:
            QDesktopServices.openUrl(QUrl("https://www.google.com/search?q=" + quote(text)))

    def _speak_input(self) -> None:
        text = self.input.toPlainText().strip()
        if not text:
            return
        req = self._last_request
        lang = req.detected if req and req.text == text else self.controller.make_request(text).detected
        self.speaker.speak(text, lang)
