# Gotchas: Qt/UI, Win32, OCR, services, streaming cost, packaging

Area-specific gotchas: every agent must read the matching group below **before** changing code in that
area (`AGENTS.md` -> "Area gotchas" lists which files belong to which group). Add new gotchas for an area
to its group here; a new group needs a pointer line in `AGENTS.md` with the same name
(`tests/test_agent_docs.py` checks this).

## Qt and UI

- Don't name Qt dynamic properties after built-in ones: `setProperty("iconSize", …)` on a button
  collided with `QAbstractButton.iconSize` and crashed startup. Custom ones use the `ed` prefix.
- PySide6 stubs are wrong in places: `QImage.save(device, "PNG")` needs a `str` format at runtime although
  the stub says `bytes` (kept with a commented `type: ignore`). Verify such "fixes" by running them.
- AI results render as Markdown (`ResultCard(markdown=True)`); `markdown_with_line_breaks` adds hard
  breaks so line-oriented answers survive, but never inside lists: Qt turns a hard break in a list item
  into a separately numbered block. Inline `<br>` is worse (Qt drops text after it).
- Qt's Markdown importer interprets raw HTML: `<input>` / `List<String>` in model output vanished and
  swallowed the rest of the text. `result_card._neutralize_markup` escapes `<` (and `![`) outside code
  spans/fences before rendering; keep that in front of any new Markdown path.
- `WA_TranslucentBackground` can't be toggled after the native window exists, so `QueryWindow` decides
  painted vs. native (Win11 DWM) frame in `__init__` via `win32.supports_native_corners()`.
- Auto window height is driven by `LayoutRequest` events (event filter on the result list and root);
  only user drags (not `_resize_programmatically`) change `_height_cap`, which is what gets saved. The
  size grip's press state (`_grip_held`) is tracked so a drag still counts while a layout-driven fit
  (`_fit_pending`) is queued.
- In-app shortcuts live in one table, `ui/query_window.py:IN_APP_SHORTCUTS` (bindings + settings list).
- An *active* query window is hidden only by losing activation; the mouse-hook "outside click" path is for
  a window shown without activation. Otherwise clicking an IME candidate list hides the window mid-typing.
- `theme.py` sets `* { color: {p.text}; }` globally: any top-level widget (`#HistoryWindow`, etc.) or item
  view (`QTreeWidget`, `QHeaderView`) omitted from QSS becomes unreadable when the app theme differs from
  the OS theme.
- `ResultCard.content` is `_ResultView(QTextBrowser)` (not `QLabel`) with scrollbars off; in Qt 6,
  `QAbstractScrollArea::event` accepts `QEvent::Wheel` even when `wheelEvent()` calls `e.ignore()`, so
  `_ResultView` ignores `QEvent::Wheel` in `event()` and `viewportEvent()` (returning `False`) as well as
  `wheelEvent()` so mouse-wheel scrolling passes through to `QueryWindow.results_scroll`. Also guard
  `doc.setTextWidth(w)` with `if doc.textWidth() != float(w)` and cache `(doc_rev, w) -> height`, because
  redundant calls with the same width still run layout work. Keep `_scratch` link stylesheet synced with
  `document()` (`set_link_color`), and normalize `\r\n`/`\r` before fence scanning (`ui/markdown_fmt.py`)
  so CRLF code fences always close and never suppress markup neutralization.
- `HistoryWindow.refresh_if_visible()` uses a **leading + trailing** 100 ms throttle (first live signal
  refreshes synchronously, bursts within 100 ms coalesce into one trailing refresh) so live updates stay
  responsive without rebuilding the tree on every concurrent service signal. `open_history()` hides
  `QueryWindow` (or temporarily demotes its topmost flag when pinned) and restores topmost when
  `HistoryWindow` closes or `QueryWindow` is shown again.
- `ServiceEditor.run_test()` uses a dedicated cancel button next to the disabled Test button (avoiding a
  click race when a test finishes right before clicking Cancel) and preserves `_test_done(msg, ok, seq=None)`'s
  2-argument compatibility.
- English labels are much longer than the Chinese ones and check boxes cannot wrap: keep them short, give
  hint labels `setWordWrap(True)`; service forms use `WrapLongRows`.

## Win32 integration

- ctypes structs passed to Win32 use fixed-width types (`c_uint32` etc., including our own `POINT`/`RECT`/
  `MONITORINFO`), not `wintypes.DWORD/LONG/POINT`, which are 8 bytes per `LONG` on Linux — keeps struct sizes
  (`sizeof(INPUT) == 40`, `sizeof(CURSORINFO) == 24`, `sizeof(MONITORINFO) == 40` on x64) testable everywhere.
- **Never use a `WH_MOUSE_LL` hook with a Python callback.** Windows waits for the callback on every mouse
  event and the callback needs the GIL, so whenever the app was busy (saving the settings re-polishes every
  widget in one C++ call that holds the GIL) the cursor stuttered and jumped. `mouse_hook` reads the
  buttons with Raw Input (`RIDEV_INPUTSINK` on a message-only window): posted messages, so being late only
  delays the gesture, and `MSG.pt` still says where the click was. e2e `cursor_not_delayed_while_app_is_busy`
  measures the cursor latency from a separate process while the GUI thread holds the GIL.
- Raw input has one target window per device class and process: a later registration silently takes the
  mouse away. `mouse_hook.HookWatchdog` (cursor moved but no events arrived) registers again, rate limited
  because the cursor also moves without input (`SetCursorPos`); a stopping watcher unregisters only if it
  is still the target. Gestures are judged against the window under the cursor (`root_window_at`, which
  returns `(hwnd, rect, pid)`), not the foreground window, and presses outside the client area (title
  bar/borders), fullscreen windows (`is_fullscreen_window`), and `Settings.popup_ignored_apps` are ignored.
- Selection capture tries Windows UI Automation first (`selection.get_selected_text_uia()` via direct
  ctypes COM vtable calls to `IUIAutomation::GetFocusedElement` → `TextPattern.GetSelection`, walking up
  to 4 `ControlViewWalker` ancestors and skipping password fields via `get_CurrentIsPassword` — setting
  thread-local `_uia_state.password_blocked` so `get_selected_text()` returns `""` immediately without
  falling back to `Ctrl+C`), which reads selected text without touching the clipboard. Always create
  **`CLSID_CUIAutomation8`** (`{E22AD333-B25F-460C-83D0-0581107395C9}`) first and fall back to
  `CLSID_CUIAutomation` only on failure: `CLSID_CUIAutomation` uses Win7-compatible proxy behavior where
  classic Win32 `Edit` returns `S_OK` + `NULL` for `UIA_TextPatternId`, whereas `CLSID_CUIAutomation8`
  exposes `TextPattern` natively (verified on Windows CI against Notepad; also tries `UIA_TextPattern2Id`).
  When UIA confirms a supported `TextPattern` with empty selection (`_uia_state.text_pattern_empty`) inside
  a terminal (`is_terminal_window()`), `get_selected_text()` skips the `Ctrl+C` fallback to avoid sending
  `SIGINT`. When UIA returns nothing on other apps, it falls back to back up clipboard → simulate Ctrl+C →
  poll clipboard sequence number → read → restore. If backup fails or is too large, `backup_clipboard()`
  returns `None` and the clipboard must not be restored (restoring would wipe user data).
- `restore_clipboard(..., exclude_from_history=True)` must strip existing `CanIncludeInClipboardHistory`
  entries before appending `0` (Edge/Terminal store `1`), skip private/GDI/OLE/virtual formats, pass
  `GMEM_ZEROINIT` for zero-length blobs, and `get_clipboard_text()` must bound `ctypes.wstring_at` by `GlobalSize`.
- Default hotkeys are `Ctrl+Alt+…`, not macOS-style `Alt+letter` (which steals Alt+D/Alt+F/WeChat Alt+A).
- `HKCU\...\CurrentVersion\Run` may not exist on a fresh profile (true on the CI runner): write with
  `winreg.CreateKeyEx`, not `OpenKey`.
- Windows consoles default to cp1252: anything printing Chinese to stdout/stderr must reconfigure the
  stream (see `setup_logging`, `selftest`, `e2e_windows.py`). This includes inline `shell: python` steps
  in `ci.yml` on the Windows runner: printing the Chinese release notes failed the first v0.2.0 release.
- **Primary-only rotating log file**: `main()` starts with `setup_logging(..., file_logging=False)` and
  calls `enable_file_logging()` only after acquiring `QLockFile`, so secondary CLI/IPC invocations never
  open `easydict.log` (preventing Windows `PermissionError` on log rotation and cross-process log races).

## OCR

- OCR implementation is split into `platform/ocr_windows.py` (Windows.Media.Ocr), `platform/ocr_rapid.py`
  (RapidOCRLite ctypes + handle lifecycle), `platform/text_layout.py` (paragraph merging/soft-break joining),
  and the facade `platform/ocr.py` (which re-exports the public surface).
- OCR engines: native **RapidOCRLite** C ABI (`rapidocrlite.dll` 3.3 MB / `librapidocrlite.so` 4.8 MB,
  Apache-2.0, zero Python ML deps; reads `QImage.Format_RGB888` directly with zero PNG roundtrip when
  `recognize()` is passed a `QImage`, or decodes PNG bytes via `QImage`) with PP-OCRv6 `det_tiny`
  (1.74 MB) + `rec_small` (20.25 MB) + `ppocrv6_dict.txt` (0.07 MB) is the default;
  `ocr.ocr_order()` puts it first when every language the user reads is in `RAPIDOCR_LANGS` (Chinese,
  English, Japanese, Latin-script languages -- not Korean or Cyrillic, verified by rendering samples),
  else Windows OCR first. The other engine is the fallback when one raises.
  (Do not downgrade `rec_small` to `rec_tiny`: benchmarked `rec_tiny` drops Japanese kana and degrades
  Traditional Chinese / small symbols; `det_tiny` + `rec_small` matched `det_small` + `rec_small` 100%
  while running faster and using less RAM.)
- RapidOCRLite options: `det_limit_type=0` (`max`, long side) with `RAPIDOCR_DET_LIMIT_SIDE = 1600`
  (min/736 blew wide strips up ~10x; 960 lost small text), `det_use_dilation=1`, `RAPIDOCR_TEXT_SCORE = 0.5`
  filtering in Python (C API returns unfiltered boxes), and `use_cls = 0` (desktop screenshots are upright,
  and the PP-OCRv4 angle classifier falsely flipped upright 14px English lines by 180°). When testing OCR,
  render samples by painting (`QPainter.drawText` with measured width): a `QLabel` with stylesheet padding
  sized by `adjustSize()` before polishing cut the text off, which looked exactly like an OCR bug.
- RapidOCRLite runs purely in C++ via `ctypes` + `QImage`, so `EasydictApp._ocr_image` only calls
  `ocr.preload()` on the GUI thread (loading the tiny C library + importing Qt image/buffer/painter types +
  `asyncio.windows_events` on Windows) and passes the raw `QImage` to the worker thread, which flattens/scales
  and loads ONNX models lazily without blocking the UI and with **zero** first-imports on the worker
  (`tests/scripts/ocr_worker_imports.py` audits this). Idle memory auto-unload (`RAPIDOCR_IDLE_UNLOAD_S = 300.0`)
  destroys the C handle (`rpocr_destroy`) after 5 minutes without OCR activity and reloads transparently on
  the next call; `app._cleanup()` calls `ocr.unload_rapidocr()`, and `main()` calls `ocr.shutdown_rapidocr()`
  on final process exit so background OCR threads cannot reload the C++ handle during interpreter teardown.
- RapidOCRLite's C++ loader uses `std::ifstream(const char*)` (Windows ANSI code page `mbcs`, not UTF-8):
  `ocr_rapid._c_path()` converts non-ASCII Windows paths via `GetShortPathNameW` (8.3 ASCII short path) first,
  then strict `mbcs`, then UTF-8 fallback.
- OCR assets are gitignored (`easydict_win/resources/ocr/`) and fetched with SHA256 verification by
  `python scripts/fetch_ocr_assets.py` (cached in CI with `actions/cache@v4`, required by `easydict.spec`).
  The script only knows `win32/amd64` and `linux/x86_64` (macOS cannot fetch them), so the real-model tests
  call `_require_rapidocr_assets()` in `tests/test_platform.py`: skip locally, but fail when `CI` is set.
- OCR language: `ocr.choose_ocr_language([first, second], installed)` prefers an installed CJK
  recognizer (it also reads Latin), else the first installed match, else the Windows profile language.
  It only applies to Windows OCR, whose list shows only recognizers installed on the system.
- OCR paragraph merging (`merge_lines`) and soft-break joining (`join_soft_breaks`) live in the pure
  module `platform/text_layout.py` and are re-exported from `platform/ocr.py` (unit tested with synthetic
  boxes; real recognizer geometry is checked by e2e `ocr_merges_wrapped_lines`). Boxes hug the glyphs, so
  gaps and heights vary line to line; the longest line always "reaches" the right edge, hence `margin_known`.
- Code that runs once per OCR line on the accumulated text must stay $O(N)$ (`join_soft_breaks` and
  `merge_lines` accumulate chunks in a `list[str]` and inspect only `_tail()`). Performance tests must be
  sized to *finish* on the slow code.
- Transparent RGBA images (e.g. clipboard PNGs) turn black-on-black in OCR unless flattened onto white
  first (`ocr.prepare_image` / `app.image_to_png`), and Windows OCR rejects sides over
  `OcrEngine.max_image_dimension` (4096 on older Win10 builds), applied lazily inside `ocr.recognize()`
  without running `prepare_image()` twice (which previously double-upscaled tiny captures to 4x).
- Write Unicode ranges in regexes as `\uXXXX` escapes, not literal characters: a literal U+F900 had been
  normalised to U+8C48, which silently widened the "CJK" class to include Hangul (Korean lost its spaces).
- Tests of the RapidOCR idle unload shorten `RAPIDOCR_IDLE_UNLOAD_S` only while polling for the unload:
  any assertion that the handle is still loaded (after `warm_up_rapidocr()` or `recognize()`) needs the long
  timeout, or a slow Windows runner lets the re-armed timer fire before the assertion runs.

## Services, settings and history

- **Async network engine (`net.py` + `query.py` + `services/`)**: all built-in services implement native
  `async def aquery()` alongside `@builtin_sync_query def query()` (shared helpers, zero duplicated logic)
  and run on `QueryController`'s single `AsyncLoopThread` (`query-io`) with a shared `httpx.AsyncClient`;
  sync-only or monkeypatched services fall back automatically to `WorkerPool`. `net.preload_async_http()`
  preloads `asyncio`/`anyio`/`httpcore._async`/`socksio` on the GUI thread and caches `httpcore`'s
  `current_async_library` to `"asyncio"` when `sniffio` is absent (without this, `httpcore 1.0.9` re-imports
  missing `sniffio` on every lock/backend init and trips the zero-worker-import audit). For sync callers,
  `services/base.py:abort_sync_response()` uses `sock.shutdown(SHUT_RDWR)` (plus raw `sock.close()` on
  Windows, where Winsock2 `shutdown(SD_BOTH)` does not reliably wake a blocked `recv()`) rather than
  cross-thread `resp.close()`, avoiding `httpcore` stream/pool state-machine races.
- `ClaudeService` calls the Anthropic Messages SSE API directly over the shared `httpx` client (`ctx.http`
  + `iter_sse()`/`aiter_sse()`), with no `anthropic` SDK or `httpx2` dependency. Explicit proxies configured
  in settings automatically bypass loopback hosts (`localhost`, `127.0.0.1`, `[::1]`) via
  `net.loopback_bypass_mounts()` / `net.async_loopback_bypass_mounts()` so local LLMs (Ollama / LM Studio)
  work alongside proxies.
- HTTP libraries log every request URL at INFO, and GET-based services carry the user's text in the URL:
  `app.quiet_network_loggers()` keeps `httpx/httpcore` at WARNING unless `--verbose`.
  Never put secrets in URLs (Google's official API key goes in the `X-goog-api-key` header).
- `ServiceEditor` instances inside `SettingsDialog` are created lazily (`_LazyEditors`) as the user selects
  services, keeping dialog startup fast. `ServiceEditor.apply()` stores only options that differ from the
  field default, and `services.normalize_options()` drops stored values equal to a current or retired
  default on load (`RETIRED_DEFAULTS`): when a provider retires a default model, change the default and add
  the old name there -- otherwise everyone who ever pressed Save keeps the dead model.
- `ConfigStore.load()` retries transient `PermissionError` (up to 3 times) and leaves `config.json` intact
  on `OSError`, only moving to `.json.bak` on `(UnicodeDecodeError, json.JSONDecodeError)`. On POSIX
  (`os.name != "nt"`), `ConfigStore.save()` writes `config.json` with `0o600` mode.
- `QueryController` caches recent service results in memory (LRU 256, TTL 300 s); `force=True` (retry),
  `bypass_cache=True` (`requery()`, preserved across target-flipping `_maybe_redetect`), and saving
  query-relevant settings (`clear_cache()`) bypass/clear it. Keep `run_service(sid, force=False)`'s
  2-argument signature intact because tests and e2e monkeypatch it.
- LLM model names go stale within months (DeepSeek retired `deepseek-chat`, Gemini 2.5 was shut down):
  check the providers' docs instead of trusting memory, and keep the model field an editable combo.
  Reasoning models reject `temperature` and think slowly by default (`reasoning_effort`, DeepSeek `thinking`).
- Error responses are often HTML pages (Google's "Sorry..." anti-abuse page, a relay's 502 page): build
  messages with `base.error_detail()`/`aerror_detail()` (keeps only `<title>` / a JSON message, max 200 chars),
  never the raw body. Google's free endpoint answers 429/403 with that page when the network's exit IP (often
  a shared proxy/VPN node) looks like a bot: explain it and point to other nodes, the official API key or
  other services -- do not route around it with other endpoints or scraped tokens.
- History uses SQLite WAL mode (`PRAGMA journal_mode=WAL`, `synchronous=NORMAL`), an external-content FTS5
  `trigram` table (`history_fts`, auto-rebuilt for legacy DBs; queries `< 3` chars, containing `\x00`, or
  raising `sqlite3.OperationalError` fall back to `LIKE`), a partial index + cached non-favorite count to
  avoid `COUNT(*)` scans, and batched start/favorite transactions.
  Rows are deleted automatically only through `discard_unused()` (never a starred entry; automatic target-flipping
  re-dispatch passes `discard_answered=True` to drop the wrong-target fresh row); everything the query window
  calls on the recorder must swallow `sqlite3.Error`.

## Streaming cost

- `ResultCard.content` (`_ResultView(QTextBrowser)`) renders streamed Markdown incrementally: completed
  top-level blocks before a safe blank-line boundary are committed once into the `QTextDocument` via a
  sentinel-block `QTextDocumentFragment` (so headings, lists and tables preserve their block formats), and
  subsequent partials only replace the trailing block (~1.35 ms/update on an 18K-char answer vs ~134 ms with
  `QLabel`). When `set_result()` arrives after streaming without Markdown reference definitions, it finishes
  incrementally (`finish_streaming()`, or 0 ms no-op if unchanged) to avoid a full final re-parse and keep
  the user's text selection; `set_palette()` resets streaming so theme changes re-color links cleanly.
  `ResultCard.set_partial` still coalesces and paces updates by `PARTIAL_PACING` x measured cost
  as a safety net for single unbreakable blocks (e.g. a giant code fence). Do not time UI work with
  `QAbstractEventDispatcher.aboutToBlock`: the glib dispatcher (Linux) emits it while events are still
  pending, Windows only right before it waits.
- Work per streamed delta must not rescan the accumulated text. A thinking model shows nothing for a long
  time, so `QueryContext.partial_ready()` stays true (no partial was sent) and the throttle never applied:
  joining + `strip_reasoning` per delta cost 3.4 s of GIL-holding CPU for a 40K-character `<think>` block.
  `llm.ReasoningFilter` looks at each delta once; it is property-tested to equal `strip_reasoning` on every
  prefix (`text()`), and `visible()` stays empty while the text may still be an opening tag.
- `langdetect.detect` runs on the GUI thread for every query and is linear in the length (1M characters:
  0.7 s): it examines at most `DETECT_SAMPLE` characters, half from each end, with an ASCII fast path.

## Packaging and release

- The packaged app must not contain dev tools or Python ML stacks: PyInstaller follows optional imports
  from the build environment (httpx CLI -> rich/pygments -> Pillow, setuptools, mypy helpers); see
  `excludes` in `easydict.spec` (which excludes `PIL`, `numpy`, `yaml`, `cv2`, `onnxruntime`, `rapidocr`,
  etc. — native RapidOCRLite needs none of them).
- RapidOCRLite in the bundle: `easydict.spec` verifies `easydict_win/resources/ocr/` contains
  `rapidocrlite.dll` (imports `KERNEL32.dll` only) + the 3 PP-OCRv6 model/dict files before building, and
  explicitly bundles only those exact Windows files (+ optional `LICENSE-rapidocrlite.txt`, app icons, and
  the 4 pre-rendered QSS arrow SVGs in `resources/icons/`) so Linux `.so` binaries or stray files never ship.
  The packaged selftest's critical `rapidocr` check reads Chinese without network and verifies `unload_rapidocr()`.
- Bundle trimming (`easydict.spec`, `_DROP_*`): the FFmpeg multimedia plugin links against Qt6Quick/Qt6Qml
  (removing them made `QMediaPlayer` report `NoMedia` without any error). Before dropping anything else,
  the packaged selftest's `media`/`tts`/`qt_translation` checks and `scripts/check_bundle.py` must stay green.
- `installer.iss` stops any running installed copy both before upgrade (`[Code] PrepareToInstall`) and during
  uninstall (`[UninstallRun]`): both run `Easydict.exe --quit` first for a clean shutdown/WAL flush, then
  wait briefly and fall back to PowerShell `Stop-Process -Force` scoped to `(Get-Location).ProviderPath`
  (passed via `WorkingDir`, never interpolating `{app}` into `-Command` or using `-like` wildcards).

## UI language (i18n)

- `tr()` runs on worker threads (service errors), so `locale_en` is imported with `i18n`, not lazily.
  Code inside a function that runs at import time (`make_fields()` via `__init_subclass__`) needs `N_`,
  not `tr`: the language is not chosen yet.
- `tr` is the translation function everywhere: do not use it as a loop/variable name (a `for tr in ...` in a
  parser shadowed it and raised `UnboundLocalError` only on the paths that translate).
