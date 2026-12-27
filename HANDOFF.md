# HANDOFF.md

Unfinished work only: goal, progress, known issues, what did not work, next steps (leave out empty ones). Overwrite
it, do not append. Lasting rules belong in `AGENTS.md` or `docs/`.

## Current goal

None in progress. `v0.5.0` (`fd5f7b6`) is released; nothing user-visible is unreleased since then.

## Known issues

- About 2% of deliberately malformed service answers (JSON of the wrong shape) show the generic "internal error"
  instead of a readable reason.
- Result texts are not reachable with `Tab` (their buttons are).
- Clearing the whole history asks for confirmation but cannot be undone.

## Next steps

- Look at the windows of `v0.5.0` once on a real Windows desktop, light and dark: the visual changes were reviewed
  only on offscreen Linux screenshots.
- Not verified with live services: Claude Haiku 5.5 requests (checked against the docs only) and the real end reasons
  of each LLM API. Not verified on a real system: switching the Windows proxy while the app runs.
- The history was rewritten on 2026-12-27: author and committer emails changed, and so did every later commit id. Do
  not merge or push from a clone that still has the old history, it would bring the old emails back into a public
  repository. Drop this note once the owner confirms that no such clone is left.
