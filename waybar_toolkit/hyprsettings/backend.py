"""Live Hyprland look & feel settings (Lua config, Hyprland 0.55+).

Values are read with ``hyprctl getoption <a:b> -j`` and applied live with
``hyprctl eval 'hl.config({...})'``. Saved overrides go to their own file,
``waybar_toolkit_settings.lua`` next to ``hyprland.lua``, which is loaded
by one line at the *end* of ``hyprland.lua`` so it wins over the user's
own ``hl.config`` calls. ``pcall`` keeps Hyprland starting if the file is
missing or broken. ``hyprctl reload`` drops unsaved live changes.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from waybar_toolkit.i18n import N_
from waybar_toolkit.monitors.persist import hypr_config_dir
from waybar_toolkit.utils.files import atomic_write

Value = int | float | bool


@dataclass(frozen=True)
class Setting:
    path: tuple[str, ...]
    label: str  # marked with N_(); translate with _() when shown
    section: str  # English, used for grouping; translate when shown
    kind: type  # int, float or bool
    minimum: float = 0
    maximum: float = 1
    step: float = 1
    hint: str = ""

    @property
    def key(self) -> str:
        return ".".join(self.path)

    @property
    def option(self) -> str:
        return ":".join(self.path)

    def clamp(self, value: Value) -> Value:
        if self.kind is bool:
            return bool(value)
        v = float(min(self.maximum, max(self.minimum, float(value))))
        return int(round(v)) if self.kind is int else round(v, 3)


SETTINGS: tuple[Setting, ...] = (
    Setting(("general", "gaps_in"), N_("Gaps between windows"), N_("Layout"), int, 0, 40),
    Setting(("general", "gaps_out"), N_("Gaps to screen edges"), N_("Layout"), int, 0, 60),
    Setting(("general", "border_size"), N_("Border width"), N_("Layout"), int, 0, 10),
    Setting(("decoration", "rounding"), N_("Corner radius"), N_("Windows"), int, 0, 30),
    Setting(("decoration", "active_opacity"), N_("Active window opacity"), N_("Windows"), float, 0.3, 1, 0.01),
    Setting(("decoration", "inactive_opacity"), N_("Inactive window opacity"), N_("Windows"), float, 0.3, 1, 0.01),
    Setting(("decoration", "dim_inactive"), N_("Dim inactive windows"), N_("Windows"), bool),
    Setting(("decoration", "dim_strength"), N_("Dim strength"), N_("Windows"), float, 0, 0.5, 0.01),
    Setting(("decoration", "shadow", "enabled"), N_("Shadows"), N_("Shadows"), bool),
    Setting(("decoration", "shadow", "range"), N_("Shadow size"), N_("Shadows"), int, 0, 100),
    Setting(("decoration", "shadow", "render_power"), N_("Shadow falloff"), N_("Shadows"), int, 1, 4,
            hint=N_("Higher is sharper")),
    Setting(("decoration", "blur", "enabled"), N_("Blur"), N_("Blur"), bool,
            hint=N_("Behind transparent windows, bars and menus")),
    Setting(("decoration", "blur", "size"), N_("Blur radius"), N_("Blur"), int, 1, 20),
    Setting(("decoration", "blur", "passes"), N_("Blur passes"), N_("Blur"), int, 1, 6,
            hint=N_("More passes look smoother but cost GPU")),
    Setting(("animations", "enabled"), N_("Animations"), N_("Animations"), bool),
)

SETTINGS_BY_KEY = {s.key: s for s in SETTINGS}
SECTIONS = tuple(dict.fromkeys(s.section for s in SETTINGS))


# ----------------------------------------------------------------------
# Reading
# ----------------------------------------------------------------------


def parse_option(setting: Setting, data: Mapping) -> Value | None:
    """Value from ``hyprctl getoption -j`` output, typed for ``setting``."""
    if "bool" in data:
        raw: object = data["bool"]
    elif "int" in data:
        raw = data["int"]
    elif "float" in data:
        raw = data["float"]
    elif "css" in data:  # gaps: "top right bottom left"
        nums = re.findall(r"-?\d+", str(data["css"]))
        if not nums:
            return None
        raw = int(nums[0])
    else:
        return None
    try:
        if setting.kind is bool:
            return bool(raw)
        return setting.clamp(float(raw))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


class HyprSettingsError(RuntimeError):
    pass


def _hyprctl(*args: str) -> str:
    try:
        proc = subprocess.run(
            ["hyprctl", *args], capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HyprSettingsError(f"hyprctl failed: {exc}") from exc
    out = (proc.stdout or "").strip()
    if proc.returncode != 0 or out.lower().startswith("error"):
        raise HyprSettingsError(out or proc.stderr.strip() or f"exit {proc.returncode}")
    return out


def read_current() -> dict[str, Value]:
    values: dict[str, Value] = {}
    for setting in SETTINGS:
        try:
            data = json.loads(_hyprctl("getoption", setting.option, "-j"))
        except (HyprSettingsError, ValueError):
            continue
        value = parse_option(setting, data)
        if value is not None:
            values[setting.key] = value
    return values


# ----------------------------------------------------------------------
# Lua rendering and live apply
# ----------------------------------------------------------------------


def _lua_value(value: Value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        return text if "." in text else text + ".0"
    return str(int(value))


def lua_table(values: Mapping[str, Value]) -> str:
    """``{"general.gaps_in": 6}`` → ``{ general = { gaps_in = 6 } }``."""
    tree: dict = {}
    for key, value in values.items():
        setting = SETTINGS_BY_KEY[key]  # only known keys, never free text
        node = tree
        for part in setting.path[:-1]:
            node = node.setdefault(part, {})
        node[setting.path[-1]] = setting.clamp(value)

    def render(node: dict) -> str:
        items = [
            f"{k} = {render(v) if isinstance(v, dict) else _lua_value(v)}"
            for k, v in node.items()
        ]
        return "{ " + ", ".join(items) + " }" if items else "{}"

    return render(tree)


def apply_live(values: Mapping[str, Value]) -> None:
    if values:
        _hyprctl("eval", f"hl.config({lua_table(values)})")


def reload_config() -> None:
    _hyprctl("reload")


# ----------------------------------------------------------------------
# Saving
# ----------------------------------------------------------------------

MODULE_NAME = "waybar_toolkit_settings"
INCLUDE_LINE = f'pcall(require, "{MODULE_NAME}")'
_INCLUDE_COMMENT = "-- Look & feel saved by Waybar Toolkit (Hyprland Settings); keep it last"
_DATA_PREFIX = "-- waybar-toolkit-data: "


def render_settings_lua(overrides: Mapping[str, Value]) -> str:
    known = {k: v for k, v in overrides.items() if k in SETTINGS_BY_KEY}
    lines = [
        "-- Generated by Waybar Toolkit (Hyprland Settings). Changes made here",
        "-- are overwritten the next time you press Save in that page.",
        _DATA_PREFIX + json.dumps(known, sort_keys=True),
    ]
    if known:
        lines.append(f"hl.config({lua_table(dict(sorted(known.items())))})")
    return "\n".join(lines) + "\n"


def parse_saved(text: str) -> dict[str, Value]:
    for line in text.splitlines():
        if line.startswith(_DATA_PREFIX):
            try:
                data = json.loads(line[len(_DATA_PREFIX):])
            except ValueError:
                return {}
            return {
                k: SETTINGS_BY_KEY[k].clamp(v)
                for k, v in data.items()
                if k in SETTINGS_BY_KEY and isinstance(v, (int, float, bool))
            }
    return {}


def settings_file(config_dir: Path | None = None) -> Path:
    return (config_dir or hypr_config_dir()) / f"{MODULE_NAME}.lua"


def load_saved(config_dir: Path | None = None) -> dict[str, Value]:
    try:
        return parse_saved(settings_file(config_dir).read_text(encoding="utf-8"))
    except OSError:
        return {}


def add_include_at_end(config_text: str) -> str | None:
    """``config_text`` with the include appended, or None if already there."""
    if MODULE_NAME in config_text:
        return None
    body = config_text.rstrip("\n")
    sep = "\n\n" if body else ""
    return f"{body}{sep}{_INCLUDE_COMMENT}\n{INCLUDE_LINE}\n"


@dataclass
class SaveResult:
    file: Path
    include_added: bool
    backup: Path | None


def save_overrides(
    overrides: Mapping[str, Value], config_dir: Path | None = None
) -> SaveResult:
    config_dir = config_dir or hypr_config_dir()
    main_config = config_dir / "hyprland.lua"
    if not main_config.exists():
        raise FileNotFoundError(f"{main_config} not found")

    target = settings_file(config_dir)
    atomic_write(target, render_settings_lua(overrides).encode("utf-8"))

    updated = add_include_at_end(main_config.read_text(encoding="utf-8"))
    backup: Path | None = None
    if updated is not None:
        real = main_config.resolve()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = real.with_name(f"{real.name}.bak-{ts}")
        shutil.copy2(real, backup)
        atomic_write(main_config, updated.encode("utf-8"))
    return SaveResult(target, updated is not None, backup)


def changed_values(
    current: Mapping[str, Value], baseline: Mapping[str, Value]
) -> dict[str, Value]:
    """Settings whose value differs from ``baseline`` (floats with tolerance)."""
    diff = {}
    for key, value in current.items():
        base = baseline.get(key)
        if base is None:
            diff[key] = value
        elif isinstance(value, float) or isinstance(base, float):
            if abs(float(value) - float(base)) > 1e-6:
                diff[key] = value
        elif value != base:
            diff[key] = value
    return diff
