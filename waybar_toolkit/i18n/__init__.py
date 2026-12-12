"""Interface translations.

English is the source language: every user-visible string is written in
English and wrapped in ``_()`` where it is shown. Translations live in
plain Python dicts (``waybar_toolkit/i18n/<lang>/``), so nothing has to be
compiled at build time.

Strings defined at import time (tables of labels, page titles) are marked
with ``N_()``, which returns them unchanged; they are translated with
``_()`` when displayed. ``tests/test_i18n.py`` checks that every string
passed to ``_()`` or ``N_()`` has a translation in every catalog.

The language is chosen in Settings (``auto`` follows the system locale).
"""

from __future__ import annotations

import os
from collections.abc import Mapping

AUTO = "auto"
# code -> name shown in the language picker (each in its own language)
LANGUAGES: dict[str, str] = {"en": "English", "es": "Español"}
DEFAULT_LANGUAGE = "en"

_current = DEFAULT_LANGUAGE
_catalogs: dict[str, Mapping[str, str]] = {}


def _catalog(lang: str) -> Mapping[str, str]:
    if lang not in _catalogs:
        if lang == "es":
            from waybar_toolkit.i18n.es import CATALOG

            _catalogs[lang] = CATALOG
        else:
            _catalogs[lang] = {}
    return _catalogs[lang]


def system_language(environ: Mapping[str, str] | None = None) -> str:
    """Supported language from LANGUAGE / LC_ALL / LC_MESSAGES / LANG."""
    env = os.environ if environ is None else environ
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = env.get(var, "")
        for part in value.split(":"):  # LANGUAGE may list several
            code = part.split("_")[0].split(".")[0].lower()
            if code in LANGUAGES:
                return code
            if code and code not in ("c", "posix"):
                break
        if value:
            break
    return DEFAULT_LANGUAGE


def resolve(preference: str | None, environ: Mapping[str, str] | None = None) -> str:
    if preference in LANGUAGES:
        return preference  # type: ignore[return-value]
    return system_language(environ)


def set_language(preference: str | None) -> str:
    """Use ``preference`` (a code from LANGUAGES or ``auto``); returns the code."""
    global _current
    _current = resolve(preference)
    return _current


def get_language() -> str:
    return _current


def _(msgid: str) -> str:
    """Translate ``msgid`` into the current language (English fallback)."""
    return _catalog(_current).get(msgid, msgid)


def N_(msgid: str) -> str:
    """Mark a string for translation without translating it yet."""
    return msgid
