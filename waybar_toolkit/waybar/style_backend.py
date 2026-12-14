"""Waybar's style.css: read, save with backup, add a rule for a module."""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from waybar_toolkit.utils.files import atomic_write
from waybar_toolkit.waybar.catalog import css_selector


def style_path(config_path: Path) -> Path:
    """style.css next to the config (Waybar's default lookup)."""
    return config_path.parent / "style.css"


def read_style(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _backup_dir(path: Path) -> Path:
    return path.parent / "backups"


def save_style(path: Path, text: str) -> Path | None:
    """Back up the current file (if any) and write ``text``; returns the backup."""
    backup = None
    if path.exists():
        folder = _backup_dir(path)
        folder.mkdir(exist_ok=True)
        backup = folder / f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S_%f}{path.suffix}"
        shutil.copy2(path, backup)
    atomic_write(path, text.encode("utf-8"))
    return backup


def list_backups(path: Path) -> list[Path]:
    folder = _backup_dir(path)
    if not folder.exists():
        return []
    return sorted(folder.glob(f"{path.stem}_*{path.suffix}"), reverse=True)


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def has_rule(css: str, selector: str) -> bool:
    """Whether a rule targets ``selector`` (alone or in a selector list)."""
    pattern = re.compile(re.escape(selector) + r"(?![\w-])")
    for match in re.finditer(r"([^{}]+)\{", _strip_comments(css)):
        if pattern.search(match.group(1)):
            return True
    return False


def rule_snippet(module: str) -> str:
    selector = css_selector(module)
    return f"\n/* {module} */\n{selector} {{\n    padding: 0 8px;\n}}\n"


def add_rule(css: str, module: str) -> tuple[str, int]:
    """``css`` with an empty-ish rule for ``module`` appended.

    Returns the new text and the offset of the rule's body (for the
    cursor). If a rule already exists, the text is unchanged and the offset
    points to the first rule for that selector.
    """
    selector = css_selector(module)
    if has_rule(css, selector):
        index = css.find(selector)
        return css, max(index, 0)
    body = css.rstrip("\n")
    snippet = rule_snippet(module)
    new = (body + "\n" if body else "") + snippet
    return new, new.rfind("padding")


def add_missing_rules(css: str, modules: list[str]) -> tuple[str, list[str]]:
    """Append a padding rule for each module that no rule targets yet.

    Waybar gives a module no spacing of its own, so a module added without
    CSS sits against its neighbours. Returns the new text and the modules
    that got a rule.
    """
    added = []
    for module in modules:
        if not has_rule(css, css_selector(module)):
            css, _offset = add_rule(css, module)
            added.append(module)
    return css, added


def reload_waybar() -> bool:
    """Ask Waybar to reload config and style (SIGUSR2); False if not running."""
    try:
        result = subprocess.run(["pkill", "-SIGUSR2", "-x", "waybar"], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0
