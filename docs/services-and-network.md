# Services, Network, Settings & Storage

Read this before changing `services/`, `query.py`, `net.py`, `config.py`, `history.py`, `langdetect.py`,
`single_instance.py` or `startup.py`.

## Network & Queries

- Services implement only `async def aquery()`. All run on one `AsyncLoopThread` with a shared `httpx.AsyncClient`;
  there is no sync path. Tests call them through the `run()` helper in `tests/test_services.py`.
- Cancel with `CancelEvent.on_cancel(future.cancel)`. Never close a response or socket from another thread: that
  races with `httpcore`'s connection pool.
- `constraints.txt` omits `sniffio` on purpose; `net.preload_async_http()` pins `httpcore`'s backend instead.
- `QueryController.started` emits `(qid, request, shown_ids, deferred_ids)`. Deferred cards start on expand through
  `run_service(sid, force=False)`: keep those two parameters, unit tests and e2e replace the method.
- Language re-detection must not query unchanged services again (the user pays for it): only a flipped auto target
  dispatches anew, otherwise `services_updated` / `redetected` update the shown cards in place.
- Anything that asks for a fresh answer must bypass the result cache (`force=True`, `bypass_cache=True`), and
  saving settings that affect queries must clear it (`clear_cache()`).
- `langdetect.detect` goes by the dominant script: a stray character of another script does not change the result.
  Stop words count only from 3 words on, so that single English words still reach the dictionary services. It runs
  on the GUI thread for every query: keep it bounded.

## Services & LLMs

- **New built-in service**: register it in `SERVICE_CLASSES` and `DEFAULT_SERVICE_ORDER`. Declare its keys as
  `ConfigField(kind="secret")`, otherwise they are stored in plain text.
- Users can add several custom services (`custom_openai:2`, ...), each a dynamic subclass: resolve them with
  `service_class(id)` and `service_name(id, settings)`, never `SERVICE_CLASSES[id]`.
- **Error text** always comes from `base.aerror_detail()`: failures are often whole HTML pages. When Google's free
  endpoint blocks a shared exit IP (429 / 403), explain the cause and the alternatives; never scrape tokens or work
  around anti-abuse checks.
- **Model names** go stale within months: check them against the provider's docs, not from memory, and keep model
  fields editable. When a default model is retired, change the default **and** add the old ID to
  `RETIRED_DEFAULTS`, or existing users stay on the dead model.
- `claude-opus-5-5` is deliberately not in `RETIRED_DEFAULTS`: it is still available, and an explicit choice of it
  would be stripped.
- `ClaudeService` speaks the Messages API over `httpx` directly: do not add the `anthropic` SDK (it pulled in 12
  packages).
- `astream()` must yield a `StreamEnd` (`llm.stream_end()`), or every answer counts as cut off. For servers that
  may not send an end marker, set `reports_end = False`.
- Work per streamed chunk must not grow with the length of the answer: rescanning a long `<think>` block on every
  chunk blocked the app for seconds.

## Settings, History & Startup

- `load()` moves only damaged files aside. A file it cannot read stays untouched and sets `unreadable` until
  `recover()` merges it in place (see the critical rule in `AGENTS.md`).
- `HistoryStore` is used on the GUI thread only. `HistoryRecorder` calls made by `QueryWindow` must swallow
  `sqlite3.Error`: a broken history must not break queries.
- Automatic clean-up never deletes a starred entry. Deletions by the user go through `_scrub()`: `secure_delete`
  alone leaves copies in unused page space and in the WAL.
- The single instance accepts `show`, `ocr`, `query:<text>`, `quit` and `noop`. CLI flags: `--background`,
  `--text "..."`, `--ocr`, `--quit`, `--selftest [report.json]`, `--verbose`.
