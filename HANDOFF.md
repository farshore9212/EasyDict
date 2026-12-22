# HANDOFF.md

Short-lived working state for seamless handoff across Claude Code, Codex, and Antigravity. **Overwrite**
stale status instead of appending history. Durable rules and pitfalls belong in `AGENTS.md` and `docs/*.md`.

## Current State

- **Latest release**: `v0.3.0` (`0906b0a`, 2026-12-19); `main` is still there.
- **Active branch**: `claude/keen-mccarthy-czy855`, 5 commits ahead of the release (`de3e268`..`89e6b78`), not
  released and not merged to `main`. User-visible changes are listed under `## 未发布` in `CHANGELOG.md`.
- **Contents** (the 13 items of the owner-approved project review):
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

- Branch CI run `51089720117` on `89e6b78` (2026-12-22): **100% green**. Linux 385 passed / 2 skipped, `mypy` for
  both platforms; Windows 384 passed / 3 skipped, source and packaged `--selftest`, 45 e2e scenarios (including
  the new `app_silent_ocr_restores_open_window` and the destroyed settings dialog), PyInstaller build,
  `check_bundle.py`, and the Inno Setup install/upgrade/uninstall round trip.
- Local `--selftest` on the owner's Mac fails only `rapidocr`: the OCR assets are not downloaded there
  (`scripts/fetch_ocr_assets.py`); `v0.3.0` behaves the same.

## Next Steps & Open Risks

- Owner decision: release as 0.4.0 (bump `__version__`, rename `## 未发布`), and fast-forward `main`.
- The release step has not run since the CI permission change; watch it on the next tag.
- Not verified with live services: Claude Haiku 5.5 requests (checked against the docs only), the real end
  reasons of each LLM API, and switching a real Windows system proxy while the app runs.
- Hardware-only blind spots outside CI: Chinese with *Windows* OCR, physical multi-monitor / mixed-DPI setups,
  Win11 rounded frame appearance, audible playback, and non-ASCII Windows user profile paths.
