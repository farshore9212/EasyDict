# HANDOFF.md

Only what git does not show: goal, progress, what did not work, next steps (leave out empty ones). Overwrite it, do
not append. Lasting rules belong in [AGENTS.md](AGENTS.md) or `docs/`.

## Current goal

None in progress. No user-visible change is waiting for a release.

## Next steps

To check:

- Look at the windows of `v0.5.0` once on a real Windows desktop, light and dark: the visual changes were reviewed
  only on offscreen Linux screenshots.
- Not verified with live services: Claude Haiku 5.5 requests (checked against the docs only) and the real end reasons
  of each LLM API. Not verified on a real system: switching the Windows proxy while the app runs.

Known gaps, not scheduled:

- About 2% of deliberately malformed service answers (JSON of the wrong shape) show the generic "internal error"
  instead of a readable reason.
- Result texts are not reachable with `Tab` (their buttons are).
- Clearing the whole history asks for confirmation but cannot be undone.

Waiting for the owner:

- The history was rewritten on 2026-12-27: author and committer emails changed, and so did every later commit id. The
  owner confirmed that clones with the old history still exist on other machines. Do not pull, merge or push in one:
  save its unpushed work as files or patches, then clone again. Drop this note, and the mention in `AGENTS.md`, once
  the owner confirms that all of them are replaced.
