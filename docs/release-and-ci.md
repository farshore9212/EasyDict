# Release, Packaging, CI & E2E Testing

Read this before cutting a release or changing `easydict.spec`, `installer.iss`, `scripts/check_bundle.py`,
`.github/workflows/ci.yml`, the dependencies or `scripts/e2e_windows.py`, and before writing a regression test.

## Releasing (owner confirmation required)

Never push a `v*` tag or create a GitHub release without the owner's explicit confirmation.

1. Set the version in `easydict_win/__init__.py` **and** in `installer.iss` (`#define AppVersion` and the comment in
   line 1). Everything else reads the first one. CI passes it to the installer, but a local `iscc installer.iss` uses
   the second, and no test compares them. Rename `## 未发布` in `CHANGELOG.md` to `## X.Y.Z`: the tag's CI run fails
   without that section.
2. Push the working branch and wait until both CI jobs (`lint-test`, `windows`) are green.
3. When the owner confirms, fast-forward `main`: `git push origin <sha>:refs/heads/main`.
4. Create the release `vX.Y.Z` on the release commit, not on a later `[skip ci]` commit (see `AGENTS.md`). Its CI run
   builds and attaches the zip, the installer and the notes.
   - **From a Claude Code cloud session** pushing tags and creating releases is refused (HTTP 403). Attach the owner's
     Mac (`list_computer_folders`, then `request_computer_folder`) and use the owner's `gh` login there:
     ```bash
     gh release create vX.Y.Z --repo farshore9212/EasyDict --target <full sha> \
       --title "Easydict vX.Y.Z" --notes "<CHANGELOG section>"
     ```
   - **If the Mac is offline**, the owner creates it on the web (Releases -> Draft a new release -> new tag `vX.Y.Z`,
     target `main`). First check that `main` is at the release commit.
   - **If the tag's CI run fails** (a tag cannot be moved from a cloud session): fix it on the working branch, sync
     `main`, then run `ci.yml` on `main` through `workflow_dispatch` with `release_tag=vX.Y.Z`. The tag must match
     `__version__`.

## Packaging

```bash
python scripts/fetch_ocr_assets.py              # OCR library + models (SHA256-verified)
pyinstaller --noconfirm easydict.spec           # -> dist/Easydict/Easydict.exe
python scripts/check_bundle.py dist/Easydict    # Windows: is every imported DLL in the bundle?
iscc installer.iss                              # Windows: installer (Inno Setup 6)
python scripts/make_icon.py                     # regenerate the app icon and the stylesheet icons
```

- PyInstaller follows optional imports of whatever is installed in the build environment. Keep development tools and
  Python ML packages in the `excludes` of `easydict.spec`.
- `easydict.spec` lists the OCR files one by one, so that a Linux `.so` or a stray file never ships. Add new assets
  there.
- **Do not drop `Qt6Quick` / `Qt6Qml`**: the FFmpeg plugin links against them, and without them audio fails silently.
  After trimming anything else from Qt, the packaged `--selftest` and `check_bundle.py` must stay green.
- `check_bundle.py` checks only DLLs whose prefix is in `OURS`: add the prefix of every new native library, or a
  missing DLL goes unnoticed.
- `installer.iss` asks the app to `--quit` before it stops the process, so that the history database is flushed. Never
  put `{app}` into a PowerShell `-Command` or match paths with `-like`: a path can contain special characters.

## CI

- A push cancels the unfinished run of the same branch (about 8 minutes, `lint-test` before `windows`). Tags are not
  cancelled.
- **Chinese Windows OCR** is tested only in a manual `workflow_dispatch` run with `install_zh_ocr`.
- **`contents: write` stays on the whole `windows` job**, because it builds and publishes; a separate job would need
  the build as an artifact. Everything else has `contents: read`, and checkouts do not keep the token.
- **Artifacts share 0.5 GB across all of the account's repositories**, and one build is about 140 MB. So builds are
  uploaded only by manual runs (3 days), and a full quota must never fail CI (`continue-on-error`).

## Tests

- **Prove that a regression test fails on the code before the fix** (`git stash push -- easydict_win`, run it, then
  `git stash pop`). Several tests here passed either way.
- Never check text widths in unit tests on Windows: the offscreen platform has no real fonts there. Linux unit tests
  check them two font sizes up, and the e2e scenario `settings_pages_fit_in_both_languages` on a real desktop.
- After changing interactive behavior, read the `[PASS]` / `[FAIL]` lines of the e2e step in the job log.
- **e2e input that starts a native modal loop** (dragging the title bar) must come from a helper thread
  (`drag_from_thread`): the loop runs inside `processEvents()` and waits for the mouse button. A watchdog dumps the
  stacks after 90 s.
