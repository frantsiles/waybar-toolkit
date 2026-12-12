"""Waybar config backend — minimal, safe read/write for module management.

Only modifies modules-left/center/right. All other keys are preserved
as-is. JSONC comments are stripped on write (unavoidable with JSON).
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from waybar_toolkit.i18n import _
from waybar_toolkit.utils.files import atomic_write

WAYBAR_SEARCH_PATHS: list[Path] = [
    Path.home() / ".config/waybar/config",
    Path.home() / ".config/waybar/config.jsonc",
    Path.home() / ".config/waybar/config.json",
]

ALIGN_KEYS = ("modules-left", "modules-center", "modules-right")


def find_config() -> Path | None:
    for p in WAYBAR_SEARCH_PATHS:
        if p.exists():
            return p
    return None


def _strip_jsonc(text: str) -> str:
    """Strip JSONC comments and trailing commas outside string literals.

    String contents are copied verbatim, so ``"a, ]"`` or ``"http://x"``
    inside a value are never altered.
    """
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == '"':
            # Consume the whole string literal verbatim
            out.append(c)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                if c == '\\':
                    i += 1
                    if i < n:
                        out.append(text[i])
                elif c == '"':
                    break
                i += 1
        elif c == '/' and i + 1 < n:
            if text[i + 1] == '/':
                # Line comment — skip to end of line
                while i < n and text[i] != '\n':
                    i += 1
                continue
            elif text[i + 1] == '*':
                # Block comment — skip to */
                i += 2
                while i < n - 1 and not (text[i] == '*' and text[i + 1] == '/'):
                    i += 1
                i += 2
                continue
            else:
                out.append(c)
        elif c in '}]':
            # Drop a trailing comma before the closing bracket. Strings are
            # copied whole (ending in '"') and comments are already gone,
            # so a ',' as the last non-blank output char is structural.
            j = len(out) - 1
            while j >= 0 and out[j].isspace():
                j -= 1
            if j >= 0 and out[j] == ',':
                del out[j]
            out.append(c)
        else:
            out.append(c)
        i += 1
    return ''.join(out)


def _parse_jsonc(text: str) -> Any:
    return json.loads(_strip_jsonc(text), strict=False)


class WaybarConfigError(Exception):
    pass


class WaybarConfig:
    """Read, modify module lists, and atomically write a Waybar config."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._bars: list[dict[str, Any]] = []
        self._is_multi = False
        self._active = 0
        self.load()

    # ------------------------------------------------------------------
    # Load / bar selection
    # ------------------------------------------------------------------

    def load(self) -> None:
        try:
            raw = self._path.read_text(encoding="utf-8")
            parsed = _parse_jsonc(raw)
        except OSError as e:
            raise WaybarConfigError(_("Cannot read config: {error}").format(error=e)) from e
        except json.JSONDecodeError as e:
            raise WaybarConfigError(_("Invalid JSON: {error}").format(error=e)) from e

        if isinstance(parsed, list):
            self._is_multi = True
            self._bars = parsed
        else:
            self._is_multi = False
            self._bars = [parsed]
        self._active = min(self._active, len(self._bars) - 1)

    def select_bar(self, index: int) -> None:
        if 0 <= index < len(self._bars):
            self._active = index

    @property
    def bar_count(self) -> int:
        return len(self._bars)

    @property
    def bar_names(self) -> list[str]:
        return [
            b.get("name", _("Bar {number}").format(number=i + 1))
            for i, b in enumerate(self._bars)
        ]

    @property
    def path(self) -> Path:
        return self._path

    @property
    def _bar(self) -> dict[str, Any]:
        return self._bars[self._active]

    # ------------------------------------------------------------------
    # Module list operations
    # ------------------------------------------------------------------

    def get_modules(self, align: str) -> list[str]:
        val = self._bar.get(align, [])
        if isinstance(val, str):
            return [val]
        return [str(m) for m in val]

    def set_modules(self, align: str, modules: list[str]) -> None:
        self._bar[align] = list(modules)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def backup(self) -> Path:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup_dir = self._path.parent / "backups"
        backup_dir.mkdir(exist_ok=True)
        suffix = self._path.suffix or ".jsonc"
        dest = backup_dir / f"{self._path.stem}_{ts}{suffix}"
        shutil.copy2(self._path, dest)
        return dest

    def save(self) -> Path:
        """Backup then atomically write. Returns the backup path."""
        backup_path = self.backup()
        root = self._bars if self._is_multi else self._bars[0]
        text = json.dumps(root, ensure_ascii=False, indent=4) + "\n"
        atomic_write(self._path, text.encode("utf-8"))
        return backup_path

    def list_backups(self) -> list[Path]:
        backup_dir = self._path.parent / "backups"
        if not backup_dir.exists():
            return []
        return sorted(
            backup_dir.glob(f"{self._path.stem}_*"),
            reverse=True,
        )

    def restore_backup(self, backup: Path) -> None:
        atomic_write(self._path, backup.read_bytes())
        self.load()
