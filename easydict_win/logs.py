"""Logging of the app: the rotating log file, uncaught exceptions and native crashes."""

from __future__ import annotations

import faulthandler
import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from types import TracebackType
from typing import Any, TextIO

from .config import config_dir

log = logging.getLogger("easydict")

CRASH_LOG_TAIL = 6000        # characters of the previous run's crash.log copied into the log
_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _make_file_handler() -> RotatingFileHandler | None:
    log_dir = config_dir() / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_dir / "easydict.log", maxBytes=1_000_000, backupCount=2,
                                      encoding="utf-8")
        handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        return handler
    except OSError:
        return None


def setup_logging(verbose: bool = False, file_logging: bool = True) -> None:
    handlers: list[logging.Handler] = []
    if file_logging:
        fh = _make_file_handler()
        if fh is not None:
            handlers.append(fh)
    if sys.stderr is not None:
        if hasattr(sys.stderr, "reconfigure"):
            # Chinese log messages must not raise on a cp1252/cp936 console
            sys.stderr.reconfigure(errors="backslashreplace")
        handlers.append(logging.StreamHandler())
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format=_LOG_FORMAT, handlers=handlers)
    quiet_network_loggers(verbose)

    def excepthook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
        log.critical("uncaught exception", exc_info=(exc_type, exc, tb))
    sys.excepthook = excepthook

    # The packaged app has no console, so what Python prints by default would be lost.
    def thread_excepthook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is not SystemExit:
            log.critical("uncaught exception in thread %s", args.thread.name if args.thread else "?",
                         exc_info=(args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback))
    threading.excepthook = thread_excepthook

    def unraisablehook(args: Any) -> None:
        # only the type of the object: its repr may contain the user's text
        log.error("%s in %s", args.err_msg or "exception ignored", type(args.object).__name__,
                  exc_info=(args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback))
    sys.unraisablehook = unraisablehook


def enable_file_logging(verbose: bool = False) -> None:
    """Attach the rotating log file handler once this process owns the single-instance lock."""
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    fh = _make_file_handler()
    if fh is not None:
        root.addHandler(fh)
    quiet_network_loggers(verbose)


def enable_crash_log() -> TextIO | None:
    """Write the Python stack to ``logs/crash.log`` on a native crash (Qt, COM, the OCR library), and
    move what the previous run left there into the normal log. Primary process only, like the log.

    Windows also reports native exceptions that COM handles by itself, so an entry is not always a
    crash. For the same reason only the current thread is dumped: the others keep running then."""
    path = config_dir() / "logs" / "crash.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            left = path.read_text("utf-8", "replace").strip()
            if left:
                log.warning("native exceptions in the previous run (it crashed if it ended there):\n%s",
                            left[-CRASH_LOG_TAIL:])
        file = path.open("w", encoding="utf-8")
        faulthandler.enable(file, all_threads=False)
        return file         # must stay open: faulthandler keeps the descriptor
    except (OSError, RuntimeError):
        log.warning("cannot write %s", path, exc_info=True)
        return None


#: HTTP libraries log every request line at INFO, including the full URL. For GET-based
#: services that URL contains the text being translated, which must not be persisted.
NETWORK_LOGGERS = ("httpx", "httpcore")


def quiet_network_loggers(verbose: bool = False) -> None:
    """Keep request URLs (= the user's text) out of the log file unless --verbose is given."""
    for name in NETWORK_LOGGERS:
        logging.getLogger(name).setLevel(logging.INFO if verbose else logging.WARNING)
