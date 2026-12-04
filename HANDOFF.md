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

- Unreleased (`CHANGELOG.md` `## 0.2.4`, `__version__` still `0.2.3`): mouse selection gestures read with
  Raw Input instead of a `WH_MOUSE_LL` hook (`fd001cd`). Owner's report: after saving the settings the
  cursor stuttered and jumped; checking services in the settings felt slow. Cause: Windows waits for the
  hook's Python callback on every mouse event and the callback needs the GIL (held by the GUI thread while
  re-polishing widgets). e2e `cursor_not_delayed_while_app_is_busy` (probe process, GUI thread holding the
  GIL for 1.5 s): old code max 312 ms / avg 26.9 ms per cursor move (run `47391630231`, failed as
  expected), new code max 0 ms / avg 0.2 ms (run `47392502119`, whole run green, 42 e2e scenarios).
- Open: owner reported that the enabled Youdao translate service (`youdao`) "did not take effect". The
  code path selects it for sentences and words (checked locally); waiting for the owner to say whether a
  card appears (it is last in the order) and what error it shows. Possible improvement: readable Youdao
  error codes (108 invalid app ID, 110 no bound service instance, 202 signature, 401 overdue, 411 rate).
- Next version: bump `__version__` & `installer.iss`, sync `main`, owner tags on the web.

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
