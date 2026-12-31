# HANDOFF.md

Only what git does not show: goal, progress, what did not work, next steps (leave out empty ones). Overwrite it, do
not append. Lasting rules belong in [AGENTS.md](AGENTS.md) or `docs/`.

## Current goal

Two-pass visual and interaction UI polish across all windows and states (light/dark, zh/en) on
`claude/keen-mccarthy-czy855`, reviewed via rendered offscreen frames and an independent fresh design-critic subagent.

## Progress

- Completed Pass 1 + independent expert frame critique + Pass 2 across all UI surfaces (`QueryWindow`, `ResultCard`,
  `ResultView`, `EmptyState`, `FloatingWindow`, `InputEdit`, `LanguageBar`, `Skeleton`, `SettingsDialog` / General /
  Hotkeys / Services / About, `HistoryWindow`, `Screenshot` overlay, `PopupButton`, `TrayMenu`, `service_icons.py`,
  `theme.py`, and regenerated `easydict_win/resources/` icons).
- Local verification (Linux headless): `ruff check`, `mypy`, `mypy --platform win32`, full `pytest`, `--selftest -`,
  and `tests/test_agent_docs.py` — pending final push & GitHub Actions CI (`lint-test` + `windows`).

## Next steps

- Push `claude/keen-mccarthy-czy855` and wait for GitHub Actions CI (`lint-test` and `windows`, including
  `scripts/e2e_windows.py`) to finish, then record the CI result here in a `[skip ci]` commit.
- On a real Windows desktop (cannot be verified in Linux/CI): glance at light & dark Win11 native DWM frames,
  Segoe UI / Microsoft YaHei UI font rendering, multi-monitor mixed-DPI screenshot overlay, and audible TTS playback.

Known gaps, not scheduled:

- About 2% of deliberately malformed service answers (JSON of the wrong shape) show the generic "internal error"
  instead of a readable reason.
- Result texts are not reachable with `Tab` (their buttons are).
- Clearing the whole history asks for confirmation but cannot be undone.
