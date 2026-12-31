# HANDOFF.md

Only what git does not show: goal, progress, what did not work, next steps (leave out empty ones). Overwrite it, do
not append. Lasting rules belong in [AGENTS.md](AGENTS.md) or `docs/`.

## Current goal

None in progress. Two-pass visual and interaction UI polish across all windows and states (light/dark, zh/en) is
complete, CI-verified, and synced to `main` (unreleased under `## 未发布`).

## Progress

- Completed Pass 1 + independent fresh expert frame critique + Pass 2 across all UI surfaces (`QueryWindow`,
  `ResultCard`, `ResultView`, `EmptyState`, `FloatingWindow`, `InputEdit`, `LanguageBar`, `Skeleton`,
  `SettingsDialog` / General / Hotkeys / Services / About, `HistoryWindow`, `Screenshot` overlay, `PopupButton`,
  `TrayMenu`, `service_icons.py`, `theme.py`, and regenerated `easydict_win/resources/` icons).
- GitHub Actions CI green on `7210999` (run `52930467840`):
  - `lint-test` (Linux): `ruff`, `mypy`, `mypy --platform win32`, full `pytest` with coverage all passed.
  - `windows`: Windows unit tests, source & packaged `--selftest` (`failed_critical: []`), `45/45` e2e scenarios
    (including `settings_pages_fit_in_both_languages` with `overflow_px: {}` on Segoe UI and
    `app_auto_height_and_native_frame`), PyInstaller bundle check, and Inno Setup install/upgrade/uninstall round trip
    all passed.

## Next steps

To check on a real Windows desktop (not verifiable by Linux offscreen frames or headless Windows CI):

- Glance at the polished UI in both light and dark themes on Win11 with native DWM frames, real Segoe UI /
  Microsoft YaHei UI rendering, multi-monitor mixed-DPI screenshot overlay, and audible TTS playback.
- Cut a release only when the owner explicitly asks (use a non-`[skip ci]` release commit per
  [docs/release-and-ci.md](docs/release-and-ci.md)).

Known gaps, not scheduled:

- About 2% of deliberately malformed service answers (JSON of the wrong shape) show the generic "internal error"
  instead of a readable reason.
- Result texts are not reachable with `Tab` (their buttons are).
- Clearing the whole history asks for confirmation but cannot be undone.
