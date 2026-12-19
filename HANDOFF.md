# HANDOFF.md

Short-lived working state for seamless handoff across Claude Code, Codex, and Antigravity. **Overwrite**
stale status instead of appending history. Durable rules and pitfalls belong in `AGENTS.md` and `docs/*.md`.

## Current State

- **Latest release**: **`v0.3.0`** (`0906b0a`, tagged & published 2026-12-19, `main` synced to `0906b0a`).
  - GitHub Release: https://github.com/farshore9212/EasyDict/releases/tag/v0.3.0
  - Assets: `Easydict-0.3.0-setup.exe` (55.7 MB), `Easydict-0.3.0-win-x64-portable.zip` (71.3 MB).
- **Active branch**: `claude/keen-mccarthy-czy855` (clean, synced with `main` + this `[skip ci]` handoff note).
- **Shipped in `v0.3.0`**:
  - 13-item overhaul (`f59e3a2`, `993f09e`, `273ae29`): native `asyncio` service engine (`AsyncLoopThread`) +
    Windows Winsock2 sync abort (`sock.close()`), CRLF-safe incremental Markdown streaming (`ui/markdown_fmt.py`),
    single-instance IPC split + primary-only rotating log, FTS5 trigram history search + z-order & throttled
    refresh, screenshot/config/clipboard hardening, popup ignore list + fullscreen/terminal empty-selection
    guards, `Speaker` reuse, `ServiceEditor` `取消测试` cancel button, multi-monitor clamp, OCR split without
    double-upscaling, and modular `selftest.py`.
  - Context documentation refactor & guards (`febbeca`): `<200`-line `AGENTS.md` with rich-summary index and
    auto-maintenance triggers, 4 topic docs under `docs/`, mechanized guards (`test_agent_docs.py`,
    `test_invariants.py`, `test_i18n.py`).
  - Test isolation fix (`test_i18n.py`): scoped 16 px QSS to `SettingsDialog` instead of calling
    `qapp.setStyleSheet("")`, avoiding a Qt 6.12 `QStyleSheetStyle` UAF segfault across test orderings.

## Key Active Decisions

- Durable architecture/testing rules live in `AGENTS.md` and `docs/*.md` (and are mechanically enforced in
  `tests/test_agent_docs.py`, `tests/test_invariants.py`, and `tests/test_i18n.py`).
- Kept 38 existing `# noqa: N802` comments in `easydict_win/` untouched (ruff `N` rules are not enabled).

## Verification Status

- **`v0.3.0` (`0906b0a`, 2026-12-19)**:
  - Branch CI run `50468626838`: **100% green** (Linux `lint-test` 54s + Windows 5m7s).
  - Release tag CI run `50469255688`: **100% green** (Linux `lint-test` 1m14s + Windows 4m43s: unit tests,
    source & packaged `--selftest`, 44 e2e scenarios, PyInstaller build, `check_bundle.py`, Inno Setup
    install/upgrade/uninstall round trip, CHANGELOG extraction, and GitHub Release publish).

## Next Steps & Open Risks

- Ready for next feature/fix work on `claude/keen-mccarthy-czy855` (add a new `## 未发布` section at the top
  of `CHANGELOG.md` on the next user-visible change).
- Hardware-only blind spots unverified outside CI: Chinese with *Windows* OCR, live API-key service
  responses, physical multi-monitor / mixed-DPI setups, Win11 rounded frame appearance, audible playback
  (incl. proxied online TTS), and non-ASCII Windows user profile paths.
