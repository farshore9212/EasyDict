"""Thin ctypes bindings for the Win32 APIs used by Easydict.

Importing this module on non-Windows platforms is safe; ``IS_WINDOWS`` is
False and the API objects are ``None``.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes as wt  # wintypes is importable on every platform
from typing import Any

IS_WINDOWS = sys.platform == "win32"

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
HANDLE = ctypes.c_void_p

# --- constants -------------------------------------------------------------
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
WM_USER = 0x0400
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207
WM_MOUSEWHEEL = 0x020A
PM_NOREMOVE = 0x0000

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001

VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
VK_LWIN, VK_RWIN = 0x5B, 0x5C
VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU = 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5
VK_C = 0x43
VK_DUMMY = 0xFF  # unassigned; used to stop a lone Alt release from opening menus

# Raw Input: mouse buttons are reported asynchronously (posted messages), so a busy
# Python process never delays the system cursor -- unlike a WH_MOUSE_LL hook, whose
# callback Windows waits for on every mouse event.
WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIM_TYPEMOUSE = 0
RIDEV_REMOVE = 0x00000001
RIDEV_INPUTSINK = 0x00000100
HID_USAGE_PAGE_GENERIC, HID_USAGE_GENERIC_MOUSE = 0x01, 0x02
HWND_MESSAGE = -3
RI_MOUSE_LEFT_BUTTON_DOWN, RI_MOUSE_LEFT_BUTTON_UP = 0x0001, 0x0002
RI_MOUSE_RIGHT_BUTTON_DOWN, RI_MOUSE_MIDDLE_BUTTON_DOWN = 0x0004, 0x0010

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
# Clipboard formats whose handles are NOT HGLOBAL memory and must be skipped
GDI_CLIPBOARD_FORMATS = {2, 3, 9, 14, 0x0080, 0x0081, 0x0082, 0x0083, 0x008E}  # BITMAP, METAFILEPICT, PALETTE, ENHMETAFILE, OWNERDISPLAY, DSP*

IDC_IBEAM = 32513
CURSOR_SHOWING = 0x00000001

HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWCP_ROUND = 2
_HRESULT = ctypes.c_long


# --- structures --------------------------------------------------------------
# Fixed-width types keep the layout identical to Windows on every platform
# (on LP64 Linux c_long is 8 bytes), so the struct size can be unit tested.
_WORD, _DWORD, _LONG = ctypes.c_uint16, ctypes.c_uint32, ctypes.c_int32


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", _WORD), ("wScan", _WORD), ("dwFlags", _DWORD),
                ("time", _DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", _LONG), ("dy", _LONG), ("mouseData", _DWORD), ("dwFlags", _DWORD),
                ("time", _DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", _DWORD), ("wParamL", _WORD), ("wParamH", _WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", _DWORD), ("u", _INPUTUNION)]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", _WORD), ("usUsage", _WORD), ("dwFlags", _DWORD), ("hwndTarget", HANDLE)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", _DWORD), ("dwSize", _DWORD), ("hDevice", HANDLE), ("wParam", ULONG_PTR)]


class RAWMOUSE(ctypes.Structure):
    # ulButtons is a union with (usButtonFlags, usButtonData); spelled out flat
    _fields_ = [("usFlags", _WORD), ("_pad", _WORD), ("usButtonFlags", _WORD), ("usButtonData", _WORD),
                ("ulRawButtons", _DWORD), ("lLastX", _LONG), ("lLastY", _LONG), ("ulExtraInformation", _DWORD)]


class RAWINPUT(ctypes.Structure):
    # the union's other members (RAWKEYBOARD, RAWHID) are not read; RAWMOUSE is the largest
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


class MARGINS(ctypes.Structure):
    _fields_ = [("cxLeftWidth", ctypes.c_int), ("cxRightWidth", ctypes.c_int),
                ("cyTopHeight", ctypes.c_int), ("cyBottomHeight", ctypes.c_int)]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", _DWORD),
        ("Data2", _WORD),
        ("Data3", _WORD),
        ("Data4", ctypes.c_uint8 * 8),
    ]

    @classmethod
    def from_str(cls, text: str) -> GUID:
        hex_str = text.strip().strip("{}").replace("-", "")
        if len(hex_str) != 32:
            raise ValueError(f"invalid GUID: {text!r}")
        raw = bytes.fromhex(hex_str)
        return cls(
            int.from_bytes(raw[0:4], "big"),
            int.from_bytes(raw[4:6], "big"),
            int.from_bytes(raw[6:8], "big"),
            (ctypes.c_uint8 * 8)(*raw[8:16]),
        )


def raw_button_events(button_flags: int) -> list[int]:
    """The WM_* button messages a RAWMOUSE ``usButtonFlags`` value stands for, in the
    order they happened when one packet carries several (presses before the release)."""
    table = ((RI_MOUSE_LEFT_BUTTON_DOWN, WM_LBUTTONDOWN), (RI_MOUSE_RIGHT_BUTTON_DOWN, WM_RBUTTONDOWN),
             (RI_MOUSE_MIDDLE_BUTTON_DOWN, WM_MBUTTONDOWN), (RI_MOUSE_LEFT_BUTTON_UP, WM_LBUTTONUP))
    return [msg for flag, msg in table if button_flags & flag]


class POINT(ctypes.Structure):
    _fields_ = [("x", _LONG), ("y", _LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", _LONG), ("top", _LONG), ("right", _LONG), ("bottom", _LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", _DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", _DWORD)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", _DWORD), ("flags", _DWORD), ("hCursor", HANDLE), ("ptScreenPos", POINT)]


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MONITOR_DEFAULTTONEAREST = 2
_DESKTOP_SHELL_CLASSES = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"})


# Win32 DLL handles; None on other platforms (callers check IS_WINDOWS first).
user32: Any = None
kernel32: Any = None
dwmapi: Any = None
ole32: Any = None
oleaut32: Any = None

# Spelled out (not IS_WINDOWS) so type checkers skip this block on other platforms.
if sys.platform == "win32":  # pragma: no cover - exercised on Windows CI only
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:  # pragma: no cover - dwmapi exists on every supported Windows
        dwmapi = None
    try:
        ole32 = ctypes.WinDLL("ole32")
        oleaut32 = ctypes.WinDLL("oleaut32")
    except OSError:  # pragma: no cover - standard system DLLs
        ole32 = None
        oleaut32 = None

    def _sig(fn: Any, restype: Any, *argtypes: Any) -> None:
        fn.restype = restype
        fn.argtypes = list(argtypes)

    _sig(user32.RegisterHotKey, wt.BOOL, wt.HWND, ctypes.c_int, wt.UINT, wt.UINT)
    _sig(user32.UnregisterHotKey, wt.BOOL, wt.HWND, ctypes.c_int)
    _sig(user32.GetMessageW, wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
    _sig(user32.PeekMessageW, wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT)
    _sig(user32.TranslateMessage, wt.BOOL, ctypes.POINTER(wt.MSG))
    _sig(user32.DispatchMessageW, LRESULT, ctypes.POINTER(wt.MSG))
    _sig(user32.PostThreadMessageW, wt.BOOL, wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
    _sig(user32.SendInput, wt.UINT, wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    _sig(user32.GetAsyncKeyState, wt.SHORT, ctypes.c_int)
    _sig(user32.RegisterRawInputDevices, wt.BOOL, ctypes.POINTER(RAWINPUTDEVICE), wt.UINT, wt.UINT)
    _sig(user32.GetRegisteredRawInputDevices, wt.UINT, ctypes.POINTER(RAWINPUTDEVICE),
         ctypes.POINTER(wt.UINT), wt.UINT)
    _sig(user32.GetRawInputData, wt.UINT, HANDLE, wt.UINT, ctypes.c_void_p, ctypes.POINTER(wt.UINT), wt.UINT)
    _sig(user32.CreateWindowExW, wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
         ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
    _sig(user32.DestroyWindow, wt.BOOL, wt.HWND)
    _sig(user32.GetForegroundWindow, wt.HWND)
    _sig(user32.GetWindowRect, wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
    _sig(user32.GetWindowThreadProcessId, wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))
    _sig(user32.GetDoubleClickTime, wt.UINT)
    _sig(user32.GetCursorInfo, wt.BOOL, ctypes.POINTER(CURSORINFO))
    _sig(user32.LoadCursorW, HANDLE, wt.HINSTANCE, ctypes.c_void_p)
    _sig(user32.OpenClipboard, wt.BOOL, wt.HWND)
    _sig(user32.CloseClipboard, wt.BOOL)
    _sig(user32.EmptyClipboard, wt.BOOL)
    _sig(user32.EnumClipboardFormats, wt.UINT, wt.UINT)
    _sig(user32.GetClipboardData, HANDLE, wt.UINT)
    _sig(user32.SetClipboardData, HANDLE, wt.UINT, HANDLE)
    _sig(user32.IsClipboardFormatAvailable, wt.BOOL, wt.UINT)
    _sig(user32.GetClipboardSequenceNumber, wt.DWORD)
    _sig(user32.RegisterClipboardFormatW, wt.UINT, wt.LPCWSTR)
    _sig(user32.GetClipboardFormatNameW, ctypes.c_int, wt.UINT, wt.LPWSTR, ctypes.c_int)
    _sig(user32.SetForegroundWindow, wt.BOOL, wt.HWND)
    _sig(user32.GetWindowLongPtrW, ctypes.c_ssize_t, wt.HWND, ctypes.c_int)
    _sig(user32.SetWindowLongPtrW, ctypes.c_ssize_t, wt.HWND, ctypes.c_int, ctypes.c_ssize_t)
    _sig(user32.AttachThreadInput, wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
    _sig(user32.WindowFromPoint, wt.HWND, wt.POINT)
    _sig(user32.GetClientRect, wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
    _sig(user32.ClientToScreen, wt.BOOL, wt.HWND, ctypes.POINTER(wt.POINT))
    _sig(user32.GetAncestor, wt.HWND, wt.HWND, wt.UINT)
    _sig(user32.GetClassNameW, ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
    _sig(user32.MonitorFromWindow, HANDLE, wt.HWND, wt.DWORD)
    _sig(user32.GetMonitorInfoW, wt.BOOL, HANDLE, ctypes.POINTER(MONITORINFO))
    _sig(user32.BringWindowToTop, wt.BOOL, wt.HWND)
    _sig(user32.ShowWindow, wt.BOOL, wt.HWND, ctypes.c_int)
    _sig(user32.SetWindowPos, wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
         ctypes.c_int, ctypes.c_int, wt.UINT)
    _sig(kernel32.GetCurrentThreadId, wt.DWORD)
    _sig(kernel32.GetModuleHandleW, wt.HMODULE, wt.LPCWSTR)
    _sig(kernel32.OpenProcess, HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
    _sig(kernel32.CloseHandle, wt.BOOL, HANDLE)
    _sig(kernel32.QueryFullProcessImageNameW, wt.BOOL, HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))
    _sig(kernel32.GlobalAlloc, HANDLE, wt.UINT, ctypes.c_size_t)
    _sig(kernel32.GlobalFree, HANDLE, HANDLE)
    _sig(kernel32.GlobalLock, ctypes.c_void_p, HANDLE)
    _sig(kernel32.GlobalUnlock, wt.BOOL, HANDLE)
    _sig(kernel32.GlobalSize, ctypes.c_size_t, HANDLE)
    _sig(kernel32.GetShortPathNameW, wt.DWORD, wt.LPCWSTR, wt.LPWSTR, wt.DWORD)
    if dwmapi is not None:
        _sig(dwmapi.DwmSetWindowAttribute, _HRESULT, wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD)
        _sig(dwmapi.DwmExtendFrameIntoClientArea, _HRESULT, wt.HWND, ctypes.POINTER(MARGINS))
        _sig(dwmapi.DwmGetWindowAttribute, _HRESULT, wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD)
    if ole32 is not None and oleaut32 is not None:
        _sig(ole32.CoInitializeEx, _HRESULT, ctypes.c_void_p, wt.DWORD)
        _sig(ole32.CoUninitialize, None)
        _sig(ole32.CoCreateInstance, _HRESULT, ctypes.POINTER(GUID), ctypes.c_void_p, wt.DWORD,
             ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
        _sig(oleaut32.SysStringLen, wt.UINT, ctypes.c_void_p)
        _sig(oleaut32.SysFreeString, None, ctypes.c_void_p)


def last_error() -> int:
    """GetLastError() of the last ctypes call made with use_last_error=True."""
    if sys.platform == "win32":
        return ctypes.get_last_error()
    return 0


def register_raw_mouse(hwnd: int) -> bool:
    """Deliver the mouse's raw input (buttons, also while in the background) to ``hwnd``.
    One target per device class and process: a later registration replaces this one."""
    dev = RAWINPUTDEVICE(HID_USAGE_PAGE_GENERIC, HID_USAGE_GENERIC_MOUSE, RIDEV_INPUTSINK, hwnd)
    return bool(user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(RAWINPUTDEVICE)))


def raw_mouse_target() -> int:
    """The window this process's mouse raw input goes to (0: none registered)."""
    elem_size = ctypes.sizeof(RAWINPUTDEVICE)
    count = wt.UINT(8)
    devs = (RAWINPUTDEVICE * 8)()
    n = user32.GetRegisteredRawInputDevices(devs, ctypes.byref(count), elem_size)
    if n == 0xFFFFFFFF and count.value > 0:
        devs = (RAWINPUTDEVICE * count.value)()
        n = user32.GetRegisteredRawInputDevices(devs, ctypes.byref(count), elem_size)
    for dev in devs[:n if n != 0xFFFFFFFF else 0]:
        if (dev.usUsagePage, dev.usUsage) == (HID_USAGE_PAGE_GENERIC, HID_USAGE_GENERIC_MOUSE):
            return int(dev.hwndTarget or 0)
    return 0


def unregister_raw_mouse() -> bool:
    dev = RAWINPUTDEVICE(HID_USAGE_PAGE_GENERIC, HID_USAGE_GENERIC_MOUSE, RIDEV_REMOVE, None)
    return bool(user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(RAWINPUTDEVICE)))


def read_raw_mouse(lparam: int) -> int | None:
    """``usButtonFlags`` of the WM_INPUT message's mouse packet (None: not a mouse packet)."""
    raw = RAWINPUT()
    size = wt.UINT(ctypes.sizeof(raw))
    got = user32.GetRawInputData(lparam, RID_INPUT, ctypes.byref(raw), ctypes.byref(size),
                                 ctypes.sizeof(RAWINPUTHEADER))
    if got in (0, 0xFFFFFFFF) or raw.header.dwType != RIM_TYPEMOUSE:
        return None
    return int(raw.mouse.usButtonFlags)


def root_window_at(x: int, y: int) -> tuple[int, tuple[int, int, int, int], int]:
    """(hwnd, rect, pid) of the top-level window under a screen point."""
    if not IS_WINDOWS:
        return 0, (0, 0, 0, 0), 0
    hwnd = user32.WindowFromPoint(wt.POINT(x, y))
    if hwnd:
        hwnd = user32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT
    return int(hwnd or 0), window_rect(hwnd), window_pid(hwnd)


def in_client_area(hwnd: int, x: int, y: int) -> bool:
    """False for title bars, borders and the menu bar (non-client area).

    Uses no window messages (no cross-process sends from the mouse thread).
    """
    if not IS_WINDOWS or not hwnd:
        return True
    rect = wt.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return True
    tl = wt.POINT(rect.left, rect.top)
    br = wt.POINT(rect.right, rect.bottom)
    if not (user32.ClientToScreen(hwnd, ctypes.byref(tl))
            and user32.ClientToScreen(hwnd, ctypes.byref(br))):
        return True
    return min(tl.x, br.x) <= x < max(tl.x, br.x) and min(tl.y, br.y) <= y < max(tl.y, br.y)


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wt.RECT()
    if IS_WINDOWS and hwnd:
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def window_pid(hwnd: int) -> int:
    pid = wt.DWORD()
    if IS_WINDOWS and hwnd:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def window_class_name(hwnd: int) -> str:
    """Win32 class name of ``hwnd`` (empty string off Windows or on error)."""
    if not IS_WINDOWS or not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    n = user32.GetClassNameW(hwnd, buf, len(buf))
    return buf.value if n > 0 else ""


def process_name(pid: int) -> str:
    """Lowercase executable basename for ``pid`` (e.g. ``'windowsterminal.exe'``), or ``''``."""
    if not IS_WINDOWS or not pid or kernel32 is None:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wt.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        path = buf.value
        return path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
    finally:
        kernel32.CloseHandle(handle)


def is_fullscreen_rect(win_rect: tuple[int, int, int, int], mon_rect: tuple[int, int, int, int],
                       work_rect: tuple[int, int, int, int] | None = None,
                       has_caption: bool = False) -> bool:
    """True when ``win_rect`` covers the full monitor (games, fullscreen video) rather than a maximized app."""
    wl, wt_, wr, wb = win_rect
    ml, mt, mr, mb = mon_rect
    if mr <= ml or mb <= mt:
        return False
    if not (wl <= ml and wt_ <= mt and wr >= mr and wb >= mb):
        return False
    # With a visible taskbar (work_rect != mon_rect), maximized windows stop at work_rect;
    # with an auto-hidden taskbar (work_rect == mon_rect), require no WS_CAPTION title bar.
    if work_rect is not None and work_rect == mon_rect and has_caption:
        return False
    return True


def is_fullscreen_window(hwnd: int) -> bool:
    """True for a non-desktop window covering its entire monitor (games, fullscreen video)."""
    if not IS_WINDOWS or not hwnd:
        return False
    if window_class_name(hwnd) in _DESKTOP_SHELL_CLASSES:
        return False
    mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not mon:
        return False
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
        return False
    rc = info.rcMonitor
    wk = info.rcWork
    GWL_STYLE = -16
    WS_CAPTION = 0x00C00000
    style = int(user32.GetWindowLongPtrW(hwnd, GWL_STYLE))
    return is_fullscreen_rect(
        window_rect(hwnd),
        (rc.left, rc.top, rc.right, rc.bottom),
        (wk.left, wk.top, wk.right, wk.bottom),
        has_caption=(style & WS_CAPTION) == WS_CAPTION,
    )


_IBEAM = None


def cursor_is_ibeam() -> bool:
    """True if the current system cursor is the text I-beam."""
    global _IBEAM
    if not IS_WINDOWS:
        return False
    if _IBEAM is None:
        _IBEAM = user32.LoadCursorW(None, ctypes.c_void_p(IDC_IBEAM))
    info = CURSORINFO()
    info.cbSize = ctypes.sizeof(CURSORINFO)
    if not user32.GetCursorInfo(ctypes.byref(info)):
        return False
    return bool(info.hCursor) and info.hCursor == _IBEAM


# ---------------------------------------------------------------- DWM frame ----
def supports_native_corners() -> bool:
    """Windows 11 (build 22000+) can round and shadow a frameless window itself."""
    if sys.platform != "win32":
        return False
    return sys.getwindowsversion().build >= 22000


def _dwm_set(hwnd: int, attribute: int, value: int) -> bool:
    data = ctypes.c_int(value)
    hr = dwmapi.DwmSetWindowAttribute(wt.HWND(hwnd), wt.DWORD(attribute), ctypes.byref(data),
                                      wt.DWORD(ctypes.sizeof(data)))
    return bool(hr == 0)


def apply_native_frame(hwnd: int, border_rgb: tuple[int, int, int] | None = None) -> bool:
    """Ask DWM for rounded corners, a shadow and a themed 1px border.

    Returns False when unsupported (Windows 10, no DWM) so the caller can keep
    its own painted rounded frame.
    """
    if not supports_native_corners() or dwmapi is None or not hwnd:
        return False
    if not _dwm_set(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND):
        return False
    margins = MARGINS(1, 1, 1, 1)  # a 1px extended frame gives frameless windows the DWM shadow
    dwmapi.DwmExtendFrameIntoClientArea(wt.HWND(hwnd), ctypes.byref(margins))
    if border_rgb is not None:
        r, g, b = border_rgb
        _dwm_set(hwnd, DWMWA_BORDER_COLOR, r | (g << 8) | (b << 16))  # COLORREF is 0x00BBGGRR
    return True


def corner_preference(hwnd: int) -> int | None:
    """Read back DWMWA_WINDOW_CORNER_PREFERENCE (for tests/selftest)."""
    if sys.platform != "win32" or dwmapi is None or not hwnd:
        return None
    value = ctypes.c_int(-1)
    hr = dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), wt.DWORD(DWMWA_WINDOW_CORNER_PREFERENCE),
                                      ctypes.byref(value), wt.DWORD(ctypes.sizeof(value)))
    return value.value if hr == 0 else None


def make_no_activate(hwnd: int) -> None:
    """Add WS_EX_NOACTIVATE so clicking the window never steals focus."""
    if not IS_WINDOWS or not hwnd:
        return
    GWL_EXSTYLE = -20
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)


def set_topmost(hwnd: int, topmost: bool) -> None:
    """Toggle HWND_TOPMOST without moving, resizing, hiding or activating the window."""
    if not IS_WINDOWS or not hwnd:
        return
    insert_after = wt.HWND(HWND_TOPMOST if topmost else HWND_NOTOPMOST)
    user32.SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def force_foreground(hwnd: int) -> None:
    """Bring our window to the foreground even when another app owns it.

    Windows normally only lets the process that received the last input
    take the foreground; attaching to the foreground thread's input queue
    is the usual, well-known workaround.
    """
    if not IS_WINDOWS or not hwnd:
        return
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(fg_tid, cur_tid, False)
