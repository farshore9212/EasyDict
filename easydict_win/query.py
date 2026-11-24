"""Runs a query against all enabled services concurrently (worker threads)."""

from __future__ import annotations

import dataclasses
import itertools
import logging
import queue
import threading
import time
from typing import Protocol

import httpx
from PySide6.QtCore import QObject, Signal

from . import __version__
from .config import ConfigStore
from .i18n import tr
from .langdetect import detect
from .languages import AUTO, pick_target
from .net import normalize_proxy
from .services import (
    BaseService,
    Cancelled,
    QueryContext,
    QueryRequest,
    QueryResult,
    ServiceError,
    service_class,
)

log = logging.getLogger(__name__)

# services whose language detection is trusted more than the offline heuristic
_TRUSTED_DETECTORS = ("google", "deepl", "baidu", "azure", "tencent")
_PARTIAL_INTERVAL = 0.06


def build_http_client(proxy: str, timeout: float, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    if transport is not None:  # selftest / tests: in-memory transport, no proxy
        return httpx.Client(transport=transport, follow_redirects=True)
    return httpx.Client(
        proxy=normalize_proxy(proxy),
        timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
        follow_redirects=True,
        headers={"User-Agent": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) Easydict-Win/{__version__}"},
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

    def __init__(self, max_threads: int = 8) -> None:
        self._queue: queue.SimpleQueue[_Runnable] = queue.SimpleQueue()
        self._max_threads = max_threads
        self._threads: list[threading.Thread] = []
        self._outstanding = 0  # queued + running
        self._queued = 0       # submitted, not yet picked up by a worker
        self._idle = 0         # workers waiting for a job
        self._cond = threading.Condition()

    @property
    def thread_count(self) -> int:
        return len([t for t in self._threads if t.is_alive()])

    def set_max_threads(self, count: int) -> None:
        self._max_threads = max(1, count)

    def start(self, job: _Runnable) -> None:
        with self._cond:
            self._outstanding += 1
            self._queued += 1
            self._threads = [t for t in self._threads if t.is_alive()]
            # a new thread only when the idle workers cannot take everything that is queued
            if self._queued > self._idle and len(self._threads) < self._max_threads:
                t = threading.Thread(target=self._work, name=f"query-{len(self._threads)}", daemon=True)
                self._threads.append(t)
                t.start()
        self._queue.put(job)

    def clear(self) -> int:
        """Drop jobs that have not started yet; returns how many were dropped."""
        dropped = 0
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
            dropped += 1
        if dropped:
            with self._cond:
                self._outstanding -= dropped
                self._queued -= dropped
                self._cond.notify_all()
        return dropped

    def wait_for_done(self, timeout_ms: int) -> bool:
        with self._cond:
            return self._cond.wait_for(lambda: self._outstanding <= 0, timeout_ms / 1000)

    def _work(self) -> None:
        while True:
            with self._cond:
                self._idle += 1
            job = self._queue.get()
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
                 req: QueryRequest, cancel: threading.Event) -> None:
        self.controller, self.qid, self.service, self.req, self.cancel = controller, qid, service, req, cancel
        self._last_emit = 0.0

    def _on_partial(self, text: str) -> None:
        now = time.monotonic()
        if now - self._last_emit >= _PARTIAL_INTERVAL:
            self._last_emit = now
            self.controller.partial.emit(self.qid, self.service.id, text)

    def run(self) -> None:
        sid = self.service.id
        if self.cancel.is_set():  # superseded while waiting in the pool queue
            return
        try:
            http = self.controller.http()
        except Exception as e:  # invalid proxy URL (ValueError, httpx.InvalidURL), missing SOCKS support...
            if not self.cancel.is_set():
                self.controller.failed.emit(self.qid, sid, tr("代理设置无效：{e}").format(e=e))
            return
        try:
            ctx = QueryContext(http, self.cancel, self._on_partial)
            result = self.service.run(self.req, ctx)
        except Cancelled:
            return
        except ServiceError as e:
            if not self.cancel.is_set():
                self.controller.failed.emit(self.qid, sid, str(e))
            return
        except Exception as e:  # never let a worker crash silently (e.g. a bad proxy URL)
            log.exception("service %s crashed", sid)
            if not self.cancel.is_set():
                self.controller.failed.emit(self.qid, sid, tr("内部错误：{e!r}").format(e=e))
            return
        if not self.cancel.is_set():
            self.controller.finished.emit(self.qid, sid, result)


class QueryController(QObject):
    #: (query id, request, service ids shown in order, ids deferred until expanded)
    started = Signal(int, object, list, list)
    partial = Signal(int, str, str)
    finished = Signal(int, str, object)
    failed = Signal(int, str, str)
    #: (query id, request): a trusted service corrected the detected source language
    redetected = Signal(int, object)

    #: selftest/tests inject an ``httpx.MockTransport`` here (see ClaudeService.transport)
    transport: httpx.BaseTransport | None = None

    def __init__(self, store: ConfigStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = store
        # Superseded jobs blocked in connect/read keep their thread until they time out,
        # so leave plenty of headroom for the newest query's services.
        self.pool = WorkerPool(32)
        self._ids = itertools.count(1)
        self._cancel: threading.Event | None = None
        self._http: httpx.Client | None = None
        self._http_key: tuple | None = None
        self._http_lock = threading.Lock()
        self.current_id = 0
        self.current_request: QueryRequest | None = None
        self._redetected = False
        #: the current query was dispatched again by language re-detection (same text)
        self.redispatched = False
        self._target_auto = True
        self._ran: set[str] = set()  # services started for the current query
        self._warned_http_key: tuple | None = None
        self.finished.connect(self._maybe_redetect)
        self.warm_up()

    def warm_up(self) -> None:
        """Build the HTTP client on this (GUI) thread so its lazy imports (httpcore,
        certifi, socksio...) never run first on a worker thread; see BaseService.preload."""
        try:
            self.http()
        except Exception as e:  # bad proxy: each job reports the error itself
            s = self.store.settings
            key = (s.proxy, s.timeout)
            if key != self._warned_http_key:
                self._warned_http_key = key
                log.warning("could not create the HTTP client (proxy %r): %s", s.proxy, e)
                # still load the transport modules here, or a later job would import them on a worker
                build_http_client("", 5, self.transport).close()

    # ------------------------------------------------------------------ http
    def http(self) -> httpx.Client:
        s = self.store.settings
        key = (s.proxy, s.timeout)
        with self._http_lock:
            if self._http is None or key != self._http_key:
                old = self._http
                self._http = build_http_client(s.proxy, s.timeout, self.transport)  # may raise on a bad proxy
                self._http_key = key
                if old is not None:
                    # close later; in-flight requests (LLM streams up to 180 s) may still use it
                    t = threading.Timer(300, old.close)
                    t.daemon = True
                    t.start()
            return self._http

    # ----------------------------------------------------------------- query
    def make_request(self, text: str, source: str = AUTO, target: str = AUTO) -> QueryRequest:
        s = self.store.settings
        detected = detect(text) if source == AUTO else source
        if target == AUTO:
            target = pick_target(detected, s.first_language, s.second_language)
        return QueryRequest(text=text, source=source, target=target, detected=detected)

    def query(self, text: str, source: str = AUTO, target: str = AUTO) -> int:
        self.cancel()
        text = text.strip()
        if not text:
            return 0
        req = self.make_request(text, source, target)
        self._target_auto = target == AUTO
        self._redetected = False
        self.redispatched = False
        return self._dispatch(req)

    def _accepted_services(self, req: QueryRequest) -> dict[str, type[BaseService]]:
        """Enabled services (in display order) that apply to ``req``."""
        s = self.store.settings
        classes: dict[str, type[BaseService]] = {}
        for sid in s.ordered_enabled_services():
            cls = service_class(sid)
            if cls is not None and cls(s).accepts(req):
                classes[sid] = cls
        return classes

    def _dispatch(self, req: QueryRequest) -> int:
        # Jobs of the previous query that have not started yet are dropped outright,
        # so stalled requests cannot keep the pool busy for the new query.
        self.pool.clear()
        qid = next(self._ids)
        self.current_id = qid
        self.current_request = req
        self._cancel = threading.Event()
        self._ran = set()
        s = self.store.settings
        collapsed = set(s.collapsed_services) if s.skip_collapsed_services else set()
        classes = self._accepted_services(req)
        shown = list(classes)
        deferred = [sid for sid in shown if sid in collapsed]
        self.warm_up()  # settings (proxy) may have changed since the last query
        for cls in classes.values():
            cls.preload()
        self.started.emit(qid, req, shown, deferred)
        for sid in shown:
            if sid not in collapsed:
                self.run_service(sid)
        return qid

    def run_service(self, service_id: str, force: bool = False) -> bool:
        """Run one service for the current query (retry, or a card that was
        expanded). Results carry the current query id, so they are filtered like
        any other. ``force`` re-runs a service that already ran (retry)."""
        req, cancel = self.current_request, self._cancel
        cls = service_class(service_id)
        if req is None or cancel is None or cls is None:
            return False
        if service_id in self._ran and not force:
            return False
        self._ran.add(service_id)
        self.warm_up()  # retry/expand may come after a settings change
        cls.preload()
        service = cls(self.store.settings)
        try:
            service.prepare()
        except Exception:  # reported by the job when it runs the service
            log.debug("prepare failed for %s", service_id, exc_info=True)
        self.pool.start(_Job(self, self.current_id, service, req, cancel))
        return True

    def cancel(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
            self._cancel = None
        # Results already queued to the GUI thread must not be shown (or trigger a
        # re-detection re-query) after the query was cancelled, e.g. by clearing the window.
        self.current_id = 0

    def _maybe_redetect(self, qid: int, sid: str, result: QueryResult) -> None:
        """If a reliable service detected a different source language and the
        auto target (or the set of applicable services) would change, query again
        once with the corrected language."""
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
            self.cancel()
            self.redispatched = True
            self._dispatch(QueryRequest(req.text, AUTO, new_target, result.detected_source))
            return
        updated = dataclasses.replace(req, detected=result.detected_source)
        if list(self._accepted_services(updated)) != list(self._accepted_services(req)):
            # e.g. an English-only dictionary applies now that "hijack" is known to be English
            log.info("re-query: detected %s (was %s), services changed", result.detected_source, req.detected)
            self.cancel()
            self.redispatched = True
            self._dispatch(updated)
            return
        # Same target: keep the results, but correct the detected language (shown in the
        # window, used for the TTS voice and for services started later: retry / expand).
        self.current_request = updated
        self.redetected.emit(qid, self.current_request)

    def shutdown(self) -> None:
        self.cancel()
        self.pool.clear()
        self.pool.wait_for_done(2000)
        if self._http is not None:
            self._http.close()
