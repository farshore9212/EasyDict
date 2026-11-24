"""Get the text currently selected in the foreground application.

Strategy (same idea as PopClip / Easydict on macOS when Accessibility is
unavailable): back up the clipboard, simulate ``Ctrl+C``, wait for the
clipboard sequence number to change, read the text, then restore the
original clipboard contents.

All functions are blocking: call them from a worker thread.
"""

from __future__ import annotations

import ctypes
import logging
import time

from . import win32

log = logging.getLogger(__name__)

_MODIFIER_KEYS = (win32.VK_LSHIFT, win32.VK_RSHIFT, win32.VK_LCONTROL, win32.VK_RCONTROL,
                  win32.VK_LMENU, win32.VK_RMENU, win32.VK_LWIN, win32.VK_RWIN)
_EXTENDED_KEYS = frozenset((win32.VK_RCONTROL, win32.VK_RMENU, win32.VK_LWIN, win32.VK_RWIN))
# OLE / virtual-file formats: handles may carry dead process pointers, IStream/IStorage objects,
# or trigger slow network/cloud downloads when queried via GetClipboardData.
_UNSAFE_CLIPBOARD_FORMATS = frozenset({
    "DataObject", "Ole Private Data", "FileContents", "FileGroupDescriptor", "FileGroupDescriptorW",
})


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
    return win32.user32.SendInput(len(events), arr, ctypes.sizeof(win32.INPUT))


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
    def __enter__(self):
        for _ in range(20):
            if win32.user32.OpenClipboard(None):
                return self
            time.sleep(0.015)
        raise OSError("OpenClipboard failed")

    def __exit__(self, *exc):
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


def _read_global(handle) -> bytes | None:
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
                handle = k32.GlobalAlloc(win32.GMEM_MOVEABLE, max(len(data), 1))
                if not handle:
                    continue
                ptr = k32.GlobalLock(handle)
                if not ptr:
                    k32.GlobalFree(handle)
                    continue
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
def get_selected_text(restore: bool = True, timeout: float = 0.5) -> str:
    """Return the selected text of the foreground window ('' if none)."""
    if not win32.IS_WINDOWS:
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
    time.sleep(0.03)  # let the source app finish writing all formats
    text = get_clipboard_text()
    if backup is not None:
        restore_clipboard(backup, exclude_from_history=True)
    return text.strip("\0").strip()
