# AGENTS.md

Single source of truth (SSOT) for AI coding agents (Claude Code, Codex, Antigravity) and human contributors.
Codex and Antigravity read this file directly; `CLAUDE.md` only imports it via `@AGENTS.md`. Never add
tool-only rule files (`GEMINI.md`, `AGENTS.override.md`, `.agents/rules/`, subdirectory `AGENTS.md`).

## Working Agreements (Owner's Standing Instructions)

- **Language**: respond to the owner in Simplified Chinese (technical terms may stay English). Code, comments,
  commit messages, and agent docs (`AGENTS.md`, `HANDOFF.md`, `docs/*.md`) are English; UI source strings,
  `README.md`, and `CHANGELOG.md` are Chinese.
- **Branch & git policy**: develop and push on `claude/keen-mccarthy-czy855`. Never commit to `main` directly;
  fast-forward `main` (`git push origin <sha>:refs/heads/main`) only when the owner asks. **No pull requests**
  and **no `v*` tags / GitHub releases** without explicit owner confirmation.
- **Changelog**: every user-visible behavior change gets a bullet under the unreleased version in
  `CHANGELOG.md` in the same commit.
- **Out of scope / rejected approaches** (do not re-propose unless asked):
  - MDict dictionary support and exe/installer code signing: not now.
  - Bing free web scraping (requires scraping anti-abuse tokens): use official Azure Translator API instead.
  - Switching Qt Multimedia to Windows Media Foundation (would save ~35 MB but cannot verify online playback
    in CI without an audio device): shelved, keep FFmpeg.
  - Bare `PySide6` meta-package (pulls WebEngine/PDF): depend on `PySide6-Essentials` + `PySide6-Addons` only
    (enforced by `tests/test_invariants.py`).
  - Inno Setup wizard stays English-only (no official Simplified Chinese translation), and UI language switches
    take effect after restart (no live re-translation).

## Non-Standard Commands & Verification

- **Bootstrap**: on headless Debian/Ubuntu install `libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3`.
  Always install Python deps with `-c constraints.txt` (`pip install -r requirements.txt -r requirements-dev.txt
  -c constraints.txt`) and fetch SHA256-verified OCR binaries/models via `python scripts/fetch_ocr_assets.py`.
- **Checks**:
  ```bash
  ruff check easydict_win tests scripts                                           # CI: 0 errors
  mypy easydict_win && mypy --platform win32 easydict_win                         # CI: 0 errors
  python -m pytest -q                                                             # conftest sets offscreen
  QT_QPA_PLATFORM=offscreen QT_AUDIO_BACKEND=alsa python -m easydict_win --selftest -
  ```
  CLI flags: `--background`, `--text "..."`, `--ocr`, `--quit`, `--selftest [report.json]`. Headless Linux
  containers without PipeWire need `QT_AUDIO_BACKEND=alsa` for `--selftest` to avoid a PySide6 6.12 segfault.
- **Windows-only verification gate**: everything under `easydict_win/platform/` is a no-op on Linux; unit
  tests cover only pure logic. Never claim Windows behavior is verified until the `windows` CI job
  (`.github/workflows/ci.yml`, ~7 min) is green on the pushed commit. Add a scenario in
  `scripts/e2e_windows.py` for new interactive Windows/UI behavior.
- **CI blind spots** (require manual desktop verification): Chinese with *Windows* OCR (unless manual
  `workflow_dispatch` with `install_zh_ocr`; RapidOCR Chinese is tested everywhere), live API-key service
  responses, physical multi-monitor / mixed-DPI setups, Win11 rounded frame look, audible playback, and
  non-ASCII Windows user profile paths.

## Cross-Cutting Architecture Invariants

- **Zero first-imports on worker threads**: with PySide6 loaded, first-time imports run through shiboken's
  import hook and race with GUI-thread cyclic GC on Windows (access violation, never reproduced on Linux).
  Preload modules and HTTP clients on the GUI thread (`QueryController.warm_up()`, `BaseService.preload()`,
  `ocr.preload()`, settings test button). Audited with real sockets by
  `tests/test_query.py::test_no_first_imports_on_worker_threads`, `ocr_worker_imports.py`, and Windows e2e.
- **Mutate `store.settings` in place**: components hold references to the same `Settings` instance. The
  settings dialog edits a deepcopy and copies fields back in place -- never replace `store.settings`.
- **Dynamic services & registration**: users can add multiple custom OpenAI-compatible instances
  (`custom_openai:2`, ...), each a dynamic subclass. Always resolve classes/names via
  `services.service_class(id)` and `service_name(id, settings)`, never direct `SERVICE_CLASSES[id]`. Register
  new built-in services in both `SERVICE_CLASSES` and `DEFAULT_SERVICE_ORDER` (enforced by
  `tests/test_invariants.py`).
- **Query pipeline contract**: `QueryController.started` emits `(qid, request, shown_ids, deferred_ids)` where
  deferred cards run via `run_service(sid, force=False)` on expand -- preserve its 2-argument signature (tests
  and e2e monkeypatch it). Retry (`force=True`) and card collapse call `cancel_service(sid)`; `cancel()` zeroes
  `current_id` so stale queued results are dropped.
- **Trusted language re-detection**: when a trusted service detects a different source language: (1) re-dispatch
  once if the auto target flips (preserving `bypass_cache`); (2) update incrementally via `services_updated` +
  `redetected` if only eligible services change (keeping unchanged cards alive without re-billing); (3) else
  update in place via `redetected` without double-counting history.
- **Short-text offline detection**: `langdetect.detect` ignores stop words below 3 words (so single English
  words stay eligible for Youdao dict) and requires zero Han/Hangul/Kana/Cyrillic chars before choosing a
  Latin language.

## Domain Knowledge Index (Read Matching Doc Before Editing)

- **Win32 Integration & OCR** -> [docs/win32-and-ocr.md](docs/win32-and-ocr.md): Never use `WH_MOUSE_LL`
  with Python callbacks (GIL stalls the cursor); read Raw Input (`WM_INPUT`) before `DispatchMessageW` and use
  fixed-width ctypes structs. Selection tries `CLSID_CUIAutomation8` first (blocking passwords and terminal
  empty-selection `Ctrl+C`), `dpapi._ENTROPY` is immutable, and only the primary `QLockFile` process opens
  `easydict.log` and `crash.log`. RapidOCRLite (`det_tiny` + `rec_small`, never `rec_tiny`) runs via ctypes with `ocr.preload()`,
  5-min idle unload, 8.3 short paths on Windows, white RGBA flattening without double-upscaling, and `\uXXXX`
  Unicode escapes in layout regexes.
- **UI, Streaming & i18n** -> [docs/ui-and-streaming.md](docs/ui-and-streaming.md): Always normalize CRLF and
  run `markdown_fmt._neutralize_markup` before Qt Markdown rendering, avoid hard breaks inside lists, and use
  incremental block commits in `_ResultView` (ignoring `QEvent::Wheel` in `event`/`viewportEvent`/`wheelEvent`).
  `suppress_auto_hide` is a refcount, `PopupButton._hide_timer` must pass explicit timeout on `popup()`, tray
  grace windows prevent instant re-open, and `open_settings()` must stop global hotkeys before `dlg.exec()`
  and `deleteLater()` the dialog.
  Source UI strings are Chinese via `tr()`/`N_()` + `.format()` (never f-strings or shadowing `tr`); `locale_en`
  imports eagerly for worker threads.
- **Services, Network & Storage** -> [docs/services-and-network.md](docs/services-and-network.md): Services
  run only `async def aquery()` on one `AsyncLoopThread` + shared `httpx.AsyncClient` (rebuilt when the system
  proxy changes, loopback always direct), pinning `httpcore`'s async backend because `constraints.txt` omits
  `sniffio`. Read SSE bodies to their end or the connection is not reused; cut-off answers set
  `QueryResult.incomplete` and are never cached. Keep `httpx`/`httpcore` loggers at `WARNING`, format HTML errors
  via `aerror_detail()`, add retired default models to `RETIRED_DEFAULTS`, and keep streaming `ReasoningFilter`
  $O(1)$ per delta. While `ConfigStore.unreadable` is set, never save or act on `settings`; history uses SQLite
  WAL + FTS5 trigram with `LIKE` fallback, scrubs deleted text from disk, and swallows `sqlite3.Error` from
  `QueryWindow`.
- **Release, Packaging, CI & E2E** -> [docs/release-and-ci.md](docs/release-and-ci.md): `__version__` lives
  only in `easydict_win/__init__.py`; PyInstaller explicitly lists Windows OCR assets (excluding Python ML/dev
  stacks) and keeps `Qt6Quick`/`Qt6Qml` for FFmpeg; new native DLL prefixes must be added to `check_bundle.py`'s
  `OURS`. Actions artifact quota is 0.5 GB total (manual dispatch uploads only). Contains Inno Setup shutdown
  rules, Claude Code cloud/Mac release and `workflow_dispatch` fallback procedures, and e2e modal-loop testing.

## Cross-Agent Handoff & Auto-Maintenance

- **On session start**: run `git pull`, read `AGENTS.md` and `HANDOFF.md`, and check `git log -n 10 --oneline`
  and `git status`.
- **Auto-maintenance triggers** (agents must keep docs synchronized in the same task):

| Trigger | Required Sync Action |
| :--- | :--- |
| User-visible behavior or UX change | Add bullet under unreleased version in `CHANGELOG.md` in the same commit |
| New non-obvious pitfall, root-cause fix, or architecture invariant | Update matching `docs/<topic>.md` in place; update its `AGENTS.md` rich summary if a core takeaway changed |
| Dependency, packaging, CI, or release workflow change | Sync `docs/release-and-ci.md` plus `constraints.txt`, `easydict.spec`, or `scripts/check_bundle.py` |
| Task milestone complete or before cross-tool handoff | Run `ruff`, `mypy`, `pytest` and **overwrite** `HANDOFF.md` concisely with current state, decisions, exact verification/CI status, and next steps |

- **Maintenance rules**: edit rules **in place** (rewrite outdated bullets rather than appending contradictions;
  delete only when verified obsolete). Hard limits enforced by `tests/test_agent_docs.py`: `AGENTS.md`
  `<= 200` lines and `<= 22,000` bytes (LF), `HANDOFF.md <= 120` lines, every `docs/*.md` indexed above with a
  non-empty rich summary and valid links. Never squeeze wording or drop rules just to fit -- move area detail
  to `docs/`.
