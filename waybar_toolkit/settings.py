"""App preferences stored in ``~/.config/waybar-toolkit/settings.json``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from waybar_toolkit.utils.files import atomic_write

SETTINGS_FILE = Path.home() / ".config" / "waybar-toolkit" / "settings.json"
DEFAULTS: dict[str, Any] = {"language": "auto"}


def load_settings(path: Path = SETTINGS_FILE) -> dict[str, Any]:
    settings = dict(DEFAULTS)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(data, dict):
        settings.update({k: v for k, v in data.items() if k in DEFAULTS})
    return settings


def save_setting(key: str, value: Any, path: Path = SETTINGS_FILE) -> None:
    if key not in DEFAULTS:
        raise KeyError(key)
    settings = load_settings(path)
    settings[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, (json.dumps(settings, indent=2) + "\n").encode("utf-8"))
