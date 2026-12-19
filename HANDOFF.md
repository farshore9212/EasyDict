# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md` and `docs/gotchas.md`.

## Current Status

- **13-item architecture, reliability, and UX overhaul (unreleased, after `v0.2.6` / `0c29f92`)** on branch
  `claude/keen-mccarthy-czy855` (not yet synced to `main` or tagged):
  1. **Async network engine (`net.py`, `query.py`, `services/`)**: all 15 built-in services implement native
     `async def aquery()` alongside `@builtin_sync_query def query()` (shared helpers), running on a single
     `AsyncLoopThread` (`query-io`) with a shared `httpx.AsyncClient` and native `asyncio.Task` cancellation
     at any stage (DNS/TCP/TLS/headers/stream); sync-only or monkeypatched services fall back to `WorkerPool`.
     Sync cancellation uses `abort_sync_response()` (`sock.shutdown(SHUT_RDWR)` instead of cross-thread
     `resp.close()`). `preload_async_http()` preloads async modules (including `asyncio.sslproto`) and caches
     `httpcore`'s `current_async_library` to `"asyncio"` when `sniffio` is absent so `query-io` has zero
     first-imports.
  2. **Markdown & streaming (`ui/markdown_fmt.py`, `ui/result_card.py`)**: pure formatting helpers extracted
     into `markdown_fmt.py`; CRLF/CR normalized before fence scanning so Windows newlines never break closing
     fences or bypass HTML/image neutralization; `_scratch` link stylesheet synced with `document()`;
     `set_result()` after streaming finishes incrementally (`finish_streaming()`) when no reference
     definitions exist, preserving user text selection and avoiding a final full re-parse.
  3. **Single-instance IPC & primary-only logging (`single_instance.py`, `app.py`, `scripts/e2e_windows.py`)**:
     IPC extracted to `single_instance.py`; `main()` defers `RotatingFileHandler` (`enable_file_logging()`)
     until after acquiring `QLockFile` so secondary launches log to stderr only and never contend with the
     primary's `easydict.log` on Windows (also eliminates the flaky `single_instance_messaging` CI failure).
  4. **History & window z-order (`ui/history_window.py`, `history.py`, `app.py`)**: `open_history()` hides
     unpinned auto-hide `QueryWindow` or temporarily demotes its topmost flag when pinned (restored on close
     or re-show); `refresh_if_visible()` uses leading+trailing 100 ms throttle and batched `addTopLevelItems`;
     `HistoryStore.search()` guards `\x00` and falls back to `LIKE` on `sqlite3.OperationalError`.
  5. **Screenshot, config, and clipboard robustness (`ui/screenshot.py`, `config.py`, `app.py`)**:
     `ScreenshotSession.start()` emits `cancelled` immediately when `screens()` is empty and adds public
     `close()`/`cancel()`; `ConfigStore.load()` retries transient `PermissionError` and never moves/wipes
     `config.json` on `OSError`, while POSIX `save()` writes `0o600`; `clipboard_translate()` moves copied
     image file `os.path.isfile()` off the GUI thread; `run_bg()` swallows teardown `RuntimeError`.
  6. **Mouse popup suppression & terminal guard (`platform/win32.py`, `platform/selection.py`, `app.py`,
     `ui/settings_dialog.py`)**: added `Settings.popup_ignored_apps` UI + config, borderless fullscreen
     detection (`MONITORINFO` / `is_fullscreen_window`), and terminal empty-selection guard (skips `Ctrl+C`
     / `SIGINT` when UIA confirms empty `TextPattern` in a terminal).
  7. **TTS, Settings test cancel, multi-monitor clamp, OCR & service fixes (`ui/tts.py`, `ui/settings_dialog.py`,
     `ui/query_window.py`, `platform/ocr*.py`, `platform/text_layout.py`, `services/llm.py`, `query.py`)**:
     `Speaker` reuses cached async/sync HTTP clients, detaches `QMediaPlayer` source before closing `QBuffer`,
     and caches `availableLocales()`; `ServiceEditor` adds a dedicated Cancel button + optional async test
     execution; `QueryWindow._clamp()` prefers window center screen; OCR split into `ocr_windows.py` /
     `ocr_rapid.py` / `ocr.py` without double-upscaling tiny images on Windows OCR; `_CODE_LINE_RE` avoids
     prose keyword false positives; `_maybe_redetect` preserves `bypass_cache`; `GeminiService.endpoint()`
     respects existing `/v1beta` or `/v1` suffix; `BaseService.option()` falls back on `None`.
  8. **Selftest & packaging (`selftest.py`, `easydict.spec`, `installer.iss`)**: `selftest.py` split into
     modular `_check_*` functions + registry; `easydict.spec` explicitly lists Windows OCR assets (never
     bundling `.so` or stray files); `installer.iss` `[UninstallRun]` calls `Easydict.exe --quit` + brief
     wait before PowerShell `Stop-Process -Force`.
- **Latest released version**: `v0.2.6` (`0c29f92`).
- **Agent docs**: `AGENTS.md` updated in place (19,717 bytes, `UI language (i18n)` group moved verbatim to
  `docs/gotchas.md` with pointer line); `tests/test_agent_docs.py` passing.

## Key Decisions (durable rules recorded in `AGENTS.md` and `docs/gotchas.md`)

- Built-in services use native `asyncio` (`AsyncLoopThread`) with automatic `WorkerPool` fallback for
  sync-only or monkeypatched services; `httpcore`'s `current_async_library` is pinned to `"asyncio"` on
  startup when `sniffio` is absent to preserve the zero-worker-thread-imports invariant.
- `ServiceEditor` shows a dedicated `取消` button alongside disabled `测试` while running (avoiding
  end-of-test click races and keeping `test_btn.isEnabled()` and 2-arg `_test_done(msg, ok)` compatible).
- `HistoryWindow.refresh_if_visible()` uses leading+trailing throttle (first update synchronous, bursts
  within 100 ms coalesced into one trailing update).

## Verification Status

- **2026-12-19, Linux devbox (`.venv` Python 3.12.16, `constraints.txt`)**:
  - `ruff check easydict_win tests scripts`: clean (0 errors).
  - `mypy easydict_win`: 0 errors (45 source files).
  - `QT_QPA_PLATFORM=offscreen pytest -q --cov=easydict_win --cov-report=term`: **340 passed, 1 skipped**
    (80% coverage; includes real-socket async/sync cancellation tests and zero-worker-import audits).
  - `QT_QPA_PLATFORM=offscreen QT_AUDIO_BACKEND=alsa python -m easydict_win --selftest -`: 21/21 checks OK.
- **Windows CI**: pending on the pushed commit (`lint-test` + `windows` jobs to be checked after push).

## Next Steps / Open Risks

- Verify GitHub Actions CI (`lint-test` + `windows`: pytest, source/packaged `--selftest`, 44 e2e scenarios,
  bundle check, installer install/upgrade/uninstall round trip) is green on `claude/keen-mccarthy-czy855`.
- Fast-forward `main` and cut a release (`v0.2.7` / `v0.3.0`) only when explicitly requested by the owner.
- Still unverified on real desktop hardware outside CI: Chinese with *Windows* OCR, real responses of
  API-key services, physical multi-monitor / mixed-DPI setups, Windows 11 rounded frame look, audible
  playback (incl. proxied online TTS), and non-ASCII Windows user profile paths.
