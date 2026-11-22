"""UI language. Source strings are Chinese; ``tr()`` looks them up in the English table.

* ``tr("中文")`` where a string is shown (or an error is raised), evaluated at run time.
* ``N_("中文")`` marks a string that is defined at import time (class attributes, tables)
  and translated later with ``tr(value)`` where it is displayed.
* Strings with values: ``tr("共 {n} 条").format(n=n)`` -- never an f-string, the key
  must be the literal template.

``tests/test_i18n.py`` checks that every marked string has a translation and that no
Chinese UI text is left unmarked. The language is chosen once at startup
(``Settings.ui_language``); windows that are already built are not re-translated.
"""

from __future__ import annotations

# Imported here, not lazily in tr(): services call tr() on worker threads, and a module's
# first import must never happen there (see CLAUDE.md).
from .locale_en import EN

LANGUAGES = ("zh", "en")
_language = "zh"


def resolve(setting: str, system_locale: str = "") -> str:
    """``setting``: "system" | "zh" | "en"; ``system_locale``: e.g. "zh_CN", "en_US"."""
    if setting in LANGUAGES:
        return setting
    return "zh" if system_locale.lower().startswith("zh") else "en"


def set_language(code: str) -> None:
    global _language
    _language = code if code in LANGUAGES else "zh"


def language() -> str:
    return _language


def tr(text: str) -> str:
    if _language == "zh" or not text:
        return text
    return EN.get(text, text)


def N_(text: str) -> str:  # noqa: N802 - gettext convention
    return text
