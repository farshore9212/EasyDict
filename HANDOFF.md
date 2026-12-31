# HANDOFF.md

Only what git does not show: goal, progress, what did not work, next steps (leave out empty ones). Overwrite it, do
not append. Lasting rules belong in [AGENTS.md](AGENTS.md) or `docs/`.

## Current goal

None in progress. `v0.6.0` (`ac82c45`) is released; nothing user-visible is unreleased since then.

## Progress

- Published **`v0.6.0`** (`ac82c45`, 2026-12-31): https://github.com/farshore9212/EasyDict/releases/tag/v0.6.0
  - Assets: `Easydict-0.6.0-setup.exe` (55.9 MB), `Easydict-0.6.0-win-x64-portable.zip` (71.4 MB).
  - CI runs 100% green: branch (`52944980513`), `main` (`52946056067`), and tag `v0.6.0` (`52946061100`).
  - Shipped: two-pass visual and interaction UI polish across all windows and states (light/dark, zh/en), vector
    service brand icons, redrawn app/toolbar icons, and refined Markdown, cards, Settings, History, Screenshot,
    PopupButton, and TrayMenu polish.

## Next steps

To check on a real Windows desktop (not verifiable by Linux offscreen frames or headless Windows CI):

- Glance at the polished `v0.6.0` UI in both light and dark themes on Win11 with native DWM frames, real Segoe UI /
  Microsoft YaHei UI rendering, multi-monitor mixed-DPI screenshot overlay, and audible TTS playback.

Known gaps, not scheduled:

- About 2% of deliberately malformed service answers (JSON of the wrong shape) show the generic "internal error"
  instead of a readable reason.
- Result texts are not reachable with `Tab` (their buttons are).
- Clearing the whole history asks for confirmation but cannot be undone.
