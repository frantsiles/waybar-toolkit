"""Read Hyprland keybinds from ``hyprctl binds -j`` and make them readable.

No GTK here, so it can be tested without PyGObject.

Labels (categories, key names, flags, summaries) are returned in English;
the ``display_*`` helpers translate them for the UI.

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

from waybar_toolkit.i18n import N_, _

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
    "return": N_("Enter"),
    "escape": N_("Esc"),
    "space": N_("Space"),
    "tab": N_("Tab"),
    "print": N_("Print"),
    "caps_lock": N_("Caps Lock"),
    "num_lock": N_("Num Lock"),
    "scroll_lock": N_("Scroll Lock"),
    "delete": N_("Delete"),
    "backspace": N_("Backspace"),
    "insert": N_("Insert"),
    "home": N_("Home"),
    "end": N_("End"),
    "page_up": N_("Page Up"),
    "prior": N_("Page Up"),
    "page_down": N_("Page Down"),
    "next": N_("Page Down"),
    "menu": N_("Menu"),
    "pause": N_("Pause"),
    "slash": "/",
    "backslash": "\\",
    "comma": ",",
    "period": ".",
    "minus": "-",
    "plus": "+",
    "equal": "=",
    "semicolon": ";",
    "apostrophe": "'",
    "grave": "`",
    "bracketleft": "[",
    "bracketright": "]",
    "left": "←",
    "right": "→",
    "up": "↑",
    "down": "↓",
    "mouse:272": N_("Left click"),
    "mouse:273": N_("Right click"),
    "mouse:274": N_("Middle click"),
    "mouse:275": N_("Back button"),
    "mouse:276": N_("Forward button"),
    "mouse_down": N_("Scroll down"),
    "mouse_up": N_("Scroll up"),
    "xf86audioraisevolume": N_("Volume up"),
    "xf86audiolowervolume": N_("Volume down"),
    "xf86audiomute": N_("Mute"),
    "xf86audiomicmute": N_("Mic mute"),
    "xf86audioplay": N_("Play"),
    "xf86audiopause": N_("Pause"),
    "xf86audionext": N_("Next track"),
    "xf86audioprev": N_("Previous track"),
    "xf86audiostop": N_("Stop playback"),
    "xf86monbrightnessup": N_("Brightness up"),
    "xf86monbrightnessdown": N_("Brightness down"),
}

# Category order shown in the UI
CAT_APPS = N_("Apps & commands")
CAT_WINDOWS = N_("Windows")
CAT_FOCUS = N_("Focus & move")
CAT_WORKSPACES = N_("Workspaces")
CAT_MEDIA = N_("Media & hardware keys")
CAT_MOUSE = N_("Mouse")
CAT_OTHER = N_("Other")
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
    "locked": N_("works when locked"),
    "repeat": N_("repeats"),
    "release": N_("on release"),
    "longPress": N_("long press"),
    "non_consuming": N_("non-consuming"),
    "catch_all": N_("catch-all"),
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
    def display_key_label(self) -> str:
        return display_key_label(self.key)

    @property
    def display_combo(self) -> str:
        return " + ".join([*self.modifiers, self.display_key_label])

    @property
    def display_category(self) -> str:
        return _(self.category)

    @property
    def display_flags(self) -> tuple[str, ...]:
        return tuple(_(flag) for flag in self.flags)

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

    @property
    def display_summary(self) -> str:
        """``summary`` in the interface language."""
        if not self.description and self.dispatcher in {"exec_cmd", "exec"}:
            if self.arg:
                return _("Run: {command}").format(command=self.arg)
            return _("Run a command")
        return self.summary

    def matches(self, query: str) -> bool:
        q = query.casefold().strip()
        if not q:
            return True
        # English and translated labels, so search works in either language
        haystack = " ".join(
            [
                self.combo,
                self.key,
                self.summary,
                self.dispatcher,
                self.category,
                self.display_combo,
                self.display_summary,
                self.display_category,
            ]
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
    # Unknown keysyms such as "KP_Enter" or "XF86Calculator"
    key = key.replace("_", " ")
    return key[:1].upper() + key[1:]


def display_key_label(key: str) -> str:
    """``key_label`` in the interface language."""
    name = _KEY_NAMES.get(key.casefold())
    if name:
        return _(name)
    if key.casefold().startswith("mouse:"):
        return _("Mouse button {number}").format(number=key.split(":", 1)[1])
    return key_label(key)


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
        raise KeybindsError(
            _("Could not read keybinds from hyprctl: {error}").format(error=exc)
        ) from exc


def group_by_category(binds: Sequence[Keybind]) -> list[tuple[str, list[Keybind]]]:
    groups: dict[str, list[Keybind]] = {c: [] for c in CATEGORIES}
    for bind in binds:
        groups[bind.category].append(bind)
    return [(cat, items) for cat, items in groups.items() if items]


def to_markdown(binds: Sequence[Keybind], title: str | None = None) -> str:
    """Markdown cheatsheet, in the interface language."""
    if title is None:
        title = _("Hyprland keybinds")
    header = "| {keys} | {action} |".format(keys=_("Keys"), action=_("Action"))
    lines = [f"# {title}", ""]
    for category, items in group_by_category(binds):
        lines += [f"## {_(category)}", "", header, "|---|---|"]
        for b in items:
            action = b.display_summary.replace("|", "\\|")
            if b.flags:
                action += f" _({', '.join(b.display_flags)})_"
            lines.append(f"| `{b.display_combo}` | {action} |")
        lines.append("")
    return "\n".join(lines)
