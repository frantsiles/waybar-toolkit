"""Read and edit Hyprland's autostart list (no GTK).

Lua configs (Hyprland ≥ 0.55) start programs from a handler::

    hl.on("hyprland.start", function()
        hl.exec_cmd("waybar")
    end)

Classic configs use ``exec-once = waybar`` lines. Each launch line is an
:class:`Entry`. Disabling one comments the line out (``-- `` / ``# ``) so it
can be turned back on later; nothing is deleted unless asked.

Edits work on the config *text* and return new text, so the page can keep
unsaved changes and the logic is testable without touching any file.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from waybar_toolkit.i18n import _
from waybar_toolkit.monitors.persist import hypr_config_dir
from waybar_toolkit.utils.files import atomic_write

LUA, CONF = "lua", "conf"

_LUA_START = re.compile(r"""^\s*hl\.on\(\s*(["'])hyprland\.start\1\s*,\s*function\s*\(\s*\)\s*$""")
_LUA_END = re.compile(r"^\s*end\s*\)\s*$")
_LUA_EXEC = re.compile(r"^(?P<indent>\s*)(?P<off>--\s*)?hl\.exec_cmd\((?P<expr>.*)\)\s*;?\s*$")
_CONF_EXEC = re.compile(r"^(?P<indent>\s*)(?P<off>#\s*)?exec-once\s*=\s*(?P<expr>.*?)\s*$")


@dataclass(frozen=True)
class Entry:
    line: int  # index in the config's lines
    expr: str  # as written: a Lua expression or the conf command
    command: str | None  # the shell command, None if it is not a plain string
    enabled: bool

    @property
    def label(self) -> str:
        return self.command if self.command is not None else self.expr


@dataclass(frozen=True)
class Autostart:
    fmt: str  # LUA or CONF
    entries: tuple[Entry, ...]
    insert_at: int | None  # line index where new entries go (None: append)
    indent: str


# ----------------------------------------------------------------------
# Lua string literals
# ----------------------------------------------------------------------

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}


def lua_string_value(expr: str) -> str | None:
    """Value of a single quoted Lua string literal, or None."""
    expr = expr.strip()
    if len(expr) < 2 or expr[0] not in "\"'" or expr[-1] != expr[0]:
        return None
    quote, body, out, i = expr[0], expr[1:-1], [], 0
    while i < len(body):
        ch = body[i]
        if ch == quote:
            return None  # e.g. "a" .. "b"
        if ch == "\\":
            if i + 1 >= len(body) or body[i + 1] not in _ESCAPES:
                return None
            out.append(_ESCAPES[body[i + 1]])
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def lua_quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ----------------------------------------------------------------------
# Parsing and editing
# ----------------------------------------------------------------------


def parse(text: str, fmt: str = LUA) -> Autostart:
    lines = text.split("\n")
    entries: list[Entry] = []
    if fmt == CONF:
        last = None
        for i, line in enumerate(lines):
            m = _CONF_EXEC.match(line)
            if m and m["expr"]:
                entries.append(Entry(i, m["expr"], m["expr"], m["off"] is None))
                last = i
        return Autostart(CONF, tuple(entries), None if last is None else last + 1, "")

    start = next((i for i, line in enumerate(lines) if _LUA_START.match(line)), None)
    if start is None:
        return Autostart(LUA, (), None, "    ")
    end = next((i for i in range(start + 1, len(lines)) if _LUA_END.match(lines[i])), None)
    if end is None:
        return Autostart(LUA, (), None, "    ")
    indent = None
    for i in range(start + 1, end):
        m = _LUA_EXEC.match(lines[i])
        if m:
            entries.append(Entry(i, m["expr"].strip(), lua_string_value(m["expr"]), m["off"] is None))
            indent = indent if indent is not None else m["indent"]
    base = re.match(r"\s*", lines[start]).group(0)
    return Autostart(LUA, tuple(entries), end, indent if indent is not None else base + "    ")


def _line_for(fmt: str, indent: str, expr: str, enabled: bool) -> str:
    if fmt == CONF:
        return f"{indent}{'' if enabled else '# '}exec-once = {expr}"
    return f"{indent}{'' if enabled else '-- '}hl.exec_cmd({expr})"


def set_enabled(text: str, entry: Entry, enabled: bool, fmt: str = LUA) -> str:
    lines = text.split("\n")
    m = (_CONF_EXEC if fmt == CONF else _LUA_EXEC).match(lines[entry.line])
    if m is None:
        raise ValueError("the config changed; reload it")
    lines[entry.line] = _line_for(fmt, m["indent"], entry.expr, enabled)
    return "\n".join(lines)


def remove(text: str, entry: Entry) -> str:
    lines = text.split("\n")
    del lines[entry.line]
    return "\n".join(lines)


def validate_command(command: str) -> str | None:
    """Error message for a command that can't be added, else None."""
    command = command.strip()
    if not command:
        return _("Write a command.")
    if "\n" in command:
        return _("The command must be a single line.")
    try:
        shlex.split(command)
    except ValueError:
        return _("Unbalanced quotes in the command.")
    return None


def add(text: str, command: str, fmt: str = LUA) -> str:
    """``text`` with ``command`` appended to the autostart list.

    For Lua, an ``hl.on("hyprland.start", …)`` block is created at the end
    if the config has none.
    """
    command = command.strip()
    error = validate_command(command)
    if error:
        raise ValueError(error)
    auto = parse(text, fmt)
    lines = text.split("\n")
    expr = command if fmt == CONF else lua_quote(command)
    new = _line_for(fmt, auto.indent, expr, True)
    if auto.insert_at is not None:
        lines.insert(auto.insert_at, new)
        return "\n".join(lines)
    body = text.rstrip("\n")
    if fmt == CONF:
        return f"{body}\n\n{new}\n"
    return f'{body}\n\nhl.on("hyprland.start", function()\n{new}\nend)\n'


# ----------------------------------------------------------------------
# Config file
# ----------------------------------------------------------------------


def config_file(config_dir: Path | None = None) -> tuple[Path, str]:
    """Hyprland's main config and its format (Lua preferred)."""
    config_dir = config_dir or hypr_config_dir()
    lua = config_dir / "hyprland.lua"
    if lua.exists():
        return lua, LUA
    return config_dir / "hyprland.conf", CONF


def save(path: Path, text: str) -> Path:
    """Write ``text`` to ``path`` after backing it up; returns the backup."""
    real = path.resolve()
    backup = real.with_name(f"{real.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
    shutil.copy2(real, backup)
    atomic_write(path, text.encode("utf-8"))
    return backup


# ----------------------------------------------------------------------
# Running state
# ----------------------------------------------------------------------

# Commands that do their job and exit: there is nothing to "run"
_ONE_SHOT = {
    "hyprctl", "notify-send", "gsettings", "dbus-update-activation-environment",
    "sleep", "xrdb", "setxkbmap", "xsetroot", "hyprlauncher", "true",
}
_SYSTEMCTL_START = ("start", "restart", "enable")


def _argv(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return []


def user_unit(command: str) -> str | None:
    """Unit started by ``systemctl --user start UNIT``, else None."""
    argv = _argv(command)
    if len(argv) >= 4 and Path(argv[0]).name == "systemctl" and "--user" in argv:
        rest = [a for a in argv[1:] if not a.startswith("-")]
        if len(rest) >= 2 and rest[0] in _SYSTEMCTL_START:
            return rest[1]
    return None


def is_one_shot(command: str) -> bool:
    argv = _argv(command)
    if not argv:
        return True
    name = Path(argv[0]).name
    if name == "systemctl":
        return user_unit(command) is None
    return name in _ONE_SHOT or name.startswith(("set", "export"))


def _process_table() -> list[tuple[int, list[str]]]:
    procs = []
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            raw = Path(entry.path, "cmdline").read_bytes()
        except OSError:
            continue
        if raw:
            procs.append((int(entry.name), raw.rstrip(b"\0").decode("utf-8", "replace").split("\0")))
    return procs


def matching_pids(command: str, procs: list[tuple[int, list[str]]]) -> list[int]:
    """Processes started by ``command``: same program, same arguments."""
    argv = _argv(command)
    if not argv:
        return []
    name, args = Path(argv[0]).name, argv[1:]
    pids = []
    for pid, cmd in procs:
        if not cmd:
            continue
        prog = Path(cmd[0]).name
        if prog == name and cmd[1:1 + len(args)] == args:
            pids.append(pid)
        elif prog.startswith("python") and len(cmd) > 1 and Path(cmd[1]).name == name \
                and cmd[2:2 + len(args)] == args:
            pids.append(pid)  # Python apps (e.g. blueman-applet)
    return [p for p in pids if p != os.getpid()]


def unit_active(unit: str) -> bool:
    try:
        out = subprocess.run(
            ["systemctl", "--user", "is-active", unit],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out.stdout.strip() == "active"


RUNNING, STOPPED, ONE_SHOT, UNKNOWN = "running", "stopped", "one-shot", "unknown"


def states(entries: tuple[Entry, ...] | list[Entry]) -> dict[int, str]:
    """entry.line -> RUNNING / STOPPED / ONE_SHOT / UNKNOWN."""
    procs = _process_table()
    result = {}
    for e in entries:
        if e.command is None:
            result[e.line] = UNKNOWN
        elif (unit := user_unit(e.command)) is not None:
            result[e.line] = RUNNING if unit_active(unit) else STOPPED
        elif is_one_shot(e.command):
            result[e.line] = ONE_SHOT
        else:
            result[e.line] = RUNNING if matching_pids(e.command, procs) else STOPPED
    return result


def start_now(command: str) -> None:
    """Launch ``command`` detached, like Hyprland would."""
    subprocess.Popen(
        ["sh", "-c", command],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def stop_now(command: str) -> int:
    """Stop what ``command`` started; returns how many processes/units."""
    unit = user_unit(command)
    if unit is not None:
        subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True, timeout=15)
        return 1
    pids = matching_pids(command, _process_table())
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    return len(pids)
