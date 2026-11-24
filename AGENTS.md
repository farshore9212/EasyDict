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
  3. Record durable lessons/gotchas in `AGENTS.md`, not only in `HANDOFF.md`.
  4. Never commit tool-specific local state directories (`.claude/`, `.codex/`, `.gemini/`,
     `.cursor/`, etc.; ignored via `.gitignore`).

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
```

On Windows, skip the `apt-get` step and run `pip install -r requirements.txt -r requirements-dev.txt -c constraints.txt`
inside a Python 3.10+ virtualenv.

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
`EasydictApp` (hotkeys, selection capture + clipboard restore incl. images, mouse gestures and hook
recovery, popup focus, in-app shortcuts, single-card retry, collapsed cards, auto height, DWM corners,
screenshot OCR incl. paragraph merging, clipboard images, history window, settings save and layout in both
languages, encrypted secrets, single instance), 5. PyInstaller build (prints `pip freeze`, checks the exe
version resource), bundle dependency check and size report, `--selftest` of the packaged exe, 6. zip +
installer artifacts and an installer round trip (release on `v*` tags).

After changing platform/UI behaviour, push and read the job log: e2e prints `[PASS]/[FAIL] name: detail`
lines and selftest prints a JSON report. Add an e2e scenario for new interactive behaviour.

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
  different source language that changes the auto target, the query is re-dispatched once.
- **Services (`services/`)**: subclass `BaseService` (`base.py`), set `id`, `name`, `kind`
  (`translate|dict|ai`), `config_fields` (rendered automatically by the settings dialog),
  `language_map` (internal code → service code; empty = pass-through), implement `query(req, ctx)`.
  `run()` wraps it and maps httpx errors to `ServiceError` (user-facing Chinese message). Use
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

- Don't name Qt dynamic properties after built-in ones: `setProperty("iconSize", …)` on a button
  collided with `QAbstractButton.iconSize` and crashed startup. Custom ones use the `ed` prefix.
- `anthropic` ≥1 is built on **`httpx2`**: it cannot share the app's `httpx` client, and `respx` does not
  see its traffic. `ClaudeService` builds its own `anthropic.DefaultHttpxClient`; tests inject
  `httpx2.MockTransport` via `ClaudeService.transport`.
- ctypes structs passed to Win32 use fixed-width types (`c_uint32` etc.), not `wintypes.DWORD/LONG`,
  which are 8 bytes on Linux — keeps `sizeof(INPUT)` (40 on x64) testable everywhere.
- The `WH_MOUSE_LL` callback must stay fast and must not send cross-process messages; it always calls
  `CallNextHookEx`. Gestures are judged against the window under the cursor (`root_window_at`), not the
  foreground window, and presses outside the client area (title bar/borders) are ignored.
- Selection capture = back up clipboard → simulate Ctrl+C → wait for the clipboard sequence number →
  read → restore. If the backup fails or is too large, `backup_clipboard()` returns `None` and the
  clipboard must not be restored (restoring would wipe user data).
- Default hotkeys are `Ctrl+Alt+…`, not macOS-style `Alt+letter` (which steals Alt+D/Alt+F/WeChat Alt+A).
- Offline language detection ignores stop words for texts shorter than 3 words, so single English words
  aren't classified as other languages (that would disable the English-only Youdao dictionary).
- Windows consoles default to cp1252: anything printing Chinese to stdout/stderr must reconfigure the
  stream (see `setup_logging`, `selftest`, `e2e_windows.py`).
- PySide6 stubs are wrong in places: `QImage.save(device, "PNG")` needs a `str` format at runtime although
  the stub says `bytes` (kept with a commented `type: ignore`). Verify such "fixes" by running them.
- AI results render as Markdown (`ResultCard(markdown=True)`); `markdown_with_line_breaks` adds hard
  breaks so line-oriented answers survive, but never inside lists: Qt turns a hard break in a list item
  into a separately numbered block. Inline `<br>` is worse (Qt drops text after it).
- `WA_TranslucentBackground` can't be toggled after the native window exists, so `QueryWindow` decides
  painted vs. native (Win11 DWM) frame in `__init__` via `win32.supports_native_corners()`.
- Auto window height is driven by `LayoutRequest` events (event filter on the result list and root);
  only user drags (not `_resize_programmatically`) change `_height_cap`, which is what gets saved.
- `QueryController.started` carries `(qid, request, shown_ids, deferred_ids)`; deferred = collapsed cards
  that run via `run_service()` when expanded. Retry is `run_service(sid, force=True)`, not a re-query.
- In-app shortcuts live in one table, `ui/query_window.py:IN_APP_SHORTCUTS` (bindings + settings list).
- `tr()` runs on worker threads (service errors), so `locale_en` is imported with `i18n`, not lazily.
  Code inside a function that runs at import time (`make_fields()` via `__init_subclass__`) needs `N_`,
  not `tr`: the language is not chosen yet.
- Bundle trimming (`easydict.spec`, `_DROP_*`): the FFmpeg multimedia plugin links against Qt6Quick/Qt6Qml
  (removing them made `QMediaPlayer` report `NoMedia` without any error). Before dropping anything else,
  the packaged selftest's `media`/`tts`/`qt_translation` checks and `scripts/check_bundle.py` must stay green.
- Qt's offscreen platform has no real fonts on Windows (text is far wider than on screen), and the default
  font differs between Linux machines: assertions about text width or layout overflow run two font sizes up
  on Linux and on the real desktop in e2e (`settings_pages_fit_in_both_languages`), not in Windows unit tests.
- English labels are much longer than the Chinese ones and check boxes cannot wrap: keep them short, give
  hint labels `setWordWrap(True)`; service forms use `WrapLongRows`.
- `tr` is the translation function everywhere: do not use it as a loop/variable name (a `for tr in ...` in a
  parser shadowed it and raised `UnboundLocalError` only on the paths that translate).
- **Never let a module be imported for the first time on a worker thread.** With PySide loaded, imports
  go through shiboken's import hook; a first import on a worker (e.g. httpx loading httpcore/certifi
  inside `httpx.Client()`) raced with the cyclic GC on the GUI thread and crashed with an access
  violation on Windows (never on Linux). Hence `QueryController.warm_up()` (builds the HTTP client on
  the GUI thread, falling back to a plain client when the proxy is invalid), `BaseService.preload()`
  (class-level, e.g. Claude runs a mocked streaming request *and* builds a real SDK HTTP client) and
  `BaseService.prepare()` (per instance, e.g. the configured Claude client) — both called on the GUI
  thread by `run_service` — plus `ocr.preload()` and the settings test button. Audited by
  `tests/test_query.py::test_no_first_imports_on_worker_threads` (fresh interpreter, real transports
  against a local server; mocks would hide the transport imports) and the e2e audit on Windows.
- Query jobs run on `query.WorkerPool` (plain Python threads), not `QThreadPool`/`QRunnable`;
  emitting Qt signals from those threads is fine (queued to the GUI thread).
- e2e input that starts a native modal loop (e.g. `QWindow.startSystemMove()` from the title bar) must be
  sent from a helper thread (`drag_from_thread`): the loop runs inside `processEvents()` and waits for
  the button release. Each e2e scenario has a 90 s faulthandler watchdog that dumps stacks on a hang.
- Tests that guard a bug should be checked against the pre-fix code (e.g. `git stash push -- easydict_win`
  then run them): several "passing" checks here originally could not fail.
- OCR language: `ocr.choose_ocr_language([first, second], installed)` prefers an installed CJK
  recognizer (it also reads Latin), else the first installed match, else the Windows profile language.
- Qt's Markdown importer interprets raw HTML: `<input>` / `List<String>` in model output vanished and
  swallowed the rest of the text. `result_card._neutralize_markup` escapes `<` (and `![`) outside code
  spans/fences before rendering; keep that in front of any new Markdown path.
- HTTP libraries log every request URL at INFO, and GET-based services carry the user's text in the URL:
  `app.quiet_network_loggers()` keeps `httpx/httpx2/httpcore*/anthropic` at WARNING unless `--verbose`.
  Never put secrets in URLs (Google's official API key goes in the `X-goog-api-key` header).
- `QueryController.cancel()` zeroes `current_id`, so results already queued to the GUI are dropped; a
  trusted service's detected language that does not change the target is applied in place
  (`redetected` signal) instead of re-querying.
- `HKCU\...\CurrentVersion\Run` may not exist on a fresh profile (true on the CI runner): write with
  `winreg.CreateKeyEx`, not `OpenKey`.
- The packaged app must not contain dev tools: PyInstaller follows optional imports from the build
  environment (httpx CLI -> rich/pygments -> Pillow, setuptools, mypy helpers); see `excludes` in `easydict.spec`.
- An *active* query window is hidden only by losing activation; the mouse-hook "outside click" path is for
  a window shown without activation. Otherwise clicking an IME candidate list hides the window mid-typing.
- Write Unicode ranges in regexes as `\uXXXX` escapes, not literal characters: a literal U+F900 had been
  normalised to U+8C48, which silently widened the "CJK" class to include Hangul (Korean lost its spaces).
- OCR paragraph merging is `ocr.merge_lines` (pure, unit tested with synthetic boxes; the real recognizer
  geometry is checked by the e2e scenario `ocr_merges_wrapped_lines`). Boxes hug the glyphs, so gaps and
  heights vary line to line; the longest line always "reaches" the right edge, hence `margin_known`.
- Windows silently removes a slow `WH_MOUSE_LL` hook. `mouse_hook.HookWatchdog` (cursor moved but the hook
  counted no events) reinstalls it, rate limited because the cursor also moves without hook events
  (elevated windows, `SetCursorPos`).
- `ServiceEditor.apply()` stores only options that differ from the field default, and
  `services.normalize_options()` drops stored values equal to a current or retired default on load
  (`RETIRED_DEFAULTS`): when a provider retires a default model, change the default and add the old
  name there -- otherwise everyone who ever pressed Save keeps the dead model.
- History rows are deleted automatically only through `HistoryStore.discard_unused()` (never a starred
  or answered entry); everything the query window calls on the recorder must swallow `sqlite3.Error`.
- Code that runs once per OCR line on the accumulated text must not rescan all of it (`_join_wrapped`
  did, and was cubic on Chinese text). Performance tests must be sized to *finish* on the slow code.
- LLM model names go stale within months (DeepSeek retired `deepseek-chat`, Gemini 2.5 was shut down):
  check the providers' docs instead of trusting memory, and keep the model field an editable combo.
  Reasoning models reject `temperature` and think slowly by default (`reasoning_effort`, DeepSeek `thinking`).
- `theme.py` sets `* { color: {p.text}; }` globally: any top-level widget (`#HistoryWindow`, etc.) or item
  view (`QTreeWidget`, `QHeaderView`) omitted from QSS becomes unreadable when the app theme differs from
  the OS theme.
- Transparent RGBA images (e.g. clipboard PNGs) turn black-on-black in OCR unless flattened onto white
  first (`app.image_to_png`), and Windows OCR rejects sides over `OcrEngine.max_image_dimension` (4096 on
  older Win10 builds).
- `restore_clipboard(..., exclude_from_history=True)` must strip existing `CanIncludeInClipboardHistory`
  entries before appending `0` (Edge/Terminal store `1`), skip private/GDI/OLE/virtual formats, and
  `get_clipboard_text()` must bound `ctypes.wstring_at` by `GlobalSize`.
- `installer.iss` `[UninstallRun]` passes `{app}` via `WorkingDir: "{app}"` and reads
  `(Get-Location).ProviderPath` in PowerShell instead of interpolating `{app}` into `-Command` or using
  `-like` wildcards (which break on apostrophes, `$`, or `[`/`]`).
