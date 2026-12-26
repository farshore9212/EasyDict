"""Program start: command line, single instance, interface language, event loop."""

from __future__ import annotations

import argparse
import ctypes
import logging
import sys
import time

from PySide6.QtCore import QLibraryInfo, QLocale, QLockFile, Qt, QTimer, QTranslator
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from . import APP_NAME, __version__, i18n
from .app import EasydictApp
from .config import ConfigStore, config_dir
from .logs import enable_crash_log, enable_file_logging, setup_logging
from .platform import ocr
from .single_instance import accept_messages, send_to_running_instance, server_name
from .ui.theme import app_icon

log = logging.getLogger("easydict")


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="easydict", description="Easydict for Windows")
    p.add_argument("--background", action="store_true", help="start minimized to the tray")
    p.add_argument("--text", help="translate this text (sent to the running instance if any)")
    p.add_argument("--ocr", action="store_true", help="start a screenshot translation")
    p.add_argument("--quit", action="store_true", help="ask the running instance to exit")
    p.add_argument("--selftest", nargs="?", const="-", metavar="REPORT", help="run platform checks and exit")
    p.add_argument("--verbose", action="store_true")
    return p.parse_args(argv)


def _set_app_user_model_id() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Easydict.Windows")
        except Exception:
            pass


def system_ui_language() -> str:
    """The Windows display language. ``QLocale.system().name()`` is the regional *format*,
    which differs for e.g. a Chinese Windows set to English (United States) formats."""
    languages = QLocale.system().uiLanguages()
    return languages[0] if languages else QLocale.system().name()


def install_qt_translation(qapp: QApplication) -> bool:
    """Qt's own strings (standard dialog buttons such as Yes/No, context menus of text
    boxes) in Chinese when the interface is Chinese; Qt's source strings are English."""
    if i18n.language() != "zh":
        return False
    translator = QTranslator(qapp)
    if not translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        log.warning("Qt translation qtbase_zh_CN not found")
        return False
    return qapp.installTranslator(translator)


def _message_for(args: argparse.Namespace) -> str:
    """What an instance that is already running is asked to do."""
    if args.quit:
        return "quit"
    if args.text:
        return f"query:{args.text}"
    if args.ocr:
        return "ocr"
    # --background (e.g. the autostart entry) must not pop up a running instance
    return "noop" if args.background else "show"


def _create_qapplication() -> QApplication:
    _set_app_user_model_id()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    existing = QApplication.instance()
    qapp = existing if isinstance(existing, QApplication) else QApplication(sys.argv[:1])
    qapp.setApplicationName(APP_NAME)
    qapp.setApplicationVersion(__version__)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setWindowIcon(app_icon())
    return qapp


def _instance_lock() -> QLockFile:
    """A lock file decides which process is the primary instance, so two launches at
    the same moment (autostart + manual start) cannot both become servers."""
    lock_dir = config_dir()
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(lock_dir / "easydict.lock"))
    lock.setStaleLockTime(0)  # a crashed instance's lock is detected via its PID
    return lock


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # Defer opening RotatingFileHandler until after the single-instance lock is won, so
    # secondary launches never contend with the primary's log rotation on Windows.
    setup_logging(args.verbose, file_logging=False)
    qapp = _create_qapplication()
    if args.selftest:
        from .selftest import run_selftest
        return run_selftest(qapp, args.selftest)

    name = server_name()
    lock = _instance_lock()
    if not lock.tryLock(200):
        for _ in range(20):  # the primary may still be starting its server
            if send_to_running_instance(_message_for(args), name):
                log.info("another instance is running; message sent")
                return 0
            time.sleep(0.25)
        log.error("another instance holds the lock but does not answer")
        return 1

    if args.quit:
        lock.unlock()
        return 0

    enable_file_logging(args.verbose)
    crash_log = enable_crash_log()
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)  # only this user may connect
    if not server.listen(name):
        log.warning("single-instance server failed: %s", server.errorString())

    store = ConfigStore()
    i18n.set_language(i18n.resolve(store.settings.ui_language, system_ui_language()))
    install_qt_translation(qapp)
    app = EasydictApp(qapp, store, background=args.background or bool(args.text) or args.ocr)

    server.newConnection.connect(lambda: accept_messages(server, app.handle_message))

    if args.text:
        QTimer.singleShot(0, lambda: app.handle_message(f"query:{args.text}"))
    elif args.ocr:
        QTimer.singleShot(300, lambda: app.capture.snip_translate())
    if not QSystemTrayIcon.isSystemTrayAvailable():
        log.warning("system tray not available")
    log.info("Easydict %s started (config: %s)", __version__, store.path)
    try:
        return qapp.exec()
    finally:
        app._cleanup()
        ocr.shutdown_rapidocr()
        server.close()
        if crash_log is not None:
            crash_log.flush()       # keeps it referenced (and open) until here
        lock.unlock()
