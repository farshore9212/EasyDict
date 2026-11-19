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

from PySide6.QtCore import QObject, Signal

from . import win32

log = logging.getLogger(__name__)

DRAG_MIN_DISTANCE = 8
CLICK_SLOP = 4


class SelectionGestureDetector:
    """Pure gesture logic, separated from the hook so it can be unit tested."""

    def __init__(self, double_click_ms: int = 500) -> None:
        self.double_click_s = double_click_ms / 1000.0
        self.down_pos: tuple[int, int] | None = None
        self.down_rect: tuple | None = None
        self.down_ibeam = False
        self.last_up_time = 0.0
        self.last_up_pos = (0, 0)
        self.click_count = 0

    def on_down(self, x: int, y: int, fg_rect: tuple, ibeam: bool) -> None:
        self.down_pos = (x, y)
        self.down_rect = fg_rect
        self.down_ibeam = ibeam

    def on_up(self, x: int, y: int, fg_rect: tuple, now: float) -> str | None:
        """Return "drag", "multiclick" or None."""
        if self.down_pos is None:
            return None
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
            if now - self.last_up_time <= self.double_click_s and near:
                self.click_count += 1
            else:
                self.click_count = 1
            if self.click_count >= 2:
                gesture = "multiclick"
        self.last_up_time, self.last_up_pos = now, (x, y)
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
        self._own_pid = os.getpid()

    @property
    def supported(self) -> bool:
        return win32.IS_WINDOWS

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if not self.supported or self.running:
            return
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), name="mouse-hook", daemon=True)
        self._thread.start()
        ready.wait(3)

    def stop(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive() and self._thread_id:
            win32.user32.PostThreadMessageW(self._thread_id, win32.WM_QUIT, 0, 0)
            thread.join(2)
        self._thread = None
        self._thread_id = 0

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
                detector.on_down(x, y, rect, win32.cursor_is_ibeam())
            elif wparam == win32.WM_LBUTTONUP:
                rect = win32.window_rect(state["hwnd"])  # same window: moved/resized => window drag
                g = detector.on_up(x, y, rect, time.monotonic())
                if g and state["pid"] != own_pid and state["client"]:
                    self.gesture.emit(x, y, detector.down_ibeam or win32.cursor_is_ibeam())

        @win32.LowLevelMouseProc
        def proc(n_code, wparam, lparam):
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
        ready.set()
        if not hook:
            log.error("SetWindowsHookEx failed: %s", win32.last_error())
            return
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.UnhookWindowsHookEx(hook)
