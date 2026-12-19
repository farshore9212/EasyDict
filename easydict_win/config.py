"""Persistent settings stored as JSON.

Location: ``%APPDATA%\\Easydict\\config.json`` on Windows,
``~/.config/easydict-win/config.json`` elsewhere. Override with the
``EASYDICT_CONFIG_DIR`` environment variable (used by tests).
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import threading
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from .languages import LANGUAGE_CODES
from .platform import dpapi

log = logging.getLogger(__name__)

_CLAMP_RANGES: dict[str, tuple[int | float, int | float]] = {
    "font_size": (11, 22),
    "window_width": (300, 2400),
    "window_height": (200, 2400),
    "history_limit": (100, 100_000),
    "timeout": (3.0, 120.0),
}
_VALID_ENUMS: dict[str, set[str]] = {
    "ui_language": {"system", "zh", "en"},
    "theme": {"system", "light", "dark"},
    "tts_engine": {"youdao", "system"},
    "ocr_engine": {"auto", "windows", "rapidocr"},
}
_VALID_LANGUAGES = frozenset(LANGUAGE_CODES)

DEFAULT_SERVICE_ORDER = [
    "youdao_dict",
    "google",
    "deepl",
    "openai",
    "claude",
    "gemini",
    "deepseek",
    "ollama",
    "custom_openai",
    "azure",
    "baidu",
    "tencent",
    "caiyun",
    "niutrans",
    "youdao",
]
DEFAULT_ENABLED = {"youdao_dict", "google"}


def config_dir() -> Path:
    env = os.environ.get("EASYDICT_CONFIG_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "Easydict"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "easydict-win"


@dataclass
class Hotkeys:
    # macOS Easydict uses Option+A/S/D; plain Alt+letter is a bad global hotkey on
    # Windows (Alt+D = browser address bar, Alt+F = File menu, Alt+A = WeChat
    # screenshot), so the defaults add Ctrl.
    input_translate: str = "Ctrl+Alt+E"
    snip_translate: str = "Ctrl+Alt+S"
    select_translate: str = "Ctrl+Alt+D"
    show_window: str = "Ctrl+Alt+F"
    silent_ocr: str = "Ctrl+Alt+Shift+S"
    clipboard_translate: str = ""


@dataclass
class Settings:
    # languages
    first_language: str = "zh-Hans"
    second_language: str = "en"
    # behaviour
    mouse_select_translate: bool = True     # show the floating query icon after selecting text
    popup_query_on_hover: bool = True       # icon triggers on hover (otherwise on click)
    popup_require_text_cursor: bool = True  # only after selecting where the cursor is the text I-beam
    popup_ignored_apps: list[str] = field(default_factory=list)  # process names where mouse popup is suppressed
    auto_query_ocr: bool = True
    auto_copy_ocr_text: bool = False
    auto_copy_first_result: bool = False
    auto_play_word_audio: bool = False
    clear_input_on_show: bool = True
    hide_on_deactivate: bool = True          # mini window hides when it loses focus (unless pinned)
    restore_clipboard: bool = True
    skip_collapsed_services: bool = True     # collapsed (e.g. paid AI) services query only when expanded
    show_window_on_startup: bool = True
    launch_at_login: bool = False
    window_follows_cursor: bool = True       # show near the mouse cursor for select / OCR translate
    # query history (history.db next to the config file)
    history_enabled: bool = True
    history_limit: int = 2000                # oldest entries beyond this are dropped; favourites are kept
    # appearance
    ui_language: str = "system"              # system | zh | en ; applied at startup (see i18n.py)
    theme: str = "system"                    # system | light | dark
    font_size: int = 14
    window_width: int = 420
    window_height: int = 560                 # with auto height: the maximum height
    window_auto_height: bool = True          # shrink/grow the window to fit the results
    # network
    proxy: str = ""                          # e.g. http://127.0.0.1:7890 ; empty = system proxy
    timeout: float = 20.0
    # tts: "system" (Windows speech) or "youdao" (online, English words)
    tts_engine: str = "youdao"
    # OCR: "auto" | "windows" | "rapidocr"
    ocr_engine: str = "auto"
    ocr_language: str = "auto"               # "auto" (from the two languages) or a Windows recognizer tag
    ocr_merge_lines: bool = True             # join lines wrapped by the layout into paragraphs
    # services
    service_order: list[str] = field(default_factory=lambda: list(DEFAULT_SERVICE_ORDER))
    enabled_services: list[str] = field(default_factory=lambda: sorted(DEFAULT_ENABLED))
    collapsed_services: list[str] = field(default_factory=list)
    service_options: dict[str, dict[str, Any]] = field(default_factory=dict)
    hotkeys: Hotkeys = field(default_factory=Hotkeys)

    # ------------------------------------------------------------------ helpers
    def service_option(self, service_id: str, key: str, default: Any = None) -> Any:
        return self.service_options.get(service_id, {}).get(key, default)

    def set_service_option(self, service_id: str, key: str, value: Any) -> None:
        self.service_options.setdefault(service_id, {})[key] = value

    def ordered_enabled_services(self) -> list[str]:
        enabled = set(self.enabled_services)
        ordered = [s for s in self.service_order if s in enabled]
        seen = set(ordered)
        for s in self.enabled_services:
            if s not in seen:
                ordered.append(s)
                seen.add(s)
        return ordered

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        s = cls()
        known = {f.name for f in fields(cls)}
        for key, value in data.items():
            if key not in known:
                continue
            if key == "hotkeys" and isinstance(value, dict):
                hk = Hotkeys()
                for hk_key, hk_val in value.items():
                    if hasattr(hk, hk_key) and isinstance(hk_val, str):
                        setattr(hk, hk_key, hk_val)
                s.hotkeys = hk
                continue
            default = getattr(s, key)
            if default is not None:
                if isinstance(default, bool):
                    if not isinstance(value, bool):
                        log.warning("ignoring bad config value %s=%r", key, value)
                        continue
                elif isinstance(value, bool) or not isinstance(value, type(default)):
                    # tolerate int/float mixups (excluding bool, which subclasses int), ignore other bad types
                    if isinstance(default, float) and isinstance(value, int) and not isinstance(value, bool):
                        value = float(value)
                    else:
                        log.warning("ignoring bad config value %s=%r", key, value)
                        continue
                elif isinstance(default, list):
                    if key == "popup_ignored_apps":
                        value = list(dict.fromkeys(x.strip() for x in value if isinstance(x, str) and x.strip()))
                    else:
                        value = list(dict.fromkeys(x for x in value if isinstance(x, str)))
                elif key == "service_options":
                    value = {k: v for k, v in value.items() if isinstance(k, str) and isinstance(v, dict)}
            if key in _VALID_ENUMS and value not in _VALID_ENUMS[key]:
                log.warning("ignoring invalid config enum %s=%r", key, value)
                continue
            if key in ("first_language", "second_language") and value not in _VALID_LANGUAGES:
                log.warning("ignoring unknown language code %s=%r", key, value)
                continue
            if key in _CLAMP_RANGES:
                lo, hi = _CLAMP_RANGES[key]
                value = type(default)(min(hi, max(lo, value)))
            setattr(s, key, value)
        if s.first_language == s.second_language:
            s.second_language = "en" if s.first_language != "en" else "zh-Hans"
        # make sure newly added services show up in the order list
        for sid in DEFAULT_SERVICE_ORDER:
            if sid not in s.service_order:
                s.service_order.append(sid)
        return s


class ConfigStore:
    """Load/save :class:`Settings` atomically.

    Secret service options (API keys) are plain text in memory and encrypted with DPAPI in
    the file (Windows; see platform/dpapi.py). Plain-text secrets from older versions or
    hand edits are accepted and encrypted on the next save.
    """

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or config_dir()
        self.path = self.directory / "config.json"
        self._lock = threading.Lock()
        # (service id, option key) of secrets that could not be decrypted: the file was
        # copied from another Windows user or computer. They are empty now; the original
        # file is kept as config.json.undecryptable.bak.
        self.undecryptable: list[tuple[str, str]] = []
        self._plain_secrets = False
        self._backup_failed = False
        self.settings = self.load()
        if dpapi.available() and (self._plain_secrets or (self.undecryptable and not self._backup_failed)):
            # encrypt plain-text keys from an older version / a hand edit right away, and
            # report undecryptable ones only once (their ciphertext is in the backup)
            self.save()

    def _backup_corrupt(self) -> None:
        try:
            self.path.replace(self.path.with_suffix(".json.bak"))
        except OSError:
            pass

    def load(self) -> Settings:
        settings = Settings()
        raw: str | None = None
        for attempt in range(3):
            try:
                # utf-8-sig: Notepad / PowerShell 5 may add a BOM when the file is edited by hand
                raw = self.path.read_text(encoding="utf-8-sig")
                break
            except FileNotFoundError:
                return settings
            except PermissionError:
                if attempt == 2:
                    log.exception("cannot read %s after retries; leaving file untouched", self.path)
                    return Settings()
                time.sleep(0.02 * (attempt + 1))
            except UnicodeDecodeError:  # corrupt file: keep a backup and start fresh
                log.exception("corrupt encoding in %s", self.path)
                self._backup_corrupt()
                return Settings()
            except OSError:
                log.exception("failed to read %s; leaving file untouched", self.path)
                return Settings()
        if raw is None:
            return settings
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                settings = Settings.from_dict(data)
        except json.JSONDecodeError:  # corrupt JSON: keep a backup and start fresh
            log.exception("corrupt JSON in %s", self.path)
            self._backup_corrupt()
            return Settings()
        try:  # a problem here must not be mistaken for a corrupt file (which would reset everything)
            self._decrypt(settings)
            self._normalize(settings)
        except Exception:
            log.exception("could not post-process the settings")
        return settings

    @staticmethod
    def _normalize(settings: Settings) -> None:
        from .services import normalize_options
        for sid in list(settings.service_options):
            options = settings.service_options[sid]
            if isinstance(options, dict):
                normalize_options(sid, options)
                if not options:
                    del settings.service_options[sid]

    def _decrypt(self, settings: Settings) -> None:
        from .services import secret_keys  # not at import time: services import this module
        self.undecryptable, self._plain_secrets, self._backup_failed = [], False, False
        for sid, options in settings.service_options.items():
            if not isinstance(options, dict):
                continue
            secrets = secret_keys(sid)
            for key, value in options.items():
                if dpapi.is_protected(value):
                    plain = dpapi.unprotect(value)
                    if plain is None:
                        log.warning("cannot decrypt %s.%s (config from another user or computer?)", sid, key)
                        self.undecryptable.append((sid, key))
                    options[key] = plain or ""
                elif key in secrets and isinstance(value, str) and value:
                    self._plain_secrets = True
        if self.undecryptable:
            try:
                shutil.copy2(self.path, self._free_backup_path())
            except OSError:
                # without a backup the file keeps the only copy of the ciphertext: do not
                # rewrite it on our own (see __init__)
                self._backup_failed = True
                log.exception("could not back up %s", self.path)

    def _free_backup_path(self) -> Path:
        """config.json.undecryptable.bak, or .2.bak ... when an earlier backup exists."""
        candidate, n = self.path.with_suffix(".json.undecryptable.bak"), 1
        while candidate.exists():
            n += 1
            candidate = self.path.with_suffix(f".json.undecryptable.{n}.bak")
        return candidate

    @staticmethod
    def _encrypted(data: dict[str, Any]) -> dict[str, Any]:
        """``Settings.to_dict()`` with the secret options encrypted (in place)."""
        from .services import secret_keys
        for sid, options in data.get("service_options", {}).items():
            if not isinstance(options, dict):
                continue
            for key in secret_keys(sid):
                value = options.get(key)
                if isinstance(value, str) and value:
                    options[key] = dpapi.protect(value)
        return data

    def save(self) -> bool:
        """Write the settings; never raises (called from Qt event handlers such as hideEvent)."""
        with self._lock:
            tmp = self.path.with_suffix(".json.tmp")
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                data = self._encrypted(self.settings.to_dict())
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                if os.name != "nt":
                    try:
                        os.chmod(tmp, 0o600)
                    except OSError:
                        pass
                for attempt in range(3):
                    try:
                        os.replace(tmp, self.path)
                        break
                    except PermissionError:
                        if attempt == 2:
                            raise
                        time.sleep(0.02 * (attempt + 1))
                self._plain_secrets = False
                return True
            except Exception:  # OSError, or anything unexpected while encrypting
                log.exception("could not save %s", self.path)
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                return False
