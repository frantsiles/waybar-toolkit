"""Hyprland windows ↔ processes, and per-process tuning (no GTK import).

- :func:`group_by_app` puts every process under the nearest ancestor that
  owns a window (from ``hyprctl clients -j``), so a browser's renderers or
  a terminal's shell count towards that app.
- :func:`focus_window` / :func:`close_window` use the Lua dispatcher syntax
  (Hyprland ≥ 0.55 with ``hyprland.lua``) and fall back to the classic one.
- Nice value and CPU affinity wrappers return an error text instead of
  raising, so the page can show it.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field

from waybar_toolkit.processes.backend import ProcessInfo

KTHREADD_PID = 2


def is_kernel_thread(proc: ProcessInfo) -> bool:
    """kthreadd and everything it spawns (kworker, ksoftirqd, …)."""
    return proc.pid == KTHREADD_PID or proc.ppid == KTHREADD_PID


@dataclass
class Window:
    address: str
    title: str
    workspace: str


@dataclass
class AppGroup:
    """One app: the process owning windows, plus its descendants."""

    pid: int
    app_class: str
    windows: list[Window] = field(default_factory=list)
    processes: list[ProcessInfo] = field(default_factory=list)

    @property
    def total_cpu(self) -> float:
        return round(sum(p.cpu_percent for p in self.processes), 1)

    @property
    def total_mem(self) -> float:
        return round(sum(p.mem_percent for p in self.processes), 1)

    @property
    def total_rss_kb(self) -> int:
        return sum(p.mem_rss_kb for p in self.processes)

    @property
    def workspaces(self) -> list[str]:
        return list(dict.fromkeys(w.workspace for w in self.windows))


def read_clients() -> list[dict]:
    """``hyprctl clients -j``, or [] when Hyprland isn't reachable."""
    try:
        out = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=3)
        data = json.loads(out.stdout) if out.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    return data if isinstance(data, list) else []


def group_by_app(procs: list[ProcessInfo], clients: list[dict]) -> list[AppGroup]:
    """Apps sorted by CPU, each with its processes (owner first)."""
    groups: dict[int, AppGroup] = {}
    for c in clients:
        pid = c.get("pid")
        if not isinstance(pid, int) or pid <= 0:
            continue
        group = groups.setdefault(pid, AppGroup(pid, c.get("class") or c.get("initialClass") or "?"))
        ws = c.get("workspace") or {}
        group.windows.append(Window(str(c.get("address", "")), str(c.get("title", "")),
                                    str(ws.get("name", ws.get("id", "")))))
    if not groups:
        return []
    parent = {p.pid: p.ppid for p in procs}

    def owner(pid: int) -> int | None:
        seen = set()
        while pid > 1 and pid not in seen:
            if pid in groups:
                return pid
            seen.add(pid)
            pid = parent.get(pid, 0)
        return None

    for p in procs:
        o = owner(p.pid)
        if o is not None:
            groups[o].processes.append(p)
    for g in groups.values():
        g.processes.sort(key=lambda p: (p.pid != g.pid, -p.cpu_percent, p.pid))
    result = [g for g in groups.values() if g.processes]
    result.sort(key=lambda g: (-g.total_cpu, g.app_class.lower()))
    return result


# ----------------------------------------------------------------------
# Window actions
# ----------------------------------------------------------------------


def _dispatch(lua: str, classic: list[str]) -> str | None:
    """Run a dispatcher; None on success, else the error text."""
    try:
        out = subprocess.run(["hyprctl", "dispatch", lua], capture_output=True, text=True, timeout=3)
        text = (out.stdout + out.stderr).strip()
        if out.returncode == 0 and text.startswith("ok"):
            return None
        if "warning" in text and "not found" in text:
            return text.splitlines()[0]
        out = subprocess.run(["hyprctl", "dispatch", *classic], capture_output=True, text=True, timeout=3)
        text = (out.stdout + out.stderr).strip()
        return None if out.returncode == 0 and text.startswith("ok") else (text or "hyprctl failed")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)


def focus_window(address: str) -> str | None:
    return _dispatch(f'hl.dsp.focus({{ window = "address:{address}" }})', ["focuswindow", f"address:{address}"])


def close_window(address: str) -> str | None:
    """Ask the window to close (the app may show "save changes?")."""
    return _dispatch(f'hl.dsp.window.close({{ window = "address:{address}" }})',
                     ["closewindow", f"address:{address}"])


# ----------------------------------------------------------------------
# Priority and CPU affinity
# ----------------------------------------------------------------------

NICE_MIN, NICE_MAX = -20, 19


def get_nice(pid: int) -> int | None:
    try:
        return os.getpriority(os.PRIO_PROCESS, pid)
    except OSError:
        return None


def set_nice(pid: int, value: int) -> str | None:
    """None on success; lowering the nice value needs root (EACCES)."""
    value = max(NICE_MIN, min(NICE_MAX, value))
    try:
        os.setpriority(os.PRIO_PROCESS, pid, value)
    except PermissionError:
        return "permission"
    except OSError as exc:
        return exc.strerror or str(exc)
    return None


def get_affinity(pid: int) -> set[int] | None:
    try:
        return set(os.sched_getaffinity(pid))
    except OSError:
        return None


def set_affinity(pid: int, cpus: set[int]) -> str | None:
    if not cpus:
        return "empty"
    try:
        os.sched_setaffinity(pid, cpus)
    except PermissionError:
        return "permission"
    except OSError as exc:
        return exc.strerror or str(exc)
    return None
