# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Version `0.2.4` released** 2026-12-05: tag `v0.2.4` on `c1d8845` (= `main`, created by the owner on
  the web), tag CI run `47543455358` green, CI attached `Easydict-0.2.4-setup.exe` (61.3 MB) and
  `Easydict-0.2.4-win-x64-portable.zip` (77.8 MB) plus the `CHANGELOG.md` notes.
  - Contents: mouse selection gestures read with Raw Input instead of a `WH_MOUSE_LL` hook. Owner's
    report: the cursor stuttered and jumped after saving the settings, and checking services felt slow
    (Windows waited for the hook's Python callback, which needed the GIL). e2e
    `cursor_not_delayed_while_app_is_busy`: old code max 312 ms per cursor move, new code 0 ms.
- **Previous releases**: `v0.2.3` (`a6e7ccc`, sentence-continuation line joining), `v0.2.2` (`43678cb`,
  native RapidOCRLite), `v0.2.1` (`006c1d2`), `v0.2.0` (`2ab048c`).
- **Branches**: work is on `claude/keen-mccarthy-czy855`; `main` is at `c1d8845` (`v0.2.4`).

## In Progress / Next Steps

- Ask the owner to confirm on their machine that saving the settings / checking services is smooth now
  (CI measures the cursor latency, not how the settings dialog feels).
- Open: owner reported that the enabled Youdao translate service (`youdao`) "did not take effect". The
  code path selects it for sentences and words (checked locally); waiting for the owner to say whether a
  card appears (it is last in the order) and what error it shows. Possible improvement: readable Youdao
  error codes (108 invalid app ID, 110 no bound service instance, 202 signature, 401 overdue, 411 rate).
- Next version: add a `## 0.2.5` section to `CHANGELOG.md` with the first user-visible change.

## Key Decisions (recent, recorded in `AGENTS.md`)

- **Model tier**: empirically benchmarked `PP-OCRv6 tiny` vs `det_tiny + rec_small` vs `det_small + rec_small`
  across 21 rendered Qt samples. Rejected `rec_tiny` (dropped Japanese kana and regressed Traditional Chinese
  / small symbols). Selected `det_tiny + rec_small` (100% accuracy match with `det_small + rec_small`, faster,
  less RAM, 25.36 MB total incl. DLL).
- **Distribution & UX**: kept single zero-config installer with built-in offline OCR; added 5-minute idle
  memory auto-unload; did not add AI Vision OCR (owner declined).

## Verification Status

- **Latest verified code: `c1d8845`** (= `main` = `v0.2.4`; CI run `47394886433` and tag run `47543455358`
  green: Linux `ruff`/`mypy`/`pytest` 260 passed / 1 skipped, Windows unit tests, 42 e2e scenarios,
  PyInstaller build, packaged selftest, installer round trip).
- Documentation-only commits are pushed with `[skip ci]`.

## Open Questions / Risks

- Never verified on real hardware outside CI (see "Not covered by CI" in `AGENTS.md`): Chinese with
  *Windows* OCR, real responses of API-key translation services, multi-monitor / mixed DPI, the
  Windows 11 frame's look, audible playback, and real Windows install paths containing non-ASCII
  characters (the `_c_path` `GetShortPathNameW` → `mbcs` fallback is unit-tested, not run under a
  non-ASCII Windows user profile on CI).
