# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Version `0.2.3` released** 2026-11-29: tag `v0.2.3` on `a6e7ccc` (= `main`, created by the owner on
  the web), tag CI run 52 (`46266676860`) green, CI attached `Easydict-0.2.3-setup.exe` (61.3 MB) and
  `Easydict-0.2.3-win-x64-portable.zip` (77.8 MB) plus the `CHANGELOG.md` notes.
  - Contents: lines that continue a sentence are joined before translating (`ocr.continues_sentence` /
    `ocr.join_soft_breaks`): OCR paragraph merging (not verse) and selected / clipboard text (not
    code-like text). Owner's report: a web headline "Singapore, meet / your bridge to the / future of
    money" was translated line by line. Typed input is left alone.
  - CI: the Actions artifact storage quota was full on 2026-11-29; uploads are `continue-on-error` with
    `retention-days` 7/14 (see `AGENTS.md`). In run 52 the uploads succeeded again.
- **Previous releases**: `v0.2.2` (`43678cb`, native RapidOCRLite), `v0.2.1` (`006c1d2`), `v0.2.0` (`2ab048c`).
- **Branches**: work is on `claude/keen-mccarthy-czy855`; `main` is at `a6e7ccc` (`v0.2.3`).

## In Progress / Next Steps

- **`0.2.4` ready, awaiting the owner's release on the web**: version bumped in `c1d8845`, CI run
  `47394886433` green (Linux + Windows, e2e, build, packaged selftest, installer round trip), `main`
  fast-forwarded to `c1d8845`. Owner: Releases → Draft a new release → tag `v0.2.4`, target `main`.
  Contents: mouse selection gestures read with Raw Input instead of a `WH_MOUSE_LL` hook. Owner's report:
  the cursor stuttered and jumped after saving the settings, and checking services felt slow. e2e
  `cursor_not_delayed_while_app_is_busy`: old code max 312 ms per cursor move, new code 0 ms.
- Open: owner reported that the enabled Youdao translate service (`youdao`) "did not take effect". The
  code path selects it for sentences and words (checked locally); waiting for the owner to say whether a
  card appears (it is last in the order) and what error it shows. Possible improvement: readable Youdao
  error codes (108 invalid app ID, 110 no bound service instance, 202 signature, 401 overdue, 411 rate).
- After the release: set this file's status to "released" with the tag run id and file sizes.

## Key Decisions (recent, recorded in `AGENTS.md`)

- **Model tier**: empirically benchmarked `PP-OCRv6 tiny` vs `det_tiny + rec_small` vs `det_small + rec_small`
  across 21 rendered Qt samples. Rejected `rec_tiny` (dropped Japanese kana and regressed Traditional Chinese
  / small symbols). Selected `det_tiny + rec_small` (100% accuracy match with `det_small + rec_small`, faster,
  less RAM, 25.36 MB total incl. DLL).
- **Distribution & UX**: kept single zero-config installer with built-in offline OCR; added 5-minute idle
  memory auto-unload; did not add AI Vision OCR (owner declined).

## Verification Status

- **Latest verified code: `a6e7ccc`** (= `main` = `v0.2.3`; CI run 50 `46264404292` and tag run 52 `46266676860` green; run 49 on
  `963c0a9` passed every test/build step and failed only on the artifact quota).
  - Linux (this session): `ruff` clean, `mypy` 0 errors (40 files), `pytest` 258 passed / 1 skipped.
  - Windows: unit tests, source selftest, e2e, PyInstaller build, bundle check, packaged selftest,
    installer round trip all green.
- Documentation-only commits are pushed with `[skip ci]`.

## Open Questions / Risks

- Never verified on real hardware outside CI (see "Not covered by CI" in `AGENTS.md`): Chinese with
  *Windows* OCR, real responses of API-key translation services, multi-monitor / mixed DPI, the
  Windows 11 frame's look, audible playback, and real Windows install paths containing non-ASCII
  characters (the `_c_path` `GetShortPathNameW` → `mbcs` fallback is unit-tested, not run under a
  non-ASCII Windows user profile on CI).
