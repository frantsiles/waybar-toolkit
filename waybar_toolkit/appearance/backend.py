"""Read and apply the desktop's GTK appearance (no GTK import).

Where each setting lives, and what :func:`apply` writes:

- ``gsettings`` (org.gnome.desktop.interface): read live by GTK 4 /
  libadwaita apps and, through xdg-desktop-portal-gtk, by running apps;
- ``~/.config/gtk-3.0/settings.ini`` and ``gtk-4.0/settings.ini``: read by
  apps at start-up (only the keys we manage are changed, the rest kept);
- ``~/.icons/default/index.theme``: the cursor for X11/XWayland apps;
- Hyprland: ``hyprctl setcursor`` now, and the cursor in ``hyprland.lua``
  (``hl.env("XCURSOR_THEME", …)`` & co. and an autostart ``hyprctl
  setcursor``) so it survives a restart — edited in place after a backup,
  or added via ``waybar_toolkit_appearance.lua`` if the config has none.
"""

from __future__ import annotations

import configparser
import os
import re
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, fields, replace
from datetime import datetime
from pathlib import Path

from waybar_toolkit.monitors.persist import hypr_config_dir
from waybar_toolkit.utils.files import atomic_write
from waybar_toolkit.utils.hypr_include import ensure_include

SCHEMA = "org.gnome.desktop.interface"
DARK, LIGHT, DEFAULT = "prefer-dark", "prefer-light", "default"
COLOR_SCHEMES = (DARK, LIGHT, DEFAULT)


@dataclass(frozen=True)
class Appearance:
    gtk_theme: str = "Adwaita"
    icon_theme: str = "Adwaita"
    cursor_theme: str = "Adwaita"
    cursor_size: int = 24
    font: str = "Cantarell 11"
    monospace_font: str = "Monospace 11"
    color_scheme: str = DEFAULT


# Appearance field -> gsettings key
_GSETTINGS = {
    "gtk_theme": "gtk-theme",
    "icon_theme": "icon-theme",
    "cursor_theme": "cursor-theme",
    "cursor_size": "cursor-size",
    "font": "font-name",
    "monospace_font": "monospace-font-name",
    "color_scheme": "color-scheme",
}


def _home() -> Path:
    return Path.home()


def theme_dirs(kind: str, home: Path | None = None) -> list[Path]:
    """Search path for ``kind`` = "themes" or "icons" (user dirs first)."""
    home = home or _home()
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    data_dirs = [Path(d) for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    legacy = home / (".themes" if kind == "themes" else ".icons")
    return [legacy, data_home / kind, *[d / kind for d in data_dirs]]


def _dirs(paths: Iterable[Path]) -> list[Path]:
    out = []
    for base in paths:
        try:
            out += sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
        except OSError:
            continue
    return out


def _unique(names: Iterable[str]) -> list[str]:
    return sorted(dict.fromkeys(names), key=str.lower)


def list_gtk_themes(paths: Iterable[Path] | None = None) -> list[str]:
    paths = theme_dirs("themes") if paths is None else paths
    return _unique(p.name for p in _dirs(paths) if (p / "gtk-3.0").is_dir() and p.name != "Default")


def _index(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(path / "index.theme", encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        pass
    return parser


def list_icon_themes(paths: Iterable[Path] | None = None) -> list[str]:
    """Themes with actual icons (``Directories=`` in index.theme)."""
    paths = theme_dirs("icons") if paths is None else paths
    names = []
    for p in _dirs(paths):
        idx = _index(p)
        if idx.has_option("Icon Theme", "Directories") and idx.get("Icon Theme", "Directories").strip() \
                and p.name not in ("default", "hicolor", "locolor"):
            names.append(p.name)
    return _unique(names)


def list_cursor_themes(paths: Iterable[Path] | None = None) -> list[str]:
    paths = theme_dirs("icons") if paths is None else paths
    return _unique(p.name for p in _dirs(paths) if (p / "cursors").is_dir() and p.name != "default")


# ----------------------------------------------------------------------
# Reading
# ----------------------------------------------------------------------


def _gsettings_get(key: str) -> str | None:
    try:
        out = subprocess.run(["gsettings", "get", SCHEMA, key], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    value = out.stdout.strip()
    if value.startswith("uint32 "):
        value = value[len("uint32 "):]
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == "'" else value


def read_current() -> Appearance:
    values: dict[str, object] = {}
    for field, key in _GSETTINGS.items():
        raw = _gsettings_get(key)
        if raw is None:
            continue
        if field == "cursor_size":
            try:
                values[field] = int(raw)
            except ValueError:
                continue
        else:
            values[field] = raw
    return replace(Appearance(), **values)


# ----------------------------------------------------------------------
# settings.ini
# ----------------------------------------------------------------------


def settings_ini_values(app: Appearance, gtk4: bool) -> dict[str, str]:
    values = {
        "gtk-icon-theme-name": app.icon_theme,
        "gtk-cursor-theme-name": app.cursor_theme,
        "gtk-cursor-theme-size": str(app.cursor_size),
        "gtk-font-name": app.font,
        "gtk-application-prefer-dark-theme": "1" if app.color_scheme == DARK else "0",
    }
    if not gtk4:  # GTK 4 / libadwaita ignore (or misbehave with) a theme name
        values["gtk-theme-name"] = app.gtk_theme
    return values


def update_settings_ini(text: str, values: dict[str, str]) -> str:
    """Set ``values`` in the [Settings] section, keeping other lines."""
    return update_settings_section(text, "Settings", values)


def update_settings_section(text: str, section: str, values: dict[str, str]) -> str:
    """Set ``values`` in ``[section]`` of an INI-style text, keeping other lines."""
    lines = text.splitlines()
    header = f"[{section}]"
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == header)
    except StopIteration:
        lines = ([*lines, ""] if lines and lines[-1].strip() else lines) + [header]
        start = len(lines) - 1
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    pending = dict(values)
    for i in range(start + 1, end):
        key = lines[i].split("=", 1)[0].strip()
        if "=" in lines[i] and key in pending:
            lines[i] = f"{key}={pending.pop(key)}"
    insert_at = end
    while insert_at > start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines[insert_at:insert_at] = [f"{k}={v}" for k, v in pending.items()]
    return "\n".join(lines) + "\n"


def update_cursor_index(text: str, theme: str) -> str:
    """index.theme of the "default" cursor, inheriting ``theme``."""
    return update_settings_section(text, "Icon Theme", {"Inherits": theme})


# ----------------------------------------------------------------------
# Hyprland cursor
# ----------------------------------------------------------------------

_ENV_RE = re.compile(r'(hl\.env\(\s*"(?P<var>(?:X|HYPR)CURSOR_(?:THEME|SIZE))"\s*,\s*)"[^"]*"')
_SETCURSOR_RE = re.compile(r"(hyprctl\s+setcursor\s+)(\S+)\s+(\d+)")

MODULE_NAME = "waybar_toolkit_appearance"
COMMENT = "Cursor saved by Waybar Toolkit (Appearance)"


def update_hypr_cursor(text: str, theme: str, size: int) -> tuple[str, int]:
    """Replace the cursor theme/size in hl.env calls and setcursor commands.

    Returns the new text and how many places were changed.
    """
    count = 0

    def _env(m: re.Match) -> str:
        nonlocal count
        count += 1
        value = theme if m["var"].endswith("THEME") else str(size)
        return f'{m.group(1)}"{value}"'

    def _cmd(m: re.Match) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}{theme} {size}"

    text = _ENV_RE.sub(_env, text)
    text = _SETCURSOR_RE.sub(_cmd, text)
    return text, count


def render_cursor_lua(theme: str, size: int) -> str:
    q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
    return (
        "-- Generated by Waybar Toolkit (Appearance). Overwritten when you apply again.\n"
        f'hl.env("XCURSOR_THEME", {q(theme)})\n'
        f'hl.env("XCURSOR_SIZE", "{size}")\n'
        f'hl.env("HYPRCURSOR_THEME", {q(theme)})\n'
        f'hl.env("HYPRCURSOR_SIZE", "{size}")\n'
        'hl.on("hyprland.start", function()\n'
        f"    hl.exec_cmd({q(f'hyprctl setcursor {theme} {size}')})\n"
        "end)\n"
    )


# ----------------------------------------------------------------------
# Applying
# ----------------------------------------------------------------------


@dataclass
class ApplyResult:
    changed: list[str]  # human-readable list of files touched
    errors: list[str]
    backup: Path | None = None


def gvariant(value: object) -> str:
    """``value`` as GVariant text (strings quoted), for ``gsettings set``."""
    if isinstance(value, str):
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return str(value)


def _gsettings_set(key: str, value: object) -> str | None:
    arg = gvariant(value)
    try:
        out = subprocess.run(["gsettings", "set", SCHEMA, key, arg], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return None if out.returncode == 0 else (out.stderr.strip() or f"gsettings exit {out.returncode}")


def _write_if_changed(path: Path, text: str) -> bool:
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, text.encode("utf-8"))
    return True


def _backup(path: Path) -> Path:
    real = path.resolve()
    backup = real.with_name(f"{real.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
    shutil.copy2(real, backup)
    return backup


def apply(
    new: Appearance,
    old: Appearance,
    home: Path | None = None,
    hypr_dir: Path | None = None,
    live: bool = True,
) -> ApplyResult:
    """Write ``new`` everywhere it is needed; only what differs from ``old``
    is sent to gsettings, the files are rewritten only if they change."""
    home = home or _home()
    result = ApplyResult([], [])

    if live:
        for f in fields(Appearance):
            if getattr(new, f.name) != getattr(old, f.name):
                error = _gsettings_set(_GSETTINGS[f.name], getattr(new, f.name))
                if error:
                    result.errors.append(f"gsettings {_GSETTINGS[f.name]}: {error}")
        if (new.cursor_theme, new.cursor_size) != (old.cursor_theme, old.cursor_size):
            try:
                subprocess.run(["hyprctl", "setcursor", new.cursor_theme, str(new.cursor_size)],
                               capture_output=True, timeout=5)
            except (OSError, subprocess.TimeoutExpired) as exc:
                result.errors.append(f"hyprctl setcursor: {exc}")

    for gtk4, folder in ((False, "gtk-3.0"), (True, "gtk-4.0")):
        ini = home / ".config" / folder / "settings.ini"
        try:
            current = ini.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = ""
        except OSError as exc:
            result.errors.append(f"{ini}: {exc}")
            continue
        if _write_if_changed(ini, update_settings_ini(current, settings_ini_values(new, gtk4))):
            result.changed.append(f"~/.config/{folder}/settings.ini")

    index = home / ".icons" / "default" / "index.theme"
    try:
        index_text = index.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        index_text = ""
    if _write_if_changed(index, update_cursor_index(index_text, new.cursor_theme)):
        result.changed.append("~/.icons/default/index.theme")

    if (new.cursor_theme, new.cursor_size) != (old.cursor_theme, old.cursor_size):
        hypr_dir = hypr_dir or hypr_config_dir()
        main = hypr_dir / "hyprland.lua"
        if main.exists():
            try:
                text = main.read_text(encoding="utf-8")
                updated, count = update_hypr_cursor(text, new.cursor_theme, new.cursor_size)
                if count and updated != text:
                    result.backup = _backup(main)
                    atomic_write(main, updated.encode("utf-8"))
                    result.changed.append("~/.config/hypr/hyprland.lua")
                elif not count:
                    _write_if_changed(hypr_dir / f"{MODULE_NAME}.lua",
                                      render_cursor_lua(new.cursor_theme, new.cursor_size))
                    result.backup = ensure_include(hypr_dir, MODULE_NAME, COMMENT)
                    result.changed.append(f"~/.config/hypr/{MODULE_NAME}.lua")
            except OSError as exc:
                result.errors.append(f"{main}: {exc}")
    return result
