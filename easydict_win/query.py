"""Runs a query against all enabled services concurrently.

Native async services run as ``asyncio.Task``s on a single dedicated background I/O thread
(``AsyncLoopThread`` + shared ``httpx.AsyncClient``), allowing clean cancellation at any
stage (DNS, TCP, TLS, response headers, streaming or non-streaming body) without spawning
per-service OS threads or closing sockets cross-thread. Custom/monkeypatched sync services
fall back transparently to :class:`WorkerPool`.
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
import json
import logging
import queue
import threading
import time
from collections import OrderedDict
from typing import Any, Protocol

import httpx
from PySide6.QtCore import QObject, QTimer, Signal

from .config import ConfigStore
from .i18n import language, tr
from .langdetect import detect
from .languages import AUTO, pick_target
from .net import (
    HTTP_LIMITS,
    AsyncLoopThread,
    build_async_http_client,
    loopback_bypass_mounts,
    normalize_proxy,
    preload_async_http,
    proxy_key,
    user_agent,
)
from .services import (
    AsyncQueryContext,
    BaseService,
    CancelEvent,
    Cancelled,
    QueryContext,
    QueryRequest,
    QueryResult,
    ServiceError,
    service_class,
    supports_native_async,
)

log = logging.getLogger(__name__)

# services whose language detection is trusted more than the offline heuristic
_TRUSTED_DETECTORS = ("google", "deepl", "baidu", "azure", "tencent", "youdao")
_PARTIAL_INTERVAL = 0.06
RESULT_CACHE_SIZE = 256
RESULT_CACHE_TTL_S = 300.0


class _ResultCache:
    """Bounded LRU+TTL cache of successful non-empty query results (GUI thread only)."""

    def __init__(self, max_size: int = RESULT_CACHE_SIZE, ttl: float = RESULT_CACHE_TTL_S) -> None:
        self._max_size = max_size
        self._ttl = ttl
        self._entries: OrderedDict[tuple[Any, ...], tuple[float, QueryResult]] = OrderedDict()

    def get(self, key: tuple[Any, ...]) -> QueryResult | None:
        item = self._entries.get(key)
        if item is None:
            return None
        expires_at, result = item
        if time.monotonic() >= expires_at:
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return result

    def put(self, key: tuple[Any, ...], result: QueryResult) -> None:
        if result.is_empty() or result.incomplete:
            return
        self._entries[key] = (time.monotonic() + self._ttl, result)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_size:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()


def build_http_client(proxy: str, timeout: float, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    if transport is not None:  # selftest / tests: in-memory transport, no proxy
        return httpx.Client(transport=transport, follow_redirects=True)
    timeout = max(1.0, float(timeout))
    return httpx.Client(
        proxy=normalize_proxy(proxy),
        mounts=loopback_bypass_mounts(),
        limits=HTTP_LIMITS,
        timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
        follow_redirects=True,
        headers={"User-Agent": user_agent()},
    )


class _Runnable(Protocol):
    def run(self) -> None: ...


class WorkerPool:
    """A small pool of daemon worker threads fed from a queue.

    Deliberately not QThreadPool + QRunnable: a Python QRunnable subclass has its
    lifetime split between C++ (autoDelete) and Python, and on Windows that crashed
    in the garbage collector while a job was running. Plain Python objects on
    Python threads avoid the problem; Qt signals emitted from these threads are
    queued to the GUI thread as usual. Daemon threads never block quitting.
    """

    def __init__(self, max_threads: int = 8, idle_timeout: float = 60.0, min_threads: int = 2) -> None:
        self._queue: queue.SimpleQueue[_Runnable] = queue.SimpleQueue()
        self._max_threads = max_threads
        self._idle_timeout = idle_timeout
        self._min_threads = max(0, min_threads)
        self._threads: list[threading.Thread] = []
        self._thread_seq = itertools.count(1)
        self._outstanding = 0  # queued + running
        self._queued = 0       # submitted, not yet picked up by a worker
        self._idle = 0         # workers waiting for a job
        self._cond = threading.Condition()

    @property
    def thread_count(self) -> int:
        with self._cond:
            return len([t for t in self._threads if t.is_alive()])

    def set_max_threads(self, count: int) -> None:
        with self._cond:
            self._max_threads = max(1, count)

    def start(self, job: _Runnable) -> None:
        with self._cond:
            self._outstanding += 1
            self._queued += 1
            self._queue.put(job)
            self._threads = [t for t in self._threads if t.is_alive()]
            # a new thread only when the idle workers cannot take everything that is queued
            if self._queued > self._idle and len(self._threads) < self._max_threads:
                t = threading.Thread(target=self._work, name=f"query-{next(self._thread_seq)}", daemon=True)
                self._threads.append(t)
                t.start()

    def clear(self) -> int:
        """Drop jobs that have not started yet; returns how many were dropped."""
        with self._cond:
            dropped = 0
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
                dropped += 1
            if dropped:
                self._outstanding -= dropped
                self._queued -= dropped
                self._cond.notify_all()
            return dropped

    def wait_for_done(self, timeout_ms: int) -> bool:
        with self._cond:
            return self._cond.wait_for(lambda: self._outstanding <= 0, timeout_ms / 1000)

    def _work(self) -> None:
        me = threading.current_thread()
        while True:
            with self._cond:
                self._idle += 1
            try:
                job = self._queue.get(timeout=self._idle_timeout if self._idle_timeout > 0 else None)
            except queue.Empty:
                with self._cond:
                    self._idle -= 1
                    if self._queued == 0 and len(self._threads) > self._min_threads:
                        self._threads = [t for t in self._threads if t is not me and t.is_alive()]
                        return
                continue
            with self._cond:
                self._idle -= 1
                self._queued -= 1
            try:
                job.run()
            except Exception:  # pragma: no cover - _Job.run already catches everything
                log.exception("worker job crashed")
            finally:
                with self._cond:
                    self._outstanding -= 1
                    self._cond.notify_all()


class _Job:
    def __init__(self, controller: QueryController, qid: int, service: BaseService,
                 req: QueryRequest, cancel: CancelEvent) -> None:
        self.controller, self.qid, self.service, self.req, self.cancel = controller, qid, service, req, cancel

    def _on_partial(self, text: str) -> None:
        if not self.cancel.is_set():
            self.controller._emit_job_event(self.cancel, "partial", self.qid, self.service.id, text)

    def run(self) -> None:
        sid = self.service.id
        if self.cancel.is_set():  # superseded while waiting in the pool queue
            return
        try:
            http = self.controller.http()
        except Exception as e:  # invalid proxy URL (ValueError, httpx.InvalidURL), missing SOCKS support...
            if not self.cancel.is_set():
                self.controller._emit_job_event(
                    self.cancel, "failed", self.qid, sid, tr("代理设置无效：{e}").format(e=e))
            return
        try:
            ctx = QueryContext(http, self.cancel, self._on_partial, partial_interval=_PARTIAL_INTERVAL)
            result = self.service.run(self.req, ctx)
        except Cancelled:
            return
        except ServiceError as e:
            if not self.cancel.is_set():
                self.controller._emit_job_event(self.cancel, "failed", self.qid, sid, str(e))
            return
        except Exception as e:  # never let a worker crash silently (e.g. a bad proxy URL)
            log.exception("service %s crashed", sid)
            if not self.cancel.is_set():
                self.controller._emit_job_event(
                    self.cancel, "failed", self.qid, sid, tr("内部错误：{e!r}").format(e=e))
            return
        if not self.cancel.is_set():
            self.controller._emit_job_event(self.cancel, "finished", self.qid, sid, result)


class QueryController(QObject):
    #: (query id, request, service ids shown in order, ids deferred until expanded)
    started = Signal(int, object, list, list)
    #: (query id, request, updated service ids in order, newly added ids, newly added deferred ids)
    services_updated = Signal(int, object, list, list, list)
    partial = Signal(int, str, str)
    finished = Signal(int, str, object)
    failed = Signal(int, str, str)
    #: (query id, request): a trusted service corrected the detected source language
    redetected = Signal(int, object)
    #: internal delivery channel that filters already-cancelled per-service events on the GUI thread
    _job_event = Signal(object, str, int, str, object)

    #: selftest/tests inject an ``httpx.MockTransport`` here
    transport: httpx.BaseTransport | httpx.AsyncBaseTransport | None = None

    def __init__(self, store: ConfigStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = store
        # Primary I/O path: one daemon asyncio thread + shared httpx.AsyncClient.
        self._async = AsyncLoopThread(name="query-io")
        self._async_cond = threading.Condition()
        self._async_outstanding = 0
        # Fallback pool for custom/monkeypatched sync services.
        self.pool = WorkerPool(32)
        self._ids = itertools.count(1)
        self._cancel: CancelEvent | None = None
        self._service_cancels: dict[str, CancelEvent] = {}
        self._shown: list[str] = []
        self._http: httpx.Client | None = None
        self._http_key: tuple | None = None
        self._http_error: tuple[tuple, Exception] | None = None
        self._async_http: httpx.AsyncClient | None = None
        self._async_http_key: tuple | None = None
        self._async_http_error: tuple[tuple, Exception] | None = None
        self._http_lock = threading.Lock()
        self._stale_clients: list[tuple[threading.Timer, httpx.Client]] = []
        self._stale_async_clients: list[tuple[threading.Timer, httpx.AsyncClient]] = []
        self._cache = _ResultCache()
        self._job_cache_keys: dict[tuple[int, str], tuple[Any, ...]] = {}
        self.current_id = 0
        self.current_request: QueryRequest | None = None
        self._redetected = False
        #: the current query was dispatched again by language re-detection (same text)
        self.redispatched = False
        self._target_auto = True
        self._ran: set[str] = set()  # services started for the current query
        self._bypass_cache = False
        self._warned_http_key: tuple | None = None
        self._shutting_down = False
        self._job_event.connect(self._on_job_event)
        self.finished.connect(self._maybe_redetect)
        self.warm_up()

    @property
    def async_runner(self) -> AsyncLoopThread:
        return self._async

    def clear_cache(self) -> None:
        self._cache.clear()

    def _emit_job_event(self, cancel: CancelEvent, kind: str, qid: int, sid: str, payload: Any) -> None:
        if self._shutting_down or cancel.is_set():
            return
        try:
            self._job_event.emit(cancel, kind, qid, sid, payload)
        except RuntimeError:  # controller QObject destroyed during teardown
            pass

    def _cache_key(self, service_id: str, req: QueryRequest) -> tuple[Any, ...]:
        opts = self.store.settings.service_options.get(service_id)
        opts_key = json.dumps(opts, sort_keys=True, ensure_ascii=False, default=str) if opts else ""
        return (service_id, req.text, req.source, req.target, req.detected, language(), opts_key)

    def _on_job_event(self, cancel: threading.Event, kind: str, qid: int, sid: str, payload: Any) -> None:
        if cancel.is_set() or qid != self.current_id:
            return
        if kind == "partial":
            self.partial.emit(qid, sid, payload)
        elif kind == "finished":
            if self._service_cancels.get(sid) is cancel:
                self._service_cancels.pop(sid, None)
            ckey = self._job_cache_keys.pop((qid, sid), None)
            if ckey is not None and isinstance(payload, QueryResult):
                self._cache.put(ckey, payload)
            self.finished.emit(qid, sid, payload)
        elif kind == "failed":
            if self._service_cancels.get(sid) is cancel:
                self._service_cancels.pop(sid, None)
            self._job_cache_keys.pop((qid, sid), None)
            self.failed.emit(qid, sid, payload)

    def warm_up(self) -> None:
        """Build the async HTTP client on this (GUI) thread so lazy imports (asyncio, anyio,
        httpcore, certifi, socksio...) never run first on a worker thread; see BaseService.preload."""
        preload_async_http()
        try:
            self.async_http()
        except Exception as e:  # bad proxy: each job reports the error itself
            s = self.store.settings
            key = (s.proxy, s.timeout)
            if key != self._warned_http_key:
                self._warned_http_key = key
                log.warning("could not create the HTTP client (proxy %r): %s", s.proxy, e)
                # still load the transport modules here, or a later job would import them on a worker
                build_http_client("", 5, None).close()

    # ------------------------------------------------------------------ http
    def http(self) -> httpx.Client:
        s = self.store.settings
        transport = self.transport if isinstance(self.transport, httpx.BaseTransport) else None
        key = (proxy_key(s.proxy), s.timeout, id(transport))
        with self._http_lock:
            if self._http is None or key != self._http_key:
                if self._http_error is not None and self._http_error[0] == key:
                    raise self._http_error[1]
                old = self._http
                try:
                    self._http = build_http_client(s.proxy, s.timeout, transport)  # may raise on a bad proxy
                except Exception as e:
                    self._http_error = (key, e)
                    raise
                self._http_error = None
                self._http_key = key
                if old is not None:
                    # close later; in-flight sync requests may still use it
                    t = threading.Timer(300, self._close_stale, args=(old,))
                    t.daemon = True
                    self._stale_clients.append((t, old))
                    t.start()
            return self._http

    def async_http(self) -> httpx.AsyncClient:
        s = self.store.settings
        transport = self.transport if isinstance(self.transport, httpx.AsyncBaseTransport) else None
        key = (proxy_key(s.proxy), s.timeout, id(transport))
        with self._http_lock:
            if self._async_http is None or key != self._async_http_key:
                if self._async_http_error is not None and self._async_http_error[0] == key:
                    raise self._async_http_error[1]
                old = self._async_http
                try:
                    self._async_http = build_async_http_client(s.proxy, s.timeout, transport)
                except Exception as e:
                    self._async_http_error = (key, e)
                    raise
                self._async_http_error = None
                self._async_http_key = key
                if old is not None:
                    t = threading.Timer(300, self._close_stale_async, args=(old,))
                    t.daemon = True
                    self._stale_async_clients.append((t, old))
                    t.start()
            return self._async_http

    def _close_stale(self, client: httpx.Client) -> None:
        with self._http_lock:
            self._stale_clients = [(t, c) for t, c in self._stale_clients if c is not client]
        try:
            client.close()
        except Exception:
            pass

    def _close_stale_async(self, client: httpx.AsyncClient) -> None:
        with self._http_lock:
            self._stale_async_clients = [(t, c) for t, c in self._stale_async_clients if c is not client]
        try:
            self._async.submit(client.aclose())
        except Exception:
            pass

    # ----------------------------------------------------------------- query
    def make_request(self, text: str, source: str = AUTO, target: str = AUTO) -> QueryRequest:
        s = self.store.settings
        detected = detect(text) if source == AUTO else source
        if target == AUTO:
            target = pick_target(detected, s.first_language, s.second_language)
        return QueryRequest(text=text, source=source, target=target, detected=detected)

    def query(self, text: str, source: str = AUTO, target: str = AUTO, *, bypass_cache: bool = False) -> int:
        self.cancel()
        text = text.strip()
        if not text:
            return 0
        req = self.make_request(text, source, target)
        self._target_auto = target == AUTO
        self._redetected = False
        self.redispatched = False
        return self._dispatch(req, bypass_cache=bypass_cache)

    def _accepted_services(self, req: QueryRequest) -> dict[str, type[BaseService]]:
        """Enabled services (in display order) that apply to ``req``."""
        s = self.store.settings
        classes: dict[str, type[BaseService]] = {}
        for sid in s.ordered_enabled_services():
            cls = service_class(sid)
            if cls is not None and cls(s).accepts(req):
                classes[sid] = cls
        return classes

    def _dispatch(self, req: QueryRequest, *, bypass_cache: bool = False) -> int:
        # Sync jobs of the previous query that have not started yet are dropped outright,
        # so stalled requests cannot keep the pool busy for the new query.
        self.pool.clear()
        qid = next(self._ids)
        self.current_id = qid
        self.current_request = req
        self._cancel = CancelEvent()
        self._service_cancels = {}
        self._job_cache_keys.clear()
        self._ran = set()
        self._bypass_cache = bypass_cache
        s = self.store.settings
        collapsed = set(s.collapsed_services) if s.skip_collapsed_services else set()
        classes = self._accepted_services(req)
        shown = list(classes)
        self._shown = shown
        deferred = [sid for sid in shown if sid in collapsed]
        self.warm_up()  # settings (proxy) may have changed since the last query
        for cls in classes.values():
            cls.preload()
        self.started.emit(qid, req, shown, deferred)
        for sid in shown:
            if sid not in collapsed:
                self.run_service(sid)
        return qid

    def cancel_service(self, service_id: str) -> bool:
        """Cancel any in-flight job for one service (e.g. collapsed while streaming, or retried)."""
        ev = self._service_cancels.pop(service_id, None)
        if ev is not None:
            ev.set()
            self._ran.discard(service_id)
            self._job_cache_keys.pop((self.current_id, service_id), None)
            return True
        return False

    def _start_job(self, qid: int, service: BaseService, req: QueryRequest, job_cancel: CancelEvent) -> None:
        can_async = (
            supports_native_async(type(service))
            and (self.transport is None or isinstance(self.transport, httpx.AsyncBaseTransport))
        )
        if not can_async:
            self.pool.start(_Job(self, qid, service, req, job_cancel))
            return

        with self._async_cond:
            self._async_outstanding += 1

        async def _run() -> None:
            sid = service.id
            try:
                if job_cancel.is_set():
                    return
                try:
                    http = self.async_http()
                except Exception as e:
                    if not job_cancel.is_set():
                        self._emit_job_event(job_cancel, "failed", qid, sid, tr("代理设置无效：{e}").format(e=e))
                    return

                def on_partial(text: str) -> None:
                    if not job_cancel.is_set():
                        self._emit_job_event(job_cancel, "partial", qid, sid, text)

                ctx = AsyncQueryContext(http, job_cancel, on_partial, partial_interval=_PARTIAL_INTERVAL)
                try:
                    result = await service.run_async(req, ctx)
                except (Cancelled, asyncio.CancelledError):
                    return
                except ServiceError as e:
                    if not job_cancel.is_set():
                        self._emit_job_event(job_cancel, "failed", qid, sid, str(e))
                    return
                except Exception as e:
                    log.exception("service %s crashed", sid)
                    if not job_cancel.is_set():
                        self._emit_job_event(job_cancel, "failed", qid, sid, tr("内部错误：{e!r}").format(e=e))
                    return
                if not job_cancel.is_set():
                    self._emit_job_event(job_cancel, "finished", qid, sid, result)
            finally:
                with self._async_cond:
                    self._async_outstanding -= 1
                    self._async_cond.notify_all()

        try:
            fut = self._async.submit(_run())
        except RuntimeError:
            with self._async_cond:
                self._async_outstanding -= 1
                self._async_cond.notify_all()
            return
        job_cancel.on_cancel(fut.cancel)

    def wait_for_done(self, timeout_ms: int) -> bool:
        """Wait until all active async and sync service jobs finish."""
        deadline = time.monotonic() + timeout_ms / 1000.0
        with self._async_cond:
            ok_async = self._async_cond.wait_for(
                lambda: self._async_outstanding <= 0, max(0.0, deadline - time.monotonic()),
            )
        remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
        ok_sync = self.pool.wait_for_done(remaining_ms)
        return ok_async and ok_sync

    def run_service(self, service_id: str, force: bool = False) -> bool:
        """Run one service for the current query (retry, or a card that was
        expanded). Results carry the current query id, so they are filtered like
        any other. ``force`` re-runs a service that already ran (retry) and bypasses cache."""
        req, query_cancel = self.current_request, self._cancel
        cls = service_class(service_id)
        if req is None or query_cancel is None or cls is None:
            return False
        if service_id in self._ran and not force:
            return False
        self.cancel_service(service_id)
        self._ran.add(service_id)
        self.warm_up()  # retry/expand may come after a settings change
        cls.preload()
        job_cancel = CancelEvent()
        self._service_cancels[service_id] = job_cancel
        ckey = self._cache_key(service_id, req)
        if not force and not self._bypass_cache:
            cached = self._cache.get(ckey)
            if cached is not None:
                qid = self.current_id
                # Deliver on the next event-loop turn so signal ordering matches worker jobs.
                QTimer.singleShot(
                    0, self,
                    lambda ev=job_cancel, q=qid, sid=service_id, res=cached: self._on_job_event(ev, "finished", q, sid, res),
                )
                return True
        self._job_cache_keys[(self.current_id, service_id)] = ckey
        service = cls(self.store.settings)
        self._start_job(self.current_id, service, req, job_cancel)
        return True

    def cancel(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
            self._cancel = None
        for ev in list(self._service_cancels.values()):
            ev.set()
        self._service_cancels.clear()
        self._job_cache_keys.clear()
        self._shown = []
        # Results already queued to the GUI thread must not be shown (or trigger a
        # re-detection re-query) after the query was cancelled, e.g. by clearing the window.
        self.current_id = 0

    def _maybe_redetect(self, qid: int, sid: str, result: QueryResult) -> None:
        """If a reliable service detected a different source language:
        * When the auto target changes, re-query everything once.
        * When only the applicable services change (same target), incrementally add/remove
          affected cards without cancelling or re-billing services already running/done.
        * Otherwise, update the detected source language in place.
        """
        req = self.current_request
        if (qid != self.current_id or req is None or self._redetected or req.source != AUTO
                or sid not in _TRUSTED_DETECTORS or not result.detected_source
                or result.detected_source == req.detected):
            return
        self._redetected = True
        s = self.store.settings
        new_target = pick_target(result.detected_source, s.first_language, s.second_language)
        if self._target_auto and new_target != req.target:
            log.info("re-query: detected %s (was %s)", result.detected_source, req.detected)
            bypass = self._bypass_cache
            self.cancel()
            self.redispatched = True
            self._dispatch(QueryRequest(req.text, AUTO, new_target, result.detected_source), bypass_cache=bypass)
            return
        updated = dataclasses.replace(req, detected=result.detected_source)
        self.current_request = updated
        new_classes = self._accepted_services(updated)
        new_shown = list(new_classes)
        old_shown = list(self._shown)
        if new_shown != old_shown:
            # e.g. an English-only dictionary applies now that the source is known to be English:
            # keep existing results/streams alive and only start newly applicable services.
            log.info("incremental redetect: detected %s (was %s), updating services", result.detected_source, req.detected)
            old_set = set(old_shown)
            new_set = set(new_shown)
            for removed in old_shown:
                if removed not in new_set:
                    self.cancel_service(removed)
                    self._ran.discard(removed)
            added = [x for x in new_shown if x not in old_set]
            collapsed = set(s.collapsed_services) if s.skip_collapsed_services else set()
            deferred = [x for x in added if x in collapsed]
            for x in added:
                new_classes[x].preload()
            self._shown = new_shown
            self.services_updated.emit(qid, updated, new_shown, added, deferred)
            self.redetected.emit(qid, updated)
            for x in added:
                if x not in collapsed:
                    self.run_service(x)
            return
        # Same target and service set: keep the results, correct the detected language (shown in
        # the window, used for the TTS voice and for services started later: retry / expand).
        self.redetected.emit(qid, self.current_request)

    def shutdown(self) -> None:
        self._shutting_down = True
        self.cancel()
        self.pool.clear()
        self.wait_for_done(2000)
        with self._http_lock:
            http, self._http = self._http, None
            stale, self._stale_clients = self._stale_clients, []
            async_http, self._async_http = self._async_http, None
            stale_async, self._stale_async_clients = self._stale_async_clients, []
        for timer, client in stale:
            timer.cancel()
            try:
                client.close()
            except Exception:
                pass
        if http is not None:
            http.close()
        to_aclose = [c for _, c in stale_async]
        for timer, _ in stale_async:
            timer.cancel()
        if async_http is not None:
            to_aclose.append(async_http)
        if to_aclose:
            async def _close_all() -> None:
                for c in to_aclose:
                    try:
                        await c.aclose()
                    except Exception:
                        pass
            try:
                self._async.submit(_close_all()).result(timeout=2.0)
            except Exception:
                pass
        self._async.shutdown(2.0)
