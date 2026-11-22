"""Launch at login via the HKCU Run registry key."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Easydict"


def launch_command() -> str:
    if getattr(sys, "frozen", False):  # PyInstaller build
        return f'"{sys.executable}" --background'
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-10] + "pythonw.exe"
    # Running from a source checkout: at login the working directory is not the
    # repository, so ``-m easydict_win`` would fail unless the package is installed.
    runner = Path(__file__).resolve().parents[2] / "scripts" / "run_easydict.py"
    if runner.is_file():
        return f'"{exe}" "{runner}" --background'
    return f'"{exe}" -m easydict_win --background'


def is_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
            return True
    except OSError:
        return False


def current_command() -> str | None:
    """The registered launch command, or None when launch-at-login is off."""
    if sys.platform != "win32":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, VALUE_NAME)[0])
    except OSError:
        return None


def sync(enabled: bool) -> None:
    """Make the registry match the setting. Also rewrites a stale command, e.g. after
    the portable folder was moved (the old path would silently stop auto-starting)."""
    if sys.platform != "win32":
        return
    current = current_command()
    if enabled and current != launch_command():
        set_enabled(True)
    elif not enabled and current is not None:
        set_enabled(False)


def set_enabled(enabled: bool) -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        # CreateKeyEx: a fresh user profile may not have the Run key yet (OpenKey then fails
        # and launch-at-login silently did nothing; caught by the Windows e2e run)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        log.exception("failed to update autostart")
        return False
