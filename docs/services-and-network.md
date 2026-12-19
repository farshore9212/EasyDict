# Services, Network, Settings & Storage

Read this document before changing translation/dictionary/LLM services (`easydict_win/services/`), async HTTP
networking (`net.py`), query caching/cancellation (`query.py`), config persistence (`config.py`), history
storage (`history.py`), language detection (`langdetect.py`), or single-instance IPC (`single_instance.py`).

## Async Network Engine & Cancellation

- **Native async + automatic sync fallback**: all built-in services implement native `async def aquery()`
  alongside `@builtin_sync_query def query()` (sharing pure request/parse helpers) and execute as
  `asyncio.Task`s on `QueryController`'s single `AsyncLoopThread` (`query-io`) using a shared
  `httpx.AsyncClient`. Sync-only or monkeypatched services automatically fall back to `query.WorkerPool`
  (plain Python threads, not `QThreadPool`/`QRunnable`; emitting Qt signals from them is safe).
- **`sniffio` absence & `httpcore` preload**: `constraints.txt` intentionally omits `sniffio`. Without caching,
  `httpcore 1.0.9` re-imports the missing `sniffio` module on every async lock/backend initialization,
  tripping the zero-worker-thread-imports audit. `net.preload_async_http()` preloads `asyncio`/`anyio`/
  `httpcore._async`/`socksio` on the GUI thread and pins `httpcore`'s `current_async_library` to `"asyncio"`
  when `sniffio` is absent.
- **Winsock2 sync cancellation**: for sync callers, `services/base.py:abort_sync_response()` aborts stalled
  streams via `sock.shutdown(SHUT_RDWR)` **plus** raw `sock.close()` on `win32` (Winsock2 `shutdown(SD_BOTH)`
  does not reliably wake a blocked `recv()`). Never call cross-thread `resp.close()`, which races with
  `httpcore`'s stream/pool state machine.
- **Proxy loopback bypass**: explicit HTTP/SOCKS proxies configured in settings automatically bypass loopback
  hosts (`localhost`, `127.0.0.1`, `[::1]`) via `net.loopback_bypass_mounts()` /
  `net.async_loopback_bypass_mounts()` so local LLMs (Ollama / LM Studio) continue working alongside a proxy.
- **Privacy & logging**: HTTP libraries log full request URLs at `INFO`, and GET-based translation services
  carry user text in query strings. `app.quiet_network_loggers()` keeps `httpx`/`httpcore` at `WARNING` unless
  `--verbose`. Never put API keys in URLs (Google's official key goes in the `X-goog-api-key` header).

## Services, LLMs & Streaming Cost

- `ClaudeService` calls the Anthropic Messages SSE API directly over the shared `ctx.http` client (`iter_sse()`
  / `aiter_sse()`), with no `anthropic` SDK or `httpx2` dependency.
- **Error formatting**: upstream failures are frequently HTML pages (Google's "Sorry..." anti-abuse page,
  relay 502 pages). Always build error text via `base.error_detail()` / `aerror_detail()` (extracts `<title>`
  or JSON message, max 200 chars), never the raw body. When Google's free endpoint returns 429/403 from a
  shared VPN/proxy exit IP, explain the cause and point users to another node, the official API key, or other
  services -- never scrape tokens or work around anti-abuse checks.
- **Model lifecycle & options**: LLM model IDs go stale within months (e.g. DeepSeek retired `deepseek-chat`,
  Gemini 2.5 was shut down). Verify current model names against provider docs instead of memory, and keep
  model fields as editable combos. Reasoning models reject `temperature` and think slowly by default
  (`reasoning_effort`, DeepSeek `thinking`).
- `ServiceEditor` instances in `SettingsDialog` are created lazily (`_LazyEditors`) to keep dialog startup
  fast. `ServiceEditor.apply()` persists only options that differ from the field default, and
  `services.normalize_options()` strips stored values matching current defaults or `RETIRED_DEFAULTS` on load.
  Whenever a default model is retired, update the default **and** add the old model ID to `RETIRED_DEFAULTS`
  so existing configs do not stay pinned to the dead model.
- **Streaming delta cost**: work per streamed chunk must be $O(1)$ without rescanning accumulated text. A
  thinking model emits no visible text for a long stretch, so `QueryContext.partial_ready()` stays `True` and
  throttling never engages (joining + `strip_reasoning` per delta cost 3.4 s of GIL-holding CPU on a 40K-char
  `<think>` block). `llm.ReasoningFilter` scans each delta once, is property-tested to match `strip_reasoning`
  on every prefix (`text()`), and keeps `visible()` empty while buffered text could still be an opening tag.
- **Offline language detection cost**: `langdetect.detect` runs on the GUI thread on every query and is linear
  in input length (1M chars took 0.7 s). Keep it bounded by sampling at most `DETECT_SAMPLE` chars (half from
  each end) with an ASCII fast path.
- **In-memory result cache**: `QueryController` caches recent service results (LRU 256, TTL 300 s). Cache is
  bypassed/cleared by `force=True` (retry), `bypass_cache=True` (`requery()`, which must be preserved across
  target-flipping `_maybe_redetect`), and saving query-relevant settings (`clear_cache()`).

## Settings Persistence, History & Single-Instance IPC

- **`ConfigStore` safety**: `load()` retries transient `PermissionError` up to 3 times and leaves `config.json`
  untouched on `OSError`, only moving corrupt files to `.json.bak` on `(UnicodeDecodeError, json.JSONDecodeError)`.
  On POSIX (`os.name != "nt"`), `save()` writes `config.json` with mode `0o600`. Options with
  `ConfigField.kind == "secret"` are plaintext in memory and transparently DPAPI-encrypted (`dpapi:<base64>`)
  on Windows inside `ConfigStore.load()`/`save()`. Unknown keys and mismatched types are ignored on load.
- **History SQLite storage** (`history.py`, GUI thread only, one row per text + target language):
  - Uses WAL mode (`PRAGMA journal_mode=WAL`, `synchronous=NORMAL`), an external-content FTS5 `trigram` table
    (`history_fts`, auto-rebuilt for legacy DBs), a partial index + cached non-favorite count to avoid
    `COUNT(*)` scans, and batched start/favorite transactions.
  - `HistoryStore.search()` falls back to `LIKE` for queries shorter than 3 characters, queries containing
    `\x00`, or any `sqlite3.OperationalError`.
  - Automatic row deletion goes only through `discard_unused()` (never deletes a starred entry; automatic
    target-flipping re-dispatch passes `discard_answered=True` to drop the wrong-target fresh row).
  - Every `HistoryRecorder` call invoked from `QueryWindow` must swallow `sqlite3.Error`.
- **Single-instance IPC** (`single_instance.py`, `app.py`): `main()` enforces one instance via `QLockFile` +
  `QLocalServer` supporting messages `show`, `ocr`, `query:<text>`, `quit`, and `noop` (CLI flags:
  `--background`, `--text "..."`, `--ocr`, `--quit`, `--selftest [report.json]`).
