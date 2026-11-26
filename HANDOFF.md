# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Version**: `0.2.0` **released** on 2026-11-26 (first GitHub release; the repository is private, so
  only people with access can download it). Tag `v0.2.0` points at `2ab048c` and was created by the owner
  on the web, because this cloud session's git proxy rejects tag pushes (see `AGENTS.md`). The tag's own
  CI run (33) failed in the release-notes step (cp1252 console); the attached setup.exe / portable zip and
  the notes come from the `workflow_dispatch` run 36 on `main` at `bb1ba10`, whose app code is identical
  to the tag (only `ci.yml` differs).
- **Branches**: work is on `claude/keen-mccarthy-czy855`. `main` is fast-forwarded to it only when the
  owner asks; `git log origin/main..HEAD` shows what it is missing. GitHub's default branch is still the
  `claude/...` branch (only the owner can change it, in the repository settings).
- **Recent work**: the 0.2.0 features and the codebase audit (see `CHANGELOG.md`), agent files reworked,
  release procedure for cloud sessions (owner creates the release on the web; dispatch with
  `release_tag` attaches a build to an existing release).

- **Unreleased (`CHANGELOG.md` 0.2.1, `__version__` still 0.2.0)**:
  - readable service errors (the owner hit Google's free endpoint returning 429 with its anti-abuse
    HTML page, which was shown raw);
  - RapidOCR 3.10 bundled and the default OCR engine (the owner found Windows OCR inaccurate and chose
    to put it into the single installer rather than ship two variants). Accuracy and size limits were
    measured on rendered samples; the installer size is in the CI "Bundle size" summary.

## In Progress / Next Steps

- Nothing is mid-flight. Next version: bump `__version__`, add a `CHANGELOG.md` section, sync `main`
  (when the owner asks), owner creates the release on the web.
- Optional, not requested: switch GitHub's default branch to `main` (owner only); run CI once with the
  Chinese OCR language pack (`workflow_dispatch`, `install_zh_ocr`); add screenshots to `README.md`.

## Key Decisions (recent, not yet reflected elsewhere)

- None pending: the decisions of the last sessions (re-detection re-dispatch rule, OCR size limit,
  installer uninstall script, size-grip height cap, branch workflow, scope) are recorded in `AGENTS.md`.

## Verification Status

- **App code unchanged since `0cc1811`** (later commits changed only docs and `ci.yml`):
  - Linux: `ruff` clean, `mypy` 0 errors (40 files), `pytest` 246 passed / 1 skipped.
  - Windows CI green on every run since except the v0.2.0 tag run (release-notes step, fixed in
    `bb1ba10`); latest: run 36, the release build -- Windows unit tests, source selftest, 39 e2e
    scenarios, PyInstaller build, bundle dependency check, packaged-exe selftest, installer
    install/run/uninstall round trip, release upload.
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
