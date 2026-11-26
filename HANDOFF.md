# HANDOFF.md

Short-lived working state for seamless handoff between AI coding tools (ChatGPT/Codex, Claude Code,
Antigravity/Gemini, etc.). Keep this file concise: **replace** obsolete status instead of appending a
long log. Durable rules, pitfalls and the owner's standing decisions belong in `AGENTS.md`.

## Current Status

- **Unreleased work on `claude/keen-mccarthy-czy855`** (HEAD `b10ad76`, after `v0.2.1` release `006c1d2`):
  - Replaced the heavy Python RapidOCR stack (`rapidocr`, `onnxruntime`, `opencv-python-headless`,
    `numpy`, `Pillow`, `Shapely`, etc.) with the official native **RapidOCRLite** C ABI
    (`v5.0.0a16`, Apache-2.0, `rapidocrlite.dll` 3.3 MB / `librapidocrlite.so` 4.8 MB) + PP-OCRv6
    `det_tiny` (1.74 MB) + `rec_small` (20.25 MB) + `ppocrv6_dict.txt` (0.07 MB), fetched with
    SHA256 verification by `scripts/fetch_ocr_assets.py` into gitignored `easydict_win/resources/ocr/`.
  - Decodes PNG directly via Qt `QImage.Format_RGB888` (zero Python ML deps), disables `use_cls`
    (fixes false 180° flip on small upright English lines), handles Windows non-ASCII paths via
    `GetShortPathNameW` → `mbcs` → UTF-8, loads lazily on the worker thread with zero Python imports,
    and automatically unloads the C handle after 5 min idle (`RAPIDOCR_IDLE_UNLOAD_S = 300.0`) or on quit.
- **Measured Windows CI numbers (run `45863249922`, `b10ad76`) vs `v0.2.1` (`006c1d2`) & `v0.2.0` (`2ab048c`)**:
  - Unpacked `dist/Easydict`: **154.2 MB** (178 files) vs 337.9 MB (`v0.2.1`, **-183.7 MB / -54.4%**) vs 128.8 MB (`v0.2.0`, only +25.4 MB).
  - `setup.exe`: **61.30 MB** vs 108.41 MB (`v0.2.1`, **-47.11 MB / -43.5%**) vs 41.53 MB (`v0.2.0`, only +19.77 MB).
  - `portable.zip`: **77.80 MB** vs 150.36 MB (`v0.2.1`, **-72.56 MB / -48.3%**) vs 57.15 MB (`v0.2.0`, only +20.65 MB).
  - Packaged exe selftest OCR: load **0.15 s** (was 0.37 s), recognize **0.08 s** (was 0.15 s), `unloaded: true`.
- **Branches**: work is on `claude/keen-mccarthy-czy855`; `main` is still at `v0.2.1` (`006c1d2`) until
  the owner asks to sync/release. `__version__` is still `0.2.1` (unreleased notes under `## 未发布` in `CHANGELOG.md`).

## In Progress / Next Steps

- Nothing mid-flight; ready for the owner's review or next release (`v0.2.2`: bump `__version__`,
  rename `## 未发布` in `CHANGELOG.md` to `## 0.2.2`, sync `main`, owner creates release tag on web).

## Key Decisions (recent, recorded in `AGENTS.md`)

- **Model tier**: empirically benchmarked `PP-OCRv6 tiny` vs `det_tiny + rec_small` vs `det_small + rec_small`
  across 21 rendered Qt samples. Rejected `rec_tiny` (dropped Japanese kana and regressed Traditional Chinese
  / small symbols). Selected `det_tiny + rec_small` (100% accuracy match with `det_small + rec_small`, faster,
  less RAM, 25.36 MB total incl. DLL).
- **Distribution & UX**: kept single zero-config installer with built-in offline OCR; added 5-minute idle
  memory auto-unload; did not add AI Vision OCR (owner declined).

## Verification Status

- **Latest verified code: `b10ad76`** (CI run `45863249922`, both jobs green):
  - Linux (`1m28s`): `ruff` clean, `mypy` 0 errors (40 files), `pytest` 256 passed / 1 skipped.
  - Windows (`4m31s`): `fetch_ocr_assets.py` OK, Windows `pytest` 254 passed / 3 skipped, source selftest
    OK, 41/41 e2e scenarios passed (incl. `app_snip_chinese_with_rapidocr`, `rapidocr_merges_wrapped_lines`,
    `no_first_imports_on_worker_threads`), PyInstaller build + `check_bundle.py` (135 binaries) OK,
    packaged-exe selftest OK, installer silent install/run/uninstall round trip OK.
- Documentation-only commits are pushed with `[skip ci]`.

## Open Questions / Risks

- Never verified on real hardware outside CI (see "Not covered by CI" in `AGENTS.md`): Chinese with
  *Windows* OCR, real responses of API-key translation services, multi-monitor / mixed DPI, the
  Windows 11 frame's look, audible playback, and real Windows install paths containing non-ASCII
  characters (the `_c_path` `GetShortPathNameW` → `mbcs` fallback is unit-tested, not run under a
  non-ASCII Windows user profile on CI).
