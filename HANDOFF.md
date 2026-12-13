# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Comprehensive performance & reliability overhaul (unreleased, after `v0.2.6` / `0c29f92`)** on branch
  `claude/keen-mccarthy-czy855` (`main` still at `9bdcb8e` until owner asks to sync):
  - **Performance**:
    - `ResultCard.content` upgraded from `QLabel` to fixed-width `_ResultView(QTextBrowser)` with cached
      `heightForWidth` and block-incremental Markdown streaming (`~134 ms -> ~1.35 ms/update` on 18K chars,
      **~99x faster**; preserves text selection while streaming).
    - `HistoryStore`: SQLite FTS5 `trigram` external-content index (auto-rebuilt for legacy DBs; `< 3`-char
      fallback to `LIKE`), partial non-favorite index + cached non-favorite count (`search` on 50K rows:
      `27.2 ms -> 0.175 ms`, **155x faster**; `record_start`: `>6.4 ms -> 0.20 ms`, **>31x faster**),
      batched `set_favorites()`, streaming CSV export with formula-injection neutralization.
    - `text_layout.join_soft_breaks` / `merge_lines`: strictly $O(N)$ list-chunk accumulation
      (5,000 lines: `8800 ms -> 37.7 ms`, **234x faster**); `_looks_like_code` avoids false positives on
      prose semicolons and first-line indents.
    - `langdetect`: ASCII fast path + `Counter(words)` (4K English: `4.56 ms -> 0.45 ms`, **10x faster**).
    - OCR zero-PNG pipeline: `EasydictApp._ocr_image` passes `QImage` directly to `ocr.recognize()`
      (RapidOCR reads RGB888 directly with zero PNG roundtrip; Windows OCR encodes lazily on worker with
      `max_image_dimension` clamping; clipboard image files decode off the GUI thread).
    - `QueryController`: in-memory LRU result cache (256 entries, 300 s TTL; bypassed by `force=True` /
      `requery()` and cleared on query-relevant settings changes).
  - **Latent bug fixes**:
    - `CancelEvent` + `QueryContext.track_response()` aborts blocked streaming HTTP sockets immediately on
      cancel, card collapse, and `SettingsDialog` close/service removal.
    - Win32: fixed-width `POINT` + `_DWORD` in `CURSORINFO` (24 bytes on x64 everywhere), UIA password-field
      guard blocks `Ctrl+C` fallback (`_uia_state.password_blocked`), `GMEM_ZEROINIT` on zero-length
      clipboard restore, per-start local error dict in `HotkeyManager`, `ocr.shutdown_rapidocr()` on final
      process exit, row-mean clustering in `ocr.rapid_lines()`.
    - Services & TTS: null-safe JSON parsing in LLM/Google/Youdao streams/responses, Gemini `models/` prefix
      strip, Claude legacy `claude-3-*` compatibility, DeepLX `ZH-HANT` preservation, Google free UTF-8 byte
      threshold for POST, `Speaker` clears `_fallback` on playback/load and fetches online audio through
      `Settings.proxy` when configured.
    - Config & UI: `Settings.from_dict()` validates enum/language codes and distinct first/second languages;
      `ordered_enabled_services()` keeps unlisted enabled services; `QueryWindow` guards `screen is None`,
      `swap_languages()` unknown codes, empty-service hint after `redetected`, `skip_collapsed_services=False`
      on collapse, `_grip_held` on hide; `open_settings()` preserves concurrent window size & collapsed cards;
      `snip_translate()` guards timer after quit; `HistoryRecorder` updates summary on #1 retry and cleans
      answered wrong-target row on automatic target-flipping re-dispatch.
- **Latest released version**: `v0.2.6` (`0c29f92`, https://github.com/farshore9212/EasyDict/releases/tag/v0.2.6).
- **Agent docs**: `AGENTS.md` unchanged (19,703 bytes); area gotchas updated in `docs/gotchas.md`.

## In Progress / Next Steps

- Overhaul complete on `claude/keen-mccarthy-czy855` (`088620e`) with both Linux and Windows CI green
  (run `49109613853`).
- Sync `main` or cut next release (`v0.2.7` / `v0.3.0`) only when explicitly requested by the owner.

## Key Decisions (durable rules recorded in `AGENTS.md` and `docs/gotchas.md`)

- Kept Python + PySide6 architecture (Route A chosen by owner) and delivered targeted 10x–230x algorithmic
  & rendering speedups rather than a ground-up native rewrite.
- Kept `run_service(sid, force=False)`'s 2-argument signature (`_bypass_cache` stored on controller) and
  `get_selected_text_uia() -> str` (thread-local `_uia_state.password_blocked`) to stay 100% compatible with
  existing tests and e2e spies.
- Qt 6 `QAbstractScrollArea::event` accepts `QEvent::Wheel` even when `wheelEvent()` calls `e.ignore()`, so
  `_ResultView` ignores `QEvent::Wheel` in `event()`, `viewportEvent()`, and `wheelEvent()` (verified on real
  Windows desktop by e2e `app_streaming_markdown_card_and_wheel_scroll`).

## Verification Status

- **Commit `088620e` (CI run `49109613853`, 2026-12-13, ALL GREEN)**:
  - **Linux (`lint-test`, 59 s)**: `ruff` clean, `mypy easydict_win` 0 errors (41 files), `pytest --cov`
    319 passed / 2 skipped (local Linux with `libpulse`: 320 passed / 1 skipped, 80% coverage; 19/19 new
    bug-guard/perf assertions verified to fail against pre-fix code via stash check).
  - **Windows (`windows`, 5m1s)**: `pytest` **318 passed, 3 skipped**, source & packaged `--selftest` OK,
    **44/44 e2e scenarios passed** (including `app_streaming_markdown_card_and_wheel_scroll` scrolling 0→360 px
    and `no_first_imports_on_worker_threads: none`), `132 binaries checked` (`143.6 MB in 157 files`),
    installer silent/upgrade/`--quit`/uninstall round trip OK.

## Open Questions / Risks

- Still unverified on real desktop hardware outside CI: Chinese with *Windows* OCR, real responses of API-key
  services, multi-monitor / mixed-DPI setups, Windows 11 rounded frame look, audible playback (including proxied
  online TTS playback), and non-ASCII Windows user profile paths.
- Repository GitHub Actions artifact storage quota may be full (`continue-on-error: true` on artifact uploads;
  does not affect job status or tag releases).
