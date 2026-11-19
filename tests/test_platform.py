import pytest

from easydict_win.platform import win32
from easydict_win.platform.hotkey import HotkeyParseError, parse_hotkey
from easydict_win.platform.mouse_hook import SelectionGestureDetector
from easydict_win.platform.ocr import normalize_ocr_text


@pytest.mark.parametrize("seq,expected", [
    ("Alt+A", (win32.MOD_ALT, ord("A"))),
    ("Alt+Shift+S", (win32.MOD_ALT | win32.MOD_SHIFT, ord("S"))),
    ("Ctrl+Alt+1", (win32.MOD_CONTROL | win32.MOD_ALT, ord("1"))),
    ("Meta+F2", (win32.MOD_WIN, 0x71)),
    ("F9", (0, 0x78)),
    ("Ctrl+Space", (win32.MOD_CONTROL, 0x20)),
    ("Ctrl+.", (win32.MOD_CONTROL, 0xBE)),
    ("Ctrl+Num+1", (win32.MOD_CONTROL, 0x61)),
    ("Ctrl+Num+*", (win32.MOD_CONTROL, 0x6A)),
    ("Ctrl+Shift+!", (win32.MOD_CONTROL | win32.MOD_SHIFT, ord("1"))),
])
def test_parse_hotkey(seq, expected):
    assert parse_hotkey(seq) == expected


@pytest.mark.parametrize("seq", ["", "A", "Alt", "Alt+A+B", "Alt+Foo"])
def test_parse_hotkey_invalid(seq):
    with pytest.raises(HotkeyParseError):
        parse_hotkey(seq)


def test_input_struct_size():
    import ctypes
    # SendInput requires the exact native size (40 bytes on 64-bit, 28 on 32-bit)
    assert ctypes.sizeof(win32.INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


def test_gesture_drag():
    d = SelectionGestureDetector(500)
    d.on_down(100, 100, (0, 0, 800, 600), True)
    assert d.on_up(200, 105, (0, 0, 800, 600), 1.0) == "drag"


def test_gesture_window_move_is_ignored():
    d = SelectionGestureDetector(500)
    d.on_down(100, 10, (0, 0, 800, 600), False)
    assert d.on_up(300, 10, (200, 0, 1000, 600), 1.0) is None


def test_gesture_double_click():
    d = SelectionGestureDetector(500)
    d.on_down(50, 50, (), True)
    assert d.on_up(50, 50, (), 1.0) is None
    d.on_down(51, 50, (), True)
    assert d.on_up(51, 50, (), 1.2) == "multiclick"
    d.on_down(51, 50, (), True)
    assert d.on_up(51, 50, (), 1.4) == "multiclick"  # triple click
    d.on_down(51, 50, (), True)
    assert d.on_up(51, 50, (), 3.0) is None  # too slow


def test_normalize_ocr_text():
    assert normalize_ocr_text(["你 好 世 界", " Hello  world ", "", "日本 語"]) == "你好世界\nHello  world\n日本語"


def test_autostart_command_from_source_checkout(tmp_path):
    import subprocess
    import sys

    from easydict_win.platform import autostart
    cmd = autostart.launch_command()
    assert cmd.endswith("--background") and "run_easydict.py" in cmd
    # the runner works from an unrelated working directory
    runner = cmd.split('" "')[1].split('"')[0]
    out = subprocess.run([sys.executable, runner, "--help"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "--background" in out.stdout


def test_choose_ocr_language():
    from easydict_win.platform.ocr import choose_ocr_language as choose
    installed = ["en-US", "zh-Hans-CN", "ja"]
    assert choose(["zh-Hans", "en"], installed) == "zh-Hans-CN"
    # first language English, second Chinese: the Chinese recognizer also reads English
    assert choose(["en", "zh-Hans"], installed) == "zh-Hans-CN"
    assert choose(["en", "fr"], installed) == "en-US"
    assert choose(["fr", "de"], installed) is None              # -> Windows profile language
    assert choose(["zh-Hant", "en"], ["en-US", "zh-TW"]) == "zh-TW"
    assert choose(["zh-Hans", "en"], ["en-US", "zh-TW"]) == "en-US"   # no simplified pack installed
