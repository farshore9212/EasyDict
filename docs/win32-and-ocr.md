# Win32 Integration & OCR

Read this before changing `easydict_win/platform/`, `capture.py`, `selection_popup.py` or `logs.py`.

## Win32

- In `ctypes.Structure` use fixed-width types, never `wintypes.DWORD` / `LONG` / `POINT`: their size differs on
  Linux, where the layouts are tested.
- **Raw Input** has one target window per device class and process: a second registration silently takes the mouse
  away. `HookWatchdog` notices and registers again. Read the event (`read_raw_mouse`) before `DispatchMessageW`,
  which frees it. The e2e scenario `cursor_not_delayed_while_app_is_busy` guards the cursor latency.
- **`HotkeyManager._run`** must call `PeekMessageW(..., PM_NOREMOVE)` before it publishes `_thread_id` and sets
  `ready`: Windows creates a thread's message queue lazily, and `stop()` would post `WM_QUIT` into nothing.
- Registered hotkeys never reach Qt widgets, so they are off while the settings dialog records shortcuts.
- **UI Automation**: create `CLSID_CUIAutomation8` first. The older `CLSID_CUIAutomation` reports success without a
  text pattern for classic Win32 edit controls.
- `restore_clipboard(..., exclude_from_history=True)` must remove an existing `CanIncludeInClipboardHistory` before
  it adds its own: Edge and Terminal store `1`. Limit `ctypes.wstring_at` to `GlobalSize`.
- Autostart at login runs without the repo as working directory: a source checkout starts through
  `scripts/run_easydict.py`, not `python -m easydict_win`.
- **Consoles default to cp1252**: code that prints Chinese (scripts, inline `shell: python` steps in `ci.yml`) must
  reconfigure its streams first.
- **Only the instance that holds the `QLockFile` opens `easydict.log` and `crash.log`**: a second process holding the
  file breaks log rotation on Windows.
- `crash.log` also records native exceptions that COM handles itself, so an entry is not always a crash.

## OCR

- **Keep `det_tiny` + `rec_small`.** `rec_tiny` drops Japanese kana and is worse on Traditional Chinese and symbols;
  `det_small` is no better. The other parameters in `ocr_rapid.py` are measured too (reasons next to them).
- RapidOCR goes first when it reads all of the user's languages (`RAPIDOCR_LANGS`: not Korean or Cyrillic),
  otherwise Windows OCR; the other one is the fallback.
- The assets in `easydict_win/resources/ocr/` are not in git, and `scripts/fetch_ocr_assets.py` supports only
  `win32/amd64` and `linux/x86_64`. Real-model tests are skipped without them, but fail in CI. On macOS the `rapidocr`
  check of `--selftest` therefore fails.
- The C++ loader takes ANSI paths, not UTF-8: pass file names through `ocr_rapid._c_path()`.
- Prepare an image once (`prepare_image()`: white background, scaling). Doing it twice enlarged small captures 4x.
- Work over OCR lines must stay linear: accumulate in a list and look only at `_tail()`.
- Write Unicode ranges in regexes as `\uXXXX` escapes. A literal U+F900 was once normalized to U+8C48, which put
  Hangul into the CJK class and removed the spaces from Korean text.

## Tests

- Shorten `RAPIDOCR_IDLE_UNLOAD_S` only while waiting for the unload. With a short timeout, any "still loaded"
  assertion fails on a slow runner.
- Draw OCR test images with `QPainter.drawText` and measured widths. A `QLabel` clips text before it is polished,
  which looks like an OCR error.
- Size performance tests so that the slow implementation also finishes.
