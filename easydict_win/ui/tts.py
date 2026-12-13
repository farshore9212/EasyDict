"""Pronunciation: online audio (Youdao) or the system speech engine."""

from __future__ import annotations

import logging
import threading
from typing import Any

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLocale, QObject, QUrl, Signal

from ..config import Settings
from ..languages import LANGUAGES
from ..services.base import CancelEvent
from ..services.youdao import voice_url

log = logging.getLogger(__name__)
_MAX_AUDIO_BYTES = 2 * 1024 * 1024


class _AudioBridge(QObject):
    ready = Signal(int, object)


class Speaker(QObject):
    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        # created lazily; _player becomes False if QtMultimedia is unavailable
        self._player: Any = None
        self._audio: Any = None
        self._audio_buf: QBuffer | None = None
        self._tts: Any = None
        self._tts_failed = False
        self._fallback: tuple[str, str] | None = None  # (text, lang) spoken locally if online audio fails
        self._play_seq = 0
        self._fetch_cancel: CancelEvent | None = None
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
        from PySide6.QtMultimedia import QMediaPlayer
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
            QMediaPlayer.MediaStatus.EndOfMedia,
        ):
            self._fallback = None

    def _on_playback_state(self, state: Any) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        if state == QMediaPlayer.PlaybackState.PlayingState:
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
        # QMediaPlayer does not use Settings.proxy; fetch on a cancellable daemon thread
        # after building the HTTP client on the GUI thread (no first-imports on workers).
        from ..query import build_http_client
        try:
            client = build_http_client(proxy, min(self.settings.timeout, 10.0))
        except Exception:
            log.warning("proxy invalid for online pronunciation; falling back", exc_info=True)
            return False
        self._play_seq += 1
        seq = self._play_seq
        cancel = CancelEvent()
        self._fetch_cancel = cancel
        bridge = self._bridge

        def work() -> None:
            payload: bytes | None = None
            try:
                with client.stream("GET", url) as resp:
                    cancel.on_cancel(resp.close)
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
                        cancel.remove_callback(resp.close)
            except Exception:
                if cancel.is_set():
                    return
                log.debug("proxied pronunciation fetch failed", exc_info=True)
            finally:
                client.close()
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
            locales = tts.availableLocales()
            match = next((loc for loc in locales if loc.name() == wanted.name()), None)
            if match is None:
                match = next((loc for loc in locales if loc.language() == wanted.language()), None)
            if match is not None:
                tts.setLocale(match)
        tts.say(text)
