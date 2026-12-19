"""Pronunciation: online audio (Youdao) or the system speech engine."""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import Future
from typing import Any

import httpx
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLocale, QObject, QUrl, Signal

from ..config import Settings
from ..languages import LANGUAGES
from ..net import AsyncLoopThread, build_async_http_client, preload_async_http
from ..services.base import CancelEvent, abort_sync_response
from ..services.youdao import voice_url

log = logging.getLogger(__name__)
_MAX_AUDIO_BYTES = 2 * 1024 * 1024


class _AudioBridge(QObject):
    ready = Signal(int, object)


class Speaker(QObject):
    def __init__(self, settings: Settings, parent: QObject | None = None,
                 runner: AsyncLoopThread | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._runner = runner
        # created lazily; _player becomes False if QtMultimedia is unavailable
        self._player: Any = None
        self._audio: Any = None
        self._audio_buf: QBuffer | None = None
        self._tts: Any = None
        self._tts_failed = False
        self._locales_for: Any = None
        self._locales: list[QLocale] = []
        self._fallback: tuple[str, str] | None = None  # (text, lang) spoken locally if online audio fails
        self._play_seq = 0
        self._fetch_cancel: CancelEvent | None = None
        self._sync_client: httpx.Client | None = None
        self._sync_client_key: tuple[str, float] | None = None
        self._async_client: httpx.AsyncClient | None = None
        self._async_client_key: tuple[str, float] | None = None
        self._bridge = _AudioBridge(self)
        self._bridge.ready.connect(self._on_audio_fetched)

    # lazily create heavy multimedia objects
    def _media(self):
        if self._player is None:
            try:
                from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
                self._player = QMediaPlayer(self)
                self._audio = QAudioOutput(self)
                self._player.setAudioOutput(self._audio)
                self._player.errorOccurred.connect(self._on_media_error)
                self._player.mediaStatusChanged.connect(self._on_media_status)
                self._player.playbackStateChanged.connect(self._on_playback_state)
            except Exception:
                log.exception("QtMultimedia unavailable")
                self._player = False
        return self._player or None

    def _engine(self):
        if self._tts is None and not self._tts_failed:
            try:
                from PySide6.QtTextToSpeech import QTextToSpeech
                self._tts = QTextToSpeech(self)
            except Exception:
                log.exception("QtTextToSpeech unavailable")
                self._tts_failed = True
        return self._tts

    def _on_media_status(self, status: Any) -> None:
        """Clear fallback once media actually loaded/buffered so late errors don't re-speak."""
        if getattr(status, "name", "") in ("LoadedMedia", "BufferedMedia", "EndOfMedia"):
            self._fallback = None

    def _on_playback_state(self, state: Any) -> None:
        if getattr(state, "name", "") == "PlayingState":
            self._fallback = None

    def _on_media_error(self, *_args) -> None:
        """Offline / audio URL unreachable: speak with the system voice instead of staying silent."""
        pending, self._fallback = self._fallback, None
        if pending is not None:
            log.info("online pronunciation unavailable; using the system voice")
            self.speak_system(*pending)

    def _release_buffer(self) -> None:
        if self._audio_buf is not None:
            self._audio_buf.close()
            self._audio_buf.deleteLater()
            self._audio_buf = None

    def stop(self) -> None:
        self._play_seq += 1
        if self._fetch_cancel is not None:
            self._fetch_cancel.set()
            self._fetch_cancel = None
        self._fallback = None
        if self._player:
            self._player.stop()
            self._player.setSource(QUrl())
        self._release_buffer()
        if self._tts:
            self._tts.stop()

    def close(self) -> None:
        """Stop playback and close any cached HTTP clients used for proxied audio."""
        self.stop()
        if self._sync_client is not None:
            client, self._sync_client, self._sync_client_key = self._sync_client, None, None
            try:
                client.close()
            except Exception:
                pass
        if self._async_client is not None:
            aclient, self._async_client, self._async_client_key = self._async_client, None, None
            if self._runner is not None and not self._runner.closed:
                try:
                    self._runner.submit(aclient.aclose()).result(timeout=1.0)
                except Exception:
                    pass

    def _get_sync_client(self, proxy: str, timeout: float) -> httpx.Client:
        key = (proxy, timeout)
        if self._sync_client is not None and self._sync_client_key == key:
            return self._sync_client
        from ..query import build_http_client
        client = build_http_client(proxy, timeout)
        old = self._sync_client
        self._sync_client = client
        self._sync_client_key = key
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        return client

    def _get_async_client(self, proxy: str, timeout: float) -> httpx.AsyncClient:
        key = (proxy, timeout)
        if self._async_client is not None and self._async_client_key == key:
            return self._async_client
        preload_async_http()
        client = build_async_http_client(proxy, timeout)
        old = self._async_client
        self._async_client = client
        self._async_client_key = key
        if old is not None and self._runner is not None and not self._runner.closed:
            try:
                self._runner.submit(old.aclose())
            except Exception:
                pass
        return client

    def _on_audio_fetched(self, seq: int, data: bytes | None) -> None:
        if seq != self._play_seq:
            return
        if not data:
            self._on_media_error()
            return
        player = self._media()
        if not player:
            self._on_media_error()
            return
        # Detach any active QBuffer from the media backend before closing/deleting it.
        player.stop()
        player.setSource(QUrl())
        self._release_buffer()
        buf = QBuffer(self)
        buf.setData(QByteArray(data))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        self._audio_buf = buf
        player.setSourceDevice(buf, QUrl("audio.mp3"))
        player.play()

    def play_url(self, url: str) -> bool:
        player = self._media()
        if not player:
            return False
        player.stop()
        proxy = self.settings.proxy.strip()
        if not proxy:
            player.setSource(QUrl(url))
            player.play()
            return True
        timeout = min(self.settings.timeout, 10.0)
        self._play_seq += 1
        seq = self._play_seq
        cancel = CancelEvent()
        self._fetch_cancel = cancel
        bridge = self._bridge

        # Prefer the shared asyncio I/O loop when available: reuses connection pool and
        # cancels cleanly at any stage (DNS/TCP/TLS/headers/body).
        if self._runner is not None and not self._runner.closed:
            try:
                aclient = self._get_async_client(proxy, timeout)
            except Exception:
                log.warning("proxy invalid for online pronunciation; falling back", exc_info=True)
                self._fetch_cancel = None
                return False

            async def afetch() -> None:
                payload: bytes | None = None
                try:
                    async with aclient.stream("GET", url) as resp:
                        if resp.status_code < 400:
                            chunks: list[bytes] = []
                            total = 0
                            async for chunk in resp.aiter_bytes():
                                if cancel.is_set():
                                    return
                                total += len(chunk)
                                if total > _MAX_AUDIO_BYTES:
                                    break
                                chunks.append(chunk)
                            if total <= _MAX_AUDIO_BYTES and chunks:
                                payload = b"".join(chunks)
                except asyncio.CancelledError:
                    return
                except Exception:
                    if cancel.is_set():
                        return
                    log.debug("proxied pronunciation fetch failed", exc_info=True)
                if not cancel.is_set():
                    try:
                        bridge.ready.emit(seq, payload)
                    except RuntimeError:
                        pass

            fut: Future[Any] = self._runner.submit(afetch())
            cancel.on_cancel(fut.cancel)
            return True

        # Standalone fallback (no shared AsyncLoopThread): reuse a cached sync httpx.Client
        # created on the GUI thread (zero first-imports on worker threads).
        try:
            client = self._get_sync_client(proxy, timeout)
        except Exception:
            log.warning("proxy invalid for online pronunciation; falling back", exc_info=True)
            self._fetch_cancel = None
            return False

        def work() -> None:
            payload: bytes | None = None
            try:
                with client.stream("GET", url) as resp:
                    abort = lambda: abort_sync_response(resp)  # noqa: E731
                    cancel.on_cancel(abort)
                    try:
                        if resp.status_code < 400:
                            chunks: list[bytes] = []
                            total = 0
                            for chunk in resp.iter_bytes():
                                if cancel.is_set():
                                    return
                                total += len(chunk)
                                if total > _MAX_AUDIO_BYTES:
                                    break
                                chunks.append(chunk)
                            if total <= _MAX_AUDIO_BYTES and chunks:
                                payload = b"".join(chunks)
                    finally:
                        cancel.remove_callback(abort)
            except Exception:
                if cancel.is_set():
                    return
                log.debug("proxied pronunciation fetch failed", exc_info=True)
            if not cancel.is_set():
                try:
                    bridge.ready.emit(seq, payload)
                except RuntimeError:
                    pass

        threading.Thread(target=work, daemon=True).start()
        return True

    def speak(self, text: str, lang: str = "en", audio_url: str = "") -> None:
        text = text.strip()
        if not text:
            return
        self.stop()
        online = self.settings.tts_engine == "youdao"  # "system": never request online audio
        if online and not audio_url and lang == "en" and len(text) <= 300:
            audio_url = voice_url(text, 2)
        if online and audio_url and self._play_with_fallback(audio_url, text, lang):
            return
        self.speak_system(text, lang)

    def _play_with_fallback(self, url: str, text: str, lang: str) -> bool:
        # armed before playing: an unreachable source may be reported from inside setSource()
        self._fallback = (text, lang)
        if self.play_url(url):
            return True
        self._fallback = None
        return False

    def speak_system(self, text: str, lang: str) -> None:
        tts = self._engine()
        if tts is None:
            return
        info = LANGUAGES.get(lang)
        if info and info.tts_locale:
            wanted = QLocale(info.tts_locale)
            if self._locales_for is not tts:
                self._locales = list(tts.availableLocales())
                self._locales_for = tts
            locales = self._locales
            match = next((loc for loc in locales if loc.name() == wanted.name()), None)
            if match is None:
                match = next((loc for loc in locales if loc.language() == wanted.language()), None)
            if match is not None:
                tts.setLocale(match)
        tts.say(text)
