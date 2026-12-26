"""End-to-end interaction tests on a real Windows desktop (used by CI).

Drives real input with SendInput against Notepad and the full Easydict app:
global hotkeys, selection capture + clipboard restore, mouse selection
gestures, the floating popup, focus handling, screenshot overlay + OCR,
silent OCR, and single-instance messaging.

Usage:  python scripts/e2e_windows.py [report.json]
Exit code 0 when every scenario passes.
"""

from __future__ import annotations

import ctypes
import faulthandler
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from ctypes import wintypes as wt
from pathlib import Path

if sys.platform != "win32":
    print("Windows only")
    sys.exit(0)

for _stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

faulthandler.enable()  # a native crash (access violation...) still prints the Python stack

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CONFIG_DIR = tempfile.mkdtemp(prefix="easydict-e2e-")
os.environ["EASYDICT_CONFIG_DIR"] = CONFIG_DIR

import threading  # noqa: E402

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QFont, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from easydict_win.platform import selection, win32  # noqa: E402

# Audit: with PySide loaded, a module's first import on a worker thread can race the GC
# on the GUI thread (access violation). Record every such import across all flows.
WORKER_IMPORTS: list[tuple[str, str]] = []


def _audit(event, args):
    thread = threading.current_thread()
    if event == "import" and thread is not threading.main_thread() and not thread.name.startswith("e2e-"):
        WORKER_IMPORTS.append((threading.current_thread().name, args[0]))


sys.addaudithook(_audit)

user32 = win32.user32
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wt.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowExW.restype = wt.HWND
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL

MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "end": 0x23, "esc": 0x1B, "home": 0x24,
      "f7": 0x76, "f9": 0x78, "f10": 0x79}
VK.update({chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)})  # letters: VK code = uppercase ASCII
CF_DIB = 8

qapp = QApplication.instance() or QApplication([])
results: dict[str, dict] = {}


# ---------------------------------------------------------------- helpers ----
def pump(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)


def wait_until(cond, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    qapp.processEvents()
    return bool(cond())


def keys(*names: str) -> None:
    """Press a chord: keys(ctrl, a)."""
    codes = [VK[n] for n in names]
    selection.send_keys([(c, False) for c in codes] + [(c, True) for c in reversed(codes)])
    pump(0.05)


def _send_mouse(x: int | None, y: int | None, flags: int) -> None:
    """Raw SendInput, no event pumping (safe from a helper thread)."""
    inp = win32.INPUT()
    inp.type = 0
    if x is not None and y is not None:
        w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        inp.mi.dx = round(x * 65535 / max(1, w - 1))
        inp.mi.dy = round(y * 65535 / max(1, h - 1))
    inp.mi.dwFlags = flags
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(win32.INPUT))


def mouse_move(x: int, y: int) -> None:
    _send_mouse(x, y, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)
    pump(0.01)


def drag_from_thread(x1: int, y1: int, x2: int, y2: int, steps: int = 12) -> None:
    """Drag whose input comes from a helper thread while this thread keeps pumping.

    Needed when the press starts a native modal loop (QWindow.startSystemMove): that loop
    runs inside processEvents() and waits for the button release, which a same-thread
    drag() would only send after processEvents() returned -> deadlock.
    """
    def run():
        _send_mouse(x1, y1, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)
        time.sleep(0.05)
        _send_mouse(None, None, MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.15)
        for i in range(1, steps + 1):
            _send_mouse(x1 + (x2 - x1) * i // steps, y1 + (y2 - y1) * i // steps,
                        MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)
            time.sleep(0.03)
        _send_mouse(None, None, MOUSEEVENTF_LEFTUP)

    t = threading.Thread(target=run, name="e2e-input", daemon=True)
    t.start()
    end = time.monotonic() + 10
    while t.is_alive() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)
    pump(0.2)


def mouse_button(down: bool) -> None:
    inp = win32.INPUT()
    inp.type = 0
    inp.mi.dwFlags = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(win32.INPUT))
    pump(0.03)


def drag(x1: int, y1: int, x2: int, y2: int, steps: int = 12) -> None:
    mouse_move(x1, y1)
    mouse_button(True)
    for i in range(1, steps + 1):
        mouse_move(x1 + (x2 - x1) * i // steps, y1 + (y2 - y1) * i // steps)
        pump(0.015)
    mouse_button(False)


def double_click(x: int, y: int) -> None:
    mouse_move(x, y)
    for _ in range(2):
        mouse_button(True)
        mouse_button(False)


def window_rect(hwnd) -> tuple[int, int, int, int]:
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def foreground() -> int:
    return int(user32.GetForegroundWindow() or 0)


def clipboard_formats() -> list[int]:
    return [f for f, _ in selection.backup_clipboard()]


def set_clipboard_dib() -> bytes:
    # 2x2 32-bit BITMAPINFOHEADER + pixels
    header = (40).to_bytes(4, "little") + (2).to_bytes(4, "little", signed=True) + (2).to_bytes(4, "little", signed=True)
    header += (1).to_bytes(2, "little") + (32).to_bytes(2, "little") + bytes(24)
    data = header + bytes([0, 0, 255, 0, 0, 255, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
    selection.restore_clipboard([(CF_DIB, data)])
    return data


REPORT = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def write_report() -> None:
    """Written after every scenario so results survive a hard crash."""
    if REPORT is not None:
        out = {"ok": all(r["ok"] for r in results.values()), "results": results}
        REPORT.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def scenario(name: str):
    def deco(fn):
        print(f"[START] {name}", flush=True)
        # watchdog: a scenario stuck in a native modal loop dumps all stacks and exits
        faulthandler.dump_traceback_later(90, exit=True)
        start = time.perf_counter()
        try:
            detail = fn()
            results[name] = {"ok": True, "detail": detail}
        except Exception as e:
            results[name] = {"ok": False, "detail": repr(e), "trace": traceback.format_exc(limit=6)}
        faulthandler.cancel_dump_traceback_later()
        results[name]["ms"] = round((time.perf_counter() - start) * 1000)
        print(f"[{'PASS' if results[name]['ok'] else 'FAIL'}] {name}: {results[name]['detail']}", flush=True)
        if not results[name]["ok"]:
            print(results[name]["trace"], flush=True)
        write_report()
        return fn
    return deco


# --------------------------------------------------------------- notepad ----
TEXT = "The quick brown fox jumps 你好世界"
txt_file = Path(CONFIG_DIR) / "sample.txt"
txt_file.write_text(TEXT, encoding="utf-8-sig")
notepad = subprocess.Popen(["notepad.exe", str(txt_file)])
NOTEPAD = {"hwnd": 0}


def find_notepad() -> int:
    hwnd = user32.FindWindowW("Notepad", None)
    return int(hwnd or 0)


def focus_notepad() -> None:
    hwnd = NOTEPAD["hwnd"]
    win32.force_foreground(hwnd)
    if not wait_until(lambda: foreground() == hwnd, 3):
        raise AssertionError(f"notepad not foreground (fg={foreground()}, notepad={hwnd})")
    pump(0.1)


def notepad_text_point(dx: int = 60) -> tuple[int, int]:
    """A point on the first text line of Notepad's edit control."""
    hwnd = NOTEPAD["hwnd"]
    for cls in ("Edit", "RichEditD2DPT"):
        child = user32.FindWindowExW(hwnd, None, cls, None)
        if child:
            left, top, _, _ = window_rect(child)
            return left + dx, top + 10
    left, top, _, _ = window_rect(hwnd)
    return left + dx, top + 70


@scenario("notepad_started")
def _():
    if not wait_until(lambda: find_notepad() != 0, 15):
        raise AssertionError("Notepad window not found")
    NOTEPAD["hwnd"] = find_notepad()
    user32.ShowWindow(NOTEPAD["hwnd"], 1)
    focus_notepad()
    return {"hwnd": NOTEPAD["hwnd"], "rect": window_rect(NOTEPAD["hwnd"])}


# --------------------------------------------------------------- hotkeys ----
@scenario("hotkey_fires_on_keypress")
def _():
    from easydict_win.platform.hotkey import HotkeyManager
    mgr = HotkeyManager()
    hits = []
    mgr.activated.connect(hits.append)
    errors = mgr.set_bindings({"probe": "Ctrl+Alt+Shift+F10"})
    assert not errors, errors
    keys("ctrl", "alt", "shift", "f10")
    ok = wait_until(lambda: hits == ["probe"], 3)
    # re-binding must release the old hotkey
    mgr.set_bindings({"probe2": "Ctrl+Alt+Shift+F9"})
    keys("ctrl", "alt", "shift", "f10")
    keys("ctrl", "alt", "shift", "f9")
    ok2 = wait_until(lambda: hits == ["probe", "probe2"], 3)
    mgr.stop()
    assert ok and ok2, hits
    return hits


@scenario("hotkey_conflict_reported")
def _():
    from easydict_win.platform.hotkey import HotkeyManager
    a, b = HotkeyManager(), HotkeyManager()
    assert not a.set_bindings({"x": "Ctrl+Alt+Shift+F8"})
    errors = b.set_bindings({"x": "Ctrl+Alt+Shift+F8"})
    a.stop()
    b.stop()
    assert "x" in errors, errors
    return errors


# -------------------------------------------------------- selection copy ----
@scenario("capture_via_uia_without_touching_clipboard")
def _():
    focus_notepad()
    selection.set_clipboard_text("UIA-CLIP-UNTOUCHED")
    seq_before = selection.sequence_number()
    keys("ctrl", "a")
    # Run on a worker thread (MTA), matching EasydictApp.select_translate -> run_bg()
    out: dict[str, object] = {}

    def run_bg_capture() -> None:
        trace: list[str] = []
        out["uia_direct"] = selection._uia_extract(trace)
        out["trace"] = trace
        out["got"] = selection.get_selected_text(restore=True, use_uia=True)

    t = threading.Thread(target=run_bg_capture, name="e2e-uia", daemon=True)
    t.start()
    t.join(5)
    seq_after = selection.sequence_number()
    got = out.get("got", "")
    assert got == TEXT, (repr(got), out)
    assert seq_after == seq_before, f"clipboard seq changed: {seq_before} -> {seq_after} (uia={out})"
    assert selection.get_clipboard_text() == "UIA-CLIP-UNTOUCHED"
    return {"captured": got, "clipboard_seq": seq_after, "trace": out.get("trace")}


@scenario("capture_selected_text_restores_clipboard")
def _():
    focus_notepad()
    selection.set_clipboard_text("ORIGINAL-CLIP")
    keys("ctrl", "a")
    got = selection.get_selected_text(restore=True, use_uia=False)
    after = selection.get_clipboard_text()
    assert got == TEXT, repr(got)
    assert after == "ORIGINAL-CLIP", repr(after)
    return {"captured": got}


@scenario("capture_preserves_image_clipboard")
def _():
    focus_notepad()
    dib = set_clipboard_dib()
    keys("ctrl", "a")
    got = selection.get_selected_text(restore=True, use_uia=False)
    backup = dict(selection.backup_clipboard())
    assert got == TEXT, repr(got)
    assert CF_DIB in backup and backup[CF_DIB][: len(dib)] == dib, list(backup)
    return {"formats_after": sorted(backup)}


@scenario("capture_nothing_selected")
def _():
    focus_notepad()
    keys("ctrl", "end")  # collapse selection
    selection.set_clipboard_text("KEEP-ME")
    got = selection.get_selected_text(restore=True)
    assert got == "", repr(got)
    assert selection.get_clipboard_text() == "KEEP-ME"
    return "empty selection -> '' and clipboard untouched"


@scenario("capture_with_modifiers_still_held")
def _():
    # The user is still holding Ctrl+Alt from the hotkey when capture starts.
    focus_notepad()
    keys("ctrl", "a")
    selection.send_keys([(VK["ctrl"], False), (VK["alt"], False)])
    selection.set_clipboard_text("ORIG")
    got = selection.get_selected_text(restore=True, use_uia=False)  # waits, then releases Alt itself
    held = selection.held_modifiers()
    assert got == TEXT, repr(got)
    assert not held, held
    return {"captured": got}


# ------------------------------------------------------- mouse gestures -----
@scenario("mouse_gestures")
def _():
    from easydict_win.platform.mouse_hook import MouseSelectionWatcher
    w = MouseSelectionWatcher()
    gestures, presses = [], []
    w.gesture.connect(lambda x, y, ib: gestures.append((x, y, ib)))
    w.pressed.connect(lambda x, y: presses.append((x, y)))
    w.start()
    assert w.running
    focus_notepad()
    x, y = notepad_text_point()
    drag(x, y, x + 150, y)
    drag_ok = wait_until(lambda: len(gestures) == 1, 2)
    pump(0.6)  # avoid the next click pairing with the drag
    double_click(x + 20, y)
    dbl_ok = wait_until(lambda: len(gestures) == 2, 2)
    ibeam = gestures[0][2] if gestures else None
    # a single click is not a gesture
    pump(0.7)
    mouse_move(x + 40, y)
    mouse_button(True)
    mouse_button(False)
    pump(0.7)
    single_ok = len(gestures) == 2
    # dragging the title bar moves the window -> not a selection
    left, top, right, _ = window_rect(NOTEPAD["hwnd"])
    drag(left + (right - left) // 2, top + 12, left + (right - left) // 2 + 120, top + 60)
    pump(0.5)
    moved = window_rect(NOTEPAD["hwnd"])[:2] != (left, top)
    title_ok = len(gestures) == 2
    w.stop()
    assert not w.running
    info = {"drag": drag_ok, "double_click": dbl_ok, "single_click_ignored": single_ok,
            "title_drag_moved_window": moved, "title_drag_ignored": title_ok, "ibeam": ibeam,
            "presses": len(presses)}
    assert drag_ok and dbl_ok and single_ok and title_ok and presses, info
    return info


@scenario("mouse_gesture_in_inactive_window")
def _():
    # Drag-select in Notepad while another window is in the foreground: the click
    # activates Notepad between button-down and button-up.
    from easydict_win.platform.mouse_hook import MouseSelectionWatcher
    other = QLabel("other window")
    other.resize(200, 80)
    other.move(900, 600)
    other.show()
    pump(0.2)
    win32.force_foreground(int(other.winId()))
    wait_until(lambda: foreground() == int(other.winId()), 2)
    was_other = foreground() == int(other.winId())
    w = MouseSelectionWatcher()
    gestures = []
    w.gesture.connect(lambda x, y, ib: gestures.append(ib))
    w.start()
    x, y = notepad_text_point()
    drag(x, y, x + 150, y)
    ok = wait_until(lambda: len(gestures) == 1, 2)
    w.stop()
    other.close()
    info = {"other_was_foreground": was_other, "gesture": ok, "ibeam": gestures[:1]}
    assert ok, info
    return info


@scenario("mouse_input_reregistered_after_losing_it")
def _():
    # Raw input has one target per process: another registration silently takes it away.
    from easydict_win.platform.mouse_hook import MouseSelectionWatcher
    w = MouseSelectionWatcher()
    gestures = []
    w.gesture.connect(lambda x, y, ib: gestures.append(ib))
    w.start()
    focus_notepad()
    x, y = notepad_text_point()
    mouse_move(x, y)
    pump(0.2)
    w.check_alive()                                     # first sample
    mouse_move(x + 30, y)
    pump(0.2)
    false_alarm = w.check_alive()                       # moved and the hook saw it
    removed = win32.unregister_raw_mouse() and win32.raw_mouse_target() == 0
    drag(x, y, x + 150, y)
    pump(0.6)
    blind = not gestures                                # nothing arrives without the registration
    reinstalled = w.check_alive()                       # cursor moved, no events: reinstall
    pump(0.6)
    drag(x, y, x + 150, y)
    recovered = wait_until(lambda: len(gestures) == 1, 2)
    running = w.running
    w.stop()
    info = {"removed": removed, "blind_while_removed": blind, "false_alarm": false_alarm,
            "reinstalled": reinstalled, "gesture_after_reinstall": recovered, "reinstalls": w.reinstalls}
    assert removed and blind and not false_alarm and reinstalled and recovered and running, info
    return info


# Runs in a separate process: a thread of this process would wait for the GIL too.
# Moves the cursor with SendInput and measures how long until it really moved.
CURSOR_PROBE = r"""
import ctypes, json, sys, time
from ctypes import wintypes as wt
u = ctypes.WinDLL("user32")
class MI(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32), ("data", ctypes.c_uint32),
                ("flags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("extra", ctypes.c_size_t)]
class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("mi", MI)]   # 40 bytes on x64, like win32.INPUT
x, y, seconds = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
pt = wt.POINT()
lat, end, i = [], time.perf_counter() + seconds, 0
while time.perf_counter() < end:
    u.GetCursorPos(ctypes.byref(pt))
    before = (pt.x, pt.y)
    inp = INPUT(0, MI(40 if i % 2 == 0 else -40, 0, 0, 0x0001, 0, 0))   # relative move
    t0 = time.perf_counter()
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    while time.perf_counter() - t0 < 3:
        u.GetCursorPos(ctypes.byref(pt))
        if (pt.x, pt.y) != before:
            break
    lat.append(time.perf_counter() - t0)
    i += 1
    time.sleep(0.02)
print(json.dumps({"moves": len(lat), "max_ms": round(max(lat) * 1000), "avg_ms": round(sum(lat) / len(lat) * 1000, 1)}))
"""


@scenario("cursor_not_delayed_while_app_is_busy")
def _():
    # User report: after saving the settings the cursor stuttered and then jumped. The GUI
    # thread re-polished every widget while holding the GIL, and the low-level mouse hook's
    # Python callback (which Windows waits for on every mouse event) needed the GIL.
    from easydict_win.platform.mouse_hook import MouseSelectionWatcher
    w = MouseSelectionWatcher()
    w.start()
    focus_notepad()
    x, y = notepad_text_point()
    mouse_move(x, y)
    pump(0.2)
    probe = subprocess.Popen([sys.executable, "-c", CURSOR_PROBE, str(x), str(y), "2.5"],
                             stdout=subprocess.PIPE, text=True)
    time.sleep(0.5)                                   # the probe is moving the cursor by now
    ctypes.PyDLL("kernel32").Sleep(1500)              # busy GUI thread that holds the GIL
    out, _ = probe.communicate(timeout=30)
    running = w.running
    w.stop()
    info = json.loads(out.strip().splitlines()[-1])
    info["watcher_running"] = running
    assert running and info["moves"] >= 10 and info["max_ms"] < 150, info
    return info


# ------------------------------------------------------------- full app -----
from easydict_win.app import EasydictApp  # noqa: E402
from easydict_win.config import ConfigStore  # noqa: E402

store = ConfigStore(Path(CONFIG_DIR))
store.settings.enabled_services = []          # no network: we test the desktop flow
store.settings.show_window_on_startup = False
store.settings.mouse_select_translate = True
store.settings.popup_query_on_hover = True
store.save()
APP: dict = {}


def app() -> EasydictApp:
    return APP["app"]


@scenario("app_start")
def _():
    APP["app"] = EasydictApp(qapp, store, background=True)
    pump(0.5)
    a = app()
    assert not a.hotkey_errors, a.hotkey_errors
    assert a.selection_popup.watcher.running
    return {"tray_visible": a.tray.isVisible()}


@scenario("app_select_translate_hotkey")
def _():
    a = app()
    focus_notepad()
    keys("ctrl", "a")
    selection.set_clipboard_text("BEFORE")
    keys("ctrl", "alt", "d")  # default select-translate hotkey
    shown = wait_until(lambda: a.window.isVisible() and a.window.input.toPlainText() == TEXT, 5)
    fg_ok = wait_until(lambda: foreground() == int(a.window.winId()), 2)
    clip = selection.get_clipboard_text()
    info = {"shown": shown, "input": a.window.input.toPlainText(), "window_foreground": fg_ok, "clipboard": clip}
    assert shown and fg_ok and clip == "BEFORE", info
    return info


@scenario("app_escape_hides")
def _():
    a = app()
    if foreground() != int(a.window.winId()):
        win32.force_foreground(int(a.window.winId()))
        pump(0.2)
    keys("esc")
    ok = wait_until(lambda: not a.window.isVisible(), 2)
    assert ok
    return "hidden"


@scenario("app_popup_hover_flow")
def _():
    a = app()
    focus_notepad()
    keys("ctrl", "home")
    x, y = notepad_text_point()
    drag(x - 50, y, x + 200, y)  # select some text on the first line
    shown = wait_until(lambda: a.selection_popup.button.isVisible(), 2)
    still_fg = foreground() == NOTEPAD["hwnd"]  # the popup must not steal focus
    assert shown, "popup not shown"
    c = a.selection_popup.button.geometry().center()
    mouse_move(c.x(), c.y())
    pump(0.05)
    mouse_move(c.x() + 1, c.y())
    got = wait_until(lambda: a.window.isVisible() and a.window.input.toPlainText() != "", 5)
    info = {"popup_shown": shown, "notepad_kept_focus": still_fg, "window_shown": got,
            "input": a.window.input.toPlainText()}
    assert got and still_fg, info
    return info


@scenario("app_click_outside_hides")
def _():
    a = app()
    assert a.window.isVisible()
    # click into Notepad, away from our window
    left, top, right, bottom = window_rect(NOTEPAD["hwnd"])
    g = a.window.frameGeometry()
    for px, py in ((left + 40, bottom - 40), (right - 40, bottom - 40), (left + 40, top + 90)):
        if not g.contains(px, py):
            break
    mouse_move(px, py)
    mouse_button(True)
    mouse_button(False)
    ok = wait_until(lambda: not a.window.isVisible(), 2)
    assert ok
    return "hidden after outside click"


@scenario("app_input_translate_hotkey")
def _():
    a = app()
    focus_notepad()
    keys("ctrl", "alt", "e")
    ok = wait_until(lambda: a.window.isVisible() and a.window.input.hasFocus(), 3)
    info = {"visible": a.window.isVisible(), "input_focus": a.window.input.hasFocus(),
            "foreground": foreground() == int(a.window.winId())}
    assert ok, info
    a.window.hide()
    return info


TARGET = {}


def show_target_label() -> QLabel:
    lbl = QLabel("Hello Easydict")
    lbl.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
    f = QFont("Arial")
    f.setPixelSize(48)
    lbl.setFont(f)
    lbl.setStyleSheet("background: white; color: black; padding: 20px;")
    lbl.adjustSize()
    lbl.move(80, 80)
    lbl.show()
    pump(0.3)
    TARGET["label"] = lbl
    return lbl


def snip_over(lbl: QLabel) -> None:
    g = lbl.frameGeometry()
    wait_until(lambda: app().capture.session is not None and app().capture.session.overlays and
               all(o.isVisible() for o in app().capture.session.overlays), 3)
    pump(0.3)
    drag(g.left() + 4, g.top() + 4, g.right() - 4, g.bottom() - 4, steps=8)


@scenario("app_snip_translate_ocr")
def _():
    a = app()
    lbl = show_target_label()
    a.capture.snip_translate(False)
    snip_over(lbl)
    ok = wait_until(lambda: a.window.isVisible() and "Hello" in a.window.input.toPlainText(), 8)
    info = {"window": a.window.isVisible(), "input": a.window.input.toPlainText()}
    a.window.hide()
    assert ok, info
    return info


@scenario("app_snip_cancel_with_escape")
def _():
    a = app()
    a.capture.snip_translate(False)
    wait_until(lambda: a.capture.session is not None and a.capture.session.overlays, 3)
    pump(0.4)
    keys("esc")
    ok = wait_until(lambda: a.capture.session is None, 3)
    assert ok
    return "cancelled"


@scenario("app_silent_ocr_copies")
def _():
    a = app()
    lbl = TARGET.get("label") or show_target_label()
    QGuiApplication.clipboard().setText("")
    a.capture.snip_translate(True)
    snip_over(lbl)
    ok = wait_until(lambda: "Hello" in QGuiApplication.clipboard().text(), 8)
    info = {"clipboard": QGuiApplication.clipboard().text(), "window_shown": a.window.isVisible()}
    lbl.close()
    assert ok and not a.window.isVisible(), info
    return info


@scenario("app_silent_ocr_restores_open_window")
def _():
    # the window is hidden for the screenshot; silent OCR used to leave it hidden
    a = app()
    lbl = show_target_label()
    QGuiApplication.clipboard().setText("")
    a.window.show_at(None)
    pump(0.3)
    a.capture.snip_translate(True)
    snip_over(lbl)
    ok = wait_until(lambda: "Hello" in QGuiApplication.clipboard().text(), 8)
    pump(0.3)
    info = {"clipboard": QGuiApplication.clipboard().text(), "visible": a.window.isVisible(),
            "took_focus": a.window.isActiveWindow()}
    a.window.hide()
    lbl.close()
    assert ok and info["visible"] and not info["took_focus"], info
    return info


@scenario("app_settings_dialog_save")
def _():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QPushButton

    from easydict_win.ui.settings_dialog import SettingsDialog
    a = app()
    state = {}

    def click_save():
        dlg = next((w for w in qapp.topLevelWidgets() if isinstance(w, SettingsDialog) and w.isVisible()), None)
        state["found"] = dlg is not None
        if dlg is None:
            return
        from PySide6.QtGui import QKeySequence
        dlg.hotkey_edits["clipboard_translate"].setKeySequence(QKeySequence("Ctrl+Alt+Shift+F7"))
        dlg.general.checks["mouse_select_translate"].setChecked(False)
        next(b for b in dlg.findChildren(QPushButton) if b.text() == "保存").click()

    QTimer.singleShot(800, click_save)
    a.open_settings()
    info = {"dialog_found": state.get("found"), "hotkey": store.settings.hotkeys.clipboard_translate,
            "mouse_hook_running": a.selection_popup.watcher.running, "errors": a.hotkey_errors}
    assert state.get("found") and store.settings.hotkeys.clipboard_translate == "Ctrl+Alt+Shift+F7"
    assert not a.selection_popup.watcher.running and not a.hotkey_errors, info
    return info


@scenario("app_clipboard_translate_hotkey")
def _():
    a = app()
    selection.set_clipboard_text("clipboard words")
    keys("ctrl", "alt", "shift", "f7")
    ok = wait_until(lambda: a.window.isVisible() and a.window.input.toPlainText() == "clipboard words", 4)
    info = {"input": a.window.input.toPlainText()}
    a.window.hide()
    assert ok, info
    return info


@scenario("app_clipboard_translate_image")
def _():
    # an image on the clipboard (screenshot tool, "copy image") is recognised and translated
    a = app()
    lbl = QLabel("Clipboard Picture")
    f = QFont("Arial")
    f.setPixelSize(48)
    lbl.setFont(f)
    lbl.setStyleSheet("background: white; color: black; padding: 20px;")
    lbl.adjustSize()
    QGuiApplication.clipboard().setImage(lbl.grab().toImage())
    pump(0.2)
    keys("ctrl", "alt", "shift", "f7")
    ok = wait_until(lambda: a.window.isVisible() and "Clipboard" in a.window.input.toPlainText(), 8)
    info = {"input": a.window.input.toPlainText()}
    a.window.hide()
    QGuiApplication.clipboard().clear()
    assert ok, info
    return info


@scenario("app_in_app_shortcuts_real_keys")
def _():
    a = app()
    a.input_translate()
    wait_until(lambda: foreground() == int(a.window.winId()), 3)
    a.window.query("hello")
    pump(0.2)
    keys("ctrl", "t")                                   # swap languages
    swapped = wait_until(lambda: (a.window.languages.source, a.window.languages.target) == ("zh-Hans", "en"), 2)
    keys("ctrl", "k")                                   # clear input
    cleared = wait_until(lambda: a.window.input.toPlainText() == "", 2)
    keys("ctrl", "p")                                   # pin
    pinned = wait_until(lambda: a.window.pinned, 2)
    keys("ctrl", "p")
    a.window.languages.source_combo.setCurrentIndex(0)
    a.window.languages.target_combo.setCurrentIndex(0)
    keys("ctrl", "w")                                   # hide
    hidden = wait_until(lambda: not a.window.isVisible(), 2)
    info = {"swap": swapped, "clear": cleared, "pin": pinned, "hide": hidden}
    assert all(info.values()), info
    return info


def click_widget(widget) -> None:
    # A button that was just show()n is laid out on a later event pass; computing its
    # position before that clicks wherever its stale (0, 0) geometry happens to be.
    pump(0.3)
    assert widget.isVisible(), f"{widget!r} is not visible"
    c = widget.mapToGlobal(widget.rect().center())
    mouse_move(c.x(), c.y())
    pump(0.05)
    mouse_button(True)
    mouse_button(False)
    pump(0.1)


@scenario("app_retry_single_service_and_expand_collapsed")
def _():
    a = app()
    s = store.settings
    s.enabled_services = ["deepl", "baidu"]             # unconfigured: fail fast, no network
    s.collapsed_services = ["baidu"]
    runs = []
    real_run = a.controller.run_service
    a.controller.run_service = lambda sid, force=False: runs.append((sid, force)) or real_run(sid, force)
    try:
        a.input_translate()
        a.window.query("hello")
        cards = a.window.cards
        failed = wait_until(lambda: cards["deepl"].status.text() == "失败", 4)
        pending = cards["baidu"].is_pending()
        assert failed and pending and runs == [("deepl", False)], (runs, pending)
        click_widget(cards["deepl"].retry_btn)          # real mouse click on 重试
        retried = wait_until(lambda: ("deepl", True) in runs, 2)
        click_widget(cards["baidu"].header)             # expand the collapsed card
        expanded = wait_until(lambda: ("baidu", False) in runs and not cards["baidu"].is_pending(), 2)
        info = {"runs": runs, "retried_only_deepl": retried and runs.count(("deepl", True)) == 1,
                "collapsed_queried_on_expand": expanded}
        assert retried and expanded, info
        return info
    finally:
        a.controller.run_service = real_run
        s.enabled_services, s.collapsed_services = [], []
        a.window.hide()


@scenario("app_auto_height_and_native_frame")
def _():
    from easydict_win.services import QueryResult as QR
    a = app()
    w = a.window
    store.settings.enabled_services = []
    a.input_translate()
    pump(0.3)
    empty_h = w.height()
    req = a.controller.make_request("hello")
    a.controller.current_id, a.controller.current_request = 999, req
    w._on_started(999, req, ["google", "deepl", "baidu"], [])
    for sid in ("google", "deepl", "baidu"):
        w._on_finished(999, sid, QR(sid, translation="结果 " * 60))
    pump(0.4)
    full_h = w.height()
    pref = win32.corner_preference(int(w.winId()))
    info = {"empty_height": empty_h, "with_results": full_h, "cap": w.height_limit(),
            "native_frame": w.native_frame, "dwm_corner_preference": pref}
    w.hide()
    assert full_h > empty_h and full_h <= w.height_limit(), info
    if w.native_frame:
        assert pref == win32.DWMWCP_ROUND, info
    return info


@scenario("app_streaming_markdown_card_and_wheel_scroll")
def _():
    from easydict_win.services import QueryResult as QR
    MOUSEEVENTF_WHEEL = 0x0800
    a = app()
    w = a.window
    store.settings.enabled_services = []
    a.input_translate()
    pump(0.2)
    req = a.controller.make_request("stream test")
    a.controller.current_id, a.controller.current_request = 1001, req
    w._on_started(1001, req, ["openai"], [])
    blocks = [
        f"### Section {i}\n\nParagraph {i} with **bold** and `code` and <tag>.\nLine two.\n\n- bullet a\n- bullet b"
        for i in range(18)
    ]
    partial_text = ""
    for b in blocks:
        partial_text = (partial_text + "\n\n" + b) if partial_text else b
        w._on_partial(1001, "openai", partial_text)
        qapp.processEvents()
    w._on_finished(1001, "openai", QR("openai", translation=partial_text))
    pump(0.4)
    card = w.cards["openai"]
    sb = w.results_scroll.verticalScrollBar()
    max_scroll = sb.maximum()
    before_scroll = sb.value()
    # Real mouse wheel over the visible portion of _ResultView must scroll QueryWindow.results_scroll
    vp = w.results_scroll.viewport()
    center = vp.mapToGlobal(vp.rect().center())
    over = qapp.widgetAt(center)
    over_content = over is card.content or over is card.content.viewport()
    mouse_move(center.x(), center.y())
    pump(0.05)
    for _ in range(3):
        inp = win32.INPUT()
        inp.type = 0
        inp.mi.dwFlags = MOUSEEVENTF_WHEEL
        inp.mi.mouseData = (-240) & 0xFFFFFFFF
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(win32.INPUT))
        pump(0.05)
    after_scroll = sb.value()
    rendered = card.content.toPlainText()
    w.hide()
    info = {
        "max_scroll": max_scroll,
        "before_scroll": before_scroll,
        "after_scroll": after_scroll,
        "over_content": over_content,
        "has_sections": "Section 0" in rendered and "Section 17" in rendered,
        "escaped_tag": "<tag>" in rendered,
    }
    assert (max_scroll > 0 and over_content and after_scroll > before_scroll
            and info["has_sections"] and info["escaped_tag"]), info
    return info


@scenario("ocr_chinese")
def _():
    from easydict_win.platform import ocr
    from easydict_win.platform.ocr import qimage_to_png
    langs = ocr.windows_ocr_languages()
    if not any(t.lower().startswith("zh") for t in langs):
        return {"skipped": "no Chinese OCR language pack on this machine", "languages": langs}
    lbl = QLabel("你好世界 Easydict")
    f = QFont("Microsoft YaHei")
    f.setPixelSize(44)
    lbl.setFont(f)
    lbl.setStyleSheet("background: white; color: black; padding: 20px;")
    lbl.adjustSize()
    png = qimage_to_png(lbl.grab().toImage())
    text = ocr.recognize(png, "windows", lang="zh-Hans")
    info = {"languages": langs, "result": text}
    assert "你好世界" in text.replace(" ", ""), info
    assert "你好世界" in text, info                       # spaces between CJK chars removed
    return info


@scenario("ocr_merges_wrapped_lines")
def _():
    # Real recognizer geometry: a wrapped paragraph comes back as one paragraph, the title
    # above it and the short list below keep their own lines.
    from easydict_win.platform import ocr
    from easydict_win.platform.ocr import qimage_to_png
    title = "Release notes"
    body = ("Easydict can translate words, selected text and screenshots with many services at the same time, "
            "and it shows every result as soon as that service has answered the request.")
    lbl = QLabel(f"{title}\n{body}\nFirst item\nSecond item")
    f = QFont("Arial")
    f.setPixelSize(28)
    lbl.setFont(f)
    lbl.setWordWrap(True)
    lbl.setFixedWidth(600)
    lbl.setStyleSheet("background: white; color: black; padding: 20px;")
    lbl.adjustSize()
    png = qimage_to_png(lbl.grab().toImage())
    merged = ocr.recognize(png, "windows", lang="en")
    plain = ocr.recognize(png, "windows", lang="en", merge=False)
    info = {"merged": merged, "plain_lines": plain.count("\n") + 1}
    lines = merged.split("\n")
    assert info["plain_lines"] >= 5, info                   # the paragraph really was wrapped
    assert len(lines) == 4, info
    assert lines[0].startswith("Release") and lines[1].startswith("Easydict") and lines[1].endswith("request."), info
    assert len(lines[1].split()) == len(body.split()), info
    assert lines[2].startswith("First") and lines[3].startswith("Second"), info
    return info


@scenario("app_snip_chinese_with_rapidocr")
def _():
    # The default engine for Chinese/English users is RapidOCR: Chinese works without any Windows
    # OCR language pack (the runner has only en-US), through the real snip -> OCR -> query flow.
    a = app()
    assert store.settings.ocr_engine == "auto" and store.settings.first_language == "zh-Hans"
    lbl = QLabel("你好世界，截图翻译 Easydict")
    lbl.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
    f = QFont("Microsoft YaHei")
    f.setPixelSize(40)
    lbl.setFont(f)
    lbl.setStyleSheet("background: white; color: black; padding: 20px;")
    lbl.adjustSize()
    lbl.move(80, 80)
    lbl.show()
    pump(0.3)
    a.capture.snip_translate(False)
    snip_over(lbl)
    ok = wait_until(lambda: a.window.isVisible() and "截图翻译" in a.window.input.toPlainText(), 15)
    info = {"input": a.window.input.toPlainText()}
    a.window.hide()
    lbl.close()
    assert ok and "你好世界" in info["input"] and "Easydict" in info["input"], info
    return info


@scenario("rapidocr_merges_wrapped_lines")
def _():
    from easydict_win.platform import ocr
    from easydict_win.platform.ocr import qimage_to_png
    body = ("Easydict can translate words, selected text and screenshots with many services at the same time, "
            "and it shows every result as soon as that service has answered the request.")
    lbl = QLabel(f"Release notes\n{body}\nFirst item\nSecond item")
    f = QFont("Arial")
    f.setPixelSize(28)
    lbl.setFont(f)
    lbl.setWordWrap(True)
    lbl.setFixedWidth(600)
    lbl.setStyleSheet("background: white; color: black; padding: 20px;")
    lbl.adjustSize()
    png = qimage_to_png(lbl.grab().toImage())
    ocr.preload("rapidocr")
    ocr.warm_up_rapidocr()
    merged = ocr.recognize(png, "rapidocr")
    lines = merged.split("\n")
    info = {"merged": merged}
    assert len(lines) == 4 and lines[1].split() == body.split(), info
    assert lines[0] == "Release notes" and lines[2] == "First item" and lines[3] == "Second item", info
    return info


def click_outside_window(a) -> None:
    """Click inside Notepad at a point not covered by our query window."""
    left, top, right, bottom = window_rect(NOTEPAD["hwnd"])
    g = a.window.frameGeometry()
    for px, py in ((left + 40, bottom - 40), (right - 40, bottom - 40), (left + 40, top + 90)):
        if not g.contains(px, py):
            break
    mouse_move(px, py)
    mouse_button(True)
    mouse_button(False)


@scenario("app_pinned_window_survives_outside_click")
def _():
    a = app()
    a.input_translate()
    wait_until(lambda: a.window.isVisible(), 2)
    click_widget(a.window.pin_btn)                     # pin with the real mouse
    pinned = a.window.pinned
    click_outside_window(a)
    pump(0.6)
    still_visible = a.window.isVisible()
    click_widget(a.window.pin_btn)                     # unpin (clicking also activates the window)
    click_outside_window(a)
    hidden = wait_until(lambda: not a.window.isVisible(), 2)
    info = {"pinned": pinned, "pinned_stays": still_visible, "unpinned_hides": hidden}
    assert pinned and still_visible and hidden, info
    return info


@scenario("app_title_bar_drag_moves_window")
def _():
    a = app()
    a.input_translate()
    wait_until(lambda: a.window.isVisible(), 2)
    pump(0.3)
    before = a.window.pos()
    title = a.window.title_bar
    start = title.mapToGlobal(title.rect().center())
    drag_from_thread(start.x() - 60, start.y(), start.x() - 60 + 120, start.y() + 80, steps=12)
    pump(0.4)
    after = a.window.pos()
    a.window.hide()
    info = {"before": (before.x(), before.y()), "after": (after.x(), after.y())}
    assert after.x() - before.x() > 60 and after.y() - before.y() > 40, info
    return info


@scenario("app_popup_click_mode")
def _():
    a = app()
    store.settings.mouse_select_translate = True
    store.settings.popup_query_on_hover = False
    a.apply_settings()
    try:
        focus_notepad()
        keys("ctrl", "home")
        x, y = notepad_text_point()
        drag(x - 50, y, x + 200, y)
        shown = wait_until(lambda: a.selection_popup.button.isVisible(), 2)
        c = a.selection_popup.button.geometry().center()
        mouse_move(c.x(), c.y())
        mouse_move(c.x() + 1, c.y())
        pump(0.6)                                       # hover alone must not query
        hover_triggered = a.window.isVisible()
        mouse_button(True)
        mouse_button(False)
        clicked = wait_until(lambda: a.window.isVisible() and a.window.input.toPlainText() != "", 5)
        info = {"popup_shown": shown, "hover_triggered": hover_triggered, "click_queried": clicked}
        assert shown and not hover_triggered and clicked, info
        return info
    finally:
        store.settings.popup_query_on_hover = True
        store.settings.mouse_select_translate = False
        a.apply_settings()
        a.window.hide()


@scenario("app_settings_cancel_restores_hotkeys")
def _():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QPushButton

    from easydict_win.ui.settings_dialog import SettingsDialog
    a = app()
    state = {}

    def press_cancel():
        dlg = next((w for w in qapp.topLevelWidgets() if isinstance(w, SettingsDialog) and w.isVisible()), None)
        state["found"] = dlg is not None
        state["hotkeys_suspended"] = a.hotkeys._thread is None   # released while the dialog records keys
        if dlg is not None:
            next(b for b in dlg.findChildren(QPushButton) if b.isVisible() and b.text() == "取消").click()

    QTimer.singleShot(800, press_cancel)
    a.open_settings()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    state["dialogs_left"] = sum(isinstance(w, SettingsDialog) for w in qapp.allWidgets())
    selection.set_clipboard_text("after cancel")
    keys("ctrl", "alt", "shift", "f7")                    # clipboard-translate hotkey from the earlier scenario
    ok = wait_until(lambda: a.window.isVisible() and a.window.input.toPlainText() == "after cancel", 4)
    a.window.hide()
    info = {**state, "hotkey_works_after_cancel": ok}
    assert state.get("found") and state.get("hotkeys_suspended") and ok and not state["dialogs_left"], info
    return info


@scenario("app_clipboard_translate_empty_clipboard")
def _():
    a = app()
    selection.restore_clipboard([])                       # empty clipboard
    a.capture.clipboard_translate()
    ok = wait_until(lambda: a.window.isVisible() and a.window.input.hasFocus(), 3)
    info = {"falls_back_to_input_translate": ok, "input": a.window.input.toPlainText()}
    a.window.hide()
    assert ok, info
    return info


@scenario("autostart_registry_roundtrip")
def _():
    import winreg

    from easydict_win.platform import autostart
    assert autostart.current_command() is None, "runner already has an autostart entry"
    try:
        autostart.sync(True)
        fresh = autostart.current_command()
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, autostart.VALUE_NAME, 0, winreg.REG_SZ, '"C:\\moved\\Easydict.exe" --background')
        autostart.sync(True)                               # stale path (moved portable folder) is rewritten
        repaired = autostart.current_command()
    finally:
        autostart.sync(False)
    info = {"registered": fresh == autostart.launch_command(), "stale_path_repaired": repaired == autostart.launch_command(),
            "removed": autostart.current_command() is None}
    assert all(info.values()), info
    return info


@scenario("app_history_window")
def _():
    # query -> star with Ctrl+D -> Ctrl+H opens the history -> double click a row queries it again
    a = app()
    a.input_translate()
    wait_until(lambda: foreground() == int(a.window.winId()), 3)
    a.window.query("history sample one")
    a.window.query("history sample two")
    pump(0.2)
    keys("ctrl", "d")
    starred = wait_until(lambda: a.window.favorite, 2)
    keys("ctrl", "h")
    opened = wait_until(lambda: a.history_window is not None and a.history_window.isVisible(), 3)
    hid_query = wait_until(lambda: not a.window.isVisible(), 2)
    win = a.history_window
    pump(0.3)
    rows = [(win.tree.topLevelItem(i).text(0), win.tree.topLevelItem(i).text(1))
            for i in range(win.tree.topLevelItemCount())]
    a.window.clear()
    item = win.tree.topLevelItem(1)                     # the older entry
    c = win.tree.viewport().mapToGlobal(win.tree.visualItemRect(item).center())
    double_click(c.x() + 60, c.y())
    requeried = wait_until(lambda: a.window.isVisible() and a.window.input.toPlainText() == "history sample one", 3)
    info = {"starred": starred, "history_opened": opened, "hid_query_window": hid_query,
            "rows": rows, "requeried_by_double_click": requeried,
            "db": (Path(CONFIG_DIR) / "history.db").exists()}
    win.close()
    a.window.hide()
    assert starred and opened and hid_query and requeried and info["db"], info
    assert rows[:2] == [("★", "history sample two"), ("☆", "history sample one")], info
    return info


@scenario("settings_pages_fit_in_both_languages")
def _():
    # Real fonts on a real desktop: no settings page may need a horizontal scroll bar
    # (English labels are longer; text would be cut off at the right edge).
    from PySide6.QtWidgets import QScrollArea, QTabWidget

    from easydict_win import i18n
    from easydict_win.ui.settings_dialog import SettingsDialog
    overflow, sizes = {}, {}
    try:
        for lang in ("zh", "en"):
            i18n.set_language(lang)
            dlg = SettingsDialog(store.settings)
            dlg.show()
            pump(0.3)
            sizes[lang] = (dlg.width(), dlg.height())
            tabs = dlg.findChildren(QTabWidget)[0]
            for index in range(tabs.count()):
                tabs.setCurrentIndex(index)
                for row in (range(dlg.services.service_list.count()) if index == 2 else [0]):
                    if index == 2:
                        dlg.services.service_list.setCurrentRow(row)
                    pump(0.02)
                    page = tabs.currentWidget()
                    for area in [page, *page.findChildren(QScrollArea)]:
                        if (isinstance(area, QScrollArea) and area.isVisible()
                                and area.horizontalScrollBar().maximum() > 0):
                            overflow[f"{lang}/{tabs.tabText(index)}/{row}"] = area.horizontalScrollBar().maximum()
            dlg.close()
            dlg.deleteLater()
    finally:
        i18n.set_language("zh")
    info = {"dialog_sizes": sizes, "overflow_px": overflow, "font": qapp.font().family()}
    assert not overflow, info
    return info


@scenario("secrets_encrypted_on_disk")
def _():
    # API keys are stored with DPAPI: unreadable in the file, transparent to the app
    secret = "sk-e2e-secret-值-0123456789"
    store.settings.set_service_option("openai", "api_key", secret)
    saved = store.save()
    text = store.path.read_text(encoding="utf-8")
    reloaded = ConfigStore(Path(CONFIG_DIR))
    info = {"saved": saved, "plain_in_file": secret in text, "marker_in_file": "dpapi:" in text,
            "reloaded_ok": reloaded.settings.service_option("openai", "api_key") == secret,
            "undecryptable": reloaded.undecryptable}
    store.settings.set_service_option("openai", "api_key", "")
    store.save()
    assert saved and not info["plain_in_file"] and info["marker_in_file"] and info["reloaded_ok"], info
    assert not reloaded.undecryptable, info
    return info


@scenario("no_first_imports_on_worker_threads")
def _():
    # hotkey and mouse-hook threads, selection capture, OCR and query workers all ran above
    assert not WORKER_IMPORTS, WORKER_IMPORTS
    return "none"


@scenario("app_quit")
def _():
    a = app()
    a.hotkeys.stop()
    a.selection_popup.watcher.stop()
    a.controller.shutdown()
    a.tray.hide()
    return "stopped"


# --------------------------------------------------------- single instance --
@scenario("single_instance_messaging")
def _():
    env = dict(os.environ, EASYDICT_CONFIG_DIR=tempfile.mkdtemp(prefix="easydict-si-"))
    exe = [sys.executable, "-m", "easydict_win"]
    first = subprocess.Popen(exe + ["--background"], cwd=ROOT, env=env)
    try:
        time.sleep(4)
        assert first.poll() is None, "first instance exited"
        second = subprocess.run(
            exe + ["--text", "hello"], cwd=ROOT, env=env, timeout=20,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert second.returncode == 0
        time.sleep(1)
        assert first.poll() is None, "first instance died after message"
        log = (Path(env["EASYDICT_CONFIG_DIR"]) / "logs" / "easydict.log").read_text(encoding="utf-8")
        assert "another instance is running" in second.stderr          # the sender handed it over (stderr only)
        assert "another instance is running" not in log                # secondary never opens the primary's log file
        assert "message from another instance: query" in log           # and the first instance got it
        return {"second_exit": second.returncode}
    finally:
        first.kill()


notepad.kill()
write_report()
ok = all(r["ok"] for r in results.values())
print(f"{sum(r['ok'] for r in results.values())}/{len(results)} scenarios passed", flush=True)
sys.exit(0 if ok else 1)
