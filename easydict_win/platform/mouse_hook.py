"""Recognises "text was probably selected" mouse gestures (drag-select and double/triple
click) anywhere on the desktop. Used for the floating query icon.

The mouse buttons are read with Raw Input (``RIDEV_INPUTSINK``), not a ``WH_MOUSE_LL``
hook: Windows waits for a low-level hook's callback on every mouse event, and a Python
callback needs the GIL, so whenever the app was busy (re-polishing every widget after the
settings were saved...) the cursor stuttered and then jumped. Raw input is posted to this
thread's queue instead; being late only delays the gesture, never the cursor."""

from __future__ import annotations

import ctypes
import logging
import math
import os
import threading
import time
from ctypes import wintypes as wt

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QCursor

from . import win32

log = logging.getLogger(__name__)

Rect = tuple[int, int, int, int]      # left, top, right, bottom in physical pixels

DRAG_MIN_DISTANCE = 8
CLICK_SLOP = 4
WATCHDOG_INTERVAL_MS = 5000
REINSTALL_MIN_INTERVAL_S = 30.0
REINSTALL_MAX_INTERVAL_S = 600.0


class HookWatchdog:
    """Detects mouse input that stopped arriving.

    Raw input has one target window per device class and process, so another registration
    in the process (a library, a second watcher) silently takes the mouse away -- no error,
    the messages just stop. (The former ``WH_MOUSE_LL`` hook was dropped by Windows the same
    way when its callback was slow.) Sampled periodically: the cursor moved since the last
    sample but no event arrived at all => dead. The cursor can also move without events
    (``SetCursorPos``), so reinstalling is rate limited and backs off until events are seen
    again.
    """

    def __init__(self, min_interval: float = REINSTALL_MIN_INTERVAL_S,
                 max_interval: float = REINSTALL_MAX_INTERVAL_S) -> None:
        self.min_interval, self.max_interval = min_interval, max_interval
        self.reset()

    def reset(self) -> None:
        self._cursor: tuple[int, int] | None = None
        self._events = 0
        self._last_reinstall = float("-inf")
        self._interval = self.min_interval

    def should_reinstall(self, cursor: tuple[int, int], events: int, now: float, alive: bool = True) -> bool:
        """``alive``: the hook thread is still running."""
        moved = self._cursor is not None and cursor != self._cursor
        silent = events == self._events
        self._cursor, self._events = cursor, events
        if not silent:
            self._interval = self.min_interval          # the hook works (again)
        if (moved and silent or not alive) and now - self._last_reinstall >= self._interval:
            self._last_reinstall = now
            self._interval = min(self._interval * 2, self.max_interval)   # still blind next time: back off
            return True
        return False


class SelectionGestureDetector:
    """Pure gesture logic, separated from the hook so it can be unit tested."""

    def __init__(self, double_click_ms: int = 500) -> None:
        self.double_click_s = double_click_ms / 1000.0
        self.down_pos: tuple[int, int] | None = None
        self.down_rect: Rect | None = None
        self.down_ibeam = False
        self.down_hwnd = 0
        self.last_up_time = 0.0
        self.last_up_pos = (0, 0)
        self.last_up_hwnd = 0
        self.click_count = 0

    def reset_clicks(self) -> None:
        self.click_count = 0
        self.last_up_hwnd = 0

    def on_down(self, x: int, y: int, fg_rect: Rect, ibeam: bool, hwnd: int = 0) -> None:
        self.down_pos = (x, y)
        self.down_rect = fg_rect
        self.down_ibeam = ibeam
        self.down_hwnd = hwnd

    def on_up(self, x: int, y: int, fg_rect: Rect, now: float, hwnd: int = 0) -> str | None:
        """Return "drag", "multiclick" or None."""
        if self.down_pos is None:
            return None
        target_hwnd = hwnd or self.down_hwnd
        dx, dy = x - self.down_pos[0], y - self.down_pos[1]
        dist = math.hypot(dx, dy)
        gesture = None
        if dist >= DRAG_MIN_DISTANCE:
            # A moved/resized foreground window means a window drag, not a text selection.
            if fg_rect == self.down_rect:
                gesture = "drag"
            self.click_count = 0
        else:
            near = math.hypot(x - self.last_up_pos[0], y - self.last_up_pos[1]) <= CLICK_SLOP * 2
            same_window = (target_hwnd == self.last_up_hwnd) if (target_hwnd or self.last_up_hwnd) else True
            if now - self.last_up_time <= self.double_click_s and near and same_window:
                self.click_count += 1
            else:
                self.click_count = 1
            if self.click_count >= 2:
                gesture = "multiclick"
        self.last_up_time, self.last_up_pos, self.last_up_hwnd = now, (x, y), target_hwnd
        self.down_pos = None
        return gesture


class MouseSelectionWatcher(QObject):
    """Signals are emitted from the hook thread (queued to the GUI thread).

    * ``gesture(x, y, ibeam)``: a selection gesture ended at physical screen pos (x, y)
    * ``pressed(x, y)``: any mouse button went down (used to dismiss the popup)
    """

    gesture = Signal(int, int, bool)
    pressed = Signal(int, int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._hwnd = 0
        self._own_pid = os.getpid()
        self._events = [0]            # hook callbacks of any kind, counted on the hook thread
        self.reinstalls = 0
        self._watchdog = HookWatchdog()
        self._timer = QTimer(self)
        self._timer.setInterval(WATCHDOG_INTERVAL_MS)
        self._timer.timeout.connect(self.check_alive)

    @property
    def supported(self) -> bool:
        return win32.IS_WINDOWS

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if not self.supported or self.running:
            return
        self._install()
        self._watchdog.reset()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._remove()

    def _install(self) -> None:
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), name="mouse-hook", daemon=True)
        self._thread.start()
        ready.wait(3)

    def _remove(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive() and self._thread_id:
            win32.user32.PostThreadMessageW(self._thread_id, win32.WM_QUIT, 0, 0)
            thread.join(2)
        self._thread = None
        self._thread_id = 0

    def check_alive(self) -> bool:
        """Reinstall the hook if Windows dropped it (see HookWatchdog) or its thread died.
        Called by a timer on the GUI thread while started; returns True after a reinstall."""
        if not self._timer.isActive():
            return False
        events = self._events[0]      # before the position: an event in between must not look like silence
        pos = QCursor.pos()
        if not self._watchdog.should_reinstall((pos.x(), pos.y()), events, time.monotonic(), self.running):
            return False
        log.warning("mouse input stopped arriving; registering for it again")
        self._remove()
        self._install()
        self.reinstalls += 1
        return True

    def _run(self, ready: threading.Event) -> None:  # pragma: no cover - Windows only
        user32 = win32.user32
        detector = SelectionGestureDetector(user32.GetDoubleClickTime())
        own_pid = self._own_pid

        state = {"hwnd": 0, "pid": 0, "client": True}

        def handle(msg: int, x: int, y: int) -> None:
            if msg in (win32.WM_LBUTTONDOWN, win32.WM_RBUTTONDOWN, win32.WM_MBUTTONDOWN):
                self.pressed.emit(x, y)
            if msg == win32.WM_LBUTTONDOWN:
                # Track the window under the cursor (not the foreground window: a click
                # into an inactive window changes the foreground between down and up).
                hwnd, rect, pid = win32.root_window_at(x, y)
                state["hwnd"], state["pid"] = hwnd, pid
                # Title bar / border drags are window moves; with "show window contents
                # while dragging" off the window only moves after release, so the rect
                # comparison alone cannot catch them.
                state["client"] = win32.in_client_area(hwnd, x, y)
                detector.on_down(x, y, rect, win32.cursor_is_ibeam(), hwnd=hwnd)
            elif msg == win32.WM_LBUTTONUP:
                rect = win32.window_rect(state["hwnd"])  # same window: moved/resized => window drag
                g = detector.on_up(x, y, rect, time.monotonic(), hwnd=state["hwnd"])
                if state["pid"] == own_pid or not state["client"]:
                    detector.reset_clicks()
                elif g:
                    self.gesture.emit(x, y, detector.down_ibeam or win32.cursor_is_ibeam())

        events = self._events
        msg = wt.MSG()
        # A message-only window of a predefined class: its window procedure passes WM_INPUT
        # on to DefWindowProc, which frees the raw input handle.
        hwnd = user32.CreateWindowExW(0, "STATIC", "Easydict mouse", 0, 0, 0, 0, 0,
                                      wt.HWND(win32.HWND_MESSAGE), None, None, None)
        self._thread_id = win32.kernel32.GetCurrentThreadId()
        self._hwnd = int(hwnd or 0)
        ok = bool(hwnd) and win32.register_raw_mouse(hwnd)
        ready.set()
        if not ok:
            log.error("could not register for raw mouse input: %s", win32.last_error())
            if hwnd:
                user32.DestroyWindow(hwnd)
            return
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == win32.WM_INPUT:
                    events[0] += 1  # every packet, moves included: proof of life for the watchdog
                    try:
                        # read before dispatching: DefWindowProc frees the data
                        flags = win32.read_raw_mouse(msg.lParam)
                        # msg.pt: where the cursor was when the input happened, however late we are
                        for m in win32.raw_button_events(flags or 0):
                            handle(m, msg.pt.x, msg.pt.y)
                    except Exception:
                        log.exception("mouse input error")
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if win32.raw_mouse_target() == int(hwnd):  # not a newer watcher's registration
                win32.unregister_raw_mouse()
            user32.DestroyWindow(hwnd)
