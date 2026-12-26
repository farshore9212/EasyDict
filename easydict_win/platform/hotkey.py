"""System-wide hotkeys via ``RegisterHotKey`` on a dedicated message-loop thread."""

from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes as wt

from PySide6.QtCore import QObject, Signal

from ..i18n import tr
from . import win32

log = logging.getLogger(__name__)

_NAMED_KEYS = {
    "SPACE": 0x20, "TAB": 0x09, "BACKTAB": 0x09, "ENTER": 0x0D, "RETURN": 0x0D, "ESC": 0x1B, "ESCAPE": 0x1B,
    "BACKSPACE": 0x08, "INS": 0x2D, "INSERT": 0x2D, "DEL": 0x2E, "DELETE": 0x2E, "HOME": 0x24,
    "END": 0x23, "PGUP": 0x21, "PAGEUP": 0x21, "PGDOWN": 0x22, "PAGEDOWN": 0x22, "LEFT": 0x25,
    "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28, "PRINT": 0x2C, "PRINTSCREEN": 0x2C, "PAUSE": 0x13,
    "`": 0xC0, "~": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC, ";": 0xBA,
    "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
}
_MODIFIERS = {
    "ALT": win32.MOD_ALT, "CTRL": win32.MOD_CONTROL, "CONTROL": win32.MOD_CONTROL,
    "SHIFT": win32.MOD_SHIFT, "WIN": win32.MOD_WIN, "META": win32.MOD_WIN, "SUPER": win32.MOD_WIN,
}


# Qt records Shift+digit/punctuation as the shifted symbol (US layout), e.g. "Shift+!" or "Shift+?"
_SHIFTED_KEYS = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
    "_": "-", "{": "[", "}": "]", "|": "\\", ":": ";", '"': "'", "<": ",", ">": ".", "?": "/",
}
_NUMPAD_KEYS = {"*": 0x6A, "+": 0x6B, "-": 0x6D, ".": 0x6E, "/": 0x6F, "ENTER": 0x0D}


class HotkeyParseError(ValueError):
    pass


def _virtual_key(token: str, numpad: bool, shift: bool) -> int | None:
    """The virtual key code of an upper-case key name, ``None`` if there is no such key."""
    digit = len(token) == 1 and "0" <= token <= "9"
    if numpad and digit:
        return 0x60 + int(token)
    if numpad and token in _NUMPAD_KEYS:
        return _NUMPAD_KEYS[token]
    if shift and token in _SHIFTED_KEYS:
        base = _SHIFTED_KEYS[token]
        return ord(base) if "0" <= base <= "9" else _NAMED_KEYS[base]
    if digit or (len(token) == 1 and "A" <= token <= "Z"):
        return ord(token)
    if token.startswith("F") and token[1:].isdigit() and 1 <= int(token[1:]) <= 24:
        return 0x70 + int(token[1:]) - 1
    if token.startswith("NUM") and token[3:].isdigit() and len(token) == 4:
        return 0x60 + int(token[3:])
    return 0xBB if token == "+" else _NAMED_KEYS.get(token)


def parse_hotkey(text: str) -> tuple[int, int]:
    """Parse a Qt-style key sequence such as ``"Alt+Shift+S"`` into
    ``(modifiers, virtual_key)`` for ``RegisterHotKey``."""
    if not text or not text.strip():
        raise HotkeyParseError(tr("快捷键不能为空"))
    raw = text.strip()
    # "Ctrl++" style: a trailing plus is the key itself
    parts = [p for p in raw.split("+") if p != ""]
    if raw.endswith("++"):
        parts.append("+")
    mods, vk, numpad = 0, None, False
    for part in parts:
        token = part.strip().upper()
        if token in _MODIFIERS:
            mods |= _MODIFIERS[token]
        elif token == "NUM":  # Qt's keypad prefix: "Ctrl+Num+1"
            numpad = True
        elif vk is not None:
            raise HotkeyParseError(tr("包含多个主键：{text}").format(text=text))
        else:
            vk = _virtual_key(token, numpad, bool(mods & win32.MOD_SHIFT))
            if vk is None:
                raise HotkeyParseError(tr("未知按键：{key}").format(key=part))
    if vk is None:
        raise HotkeyParseError(tr("缺少主键：{text}").format(text=text))
    is_function_key = 0x70 <= vk <= 0x87
    if mods == 0 and not is_function_key:
        raise HotkeyParseError(tr("全局快捷键需要至少一个修饰键（或使用 F1–F24）"))
    return mods, vk


class HotkeyManager(QObject):
    """Emits :attr:`activated` with the action name when a hotkey is pressed.

    ``set_bindings`` returns a dict of action -> error message for hotkeys that
    could not be registered (e.g. already taken by another program).
    """

    activated = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._bindings: dict[str, str] = {}
        self._errors: dict[str, str] = {}

    @property
    def supported(self) -> bool:
        return win32.IS_WINDOWS

    def set_bindings(self, bindings: dict[str, str]) -> dict[str, str]:
        self.stop()
        self._bindings = {k: v for k, v in bindings.items() if v}
        self._errors = {}
        if not self._bindings:
            return {}
        if not self.supported:
            log.warning("global hotkeys are only supported on Windows")
            return {k: tr("仅支持 Windows") for k in self._bindings}
        ready = threading.Event()
        errors: dict[str, str] = {}
        self._thread = threading.Thread(target=self._run, args=(ready, errors), name="hotkeys", daemon=True)
        self._thread.start()
        if ready.wait(3):
            self._errors = dict(errors)
            return dict(self._errors)
        log.warning("hotkey thread did not finish registration within 3 s")
        return {}

    def stop(self) -> None:
        if self._thread and self._thread.is_alive() and self._thread_id:
            win32.user32.PostThreadMessageW(self._thread_id, win32.WM_QUIT, 0, 0)
            self._thread.join(2)
        self._thread = None
        self._thread_id = 0

    # runs on the hotkey thread ------------------------------------------------
    def _run(self, ready: threading.Event, errors: dict[str, str]) -> None:  # pragma: no cover - Windows only
        user32 = win32.user32
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, win32.WM_USER, win32.WM_USER, win32.PM_NOREMOVE)
        self._thread_id = win32.kernel32.GetCurrentThreadId()
        ids: dict[int, str] = {}
        for i, (action, seq) in enumerate(self._bindings.items(), start=1):
            try:
                mods, vk = parse_hotkey(seq)
            except HotkeyParseError as e:
                errors[action] = tr("无效的快捷键：{e}").format(e=e)
                continue
            if user32.RegisterHotKey(None, i, mods | win32.MOD_NOREPEAT, vk):
                ids[i] = action
            else:
                err = win32.last_error()
                errors[action] = tr("{seq} 已被其他程序占用").format(seq=seq) if err == 1409 else tr("注册失败 (错误码 {err})").format(err=err)
        ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == win32.WM_HOTKEY:
                    fired = ids.get(int(msg.wParam))
                    if fired:
                        self.activated.emit(fired)
        finally:
            for i in ids:
                user32.UnregisterHotKey(None, i)
