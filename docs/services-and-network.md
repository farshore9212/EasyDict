# Services, Network, Settings & Storage

Read this document before changing translation/dictionary/LLM services (`easydict_win/services/`), async HTTP
networking (`net.py`), query caching/cancellation (`query.py`), config persistence (`config.py`), history
storage (`history.py`), language detection (`langdetect.py`), or single-instance IPC (`single_instance.py`).

## Async Network Engine & Cancellation

- **Async only**: every service implements `async def aquery()` and runs as an `asyncio.Task` on
  `QueryController`'s single `AsyncLoopThread` (`query-io`) using a shared `httpx.AsyncClient`. There is no
  sync `query()` path any more; tests call `service.run_async()` through the `run()` helper in
  `tests/test_services.py`. `Speaker` and `SettingsDialog` start their own loop thread only when none is passed.
- **`sniffio` absence & `httpcore` preload**: `constraints.txt` intentionally omits `sniffio`. Without caching,
  `httpcore 1.0.9` re-imports the missing `sniffio` module on every async lock/backend initialization,
  tripping the zero-worker-thread-imports audit. `net.preload_async_http()` preloads `asyncio`/`anyio`/
  `httpcore._async`/`socksio` on the GUI thread and pins `httpcore`'s `current_async_library` to `"asyncio"`
  when `sniffio` is absent.
- **Cancellation**: `CancelEvent.on_cancel(future.cancel)` cancels the task at any stage. Never close a
  response or socket from another thread: that races with `httpcore`'s stream/pool state machine.
- **Proxies**: `httpx` reads the system proxy only when a client is created, and autostart usually runs before
  the user's proxy program. `net.proxy_key()` is therefore part of the cached client's key, so
  `QueryController.warm_up()` rebuilds the client on the next query after a change. Loopback hosts
  (`localhost`, `127.0.0.1`, `[::1]`) always connect directly (`net.async_loopback_bypass_mounts()`), also with
  the system proxy: `httpx` ignores its exception list on Windows.
- **Connection reuse**: `httpcore` returns a connection to the pool only when the response body was read to its
  end. `aiter_sse()` therefore ends by itself at `[DONE]` / `message_stop` and drains the rest (at most
  `SSE_DRAIN_TIMEOUT`); never `break` out of it. `net.HTTP_LIMITS` keeps idle connections for 30 s.
- **Privacy & logging**: HTTP libraries log full request URLs at `INFO`, and GET-based translation services
  carry user text in query strings. `app.quiet_network_loggers()` keeps `httpx`/`httpcore` at `WARNING` unless
  `--verbose`. Never put API keys in URLs (Google's official key goes in the `X-goog-api-key` header).

## Services, LLMs & Streaming Cost

- `ClaudeService` calls the Anthropic Messages SSE API directly over the shared `ctx.http` client
  (`aiter_sse()`), with no `anthropic` SDK or `httpx2` dependency. Haiku has no refusal fallback models, so no
  `fallbacks` field is sent for it.
- **Cut-off answers**: `astream()` yields a `StreamEnd` for the provider's end reason (`llm.stream_end()`);
  length limits, content filters and a missing end marker set `QueryResult.incomplete`. Such results are shown
  with a notice but never cached, auto-copied or preferred in the history. Unknown reasons count as a normal
  end, and `CustomOpenAIService.reports_end` is `False` because unknown servers may send no marker at all.
- **Error formatting**: upstream failures are frequently HTML pages (Google's "Sorry..." anti-abuse page,
  relay 502 pages). Always build error text via `base.aerror_detail()` (extracts `<title>`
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
  thinking model emits no visible text for a long stretch, so `AsyncQueryContext.partial_ready()` stays `True` and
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
  untouched on `OSError`, moving only damaged files (invalid, empty or zero-filled JSON) to `.json.bak` and
  restoring the copy of the last good start (`config.json.good.bak`). While `store.unreadable` is set,
  `settings` are mere defaults: `save()` refuses, and nothing may act on them (autostart sync, history
  recording and pruning). `EasydictApp._retry_config()` calls `recover()`, which merges the file in place.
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
  - Deletions by the user go through `_scrub()`: `secure_delete` alone leaves stale copies in unused page
    space and in the WAL, so the database is rewritten (`VACUUM`) and the WAL truncated.
- **Single-instance IPC** (`single_instance.py`, `startup.py`): `main()` enforces one instance via `QLockFile` +
  `QLocalServer` supporting messages `show`, `ocr`, `query:<text>`, `quit`, and `noop` (CLI flags:
  `--background`, `--text "..."`, `--ocr`, `--quit`, `--selftest [report.json]`).
