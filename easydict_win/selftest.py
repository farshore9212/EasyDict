"""``easydict --selftest [report.json]``: exercise the platform integration
without user interaction. Used by CI on Windows and handy for bug reports."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication

from . import __version__

CRITICAL = {"imports", "config", "query_window", "settings_dialog", "full_app", "query_pipeline", "hotkey", "history", "english_ui", "rapidocr",
            "clipboard"}
# On Windows these must work too: a frozen build missing winrt or the Qt speech plugins
# would otherwise pass silently ("no engine" / empty engine list).
if sys.platform == "win32":
    CRITICAL |= {"ocr", "mouse_hook", "send_input", "tts", "secrets", "media", "qt_translation"}


def _check(results: dict, name: str, fn: Callable[[], object]) -> None:
    start = time.perf_counter()
    try:
        detail = fn()
        results[name] = {"ok": True, "detail": detail}
    except Exception as e:
        results[name] = {"ok": False, "detail": f"{e!r}", "trace": traceback.format_exc(limit=4)}
    results[name]["ms"] = round((time.perf_counter() - start) * 1000)


def _render_text_png(text: str) -> bytes:
    from .app import image_to_png
    img = QImage(900, 160, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    f = QFont()
    f.setFamilies(["Arial", "Microsoft YaHei", "Noto Sans CJK SC", "WenQuanYi Micro Hei", "PingFang SC"])
    f.setPixelSize(56)
    p.setFont(f)
    p.setPen(QColor("black"))
    p.drawText(QRect(0, 0, 900, 160), Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return image_to_png(img)


def run_selftest(qapp: QApplication, report: str = "-") -> int:
    os.environ.setdefault("EASYDICT_CONFIG_DIR", tempfile.mkdtemp(prefix="easydict-selftest-"))
    results: dict[str, dict] = {}
    from .config import ConfigStore

    def imports():
        from . import app, services  # noqa: F401
        from .services import SERVICE_CLASSES
        return sorted(SERVICE_CLASSES)

    _check(results, "imports", imports)

    store_holder = {}

    def config():
        store = ConfigStore(Path(os.environ["EASYDICT_CONFIG_DIR"]))
        store.settings.font_size = 15
        store.save()
        again = ConfigStore(store.directory)
        assert again.settings.font_size == 15
        store_holder["store"] = again
        return str(store.path)

    _check(results, "config", config)

    def query_window():
        from .query import QueryController
        from .ui.query_window import QueryWindow
        from .ui.theme import LIGHT
        from .ui.tts import Speaker
        store = store_holder["store"]
        ctrl = QueryController(store)
        w = QueryWindow(store, ctrl, Speaker(store.settings), LIGHT)
        w.show_at(None)
        qapp.processEvents()
        w.set_text("hello")
        ok = w.isVisible()
        w.hide()
        return {"visible": ok}

    _check(results, "query_window", query_window)

    def settings_dialog():
        from .ui.settings_dialog import SettingsDialog
        dlg = SettingsDialog(store_holder["store"].settings)
        dlg.show()
        qapp.processEvents()
        assert dlg.collect() is not None
        dlg.close()
        return "ok"

    _check(results, "settings_dialog", settings_dialog)

    def full_app():
        from .app import EasydictApp
        store = store_holder["store"]
        store.settings.show_window_on_startup = False
        a = EasydictApp(qapp, store, background=True)
        try:
            for theme in ("dark", "light"):
                store.settings.theme = theme
                a.apply_settings()
            a.input_translate()
            qapp.processEvents()
            visible = a.window.isVisible()
            a.window.hide()
            return {"window": visible, "hotkey_errors": a.hotkey_errors, "mouse_hook": a.watcher.running}
        finally:
            a.hotkeys.stop()
            a.watcher.stop()
            a.controller.shutdown()
            a.tray.hide()

    _check(results, "full_app", full_app)

    def query_pipeline():
        """Run real service code for each kind (dictionary, translate, streaming AI) through
        the controller with in-memory transports: catches modules missing from a frozen build."""
        import httpx
        import httpx2

        from .query import QueryController
        from .services.llm import _PRELOAD_SSE, ClaudeService

        def fake(request: httpx.Request) -> httpx.Response:
            if request.url.host == "dict.youdao.com":
                return httpx.Response(200, json={"ec": {"word": [{"usphone": "həˈloʊ", "trs": [
                    {"tr": [{"l": {"i": ["int. 你好"]}}]}]}]}})
            return httpx.Response(200, json={"sentences": [{"trans": "你好"}], "src": "en"})

        store = store_holder["store"]
        s = store.settings
        saved = (list(s.enabled_services), dict(s.service_options))
        s.enabled_services = ["youdao_dict", "google", "claude"]
        s.set_service_option("claude", "api_key", "sk-selftest")
        QueryController.transport = httpx.MockTransport(fake)
        ClaudeService.transport = httpx2.MockTransport(lambda r: httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=_PRELOAD_SSE.encode()))
        done: dict[str, str] = {}
        try:
            ctrl = QueryController(store)
            ctrl.finished.connect(lambda qid, sid, r: done.__setitem__(sid, r.copy_text()))
            ctrl.failed.connect(lambda qid, sid, msg: done.__setitem__(sid, "FAILED: " + msg))
            ctrl.query("hello")
            deadline = time.monotonic() + 20
            while len(done) < 3 and time.monotonic() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
            ctrl.shutdown()
        finally:
            QueryController.transport = None
            ClaudeService.transport = None
            s.enabled_services, s.service_options = saved
        assert done.get("youdao_dict") == "int. 你好" and done.get("google") == "你好" \
            and done.get("claude") == "ok", done
        return done

    _check(results, "query_pipeline", query_pipeline)

    def live_https():
        """Real HTTPS requests (non-critical: needs network). Verifies TLS certificates work
        in a frozen build for both HTTP stacks (httpx: services, httpx2: Claude SDK)."""
        import anthropic

        from .query import build_http_client
        out = {}
        with build_http_client("", 15) as http:
            resp = http.get("https://dict.youdao.com/jsonapi", params={"q": "hello", "le": "eng"})
            out["youdao_status"] = resp.status_code
            out["youdao_has_entry"] = "ec" in resp.json()
        with anthropic.DefaultHttpxClient() as http2:
            out["anthropic_status"] = http2.get("https://api.anthropic.com/v1/models").status_code  # 401 = TLS ok
        assert out["youdao_status"] == 200 and out["youdao_has_entry"] and out["anthropic_status"] in (401, 403), out
        return out

    _check(results, "live_https", live_https)

    def hotkey():
        from .platform.hotkey import HotkeyManager
        mgr = HotkeyManager()
        if not mgr.supported:
            return "skipped (not Windows)"
        errors = mgr.set_bindings({"test": "Ctrl+Alt+Shift+F11"})
        mgr.stop()
        assert not errors, errors
        return "registered Ctrl+Alt+Shift+F11"

    _check(results, "hotkey", hotkey)

    def mouse_hook():
        from .platform.mouse_hook import MouseSelectionWatcher
        w = MouseSelectionWatcher()
        if not w.supported:
            return "skipped (not Windows)"
        w.start()
        running = w.running
        w.stop()
        assert running
        return "raw mouse input registered"

    _check(results, "mouse_hook", mouse_hook)

    def clipboard():
        from .platform import selection, win32
        if not win32.IS_WINDOWS:
            return "skipped (not Windows)"
        selection.set_clipboard_text("easydict-selftest-1")
        backup = selection.backup_clipboard()
        assert backup is not None, "clipboard backup failed"
        selection.set_clipboard_text("easydict-selftest-2")
        assert selection.get_clipboard_text() == "easydict-selftest-2"
        selection.restore_clipboard(backup)
        got = selection.get_clipboard_text()
        assert got == "easydict-selftest-1", got
        return {"formats_backed_up": [f for f, _ in backup]}

    _check(results, "clipboard", clipboard)

    def send_input():
        from .platform import selection, win32
        if not win32.IS_WINDOWS:
            return "skipped (not Windows)"
        n = selection.send_keys([(win32.VK_DUMMY, False), (win32.VK_DUMMY, True)])
        return {"events_sent": n}

    _check(results, "send_input", send_input)

    def ocr_check():
        from .platform import ocr
        info: dict[str, Any] = {"windows": ocr.windows_ocr_available(), "rapidocr": ocr.rapidocr_available()}
        if sys.platform == "win32" and info["windows"]:
            info["languages"] = ocr.windows_ocr_languages()
        if sys.platform == "win32" and not info["windows"]:
            raise AssertionError(f"Windows OCR unavailable (winrt missing?): {info}")
        if not info["windows"]:
            return info | {"result": "skipped (no Windows OCR)"}
        text = ocr.recognize(_render_text_png("Hello Easydict 2026"), "windows")
        info["result"] = text
        assert "hello" in text.lower(), text
        return info

    _check(results, "ocr", ocr_check)

    def rapidocr_check():
        # the bundled native library and models must load, read Chinese/English, and unload cleanly without network
        from .platform import ocr
        assert ocr.rapidocr_available(), "RapidOCRLite native library or models missing"
        ocr.preload("rapidocr")
        start = time.perf_counter()
        ocr.warm_up_rapidocr()
        load_s = time.perf_counter() - start
        assert ocr.rapidocr_loaded(), "RapidOCR handle was not created"
        start = time.perf_counter()
        text = ocr.recognize(_render_text_png("截图翻译 Easydict 2026"), "rapidocr")
        rec_s = time.perf_counter() - start
        unloaded = ocr.unload_rapidocr()
        info = {"result": text, "load_s": round(load_s, 2), "recognize_s": round(rec_s, 2), "unloaded": unloaded}
        assert unloaded and not ocr.rapidocr_loaded(), info
        assert "Easydict" in text and "2026" in text, info
        if sys.platform == "win32":  # Microsoft YaHei is always there; Linux may lack a CJK font
            assert "截图翻译" in text, info
        return info

    _check(results, "rapidocr", rapidocr_check)

    def tts():
        from PySide6.QtTextToSpeech import QTextToSpeech
        engines = QTextToSpeech.availableEngines()
        if sys.platform == "win32":
            assert {"sapi", "winrt"} & set(engines), f"no Windows speech engine plugin: {engines}"
        return {"engines": engines}

    _check(results, "tts", tts)

    def screenshot():
        shots = [(s.name(), s.grabWindow(0).size().toTuple()) for s in qapp.screens()]
        return shots

    _check(results, "screenshot", screenshot)

    def qt_translation():
        from PySide6.QtCore import QLibraryInfo, QTranslator
        path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        loaded = QTranslator().load("qtbase_zh_CN", path)
        assert loaded, f"qtbase_zh_CN.qm not found in {path}"
        return {"path": path}

    _check(results, "qt_translation", qt_translation)

    def media():
        # The online pronunciation is played with QMediaPlayer: check that the multimedia
        # backend shipped with the app can open and decode a sound file.
        import math
        import struct
        import wave

        from PySide6.QtCore import QUrl
        from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tone.wav")
            with wave.open(path, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 6))) for i in range(8000)))
            player, output = QMediaPlayer(), QAudioOutput()
            player.setAudioOutput(output)
            player.setSource(QUrl.fromLocalFile(path))
            loaded = (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia,
                      QMediaPlayer.MediaStatus.EndOfMedia)
            deadline = time.monotonic() + 5
            while (time.monotonic() < deadline and player.mediaStatus() not in loaded
                   and player.error() == QMediaPlayer.Error.NoError):
                qapp.processEvents()
                time.sleep(0.02)
            info: dict[str, Any] = {"status": player.mediaStatus().name, "error": player.error().name,
                    "error_text": player.errorString(), "duration_ms": player.duration(),
                    "audio_outputs": len(QMediaDevices.audioOutputs()),
                    "backend": os.environ.get("QT_MEDIA_BACKEND", "default")}
            player.setSource(QUrl())      # release the file before the directory is removed
            player.deleteLater()
            output.deleteLater()
            qapp.processEvents()
        assert info["status"] in [s.name for s in loaded] and info["duration_ms"] > 0, info
        return info

    _check(results, "media", media)

    def english_ui():
        from PySide6.QtWidgets import QTabWidget

        from . import i18n
        from .config import Settings
        from .ui.settings_dialog import SettingsDialog
        i18n.set_language("en")
        try:
            dlg = SettingsDialog(Settings())
            tab_widget = dlg.findChildren(QTabWidget)[0]
            title, tabs = dlg.windowTitle(), [tab_widget.tabText(i) for i in range(tab_widget.count())]
            dlg.deleteLater()
        finally:
            i18n.set_language("zh")
        assert title == "Easydict Settings" and tabs[0] == "General", (title, tabs)
        return {"title": title, "tabs": tabs}

    _check(results, "english_ui", english_ui)

    def history():
        import tempfile

        from .history import HistoryStore
        with tempfile.TemporaryDirectory() as tmp:
            h = HistoryStore(Path(tmp) / "history.db")
            entry_id = h.add("自检 selftest", "zh-Hans", "en")
            assert entry_id is not None
            h.set_result(entry_id, "selftest", "ok")
            found = h.search("自检")
            on_disk = h.path != ":memory:"
            h.close()
        assert found and found[0].result == "ok" and on_disk, (found, on_disk)
        import sqlite3
        return {"sqlite": sqlite3.sqlite_version}

    _check(results, "history", history)

    def secrets():
        from .platform import dpapi
        if not dpapi.available():
            return "skipped (not Windows)"
        secret = "sk-自检-" + "x" * 40
        blob = dpapi.protect(secret)
        assert dpapi.is_protected(blob) and secret not in blob, "secret was not encrypted"
        assert dpapi.unprotect(blob) == secret, "DPAPI round trip failed"
        assert dpapi.unprotect(dpapi.PREFIX + "AAAA") is None
        return {"encrypted_length": len(blob)}

    _check(results, "secrets", secrets)

    def autostart_check():
        from .platform import autostart
        return {"enabled": autostart.is_enabled(), "command": autostart.launch_command()}

    _check(results, "autostart", autostart_check)

    failed_critical = [k for k in CRITICAL if not results.get(k, {}).get("ok")]
    out = {"version": __version__, "platform": sys.platform, "python": sys.version,
           "ok": not failed_critical, "failed_critical": failed_critical, "checks": results}
    text = json.dumps(out, ensure_ascii=False, indent=2, default=str)
    if report == "-":
        if sys.stdout is not None:
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(errors="backslashreplace")
            print(text)
    else:
        Path(report).write_text(text, encoding="utf-8")
    return 0 if not failed_critical else 1
