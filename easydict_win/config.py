"""Persistent settings stored as JSON.

Location: ``%APPDATA%\\Easydict\\config.json`` on Windows,
``~/.config/easydict-win/config.json`` elsewhere. Override with the
``EASYDICT_CONFIG_DIR`` environment variable (used by tests).
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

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
    # appearance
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
        return [s for s in self.service_order if s in enabled]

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
            if default is not None and not isinstance(value, type(default)):
                # tolerate int/float mixups, ignore other bad types
                if isinstance(default, float) and isinstance(value, int):
                    value = float(value)
                else:
                    log.warning("ignoring bad config value %s=%r", key, value)
                    continue
            setattr(s, key, value)
        # make sure newly added services show up in the order list
        for sid in DEFAULT_SERVICE_ORDER:
            if sid not in s.service_order:
                s.service_order.append(sid)
        return s


class ConfigStore:
    """Load/save :class:`Settings` atomically."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or config_dir()
        self.path = self.directory / "config.json"
        self._lock = threading.Lock()
        self.settings = self.load()

    def load(self) -> Settings:
        try:
            # utf-8-sig: Notepad / PowerShell 5 may add a BOM when the file is edited by hand
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return Settings.from_dict(data)
        except FileNotFoundError:
            pass
        except Exception:  # corrupt file: keep a backup and start fresh
            log.exception("failed to read %s", self.path)
            try:
                self.path.replace(self.path.with_suffix(".json.bak"))
            except OSError:
                pass
        return Settings()

    def save(self) -> bool:
        """Write the settings; never raises (called from Qt event handlers such as hideEvent)."""
        with self._lock:
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(self.settings.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, self.path)
                return True
            except OSError:
                log.exception("could not save %s", self.path)
                return False
