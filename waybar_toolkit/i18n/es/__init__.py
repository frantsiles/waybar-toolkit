"""Spanish catalog: every module in this package defines ``ES`` (msgid -> text)."""

from __future__ import annotations

import importlib
import pkgutil


def _load() -> dict[str, str]:
    catalog: dict[str, str] = {}
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda i: i.name):
        module = importlib.import_module(f"{__name__}.{info.name}")
        catalog.update(getattr(module, "ES", {}))
    return catalog


CATALOG: dict[str, str] = _load()
