# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Unreleased 0.2.5 optimization pass** ready on `claude/keen-mccarthy-czy855` (`main` remains at `c1d8845` / `v0.2.4`; `__version__` remains `"0.2.4"` until release):
  - Implemented all 12 agreed architecture, performance, reliability, and UX optimizations:
    1. Localhost proxy bypass (`net.loopback_bypass_mounts`).
    2. Incremental `apply_settings()`/`apply_theme()`, cached `app_icon()`, lazy `ServiceEditor` creation.
    3. Windows UI Automation selection capture (`selection.get_selected_text_uia`) with `Ctrl+C` + clipboard polling fallback.
    4. Installer upgrade auto-stop (`installer.iss` `PrepareToInstall`), `--quit` / `"quit"` IPC, idempotent `_cleanup()`, CI upgrade round trip.
    5. Core bug fixes (mixed Han/Latin `langdetect`, indented paragraph Markdown HTML neutralization, favorite summary when history disabled, `Settings.from_dict` clamping/validation + `ConfigStore.save` Windows `PermissionError` retry, `YoudaoDictService.parse` string `i`, `GoogleService` host sanitization + `hl`, `parse_hotkey` `BACKTAB`, `win32.py` DWM sigs + dynamic `raw_mouse_target`, config-dir-isolated `_server_name`).
    6. Replaced `anthropic` SDK with direct `httpx` + `iter_sse()` in `ClaudeService` (dropped 12 packages).
    7. Incremental same-target redetection (`QueryController.services_updated`) without cancelling unchanged services.
    8. SQLite WAL + batched writes (`HistoryStore.record_start`), O(N) LLM streaming buffer + split `<think>` guard + throttled partials, per-service `cancel_service()`.
    9. Youdao error code map + `detected_source`, Caiyun error extraction, synced `"启用此服务"` checkbox in `ServiceEditor`.
    10. Multi-monitor / mixed-DPI geometry fixes (`screenshot.py`, `query_window.py`, `popup_button.py`).
    11. Bundled arrow SVGs (`resources/icons/`), ordered `auto_copy_first_result`, `auto_play_word_audio` TTS fallback, AI card persistent retry + `http(s)`-only `_open_link`, history target preservation, non-topmost `SettingsDialog`.
    12. Split `platform/text_layout.py` from `platform/ocr.py`, OCR request sequence ID (`_ocr_seq`), ref-counted `suppress_auto_hide`, `WorkerPool` idle thread expiry.
- **Previous releases**: `v0.2.4` (`c1d8845`), `v0.2.3` (`a6e7ccc`), `v0.2.2` (`43678cb`), `v0.2.1` (`006c1d2`), `v0.2.0` (`2ab048c`).
- **Branches**: develop & push on `claude/keen-mccarthy-czy855`; `main` is at `c1d8845` (`v0.2.4`).

## In Progress / Next Steps

- Pushing to `claude/keen-mccarthy-czy855` and verifying GitHub Actions `lint-test` + `windows` jobs (incl. UIA e2e scenario, installer upgrade-over-running-instance round trip, English/Chinese settings layout fit, and bundle size report).
- When the owner decides to cut `v0.2.5`: bump `__version__` in `easydict_win/__init__.py`, sync `main`, and draft release `v0.2.5` on GitHub.

## Key Decisions (durable rules recorded in `AGENTS.md`)

- Dropped `anthropic` SDK (`httpx2`, `pydantic`, etc. — 12 packages total) in favour of direct `httpx` + `iter_sse()` in `ClaudeService`, unifying transports, proxy bypass, and `respx` testing.
- Direct `ctypes` COM vtable calls for Windows UIA (`IUIAutomation::GetFocusedElement` → `TextPattern.GetSelection`) to avoid external COM wrapper dependencies (`comtypes`/`uiautomation`), falling back to `Ctrl+C` cleanly.

## Verification Status

- **Local (Linux headless)**: `ruff check easydict_win tests scripts` clean; `mypy easydict_win` 0 errors (41 files); `QT_QPA_PLATFORM=offscreen python -m pytest -q` 285 passed, 1 skipped (exit 0); non-audio `--selftest` checks all green (container lacks PipeWire for `media`).
- **Windows CI**: pending push.

## Open Questions / Risks

- Still unverified on real desktop hardware outside CI: Chinese with *Windows* OCR, real responses of API-key services, multi-monitor / mixed-DPI setups, Windows 11 rounded frame look, audible playback, and non-ASCII Windows user profile paths.
