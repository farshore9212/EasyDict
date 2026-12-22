"""Service framework: request/result types and the BaseService contract."""

from __future__ import annotations

import asyncio
import contextlib
import html
import json
import re
import socket
import sys
import threading
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from ..i18n import tr
from ..languages import AUTO

if TYPE_CHECKING:
    from ..config import Settings


class ServiceError(Exception):
    """An error with a user-facing message."""


class NotConfigured(ServiceError):
    pass


class UnsupportedLanguage(ServiceError):
    pass


class Cancelled(Exception):
    pass


class CancelEvent(threading.Event):
    """A ``threading.Event`` that runs registered cleanup callbacks (e.g. shutting down a
    blocked socket or cancelling an asyncio Task) as soon as ``set()`` is called."""

    def __init__(self) -> None:
        super().__init__()
        self._cb_lock = threading.Lock()
        self._callbacks: list[Callable[[], Any]] = []

    def on_cancel(self, callback: Callable[[], Any]) -> None:
        fire_now = False
        with self._cb_lock:
            if self.is_set():
                fire_now = True
            else:
                self._callbacks.append(callback)
        if fire_now:
            try:
                callback()
            except Exception:
                pass

    def remove_callback(self, callback: Callable[[], Any]) -> None:
        with self._cb_lock:
            self._callbacks = [cb for cb in self._callbacks if cb is not callback]

    def set(self) -> None:
        super().set()
        with self._cb_lock:
            callbacks, self._callbacks = self._callbacks, []
        for cb in callbacks:
            try:
                cb()
            except Exception:
                pass


def abort_sync_response(resp: Any) -> None:
    """Safely interrupt a blocking sync ``httpx.Response`` from another thread.

    Avoids calling ``resp.close()`` across threads on a live ``httpcore`` connection
    (which races with ``h11`` state / ``SSLSocket`` reads and can return a still-in-use
    connection to the pool). Instead, shuts down the underlying OS socket so the owning
    worker thread wakes immediately on both Windows and POSIX and runs ``resp.close()``
    itself. Falls back to ``resp.close()`` only for non-socket/mock responses.
    """
    stream = None
    ext = getattr(resp, "extensions", None)
    if isinstance(ext, dict):
        stream = ext.get("network_stream")
    sock = stream.get_extra_info("socket") if stream is not None and hasattr(stream, "get_extra_info") else None
    if sock is not None and hasattr(sock, "shutdown"):
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        # On Windows (Winsock2), shutdown(SD_BOTH) does not reliably wake an in-progress
        # blocking recv() until the peer sends FIN/RST. Closing the raw OS socket handle
        # interrupts recv() immediately while still avoiding httpcore state-machine races.
        if sys.platform == "win32" and hasattr(sock, "close"):
            try:
                sock.close()
            except OSError:
                pass
        return
    close = getattr(resp, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


@dataclass
class ConfigField:
    key: str
    label: str
    kind: str = "text"  # text | secret | choice | bool
    default: Any = ""
    required: bool = False
    choices: tuple[str, ...] = ()
    placeholder: str = ""
    help: str = ""


@dataclass
class QueryRequest:
    text: str
    source: str  # what the user selected; may be "auto"
    target: str
    detected: str  # resolved source language (never "auto")

    @property
    def from_lang(self) -> str:
        return self.detected if self.source == AUTO else self.source


@dataclass
class Phonetic:
    label: str  # 英 / 美 / 拼音
    text: str
    audio_url: str = ""
    speak_text: str = ""
    lang: str = "en"


@dataclass
class Definition:
    pos: str
    meaning: str


@dataclass
class QueryResult:
    service_id: str
    translation: str = ""
    word: str = ""
    phonetics: list[Phonetic] = field(default_factory=list)
    definitions: list[Definition] = field(default_factory=list)
    forms: list[tuple[str, str]] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    detected_source: str | None = None
    link: str = ""
    #: user-facing reason why the answer was cut off (output limit, content filter, lost
    #: connection...); empty for a complete one. Such results are shown but never cached.
    incomplete: str = ""

    def is_empty(self) -> bool:
        return not (self.translation.strip() or self.definitions or self.phonetics)

    def copy_text(self) -> str:
        if self.translation.strip():
            return self.translation.strip()
        return "\n".join(f"{d.pos} {d.meaning}".strip() for d in self.definitions)


class _BaseContext:
    """Shared cancellation and streaming partial throttling state for sync/async contexts."""

    def __init__(
        self,
        cancel_event: threading.Event | None = None,
        on_partial: Callable[[str], None] | None = None,
        partial_interval: float = 0.0,
    ) -> None:
        self._cancel = cancel_event or threading.Event()
        self._on_partial = on_partial
        self._partial_interval = partial_interval
        self._last_partial = 0.0

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise Cancelled()

    def partial_ready(self) -> bool:
        """True when a streaming service should build and emit a partial update."""
        if self._on_partial is None or self.cancelled:
            return False
        if self._partial_interval <= 0:
            return True
        return time.monotonic() - self._last_partial >= self._partial_interval

    def partial(self, text: str) -> None:
        """Report the accumulated translation so far (for streaming services)."""
        if self._on_partial and not self.cancelled:
            if self._partial_interval > 0:
                now = time.monotonic()
                if now - self._last_partial < self._partial_interval:
                    return
                self._last_partial = now
            self._on_partial(text)


class QueryContext(_BaseContext):
    """Per-query sync helpers handed to ``BaseService.query``: HTTP client, cancel flag, streaming."""

    def __init__(
        self,
        http: httpx.Client,
        cancel_event: threading.Event | None = None,
        on_partial: Callable[[str], None] | None = None,
        partial_interval: float = 0.0,
    ) -> None:
        super().__init__(cancel_event, on_partial, partial_interval)
        self.http = http

    @contextlib.contextmanager
    def track_response(self, resp: httpx.Response) -> Iterator[httpx.Response]:
        """Interrupt ``resp`` immediately if cancelled without cross-thread ``resp.close()``."""
        cancel = self._cancel
        cb = lambda r=resp: abort_sync_response(r)  # noqa: E731
        if isinstance(cancel, CancelEvent):
            cancel.on_cancel(cb)
        try:
            self.check()
            yield resp
        finally:
            if isinstance(cancel, CancelEvent):
                cancel.remove_callback(cb)


class AsyncQueryContext(_BaseContext):
    """Per-query async helpers handed to ``BaseService.aquery``: ``httpx.AsyncClient`` + cancel/streaming."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        cancel_event: threading.Event | None = None,
        on_partial: Callable[[str], None] | None = None,
        partial_interval: float = 0.0,
    ) -> None:
        super().__init__(cancel_event, on_partial, partial_interval)
        self.http = http
        #: aiter_sse() has seen the protocol's end marker (``[DONE]``, ``message_stop``)
        self.stream_done = False


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
MAX_ERROR_DETAIL = 200


def _format_error_detail(body: str, content_type: str) -> str:
    body = body.strip()
    if not body:
        return ""
    if "html" in content_type.lower() or body.startswith("<"):
        title = _TITLE_RE.search(body)
        text = html.unescape(title.group(1)) if title else ""
    else:
        text = body
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if isinstance(data, dict):
            err = data.get("error", data)
            if isinstance(err, dict):
                err = err.get("message") or err.get("msg") or err
            if isinstance(err, str):
                text = err
            elif isinstance(data.get("message"), str):
                text = data["message"]
    text = " ".join(text.split())
    return text if len(text) <= MAX_ERROR_DETAIL else text[:MAX_ERROR_DETAIL - 1] + "…"


def error_detail(resp: httpx.Response) -> str:
    """A short, readable reason from an error response body.

    Error pages are often HTML (Google's "Sorry..." page, a relay's or proxy's 502 page):
    only their ``<title>`` is kept, never the markup. JSON errors give their message.
    """
    try:
        body = resp.read().decode("utf-8", "replace")
    except Exception:
        return ""
    return _format_error_detail(body, resp.headers.get("content-type", ""))


async def aerror_detail(resp: httpx.Response) -> str:
    """Async counterpart of :func:`error_detail` for streaming ``httpx.AsyncClient`` responses."""
    try:
        body = (await resp.aread()).decode("utf-8", "replace")
    except Exception:
        return ""
    return _format_error_detail(body, resp.headers.get("content-type", ""))


def _raise_http_error(status_code: int, detail: str) -> None:
    if status_code in (401, 403):
        raise ServiceError(tr("认证失败 (HTTP {status_code})，请检查 API Key。{detail}").format(
            status_code=status_code, detail=detail))
    if status_code == 429:
        raise ServiceError(tr("请求过于频繁 (HTTP 429)。{detail}").format(detail=detail))
    raise ServiceError(f"HTTP {status_code}: {detail}")


def raise_for_status(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    _raise_http_error(resp.status_code, error_detail(resp))


async def araise_for_status(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    _raise_http_error(resp.status_code, await aerror_detail(resp))


def _parse_sse_line(line: str, first: bool) -> tuple[bool, dict[str, Any] | None]:
    """Return ``(done, payload)`` for one SSE line."""
    if first:
        line = line.lstrip("\ufeff")
    if not line or not line.startswith("data:"):
        return False, None
    data = line[5:].strip()
    if data == "[DONE]":
        return True, None
    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        return False, None
    return False, payload if isinstance(payload, dict) else None


def iter_sse(resp: httpx.Response, ctx: QueryContext) -> Iterator[dict[str, Any]]:
    """Yield JSON payloads from a ``text/event-stream`` response."""
    first = True
    try:
        for line in resp.iter_lines():
            ctx.check()
            done, payload = _parse_sse_line(line, first)
            first = False
            if done:
                return
            if payload is not None:
                yield payload
    except (httpx.HTTPError, OSError, ValueError):
        if ctx.cancelled:
            raise Cancelled() from None
        raise
    ctx.check()


SSE_DRAIN_TIMEOUT = 0.25


async def _drain(lines: AsyncIterator[str]) -> None:
    """Read what follows the end marker (normally just the end of the body): httpcore only
    returns a connection to the pool when its response was read completely, so stopping at the
    marker cost a new TCP + TLS handshake per query. Bounded, for servers that keep it open."""
    async def rest() -> None:
        async for _ in lines:
            pass
    try:
        await asyncio.wait_for(rest(), SSE_DRAIN_TIMEOUT)
    except (asyncio.TimeoutError, httpx.HTTPError, OSError):
        pass


async def aiter_sse(resp: httpx.Response, ctx: AsyncQueryContext) -> AsyncGenerator[dict[str, Any], None]:
    """Async counterpart of :func:`iter_sse` for ``httpx.AsyncClient`` streams. Ends by itself
    at the end marker (see ``ctx.stream_done``); iterate to the end instead of breaking out."""
    first = True
    lines = resp.aiter_lines()
    try:
        async for line in lines:
            ctx.check()
            done, payload = _parse_sse_line(line, first)
            first = False
            if payload is not None:
                yield payload
                done = payload.get("type") == "message_stop"
            if done:
                ctx.stream_done = True
                await _drain(lines)
                break
    except asyncio.CancelledError:
        raise Cancelled() from None
    except (httpx.HTTPError, OSError, ValueError):
        if ctx.cancelled:
            raise Cancelled() from None
        raise
    ctx.check()


def _map_run_error(exc: Exception, cancelled: bool) -> Exception:
    if isinstance(exc, (ServiceError, Cancelled)):
        return exc
    if cancelled:
        return Cancelled()
    if isinstance(exc, httpx.TimeoutException):
        return ServiceError(tr("请求超时，请检查网络或代理设置"))
    if isinstance(exc, httpx.HTTPError):
        return ServiceError(tr("网络错误：{e}").format(e=exc))
    if isinstance(exc, (KeyError, IndexError, TypeError, ValueError)):
        return ServiceError(tr("解析返回结果失败：{e!r}").format(e=exc))
    return exc


class BaseService:
    id: ClassVar[str] = ""
    name: ClassVar[str] = ""
    kind: ClassVar[str] = "translate"  # translate | dict | ai
    description: ClassVar[str] = ""
    config_fields: ClassVar[list[ConfigField]] = []
    # internal code -> service code; empty dict means "pass through unchanged"
    language_map: ClassVar[dict[str, str]] = {}
    # service code used for auto detection, None if unsupported
    auto_code: ClassVar[str | None] = "auto"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    # ---------------------------------------------------------------- options
    def option(self, key: str) -> Any:
        default = next((f.default for f in self.config_fields if f.key == key), "")
        value = self.settings.service_option(self.id, key, default)
        if value is None:
            return default
        if isinstance(value, str):
            value = value.strip()
            if value == "" and isinstance(default, str):
                return default
        return value

    def is_configured(self) -> bool:
        for f in self.config_fields:
            if f.required and not str(self.option(f.key) or "").strip():
                return False
        return True

    def display_name(self) -> str:
        """User-facing name (uses the custom name option for custom OpenAI instances)."""
        custom = str(self.settings.service_option(self.id, "name") or "").strip()
        return custom if custom and any(f.key == "name" for f in self.config_fields) else tr(self.name)

    # -------------------------------------------------------------- languages
    def lang(self, code: str) -> str:
        if code == AUTO:
            if self.auto_code is None:
                raise UnsupportedLanguage(tr("{name} 不支持自动检测语言").format(name=self.display_name()))
            return self.auto_code
        if not self.language_map:
            return code
        mapped = self.language_map.get(code)
        if mapped is None:
            raise UnsupportedLanguage(tr("{name} 不支持该语言：{code}").format(name=self.display_name(), code=code))
        return mapped

    def supports(self, req: QueryRequest) -> bool:
        if not self.language_map:
            return True
        # With "auto" the service receives its own auto code, so the (possibly
        # wrong) offline guess must not make the service refuse the request.
        source_ok = req.source == AUTO or req.from_lang in self.language_map
        return req.target in self.language_map and source_ok

    def accepts(self, req: QueryRequest) -> bool:
        """Return False to silently skip this service for the request
        (e.g. a dictionary service receiving a long sentence)."""
        return True

    @classmethod
    def preload(cls) -> None:
        """Import whatever ``query``/``aquery`` imports lazily. Called on the GUI thread before
        the service runs on a worker: with PySide loaded, a module's *first* import
        on a worker thread goes through shiboken's import hook and raced with the
        garbage collector on the GUI thread (access violation on Windows)."""

    # ------------------------------------------------------------------ query
    def _validate(self, req: QueryRequest) -> None:
        if not self.is_configured():
            raise NotConfigured(tr("{name} 尚未配置，请在 设置 → 服务 中填写 API Key 等信息").format(name=self.display_name()))
        if not self.supports(req):
            raise UnsupportedLanguage(tr("{name} 不支持此语言组合").format(name=self.display_name()))

    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        raise NotImplementedError

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        raise NotImplementedError

    def run(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        """Validate and execute synchronously; maps transport errors to ServiceError."""
        self._validate(req)
        try:
            return self.query(req, ctx)
        except Exception as e:
            mapped = _map_run_error(e, ctx.cancelled)
            if mapped is e:
                raise
            raise mapped from e

    async def run_async(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        """Validate and execute asynchronously on the shared asyncio I/O loop."""
        self._validate(req)
        try:
            return await self.aquery(req, ctx)
        except asyncio.CancelledError:
            raise Cancelled() from None
        except Exception as e:
            mapped = _map_run_error(e, ctx.cancelled)
            if mapped is e:
                raise
            raise mapped from e


def builtin_sync_query(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Mark a built-in sync ``query()`` mirror so ``QueryController`` can prefer ``aquery()``
    while still honoring test monkeypatches that replace ``Service.query``."""
    fn._builtin_sync_query = True  # type: ignore[attr-defined]
    return fn


def supports_native_async(cls: type[BaseService]) -> bool:
    """True when ``cls`` implements native ``aquery`` and has not been monkeypatched to a custom sync ``query``/``run``."""
    return (
        getattr(cls, "aquery", None) is not BaseService.aquery
        and getattr(cls, "run", None) is BaseService.run
        and bool(getattr(getattr(cls, "query", None), "_builtin_sync_query", False))
    )

