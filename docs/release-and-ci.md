# Release, Packaging, CI & E2E Testing

Read this document before changing version metadata, PyInstaller packaging (`easydict.spec`), Inno Setup
(`installer.iss`), bundle checks (`scripts/check_bundle.py`), `.github/workflows/ci.yml`, Windows e2e tests
(`scripts/e2e_windows.py`), or cutting a GitHub release.

## Packaging & Bundle Trimming

- **Version SSOT**: `__version__` lives in `easydict_win/__init__.py` only (`pyproject.toml` reads it
  dynamically, `easydict.spec` writes the Windows exe version resource from it, and CI passes it to
  `installer.iss`).
- **Build & packaging commands**:
  ```bash
  python scripts/fetch_ocr_assets.py              # download SHA256-verified RapidOCRLite + PP-OCRv6 models
  pyinstaller --noconfirm easydict.spec           # -> dist/Easydict/Easydict.exe (entry: scripts/run_easydict.py)
  python scripts/check_bundle.py dist/Easydict    # Windows: verify every bundled DLL import is present
  iscc installer.iss                              # Windows installer (Inno Setup 6)
  python scripts/make_icon.py                     # regenerate easydict_win/resources/easydict.{png,ico}
  ```
- **Exclude dev tools & Python ML stacks**: PyInstaller follows optional imports from the build environment
  (`httpx` CLI -> `rich`/`pygments` -> `Pillow`, `setuptools`, `mypy` helpers). Keep `excludes` in
  `easydict.spec` blocking `PIL`, `numpy`, `yaml`, `cv2`, `onnxruntime`, `rapidocr`, etc. (native RapidOCRLite
  requires none of them).
- **Explicit Windows OCR asset list**: `easydict.spec` verifies `easydict_win/resources/ocr/` contains
  `rapidocrlite.dll` (imports `KERNEL32.dll` only) + the 3 PP-OCRv6 model/dict files before building, and
  explicitly bundles only those exact Windows files (+ optional `LICENSE-rapidocrlite.txt`, app icons, and
  the 4 pre-rendered QSS arrow SVGs in `resources/icons/`) so Linux `.so` binaries or stray files never ship.
  The packaged selftest's critical `rapidocr` check reads Chinese offline and verifies `unload_rapidocr()`.
- **Qt Multimedia trimming hazard (`_DROP_*`)**: the FFmpeg multimedia plugin links against `Qt6Quick` and
  `Qt6Qml` (dropping them made `QMediaPlayer` silently report `NoMedia` with no error). Before trimming any
  other Qt binaries, ensure packaged `--selftest` (`media`/`tts`/`qt_translation`) and `scripts/check_bundle.py`
  stay green.
- **`check_bundle.py` `OURS` allowlist**: `scripts/check_bundle.py` inspects only DLL imports starting with
  prefixes listed in `OURS`. When adding any new native library with a different prefix, add its prefix to
  `OURS` or missing-DLL bugs will pass CI undetected.
- **Inno Setup upgrade & uninstall process shutdown** (`installer.iss`): both `[Code] PrepareToInstall`
  (upgrade) and `[UninstallRun]` (uninstall) run `Easydict.exe --quit` first for a clean shutdown and SQLite
  WAL flush, wait briefly, and only then fall back to PowerShell `Stop-Process -Force` scoped to
  `(Get-Location).ProviderPath` via `WorkingDir` -- never interpolate `{app}` into `-Command` or use `-like`
  wildcards.

## CI Pipeline & Artifact Storage Quota

- `.github/workflows/ci.yml` runs on every push and PR (a newer push to the same branch cancels the prior run;
  full run takes ~7 minutes). Job `lint-test` (Ubuntu: `ruff` including function complexity `<= 15`,
  `mypy` in strict mode for Linux and with `--platform win32`, `pytest` + coverage) gates job `windows`:
  1. Optional Chinese Windows OCR language pack (`workflow_dispatch` with `install_zh_ocr`, 10+ min).
  2. Unit tests (`pytest`) and `--selftest` from source.
  3. `scripts/e2e_windows.py` (drives real `SendInput` keyboard/mouse against Notepad and full `EasydictApp`).
  4. PyInstaller build (`pip freeze`, exe version resource check), `check_bundle.py`, size report, and
     packaged exe `--selftest`.
  5. Portable zip + Inno Setup installer build and install/upgrade/uninstall round trip.
- **Token permissions**: `contents: read` by default; only job `windows` has `contents: write`, because it also
  publishes the release (`permissions` takes no expressions, and a separate job would need the build as an
  artifact, see the quota below). Checkouts use `persist-credentials: false`, so scripts never see the token.
- **0.5 GB Actions artifact quota**: the account shares 0.5 GB of artifact storage across all repositories
  and each build artifact is ~140 MB. Therefore `Upload build` runs **only** on manual `workflow_dispatch`
  without `release_tag` (3-day retention); tagged releases attach `dist/` directly to the GitHub release. Both
  upload steps use `continue-on-error` so a full quota never fails CI or blocks a release.

## Releasing (Owner Confirmation Required)

Never push a `v*` tag or create a GitHub release without the owner's explicit confirmation.

1. Bump `__version__` in `easydict_win/__init__.py` and finalize the version section in `CHANGELOG.md`.
2. Push to `claude/keen-mccarthy-czy855` and wait for CI (`lint-test` + `windows`) to turn green.
3. Fast-forward `main` only when the owner confirms: `git push origin <sha>:refs/heads/main`.
4. Publish tag/release `vX.Y.Z` (triggers release CI to build and attach zip, installer, and notes):
   - **From a Claude Code cloud session** (tag pushes and REST releases API return HTTP 403): attach the
     owner's Mac (`list_computer_folders`, then `request_computer_folder`) and run with the owner's `gh` login:
     ```bash
     gh release create vX.Y.Z --repo farshore9212/EasyDict --target <full sha> \
       --title "Easydict vX.Y.Z" --notes "<CHANGELOG section>"
     ```
   - **Fallback when Mac is offline**: owner creates the release on GitHub Web (Releases -> Draft a new release
     -> new tag `vX.Y.Z`, target `main`, publish).
   - **If tag CI fails** (tag cannot be moved from cloud sessions): fix on `claude/keen-mccarthy-czy855`, sync
     `main`, then trigger `.github/workflows/ci.yml` on `main` via `workflow_dispatch` with `release_tag=vX.Y.Z`
     (tag must match `__version__`), which builds and attaches artifacts + notes to the existing release.

## Testing & E2E Methodology

- **Linux headless `--selftest` audio crash**: on headless Linux containers without PipeWire config, PySide6
  6.12's FFmpeg multimedia backend segfaults in `QMediaPlayer`/`QAudioOutput` unless `QT_AUDIO_BACKEND=alsa`
  is set alongside `QT_QPA_PLATFORM=offscreen`. (`pytest` already sets `QT_QPA_PLATFORM=offscreen` in
  `tests/conftest.py` and mocks `QMediaPlayer`.)
- **Verify bug-guard tests against pre-fix code** (e.g. `git stash push -- easydict_win` then run the test):
  several previously "passing" regression tests here could not actually fail.
- **Font & layout assertions**: Qt's offscreen platform on Windows has no real fonts (text renders far wider
  than on screen) and Linux default fonts vary across machines. Layout overflow checks therefore run two font
  sizes up (16 px) on Linux (`tests/test_i18n.py`) and on the real desktop in Windows e2e
  (`settings_pages_fit_in_both_languages`), never in Windows unit tests.
- **E2E native modal loops & watchdog**: after changing platform or interactive UI behavior, add an e2e
  scenario in `scripts/e2e_windows.py` and read the `[PASS]/[FAIL]` job log after pushing. Any e2e input that
  starts a native modal loop (e.g. `QWindow.startSystemMove()` from the title bar) must be sent from a helper
  thread (`drag_from_thread`) because the modal loop runs inside `processEvents()` waiting for mouse release.
  Each e2e scenario has a 90 s `faulthandler` watchdog that dumps stacks on hang.
