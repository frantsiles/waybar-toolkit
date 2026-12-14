"""Read and edit hypridle's timeouts; pause idle actions (no GTK import).

``hypridle.conf`` is hyprlang: a ``general { … }`` block and ``listener
{ timeout = N; on-timeout = …; on-resume = … }`` blocks. Each listener is
classified by what its ``on-timeout`` does:

- ``dim``: ``brightnessctl … set N%``
- ``lock``: ``loginctl lock-session`` / ``hyprlock``
- ``screen``: DPMS off
- ``suspend``: ``systemctl suspend`` (optionally only on battery)

Editing is line-based so comments and the user's own commands survive:
only the ``timeout`` line, the dim percentage, the battery condition and
an "N min" in the comment just above a block are rewritten. A disabled
block is kept in the file, commented out with ``#~ `` so it can be turned
back on later. Listeners of any other kind are left untouched.

Pausing uses ``systemd-inhibit --what=idle``, which hypridle honours
(``ignore_systemd_inhibit`` defaults to false): nothing in the config
changes and the pause ends by itself.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from waybar_toolkit.utils.files import atomic_write

KINDS = ("dim", "lock", "screen", "suspend")
OFF = "#~ "  # prefix of a block turned off by this tool
INHIBIT_WHO = "Waybar Toolkit"


def config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "hypr" / "hypridle.conf"


def hypr_uses_lua(config_dir: Path | None = None) -> bool:
    base = config_dir or config_path().parent
    return (base / "hyprland.lua").exists()


# ----------------------------------------------------------------------
# Parsing
# ----------------------------------------------------------------------


@dataclass
class Block:
    name: str  # "general" | "listener"
    start: int  # index of the "name {" line
    end: int  # index of the closing "}" line
    enabled: bool
    values: dict[str, str] = field(default_factory=dict)
    value_lines: dict[str, int] = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return classify(self.values.get("on-timeout", ""))


_KEY_RE = re.compile(r"^\s*([A-Za-z_][\w.-]*)\s*=\s*(.*?)\s*$")


def classify(command: str) -> str:
    c = command.lower()
    if "brightnessctl" in c and re.search(r"\bset\b", c):
        return "dim"
    if "lock-session" in c or "hyprlock" in c or "swaylock" in c:
        return "lock"
    if "dpms" in c and "off" in c:
        return "screen"
    if re.search(r"systemctl\s+(suspend|hibernate|hybrid-sleep|suspend-then-hibernate)", c):
        return "suspend"
    return "other"


def _strip_off(line: str) -> tuple[str, bool]:
    if line.startswith(OFF):
        return line[len(OFF):], True
    if line.rstrip() == OFF.rstrip():
        return "", True
    return line, False


def parse(text: str) -> list[Block]:
    lines = text.splitlines()
    blocks: list[Block] = []
    current: Block | None = None
    for i, raw in enumerate(lines):
        line, off = _strip_off(raw)
        code = line.strip()
        if not code or code.startswith("#"):
            continue  # blank or comment (also comments inside a turned-off block)
        if current is None:
            m = re.match(r"^(general|listener)\s*\{$", code)
            if m:
                current = Block(m.group(1), i, i, enabled=not off)
            continue
        if off and current.enabled:
            continue  # a single setting turned off inside an active block
        if code == "}":
            current.end = i
            blocks.append(current)
            current = None
            continue
        m = _KEY_RE.match(line)
        if m:
            current.values[m.group(1)] = m.group(2)
            current.value_lines[m.group(1)] = i
    return blocks


# ----------------------------------------------------------------------
# Model the page works with
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Action:
    enabled: bool = False
    seconds: int = 300


@dataclass(frozen=True)
class IdleSettings:
    dim: Action = Action(False, 240)
    dim_percent: int = 15
    lock: Action = Action(False, 300)
    screen: Action = Action(False, 360)
    suspend: Action = Action(False, 1800)
    suspend_on_battery_only: bool = True
    lock_before_sleep: bool = False

    def action(self, kind: str) -> Action:
        return getattr(self, kind)


@dataclass
class IdleConfig:
    text: str
    settings: IdleSettings
    others: list[str]  # on-timeout of listeners we don't manage (kept as is)
    exists: bool


_PERCENT_RE = re.compile(r"(\bset\s+)(\d+)(%)")
_BATTERY_RE = re.compile(r'^\[\s*"\$\(cat\s+/sys/class/power_supply/[^)]*/online\)"\s*=\s*"0"\s*\]\s*&&\s*')


def battery_condition(adapter: str) -> str:
    return f'[ "$(cat /sys/class/power_supply/{adapter}/online)" = "0" ] && '


def ac_adapter(sys_root: Path = Path("/sys")) -> str | None:
    base = sys_root / "class" / "power_supply"
    try:
        for name in sorted(os.listdir(base)):
            try:
                if (base / name / "type").read_text().strip() == "Mains":
                    return name
            except OSError:
                continue
    except OSError:
        pass
    return None


def _first(blocks: list[Block], kind: str) -> Block | None:
    enabled = [b for b in blocks if b.name == "listener" and b.kind == kind and b.enabled]
    if enabled:
        return enabled[0]
    disabled = [b for b in blocks if b.name == "listener" and b.kind == kind]
    return disabled[0] if disabled else None


def _seconds(value: str, default: int) -> int:
    try:
        return max(1, int(float(value)))
    except ValueError:
        return default


def read_settings(text: str) -> IdleConfig:
    blocks = parse(text)
    s = IdleSettings()
    values: dict[str, object] = {}
    for kind in KINDS:
        b = _first(blocks, kind)
        if b is not None:
            values[kind] = Action(b.enabled, _seconds(b.values.get("timeout", ""), s.action(kind).seconds))
            if kind == "dim":
                m = _PERCENT_RE.search(b.values.get("on-timeout", ""))
                if m:
                    values["dim_percent"] = int(m.group(2))
            if kind == "suspend":
                values["suspend_on_battery_only"] = bool(_BATTERY_RE.search(b.values.get("on-timeout", "")))
    general = next((b for b in blocks if b.name == "general" and b.enabled), None)
    if general is not None:
        values["lock_before_sleep"] = classify(general.values.get("before_sleep_cmd", "")) == "lock"
    managed = {id(_first(blocks, k)) for k in KINDS}
    others = [b.values.get("on-timeout", "") for b in blocks
              if b.name == "listener" and b.enabled and id(b) not in managed]
    return IdleConfig(text, replace(s, **values), others, bool(text.strip()))


# ----------------------------------------------------------------------
# Rendering
# ----------------------------------------------------------------------


def _minutes_text(seconds: int) -> str:
    return f"{seconds // 60}" if seconds % 60 == 0 else f"{seconds / 60:g}"


def _default_block(kind: str, settings: IdleSettings, lua: bool, adapter: str | None) -> list[str]:
    a = settings.action(kind)
    dpms_off = "hyprctl dispatch 'hl.dsp.dpms({action = \"off\"})'" if lua else "hyprctl dispatch dpms off"
    dpms_on = "hyprctl dispatch 'hl.dsp.dpms({action = \"on\"})'" if lua else "hyprctl dispatch dpms on"
    title = {
        "dim": "atenuar pantalla", "lock": "bloquear", "screen": "apagar pantalla", "suspend": "suspender",
    }[kind]
    body = {
        "dim": [f"on-timeout = brightnessctl -s set {settings.dim_percent}%", "on-resume = brightnessctl -r"],
        "lock": ["on-timeout = loginctl lock-session"],
        "screen": [f"on-timeout = {dpms_off}", f"on-resume = {dpms_on}"],
        "suspend": ["on-timeout = " + (battery_condition(adapter) if settings.suspend_on_battery_only and adapter
                                       else "") + "systemctl suspend"],
    }[kind]
    lines = ["", f"# {_minutes_text(a.seconds)} min: {title} (Waybar Toolkit)", "listener {",
             f"    timeout = {a.seconds}", *("    " + b for b in body), "}"]
    return lines


def _set_value(lines: list[str], index: int, key: str, value: str) -> None:
    raw = lines[index]
    prefix = OFF if raw.startswith(OFF) else ""
    body = raw[len(prefix):]
    indent = body[: len(body) - len(body.lstrip())]
    lines[index] = f"{prefix}{indent}{key} = {value}"


def _toggle(lines: list[str], block: Block, enabled: bool) -> None:
    for i in range(block.start, block.end + 1):
        line, off = _strip_off(lines[i])
        if enabled and off:
            lines[i] = line
        elif not enabled and not off:
            lines[i] = OFF + lines[i] if lines[i] else OFF.rstrip()


def _update_comment(lines: list[str], block: Block, seconds: int) -> None:
    """Keep a "# 4 min: …" comment right above the block in step."""
    i = block.start - 1
    if i < 0:
        return
    line, off = _strip_off(lines[i])
    m = re.match(r"^(\s*#\s*)(\d+(?:[.,]\d+)?)(\s*min\b.*)$", line)
    if m:
        lines[i] = (OFF if off else "") + m.group(1) + _minutes_text(seconds) + m.group(3)


def render(config: IdleConfig, new: IdleSettings, lua: bool = True, adapter: str | None = None) -> str:
    """The config text with ``new`` applied (unchanged text if nothing changed)."""
    if new == config.settings:
        return config.text
    lines = config.text.splitlines()
    blocks = parse(config.text)
    additions: list[str] = []
    for kind in KINDS:
        want = new.action(kind)
        block = _first(blocks, kind)
        if block is None:
            if want.enabled:
                additions += _default_block(kind, new, lua, adapter)
            continue
        if block.enabled != want.enabled:
            _toggle(lines, block, want.enabled)
        if "timeout" in block.value_lines and _seconds(block.values["timeout"], -1) != want.seconds:
            _set_value(lines, block.value_lines["timeout"], "timeout", str(want.seconds))
            _update_comment(lines, block, want.seconds)
        cmd_line = block.value_lines.get("on-timeout")
        if cmd_line is None:
            continue
        cmd = block.values["on-timeout"]
        new_cmd = cmd
        if kind == "dim":
            new_cmd = _PERCENT_RE.sub(lambda m: f"{m.group(1)}{new.dim_percent}{m.group(3)}", cmd, count=1)
        if kind == "suspend":
            bare = _BATTERY_RE.sub("", cmd)
            if new.suspend_on_battery_only and adapter:
                new_cmd = battery_condition(adapter) + bare
            elif not new.suspend_on_battery_only:
                new_cmd = bare
        if new_cmd != cmd:
            _set_value(lines, cmd_line, "on-timeout", new_cmd)

    if new.lock_before_sleep != config.settings.lock_before_sleep:
        _set_lock_before_sleep(lines, blocks, new.lock_before_sleep)
    if new.lock.enabled or new.lock_before_sleep:
        _ensure_lock_cmd(lines)

    text = "\n".join(lines)
    if additions:
        text = text.rstrip("\n") + "\n" + "\n".join(additions)
    return text + "\n"


def _general_range(lines: list[str]) -> tuple[int, int] | None:
    for b in parse("\n".join(lines)):
        if b.name == "general" and b.enabled:
            return b.start, b.end
    return None


def _set_lock_before_sleep(lines: list[str], blocks: list[Block], enabled: bool) -> None:
    rng = _general_range(lines)
    if rng is None:
        lines[0:0] = ["general {", "}", ""]
        rng = (0, 1)
    start, end = rng
    for i in range(start + 1, end):
        line, off = _strip_off(lines[i])
        m = _KEY_RE.match(line)
        if m and m.group(1) == "before_sleep_cmd":
            if enabled:
                indent = line[: len(line) - len(line.lstrip())]
                lines[i] = f"{indent}before_sleep_cmd = loginctl lock-session"
            elif not off:
                lines[i] = OFF + lines[i]
            return
    if enabled:
        lines.insert(end, "    before_sleep_cmd = loginctl lock-session")


def _ensure_lock_cmd(lines: list[str]) -> None:
    """``loginctl lock-session`` only locks if ``lock_cmd`` says how."""
    rng = _general_range(lines)
    if rng is None:
        lines[0:0] = ["general {", "    lock_cmd = pidof hyprlock || hyprlock", "}", ""]
        return
    start, end = rng
    for i in range(start + 1, end):
        m = _KEY_RE.match(lines[i])
        if m and m.group(1) == "lock_cmd":
            return
    lines.insert(start + 1, "    lock_cmd = pidof hyprlock || hyprlock")


# ----------------------------------------------------------------------
# File I/O and hypridle
# ----------------------------------------------------------------------


def load(path: Path | None = None) -> IdleConfig:
    path = path or config_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    return read_settings(text)


def save(text: str, path: Path | None = None) -> Path | None:
    """Write the config; returns the backup path (None for a new file)."""
    path = path or config_path()
    backup = None
    if path.exists():
        backup = path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
        shutil.copy2(path, backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, text.encode("utf-8"))
    return backup


def hypridle_pids() -> list[int]:
    try:
        out = subprocess.run(["pgrep", "-x", "hypridle"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [int(p) for p in out.stdout.split() if p.isdigit()]


def restart_hypridle(lua: bool = True) -> str | None:
    """Stop hypridle and start it again through Hyprland (so it outlives us)."""
    for pid in hypridle_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    for _ in range(20):
        if not hypridle_pids():
            break
        time.sleep(0.1)
    args = ["hyprctl", "dispatch", 'hl.dsp.exec_cmd("hypridle")'] if lua else ["hyprctl", "dispatch", "exec", "hypridle"]
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    if not out.stdout.strip().startswith("ok"):
        return (out.stdout + out.stderr).strip() or "hyprctl failed"
    for _ in range(30):
        if hypridle_pids():
            return None
        time.sleep(0.1)
    return "hypridle did not start"


# ----------------------------------------------------------------------
# Pause (idle inhibitor)
# ----------------------------------------------------------------------


@dataclass
class Pause:
    pid: int
    until: float | None  # epoch seconds, None = until resumed


def _inhibitor_processes() -> list[tuple[int, list[str]]]:
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/cmdline", "rb") as f:
                argv = f.read().split(b"\0")
        except OSError:
            continue
        args = [a.decode(errors="replace") for a in argv if a]
        if len(args) > 2 and os.path.basename(args[0]) == "systemd-inhibit" and f"--who={INHIBIT_WHO}" in args:
            found.append((int(name), args))
    return found


def current_pause() -> Pause | None:
    for pid, args in _inhibitor_processes():
        until = None
        for a in args:
            if a.startswith("--why=") and "@" in a:
                try:
                    until = float(a.rsplit("@", 1)[1])
                except ValueError:
                    pass
        return Pause(pid, until)
    return None


def start_pause(minutes: int | None) -> None:
    """Block idle actions for ``minutes`` (None = until :func:`stop_pause`)."""
    stop_pause()
    until = time.time() + minutes * 60 if minutes else None
    why = "Idle actions paused" + (f"@{until:.0f}" if until else "")
    cmd = ["systemd-inhibit", "--what=idle", f"--who={INHIBIT_WHO}", f"--why={why}", "--mode=block",
           "sleep", str(minutes * 60) if minutes else "infinity"]
    subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop_pause() -> None:
    for pid, _args in _inhibitor_processes():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


# ----------------------------------------------------------------------
# Lid (logind, read-only)
# ----------------------------------------------------------------------

LID_DEFAULTS = {"HandleLidSwitch": "suspend", "HandleLidSwitchExternalPower": None, "HandleLidSwitchDocked": "ignore"}


def lid_behaviour(etc: Path = Path("/etc/systemd")) -> dict[str, str]:
    """Effective lid actions: battery, on AC, docked (external screen)."""
    values = {k: v for k, v in LID_DEFAULTS.items() if v is not None}
    files = [etc / "logind.conf"]
    try:
        files += sorted((etc / "logind.conf.d").glob("*.conf"))
    except OSError:
        pass
    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            m = re.match(r"^\s*(HandleLidSwitch\w*)\s*=\s*(\S+)", line)
            if m and m.group(1) in LID_DEFAULTS:
                values[m.group(1)] = m.group(2)
    values.setdefault("HandleLidSwitchExternalPower", values["HandleLidSwitch"])
    return values
