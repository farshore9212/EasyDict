# AGENTS.md

Easydict for Windows: a translator / dictionary app (Python + PySide6). This file is the single source of truth
for coding agents (Claude Code, Codex, Antigravity). `CLAUDE.md` only imports it. Never add tool-only or nested
rule files (`GEMINI.md`, `AGENTS.override.md`, `.agents/rules/`, `AGENTS.md` in a subdirectory): they drift.

What each module does: section 项目结构 in [README.md](README.md). State of the work: [HANDOFF.md](HANDOFF.md).

## Taking Over & Handing Off (owner's standing instruction)

1. **Before you change a file**, run `git fetch origin` and find the newest work:
   - `git branch -r --no-merged origin/main --sort=-committerdate` lists the branches with work that `main` does not
     have. Unless your task is unrelated, read the `HANDOFF.md` of the newest one and continue from there.
   - `git log --oneline HEAD..origin/main` must print nothing. If you are behind, catch up only with
     `git merge --ff-only`. If that is refused, stop and ask the owner: the clone may still have the history from
     before the rewrite of 2026-12-27, and merging it would bring private email addresses back.
   - Check `HANDOFF.md` against `git status` and `git log`; where they differ, git is right.
2. **After every finished step**, overwrite `HANDOFF.md`, commit it together with the code and push to your working
   branch, never to `main`. Record a CI result later, in a docs-only `[skip ci]` commit pushed on
   its own.
3. **Project knowledge goes into the repository**, never only into a tool's own memory. Merge it into an existing rule
   or replace that one before you add a new one, and correct what became wrong in the same commit. Prefer a test or a
   code comment; what only some tasks need belongs in `docs/`. Keep this file under 12 KB.
4. **The repository is public**: no secrets or personal data in files or commits, and commit only with a noreply
   address. Before a push, `git log --format='%ae%n%ce' | grep -v noreply` must print nothing.

## Working Agreements (owner's decisions)

- **Language**: answer the owner in Simplified Chinese (technical terms may stay English). Code, comments, commit
  messages, `AGENTS.md`, `HANDOFF.md` and `docs/*.md` are English; UI source strings, `README.md` and
  `CHANGELOG.md` are Chinese.
- **Branches**: work on the branch your session was given, or `claude/keen-mccarthy-czy855` if it was given none.
  Never commit to `main`; fast-forward it (`git push origin <sha>:refs/heads/main`) only when the owner asks.
- **No pull request, `v*` tag or GitHub release** without the owner's explicit confirmation.
- **Changelog**: every user-visible change gets a bullet under the unreleased version in `CHANGELOG.md`, in the
  same commit.
- **Decided or rejected** (do not propose again unless asked):
  - The app stays Python + PySide6: no native rewrite.
  - One installer with RapidOCR built in, no second variant. RapidOCR stays the default engine (the owner found
    Windows OCR inaccurate). No AI Vision OCR.
  - Claude defaults to Haiku 5.5, for speed and cost: do not switch the default to a larger model.
  - MDict dictionaries and code signing of the exe / installer: not now.
  - Bing's free web translation needs its anti-abuse token scraped: use the official Azure Translator API.
  - Qt Multimedia keeps FFmpeg. Windows Media Foundation would save ~35 MB, but CI has no audio device to verify
    playback.
  - Depend on `PySide6-Essentials` + `PySide6-Addons`, never the `PySide6` meta-package (pulls WebEngine / PDF).
  - The Inno Setup wizard stays English (no official Simplified Chinese translation). A UI language change takes
    effect after a restart.

## Commands & Verification

```bash
# headless Debian/Ubuntu first: apt-get install libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3
pip install -r requirements.txt -r requirements-dev.txt -c constraints.txt   # always with -c
python scripts/fetch_ocr_assets.py                                           # OCR library + models, not in git
ruff check easydict_win tests scripts
mypy easydict_win && mypy --platform win32 easydict_win
python -m pytest -q
QT_QPA_PLATFORM=offscreen QT_AUDIO_BACKEND=alsa python -m easydict_win --selftest -   # headless: segfaults without alsa
```

- **Windows behavior counts as verified only when the `windows` CI job is green on the pushed commit**:
  `easydict_win/platform/` does nothing on Linux, and unit tests cover only its pure logic. New interactive
  behavior needs a scenario in `scripts/e2e_windows.py`.
- **CI cannot check** (say so instead of claiming it works): Chinese with *Windows* OCR, live services that need an
  API key, multi-monitor / mixed-DPI, the look of Win11 frames, audible playback, non-ASCII Windows profile paths.
- **`[skip ci]` in the subject is for commits that change only docs.** They skip the doc checks too, so run
  `python -m pytest -q tests/test_agent_docs.py` first. Never put it on the last commit of a push that contains
  code, and never tag such a commit: GitHub skips `push` runs because of it, so a release could end up without an
  installer.

## Critical Rules

- **No first import on a worker thread.** With PySide6 loaded, imports run through shiboken's hook and race with
  garbage collection on the GUI thread: an access violation, on Windows only. Preload on the GUI thread
  (`QueryController.warm_up()`, `BaseService.preload()`, `ocr.preload()`).
- **Never replace `store.settings`; change it in place.** All components hold the same instance and would keep
  using the old one.
- **While `ConfigStore.unreadable` is set, do not save or act on `settings`** (autostart, history pruning): they are
  defaults, and the user's real file would be overwritten.
- **Never change `dpapi._ENTROPY`.** Every user's saved API keys would become undecryptable. No test notices.
- **Never use a `WH_MOUSE_LL` hook with a Python callback.** Windows holds every mouse event until it returns, so
  the cursor stutters whenever the GIL is busy. The app reads Raw Input instead.
- **Selection capture must not send `Ctrl+C`** in a password field, or in a terminal without a selection (there it
  is SIGINT). If the clipboard backup failed (`None`), do not restore it: that would wipe the user's data.
- **Privacy**: no API key in a URL (send it in a header) and no user text in the log. HTTP libraries log full URLs
  at `INFO`, so every logging setup must call `logs.quiet_network_loggers()`; no test notices if it does not.
  History the user deletes must also leave the disk (`HistoryStore._scrub()`).

## Domain Knowledge Index

Read the matching file before editing in its area, and only then.

- **Win32 & OCR** -> [docs/win32-and-ocr.md](docs/win32-and-ocr.md): `easydict_win/platform/`, `capture.py`,
  `selection_popup.py`, `logs.py`; ctypes, hotkeys, mouse, clipboard, autostart, OCR models and text layout.
- **UI** -> [docs/ui-and-streaming.md](docs/ui-and-streaming.md): `easydict_win/ui/`, `app.py`, `i18n.py`,
  `locale_en.py`; windows, theme, Markdown and streaming, translations, UI tests.
- **Services & storage** -> [docs/services-and-network.md](docs/services-and-network.md): `services/`, `query.py`,
  `net.py`, `config.py`, `history.py`, `langdetect.py`, `single_instance.py`, `startup.py`; adding a service, changing
  a default model.
- **Release & CI** -> [docs/release-and-ci.md](docs/release-and-ci.md): cutting a release, `easydict.spec`,
  `installer.iss`, `.github/workflows/ci.yml`, dependencies, e2e tests, writing regression tests.
