# HANDOFF.md

Short-lived working state for seamless handoff across Claude Code, Codex, and Antigravity. **Overwrite**
stale status instead of appending history. Durable rules and pitfalls belong in `AGENTS.md` and `docs/*.md`.

## Current State

- **Latest release**: **`v0.4.0`** (`5ca3ac1`, tagged & published 2026-12-22, `main` synced to `5ca3ac1`).
  - GitHub Release: https://github.com/farshore9212/EasyDict/releases/tag/v0.4.0
  - Assets: `Easydict-0.4.0-setup.exe` (55.6 MB), `Easydict-0.4.0-win-x64-portable.zip` (71.3 MB).
- **Active branch**: `claude/keen-mccarthy-czy855` (`main` + this `[skip ci]` handoff note).
- **Shipped in `v0.4.0`** (the 13 items of the owner-approved project review):
  - `de3e268`: settings never overwritten while unreadable + last-good copy, cut-off AI answers marked, system
    proxy followed at runtime, loopback always direct, SSE connections reused.
  - `37351d5`: settings dialog destroyed on close and merged field by field, window restored after OCR, one-off
    history target language, deleted history scrubbed from disk.
  - `f0fd88c`: `logs/crash.log` + thread/unraisable hooks, Claude default `claude-haiku-5-5`, no GUI freeze on a
    second screenshot, DeepL keeps traditional Chinese.
  - `ba3d919`: sync network path removed (`WorkerPool`, `QueryContext`, `query()` mirrors).
  - `89e6b78`: docs/README corrections, CI `mypy --platform win32` and token permissions, two e2e checks.

## Key Active Decisions

- Durable architecture/testing rules live in `AGENTS.md` and `docs/*.md` (mechanically enforced in
  `tests/test_agent_docs.py`, `tests/test_invariants.py`, and `tests/test_i18n.py`).
- `claude-opus-5-5` is deliberately not in `RETIRED_DEFAULTS`: it is still available, and an explicit choice of
  it would be stripped. Users who never picked a model move to Haiku with the new default.
- `contents: write` stays on the whole `windows` CI job, because it builds and publishes in one job.

## Verification Status

- **`v0.4.0` (`5ca3ac1`, 2026-12-22)**: branch CI run `51097242571` and release tag run `51099034649` are
  **100% green** (Linux checks with `mypy` for both platforms; Windows unit tests, source and packaged
  `--selftest`, e2e, PyInstaller build, `check_bundle.py`, installer round trip, release publish).
- Local `--selftest` on the owner's Mac fails only `rapidocr`: the OCR assets are not downloaded there
  (`scripts/fetch_ocr_assets.py`); `v0.3.0` behaves the same.

## Next Steps & Open Risks

- Ready for the next work on `claude/keen-mccarthy-czy855` (add a new `## 未发布` section at the top of
  `CHANGELOG.md` on the next user-visible change).
- Not verified with live services: Claude Haiku 5.5 requests (checked against the docs only), the real end
  reasons of each LLM API, and switching a real Windows system proxy while the app runs.
- Hardware-only blind spots outside CI: Chinese with *Windows* OCR, physical multi-monitor / mixed-DPI setups,
  Win11 rounded frame appearance, audible playback, and non-ASCII Windows user profile paths.
