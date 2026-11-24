# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules and pitfalls belong in `AGENTS.md`.

## Current Status

- **Version**: `0.2.0` (`easydict_win/__init__.py`; not yet tagged for GitHub Release)
- **Active branch**: `claude/keen-mccarthy-czy855` (CI runs on all branches). Development continues here;
  `main` exists and is fast-forwarded to this branch only when the user asks to sync it
  (last synced at `0cc1811`). GitHub's default branch is still the `claude/...` branch.
- **Recent work**:
  - Completed a full codebase audit and fixed 18 latent bugs (High 1–6, Medium 7–12, Low 13–18) with
    regression tests across core, services, platform/Win32, UI, and packaging.
  - Organized fixes into clean logical commits by module and updated durable gotchas in `AGENTS.md`.

## In Progress / Next Steps

- No bugfix or feature is currently mid-flight; monitor the Windows CI run triggered by the latest push
  (including Notepad/SendInput E2E, PyInstaller DLL closure check, packaged selftest, and Inno Setup
  install/uninstall round-trip).
- When ready to cut `v0.2.0`, push a `v0.2.0` tag only when explicitly requested by the user.

## Key Decisions & Rejected Approaches

- **Same-target language re-detection**: Re-dispatch only when the set of accepted services changes (e.g.
  `youdao_dict` becomes eligible after `es/nl -> en`); otherwise keep updating in place via `redetected`
  so `HistoryRecorder` updates `source` without double-counting and existing services aren't re-queried.
- **Windows OCR max dimension**: Respect `OcrEngine.max_image_dimension` at PNG preparation time in Qt
  (`app.image_to_png`) rather than decoding/re-transforming in WinRT, and close WinRT `IClosable` handles
  in `finally`.
- **Installer PowerShell safety**: Pass `{app}` via Inno Setup `WorkingDir: "{app}"` and read
  `(Get-Location).ProviderPath` in `[UninstallRun]` instead of interpolating `{app}` into `-Command`
  (avoids PowerShell `-Command` argument-joining, apostrophe, `$`, and `-like` wildcard issues).
- **QueryWindow height cap**: Keep `_fit_pending` protection for layout-driven resizes while tracking
  `QSizeGrip` press state (`_grip_held`) so diagonal size-grip drags always update `_height_cap`.

## Verification Status

- **Linux lint (`ruff check easydict_win tests scripts`)**: passed (0 issues).
- **Linux typecheck (`mypy easydict_win`)**: passed (0 errors across 40 source files).
- **Linux unit tests (`QT_QPA_PLATFORM=offscreen python -m pytest -q`)**: passed (246 passed, 1 skipped).
- **Windows CI (`.github/workflows/ci.yml`)**: triggered on push (check latest run on `claude/keen-mccarthy-czy855`).

## Open Questions / Risks

- Windows-only code paths (`win32.in_client_area`, `selection.py` `GetClipboardFormatNameW`/bounded
  `wstring_at`, `ocr._windows_recognize` `close()`, `installer.iss` `WorkingDir` uninstall) rely on the
  Windows CI job for runtime verification.
