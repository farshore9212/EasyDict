# HANDOFF.md

Only what git does not show: goal, progress, what did not work, next steps (leave out empty ones). Overwrite it, do
not append. Lasting rules belong in [AGENTS.md](AGENTS.md) or `docs/`.

## Current goal

Cutting release `v0.6.0` on `claude/keen-mccarthy-czy855` (confirmed by owner): waiting for branch CI before
fast-forwarding `main` and tagging `v0.6.0`.

## Progress

- Bumped `easydict_win/__init__.py` and `installer.iss` to `0.6.0` and renamed `## 未发布` in `CHANGELOG.md` to
  `## 0.6.0`.
- Contents of `v0.6.0`: two-pass visual and interaction UI polish across all windows and states (light/dark, zh/en),
  vector service brand icons, redrawn app/toolbar icons, refined Markdown/card/Settings/History/Screenshot/PopupButton/
  TrayMenu polish (previously CI-verified on `7210999`, run `52930467840`).

## Next steps

- Wait for `lint-test` and `windows` CI jobs on `claude/keen-mccarthy-czy855` to turn green.
- Fast-forward `main` to the `Release 0.6.0` commit and publish tag/release `v0.6.0` on that commit.
- Verify the tag CI build attaches `Easydict-0.6.0-setup.exe` and `Easydict-0.6.0-win-x64-portable.zip`, then record
  the release in `HANDOFF.md`.

To check on a real Windows desktop (not verifiable by Linux offscreen frames or headless Windows CI):

- Glance at the polished `v0.6.0` UI in both light and dark themes on Win11 with native DWM frames, real Segoe UI /
  Microsoft YaHei UI rendering, multi-monitor mixed-DPI screenshot overlay, and audible TTS playback.

Known gaps, not scheduled:

- About 2% of deliberately malformed service answers (JSON of the wrong shape) show the generic "internal error"
  instead of a readable reason.
- Result texts are not reachable with `Tab` (their buttons are).
- Clearing the whole history asks for confirmation but cannot be undone.
