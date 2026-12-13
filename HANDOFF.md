# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **`v0.2.5` released** (`776d484` on `main` and tag `v0.2.5`, published `https://github.com/farshore9212/EasyDict/releases/tag/v0.2.5`):
  - Tag CI run `48232524535` green (and `main` run `48232522223` green); CI attached `Easydict-0.2.5-setup.exe` (55.6 MB, down from 61.3 MB) and `Easydict-0.2.5-win-x64-portable.zip` (71.2 MB, down from 77.8 MB) plus the `CHANGELOG.md` notes.
  - Shipped all 12 architecture, performance, reliability, and UX optimizations:
    1. Localhost proxy bypass (`net.loopback_bypass_mounts`).
    2. Incremental `apply_settings()`/`apply_theme()`, cached `app_icon()`, lazy `ServiceEditor` creation.
    3. Windows UI Automation selection capture (`selection.get_selected_text_uia` via `CLSID_CUIAutomation8`, `TextPattern`/`TextPattern2`, ancestor walk) with `Ctrl+C` + clipboard polling fallback.
    4. Installer upgrade auto-stop (`installer.iss` `PrepareToInstall`), `--quit` / `"quit"` IPC, idempotent `_cleanup()`, CI upgrade round trip.
    5. Core bug fixes (mixed Han/Latin `langdetect`, indented paragraph Markdown HTML neutralization, favorite summary when history disabled, `Settings.from_dict` clamping/validation + `ConfigStore.save` Windows `PermissionError` retry, `YoudaoDictService.parse` string `i`, `GoogleService` host sanitization + `hl`, `parse_hotkey` `BACKTAB`, `win32.py` DWM sigs + dynamic `raw_mouse_target`, config-dir-isolated `_server_name`).
    6. Replaced `anthropic` SDK with direct `httpx` + `iter_sse()` in `ClaudeService` (dropped 12 packages; unpacked Windows bundle `143.6 MB / 157 files` vs `154.2 MB / 178 files` in v0.2.4).
    7. Incremental same-target redetection (`QueryController.services_updated`) without cancelling unchanged services.
    8. SQLite WAL + batched writes (`HistoryStore.record_start`), O(N) LLM streaming buffer + split `<think>` guard + throttled partials, per-service `cancel_service()`.
    9. Youdao error code map + `detected_source`, Caiyun error extraction, synced `"启用此服务"` checkbox in `ServiceEditor`.
    10. Multi-monitor / mixed-DPI geometry fixes (`screenshot.py`, `query_window.py`, `popup_button.py`).
    11. Bundled arrow SVGs (`resources/icons/`), ordered `auto_copy_first_result`, `auto_play_word_audio` TTS fallback, AI card persistent retry + `http(s)`-only `_open_link`, history target preservation, non-topmost `SettingsDialog`.
    12. Split `platform/text_layout.py` from `platform/ocr.py`, OCR request sequence ID (`_ocr_seq`), ref-counted `suppress_auto_hide`, `WorkerPool` idle thread expiry.
- **Previous releases**: `v0.2.4` (`c1d8845`), `v0.2.3` (`a6e7ccc`), `v0.2.2` (`43678cb`), `v0.2.1` (`006c1d2`), `v0.2.0` (`2ab048c`).
- **Branches**: develop & push on `claude/keen-mccarthy-czy855`; `main` is at `776d484` (`v0.2.5`).
- **Agent docs (2026-12-12)**: `AGENTS.md` was 30,476 bytes, so Antigravity (24,000-byte cut) never saw the
  OCR tail, services, packaging and testing gotchas. Moved the Win32, OCR and services groups verbatim to
  `docs/gotchas.md` (pointers left in `AGENTS.md`), removed the redundant `GEMINI.md` (Antigravity reads
  `AGENTS.md` itself), added `tests/test_agent_docs.py` (limit 22,000 bytes).

## In Progress / Next Steps

- **Unreleased on the branch (`## 0.2.6` in `CHANGELOG.md`, `__version__` still 0.2.5)**: `08b79a9`
  "Keep the GUI responsive while long answers stream" -- measured, see `docs/gotchas.md` -> streaming cost:
  - `ResultCard` paces streamed renders by their measured cost (18K-char answer: GUI thread 90% -> 39% busy,
    heartbeat p95 161 -> 26 ms).
  - `llm.ReasoningFilter`: the 0.2.5 `partial_ready()` throttle never applied while a model thinks (nothing is
    shown, so it stays true): 40K chars of `<think>` cost 3.4 s CPU; now ~0.
  - `langdetect.detect` samples `DETECT_SAMPLE` chars (1M chars: 0.72 s -> 4 ms).
- A session working from a stale checkout (base `d8c8eb8`, 0.2.4) also re-did the bad-`service_options`,
  Youdao error map and `_open_link` fixes; 0.2.5 already had them, so they were dropped (local only, never
  pushed). Session start now begins with `git pull` (AGENTS.md).
- Next: owner decides when to release 0.2.6 (bump `__version__`, sync `main`, tag on the web).

## Key Decisions (durable rules recorded in `AGENTS.md`)

- Dropped `anthropic` SDK (`httpx2`, `pydantic`, etc. — 12 packages total) in favour of direct `httpx` + `iter_sse()` in `ClaudeService`, unifying transports, proxy bypass, and `respx` testing.
- Direct `ctypes` COM vtable calls for Windows UIA (`CLSID_CUIAutomation8` → `IUIAutomation::GetFocusedElement` → `TextPattern`/`TextPattern2::GetSelection`, walking up to 4 ancestors) to avoid external COM wrapper dependencies (`comtypes`/`uiautomation`), falling back to `Ctrl+C` cleanly.

## Verification Status

- **Latest verified release**: `776d484` (= `main` = `v0.2.5`).
- **Branch head `08b79a9`** (streaming cost, unreleased): local `ruff` clean, `mypy` 0 errors (41 files), `pytest`
  298 passed / 1 skipped; CI run `49065585871` green: Linux job, Windows `296 passed, 3 skipped`, `43/43` e2e,
  `132 binaries checked`, installer round trip OK.
- **Local (Linux headless)**: `ruff check easydict_win tests scripts` clean; `mypy easydict_win` 0 errors (41 files); `QT_QPA_PLATFORM=offscreen python -m pytest -q` 285 passed, 1 skipped.
- **GitHub Actions CI (tag run `48232524535`, `main` run `48232522223`) — ALL GREEN**:
  - `lint-test` (Ubuntu): `ruff` clean, `mypy` 0 errors, `284 passed, 2 skipped` (80% coverage).
  - `windows` (Windows Server 2025): `283 passed, 3 skipped`, source & packaged `--selftest` OK, `43/43` e2e (incl. UIA `CUIAutomation8` Notepad capture without touching clipboard, `no_first_imports_on_worker_threads`, `cursor_not_delayed_while_app_is_busy`, `settings_pages_fit_in_both_languages`), `132 binaries checked` (`143.6 MB` / `157 files`), installer silent/upgrade/quit/uninstall round trip OK, GitHub Release published with `55.6 MB` installer + `71.2 MB` portable zip.

## Open Questions / Risks

- Still unverified on real desktop hardware outside CI: Chinese with *Windows* OCR, real responses of API-key services, multi-monitor / mixed-DPI setups, Windows 11 rounded frame look, audible playback, and non-ASCII Windows user profile paths.
- Repository GitHub Actions artifact storage quota is currently full (`Upload build` logged quota exceeded with `continue-on-error: true`; does not affect job status or tag releases which attach `dist/` directly).
