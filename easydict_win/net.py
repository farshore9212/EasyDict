"""Networking helpers and single-thread asyncio I/O runner shared by queries, TTS, and tests."""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import sys
import threading
from collections.abc import Coroutine
from typing import Any, TypeVar
from urllib.request import getproxies

import httpx

from . import __version__

log = logging.getLogger(__name__)

LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "[::1]")
#: Longer than httpx's 5 s, so that looking up the next word reuses the connection; short enough
#: that one which died silently (sleep, VPN switch) is rarely picked up again.
HTTP_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30.0)
_T = TypeVar("_T")
_async_preloaded = False


def normalize_proxy(proxy: str | None) -> str | None:
    """``127.0.0.1:7890`` -> ``http://127.0.0.1:7890``; empty -> None (system proxy)."""
    proxy = (proxy or "").strip()
    if not proxy:
        return None
    if "://" not in proxy:
        proxy = "http://" + proxy
    return proxy


def proxy_key(proxy: str | None) -> tuple[Any, ...]:
    """Identifies the proxy a client built now would use; compare it to notice changes.

    httpx reads the system proxy only when a client is created. The app starts at login, often
    before the user's proxy program, so a client kept for the whole session would never use it.
    """
    explicit = normalize_proxy(proxy)
    return (explicit,) if explicit is not None else ("system", *sorted(getproxies().items()))


def loopback_bypass_mounts() -> dict[str, httpx.BaseTransport]:
    """Direct sync transport for local services (Ollama, LM Studio, DeepLX), whatever the proxy."""
    direct = httpx.HTTPTransport(limits=HTTP_LIMITS)
    return {f"all://{host}": direct for host in LOOPBACK_HOSTS}


def async_loopback_bypass_mounts() -> dict[str, httpx.AsyncBaseTransport]:
    """Direct async transport for local services, whatever the proxy. Not only for a proxy from
    the settings: httpx ignores the exceptions of the Windows system proxy (ProxyOverride)."""
    direct = httpx.AsyncHTTPTransport(limits=HTTP_LIMITS)
    return {f"all://{host}": direct for host in LOOPBACK_HOSTS}


def user_agent() -> str:
    return f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) Easydict-Win/{__version__}"


def build_async_http_client(
    proxy: str,
    timeout: float,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    if transport is not None:  # selftest / tests: in-memory transport, no proxy
        return httpx.AsyncClient(transport=transport, follow_redirects=True)
    timeout = max(1.0, float(timeout))
    return httpx.AsyncClient(
        proxy=normalize_proxy(proxy),
        mounts=async_loopback_bypass_mounts(),
        limits=HTTP_LIMITS,
        timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
        follow_redirects=True,
        headers={"User-Agent": user_agent()},
    )


def preload_async_http() -> None:
    """Import asyncio/anyio/httpcore/certifi/socksio modules on the calling (GUI) thread.

    With PySide loaded, a module's first import on a worker thread goes through shiboken's
    import hook and raced with the cyclic GC on Windows. Call this on the GUI thread before
    starting ``AsyncLoopThread``.
    """
    global _async_preloaded
    if _async_preloaded:
        return
    if sys.platform == "win32":
        import asyncio.proactor_events  # noqa: F401
        import asyncio.windows_events  # noqa: F401
        import asyncio.windows_utils  # noqa: F401
    import asyncio.selector_events  # noqa: F401
    import asyncio.sslproto  # noqa: F401
    import encodings.idna  # noqa: F401
    import importlib.util

    import anyio  # noqa: F401
    import anyio._backends._asyncio  # noqa: F401
    import anyio._core._eventloop as _anyio_loop
    import anyio.streams.memory  # noqa: F401
    import anyio.streams.stapled  # noqa: F401
    import anyio.streams.tls  # noqa: F401
    import anyio.to_thread  # noqa: F401
    import certifi  # noqa: F401
    import httpcore  # noqa: F401
    import httpcore._async.connection  # noqa: F401
    import httpcore._async.connection_pool  # noqa: F401
    import httpcore._async.http11  # noqa: F401
    import httpcore._async.http_proxy  # noqa: F401
    import httpcore._async.socks_proxy  # noqa: F401
    import httpcore._backends.anyio  # noqa: F401
    import httpcore._backends.auto as _hc_auto
    import httpcore._synchronization as _hc_sync
    import socksio  # noqa: F401

    _anyio_loop.get_async_backend("asyncio")
    if importlib.util.find_spec("sniffio") is None:
        # httpcore 1.0.9 retries `import sniffio` on every AsyncLock/AsyncEvent/AutoBackend
        # when sniffio is not installed, invoking shiboken's import hook on the I/O thread.
        def _asyncio_only() -> str:
            return "asyncio"

        _hc_sync.current_async_library = _asyncio_only
        _hc_auto.current_async_library = _asyncio_only
    _async_preloaded = True


class AsyncLoopThread:
    """Dedicated single daemon thread running an ``asyncio`` event loop for network I/O.

    All async HTTP requests share this single thread and event loop, so cancellation
    uses native ``asyncio.Task.cancel()`` at any stage (DNS, TCP, TLS, headers, stream)
    without spawning per-request threads or closing sockets cross-thread.
    """

    def __init__(self, name: str = "query-io") -> None:
        self._name = name
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._closed = False

    def ensure_started(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return self._loop
            if self._closed:
                raise RuntimeError("AsyncLoopThread has been shut down")
            preload_async_http()
            loop = asyncio.new_event_loop()
            ready = threading.Event()

            def run() -> None:
                asyncio.set_event_loop(loop)
                loop.call_soon(ready.set)
                try:
                    loop.run_forever()
                finally:
                    try:
                        pending = asyncio.all_tasks(loop)
                        for task in pending:
                            task.cancel()
                        if pending:
                            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                        loop.run_until_complete(loop.shutdown_asyncgens())
                    except Exception:
                        log.debug("async loop teardown warning", exc_info=True)
                    finally:
                        loop.close()

            thread = threading.Thread(target=run, name=self._name, daemon=True)
            self._loop = loop
            self._thread = thread
            thread.start()
        ready.wait(5)
        return loop

    @property
    def closed(self) -> bool:
        return self._closed

    def submit(self, coro: Coroutine[Any, Any, _T]) -> concurrent.futures.Future[_T]:
        loop = self.ensure_started()
        return asyncio.run_coroutine_threadsafe(coro, loop)

    def shutdown(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._closed = True
            loop, self._loop = self._loop, None
            thread, self._thread = self._thread, None
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout)
