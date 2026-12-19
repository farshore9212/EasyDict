# HANDOFF.md

Short-lived working state for seamless handoff across Claude Code, Codex, and Antigravity. **Overwrite**
stale status instead of appending history. Durable rules and pitfalls belong in `AGENTS.md` and `docs/*.md`.

## Current State

- **Branch**: `claude/keen-mccarthy-czy855` (`main` fast-forwarded to `febbeca` on 2026-12-19; unreleased work
  after `v0.2.6` / `0c29f92`).
- **Completed**:
  - 13-item architecture, reliability, and UX overhaul (`f59e3a2`, `993f09e`, `273ae29`): native `asyncio`
    service engine (`AsyncLoopThread`) + Windows Winsock2 sync abort (`sock.close()`), CRLF-safe incremental
    Markdown streaming (`ui/markdown_fmt.py`), single-instance IPC split (`single_instance.py`) + primary-only
    rotating log, history z-order & throttled refresh, screenshot/config/clipboard hardening, popup ignore
    list + fullscreen/terminal empty-selection guards, `Speaker` reuse, `ServiceEditor` `取消测试` cancel
    button, multi-monitor clamp, OCR split without double-upscaling, and modular `selftest.py`.
  - Context documentation audit & refactoring (`febbeca`): slimmed `AGENTS.md` (123 lines) with rich-summary
    index and auto-maintenance triggers, split `docs/gotchas.md` into 4 topic docs under `docs/` with 13 newly
    mined source gotchas, and added mechanized invariant/doc guards (`tests/test_agent_docs.py`,
    `tests/test_invariants.py`, `tests/test_i18n.py`).

## Key Active Decisions

- Durable architecture/testing rules are recorded in `AGENTS.md` and `docs/*.md` (and mechanically enforced
  where possible in `tests/test_agent_docs.py`, `tests/test_invariants.py`, and `tests/test_i18n.py`).
- Kept 38 existing `# noqa: N802` comments in `easydict_win/` untouched during the doc/guard refactor to keep
  the diff cleanly scoped (ruff `N` rules are not enabled in `pyproject.toml`).

## Verification Status

- **Commit `febbeca` (`main` synced, 2026-12-19)**:
  - Linux local (`.venv` Python 3.12.16): `ruff` 0 errors, `mypy` 0 errors (45 files), `pytest` **347 passed,
    1 skipped**, `--selftest` **21/21 checks OK**.
  - **GitHub Actions CI run `50466109317`**: **100% green** (Linux `lint-test` + Windows pytest, source &
    packaged `--selftest`, 44 e2e scenarios, PyInstaller build, `check_bundle.py`, and Inno Setup
    install/upgrade/uninstall round trip).

## Next Steps & Open Risks

- Cut next release (`v0.2.7` / `v0.3.0`) only when explicitly requested by the owner (follow
  `docs/release-and-ci.md`).
- Hardware-only blind spots still unverified outside CI: Chinese with *Windows* OCR, live API-key service
  responses, physical multi-monitor / mixed-DPI setups, Win11 rounded frame appearance, audible playback
  (incl. proxied online TTS), and non-ASCII Windows user profile paths.
