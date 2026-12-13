"""Service framework: request/result types and the BaseService contract."""

from __future__ import annotations

import contextlib
import html
import json
import re
import threading
import time
from collections.abc import Callable, Iterator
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
    """A ``threading.Event`` that runs registered cleanup callbacks (e.g. closing an
    in-flight HTTP stream) as soon as ``set()`` is called."""

    def __init__(self) -> None:
        super().__init__()
        self._cb_lock = threading.Lock()
        self._callbacks: list[Callable[[], None]] = []

    def on_cancel(self, callback: Callable[[], None]) -> None:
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

    def remove_callback(self, callback: Callable[[], None]) -> None:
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

    def is_empty(self) -> bool:
        return not (self.translation.strip() or self.definitions or self.phonetics)

    def copy_text(self) -> str:
        if self.translation.strip():
            return self.translation.strip()
        return "\n".join(f"{d.pos} {d.meaning}".strip() for d in self.definitions)


class QueryContext:
    """Per-query helpers handed to a service: HTTP client, cancel flag, streaming."""

    def __init__(
        self,
        http: httpx.Client,
        cancel_event: threading.Event | None = None,
        on_partial: Callable[[str], None] | None = None,
        partial_interval: float = 0.0,
    ) -> None:
        self.http = http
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

    @contextlib.contextmanager
    def track_response(self, resp: httpx.Response) -> Iterator[httpx.Response]:
        """Close ``resp`` immediately if this query is cancelled, unblocking slow streams."""
        cancel = self._cancel
        if isinstance(cancel, CancelEvent):
            cancel.on_cancel(resp.close)
        try:
            self.check()
            yield resp
        finally:
            if isinstance(cancel, CancelEvent):
                cancel.remove_callback(resp.close)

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


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
MAX_ERROR_DETAIL = 200


def error_detail(resp: httpx.Response) -> str:
    """A short, readable reason from an error response body.

    Error pages are often HTML (Google's "Sorry..." page, a relay's or proxy's 502 page):
    only their ``<title>`` is kept, never the markup. JSON errors give their message.
    """
    try:
        body = resp.read().decode("utf-8", "replace").strip()
    except Exception:
        return ""
    if not body:
        return ""
    if "html" in resp.headers.get("content-type", "").lower() or body.startswith("<"):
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


def raise_for_status(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    detail = error_detail(resp)
    if resp.status_code in (401, 403):
        raise ServiceError(tr("认证失败 (HTTP {status_code})，请检查 API Key。{detail}").format(status_code=resp.status_code, detail=detail))
    if resp.status_code == 429:
        raise ServiceError(tr("请求过于频繁 (HTTP 429)。{detail}").format(detail=detail))
    raise ServiceError(f"HTTP {resp.status_code}: {detail}")


def iter_sse(resp: httpx.Response, ctx: QueryContext) -> Iterator[dict[str, Any]]:
    """Yield JSON payloads from a ``text/event-stream`` response."""
    first = True
    try:
        for line in resp.iter_lines():
            ctx.check()
            if first:
                line = line.lstrip("\ufeff")
                first = False
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                yield payload
    except (httpx.HTTPError, OSError, ValueError):
        if ctx.cancelled:
            raise Cancelled() from None
        raise
    ctx.check()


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
        """Import whatever ``query`` imports lazily. Called on the GUI thread before
        the service runs on a worker: with PySide loaded, a module's *first* import
        on a worker thread goes through shiboken's import hook and raced with the
        garbage collector on the GUI thread (access violation on Windows)."""

    # ------------------------------------------------------------------ query
    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        raise NotImplementedError

    def run(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        """Validate and execute; maps transport errors to ServiceError."""
        if not self.is_configured():
            raise NotConfigured(tr("{name} 尚未配置，请在 设置 → 服务 中填写 API Key 等信息").format(name=self.display_name()))
        if not self.supports(req):
            raise UnsupportedLanguage(tr("{name} 不支持此语言组合").format(name=self.display_name()))
        try:
            return self.query(req, ctx)
        except (ServiceError, Cancelled):
            raise
        except httpx.TimeoutException as e:
            if ctx.cancelled:
                raise Cancelled() from None
            raise ServiceError(tr("请求超时，请检查网络或代理设置")) from e
        except httpx.HTTPError as e:
            if ctx.cancelled:
                raise Cancelled() from None
            raise ServiceError(tr("网络错误：{e}").format(e=e)) from e
        except (KeyError, IndexError, TypeError, ValueError) as e:
            if ctx.cancelled:
                raise Cancelled() from None
            raise ServiceError(tr("解析返回结果失败：{e!r}").format(e=e)) from e
