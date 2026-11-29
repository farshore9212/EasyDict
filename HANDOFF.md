# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Version**: `0.2.2` **released** 2026-11-27: tag `v0.2.2` on `43678cb` (created by the owner on the
  web), tag CI run `45952843890` green, CI attached `Easydict-0.2.2-setup.exe` (61.3 MB) and
  `Easydict-0.2.2-win-x64-portable.zip` (77.8 MB) plus the `CHANGELOG.md` notes.
  - Replaced the heavy Python RapidOCR stack (`rapidocr`, `onnxruntime`, `opencv-python-headless`,
    `numpy`, `Pillow`, `Shapely`, etc.) with native **RapidOCRLite** C ABI (`v5.0.0a16`, Apache-2.0)
    + PP-OCRv6 `det_tiny` (1.74 MB) + `rec_small` (20.25 MB) + `ppocrv6_dict.txt` (0.07 MB), fetched
    with SHA256 verification by `scripts/fetch_ocr_assets.py` into gitignored `easydict_win/resources/ocr/`.
  - Decodes PNG directly via Qt `QImage.Format_RGB888`, disables `use_cls`, handles Windows non-ASCII
    paths via `GetShortPathNameW` → `mbcs` → UTF-8, loads lazily on the worker thread with zero Python
    imports, and unloads the C handle after 5 min idle (`RAPIDOCR_IDLE_UNLOAD_S = 300.0`) or on quit.
- **Measured `v0.2.2` numbers vs `v0.2.1` (`006c1d2`) & `v0.2.0` (`2ab048c`)**:
  - Unpacked `dist/Easydict`: **154.2 MB** (178 files) vs 337.9 MB (`v0.2.1`, **-54.4%**) vs 128.8 MB (`v0.2.0`).
  - `setup.exe`: **61.3 MB** vs 108.4 MB (`v0.2.1`, **-43.5%**) vs 41.5 MB (`v0.2.0`).
  - `portable.zip`: **77.8 MB** vs 150.4 MB (`v0.2.1`, **-48.3%**) vs 57.2 MB (`v0.2.0`).
  - Packaged exe selftest OCR: load **0.15 s** (was 0.37 s), recognize **0.08 s** (was 0.15 s), `unloaded: true`.
- **Previous releases**: `v0.2.1` (`006c1d2`), `v0.2.0` (`2ab048c`).
- **Branches**: work is on `claude/keen-mccarthy-czy855`; `main` is at `43678cb` (`v0.2.2`).

## In Progress / Next Steps

- Unreleased (`CHANGELOG.md` `## 0.2.3`, `__version__` still `0.2.2`): lines that continue a sentence
  are joined before translating (`ocr.continues_sentence` / `ocr.join_soft_breaks`): OCR paragraph
  merging (not for verse) and selected / clipboard text (not for code-like text). Owner's report: a
  web headline "Singapore, meet / your bridge to the / future of money" was translated line by line.
  Rule: previous line ends with a letter (>= 2 words) or a comma/hyphen, next line starts lowercase,
  not a list item. Typed input is left alone.
- Next version: update `CHANGELOG.md`, bump `__version__` & `installer.iss`, sync `main`, tag on web.

## Key Decisions (recent, recorded in `AGENTS.md`)

- **Model tier**: empirically benchmarked `PP-OCRv6 tiny` vs `det_tiny + rec_small` vs `det_small + rec_small`
  across 21 rendered Qt samples. Rejected `rec_tiny` (dropped Japanese kana and regressed Traditional Chinese
  / small symbols). Selected `det_tiny + rec_small` (100% accuracy match with `det_small + rec_small`, faster,
  less RAM, 25.36 MB total incl. DLL).
- **Distribution & UX**: kept single zero-config installer with built-in offline OCR; added 5-minute idle
  memory auto-unload; did not add AI Vision OCR (owner declined).

## Verification Status

- **Latest verified code: `43678cb` (`v0.2.2`)** (tag CI run `45952843890`, both jobs green):
  - Linux (`1m27s`): `ruff` clean, `mypy` 0 errors (40 files), `pytest` 256 passed / 1 skipped.
  - Windows (`5m57s`): `fetch_ocr_assets.py` OK, Windows `pytest` 254 passed / 3 skipped, source selftest
    OK, 41/41 e2e scenarios passed (incl. `app_snip_chinese_with_rapidocr`, `rapidocr_merges_wrapped_lines`,
    `no_first_imports_on_worker_threads`), PyInstaller build + `check_bundle.py` (135 binaries) OK,
    packaged-exe selftest OK, installer silent install/run/uninstall round trip OK, release notes + assets published.
- Documentation-only commits are pushed with `[skip ci]`.

## Open Questions / Risks

- Never verified on real hardware outside CI (see "Not covered by CI" in `AGENTS.md`): Chinese with
  *Windows* OCR, real responses of API-key translation services, multi-monitor / mixed DPI, the
  Windows 11 frame's look, audible playback, and real Windows install paths containing non-ASCII
  characters (the `_c_path` `GetShortPathNameW` → `mbcs` fallback is unit-tested, not run under a
  non-ASCII Windows user profile on CI).
