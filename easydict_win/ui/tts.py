"""Pronunciation: online audio (Youdao) or the system speech engine."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QLocale, QObject, QUrl

from ..config import Settings
from ..languages import LANGUAGES
from ..services.youdao import voice_url

log = logging.getLogger(__name__)


class Speaker(QObject):
    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        # created lazily; _player becomes False if QtMultimedia is unavailable
        self._player: Any = None
        self._audio: Any = None
        self._tts: Any = None
        self._tts_failed = False
        self._fallback: tuple[str, str] | None = None  # (text, lang) spoken locally if online audio fails

    # lazily create heavy multimedia objects
    def _media(self):
        if self._player is None:
            try:
                from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
                self._player = QMediaPlayer(self)
                self._audio = QAudioOutput(self)
                self._player.setAudioOutput(self._audio)
                self._player.errorOccurred.connect(self._on_media_error)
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

    def _on_media_error(self, *_args) -> None:
        """Offline / audio URL unreachable: speak with the system voice instead of staying silent."""
        pending, self._fallback = self._fallback, None
        if pending is not None:
            log.info("online pronunciation unavailable; using the system voice")
            self.speak_system(*pending)

    def stop(self) -> None:
        self._fallback = None
        if self._player:
            self._player.stop()
        if self._tts:
            self._tts.stop()

    def play_url(self, url: str) -> bool:
        player = self._media()
        if not player:
            return False
        player.stop()
        player.setSource(QUrl(url))
        player.play()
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
