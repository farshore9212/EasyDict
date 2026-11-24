"""Low-level mouse hook that recognises "text was probably selected" gestures:
drag-select and double/triple click. Used for the floating query icon."""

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

DRAG_MIN_DISTANCE = 8
CLICK_SLOP = 4
WATCHDOG_INTERVAL_MS = 5000
REINSTALL_MIN_INTERVAL_S = 30.0
REINSTALL_MAX_INTERVAL_S = 600.0


class HookWatchdog:
    """Detects a low-level hook that Windows removed.

    Windows silently drops a ``WH_MOUSE_LL`` hook whose callback was too slow (a busy
    Python process is enough) -- no error, the callbacks just stop. Sampled periodically:
    the cursor moved since the last sample but the hook saw no event at all => dead.
    The cursor can also move without hook events (``SetCursorPos``, over the window of an
    elevated program, where reinstalling does not help), so reinstalling is rate limited
    and backs off until events are seen again.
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
        self.down_rect: tuple | None = None
        self.down_ibeam = False
        self.down_hwnd = 0
        self.last_up_time = 0.0
        self.last_up_pos = (0, 0)
        self.last_up_hwnd = 0
        self.click_count = 0

    def reset_clicks(self) -> None:
        self.click_count = 0
        self.last_up_hwnd = 0

    def on_down(self, x: int, y: int, fg_rect: tuple, ibeam: bool, hwnd: int = 0) -> None:
        self.down_pos = (x, y)
        self.down_rect = fg_rect
        self.down_ibeam = ibeam
        self.down_hwnd = hwnd

    def on_up(self, x: int, y: int, fg_rect: tuple, now: float, hwnd: int = 0) -> str | None:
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
        self._proc = None
        self._hook = None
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
        log.warning("mouse hook stopped receiving events; reinstalling it")
        self._remove()
        self._install()
        self.reinstalls += 1
        return True

    def _run(self, ready: threading.Event) -> None:  # pragma: no cover - Windows only
        user32 = win32.user32
        detector = SelectionGestureDetector(user32.GetDoubleClickTime())
        own_pid = self._own_pid

        state = {"hwnd": 0, "pid": 0, "client": True}

        def handle(wparam: int, x: int, y: int) -> None:
            if wparam in (win32.WM_LBUTTONDOWN, win32.WM_RBUTTONDOWN, win32.WM_MBUTTONDOWN):
                self.pressed.emit(x, y)
            if wparam == win32.WM_LBUTTONDOWN:
                # Track the window under the cursor (not the foreground window: a click
                # into an inactive window changes the foreground between down and up).
                hwnd, rect, pid = win32.root_window_at(x, y)
                state["hwnd"], state["pid"] = hwnd, pid
                # Title bar / border drags are window moves; with "show window contents
                # while dragging" off the window only moves after release, so the rect
                # comparison alone cannot catch them.
                state["client"] = win32.in_client_area(hwnd, x, y)
                detector.on_down(x, y, rect, win32.cursor_is_ibeam(), hwnd=hwnd)
            elif wparam == win32.WM_LBUTTONUP:
                rect = win32.window_rect(state["hwnd"])  # same window: moved/resized => window drag
                g = detector.on_up(x, y, rect, time.monotonic(), hwnd=state["hwnd"])
                if state["pid"] == own_pid or not state["client"]:
                    detector.reset_clicks()
                elif g:
                    self.gesture.emit(x, y, detector.down_ibeam or win32.cursor_is_ibeam())

        events = self._events

        @win32.LowLevelMouseProc
        def proc(n_code, wparam, lparam):
            events[0] += 1  # every event, moves included: proof of life for the watchdog
            if n_code == win32.HC_ACTION and wparam in (win32.WM_LBUTTONDOWN, win32.WM_LBUTTONUP,
                                                        win32.WM_RBUTTONDOWN, win32.WM_MBUTTONDOWN):
                try:
                    info = ctypes.cast(lparam, ctypes.POINTER(win32.MSLLHOOKSTRUCT)).contents
                    handle(int(wparam), info.pt.x, info.pt.y)
                except Exception:  # never break the system mouse
                    log.exception("mouse hook error")
            return user32.CallNextHookEx(None, n_code, wparam, lparam)

        self._proc = proc  # keep alive
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, win32.WM_USER, win32.WM_USER, win32.PM_NOREMOVE)
        self._thread_id = win32.kernel32.GetCurrentThreadId()
        hook = user32.SetWindowsHookExW(win32.WH_MOUSE_LL, proc, win32.kernel32.GetModuleHandleW(None), 0)
        self._hook = hook
        ready.set()
        if not hook:
            log.error("SetWindowsHookEx failed: %s", win32.last_error())
            return
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.UnhookWindowsHookEx(hook)  # fails harmlessly if Windows already removed it
