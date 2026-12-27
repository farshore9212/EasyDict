# HANDOFF.md

Short-lived working state for seamless handoff across Claude Code, Codex, and Antigravity. **Overwrite**
stale status instead of appending history. Durable rules and pitfalls belong in `AGENTS.md` and `docs/*.md`.

## Current State

- **Latest release**: **`v0.5.0`** (`fd5f7b6`, tagged & published 2026-12-27).
  - GitHub Release: https://github.com/farshore9212/EasyDict/releases/tag/v0.5.0
  - Assets: `Easydict-0.5.0-setup.exe` (55.7 MB), `Easydict-0.5.0-win-x64-portable.zip` (71.3 MB).
- **Active branch**: `claude/keen-mccarthy-czy855`; `main` is at `fd5f7b6`. Nothing unreleased except this file.
- **Shipped in `v0.5.0`**: a scored review (performance, usability, visuals, stability, code quality), one round
  per lowest score:
  - `26a31ea` visuals: contrast >= 4.5:1, focus and disabled looks, palette for native widgets, Markdown spacing,
    loading skeleton. `835a739` usability: first-run guide, "configure this service", undo of history deletes,
    keyboard operation, accessible names, grouped settings.
  - `cb9738e`..`6d5acc4` code quality, no behavior change: `app.py` split into `startup.py`, `logs.py`, `capture.py`,
    `selection_popup.py`; query window and settings dialog split by part; mypy strict; complexity limit 15.
  - `f5da278`, `418dfd2` performance: settings, font size changes and long texts no longer lay out content twice.
- **Shipped in `v0.4.0`** (the 13 items of the owner-approved project review):
  - `d9e7d79`: settings never overwritten while unreadable + last-good copy, cut-off AI answers marked, system
    proxy followed at runtime, loopback always direct, SSE connections reused.
  - `799c40e`: settings dialog destroyed on close and merged field by field, window restored after OCR, one-off
    history target language, deleted history scrubbed from disk.
  - `1a5f362`: `logs/crash.log` + thread/unraisable hooks, Claude default `claude-haiku-5-5`, no GUI freeze on a
    second screenshot, DeepL keeps traditional Chinese.
  - `89eb7ac`: sync network path removed (`WorkerPool`, `QueryContext`, `query()` mirrors).
  - `4f56f1d`: docs/README corrections, CI `mypy --platform win32` and token permissions, two e2e checks.

- **History rewritten on 2026-12-27**: author/committer emails of some commits were changed on `main` and the working
  branches, so every later commit id changed (same files, messages and dates). The ids here are the new ones; the CI
  runs below ran on the old commits with identical files. Do not merge a clone that still has the old history.

## Key Active Decisions

- Durable architecture/testing rules live in `AGENTS.md` and `docs/*.md` (mechanically enforced in
  `tests/test_agent_docs.py`, `tests/test_invariants.py`, and `tests/test_i18n.py`).
- `claude-opus-5-5` is deliberately not in `RETIRED_DEFAULTS`: it is still available, and an explicit choice of
  it would be stripped. Users who never picked a model move to Haiku with the new default.
- `contents: write` stays on the whole `windows` CI job, because it builds and publishes in one job.

## Verification Status

- **`v0.5.0` (`fd5f7b6`, 2026-12-27)**: branch CI run `52048302103` and release tag run `52049174061` are 100% green.
- **Review work in it**: `ruff`, `mypy` (strict, both platforms) and all tests pass locally, coverage 85%. CI is
  100% green on `418dfd2` (run `51980061398`: Linux checks, Windows unit tests, selftest, e2e, build, installer).
- Refactoring checked against the previous version: parsers, language detection, text layout and UIA walk give the
  same output on about 270,000 generated inputs; position, text and tab order of every control are the same.
- **`v0.4.0` (`0d1aad9`, 2026-12-22)**: branch CI run `51097242571` and release tag run `51099034649` are 100% green.
- Local `--selftest` on the owner's Mac fails only `rapidocr`: the OCR assets are not downloaded there
  (`scripts/fetch_ocr_assets.py`); `v0.3.0` behaves the same.

## Next Steps & Open Risks

- The visual changes in `v0.5.0` were reviewed on offscreen Linux screenshots only and shipped without a look on a
  real Windows desktop: check the windows there once (light and dark).
- Known gaps, not fixed: about 2% of deliberately malformed service answers (JSON of the wrong shape) show the generic
  "internal error" instead of a readable reason; result texts are not reachable with `Tab` (their buttons are);
  clearing the whole history asks for confirmation but cannot be undone.
- Not verified with live services: Claude Haiku 5.5 requests (checked against the docs only), the real end
  reasons of each LLM API, and switching a real Windows system proxy while the app runs.
- Hardware-only blind spots outside CI: Chinese with *Windows* OCR, physical multi-monitor / mixed-DPI setups,
  Win11 rounded frame appearance, audible playback, and non-ASCII Windows user profile paths.
