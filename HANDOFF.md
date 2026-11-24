# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules and pitfalls belong in `AGENTS.md`.

## Current Status

- **Version**: `0.2.0` (`easydict_win/__init__.py`; not yet tagged for GitHub Release)
- **Active branch**: `claude/keen-mccarthy-czy855` (future work may use any branch name — CI now runs on all branches)
- **Recent baseline**:
  - `a06d340`: fixed review findings, locked dependencies in `constraints.txt`, switched to split `PySide6-Essentials` + `PySide6-Addons` wheels.
  - Cross-AI handoff infrastructure added: `AGENTS.md` (single source of truth), thin pointers `CLAUDE.md` & `GEMINI.md`, `HANDOFF.md`, branch-agnostic CI trigger in `.github/workflows/ci.yml`, and AI tool local directories added to `.gitignore`.

## In Progress / Next Steps

- No feature or bugfix is currently mid-flight; repository is ready for the next task.
- When ready to cut `v0.2.0`, push a `v0.2.0` tag only when explicitly requested by the user.

## Key Decisions & Rejected Approaches

- **Single source of truth via thin pointers (no symlinks)**: `AGENTS.md` holds all instructions; `CLAUDE.md` and `GEMINI.md` only reference it. Avoided git symlinks because Windows checkouts without Developer Mode materialize them as plain text files.
- **Branch-agnostic CI**: `.github/workflows/ci.yml` triggers `push` on `branches: ["**"]` instead of `["main", "claude/**"]`, keeping `concurrency` cancellation on non-tag refs so switching AI tools/branch conventions never skips Windows E2E verification.

## Verification Status

- **Linux lint (`ruff`)**: `ruff check easydict_win tests scripts` passed.
- **Linux `mypy` / `pytest` & Windows CI**: not yet run locally in this container (runtime deps not installed); push to trigger `.github/workflows/ci.yml` (`lint-test` + `windows` selftest/E2E/packaging).

## Open Questions / Risks

- None currently.
