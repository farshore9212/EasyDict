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

    # lazily create heavy multimedia objects
    def _media(self):
        if self._player is None:
            try:
                from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
                self._player = QMediaPlayer(self)
                self._audio = QAudioOutput(self)
                self._player.setAudioOutput(self._audio)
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

    def stop(self) -> None:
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
        if audio_url and self.play_url(audio_url):
            return
        if self.settings.tts_engine == "youdao" and lang == "en" and len(text) <= 300:
            if self.play_url(voice_url(text, 2)):
                return
        self.speak_system(text, lang)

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
