# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Version `0.2.3` ready, awaiting the owner's release on the web**: `__version__` and `installer.iss`
  bumped (`963c0a9`), `main` fast-forwarded to `a6e7ccc` (CI run 50, `46264404292`, green: Linux +
  Windows tests, e2e, build, packaged selftest, installer round trip). The owner creates tag `v0.2.3`
  (target `main`) under Releases; the tag's CI run attaches setup.exe + portable zip + notes.
  - Contents: lines that continue a sentence are joined before translating (`ocr.continues_sentence` /
    `ocr.join_soft_breaks`): OCR paragraph merging (not verse) and selected / clipboard text (not
    code-like text). Owner's report: a web headline "Singapore, meet / your bridge to the / future of
    money" was translated line by line. Typed input is left alone.
  - CI: run 49 hit "Artifact storage quota has been hit" in upload-artifact (all tests had passed);
    uploads are now `continue-on-error` with `retention-days` 7/14 (see `AGENTS.md`). Old artifacts
    still count until they expire or are deleted in the Actions tab.
- **Previous release**: `v0.2.2` (`43678cb`): native RapidOCRLite replaced the Python RapidOCR stack
  (setup.exe 61.3 MB, portable zip 77.8 MB; details in `AGENTS.md` OCR section and `CHANGELOG.md`).
- **Branches**: work is on `claude/keen-mccarthy-czy855`; `main` is at `a6e7ccc`.

## In Progress / Next Steps

- Owner: publish `v0.2.3` on the web. Then check the tag's CI run; if it fails, fix on the branch, sync
  `main`, and dispatch CI on `main` with `release_tag=v0.2.3` (see `AGENTS.md`).
- After the release, set this file's status to "released" with the run id and file sizes.

## Key Decisions (recent, recorded in `AGENTS.md`)

- **Model tier**: empirically benchmarked `PP-OCRv6 tiny` vs `det_tiny + rec_small` vs `det_small + rec_small`
  across 21 rendered Qt samples. Rejected `rec_tiny` (dropped Japanese kana and regressed Traditional Chinese
  / small symbols). Selected `det_tiny + rec_small` (100% accuracy match with `det_small + rec_small`, faster,
  less RAM, 25.36 MB total incl. DLL).
- **Distribution & UX**: kept single zero-config installer with built-in offline OCR; added 5-minute idle
  memory auto-unload; did not add AI Vision OCR (owner declined).

## Verification Status

- **Latest verified code: `a6e7ccc`** (= `main`, CI run 50 `46264404292`, both jobs green; run 49 on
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
