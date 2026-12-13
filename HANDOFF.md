# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **`v0.2.6` released 2026-12-13** (`0c29f92` = `main` = tag `v0.2.6`,
  https://github.com/farshore9212/EasyDict/releases/tag/v0.2.6). The release was created with the owner's
  `gh` on the attached Mac (the cloud session cannot push tags or call the releases API); tag CI run
  `49068113044` green attached `Easydict-0.2.6-setup.exe` (55.6 MB), `Easydict-0.2.6-win-x64-portable.zip`
  (71.2 MB) and the `CHANGELOG.md` notes.
  - Contents (`08b79a9`, see `docs/gotchas.md` -> Streaming cost): streamed renders paced by cost (GUI thread
    90% -> 39% busy for an 18K-char answer), `llm.ReasoningFilter` (40K-char `<think>`: 3.4 s CPU -> ~0),
    `langdetect` samples `DETECT_SAMPLE` chars (1M chars: 0.72 s -> 4 ms).
- **Previous releases**: `v0.2.5` (`776d484`: proxy bypass, UIA selection, installer upgrade auto-stop,
  dropped `anthropic` SDK, incremental redetection, history WAL, multi-monitor fixes, ...), `v0.2.4`
  (`c1d8845`), `v0.2.3` (`a6e7ccc`), `v0.2.2` (`43678cb`), `v0.2.1` (`006c1d2`), `v0.2.0` (`2ab048c`).
- **Branches**: develop & push on `claude/keen-mccarthy-czy855` (head `f83492e`, docs/tests only after
  `0c29f92`); `main` = this branch's head (synced 2026-12-13).
- **Agent docs (2026-12-13)**: `AGENTS.md` is 19,703 bytes. All area gotchas (Qt/UI, Win32, OCR, services,
  streaming cost, packaging) live in `docs/gotchas.md`; `AGENTS.md` -> "Maintaining this file" says what goes
  where and to move a whole group once the file passes 20,000 bytes; `tests/test_agent_docs.py` checks the
  22,000-byte limit and that the pointer list matches the `docs/gotchas.md` groups.

## In Progress / Next Steps

- `f83492e` (fast-forwarded here 2026-12-13, owner's choice, no PR): `test_rapidocr_idle_timer_unloads_handle_and_reloads_cleanly`
  no longer races its own 0.2 s idle timer (short timeout only while polling for the unload). The Dec 12 Windows
  failure blamed on it was `test_agent_docs` (CRLF size, already fixed). CI green on the fix branch 3 times
  (run `49079536079`, Windows job re-run twice), on this branch (run `49080990406`)
  and on `main` (run `49082656315`; `main` fast-forwarded, then to this HANDOFF commit).
- Biggest remaining performance lever (not started): render AI result cards with a
  fixed-width `QTextDocument` instead of a rich-text `QLabel`, so each streamed partial costs one layout pass.

## Key Decisions (durable rules recorded in `AGENTS.md`)

- Dropped `anthropic` SDK (`httpx2`, `pydantic`, etc. — 12 packages total) in favour of direct `httpx` + `iter_sse()` in `ClaudeService`, unifying transports, proxy bypass, and `respx` testing.
- Direct `ctypes` COM vtable calls for Windows UIA (`CLSID_CUIAutomation8` → `IUIAutomation::GetFocusedElement` → `TextPattern`/`TextPattern2::GetSelection`, walking up to 4 ancestors) to avoid external COM wrapper dependencies (`comtypes`/`uiautomation`), falling back to `Ctrl+C` cleanly.

## Verification Status

- **Latest release `0c29f92` (`v0.2.6`)**: local `ruff` clean, `mypy` 0 errors (41 files), `pytest` 298 passed /
  1 skipped; CI run `49067227989` and tag run `49068113044` green: Linux job, Windows `296 passed, 3 skipped`,
  source & packaged `--selftest` OK, `43/43` e2e, `132 binaries checked`, exe version resource 0.2.6, installer
  silent/upgrade/quit/uninstall round trip OK, release assets attached.
- **`a4fff5f`** (agent docs + `tests/test_agent_docs.py` only): doc tests and `ruff` pass locally; CI pushed.

## Open Questions / Risks

- Still unverified on real desktop hardware outside CI: Chinese with *Windows* OCR, real responses of API-key services, multi-monitor / mixed-DPI setups, Windows 11 rounded frame look, audible playback, and non-ASCII Windows user profile paths.
- Repository GitHub Actions artifact storage quota is currently full (`Upload build` logged quota exceeded with `continue-on-error: true`; does not affect job status or tag releases which attach `dist/` directly).
