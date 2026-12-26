# Win32 Integration & OCR

Read this document before changing Win32 integration (`easydict_win/platform/`), ctypes structs, global hooks,
clipboard/UIA selection capture, autostart, DPAPI secrets, primary-only logging, or OCR engines/layout.

## Win32 Integration

### ctypes & Struct Layout

- Always use fixed-width `ctypes` types (`c_uint32`, `c_int32`, custom `POINT`/`RECT`/`MONITORINFO`) in
  `ctypes.Structure._fields_`, never `wintypes.DWORD`/`LONG`/`POINT` (where `LONG` is 8 bytes on Linux).
  This keeps struct sizes (`sizeof(INPUT) == 40`, `sizeof(CURSORINFO) == 24`, `sizeof(MONITORINFO) == 40`
  on x64) testable on Linux. Enforced by `tests/test_invariants.py`.

### Mouse Input & Global Hotkeys

- **Never use a `WH_MOUSE_LL` hook with a Python callback.** Windows blocks every mouse event on the callback
  and the callback needs the GIL, so any busy GUI work (such as saving settings and re-polishing widgets in
  one C++ call) causes the cursor to stutter and jump. `mouse_hook` uses Raw Input (`RIDEV_INPUTSINK` on a
  message-only window): messages are posted asynchronously, `MSG.pt` carries the click position, and e2e
  `cursor_not_delayed_while_app_is_busy` verifies cursor latency from a separate process while the GUI holds
  the GIL.
- Raw Input allows only one target window per device class and process: a later registration silently steals
  mouse events. `mouse_hook.HookWatchdog` detects cursor movement with no arrived events and re-registers
  (rate-limited because `SetCursorPos` moves the cursor without input); stopping a watcher unregisters only if
  it is still the target.
- In `MouseSelectionWatcher._run`, always read `read_raw_mouse(msg.lParam)` **before** calling
  `DispatchMessageW` (`DefWindowProc` frees the raw input handle). In `check_alive()`, read `_events[0]`
  **before** `QCursor.pos()` to avoid false-positive reinstall races.
- Mouse gestures are evaluated against the window under the cursor (`root_window_at`, returning
  `(hwnd, rect, pid)`), not the foreground window. Clicks outside the client area (title bar/borders), inside
  borderless fullscreen windows (`is_fullscreen_window`), or belonging to `Settings.popup_ignored_apps` are
  ignored.
- Default hotkeys use `Ctrl+Alt+...`, not macOS-style `Alt+letter` (which collides with Alt+D, Alt+F, and
  WeChat Alt+A).
- In `HotkeyManager._run`, call `PeekMessageW(..., PM_NOREMOVE)` **before** setting `ready` and publishing
  `_thread_id`: Windows creates a thread's message queue lazily, so `PostThreadMessageW(WM_QUIT)` from
  `stop()` fails if sent before the queue exists. `parse_hotkey` must preserve mappings for Qt's shifted US
  symbols (`Ctrl+Shift+!` -> `1`), `Backtab` -> `Tab`, and the `Num+` keypad prefix.
- Registered Win32 global hotkeys are swallowed system-wide before reaching Qt widgets: `open_settings()` must
  call `hotkeys.stop()` before `dlg.exec()` and re-register in `finally` on cancel (or via `apply_settings()`
  on save) so `QKeySequenceEdit` can capture existing shortcuts.

### Selection Capture & Clipboard

- Selection capture tries Windows UI Automation first (`selection.get_selected_text_uia()` via direct ctypes
  COM vtable calls to `IUIAutomation::GetFocusedElement` -> `TextPattern.GetSelection`), walking up to 4
  `ControlViewWalker` ancestors without touching the clipboard:
  - Always instantiate **`CLSID_CUIAutomation8`** (`{E22AD333-B25F-460C-83D0-0581107395C9}`) first and fall
    back to `CLSID_CUIAutomation` only on failure: `CLSID_CUIAutomation` uses Win7-compatible proxy behavior
    where classic Win32 `Edit` returns `S_OK` + `NULL` for `UIA_TextPatternId`, whereas `CLSID_CUIAutomation8`
    exposes `TextPattern` natively (also tries `UIA_TextPattern2Id`).
  - Password fields (`get_CurrentIsPassword`) set thread-local `_uia_state.password_blocked` so
    `get_selected_text()` returns `""` immediately without falling back to `Ctrl+C`.
  - When UIA confirms a supported `TextPattern` with empty selection (`_uia_state.text_pattern_empty`) inside
    a terminal (`is_terminal_window()`), `get_selected_text()` skips `Ctrl+C` fallback to avoid sending
    `SIGINT`.
- Clipboard fallback backs up the clipboard -> simulates `Ctrl+C` -> polls clipboard sequence number -> reads
  -> restores. If backup fails or exceeds the size cap, `backup_clipboard()` returns `None` and the clipboard
  **must not** be restored (restoring would wipe user data).
- `restore_clipboard(..., exclude_from_history=True)` must strip existing `CanIncludeInClipboardHistory`
  entries before appending `0` (Edge/Terminal store `1`), skip private/GDI/OLE/virtual formats, and pass
  `GMEM_ZEROINIT` for zero-length blobs. `get_clipboard_text()` must bound `ctypes.wstring_at` by `GlobalSize`.

### Registry Autostart, DPAPI, Console Encoding & Logging

- `HKCU\...\CurrentVersion\Run` may not exist on a fresh user profile (true on the CI runner): write with
  `winreg.CreateKeyEx`, never `OpenKey`.
- `autostart.launch_command()` uses `pythonw.exe` + `scripts/run_easydict.py` (which inserts the repo root
  into `sys.path`) for source checkouts rather than `python -m easydict_win`, because login autostart runs
  without the repo CWD. `autostart.sync()` runs on startup to rewrite stale registry paths when a portable
  install folder is moved.
- **`dpapi._ENTROPY` (`b"Easydict for Windows config v1"`) is immutable across versions**: changing it breaks
  decryption of every existing user's saved API keys. `dpapi._make_blob()` must keep the ctypes string buffer
  alive alongside `_Blob` until `CryptProtectData`/`CryptUnprotectData` returns, and `LocalFree` must free
  `out.pbData`.
- Windows consoles default to `cp1252`: any code printing Chinese to stdout/stderr (including `setup_logging`,
  `selftest`, `e2e_windows.py`, and inline `shell: python` steps in `.github/workflows/ci.yml`) must
  reconfigure streams to UTF-8.
- **Primary-only rotating log file**: `main()` starts with `setup_logging(..., file_logging=False)` and calls
  `enable_file_logging()` only after acquiring `QLockFile`, so secondary CLI/IPC invocations log to stderr
  only and never open `easydict.log` (preventing Windows `PermissionError` on log rotation and cross-process
  races). The same goes for `enable_crash_log()` (`faulthandler` -> `logs/crash.log`, moved into the log at the
  next start). On Windows it also records native exceptions that COM handles itself, so an entry is not always
  a crash, and it must dump only the current thread because the others keep running.

## OCR

### Engine Selection, Models & Options

- Implementation is split across `ocr_windows.py` (Windows.Media.Ocr), `ocr_rapid.py` (RapidOCRLite ctypes +
  handle lifecycle), `text_layout.py` (paragraph merging / soft-break joining), and facade `ocr.py` (which
  re-exports the public API).
- **RapidOCRLite** native C ABI (`rapidocrlite.dll` 3.3 MB / `librapidocrlite.so` 4.8 MB, Apache-2.0, zero
  Python ML dependencies) with PP-OCRv6 `det_tiny` (1.74 MB) + `rec_small` (20.25 MB) + `ppocrv6_dict.txt`
  (0.07 MB) is the default engine. It reads `QImage.Format_RGB888` directly without a PNG roundtrip when
  `recognize()` receives a `QImage` (or decodes PNG bytes via `QImage`).
  - `ocr.ocr_order()` puts RapidOCR first when every user language is in `RAPIDOCR_LANGS` (Chinese, English,
    Japanese, Latin-script languages -- not Korean or Cyrillic), else Windows OCR first, falling back to the
    other engine on error.
  - **Do not downgrade `rec_small` to `rec_tiny`**: benchmarked `rec_tiny` drops Japanese kana and degrades
    Traditional Chinese and small symbols; `det_tiny` + `rec_small` matched `det_small` + `rec_small` 100%
    while running faster with less RAM.
- Tuned RapidOCRLite parameters: `det_limit_type=0` (`max`, long side) with `RAPIDOCR_DET_LIMIT_SIDE = 1600`
  (`min`/736 blew wide strips up ~10x; 960 lost small text), `det_use_dilation=1`, `RAPIDOCR_TEXT_SCORE = 0.5`
  filtering in Python (C API returns unfiltered boxes), and `use_cls = 0` (desktop screenshots are upright,
  and the PP-OCRv4 angle classifier falsely flipped upright 14px English lines 180 degrees).
- OCR assets are gitignored (`easydict_win/resources/ocr/`) and fetched with SHA256 verification via
  `python scripts/fetch_ocr_assets.py` (cached in CI, required by `easydict.spec`). The fetch script supports
  `win32/amd64` and `linux/x86_64` only; real-model tests call `_require_rapidocr_assets()` in
  `tests/test_platform.py` (skips locally when absent, fails in `CI`).
- Windows OCR language selection (`ocr.choose_ocr_language([first, second], installed)`) prefers an installed
  CJK recognizer (which also reads Latin), else the first installed match, else the Windows profile language.
  The settings list only shows recognizers installed on the system.

### Threading, Lifecycle, Path Encoding & Image Prep

- `TextCapture._ocr_image` (`capture.py`) calls `ocr.preload()` on the GUI thread (loading the C library, Qt image/buffer/
  painter types, and `asyncio.windows_events` on Windows) and passes the raw `QImage` to the worker thread,
  which flattens/scales and loads ONNX models lazily with **zero** first-imports on the worker (audited by
  `tests/scripts/ocr_worker_imports.py`).
- Idle auto-unload (`RAPIDOCR_IDLE_UNLOAD_S = 300.0`) calls `rpocr_destroy` after 5 minutes without OCR
  activity and reloads transparently on the next call. `app._cleanup()` calls `ocr.unload_rapidocr()`, and
  `main()` calls `ocr.shutdown_rapidocr()` on final process exit so background OCR threads cannot reload the
  C++ handle during interpreter teardown.
- Tests covering idle unload must shorten `RAPIDOCR_IDLE_UNLOAD_S` **only while polling for unload**: any
  assertion that the handle stays loaded after `warm_up_rapidocr()` or `recognize()` needs the long timeout,
  or a slow Windows CI runner lets the re-armed timer fire before the assertion executes.
- RapidOCRLite's C++ loader uses `std::ifstream(const char*)` (Windows ANSI `mbcs`, not UTF-8):
  `ocr_rapid._c_path()` resolves non-ASCII Windows paths via `GetShortPathNameW` (8.3 ASCII short path) first,
  then strict `mbcs`, then UTF-8 fallback.
- Transparent RGBA images (e.g. clipboard PNGs) turn black-on-black unless flattened onto white first
  (`ocr.prepare_image` / `app.image_to_png`). Windows OCR rejects sides above `OcrEngine.max_image_dimension`
  (4096 on older Win10 builds), applied lazily inside `ocr.recognize()` without running `prepare_image()`
  twice (double-calling previously upscaled tiny captures to 4x).

### Text Layout & Test Rendering

- Paragraph merging (`merge_lines`) and soft-break joining (`join_soft_breaks`) live in `text_layout.py`
  (re-exported by `ocr.py`; real recognizer geometry checked by e2e `ocr_merges_wrapped_lines`). Boxes hug
  glyphs so gaps/heights vary line to line; the longest line always "reaches" the right edge, hence
  `margin_known`.
- Per-line accumulation over OCR output must stay $O(N)$ (`join_soft_breaks` and `merge_lines` append to a
  `list[str]` and inspect only `_tail()`). Performance regression tests must be sized to finish on the slow
  implementation.
- Always write Unicode character ranges in regexes as `\uXXXX` escapes, never literal characters: a literal
  U+F900 was previously normalized to U+8C48, silently widening the CJK class to include Hangul and stripping
  spaces from Korean text.
- Render synthetic OCR test images with `QPainter.drawText` using measured widths, not an unpolished
  `QLabel` sized by `adjustSize()` (stylesheet padding before polishing clips text, mimicking an OCR failure).
