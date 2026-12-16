"""Diagnostics checks (no GTK import).

Each check turns raw system state into :class:`Finding` objects. The
parsers take plain data (JSON, journal lines…) so they can be tested; the
``check_*`` wrappers gather that data. :func:`run_all` never raises: a
check that fails is reported as an "unknown" finding instead.

Fixes are only offered for things a normal user can do safely (turning a
screen on, unblocking the Wi-Fi radio, clearing a failed user unit,
starting a missing session program). Anything that needs root is shown
as a command to copy.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from waybar_toolkit.i18n import _
from waybar_toolkit.utils.hyprctl import dispatch

OK, INFO, WARN, ERROR, UNKNOWN = "ok", "info", "warn", "error", "unknown"
SEVERITY = {ERROR: 0, WARN: 1, UNKNOWN: 2, INFO: 3, OK: 4}


@dataclass(frozen=True)
class Fix:
    action: str  # screens_on | wifi_on | bluetooth_on | reset_failed | start
    arg: str = ""
    label: str = ""


@dataclass
class Finding:
    area: str  # screens | radios | network | suspend | gpu | units | session | system | disk
    level: str
    title: str
    detail: str = ""
    fixes: list[Fix] = field(default_factory=list)
    command: str = ""  # something to run by hand (needs root)


def _run(args: list[str], timeout: float = 5) -> str | None:
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def _hhmm(stamp: datetime) -> str:
    today = datetime.now().date()
    return stamp.strftime("%H:%M") if stamp.date() == today else stamp.strftime("%d/%m %H:%M")


def _duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 60:
        return _("{n} min").format(n=minutes)
    return _("{h} h {m} min").format(h=minutes // 60, m=minutes % 60)


# ----------------------------------------------------------------------
# Screens
# ----------------------------------------------------------------------


def lid_open(proc_root: Path = Path("/proc")) -> bool | None:
    try:
        for state in (proc_root / "acpi" / "button" / "lid").glob("*/state"):
            return "open" in state.read_text()
    except OSError:
        pass
    return None


def screens_findings(monitors: list[dict], lid: bool | None) -> list[Finding]:
    """``monitors`` is ``hyprctl monitors all -j``."""
    off = []
    for m in monitors:
        if m.get("disabled"):
            continue
        name = m.get("name", "?")
        internal = name.startswith(("eDP", "LVDS", "DSI"))
        if not m.get("dpmsStatus", True) and not (internal and lid is False):
            off.append(name)
    if off:
        return [Finding(
            "screens", WARN,
            _("Screen turned off: {names}").format(names=", ".join(off)),
            _("Hyprland has it on standby (DPMS) even though it's in use. It often happens after "
              "suspending or after the screens turned off for being idle."),
            [Fix("screens_on", label=_("Turn screens on"))],
        )]
    active = [m.get("name", "?") for m in monitors if not m.get("disabled")]
    if not active:
        return [Finding("screens", UNKNOWN, _("No screens reported by Hyprland"))]
    return [Finding("screens", OK, _("Screens on: {names}").format(names=", ".join(active)))]


def check_screens() -> list[Finding]:
    text = _run(["hyprctl", "monitors", "all", "-j"])
    if text is None:
        return [Finding("screens", UNKNOWN, _("Couldn't ask Hyprland about the screens"))]
    return screens_findings(json.loads(text), lid_open())


def screens_on(monitors: list[str] | None = None) -> str | None:
    """DPMS on for every screen, one by one (one failing doesn't stop the rest)."""
    if monitors is None:
        text = _run(["hyprctl", "monitors", "all", "-j"]) or "[]"
        monitors = [m["name"] for m in json.loads(text) if not m.get("disabled")]
    errors = []
    for name in monitors:
        err = dispatch(f'hl.dsp.dpms({{ action = "on", monitor = "{name}" }})', ["dpms", "on", name])
        if err:
            errors.append(f"{name}: {err}")
    return "; ".join(errors) or None


# ----------------------------------------------------------------------
# Radios and network
# ----------------------------------------------------------------------


def radios_findings(rfkill: dict) -> list[Finding]:
    """``rfkill`` is ``rfkill -J`` output."""
    found = []
    seen = set()
    for dev in rfkill.get("rfkilldevices", []):
        kind = dev.get("type")
        if kind not in ("wlan", "bluetooth") or kind in seen:
            continue
        seen.add(kind)
        name = "Wi-Fi" if kind == "wlan" else "Bluetooth"
        if dev.get("hard") == "blocked":
            found.append(Finding(
                "radios", ERROR if kind == "wlan" else INFO,
                _("{name} is turned off by a hardware switch").format(name=name),
                _("Use the laptop's switch or key (often Fn + an antenna key) to turn it back on.")))
        elif dev.get("soft") == "blocked":
            fix = Fix("wifi_on" if kind == "wlan" else "bluetooth_on",
                      label=_("Turn {name} on").format(name=name))
            found.append(Finding(
                "radios", ERROR if kind == "wlan" else INFO,
                _("{name} is turned off (airplane mode)").format(name=name),
                _("The radio is blocked by software (rfkill). Some laptops do this when the lid "
                  "is closed and opened quickly or when a key is pressed by accident."),
                [fix]))
        else:
            found.append(Finding("radios", OK, _("{name} radio on").format(name=name)))
    return found


def check_radios() -> list[Finding]:
    text = _run(["rfkill", "-J"])
    if text is None:
        return []
    return radios_findings(json.loads(text))


def radio_on(kind: str) -> str | None:
    """Unblock Wi-Fi (through NetworkManager if present) or Bluetooth."""
    if kind == "wlan" and shutil.which("nmcli"):
        args = ["nmcli", "radio", "wifi", "on"]
    else:
        args = ["rfkill", "unblock", "wlan" if kind == "wlan" else "bluetooth"]
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return None if out.returncode == 0 else (out.stderr.strip() or "failed")


def network_findings(state: str, connections: list[tuple[str, str, str]]) -> list[Finding]:
    """``state`` from ``nmcli -t -f STATE g``; connections (device, type, name) that are up."""
    state = state.strip()
    names = ", ".join(f"{name} ({dev})" for dev, _kind, name in connections)
    if state == "connected":
        return [Finding("network", OK, _("Connected to the internet: {names}").format(names=names or "—"))]
    if state.startswith("connected"):  # connected (site only) / (local only)
        return [Finding("network", WARN, _("Connected without internet access: {names}").format(names=names or "—"),
                        _("The network works but the internet can't be reached (router, captive portal or DNS)."))]
    if state in ("connecting",):
        return [Finding("network", INFO, _("Connecting to the network…"))]
    return [Finding("network", WARN, _("Not connected to any network"))]


def check_network() -> list[Finding]:
    if not shutil.which("nmcli"):
        return []
    state = _run(["nmcli", "-t", "-f", "STATE", "general"])
    if state is None:
        return [Finding("network", UNKNOWN, _("Couldn't ask NetworkManager"))]
    conns = []
    for line in (_run(["nmcli", "-t", "-f", "DEVICE,TYPE,NAME", "connection", "show", "--active"]) or "").splitlines():
        parts = re.split(r"(?<!\\):", line)
        if len(parts) >= 3 and parts[1] in ("802-11-wireless", "802-3-ethernet", "wifi", "ethernet", "gsm", "vpn",
                                             "wireguard"):
            conns.append((parts[0], parts[1], parts[2].replace("\\:", ":")))
    return network_findings(state, conns)


# ----------------------------------------------------------------------
# Suspend, GPU and kernel
# ----------------------------------------------------------------------

_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")


def _stamp(line: str) -> datetime | None:
    m = _STAMP.match(line)
    return datetime.fromisoformat(m.group(1)) if m else None


def suspend_findings(lines: list[str]) -> list[Finding]:
    """Journal lines (``-o short-iso``) with suspend entry/exit and lid events."""
    entry = exit_ = None
    for line in lines:
        if "PM: suspend entry" in line:
            entry, exit_ = _stamp(line), None
        elif "PM: suspend exit" in line and entry is not None:
            exit_ = _stamp(line)
    if entry is None:
        return [Finding("suspend", OK, _("No suspend since the computer started"))]
    if exit_ is None:
        return [Finding("suspend", WARN, _("The last suspend ({time}) has no wake-up record").format(
            time=_hhmm(entry)), _("It may have failed to wake up properly."))]
    return [Finding("suspend", OK, _("Last suspend: {start} → {end} ({duration})").format(
        start=_hhmm(entry), end=_hhmm(exit_), duration=_duration((exit_ - entry).total_seconds())))]


_GPU_PATTERNS = (
    (re.compile(r"nvidia-drm.*Flip event timeout"), "NVIDIA: flip event timeout"),
    (re.compile(r"NVRM: Xid"), "NVIDIA: Xid"),
    (re.compile(r"amdgpu.*(ring .* timeout|GPU reset)"), "AMD: GPU timeout/reset"),
    (re.compile(r"i915.*(GPU HANG|reset)"), "Intel: GPU hang"),
)


def gpu_findings(kernel_err_lines: list[str]) -> list[Finding]:
    counts: dict[str, tuple[int, datetime | None]] = {}
    for line in kernel_err_lines:
        for rx, label in _GPU_PATTERNS:
            if rx.search(line):
                n, _last = counts.get(label, (0, None))
                counts[label] = (n + 1, _stamp(line))
    if not counts:
        return [Finding("gpu", OK, _("No graphics driver errors since the computer started"))]
    found = []
    for label, (n, last) in counts.items():
        detail = ""
        if "flip" in label.lower():
            detail = _("The driver didn't finish showing a frame, usually when screens turn off or on "
                       "(idle, suspend). A screen can stay black afterwards: \"Turn screens on\" fixes it.")
        found.append(Finding(
            "gpu", WARN,
            _("{error}: {n} times since the computer started (last at {time})").format(
                error=label, n=n, time=_hhmm(last) if last else "?"),
            detail, [Fix("screens_on", label=_("Turn screens on"))] if "flip" in label.lower() else []))
    return found


def _journal(args: list[str]) -> list[str]:
    text = _run(["journalctl", "-b", "--no-pager", "-o", "short-iso", *args], timeout=15)
    return text.splitlines() if text else []


def check_suspend() -> list[Finding]:
    return suspend_findings(_journal(["-k", "-g", "PM: suspend (entry|exit)"]))


def check_gpu() -> list[Finding]:
    return gpu_findings(_journal(["-k", "-p", "err"]))


def check_reboot() -> list[Finding]:
    from waybar_toolkit.system.backend import kernel_status

    status = kernel_status()
    if status.reboot_required:
        return [Finding("system", WARN, _("Restart pending"),
                        _("The kernel was updated ({running} is still running): new drivers and USB "
                          "devices may not work until you restart.").format(running=status.running))]
    return [Finding("system", OK, _("No restart pending"))]


# ----------------------------------------------------------------------
# systemd units
# ----------------------------------------------------------------------


def parse_failed(text: str) -> list[str]:
    """Unit names from ``systemctl --failed --no-legend --plain``."""
    units = []
    for line in text.splitlines():
        parts = line.split()
        if parts:
            units.append(parts[0].lstrip("●"))
    return [u for u in units if u]


def _running_commands(proc_root: str = "/proc") -> set[str]:
    names = set()
    for pid in os.listdir(proc_root):
        if pid.isdigit():
            try:
                with open(f"{proc_root}/{pid}/comm") as f:
                    names.add(f.read().strip())
            except OSError:
                pass
    return names


def unit_findings(system: list[str], user: list[str], running: set[str]) -> list[Finding]:
    found = []
    for unit in user:
        base = unit.rsplit(".", 1)[0]
        if base in running:
            found.append(Finding(
                "units", INFO,
                _("{unit} failed, but {name} is running").format(unit=unit, name=base),
                _("It was probably started twice (by Hyprland and by systemd) and the second copy "
                  "stopped. Nothing is broken; clearing it removes the error."),
                [Fix("reset_failed", unit, _("Clear"))]))
        else:
            found.append(Finding(
                "units", ERROR, _("User service failed: {unit}").format(unit=unit),
                _("See why with the command below; Restart tries again."),
                [Fix("restart_user", unit, _("Restart"))],
                command=f"journalctl --user -u {unit} -b -n 30"))
    for unit in system:
        found.append(Finding(
            "units", ERROR, _("System service failed: {unit}").format(unit=unit),
            _("Needs administrator rights. See why, then restart it:"),
            command=f"journalctl -u {unit} -b -n 30; sudo systemctl restart {unit}"))
    if not found:
        found.append(Finding("units", OK, _("No failed services")))
    return found


def check_units() -> list[Finding]:
    system = parse_failed(_run(["systemctl", "--failed", "--no-legend", "--plain"]) or "")
    user = parse_failed(_run(["systemctl", "--user", "--failed", "--no-legend", "--plain"]) or "")
    return unit_findings(system, user, _running_commands())


def user_unit(action: str, unit: str) -> str | None:
    args = ["systemctl", "--user", "reset-failed", unit] if action == "reset_failed" else \
        ["systemctl", "--user", "restart", unit]
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return None if out.returncode == 0 else (out.stderr.strip() or "failed")


# ----------------------------------------------------------------------
# Session programs
# ----------------------------------------------------------------------

# (label, process names, command to start it, config that means "you use it")
SESSION_PROGRAMS = (
    ("Waybar", ("waybar",), "waybar", "waybar"),
    ("hypridle", ("hypridle",), "hypridle", "hypr/hypridle.conf"),
    ("hyprpaper", ("hyprpaper",), "hyprpaper", "hypr/hyprpaper.conf"),
    ("xdg-desktop-portal-hyprland", ("xdg-desktop-portal-hyprland", "xdg-desktop-por"), "", ""),
)


# Other programs that draw the wallpaper: with one of these, hyprpaper must
# not be reported as missing (starting it would cover them).
OTHER_WALLPAPER_PROGRAMS = {
    "awww-daemon": "awww", "swww-daemon": "swww", "swaybg": "swaybg",
    "wpaperd": "wpaperd", "mpvpaper": "mpvpaper",
}


def session_programs(
    running: set[str], awww_set_up: bool
) -> list[tuple[str, tuple[str, ...], str, str]]:
    """:data:`SESSION_PROGRAMS` with hyprpaper swapped for what draws the wallpaper."""
    other = next((p for p in OTHER_WALLPAPER_PROGRAMS if p in running), None)
    if other is None and awww_set_up and "hyprpaper" not in running:
        other = "awww-daemon"
    if other is None:
        return list(SESSION_PROGRAMS)
    return [
        (OTHER_WALLPAPER_PROGRAMS[other], (other,), other, "") if p[0] == "hyprpaper" else p
        for p in SESSION_PROGRAMS
    ]


def session_findings(
    running: set[str], config_home: Path, notifications_owner: str | None,
    awww_set_up: bool = False,
) -> list[Finding]:
    found = []
    ok = []
    for label, names, start, config in session_programs(running, awww_set_up):
        if config and not (config_home / config).exists():
            continue  # not something this user set up
        if any(n in running for n in names):
            ok.append(label)
            continue
        fixes = [Fix("start", start, _("Start"))] if start else []
        found.append(Finding("session", WARN, _("{name} isn't running").format(name=label), "", fixes))
    if notifications_owner:
        ok.append(_("notifications ({name})").format(name=notifications_owner))
    else:
        found.append(Finding("session", WARN, _("No notification daemon"),
                             _("Apps can't show notifications. Start mako, swaync or dunst.")))
    if ok:
        found.append(Finding("session", OK, _("Running: {names}").format(names=", ".join(ok))))
    return found


def _notifications_owner() -> str | None:
    text = _run(["busctl", "--user", "status", "org.freedesktop.Notifications"], timeout=3)
    if not text:
        return None
    m = re.search(r"^Comm=(.+)$", text, re.M)
    return m.group(1).strip() if m else "?"


def check_session() -> list[Finding]:
    from waybar_toolkit.wallpapers.backend import awww_set_up

    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return session_findings(
        _running_commands(), config_home, _notifications_owner(), awww_set_up()
    )


def start_program(command: str) -> str | None:
    """Start through Hyprland so it outlives this app."""
    return dispatch(f'hl.dsp.exec_cmd("{command}")', ["exec", command])


# ----------------------------------------------------------------------
# Disk space
# ----------------------------------------------------------------------


def disk_findings(usage: list[tuple[str, int, int]]) -> list[Finding]:
    """(mountpoint, total bytes, free bytes) per filesystem."""
    from waybar_toolkit.system.backend import human_size

    found = []
    seen: set[tuple[int, int]] = set()
    for mount, total, free in usage:
        if total <= 0 or (total, free) in seen:
            continue
        seen.add((total, free))
        pct = free * 100 / total
        if pct < 5 or free < 2 * 1024**3:
            level = ERROR
        elif pct < 10:
            level = WARN
        else:
            continue
        found.append(Finding("disk", level, _("Little free space on {mount}: {free} ({pct:.0f} %)").format(
            mount=mount, free=human_size(free), pct=pct),
            _("When it fills up, apps can fail to save and updates can break.")))
    if not found:
        found.append(Finding("disk", OK, _("Enough free disk space")))
    return found


def check_disk() -> list[Finding]:
    usage = []
    for mount in ("/", str(Path.home())):
        try:
            st = os.statvfs(mount)
        except OSError:
            continue
        usage.append((mount, st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize))
    return disk_findings(usage)


# ----------------------------------------------------------------------
# All together
# ----------------------------------------------------------------------

CHECKS = (check_screens, check_radios, check_network, check_suspend, check_gpu,
          check_units, check_session, check_disk, check_reboot)


def run_all() -> list[Finding]:
    found: list[Finding] = []
    for check in CHECKS:
        try:
            found += check()
        except Exception as exc:  # noqa: BLE001 - one broken check mustn't hide the rest
            found.append(Finding(check.__name__.removeprefix("check_"), UNKNOWN,
                                 _("This check failed: {error}").format(error=exc)))
    found.sort(key=lambda f: SEVERITY[f.level])
    return found


def apply_fix(fix: Fix) -> str | None:
    if fix.action == "screens_on":
        return screens_on()
    if fix.action == "wifi_on":
        return radio_on("wlan")
    if fix.action == "bluetooth_on":
        return radio_on("bluetooth")
    if fix.action in ("reset_failed", "restart_user"):
        return user_unit(fix.action, fix.arg)
    if fix.action == "start":
        return start_program(fix.arg)
    return f"unknown fix {fix.action}"


def report(findings: list[Finding]) -> str:
    """Plain-text summary to paste somewhere."""
    marks = {OK: "✔", INFO: "ℹ", WARN: "⚠", ERROR: "✘", UNKNOWN: "?"}
    lines = [f"waybar-toolkit — {_('Diagnostics')} — {datetime.now():%Y-%m-%d %H:%M}", ""]
    for f in findings:
        lines.append(f"{marks[f.level]} {f.title}")
        if f.detail:
            lines.append(f"    {f.detail}")
        if f.command:
            lines.append(f"    $ {f.command}")
    return "\n".join(lines) + "\n"
