"""Get the text currently selected in the foreground application.

Strategy:
1. Try Windows UI Automation (``IUIAutomation::GetFocusedElement`` ->
   ``IUIAutomationTextPattern::GetSelection``) first. When supported by the
   focused control (Notepad, browsers, Electron, Office, Qt, WPF, Win32 Edit),
   this reads the selection directly without touching the clipboard or sending
   synthetic keystrokes.
2. Fall back to backing up the clipboard, simulating ``Ctrl+C``, waiting for
   the clipboard sequence number to change, polling until Unicode text is ready,
   and restoring the original clipboard contents.

All functions are blocking: call them from a worker thread.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from typing import Any

from . import win32

log = logging.getLogger(__name__)
_uia_state = threading.local()

_MODIFIER_KEYS = (win32.VK_LSHIFT, win32.VK_RSHIFT, win32.VK_LCONTROL, win32.VK_RCONTROL,
                  win32.VK_LMENU, win32.VK_RMENU, win32.VK_LWIN, win32.VK_RWIN)
_EXTENDED_KEYS = frozenset((win32.VK_RCONTROL, win32.VK_RMENU, win32.VK_LWIN, win32.VK_RWIN))
# OLE / virtual-file formats: handles may carry dead process pointers, IStream/IStorage objects,
# or trigger slow network/cloud downloads when queried via GetClipboardData.
_UNSAFE_CLIPBOARD_FORMATS = frozenset({
    "DataObject", "Ole Private Data", "FileContents", "FileGroupDescriptor", "FileGroupDescriptorW",
})

# Windows UI Automation COM constants (UIAutomationClient.h).
# Prefer CUIAutomation8 (Win8+ control proxies: exposes TextPattern on Win32 Edit/RichEdit);
# CUIAutomation uses Win7-compatible proxy behavior where classic Edit lacks TextPattern.
_CLSID_CUIAUTOMATION8 = win32.GUID.from_str("{E22AD333-B25F-460C-83D0-0581107395C9}")
_CLSID_CUIAUTOMATION = win32.GUID.from_str("{FF48DBA4-60EF-4201-AA87-54103EEF594E}")
_IID_IUIAUTOMATION = win32.GUID.from_str("{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}")
_IID_IUIAUTOMATION_TEXT_PATTERN = win32.GUID.from_str("{32EBA289-3583-42C9-9C59-3B6D9A1E9B6A}")
_UIA_TEXT_PATTERN_ID = 10014
_UIA_TEXT_PATTERN2_ID = 10024
_CLSCTX_INPROC_SERVER = 0x1
_COINIT_MULTITHREADED = 0x0
_RPC_E_CHANGED_MODE = 0x80010106
_UIA_MAX_TEXT = 65536
_UIA_MAX_RANGES = 32
_UIA_MAX_ANCESTORS = 4

_VT_RELEASE = 2
_VT_UIA_GET_FOCUSED = 8
_VT_UIA_GET_WALKER = 14
_VT_WALKER_GET_PARENT = 3
_VT_ELEM_GET_PATTERN_AS = 14
_VT_ELEM_CLASS_NAME = 30
_VT_ELEM_IS_PASSWORD = 35
_VT_TEXT_GET_SELECTION = 5
_VT_ARRAY_GET_LENGTH = 3
_VT_ARRAY_GET_ELEMENT = 4
_VT_RANGE_GET_TEXT = 12

# Define COM call prototypes at module import time on the GUI thread so worker
# threads trigger zero first-time imports.
_COM_RELEASE: Any = None
_UIA_GET_FOCUSED: Any = None
_UIA_GET_WALKER: Any = None
_UIA_WALKER_GET_PARENT: Any = None
_UIA_GET_PATTERN_AS: Any = None
_UIA_GET_CLASS_NAME: Any = None
_UIA_GET_IS_PASSWORD: Any = None
_UIA_GET_SELECTION: Any = None
_UIA_ARRAY_GET_LENGTH: Any = None
_UIA_ARRAY_GET_ELEMENT: Any = None
_UIA_RANGE_GET_TEXT: Any = None

if sys.platform == "win32":  # pragma: no cover - Windows only
    _COM_RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _UIA_GET_FOCUSED = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    )
    _UIA_GET_WALKER = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    )
    _UIA_WALKER_GET_PARENT = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    )
    _UIA_GET_PATTERN_AS = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(win32.GUID),
        ctypes.POINTER(ctypes.c_void_p),
    )
    _UIA_GET_CLASS_NAME = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    )
    _UIA_GET_IS_PASSWORD = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
    )
    _UIA_GET_SELECTION = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    )
    _UIA_ARRAY_GET_LENGTH = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
    )
    _UIA_ARRAY_GET_ELEMENT = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p),
    )
    _UIA_RANGE_GET_TEXT = ctypes.WINFUNCTYPE(
        win32._HRESULT, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p),
    )


def _vtable_call(proto: Any, obj: int, slot: int, *args: Any) -> Any:  # pragma: no cover - Windows only
    vtable = ctypes.c_void_p.from_address(obj).value
    if not vtable:
        raise OSError("null COM vtable")
    fn_addr = ctypes.c_void_p.from_address(vtable + slot * ctypes.sizeof(ctypes.c_void_p)).value
    if not fn_addr:
        raise OSError(f"null COM vtable slot {slot}")
    return proto(fn_addr)(obj, *args)


def _com_release(ptr: ctypes.c_void_p) -> None:  # pragma: no cover - Windows only
    if ptr.value:
        try:
            _vtable_call(_COM_RELEASE, ptr.value, _VT_RELEASE)
        except Exception:
            pass
        ptr.value = None


def _take_bstr(bstr: ctypes.c_void_p) -> str:  # pragma: no cover - Windows only
    if not bstr.value or win32.oleaut32 is None:
        return ""
    try:
        nchars = int(win32.oleaut32.SysStringLen(bstr))
        return ctypes.wstring_at(bstr.value, nchars) if nchars > 0 else ""
    finally:
        win32.oleaut32.SysFreeString(bstr)
        bstr.value = None


def _note(trace: list[str] | None, text: str, hr: int | None = None, ok: object = None) -> None:
    """Record a step for the diagnostics (``--selftest``, e2e) if they asked for it."""
    if trace is not None:
        trace.append(text if hr is None else f"{text}=0x{hr & 0xFFFFFFFF:08x}/{bool(ok)}")


def _uia_read_text_pattern(elem_ptr: int, trace: list[str] | None = None) -> tuple[str, bool]:  # pragma: no cover - Windows only
    """Return ``(selected_text, pattern_supported)`` for ``elem_ptr``."""
    pattern = ctypes.c_void_p()
    ranges = ctypes.c_void_p()
    try:
        for pat_id in (_UIA_TEXT_PATTERN_ID, _UIA_TEXT_PATTERN2_ID):
            hr = int(_vtable_call(
                _UIA_GET_PATTERN_AS, elem_ptr, _VT_ELEM_GET_PATTERN_AS,
                pat_id, ctypes.byref(_IID_IUIAUTOMATION_TEXT_PATTERN), ctypes.byref(pattern),
            ))
            _note(trace, f"pat{pat_id}", hr, pattern.value)
            if hr >= 0 and pattern.value:
                break
            _com_release(pattern)
        if not pattern.value:
            return "", False
        hr = int(_vtable_call(_UIA_GET_SELECTION, pattern.value, _VT_TEXT_GET_SELECTION, ctypes.byref(ranges)))
        _note(trace, "sel", hr, ranges.value)
        if hr < 0 or not ranges.value:
            return "", True
        length = ctypes.c_int(0)
        hr = int(_vtable_call(_UIA_ARRAY_GET_LENGTH, ranges.value, _VT_ARRAY_GET_LENGTH, ctypes.byref(length)))
        _note(trace, f"len=0x{hr & 0xFFFFFFFF:08x}/{length.value}")
        if hr < 0 or length.value <= 0:
            return "", True
        parts: list[str] = []
        for idx in range(min(length.value, _UIA_MAX_RANGES)):
            rng = ctypes.c_void_p()
            try:
                hr = int(_vtable_call(
                    _UIA_ARRAY_GET_ELEMENT, ranges.value, _VT_ARRAY_GET_ELEMENT, idx, ctypes.byref(rng),
                ))
                if hr < 0 or not rng.value:
                    continue
                bstr = ctypes.c_void_p()
                hr = int(_vtable_call(
                    _UIA_RANGE_GET_TEXT, rng.value, _VT_RANGE_GET_TEXT, _UIA_MAX_TEXT, ctypes.byref(bstr),
                ))
                _note(trace, f"txt[{idx}]", hr, bstr.value)
                if hr >= 0 and bstr.value:
                    text = _take_bstr(bstr)
                    if text:
                        parts.append(text)
            finally:
                _com_release(rng)
        merged = "\n".join(parts)
        return merged.replace("\r\n", "\n").replace("\r", "\n").strip("\0").strip(), True
    finally:
        _com_release(ranges)
        _com_release(pattern)


def _uia_create(uia: ctypes.c_void_p, trace: list[str] | None) -> bool:
    for tag, clsid in (("create8", _CLSID_CUIAUTOMATION8), ("create", _CLSID_CUIAUTOMATION)):
        hr = int(win32.ole32.CoCreateInstance(
            ctypes.byref(clsid), None, _CLSCTX_INPROC_SERVER,
            ctypes.byref(_IID_IUIAUTOMATION), ctypes.byref(uia),
        ))
        _note(trace, tag, hr, uia.value)
        if hr >= 0 and uia.value:
            return True
        _com_release(uia)
    return False


def _uia_class_name(elem_ptr: int) -> str:
    bstr = ctypes.c_void_p()
    hr = int(_vtable_call(_UIA_GET_CLASS_NAME, elem_ptr, _VT_ELEM_CLASS_NAME, ctypes.byref(bstr)))
    return _take_bstr(bstr) if hr >= 0 else ""


def _uia_is_password(elem_ptr: int) -> bool:
    is_pw = ctypes.c_int(0)
    hr = int(_vtable_call(_UIA_GET_IS_PASSWORD, elem_ptr, _VT_ELEM_IS_PASSWORD, ctypes.byref(is_pw)))
    return hr >= 0 and bool(is_pw.value)


def _uia_to_parent(uia_ptr: int, walker: ctypes.c_void_p, cur: ctypes.c_void_p) -> bool:
    """Replace the element in ``cur`` by its parent; creates ``walker`` at the first call."""
    if not walker.value:
        hr = int(_vtable_call(_UIA_GET_WALKER, uia_ptr, _VT_UIA_GET_WALKER, ctypes.byref(walker)))
        if hr < 0 or not walker.value:
            return False
    parent = ctypes.c_void_p()
    hr = int(_vtable_call(
        _UIA_WALKER_GET_PARENT, walker.value, _VT_WALKER_GET_PARENT, cur.value, ctypes.byref(parent),
    ))
    _com_release(cur)
    cur.value = parent.value        # takes over the reference
    return hr >= 0 and bool(cur.value)


def _uia_search(uia_ptr: int, walker: ctypes.c_void_p, cur: ctypes.c_void_p, trace: list[str] | None) -> str:
    """The selection of the element in ``cur`` or of its nearest ancestor that has one."""
    saw_text_pattern = False
    for level in range(_UIA_MAX_ANCESTORS + 1):
        elem = cur.value or 0
        if trace is not None:
            trace.append(f"lvl{level}:cls={_uia_class_name(elem)!r}")
        if _uia_is_password(elem):
            _uia_state.password_blocked = True
            _note(trace, "password=1")
            return ""
        text, supported = _uia_read_text_pattern(elem, trace)
        saw_text_pattern = saw_text_pattern or supported
        if text:
            return text
        if level == _UIA_MAX_ANCESTORS or not _uia_to_parent(uia_ptr, walker, cur):
            break
    _uia_state.text_pattern_empty = saw_text_pattern
    return ""


def _uia_extract(trace: list[str] | None = None) -> str:
    _uia_state.password_blocked = False
    _uia_state.text_pattern_empty = False
    if not win32.IS_WINDOWS or win32.ole32 is None or win32.oleaut32 is None:
        return ""
    hr = int(win32.ole32.CoInitializeEx(None, _COINIT_MULTITHREADED))
    need_uninit = hr in (0, 1)
    _note(trace, f"coinit=0x{hr & 0xFFFFFFFF:08x}")
    if not need_uninit and (hr & 0xFFFFFFFF) != _RPC_E_CHANGED_MODE:
        return ""

    uia, walker, cur = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if not _uia_create(uia, trace) or not uia.value:
            return ""
        hr = int(_vtable_call(_UIA_GET_FOCUSED, uia.value, _VT_UIA_GET_FOCUSED, ctypes.byref(cur)))
        _note(trace, "focus", hr, cur.value)
        if hr < 0 or not cur.value:
            return ""
        return _uia_search(uia.value, walker, cur, trace)
    except Exception as e:
        _note(trace, f"exc={e!r}")
        log.debug("UI Automation selection capture failed", exc_info=True)
        return ""
    finally:
        _com_release(cur)
        _com_release(walker)
        _com_release(uia)
        if need_uninit:
            win32.ole32.CoUninitialize()


def get_selected_text_uia() -> str:
    """Read selected text from the focused control via Windows UI Automation.

    Returns ``""`` when unsupported, nothing is selected, or the focused control
    is a password field. Never touches the clipboard or sends keystrokes.
    """
    return _uia_extract()


# Windows terminals where synthetic Ctrl+C with an empty selection sends SIGINT.
TERMINAL_WINDOW_CLASSES = frozenset({
    "CASCADIA_HOSTING_WINDOW_CLASS",  # Windows Terminal
    "ConsoleWindowClass",             # conhost / cmd / PowerShell
    "mintty",                         # Git Bash / MSYS2 / Cygwin
    "Alacritty",
    "org.wezfurlong.wezterm",
    "WezTerm",
    "PuTTY",
    "VirtualConsoleClass",            # ConEmu / Cmder
})
TERMINAL_PROCESS_NAMES = frozenset({
    "windowsterminal.exe", "openconsole.exe", "cmd.exe", "powershell.exe", "pwsh.exe",
    "mintty.exe", "alacritty.exe", "wezterm-gui.exe", "putty.exe", "conemu.exe", "conemu64.exe",
})


def is_terminal_window(hwnd: int | None = None, *, class_name: str | None = None, proc_name: str | None = None) -> bool:
    """True when the target/foreground window is a terminal emulator."""
    if class_name is None and proc_name is None:
        if not win32.IS_WINDOWS:
            return False
        if hwnd is None:
            hwnd = int(win32.user32.GetForegroundWindow() or 0)
        if not hwnd:
            return False
        class_name = win32.window_class_name(hwnd)
        proc_name = win32.process_name(win32.window_pid(hwnd))
    if class_name and class_name in TERMINAL_WINDOW_CLASSES:
        return True
    return bool(proc_name and proc_name.lower() in TERMINAL_PROCESS_NAMES)


def is_app_ignored(proc_name: str, ignored_apps: list[str]) -> bool:
    """Case-insensitive executable match (accepts ``foo.exe`` or ``foo``)."""
    proc = proc_name.strip().lower()
    if not proc or not ignored_apps:
        return False
    stem = proc[:-4] if proc.endswith(".exe") else proc
    for item in ignored_apps:
        pat = item.strip().lower()
        if not pat:
            continue
        pat_stem = pat[:-4] if pat.endswith(".exe") else pat
        if proc == pat or stem == pat_stem:
            return True
    return False


# ---------------------------------------------------------------- keyboard ----
def _key_input(vk: int, up: bool) -> win32.INPUT:
    inp = win32.INPUT()
    inp.type = win32.INPUT_KEYBOARD
    inp.ki.wVk = vk
    flags = win32.KEYEVENTF_KEYUP if up else 0
    if vk in _EXTENDED_KEYS:
        flags |= win32.KEYEVENTF_EXTENDEDKEY
    inp.ki.dwFlags = flags
    return inp


def send_keys(events: list[tuple[int, bool]]) -> int:
    if not win32.IS_WINDOWS:
        return 0
    arr = (win32.INPUT * len(events))(*[_key_input(vk, up) for vk, up in events])
    return int(win32.user32.SendInput(len(events), arr, ctypes.sizeof(win32.INPUT)))


def held_modifiers() -> list[int]:
    if not win32.IS_WINDOWS:
        return []
    return [vk for vk in _MODIFIER_KEYS if win32.user32.GetAsyncKeyState(vk) & 0x8000]


def wait_modifiers_released(timeout: float = 1.0) -> None:
    """Wait until the user lets go of the hotkey modifiers; release them
    synthetically if they are still held after ``timeout``."""
    if not held_modifiers():
        return
    deadline = time.monotonic() + timeout
    # A dummy key press stops a lone Alt/Win release from activating menus.
    send_keys([(win32.VK_DUMMY, False), (win32.VK_DUMMY, True)])
    while time.monotonic() < deadline:
        if not held_modifiers():
            return
        time.sleep(0.01)
    held = held_modifiers()
    if held:
        send_keys([(vk, True) for vk in held])


def send_copy() -> None:
    send_keys([(win32.VK_CONTROL, False), (win32.VK_C, False), (win32.VK_C, True), (win32.VK_CONTROL, True)])


# --------------------------------------------------------------- clipboard ----
class _Clipboard:
    def __enter__(self) -> _Clipboard:
        for _ in range(20):
            if win32.user32.OpenClipboard(None):
                return self
            time.sleep(0.015)
        raise OSError("OpenClipboard failed")

    def __exit__(self, *exc: object) -> None:
        win32.user32.CloseClipboard()


def sequence_number() -> int:
    return int(win32.user32.GetClipboardSequenceNumber()) if win32.IS_WINDOWS else 0


def _skip_clipboard_format(fmt: int, name: str = "") -> bool:
    """True for formats that are not plain HGLOBAL data or are unsafe to copy/restore."""
    if fmt in win32.GDI_CLIPBOARD_FORMATS:
        return True
    # CF_PRIVATEFIRST..CF_PRIVATELAST (0x0200..0x02FF) and CF_GDIOBJFIRST..CF_GDIOBJLAST (0x0300..0x03FF)
    if 0x0200 <= fmt <= 0x03FF:
        return True
    return name in _UNSAFE_CLIPBOARD_FORMATS


def _clipboard_format_name(fmt: int) -> str:
    if not win32.IS_WINDOWS or fmt < 0xC000:
        return ""
    buf = ctypes.create_unicode_buffer(128)
    n = win32.user32.GetClipboardFormatNameW(fmt, buf, len(buf))
    return buf.value if n else ""


def _read_global(handle: Any) -> bytes | None:
    k32 = win32.kernel32
    size = k32.GlobalSize(handle)
    if not size:
        return None
    ptr = k32.GlobalLock(handle)
    if not ptr:
        return None
    try:
        return ctypes.string_at(ptr, size)
    finally:
        k32.GlobalUnlock(handle)


def backup_clipboard(max_bytes: int = 64 * 1024 * 1024) -> list[tuple[int, bytes]] | None:
    """Copy every memory-based clipboard format (text, HTML, DIB images, file lists...).

    Returns None when a faithful backup is impossible (clipboard locked by another
    program, or contents too large); callers must then NOT restore, because
    restoring a partial/empty backup would destroy the user's data.
    """
    if not win32.IS_WINDOWS:
        return []
    items: list[tuple[int, bytes]] = []
    total = 0
    try:
        with _Clipboard():
            fmt = 0
            while True:
                fmt = win32.user32.EnumClipboardFormats(fmt)
                if not fmt:
                    break
                if _skip_clipboard_format(fmt, _clipboard_format_name(fmt)):
                    continue
                handle = win32.user32.GetClipboardData(fmt)
                if not handle:
                    continue
                data = _read_global(handle)
                if data is None:
                    continue
                total += len(data)
                if total > max_bytes:
                    log.info("clipboard too large to back up; it will not be restored")
                    return None
                items.append((fmt, data))
    except OSError:
        log.warning("could not back up clipboard; it will not be restored")
        return None
    return items


_history_formats: list[int] = []


def _no_history_formats() -> list[int]:
    """Formats asking Win+V history / clipboard managers to ignore our restore
    (the original content is already recorded there)."""
    if not _history_formats and win32.IS_WINDOWS:
        for name in ("CanIncludeInClipboardHistory", "ExcludeClipboardContentFromMonitorProcessing"):
            fmt = win32.user32.RegisterClipboardFormatW(name)
            if fmt:
                _history_formats.append(fmt)
    return _history_formats


def _prepare_restore_items(
    items: list[tuple[int, bytes]],
    no_history_formats: list[int],
    exclude_from_history: bool,
) -> list[tuple[int, bytes]]:
    """Strip any existing history-opt-in formats (e.g. CanIncludeInClipboardHistory=1 set by
    Edge/Terminal) and replace them with 0 so restoring does not create a Win+V duplicate."""
    if exclude_from_history and items and no_history_formats:
        skip = set(no_history_formats)
        zero = (0).to_bytes(4, "little")
        return [(fmt, data) for fmt, data in items if fmt not in skip] + [(fmt, zero) for fmt in no_history_formats]
    return list(items)


def restore_clipboard(items: list[tuple[int, bytes]], exclude_from_history: bool = False) -> None:
    if not win32.IS_WINDOWS:
        return
    k32 = win32.kernel32
    items = _prepare_restore_items(items, _no_history_formats(), exclude_from_history)
    try:
        with _Clipboard():
            win32.user32.EmptyClipboard()
            for fmt, data in items:
                flags = win32.GMEM_MOVEABLE | (0x0040 if not data else 0)  # GMEM_ZEROINIT for empty blobs
                handle = k32.GlobalAlloc(flags, max(len(data), 1))
                if not handle:
                    continue
                ptr = k32.GlobalLock(handle)
                if not ptr:
                    k32.GlobalFree(handle)
                    continue
                if data:
                    ctypes.memmove(ptr, data, len(data))
                k32.GlobalUnlock(handle)
                if not win32.user32.SetClipboardData(fmt, handle):
                    k32.GlobalFree(handle)  # ownership not transferred
    except OSError:
        log.warning("could not restore clipboard")


def get_clipboard_text() -> str:
    if not win32.IS_WINDOWS:
        return ""
    try:
        with _Clipboard():
            if not win32.user32.IsClipboardFormatAvailable(win32.CF_UNICODETEXT):
                return ""
            handle = win32.user32.GetClipboardData(win32.CF_UNICODETEXT)
            if not handle:
                return ""
            size = win32.kernel32.GlobalSize(handle)
            nchars = size // ctypes.sizeof(ctypes.c_wchar)
            if nchars <= 0:
                return ""
            ptr = win32.kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr, nchars).split("\0", 1)[0]
            finally:
                win32.kernel32.GlobalUnlock(handle)
    except OSError:
        return ""


def set_clipboard_text(text: str) -> None:
    if not win32.IS_WINDOWS:
        return
    data = (text + "\0").encode("utf-16-le")
    restore_clipboard([(win32.CF_UNICODETEXT, data)])


# -------------------------------------------------------------------- main ----
def get_selected_text(restore: bool = True, timeout: float = 0.5, use_uia: bool = True) -> str:
    """Return the selected text of the foreground window ('' if none)."""
    if not win32.IS_WINDOWS:
        return ""
    if use_uia:
        _uia_state.password_blocked = False
        _uia_state.text_pattern_empty = False
        uia_text = get_selected_text_uia()
        if uia_text:
            return uia_text
        if getattr(_uia_state, "password_blocked", False):
            return ""
        # In terminals, synthetic Ctrl+C with no selection sends SIGINT and kills running jobs.
        if getattr(_uia_state, "text_pattern_empty", False) and is_terminal_window():
            return ""
    wait_modifiers_released()
    backup = backup_clipboard() if restore else None
    before = sequence_number()
    send_copy()
    deadline = time.monotonic() + timeout
    changed = False
    while time.monotonic() < deadline:
        if sequence_number() != before:
            changed = True
            break
        time.sleep(0.01)
    if not changed:
        return ""
    # Some apps bump the sequence number on EmptyClipboard() or render CF_UNICODETEXT
    # lazily; poll briefly instead of relying on a single read after a fixed delay.
    text = ""
    read_deadline = time.monotonic() + 0.15
    while True:
        text = get_clipboard_text()
        if text or time.monotonic() >= read_deadline:
            break
        time.sleep(0.015)
    if backup is not None:
        restore_clipboard(backup, exclude_from_history=True)
    return text.strip("\0").strip()
