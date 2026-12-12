"""Read Hyprland keybinds from ``hyprctl binds -j`` and make them readable.

No GTK here, so it can be tested without PyGObject.

With a Lua config (``hyprland.lua``, Hyprland 0.55+), ``hyprctl`` does not
report what an ``exec_cmd`` bind runs (``arg`` is an internal reference
number), so the only human-readable text is the bind's ``description``:
``hl.bind(keys, dispatcher, { description = "..." })``.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

# xkb modifier mask bits, in display order
MODIFIERS: tuple[tuple[int, str], ...] = (
    (64, "Super"),
    (4, "Ctrl"),
    (8, "Alt"),
    (1, "Shift"),
    (128, "AltGr"),  # Mod5
    (2, "Caps"),
    (16, "Mod2"),
    (32, "Mod3"),
)

_KEY_NAMES = {
    "return": "Enter",
    "escape": "Esc",
    "space": "Space",
    "tab": "Tab",
    "print": "Print",
    "left": "←",
    "right": "→",
    "up": "↑",
    "down": "↓",
    "mouse:272": "Left click",
    "mouse:273": "Right click",
    "mouse:274": "Middle click",
    "mouse_down": "Scroll down",
    "mouse_up": "Scroll up",
    "xf86audioraisevolume": "Volume up",
    "xf86audiolowervolume": "Volume down",
    "xf86audiomute": "Mute",
    "xf86audiomicmute": "Mic mute",
    "xf86audioplay": "Play",
    "xf86audiopause": "Pause",
    "xf86audionext": "Next track",
    "xf86audioprev": "Previous track",
    "xf86monbrightnessup": "Brightness up",
    "xf86monbrightnessdown": "Brightness down",
}

# Category order shown in the UI
CAT_APPS = "Apps & commands"
CAT_WINDOWS = "Windows"
CAT_FOCUS = "Focus & move"
CAT_WORKSPACES = "Workspaces"
CAT_MEDIA = "Media & hardware keys"
CAT_MOUSE = "Mouse"
CAT_OTHER = "Other"
CATEGORIES = (
    CAT_APPS,
    CAT_WINDOWS,
    CAT_FOCUS,
    CAT_WORKSPACES,
    CAT_MEDIA,
    CAT_MOUSE,
    CAT_OTHER,
)

_WINDOW_DISPATCHERS = {
    "close", "killactive", "fullscreen", "float", "togglefloating", "center",
    "centerwindow", "pseudo", "layout", "togglesplit", "toggle", "pin",
    "resize", "resizeactive", "drag",
}
_FOCUS_DISPATCHERS = {"focus", "movefocus", "move", "movewindow", "swapwindow"}
_WORKSPACE_DISPATCHERS = {
    "workspace", "movetoworkspace", "movetoworkspacesilent",
    "toggle_special", "togglespecialworkspace",
}

_FLAG_LABELS = {
    "locked": "works when locked",
    "repeat": "repeats",
    "release": "on release",
    "longPress": "long press",
    "non_consuming": "non-consuming",
    "catch_all": "catch-all",
}


@dataclass(frozen=True)
class Keybind:
    modifiers: tuple[str, ...]
    key: str
    dispatcher: str  # short name, e.g. "exec_cmd", "focus"
    arg: str  # empty when it is only an internal reference (Lua config)
    description: str
    submap: str = ""
    mouse: bool = False
    flags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def key_label(self) -> str:
        return key_label(self.key)

    @property
    def combo(self) -> str:
        return " + ".join([*self.modifiers, self.key_label])

    @property
    def has_description(self) -> bool:
        return bool(self.description)

    @property
    def category(self) -> str:
        return categorize(self)

    @property
    def summary(self) -> str:
        """Description, or the best we can say without one."""
        if self.description:
            return self.description
        if self.dispatcher in {"exec_cmd", "exec"}:
            return f"Run: {self.arg}" if self.arg else "Run a command"
        text = self.dispatcher.replace("_", " ")
        return f"{text} {self.arg}".strip() if self.arg else text

    def matches(self, query: str) -> bool:
        q = query.casefold().strip()
        if not q:
            return True
        haystack = " ".join(
            [self.combo, self.key, self.summary, self.dispatcher, self.category]
        ).casefold()
        return all(part in haystack for part in q.split())


def modifier_names(mask: int) -> tuple[str, ...]:
    return tuple(name for bit, name in MODIFIERS if mask & bit)


def key_label(key: str) -> str:
    name = _KEY_NAMES.get(key.casefold())
    if name:
        return name
    if key.casefold().startswith("mouse:"):
        return f"Mouse button {key.split(':', 1)[1]}"
    if len(key) == 1:
        return key.upper()
    return key[:1].upper() + key[1:]


def _short_dispatcher(raw: str) -> str:
    # Lua config: "HL.Dispatcher(exec_cmd)" → "exec_cmd"
    m = re.fullmatch(r"HL\.Dispatcher\((.+)\)", raw.strip())
    return m.group(1) if m else raw.strip()


def _clean_arg(raw: str, dispatcher_raw: str) -> str:
    raw = (raw or "").strip()
    # In a Lua config the arg is an internal numeric handle, not the command
    if dispatcher_raw.startswith("HL.Dispatcher(") and raw.isdigit():
        return ""
    return raw


def categorize(bind: Keybind) -> str:
    key = bind.key.casefold()
    if bind.mouse:
        return CAT_MOUSE
    if key.startswith("xf86"):
        return CAT_MEDIA
    if bind.dispatcher in _WORKSPACE_DISPATCHERS or key in {"mouse_up", "mouse_down"}:
        return CAT_WORKSPACES
    if bind.dispatcher in {"focus", "move"} and key.isdigit():
        return CAT_WORKSPACES
    if bind.dispatcher in _FOCUS_DISPATCHERS:
        return CAT_FOCUS
    if bind.dispatcher in _WINDOW_DISPATCHERS:
        return CAT_WINDOWS
    if bind.dispatcher in {"exec_cmd", "exec"}:
        return CAT_APPS
    return CAT_OTHER


def parse_binds(data: Iterable[dict]) -> list[Keybind]:
    binds = []
    for entry in data:
        dispatcher_raw = str(entry.get("dispatcher", ""))
        flags = tuple(
            label for name, label in _FLAG_LABELS.items() if entry.get(name)
        )
        binds.append(
            Keybind(
                modifiers=modifier_names(int(entry.get("modmask", 0))),
                key=str(entry.get("key", "")),
                dispatcher=_short_dispatcher(dispatcher_raw),
                arg=_clean_arg(str(entry.get("arg", "")), dispatcher_raw),
                description=str(entry.get("description", "") or "").strip(),
                submap=str(entry.get("submap", "") or ""),
                mouse=bool(entry.get("mouse")),
                flags=flags,
            )
        )
    return binds


class KeybindsError(RuntimeError):
    """Raised when the keybinds cannot be read from Hyprland."""


def get_binds() -> list[Keybind]:
    try:
        out = subprocess.run(
            ["hyprctl", "binds", "-j"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout
        return parse_binds(json.loads(out))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise KeybindsError(f"Could not read keybinds from hyprctl: {exc}") from exc


def group_by_category(binds: Sequence[Keybind]) -> list[tuple[str, list[Keybind]]]:
    groups: dict[str, list[Keybind]] = {c: [] for c in CATEGORIES}
    for bind in binds:
        groups[bind.category].append(bind)
    return [(cat, items) for cat, items in groups.items() if items]


def to_markdown(binds: Sequence[Keybind], title: str = "Hyprland keybinds") -> str:
    lines = [f"# {title}", ""]
    for category, items in group_by_category(binds):
        lines += [f"## {category}", "", "| Keys | Action |", "|---|---|"]
        for b in items:
            action = b.summary.replace("|", "\\|")
            if b.flags:
                action += f" _({', '.join(b.flags)})_"
            lines.append(f"| `{b.combo}` | {action} |")
        lines.append("")
    return "\n".join(lines)
