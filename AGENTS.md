# AGENTS.md

Repository guide for AI coding agents (ChatGPT/Codex, Claude Code, Antigravity/Gemini, etc.)
and human contributors. This file is the **single source of truth** for project rules, commands,
architecture, and pitfalls. (`CLAUDE.md` and `GEMINI.md` are thin pointers to this file; do not
duplicate rules there.)

## Cross-Agent Handoff Protocol

This repository is worked on across multiple AI coding tools. To keep handoffs seamless:

- **On session start**: read `AGENTS.md`, read `HANDOFF.md`, and check recent commits
  (`git log -n 10 --oneline`) plus `git status`.
- **Before finishing or handing off**:
  1. Run the relevant checks (`ruff`, `mypy`, `pytest`) and note exact pass/fail status (and
     whether Windows CI has run on the latest push).
  2. Update `HANDOFF.md` concisely: current goal/progress, key decisions & rejected approaches,
     verification status, and next steps or open risks. Replace outdated status instead of letting
     the file grow unbounded.
  3. Record durable lessons/gotchas, behaviour rules and the owner's decisions in `AGENTS.md`, not only
     in `HANDOFF.md` (which is replaced over time).
  4. Never commit tool-specific local state directories (`.claude/`, `.codex/`, `.gemini/`,
     `.cursor/`, etc.; ignored via `.gitignore`).

## Working Agreements (repository owner's standing instructions)

- **Language**: talk to the owner in Simplified Chinese (technical terms may stay English). Code,
  comments, commit messages and these agent files are English; UI source strings, `README.md` and
  `CHANGELOG.md` are Chinese.
- **Branches**: develop and push on `claude/keen-mccarthy-czy855`. `main` is only fast-forwarded to it
  when the owner asks to sync (`git push origin <sha>:refs/heads/main`); never commit to `main` directly.
- **No pull requests** unless the owner asks for one. **No `v*` tag** (it publishes a GitHub release)
  without the owner's explicit confirmation.
- **Releasing from a Claude Code cloud session**: the session's git proxy rejects tag pushes (HTTP 403;
  branches are fine), so after syncing `main` the owner creates the release on the web (Releases → Draft
  a new release → new tag `vX.Y.Z`, target `main`, publish; title and notes are filled by CI). If the
  tag's CI run fails, the tag cannot be moved from here: fix on the branch, sync `main`, then run the CI
  workflow on `main` via `workflow_dispatch` with `release_tag=vX.Y.Z`, which builds and attaches the
  files and notes to the existing release (the tag must match `__version__`).
- **Changelog**: a change in user-visible behaviour gets a line in `CHANGELOG.md` under the version that
  is not released yet, in the same commit.
- **Scope decided by the owner** (do not re-propose unless asked): MDict dictionary support -- not now;
  code signing of the exe/installer -- not now.
- **Approaches already rejected or shelved**:
  - Bing's free web translation needs its anti-abuse token scraped: not used; Microsoft's official Azure
    Translator API is supported instead.
  - Switching Qt Multimedia to the Windows Media Foundation backend would drop FFmpeg and
    Qt6Quick/Qt6Qml (~35 MB), but playback of the online pronunciation cannot be verified on CI (no
    audio device): shelved, FFmpeg stays.
  - The `PySide6` meta package pulls the WebEngine/PDF wheels: depend on `PySide6-Essentials` +
    `PySide6-Addons` only.
  - The installer wizard is English only (Inno Setup ships no official Simplified Chinese translation),
    and changing the UI language takes effect after a restart (windows are not re-translated live).

## Project

Easydict for Windows: a Python + PySide6 (Qt 6) translator/dictionary app, an independent Windows
implementation of the macOS app [tisfeng/Easydict](https://github.com/tisfeng/Easydict) (GPL-3.0).
Features: input / selection (hotkey + mouse popup) / screenshot-OCR translation, many services queried
concurrently. UI source strings and README are Chinese (English UI via `i18n.py`); code and comments are English.

## Environment & Commands

### Environment bootstrap

```bash
# Linux (Debian/Ubuntu headless container) — system libraries needed for Qt offscreen tests
sudo apt-get update -q && sudo apt-get install -y -q libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3

# Install runtime + dev dependencies (add -c constraints.txt to match CI/release versions)
pip install -r requirements.txt -r requirements-dev.txt -c constraints.txt

# Fetch SHA256-verified RapidOCRLite native library + PP-OCRv6 models into easydict_win/resources/ocr/
python scripts/fetch_ocr_assets.py
```

On Windows, skip the `apt-get` step and run `pip install -r requirements.txt -r requirements-dev.txt -c constraints.txt`
plus `python scripts/fetch_ocr_assets.py` inside a Python 3.10+ virtualenv.

### Common commands

```bash
python -m easydict_win                      # run (flags: --background, --text "...", --ocr, --selftest [report.json])

# tests — on Linux/headless always set the offscreen platform
QT_QPA_PLATFORM=offscreen python -m pytest -q
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/test_services.py::test_google_free   # single test
QT_QPA_PLATFORM=offscreen python -m pytest -q -k langdetect

ruff check easydict_win tests scripts      # config in pyproject; must stay clean (CI)
mypy easydict_win                          # must stay at 0 errors (CI)
QT_QPA_PLATFORM=offscreen python -m pytest -q --cov=easydict_win --cov-report=term
QT_QPA_PLATFORM=offscreen python -m easydict_win --selftest report.json   # platform checks, writes JSON

python scripts/fetch_ocr_assets.py          # fetch RapidOCRLite binary + PP-OCRv6 models into easydict_win/resources/ocr/
pyinstaller --noconfirm easydict.spec      # -> dist/Easydict/Easydict.exe (entry: scripts/run_easydict.py)
python scripts/check_bundle.py dist/Easydict   # Windows: every DLL a bundled binary imports is in the bundle
iscc installer.iss                         # Windows installer (Inno Setup 6)
python scripts/make_icon.py                # regenerate easydict_win/resources/easydict.{png,ico}
```

The version lives in `easydict_win/__init__.py` only (pyproject reads it, `easydict.spec` writes the exe
version resource from it, CI passes it to the installer). A release = bump it, add a `CHANGELOG.md`
section, push a `v*` tag (CI attaches the zip and installer to a GitHub release) -- tags are pushed only
when the user asks for a release.

## Verifying Windows-only code

Everything under `easydict_win/platform/` (ctypes Win32: hotkeys, mouse hook, SendInput, clipboard,
Windows OCR, registry autostart, DWM frame) is a no-op on Linux; unit tests only cover its pure logic.
Real verification happens in CI (`.github/workflows/ci.yml`, triggered on push to any branch and on
pull requests; a newer push to the same branch cancels the older run). Job `lint-test` (ubuntu, ~1 min:
ruff, mypy, pytest + coverage summary) gates job `windows`:

1. (manual dispatch with `install_zh_ocr` only) Chinese OCR language pack, 2. pytest, 3. `--selftest` from source,
4. `scripts/e2e_windows.py` — drives real keyboard/mouse input (SendInput) against Notepad and the full
`EasydictApp` (hotkeys, selection capture + clipboard restore incl. images, mouse gestures, raw input
recovery and cursor latency while busy, popup focus, in-app shortcuts, single-card retry, collapsed cards, auto height, DWM corners,
screenshot OCR incl. paragraph merging, clipboard images, history window, settings save and layout in both
languages, encrypted secrets, single instance), 5. PyInstaller build (prints `pip freeze`, checks the exe
version resource), bundle dependency check and size report, `--selftest` of the packaged exe, 6. zip +
installer artifacts and an installer round trip (release on `v*` tags).

After changing platform/UI behaviour, push and read the job log: e2e prints `[PASS]/[FAIL] name: detail`
lines and selftest prints a JSON report. Add an e2e scenario for new interactive behaviour.

Reading CI results: with the GitHub CLI, `gh run list --branch <branch> --limit 5`, then
`gh run view <run-id> --log-failed` (or `--log` for everything; `gh run watch <run-id>` waits for it).
Tools with a GitHub MCP server use its Actions tools instead (list workflow runs / jobs, get job logs).
A human can open the repository's **Actions** tab. A run takes about 7 minutes; do not report Windows
behaviour as verified before the `windows` job of the pushed commit is green.

Not covered by CI, i.e. still unverified unless someone checks by hand: Chinese with *Windows* OCR (the
runner has no Chinese OCR language pack; a manual `workflow_dispatch` with `install_zh_ocr` installs it,
10+ min; Chinese with RapidOCR is tested everywhere), real
responses of services that need an API key, multi-monitor / mixed-DPI setups, the look of the Windows 11
rounded frame, and audible playback (the runner has no audio device).

## Architecture

- **`app.py` (`EasydictApp`)** wires everything: tray, `HotkeyManager`, `MouseSelectionWatcher`,
  `PopupButton`, `QueryWindow`, `ScreenshotSession`, OCR. Blocking work (selection capture, OCR) runs
  via `run_bg()` on Python threads and returns through the `_Bridge.call` signal. `main()` enforces a
  single instance with a `QLockFile` + `QLocalServer` (messages: `show`, `ocr`, `query:<text>`).
- **Query pipeline (`query.py`)**: `QueryController.query()` builds a `QueryRequest` (offline
  `langdetect.detect` + `languages.pick_target` first↔second language rule), instantiates enabled
  services in `Settings.service_order`, filters with `service.accepts()`, and runs each as a plain
  `_Job` on `WorkerPool` (daemon Python threads). Results come back via `started/partial/finished/failed` signals
  tagged with a query id; the UI drops results whose id is not `current_id`. Cancellation is a
  `threading.Event` checked by streaming services. If a trusted service (Google, DeepL, …) detects a
  different source language, the query is re-dispatched once when that changes the auto target **or**
  the set of services that accept the request (`_maybe_redetect`); otherwise the detected language is
  corrected in place (`redetected` signal).
- **Services (`services/`)**: subclass `BaseService` (`base.py`), set `id`, `name`, `kind`
  (`translate|dict|ai`), `config_fields` (rendered automatically by the settings dialog),
  `language_map` (internal code → service code; empty = pass-through), implement `query(req, ctx)`.
  `run()` wraps it and maps httpx errors to `ServiceError` (user-facing message, built with `tr()` so
  it follows the UI language). Use
  `ctx.http` (shared httpx client with the configured proxy) and `ctx.partial(text)` for streaming.
  Register new services in `services/__init__.py:SERVICE_CLASSES` **and** `config.py:DEFAULT_SERVICE_ORDER`.
  Look classes up with `services.service_class(id)` and names with `service_name(id, settings)`, not
  `SERVICE_CLASSES[id]`: users can add more custom OpenAI-compatible services (`custom_openai:2`, ...),
  each a dynamic subclass with its own options and display name.
  `llm.py` holds the OpenAI-compatible family (OpenAI, DeepSeek, Ollama, custom), Gemini, and Claude.
- **Settings (`config.py`)**: one `Settings` dataclass persisted as JSON in `%APPDATA%\Easydict`
  (override with `EASYDICT_CONFIG_DIR`, which tests use). Unknown keys/bad types are ignored on load.
  Service options whose `ConfigField.kind` is `secret` are plain text in memory and DPAPI-encrypted in the
  file (`platform/dpapi.py`, values `dpapi:<base64>`; plaintext on other platforms); `ConfigStore` does the
  conversion in `load()`/`save()`, so nothing else needs to know.
  Components keep a reference to the same `Settings` object, so the settings dialog edits a deepcopy and
  `open_settings()` copies fields back in place — never replace `store.settings`.
- **History (`history.py`)**: `HistoryStore` (sqlite3, `history.db` in the config dir, GUI thread only; one
  row per text + target language) and `HistoryRecorder`, which listens to the controller's
  `started`/`finished` signals. `ui/history_window.py` lists it; the query window's star button and
  Ctrl+D/Ctrl+H go through `QueryWindow.recorder` / `open_history`.
- **UI language (`i18n.py`, `locale_en.py`)**: source strings are Chinese; `tr("…")` translates at run time,
  `N_("…")` marks import-time values (class attributes such as service `name`/`ConfigField` labels, tables)
  that are passed through `tr(value)` where they are displayed. Values go in with
  `tr("共 {n} 条").format(n=n)`, never an f-string. The language is fixed at startup
  (`Settings.ui_language`, `main()`); `EasydictApp` built directly (tests, e2e) is Chinese.
  `tests/test_i18n.py` fails on a missing/unused translation, a Chinese literal outside `tr()`/`N_()`, and
  on any Chinese text actually displayed by the windows in English mode.
- **Internal language codes** are BCP-47-ish (`zh-Hans`, `zh-Hant`, `en`, …; `"auto"` = detect), defined
  in `languages.py`.

## Gotchas learned the hard way

Grouped by area; add new ones to the matching group.

### Threads and the query pipeline

- **Never let a module be imported for the first time on a worker thread.** With PySide loaded, imports
  go through shiboken's import hook; a first import on a worker (e.g. httpx loading httpcore/certifi
  inside `httpx.Client()`) raced with the cyclic GC on the GUI thread and crashed with an access
  violation on Windows (never on Linux). Hence `QueryController.warm_up()` (builds the HTTP client on
  the GUI thread, falling back to a plain client when the proxy is invalid) and `BaseService.preload()`
  (class-level hook called on the GUI thread by `run_service`) plus `ocr.preload()` and the settings
  test button. Audited by `tests/test_query.py::test_no_first_imports_on_worker_threads` (fresh
  interpreter, real transports against a local server; mocks would hide the transport imports) and the
  e2e audit on Windows.
- Query jobs run on `query.WorkerPool` (plain Python threads with idle thread expiry), not
  `QThreadPool`/`QRunnable`; emitting Qt signals from those threads is fine (queued to the GUI thread).
- `QueryController.started` carries `(qid, request, shown_ids, deferred_ids)`; deferred = collapsed cards
  that run via `run_service()` when expanded. Retry is `run_service(sid, force=True)` (which first calls
  `cancel_service(sid)` to cancel any in-flight job for that card); collapsing a card also calls
  `cancel_service(sid)`.
- `QueryController.cancel()` zeroes `current_id`, so results already queued to the GUI are dropped. A
  trusted service's corrected source language:
  - re-dispatches the whole query once if the auto target language changes;
  - updates incrementally via `services_updated(qid, req, shown, added, deferred)` + `redetected` if only
    the set of accepting services changes (e.g. `youdao_dict` becomes eligible once "es" is corrected to
    "en") — keeping unchanged running/finished services alive without re-querying/re-billing them;
  - otherwise applies in place via `redetected`, so `HistoryRecorder` updates the row's `source` without
    counting the query again.
- Offline language detection ignores stop words for texts shorter than 3 words, so single English words
  aren't classified as other languages (that would disable the English-only Youdao dictionary), and
  requires no Han/Hangul/Kana/Cyrillic/etc. characters before picking a Latin language.

### Qt and UI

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
- English labels are much longer than the Chinese ones and check boxes cannot wrap: keep them short, give
  hint labels `setWordWrap(True)`; service forms use `WrapLongRows`.

### UI language (i18n)

- `tr()` runs on worker threads (service errors), so `locale_en` is imported with `i18n`, not lazily.
  Code inside a function that runs at import time (`make_fields()` via `__init_subclass__`) needs `N_`,
  not `tr`: the language is not chosen yet.
- `tr` is the translation function everywhere: do not use it as a loop/variable name (a `for tr in ...` in a
  parser shadowed it and raised `UnboundLocalError` only on the paths that translate).

### Win32 integration

- ctypes structs passed to Win32 use fixed-width types (`c_uint32` etc.), not `wintypes.DWORD/LONG`,
  which are 8 bytes on Linux — keeps `sizeof(INPUT)` (40 on x64) testable everywhere.
- **Never use a `WH_MOUSE_LL` hook with a Python callback.** Windows waits for the callback on every mouse
  event and the callback needs the GIL, so whenever the app was busy (saving the settings re-polishes every
  widget in one C++ call that holds the GIL) the cursor stuttered and jumped. `mouse_hook` reads the
  buttons with Raw Input (`RIDEV_INPUTSINK` on a message-only window): posted messages, so being late only
  delays the gesture, and `MSG.pt` still says where the click was. e2e `cursor_not_delayed_while_app_is_busy`
  measures the cursor latency from a separate process while the GUI thread holds the GIL.
- Raw input has one target window per device class and process: a later registration silently takes the
  mouse away. `mouse_hook.HookWatchdog` (cursor moved but no events arrived) registers again, rate limited
  because the cursor also moves without input (`SetCursorPos`); a stopping watcher unregisters only if it
  is still the target. Gestures are judged against the window under the cursor (`root_window_at`), not the
  foreground window, and presses outside the client area (title bar/borders) are ignored.
- Selection capture tries Windows UI Automation first (`selection.get_selected_text_uia()` via direct
  ctypes COM vtable calls to `IUIAutomation::GetFocusedElement` → `TextPattern.GetSelection`, walking up
  to 4 `ControlViewWalker` ancestors and skipping password fields via `get_CurrentIsPassword`), which
  reads selected text without touching the clipboard. Always create **`CLSID_CUIAutomation8`**
  (`{E22AD333-B25F-460C-83D0-0581107395C9}`) first and fall back to `CLSID_CUIAutomation` only on failure:
  `CLSID_CUIAutomation` uses Win7-compatible proxy behavior where classic Win32 `Edit` returns `S_OK` +
  `NULL` for `UIA_TextPatternId`, whereas `CLSID_CUIAutomation8` exposes `TextPattern` natively (verified
  on Windows CI against Notepad; also tries `UIA_TextPattern2Id`).
  When UIA returns nothing (apps without `TextPattern`, e.g. legacy/custom controls), it falls back to
  back up clipboard → simulate Ctrl+C → poll the clipboard sequence number → read → restore. If the backup
  fails or is too large, `backup_clipboard()` returns `None` and the clipboard must not be restored
  (restoring would wipe user data).
- `restore_clipboard(..., exclude_from_history=True)` must strip existing `CanIncludeInClipboardHistory`
  entries before appending `0` (Edge/Terminal store `1`), skip private/GDI/OLE/virtual formats, and
  `get_clipboard_text()` must bound `ctypes.wstring_at` by `GlobalSize`.
- Default hotkeys are `Ctrl+Alt+…`, not macOS-style `Alt+letter` (which steals Alt+D/Alt+F/WeChat Alt+A).
- `HKCU\...\CurrentVersion\Run` may not exist on a fresh profile (true on the CI runner): write with
  `winreg.CreateKeyEx`, not `OpenKey`.
- Windows consoles default to cp1252: anything printing Chinese to stdout/stderr must reconfigure the
  stream (see `setup_logging`, `selftest`, `e2e_windows.py`). This includes inline `shell: python` steps
  in `ci.yml` on the Windows runner: printing the Chinese release notes failed the first v0.2.0 release.

### OCR

- OCR engines: native **RapidOCRLite** C ABI (`rapidocrlite.dll` 3.3 MB / `librapidocrlite.so` 4.8 MB,
  Apache-2.0, zero Python ML deps; PNG decoded directly via Qt `QImage.Format_RGB888`) with PP-OCRv6
  `det_tiny` (1.74 MB) + `rec_small` (20.25 MB) + `ppocrv6_dict.txt` (0.07 MB) is the default;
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
  `ocr.preload()` on the GUI thread (loading the tiny C library + importing `QImage`) and lets the worker
  thread load ONNX models lazily without blocking the UI and with **zero** first-imports on the worker
  (`tests/scripts/ocr_worker_imports.py` audits this). Idle memory auto-unload (`RAPIDOCR_IDLE_UNLOAD_S = 300.0`)
  destroys the C handle (`rpocr_destroy`) after 5 minutes without OCR activity and reloads transparently on
  the next call; `app.quit()` also calls `ocr.unload_rapidocr()`.
- RapidOCRLite's C++ loader uses `std::ifstream(const char*)` (Windows ANSI code page `mbcs`, not UTF-8):
  `ocr._c_path()` converts non-ASCII Windows paths via `GetShortPathNameW` (8.3 ASCII short path) first,
  then strict `mbcs`, then UTF-8 fallback.
- OCR assets are gitignored (`easydict_win/resources/ocr/`) and fetched with SHA256 verification by
  `python scripts/fetch_ocr_assets.py` (cached in CI with `actions/cache@v4`, required by `easydict.spec`).
- OCR language: `ocr.choose_ocr_language([first, second], installed)` prefers an installed CJK
  recognizer (it also reads Latin), else the first installed match, else the Windows profile language.
  It only applies to Windows OCR, whose list shows only recognizers installed on the system.
- OCR paragraph merging (`merge_lines`) and soft-break joining (`join_soft_breaks`) live in the pure
  module `platform/text_layout.py` and are re-exported from `platform/ocr.py` (unit tested with synthetic
  boxes; real recognizer geometry is checked by e2e `ocr_merges_wrapped_lines`). Boxes hug the glyphs, so
  gaps and heights vary line to line; the longest line always "reaches" the right edge, hence `margin_known`.
- Code that runs once per OCR line on the accumulated text must not rescan all of it (`_join_wrapped`
  did, and was cubic on Chinese text). Performance tests must be sized to *finish* on the slow code.
- Transparent RGBA images (e.g. clipboard PNGs) turn black-on-black in OCR unless flattened onto white
  first (`app.image_to_png`), and Windows OCR rejects sides over `OcrEngine.max_image_dimension` (4096 on
  older Win10 builds).
- Write Unicode ranges in regexes as `\uXXXX` escapes, not literal characters: a literal U+F900 had been
  normalised to U+8C48, which silently widened the "CJK" class to include Hangul (Korean lost its spaces).

### Services, settings and history

- `ClaudeService` calls the Anthropic Messages SSE API directly over the shared `httpx` client (`ctx.http`
  + `iter_sse()`), with no `anthropic` SDK or `httpx2` dependency. Explicit proxies configured in settings
  automatically bypass loopback hosts (`localhost`, `127.0.0.1`, `[::1]`) via `net.loopback_bypass_mounts()`
  so local LLMs (Ollama / LM Studio) work alongside proxies.
- HTTP libraries log every request URL at INFO, and GET-based services carry the user's text in the URL:
  `app.quiet_network_loggers()` keeps `httpx/httpcore` at WARNING unless `--verbose`.
  Never put secrets in URLs (Google's official API key goes in the `X-goog-api-key` header).
- `ServiceEditor` instances inside `SettingsDialog` are created lazily (`_LazyEditors`) as the user selects
  services, keeping dialog startup fast. `ServiceEditor.apply()` stores only options that differ from the
  field default, and `services.normalize_options()` drops stored values equal to a current or retired
  default on load (`RETIRED_DEFAULTS`): when a provider retires a default model, change the default and add
  the old name there -- otherwise everyone who ever pressed Save keeps the dead model.
- LLM model names go stale within months (DeepSeek retired `deepseek-chat`, Gemini 2.5 was shut down):
  check the providers' docs instead of trusting memory, and keep the model field an editable combo.
  Reasoning models reject `temperature` and think slowly by default (`reasoning_effort`, DeepSeek `thinking`).
- Error responses are often HTML pages (Google's "Sorry..." anti-abuse page, a relay's 502 page): build
  messages with `base.error_detail()` (keeps only `<title>` / a JSON message, max 200 chars), never the
  raw body. Google's free endpoint answers 429/403 with that page when the network's exit IP (often a
  shared proxy/VPN node) looks like a bot: explain it and point to other nodes, the official API key or
  other services -- do not route around it with other endpoints or scraped tokens.
- History uses SQLite WAL mode (`PRAGMA journal_mode=WAL`, `synchronous=NORMAL`) with batched start
  transactions (`record_start`). Rows are deleted automatically only through `discard_unused()` (never a
  starred or answered entry); everything the query window calls on the recorder must swallow `sqlite3.Error`.

### Packaging and release

- The packaged app must not contain dev tools or Python ML stacks: PyInstaller follows optional imports
  from the build environment (httpx CLI -> rich/pygments -> Pillow, setuptools, mypy helpers); see
  `excludes` in `easydict.spec` (which excludes `PIL`, `numpy`, `yaml`, `cv2`, `onnxruntime`, `rapidocr`,
  etc. — native RapidOCRLite needs none of them).
- RapidOCRLite in the bundle: `easydict.spec` verifies `easydict_win/resources/ocr/` contains
  `rapidocrlite.dll` (imports `KERNEL32.dll` only) + the 3 PP-OCRv6 model/dict files before building, and
  bundles `easydict_win/resources` as data (which also carries the 4 pre-rendered QSS arrow SVGs in
  `resources/icons/`). The packaged selftest's critical `rapidocr` check reads Chinese without network and
  verifies `unload_rapidocr()`.
- Bundle trimming (`easydict.spec`, `_DROP_*`): the FFmpeg multimedia plugin links against Qt6Quick/Qt6Qml
  (removing them made `QMediaPlayer` report `NoMedia` without any error). Before dropping anything else,
  the packaged selftest's `media`/`tts`/`qt_translation` checks and `scripts/check_bundle.py` must stay green.
- `installer.iss` stops any running installed copy both before upgrade (`[Code] PrepareToInstall`, which
  tries `Easydict.exe --quit` first and then PowerShell) and during uninstall (`[UninstallRun]`), passing
  `{app}` via `WorkingDir` and reading `(Get-Location).ProviderPath` in PowerShell instead of interpolating
  `{app}` into `-Command` or using `-like` wildcards (which break on apostrophes, `$`, or `[`/`]`).

### Testing and CI

- The repository's Actions artifact storage quota can fill up (each build artifact is ~140 MB;
  "Artifact storage quota has been hit" on 2026-11-29). The upload steps in `ci.yml` are
  `continue-on-error` with short `retention-days`, so a full quota does not fail the job and skip the
  release (which attaches `dist/` directly, not the artifact).

- Tests that guard a bug should be checked against the pre-fix code (e.g. `git stash push -- easydict_win`
  then run them): several "passing" checks here originally could not fail.
- Qt's offscreen platform has no real fonts on Windows (text is far wider than on screen), and the default
  font differs between Linux machines: assertions about text width or layout overflow run two font sizes up
  on Linux and on the real desktop in e2e (`settings_pages_fit_in_both_languages`), not in Windows unit tests.
- e2e input that starts a native modal loop (e.g. `QWindow.startSystemMove()` from the title bar) must be
  sent from a helper thread (`drag_from_thread`): the loop runs inside `processEvents()` and waits for
  the button release. Each e2e scenario has a 90 s faulthandler watchdog that dumps stacks on a hang.
