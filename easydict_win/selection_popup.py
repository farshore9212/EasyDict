"""The icon next to text selected with the mouse, and when to show it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtGui import QCursor

from .platform import selection, win32
from .platform.mouse_hook import MouseSelectionWatcher
from .ui.popup_button import PopupButton

if TYPE_CHECKING:
    from .app import EasydictApp


class SelectionPopup(QObject):
    def __init__(self, app: EasydictApp) -> None:
        super().__init__(app)
        self.app, self.store = app, app.store
        self.button = PopupButton(app.palette)
        self.button.triggered.connect(lambda: app.capture.select_translate(from_popup=True))
        # a short delay lets the selection settle; cancellable, see hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self._show)
        self.watcher = MouseSelectionWatcher(self)
        self.watcher.gesture.connect(self.on_gesture)

    def apply_settings(self) -> None:
        if self.store.settings.mouse_select_translate:
            self.watcher.start()
        else:
            self.watcher.stop()
            self.hide()
        self.button.hover_mode = self.store.settings.popup_query_on_hover

    def on_gesture(self, x: int, y: int, ibeam: bool) -> None:
        s = self.store.settings
        if not s.mouse_select_translate or self.app.capture.busy:
            return
        # Drags in file lists, scrollbars, canvases... are not text selections; hovering
        # the icon there would send Ctrl+C (SIGINT in a terminal without selection).
        if s.popup_require_text_cursor and not ibeam:
            return
        window = self.app.window
        if window.isVisible() and window.frameGeometry().contains(QCursor.pos()):
            return
        if not self._suppressed_at(x, y):
            self.timer.start()

    def _suppressed_at(self, x: int, y: int) -> bool:
        hwnd, _rect, pid = win32.root_window_at(x, y)
        if not hwnd:
            return False
        if win32.is_fullscreen_window(hwnd):
            return True
        ignored = self.store.settings.popup_ignored_apps
        return bool(ignored and pid and selection.is_app_ignored(win32.process_name(pid), ignored))

    def _show(self) -> None:        # anything may have happened during the delay
        if (self.store.settings.mouse_select_translate and not self.app.capture.busy
                and not self.app.settings_open):
            self.button.popup()

    def hide(self) -> None:
        self.timer.stop()
        self.button.hide()

    def on_pressed(self, pos: QPoint) -> None:
        self.timer.stop()  # e.g. the second click of a double click
        if self.button.isVisible() and not self.button.contains_global(pos):
            self.hide()
