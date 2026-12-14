"""Ready-made Waybar modules to add with one click (no GTK).

Each :class:`Template` carries a sensible default configuration. Adding a
template puts the module in a column and, unless the bar already defines
that module, adds its settings block too — an existing block is never
overwritten.
"""

from __future__ import annotations

import glob
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from waybar_toolkit.i18n import N_

CAT_SYSTEM = N_("System")
CAT_HARDWARE = N_("Hardware")
CAT_CONNECTIVITY = N_("Connectivity")
CAT_DESKTOP = N_("Desktop")
CAT_MEDIA = N_("Media & time")
CATEGORIES = (CAT_DESKTOP, CAT_SYSTEM, CAT_HARDWARE, CAT_CONNECTIVITY, CAT_MEDIA)


def _has_battery() -> bool:
    return bool(glob.glob("/sys/class/power_supply/BAT*"))


def _has_backlight() -> bool:
    return bool(glob.glob("/sys/class/backlight/*"))


def _which(name: str) -> Callable[[], bool]:
    return lambda: shutil.which(name) is not None


@dataclass(frozen=True)
class Template:
    module: str  # Waybar module name, e.g. "battery" or "hyprland/workspaces"
    title: str  # N_()-marked
    description: str  # N_()-marked
    category: str
    settings: dict[str, Any] = field(default_factory=dict)
    default_column: str = "modules-right"
    requirement: str = ""  # N_()-marked hint shown when not available
    check: Callable[[], bool] | None = None

    def available(self) -> bool:
        return self.check is None or bool(self.check())


TEMPLATES: tuple[Template, ...] = (
    # Desktop
    Template(
        "hyprland/workspaces", N_("Workspaces"), N_("Hyprland workspaces; click to switch"),
        CAT_DESKTOP, {"format": "{id}", "on-click": "activate", "sort-by-number": True},
        "modules-left",
    ),
    Template(
        "hyprland/window", N_("Window title"), N_("Title of the focused window"),
        CAT_DESKTOP, {"format": "{}", "max-length": 50, "separate-outputs": True}, "modules-left",
    ),
    Template(
        "hyprland/language", N_("Keyboard layout"), N_("Current keyboard layout"),
        CAT_DESKTOP, {"format": "⌨ {short}"},
    ),
    Template(
        "hyprland/submap", N_("Submap"), N_("Shows the active Hyprland submap (resize mode…)"),
        CAT_DESKTOP, {"format": "✌ {}", "tooltip": False}, "modules-left",
    ),
    Template("tray", N_("System tray"), N_("Icons of background apps"), CAT_DESKTOP, {"spacing": 8}),
    Template(
        "idle_inhibitor", N_("Keep awake"), N_("Toggle to stop the screen from locking/sleeping"),
        CAT_DESKTOP, {"format": "{icon}", "format-icons": {"activated": "󰅶", "deactivated": "󰾪"}},
    ),
    Template(
        "custom/idle", N_("Pause idle"),
        N_("Coffee-cup button: click pauses dimming, locking and suspend; right click for 1 hour"),
        CAT_DESKTOP,
        {"exec": "waybar-toolkit-idle", "return-type": "json", "interval": 30, "signal": 9,
         "format": "{}", "on-click": "waybar-toolkit-idle toggle --signal 9",
         "on-click-right": "waybar-toolkit-idle pause 60 --signal 9",
         "on-click-middle": "waybar-toolkit -i"},
        check=_which("waybar-toolkit-idle"), requirement=N_("needs waybar-toolkit-idle in PATH"),
    ),
    Template(
        "custom/toolkit", N_("Waybar Toolkit"), N_("Button that opens this toolkit"),
        CAT_DESKTOP,
        {"format": "", "tooltip-format": "Waybar Toolkit", "on-click": "waybar-toolkit"},
        check=_which("waybar-toolkit"), requirement=N_("needs waybar-toolkit in PATH"),
    ),
    # System
    Template(
        "cpu", N_("CPU"), N_("Processor usage"), CAT_SYSTEM,
        {"format": " {usage}%", "interval": 5, "tooltip": True},
    ),
    Template(
        "memory", N_("Memory"), N_("RAM in use"), CAT_SYSTEM,
        {"format": " {percentage}%", "interval": 10,
         "tooltip-format": "{used:0.1f} / {total:0.1f} GiB"},
    ),
    Template(
        "disk", N_("Disk"), N_("Free space of a partition"), CAT_SYSTEM,
        {"format": "󰋊 {percentage_used}%", "path": "/", "interval": 60},
    ),
    Template(
        "temperature", N_("Temperature"), N_("CPU temperature; turns critical above 80 °C"),
        CAT_SYSTEM, {"format": " {temperatureC}°C", "critical-threshold": 80},
    ),
    Template(
        "load", N_("System load"), N_("Load average (1, 5, 15 min)"), CAT_SYSTEM,
        {"format": "󰊚 {load1}", "interval": 10},
    ),
    Template(
        "power-profiles-daemon", N_("Power profile"), N_("Shows and cycles the power profile"),
        CAT_SYSTEM,
        {"format": "{icon}", "tooltip-format": "{profile}",
         "format-icons": {"default": "", "performance": "", "balanced": "", "power-saver": ""}},
        check=_which("powerprofilesctl"), requirement=N_("needs power-profiles-daemon"),
    ),
    # Hardware
    Template(
        "battery", N_("Battery"), N_("Charge level, warns when low"), CAT_HARDWARE,
        {"states": {"warning": 25, "critical": 12}, "format": "{icon} {capacity}%",
         "format-charging": "󰂄 {capacity}%",
         "format-icons": ["󰁺", "󰁼", "󰁾", "󰂀", "󰁹"]},
        check=_has_battery, requirement=N_("no battery found"),
    ),
    Template(
        "backlight", N_("Screen brightness"), N_("Brightness; scroll to change"), CAT_HARDWARE,
        {"format": "󰃠 {percent}%"},
        check=_has_backlight, requirement=N_("no backlight found"),
    ),
    Template(
        "pulseaudio", N_("Volume"), N_("Output volume; click to mute, scroll to change"),
        CAT_HARDWARE,
        {"format": "{icon} {volume}%", "format-muted": "󰖁 muted",
         "format-icons": {"default": ["", "", ""]}, "on-click": "pactl set-sink-mute @DEFAULT_SINK@ toggle"},
        check=_which("pactl"), requirement=N_("needs pactl (libpulse)"),
    ),
    Template(
        "wireplumber", N_("Volume (WirePlumber)"), N_("Output volume through WirePlumber"),
        CAT_HARDWARE, {"format": "{icon} {volume}%", "format-muted": "󰖁",
                       "format-icons": ["", "", ""]},
        check=_which("wpctl"), requirement=N_("needs wireplumber"),
    ),
    # Connectivity
    Template(
        "network", N_("Network"), N_("Wi-Fi or cable status"), CAT_CONNECTIVITY,
        {"format-wifi": " {essid}", "format-ethernet": "󰈀 {ipaddr}",
         "format-disconnected": "󰖪", "tooltip-format": "{ifname} · {ipaddr}"},
    ),
    Template(
        "bluetooth", N_("Bluetooth"), N_("Bluetooth state and connected devices"), CAT_CONNECTIVITY,
        {"format": "", "format-connected": " {num_connections}", "format-disabled": "󰂲"},
        check=_which("bluetoothctl"), requirement=N_("needs bluez"),
    ),
    # Media & time
    Template(
        "clock", N_("Clock"), N_("Time; click for the date, hover for a calendar"), CAT_MEDIA,
        {"format": "{:%H:%M}", "format-alt": "{:%A %d %B %Y}",
         "tooltip-format": "<tt><small>{calendar}</small></tt>"}, "modules-center",
    ),
    Template(
        "mpris", N_("Now playing"), N_("Song of the active media player"), CAT_MEDIA,
        {"format": "{player_icon} {title}", "max-length": 40,
         "player-icons": {"default": "▶"}},
    ),
)

TEMPLATES_BY_MODULE = {t.module: t for t in TEMPLATES}


def matches(template: Template, query: str, translate: Callable[[str], str] = str) -> bool:
    if not query:
        return True
    q = query.lower()
    haystack = (
        template.module, template.title, template.description, template.category,
        translate(template.title), translate(template.description), translate(template.category),
    )
    return any(q in h.lower() for h in haystack)


def free_name(module: str, used: Iterable[str]) -> str:
    """``module`` or ``module#2``, ``#3``… so it doesn't clash with ``used``."""
    used = set(used)
    if module not in used:
        return module
    n = 2
    while f"{module}#{n}" in used:
        n += 1
    return f"{module}#{n}"


def css_selector(module: str) -> str:
    """The CSS selector Waybar gives a module name.

    ``battery`` → ``#battery``; ``custom/toolkit`` → ``#custom-toolkit``;
    ``hyprland/workspaces`` → ``#workspaces``; ``clock#2`` → ``#clock.2``;
    ``group/hw`` → ``#hw``.
    """
    base, _sep, suffix = module.partition("#")
    if base.startswith("custom/"):
        selector = "#custom-" + base.split("/", 1)[1]
    elif base.startswith(("group/", "hyprland/", "sway/", "river/", "niri/", "wlr/", "ext/")):
        selector = "#" + base.split("/", 1)[1]
    else:
        selector = "#" + base.replace("/", "-")
    return selector + (f".{suffix}" if suffix else "")
