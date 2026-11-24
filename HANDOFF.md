# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Version**: `0.2.0` (`easydict_win/__init__.py`), feature-complete and **not yet tagged**; `0.1.0` was
  never released either, so `v0.2.0` will be the first GitHub release.
- **Branches**: work is on `claude/keen-mccarthy-czy855`. `main` is fast-forwarded to it when the owner
  asks (last on 2026-11-24); `git log origin/main..HEAD` shows what it is missing. GitHub's default
  branch is still the `claude/...` branch (only the owner can change it, in the repository settings).
- **Recent work**:
  - 0.2.0 features: query history and favourites, English UI, several custom OpenAI-compatible
    services, OCR paragraph merging / OCR language choice / clipboard images, DPAPI-encrypted API keys,
    mouse-hook watchdog, current default LLM models, bundle trimming and release engineering.
  - A full codebase audit fixed 18 latent bugs with regression tests (commits `6be54dc`, `340fbab`,
    `bff0b19`).
  - Agent files reworked: `AGENTS.md` gained the owner's working agreements, how to read CI, grouped
    gotchas; `CHANGELOG.md` now lists the audit's user-visible fixes.

## In Progress / Next Steps

- Nothing is mid-flight.
- Waiting on the owner: (1) whether to cut the release -- then sync `main` and push the `v0.2.0` tag;
  (2) optionally switch GitHub's default branch to `main`.
- Candidate follow-ups, none requested yet: run CI once with the Chinese OCR language pack
  (`workflow_dispatch`, `install_zh_ocr`); add screenshots to `README.md`.

## Key Decisions (recent, not yet reflected elsewhere)

- None pending: the decisions of the last sessions (re-detection re-dispatch rule, OCR size limit,
  installer uninstall script, size-grip height cap, branch workflow, scope) are recorded in `AGENTS.md`.

## Verification Status

- **Code at `0cc1811`** (all later commits change documentation only):
  - Linux: `ruff` clean, `mypy` 0 errors (40 files), `pytest` 246 passed / 1 skipped.
  - Windows CI: run 29 (`claude/...` branch) and run 30 (`main`) both green -- Windows unit tests,
    source selftest, 39 e2e scenarios, PyInstaller build, bundle dependency check, packaged-exe
    selftest, installer install/run/uninstall round trip.
- Documentation-only commits are pushed with `[skip ci]`.

## Open Questions / Risks

- Never verified on real hardware or outside CI (see "Not covered by CI" in `AGENTS.md`): Chinese OCR,
  real responses of the translation services (only the free Youdao dictionary was exercised live),
  multi-monitor / mixed DPI, the Windows 11 frame's look, audible playback.
- The Windows-only code changed by the audit (`win32.in_client_area`, clipboard format filtering and the
  bounded `wstring_at` in `selection.py`, WinRT handle `close()` in `ocr._windows_recognize`, the
  installer's `[UninstallRun]`) passed CI, but CI exercises it only through the existing e2e scenarios
  and the installer round trip (default install path): paths with apostrophes/brackets and unusual
  clipboard formats are covered by unit tests on Linux, not on Windows.
