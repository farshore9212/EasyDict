# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Version**: `0.2.1` **released** 2026-11-26: tag `v0.2.1` on `006c1d2` (created by the owner on the
  web), tag run 42 green, CI attached `Easydict-0.2.1-setup.exe` (108 MB) and
  `Easydict-0.2.1-win-x64-portable.zip` (150 MB) plus the CHANGELOG notes. Contents: RapidOCR bundled as
  the default OCR engine; readable service errors (Google's 429 anti-abuse page).
- **Previous release**: `v0.2.0` (tag on `2ab048c`, files from dispatch run 36).
- **Branches**: work is on `claude/keen-mccarthy-czy855`; `main` is fast-forwarded to it only when the
  owner asks (also as part of a release); GitHub's default branch is still the `claude/...` branch.
- **RapidOCR numbers (CI run 39, `f66f4b4`)**: packaged selftest warm-up 0.37 s, recognition 0.15 s;
  the app folder grew from ~129 MB to ~338 MB (cv2.pyd 86 MB, onnxruntime ~44 MB, models 30 MB, numpy
  OpenBLAS 20 MB); the CI artifact with setup.exe + portable zip is ~258 MB. Possible further trimming:
  Pillow's AVIF plugin (7.5 MB), not done.

## In Progress / Next Steps

- Nothing is mid-flight. Next version: bump `__version__`, add a `CHANGELOG.md` section, sync `main`,
  owner creates the release on the web.
- Optional, not requested: switch GitHub's default branch to `main` (owner only); trim Pillow plugins.

## Key Decisions (recent, not yet reflected elsewhere)

- None pending: the decisions of the last sessions (re-detection re-dispatch rule, OCR size limit,
  installer uninstall script, size-grip height cap, branch workflow, scope) are recorded in `AGENTS.md`.

## Verification Status

- **Latest verified code: `f66f4b4`** (the release commit only bumps the version):
  - Linux: `ruff` clean, `mypy` 0 errors (40 files), `pytest` 253 passed / 1 skipped.
  - Windows CI run 39 green: Windows unit tests, source selftest, 41 e2e scenarios (incl. a Chinese
    snip through the app with RapidOCR and the worker-import audit), PyInstaller build, bundle
    dependency check, packaged-exe selftest, installer install/run/uninstall round trip.
- Documentation-only commits are pushed with `[skip ci]`.

## Open Questions / Risks

- Never verified on real hardware or outside CI (see "Not covered by CI" in `AGENTS.md`): Chinese OCR,
  real responses of the translation services (only the free Youdao dictionary was exercised live),
  multi-monitor / mixed DPI, the Windows 11 frame's look, audible playback.
- The Windows-only code changed by the audit (`win32.in_client_area`, clipboard format filtering and the
  bounded `wstring_at` in `selection.py`, WinRT handle `close()` in `ocr._windows_recognize`, the
  installer's `[UninstallRun]`) passed CI, but CI exercises it only through the existing e2e scenarios
  and the installer round trip (default install path): paths with apostrophes/brackets and unusual
  clipboard formats are covered by unit tests on Linux, not on Windows.
