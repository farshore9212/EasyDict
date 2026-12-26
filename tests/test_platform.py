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


def test_raw_input_struct_layout():
    import ctypes
    # GetRawInputData / RegisterRawInputDevices check the sizes; layouts as in winuser.h
    x64 = ctypes.sizeof(ctypes.c_void_p) == 8
    assert ctypes.sizeof(win32.RAWINPUTDEVICE) == (16 if x64 else 12)
    assert ctypes.sizeof(win32.RAWINPUTHEADER) == (24 if x64 else 16)
    assert ctypes.sizeof(win32.RAWMOUSE) == 24 and win32.RAWMOUSE.usButtonFlags.offset == 4
    assert ctypes.sizeof(win32.RAWINPUT) == (48 if x64 else 40)


def test_raw_button_events():
    ev = win32.raw_button_events
    assert ev(0) == []                                        # a move
    assert ev(win32.RI_MOUSE_LEFT_BUTTON_DOWN) == [win32.WM_LBUTTONDOWN]
    assert ev(win32.RI_MOUSE_LEFT_BUTTON_UP) == [win32.WM_LBUTTONUP]
    assert ev(win32.RI_MOUSE_RIGHT_BUTTON_DOWN | win32.RI_MOUSE_MIDDLE_BUTTON_DOWN) == [
        win32.WM_RBUTTONDOWN, win32.WM_MBUTTONDOWN]
    # a press and its release in one packet: the press first
    assert ev(win32.RI_MOUSE_LEFT_BUTTON_UP | win32.RI_MOUSE_LEFT_BUTTON_DOWN) == [
        win32.WM_LBUTTONDOWN, win32.WM_LBUTTONUP]
    assert ev(0x0400) == []                                   # wheel (RI_MOUSE_WHEEL)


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
    # Korean separates words with spaces (the old character range swallowed Hangul by accident)
    assert normalize_ocr_text(["안녕하세요 세계"]) == "안녕하세요 세계"
    assert normalize_ocr_text(["你 好 ， 世 界 ！"]) == "你好，世界！"


def _layout(texts, x=10.0, y=10.0, cell=8.0, height=14.0, pitch=22.0, gaps=()):
    """OCR lines as a renderer would place them: 8 px per half-width cell, 22 px line pitch;
    ``gaps``: indexes of lines preceded by a paragraph gap. A text may be ``(text, indent_cells)``."""
    from easydict_win.platform.ocr import OcrLine, _clean, _units
    lines, top = [], y
    for i, item in enumerate(texts):
        text, indent = item if isinstance(item, tuple) else (item, 0)
        top += pitch * (2 if i in gaps else 1) if i else 0
        lines.append(OcrLine(text, x + indent * cell, top, _units(_clean(text)) * cell, height))
    return lines


def test_merge_lines_joins_wrapped_prose():
    from easydict_win.platform.ocr import merge_lines
    english = ["The quick brown fox jumps over the lazy dog and", "keeps running through the forest until it finds",
               "a river."]
    assert merge_lines(_layout(english)) == " ".join(english)
    chinese = ["简 洁 优 雅 的 查 词 翻 译 工 具 ， 支 持 输 入 翻 译 、 划 词 翻", "译和截图翻译，可同时查询多个翻译服务并逐个显",
               "示结果。"]
    assert merge_lines(_layout(chinese)) == "简洁优雅的查词翻译工具，支持输入翻译、划词翻译和截图翻译，可同时查询多个翻译服务并逐个显示结果。"
    mixed = ["Windows 不允许普通权限的程序向高权限窗口发", "送按键"]
    assert merge_lines(_layout(mixed)) == "Windows 不允许普通权限的程序向高权限窗口发送按键"
    hyphen = ["This is a sentence that shows how a long transla-", "tion wraps over lines and uses a state-of-the-",
              "art model."]
    assert merge_lines(_layout(hyphen)) == ("This is a sentence that shows how a long translation wraps over lines "
                                            "and uses a state-of-the-art model.")
    assert merge_lines([]) == "" and merge_lines(_layout(["one line"])) == "one line"


def test_merge_lines_keeps_real_line_breaks():
    from easydict_win.platform.ocr import merge_lines

    def unchanged(texts, **kw):
        assert merge_lines(_layout(texts, **kw)) == "\n".join(t if isinstance(t, str) else t[0] for t in texts)

    unchanged(["File", "Edit", "Selection mode options", "View"])            # a menu: short labels
    unchanged(["Roses are red, and the sky is,", "Violets are blue, said the man.",
               "Sugar is sweet, as you know,", "And so are you."])           # verse: lines end with punctuation
    unchanged(["Easydict for Windows version two", ("A small translator", 7)])   # centred title lines
    # a short last line ends the paragraph; list items start their own line
    steps = ["Steps to reproduce the problem on a new machine:", "1. Open the application and wait for the tray icon",
             "to appear in the notification area of the taskbar.", "2. Press the hotkey."]
    assert merge_lines(_layout(steps)) == (
        "Steps to reproduce the problem on a new machine:\n1. Open the application and wait for the tray icon "
        "to appear in the notification area of the taskbar.\n2. Press the hotkey.")
    # a first-line indent after a full line that ends a sentence starts a new paragraph
    indented = [("第一段的内容正好排满了这一整行的宽度没有剩余。", 0), ("第二段从这里开始，首行缩进两个字符排到行尾", 4),
                ("然后换行。", 0)]
    assert merge_lines(_layout(indented)) == "第一段的内容正好排满了这一整行的宽度没有剩余。\n第二段从这里开始，首行缩进两个字符排到行尾然后换行。"


def test_merge_lines_paragraph_gaps_and_rows():
    from easydict_win.platform.ocr import OcrLine, merge_lines
    two = ["The first paragraph is long enough to be wrapped by", "the layout engine.",
           "The second paragraph follows after a larger gap and", "wraps as well."]
    assert merge_lines(_layout(two, gaps={2})) == (
        "The first paragraph is long enough to be wrapped by the layout engine.\n\n"
        "The second paragraph follows after a larger gap and wraps as well.")
    # evenly spaced lines (a settings list with padding) are not paragraphs
    assert merge_lines(_layout(["General", "Hotkeys", "Services"], pitch=60)) == "General\nHotkeys\nServices"
    # fragments on one visual row (table cells) stay on one line
    row = [OcrLine("Name", 10, 10, 40, 14), OcrLine("Value", 200, 11, 50, 14), OcrLine("next", 10, 40, 40, 14)]
    assert merge_lines(row) == "Name Value\nnext"


def test_merge_lines_joins_short_lines_that_continue_a_sentence():
    from easydict_win.platform.ocr import merge_lines
    # a headline wrapped into short ragged lines, then a subtitle (from a user's screenshot)
    banner = ["Singapore, meet", "your bridge to the", "future of money", "One platform for crypto trading & investing."]
    assert merge_lines(_layout(banner)) == ("Singapore, meet your bridge to the future of money\n"
                                            "One platform for crypto trading & investing.")
    centred = ["Easydict for Windows is", ("a small translator", 3)]
    assert merge_lines(_layout(centred)) == "Easydict for Windows is a small translator"
    # word lists, verse and paragraph gaps keep their breaks
    assert merge_lines(_layout(["apple", "banana", "cherry"])) == "apple\nbanana\ncherry"
    verse = ["The woods are lovely, dark and deep,", "but I have promises to keep,", "and miles to go before I sleep."]
    assert merge_lines(_layout(verse)) == "\n".join(verse)
    assert merge_lines(_layout(["A heading of the page", "body text starts here and", "goes on"], gaps={1})) == (
        "A heading of the page\n\nbody text starts here and goes on")


def test_join_soft_breaks():
    from easydict_win.platform.ocr import join_soft_breaks as join
    assert join("Singapore, meet\nyour bridge to the\nfuture of money\nOne platform for crypto trading.") == (
        "Singapore, meet your bridge to the future of money\nOne platform for crypto trading.")
    # PDF text: hyphenated words, commas, paragraphs; Cyrillic has letter case too
    assert join("a long transla-\ntion of the text,\nwhich goes on\n\nnext paragraph") == (
        "a long translation of the text, which goes on\n\nnext paragraph")
    assert join("Привет тебе\nмир") == "Привет тебе мир"
    # unchanged: new sentences, word lists, list items, Chinese, code
    for text in ("First line.\nsecond line", "apple\nbanana", "Steps to take\n- open it\na) close it",
                 "你好\n世界", "def f(x):\n    return x", "x = a\ny = b", "one line"):
        assert join(text) == text


def test_rapid_lines_groups_boxes_into_rows():
    from easydict_win.platform.ocr import merge_lines, rapid_lines

    def box(x, y, w, h=14):
        return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]

    result = [(box(210, 11, 40), "world", 0.9), (box(10, 10, 190), "hello there, this is a", 0.9),
              (box(10, 32, 60), "new line", 0.9)]
    lines = rapid_lines(result)
    assert [ln.text for ln in lines] == ["hello there, this is a world", "new line"]
    assert (lines[0].x, lines[0].right) == (10, 250)
    assert merge_lines(lines) == "hello there, this is a world new line"


def test_resolve_ocr_tag_prefers_the_chosen_recognizer():
    from easydict_win.platform.ocr import resolve_ocr_tag as resolve
    installed = ["en-US", "zh-Hans-CN", "ja"]
    assert resolve("ja", ["zh-Hans", "en"], installed) == "ja"
    assert resolve("EN-us", ["zh-Hans", "en"], installed) == "en-US"
    assert resolve("auto", ["zh-Hans", "en"], installed) == "zh-Hans-CN"
    assert resolve("ko", ["zh-Hans", "en"], installed) == "zh-Hans-CN"       # pack was removed: automatic
    assert resolve(None, ["fr"], installed) is None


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


def test_hook_watchdog_detects_a_silently_removed_hook():
    from easydict_win.platform.mouse_hook import HookWatchdog
    w = HookWatchdog(min_interval=30, max_interval=240)
    assert not w.should_reinstall((10, 10), 0, now=0)        # first sample: nothing to compare with
    assert not w.should_reinstall((10, 10), 0, now=5)        # idle user: no movement, no events
    assert not w.should_reinstall((50, 60), 40, now=10)      # moved and the hook saw it
    assert w.should_reinstall((90, 60), 40, now=15)          # moved, but the hook saw nothing: dead
    assert not w.should_reinstall((95, 60), 55, now=20)      # reinstalled: events are back
    assert w.should_reinstall((99, 60), 55, now=50)          # dropped again later: the usual 30 s limit


def test_hook_watchdog_backs_off_while_reinstalling_does_not_help():
    # e.g. the cursor is over the window of an elevated program: the hook gets no events there
    from easydict_win.platform.mouse_hook import HookWatchdog
    w = HookWatchdog(min_interval=30, max_interval=240)
    w.should_reinstall((0, 0), 7, now=0)
    reinstalls = [t for t in range(5, 1000, 5) if w.should_reinstall((t, 0), 7, now=t)]
    assert reinstalls == [5, 65, 185, 425, 665, 905]         # 60, 120, 240, 240... apart instead of every 30 s
    assert not w.should_reinstall((2000, 0), 9, now=1000)    # events again: back to the short interval,
    assert w.should_reinstall((2001, 0), 9, now=1005)        # so a real drop is repaired at once
    assert not w.should_reinstall((2002, 0), 9, now=1010)
    w.reset()
    assert not w.should_reinstall((200, 60), 40, now=2000)
    # a hook thread that died (SetWindowsHookEx failed...) is retried at the same limited rate
    assert w.should_reinstall((200, 60), 40, now=2005, alive=False)
    assert not w.should_reinstall((200, 60), 40, now=2010, alive=False)


def test_mouse_watcher_reinstalls_through_the_watchdog(qapp, monkeypatch):
    from PySide6.QtCore import QPoint

    from easydict_win.platform import mouse_hook
    w = mouse_hook.MouseSelectionWatcher()
    installs = []
    monkeypatch.setattr(mouse_hook.MouseSelectionWatcher, "supported", property(lambda self: True))
    monkeypatch.setattr(mouse_hook.MouseSelectionWatcher, "running", property(lambda self: bool(installs)))
    monkeypatch.setattr(w, "_install", lambda: installs.append("install"))
    monkeypatch.setattr(w, "_remove", lambda: installs.append("remove"))
    cursor = {"pos": QPoint(1, 1)}
    monkeypatch.setattr(mouse_hook.QCursor, "pos", staticmethod(lambda: cursor["pos"]))
    assert not w.check_alive()                               # not started: the timer is off
    installs.clear()
    w._timer.start()                                         # as start() does after installing
    installs.append("install")
    assert not w.check_alive()
    w._events[0] += 3
    cursor["pos"] = QPoint(40, 40)
    assert not w.check_alive() and w.reinstalls == 0          # alive: events arrived
    cursor["pos"] = QPoint(80, 80)
    assert w.check_alive() and w.reinstalls == 1              # moved without events
    assert installs[-2:] == ["remove", "install"]
    w.stop()
    assert not w._timer.isActive()


def test_merge_lines_stays_fast_on_long_text_without_spaces():
    """Regression: the hyphen check rescanned the whole text for every joined line (cubic:
    80 lines of Chinese took 3 s, a tall clipboard image tens of seconds)."""
    import time

    from easydict_win.platform.ocr import merge_lines
    line = "这是一段很长的没有空格的中文文本用来测试合并换行的性能表现是否正常" + "测" * 12
    lines = _layout([line] * 120)      # the old code needed ~10 s for this; now a few milliseconds
    start = time.perf_counter()
    merged = merge_lines(lines)
    elapsed = time.perf_counter() - start
    assert merged == line * 120
    assert elapsed < 1.0, f"{elapsed:.2f}s"


@pytest.mark.parametrize("seq,expected", [
    ("Ctrl+Shift+?", (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xBF)),
    ("Ctrl+Shift+_", (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xBD)),
    ("Ctrl+Shift+>", (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xBE)),
    ("Ctrl+Shift+<", (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xBC)),
    ("Ctrl+Shift+:", (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xBA)),
    ('Ctrl+Shift+"', (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xDE)),
    ("Ctrl+Shift+{", (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xDB)),
    ("Ctrl+Shift+}", (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xDD)),
    ("Ctrl+Shift+|", (win32.MOD_CONTROL | win32.MOD_SHIFT, 0xDC)),
])
def test_parse_hotkey_shifted_punctuation(seq, expected):
    assert parse_hotkey(seq) == expected


def test_selection_clipboard_filtering_and_restore_override():
    from easydict_win.platform.selection import _prepare_restore_items, _skip_clipboard_format
    assert _skip_clipboard_format(0x0083)                           # CF_DSPMETAFILEPICT
    assert _skip_clipboard_format(0x0200) and _skip_clipboard_format(0x03FF)  # PRIVATE / GDIOBJ ranges
    assert _skip_clipboard_format(0xC001, "DataObject")
    assert _skip_clipboard_format(0xC002, "Ole Private Data")
    assert _skip_clipboard_format(0xC003, "FileContents")
    assert not _skip_clipboard_format(win32.CF_UNICODETEXT)
    assert not _skip_clipboard_format(0xC010, "HTML Format")

    # Existing CanIncludeInClipboardHistory=1 must be replaced with 0 when excluding from Win+V history
    one, zero = (1).to_bytes(4, "little"), (0).to_bytes(4, "little")
    items = [(win32.CF_UNICODETEXT, b"a\x00\x00\x00"), (0xC100, one)]
    prepared = dict(_prepare_restore_items(items, [0xC100, 0xC101], exclude_from_history=True))
    assert prepared[0xC100] == zero and prepared[0xC101] == zero


def test_selection_extended_key_flag_and_skip_dummy_when_idle(monkeypatch):
    from easydict_win.platform import selection
    assert selection._key_input(win32.VK_RCONTROL, True).ki.dwFlags == (win32.KEYEVENTF_KEYUP | win32.KEYEVENTF_EXTENDEDKEY)
    assert selection._key_input(win32.VK_LCONTROL, True).ki.dwFlags == win32.KEYEVENTF_KEYUP
    sent = []
    monkeypatch.setattr(selection, "held_modifiers", lambda: [])
    monkeypatch.setattr(selection, "send_keys", lambda evs: sent.append(evs) or len(evs))
    selection.wait_modifiers_released()
    assert sent == []


def test_gesture_different_windows_do_not_multiclick():
    d = SelectionGestureDetector(500)
    d.on_down(50, 50, (0, 0, 400, 400), True, hwnd=101)
    assert d.on_up(50, 50, (0, 0, 400, 400), 1.0, hwnd=101) is None
    d.on_down(50, 50, (0, 0, 800, 600), True, hwnd=202)
    assert d.on_up(50, 50, (0, 0, 800, 600), 1.1, hwnd=202) is None
    d.on_down(50, 50, (0, 0, 800, 600), True, hwnd=202)
    assert d.on_up(50, 50, (0, 0, 800, 600), 1.2, hwnd=202) == "multiclick"
    d.reset_clicks()
    d.on_down(50, 50, (0, 0, 800, 600), True, hwnd=202)
    assert d.on_up(50, 50, (0, 0, 800, 600), 1.3, hwnd=202) is None


def test_ocr_order_follows_the_languages_the_model_reads():
    from easydict_win.platform.ocr import ocr_order
    assert ocr_order("auto", ["zh-Hans", "en"]) == ["rapidocr", "windows"]
    assert ocr_order("auto", ["en", "ja"]) == ["rapidocr", "windows"]
    assert ocr_order("auto", ["zh-Hant", "fr"]) == ["rapidocr", "windows"]
    assert ocr_order("auto", ["zh-Hans", "ko"]) == ["windows", "rapidocr"]      # Korean: not in the model
    assert ocr_order("auto", ["ru", "en"]) == ["windows", "rapidocr"]
    # a Windows recognizer chosen in the settings is what the user reads
    assert ocr_order("auto", ["zh-Hans", "en"], "ko-KR") == ["windows", "rapidocr"]
    assert ocr_order("auto", ["ko", "ru"], "zh-Hans-CN") == ["rapidocr", "windows"]
    assert ocr_order("auto", ["ko", "ru"], "zh-TW") == ["rapidocr", "windows"]
    assert ocr_order("auto", ["zh-Hans", "en"], "auto") == ["rapidocr", "windows"]
    assert ocr_order("windows", ["zh-Hans"]) == ["windows"]
    assert ocr_order("rapidocr", ["ko"]) == ["rapidocr"]


def test_recognize_falls_back_to_the_next_engine(monkeypatch):
    from easydict_win.platform import ocr
    calls = []
    monkeypatch.setattr(ocr, "windows_ocr_available", lambda: True)
    monkeypatch.setattr(ocr, "rapidocr_available", lambda: True)

    def broken_rapid(png, merge=True):
        calls.append("rapidocr")
        raise RuntimeError("onnx session failed")

    def windows(png, langs, merge=True, language=None):
        calls.append("windows")
        return "from windows"

    monkeypatch.setattr(ocr, "rapid_ocr", broken_rapid)
    monkeypatch.setattr(ocr, "windows_ocr", windows)
    assert ocr.recognize(b"png", "auto", langs=["zh-Hans", "en"]) == "from windows"
    assert calls == ["rapidocr", "windows"]
    calls.clear()
    with pytest.raises(ocr.OCRError, match="RapidOCR"):              # chosen explicitly: no fallback
        ocr.recognize(b"png", "rapidocr", langs=["zh-Hans"])
    assert calls == ["rapidocr"]
    monkeypatch.setattr(ocr, "windows_ocr_available", lambda: False)
    monkeypatch.setattr(ocr, "rapidocr_available", lambda: False)
    with pytest.raises(ocr.OCRError, match="RapidOCR"):              # nothing installed
        ocr.recognize(b"png", "auto", langs=["zh-Hans"])


def _render_png(text, families, px=40, width=None):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter

    from easydict_win.platform.ocr import qimage_to_png
    font = QFont()
    font.setFamilies(families)
    font.setPixelSize(px)
    fm = QFontMetrics(font)
    flags = int(Qt.TextFlag.TextWordWrap)
    rect = fm.boundingRect(QRect(0, 0, width or 4000, 10000), flags, text)
    img = QImage(rect.width() + 60, rect.height() + 60, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    painter.setFont(font)
    painter.setPen(QColor("black"))
    painter.drawText(QRect(30, 30, rect.width() + 4, rect.height()), flags, text)
    painter.end()
    return qimage_to_png(img)


CJK_FONTS = ["Noto Sans CJK SC", "Microsoft YaHei", "WenQuanYi Micro Hei", "PingFang SC"]


def _require_rapidocr_assets():
    """Skip without the fetched RapidOCRLite library + models (e.g. macOS, which the fetch script does not
    support); CI fetches them, so there a missing asset stays a failure instead of a silent skip."""
    import os

    from easydict_win.platform import ocr
    if not ocr.rapidocr_available() and not os.environ.get("CI"):
        pytest.skip("RapidOCRLite assets not fetched")


def test_rapidocr_reads_chinese_english_and_paragraphs(qapp):
    """The real bundled models, no network (they must not be downloaded)."""
    import socket

    from PySide6.QtGui import QFontDatabase

    from easydict_win.platform import ocr
    _require_rapidocr_assets()
    if not any(f in QFontDatabase.families() for f in CJK_FONTS):
        pytest.skip("no CJK font to render the test images")
    real_connect = socket.socket.connect

    def no_network(self, *args, **kwargs):
        raise OSError("network access during OCR")

    socket.socket.connect = no_network
    try:
        assert ocr.rapid_ocr(_render_png("简洁优雅的查词翻译工具，支持截图识别。", CJK_FONTS)) == \
            "简洁优雅的查词翻译工具，支持截图识别。"
        assert ocr.rapid_ocr(_render_png("在 GitHub 上把 homepage 设为 Home 页面", CJK_FONTS)) == \
            "在 GitHub 上把 homepage 设为 Home 页面"
        assert ocr.rapid_ocr(_render_png("The quick brown fox jumps over 13 lazy dogs.", ["DejaVu Sans", "Arial"])) \
            == "The quick brown fox jumps over 13 lazy dogs."
        # a wrapped paragraph comes back as one paragraph (RapidOCR boxes -> merge_lines)
        body = ("Easydict can translate words, selected text and screenshots with many services at the same "
                "time, and it shows every result as soon as that service has answered.")
        merged = ocr.recognize(_render_png(body, ["DejaVu Sans", "Arial"], px=18, width=420), "rapidocr")
        assert "\n" not in merged and merged.split() == body.split(), merged
    finally:
        socket.socket.connect = real_connect


def test_rapidocr_imports_nothing_on_the_worker_thread():
    """Fresh interpreter, the app's OCR path (preload only on GUI thread, lazy C++ load on worker)."""
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path
    _require_rapidocr_assets()
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run([sys.executable, str(root / "tests" / "scripts" / "ocr_worker_imports.py")],
                          cwd=root, capture_output=True, text=True, timeout=240,
                          env={**os.environ, "PYTHONPATH": str(root)})
    assert proc.returncode == 0, proc.stderr[-2000:]
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["worker_imports"] == [], report["worker_imports"]
    assert report["loaded_before"] is False and report["loaded_after"] is True, report
    assert "error" not in report["result"], report
    if sys.platform != "win32":  # Qt's offscreen platform has no real fonts on Windows: the image is blank
        text = report["result"]["text"]
        assert "Easydict" in text and "2026" in text, report  # the CJK part depends on the fonts installed


def test_rapidocr_options_struct_size():
    import ctypes

    from easydict_win.platform import ocr
    assert ctypes.sizeof(ocr._RpocrOptions) == (168 if ctypes.sizeof(ctypes.c_void_p) == 8 else 160)


def test_rapidocr_idle_timer_unloads_handle_and_reloads_cleanly(qapp, monkeypatch):
    import sys
    import time

    from easydict_win.platform import ocr, ocr_rapid
    if not ocr.rapidocr_available():
        pytest.skip("RapidOCRLite assets not fetched")
    # The idle timeout is short only while the test waits for the unload. Assertions that the handle is
    # still loaded run with a long timeout: with 0.2 s throughout, a slow CI runner could let the re-armed
    # timer fire between `recognize()` returning and the next assertion.
    long_idle = 300.0
    monkeypatch.setattr(ocr_rapid, "RAPIDOCR_IDLE_UNLOAD_S", long_idle)
    ocr.unload_rapidocr()
    assert not ocr.rapidocr_loaded()

    def idle_timer_armed():
        timer = ocr_rapid._rapid_timer
        return timer is not None and timer.is_alive()

    try:
        ocr.warm_up_rapidocr()
        assert ocr.rapidocr_loaded()
        assert idle_timer_armed()
        # recent activity postpones the unload instead of dropping the handle
        ocr_rapid._unload_if_idle()
        assert ocr.rapidocr_loaded()
        assert idle_timer_armed()

        monkeypatch.setattr(ocr_rapid, "RAPIDOCR_IDLE_UNLOAD_S", 0.2)
        ocr.warm_up_rapidocr()  # handle already loaded: only re-arms the timer with the short timeout
        deadline = time.monotonic() + 10.0  # generous: the poll ends as soon as the timer fires
        while ocr.rapidocr_loaded() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not ocr.rapidocr_loaded(), "idle timer did not unload RapidOCR handle"
        assert not idle_timer_armed()

        # subsequent recognition reloads transparently and re-arms the idle timer
        monkeypatch.setattr(ocr_rapid, "RAPIDOCR_IDLE_UNLOAD_S", long_idle)
        text = ocr.recognize(_render_png("The quick brown fox", ["DejaVu Sans", "Arial"]), "rapidocr")
        assert isinstance(text, str)
        if sys.platform != "win32":  # Qt offscreen on Windows has no fonts (renders blank / tofu boxes)
            assert text == "The quick brown fox"
        assert ocr.rapidocr_loaded()
        assert idle_timer_armed()
        assert ocr.unload_rapidocr() is True
        assert not idle_timer_armed()
        assert not ocr.rapidocr_loaded()
        assert ocr.unload_rapidocr() is False
    finally:
        ocr.unload_rapidocr()


def test_rapidocr_handles_odd_width_blank_and_invalid_png(qapp):
    import sys

    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    from easydict_win.platform import ocr
    from easydict_win.platform.ocr import qimage_to_png
    if not ocr.rapidocr_available():
        pytest.skip("RapidOCRLite assets not fetched")
    # 217 * 3 = 651 bytes/row -> Qt pads bytesPerLine() to 652; decoder must strip padding cleanly
    odd = QImage(217, 91, QImage.Format.Format_RGB32)
    odd.fill(QColor("white"))
    painter = QPainter(odd)
    font = QFont("DejaVu Sans")
    font.setPixelSize(30)
    painter.setFont(font)
    painter.setPen(QColor("black"))
    painter.drawText(QRect(0, 0, 217, 91), Qt.AlignmentFlag.AlignCenter, "ABC 123")
    painter.end()
    odd_png = qimage_to_png(odd)
    w, h, raw = ocr._decode_png_rgb(odd_png)
    assert (w, h, len(raw)) == (217, 91, 217 * 91 * 3)
    odd_text = ocr.rapid_ocr(odd_png)
    assert isinstance(odd_text, str)
    if sys.platform != "win32":
        assert odd_text == "ABC 123"

    blank = QImage(160, 48, QImage.Format.Format_RGB32)
    blank.fill(QColor("white"))
    assert ocr.rapid_ocr(qimage_to_png(blank)) == ""

    with pytest.raises(ocr.OCRError):
        ocr.rapid_ocr(b"not a valid png")


def test_rapidocr_c_path_windows_encoding(monkeypatch):
    from pathlib import Path

    from easydict_win.platform import ocr_rapid
    monkeypatch.setattr(ocr_rapid.sys, "platform", "win32")
    short_calls: list[str] = []

    def fake_short(path_str: str) -> str:
        short_calls.append(path_str)
        return r"C:\Users\TEST~1\ocr\det.onnx" if "中文" in path_str else ""

    monkeypatch.setattr(ocr_rapid, "_win_short_path", fake_short)
    assert ocr_rapid._c_path(Path(r"C:\Apps\Easydict\det.onnx")) == rb"C:\Apps\Easydict\det.onnx"
    assert short_calls == []
    assert ocr_rapid._c_path(Path(r"C:\Users\中文用户\ocr\det.onnx")) == rb"C:\Users\TEST~1\ocr\det.onnx"
    assert len(short_calls) == 1
    # when 8.3 short path is disabled on the volume, falls back cleanly without raising
    out = ocr_rapid._c_path(Path(r"C:\Users\日本語\ocr\det.onnx"))
    assert isinstance(out, bytes) and len(out) > 0


def test_parse_hotkey_backtab_and_guid_layout():
    import ctypes
    import uuid

    from easydict_win.platform import selection
    assert parse_hotkey("Ctrl+Shift+Backtab") == (win32.MOD_CONTROL | win32.MOD_SHIFT, 0x09)
    g = win32.GUID.from_str("{FF48DBA4-60EF-4201-AA87-54103EEF594E}")
    assert ctypes.sizeof(win32.GUID) == 16
    assert (g.Data1, g.Data2, g.Data3) == (0xFF48DBA4, 0x60EF, 0x4201)
    assert list(g.Data4) == [0xAA, 0x87, 0x54, 0x10, 0x3E, 0xEF, 0x59, 0x4E]
    assert bytes(selection._CLSID_CUIAUTOMATION8) == uuid.UUID("E22AD333-B25F-460C-83D0-0581107395C9").bytes_le


def test_raw_mouse_target_resizes_buffer(monkeypatch):
    import ctypes
    calls = []

    class FakeUser32:
        def GetRegisteredRawInputDevices(self, devs, count_ptr, elem_size):
            cap = count_ptr._obj.value
            calls.append(cap)
            if cap < 12:
                count_ptr._obj.value = 12
                return 0xFFFFFFFF
            devs[10].usUsagePage = win32.HID_USAGE_PAGE_GENERIC
            devs[10].usUsage = win32.HID_USAGE_GENERIC_MOUSE
            devs[10].hwndTarget = ctypes.c_void_p(0x1234)
            return 12

    monkeypatch.setattr(win32, "user32", FakeUser32())
    assert win32.raw_mouse_target() == 0x1234
    assert calls == [8, 12]


def test_get_selected_text_prefers_uia_and_polls_clipboard_on_fallback(monkeypatch):
    from easydict_win.platform import selection
    monkeypatch.setattr(win32, "IS_WINDOWS", True)
    sent_copy = []
    monkeypatch.setattr(selection, "send_copy", lambda: sent_copy.append(1))
    monkeypatch.setattr(selection, "wait_modifiers_released", lambda: None)
    monkeypatch.setattr(selection, "backup_clipboard", lambda: [(win32.CF_UNICODETEXT, b"old")])
    restored = []
    monkeypatch.setattr(selection, "restore_clipboard", lambda items, exclude_from_history=False: restored.append(items))

    # UIA succeeds -> no Ctrl+C and clipboard untouched
    monkeypatch.setattr(selection, "get_selected_text_uia", lambda: "uia text")
    assert selection.get_selected_text(restore=True) == "uia text"
    assert sent_copy == [] and restored == []

    # UIA empty -> falls back to Ctrl+C and polls get_clipboard_text until text appears
    monkeypatch.setattr(selection, "get_selected_text_uia", lambda: "")
    seqs = iter([10, 11])
    monkeypatch.setattr(selection, "sequence_number", lambda: next(seqs))
    reads = iter(["", "", "delayed clipboard text"])
    monkeypatch.setattr(selection, "get_clipboard_text", lambda: next(reads))
    assert selection.get_selected_text(restore=True, timeout=0.2) == "delayed clipboard text"
    assert len(sent_copy) == 1 and len(restored) == 1


def test_text_layout_module_is_reexported_by_ocr():
    from easydict_win.platform import ocr, text_layout
    assert ocr.merge_lines is text_layout.merge_lines
    assert ocr.join_soft_breaks is text_layout.join_soft_breaks
    assert ocr.OcrLine is text_layout.OcrLine


def test_join_soft_breaks_linear_performance_and_prose_semicolon():
    import time

    from easydict_win.platform.text_layout import join_soft_breaks

    # 2,000 wrapped prose lines: O(N^2) took ~1.4 s; O(N) finishes in milliseconds.
    text = "This is a wrapped prose line that continues\n" + "\n".join(
        "cleanly across soft line breaks in a long paragraph" for _ in range(1999)
    )
    start = time.perf_counter()
    joined = join_soft_breaks(text)
    elapsed = time.perf_counter() - start
    assert "\n" not in joined and elapsed < 0.3, f"took {elapsed:.3f}s"

    # Prose with a semicolon or single first-line indent must not disable unwrapping for the document.
    prose = "    First clause has a semicolon;\nsecond line wraps cleanly\nonto the third line."
    assert join_soft_breaks(prose) == "    First clause has a semicolon;\nsecond line wraps cleanly onto the third line."
    code = "def f(x):\n    y = x + 1\n    return y"
    assert join_soft_breaks(code) == code


def test_cursorinfo_uses_fixed_width_fields_and_uia_password_blocks_ctrl_c(monkeypatch):
    import ctypes

    from easydict_win.platform import selection
    assert ctypes.sizeof(win32.CURSORINFO) == (24 if ctypes.sizeof(ctypes.c_void_p) == 8 else 20)

    monkeypatch.setattr(win32, "IS_WINDOWS", True)
    sent_copy = []
    monkeypatch.setattr(selection, "send_copy", lambda: sent_copy.append(1))
    monkeypatch.setattr(selection, "wait_modifiers_released", lambda: None)

    def blocked_uia():
        selection._uia_state.password_blocked = True
        return ""

    monkeypatch.setattr(selection, "get_selected_text_uia", blocked_uia)
    assert selection.get_selected_text(restore=True) == ""
    assert sent_copy == []  # password field must never fall back to Ctrl+C


def test_rapid_lines_uses_row_mean_and_direct_qimage_ocr_works(qapp):
    import sys

    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    from easydict_win.platform import ocr

    # Gently sloping boxes that drift down 3px per box must stay split once outside the row mean
    sloped = [
        ([[0, 0], [40, 0], [40, 20], [0, 20]], "A"),
        ([[50, 2], [90, 2], [90, 22], [50, 22]], "B"),
        ([[100, 15], [140, 15], [140, 35], [100, 35]], "C"),
    ]
    rows = ocr.rapid_lines(sloped)
    assert [r.text for r in rows] == ["A B", "C"]

    if not ocr.rapidocr_available():
        pytest.skip("RapidOCRLite assets not fetched")
    img = QImage(320, 90, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setFont(QFont("DejaVu Sans", 22))
    p.setPen(QColor("black"))
    p.drawText(QRect(0, 0, 320, 90), Qt.AlignmentFlag.AlignCenter, "Direct OCR")
    p.end()
    text = ocr.recognize(img, "rapidocr")
    assert isinstance(text, str)
    if sys.platform != "win32":
        assert "Direct" in text and "OCR" in text


def test_windows_ocr_qimage_does_not_double_upscale(qapp, monkeypatch):
    from PySide6.QtGui import QColor, QImage

    from easydict_win.platform import ocr, ocr_windows

    seen_sizes: list[tuple[int, int]] = []

    def fake_win_ocr(png_bytes: bytes, *_args, **_kw) -> str:
        decoded = QImage.fromData(png_bytes)
        seen_sizes.append((decoded.width(), decoded.height()))
        return "ok"

    monkeypatch.setattr(ocr, "windows_ocr_available", lambda: True)
    monkeypatch.setattr(ocr_windows, "windows_ocr", fake_win_ocr)
    monkeypatch.setattr(ocr, "windows_ocr", fake_win_ocr)
    monkeypatch.setattr(ocr, "max_image_dimension", lambda fallback=8000: 4096)

    tiny = QImage(40, 20, QImage.Format.Format_RGB32)
    tiny.fill(QColor("white"))
    assert ocr.recognize(tiny, "windows") == "ok"
    # Tiny capture is upscaled 2x once (40x20 -> 80x40), never 4x (160x80).
    assert seen_sizes == [(80, 40)]


def test_prose_starting_with_keywords_is_not_misclassified_as_code():
    from easydict_win.platform.text_layout import join_soft_breaks

    for prose, expected in [
        ("Return the book to the shelf\nbefore leaving the library.",
         "Return the book to the shelf before leaving the library."),
        ("let us consider the broader\nimplications of this change.",
         "let us consider the broader implications of this change."),
        ("class attendance is required\nfor all registered students.",
         "class attendance is required for all registered students."),
        ("function of the liver is to\nfilter toxins from blood.",
         "function of the liver is to filter toxins from blood."),
        ("import tariffs were raised\nduring the second quarter.",
         "import tariffs were raised during the second quarter."),
    ]:
        assert join_soft_breaks(prose) == expected

    # Real code blocks still remain untouched
    js = "function greet(name) {\n    const msg = 'hi ' + name;\n    return msg;\n}"
    assert join_soft_breaks(js) == js
    py = "import os\nclass Foo(Bar):\n    return 42"
    assert join_soft_breaks(py) == py


def test_win32_monitorinfo_fullscreen_and_terminal_empty_selection_guard(monkeypatch):
    import ctypes

    from easydict_win.platform import selection

    assert ctypes.sizeof(win32.RECT) == 16
    assert ctypes.sizeof(win32.MONITORINFO) == 40
    # Fullscreen borderless covers whole monitor
    assert win32.is_fullscreen_rect((0, 0, 1920, 1080), (0, 0, 1920, 1080), (0, 0, 1920, 1040), has_caption=False)
    # Normal maximized window stops at work area (taskbar visible)
    assert not win32.is_fullscreen_rect((0, 0, 1920, 1040), (0, 0, 1920, 1080), (0, 0, 1920, 1040), has_caption=True)
    # Auto-hidden taskbar (work == mon): maximized window with title bar is NOT fullscreen, borderless IS
    assert not win32.is_fullscreen_rect((0, 0, 1920, 1080), (0, 0, 1920, 1080), (0, 0, 1920, 1080), has_caption=True)
    assert win32.is_fullscreen_rect((0, 0, 1920, 1080), (0, 0, 1920, 1080), (0, 0, 1920, 1080), has_caption=False)

    assert selection.is_app_ignored("WindowsTerminal.exe", ["windowsterminal", "mstsc.exe"])
    assert selection.is_app_ignored("MSTSC.EXE", ["mstsc.exe"])
    assert not selection.is_app_ignored("notepad.exe", ["windowsterminal.exe"])

    # Terminal with UIA-confirmed empty TextPattern selection must NOT send Ctrl+C (SIGINT)
    monkeypatch.setattr(win32, "IS_WINDOWS", True)
    sent_copy: list[int] = []
    monkeypatch.setattr(selection, "send_copy", lambda: sent_copy.append(1))
    monkeypatch.setattr(selection, "wait_modifiers_released", lambda: None)

    def empty_text_pattern_uia() -> str:
        selection._uia_state.password_blocked = False
        selection._uia_state.text_pattern_empty = True
        return ""

    monkeypatch.setattr(selection, "get_selected_text_uia", empty_text_pattern_uia)
    monkeypatch.setattr(selection, "is_terminal_window", lambda hwnd=None: True)
    assert selection.get_selected_text(restore=True) == ""
    assert sent_copy == []


def test_ocr_preload_does_not_wait_for_a_running_recognition(monkeypatch, tmp_path):
    """The GUI thread preloads before every screenshot; a recognition holds the lock for over a second."""
    import threading

    from easydict_win.platform import ocr, ocr_rapid
    monkeypatch.setenv("EASYDICT_OCR_DIR", str(tmp_path))
    for path in ocr_rapid.rapidocr_files(tmp_path):
        path.write_bytes(b"x")
    monkeypatch.setattr(ocr_rapid, "_rapid_lib", object())
    monkeypatch.setattr(ocr_rapid, "_rapid_lib_dir", tmp_path)
    with ocr_rapid._rapid_lock:
        t = threading.Thread(target=ocr.preload, args=("rapidocr",), daemon=True)
        t.start()
        t.join(2)
        blocked = t.is_alive()
    assert not blocked
