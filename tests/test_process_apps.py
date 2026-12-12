from __future__ import annotations

import os
import subprocess
import sys

from waybar_toolkit.processes import apps
from waybar_toolkit.processes.backend import ProcessInfo


def P(pid: int, ppid: int, cpu: float = 0.0, name: str = "p") -> ProcessInfo:
    return ProcessInfo(pid, ppid, name, "u", "S", cpu, 1.0, 1000, 1, name)


PROCS = [
    P(1, 0), P(2, 0), P(3, 2, name="kworker"),
    P(100, 1, 1.0, "edge"), P(101, 100, 5.0, "renderer"), P(102, 101, 2.0, "gpu"),
    P(200, 1, 0.5, "kitty"), P(201, 200, 0.0, "bash"), P(202, 201, 3.0, "pavucontrol"),
    P(300, 1, 9.0, "orphan"),
]
CLIENTS = [
    {"pid": 100, "class": "microsoft-edge", "title": "A", "address": "0x1", "workspace": {"id": 2, "name": "2"}},
    {"pid": 100, "class": "microsoft-edge", "title": "B", "address": "0x2", "workspace": {"id": 3, "name": "3"}},
    {"pid": 200, "class": "kitty", "title": "zsh", "address": "0x3", "workspace": {"id": 1, "name": "1"}},
    {"pid": 202, "class": "pavucontrol", "title": "Volume", "address": "0x4", "workspace": {"id": 1, "name": "1"}},
    {"pid": 999, "class": "gone", "title": "x", "address": "0x5", "workspace": {"id": 1, "name": "1"}},
    {"pid": -1, "class": "xwayland?", "title": "", "address": "0x6", "workspace": {}},
]


def test_kernel_threads() -> None:
    assert [p.pid for p in PROCS if apps.is_kernel_thread(p)] == [2, 3]


def test_group_by_app() -> None:
    groups = apps.group_by_app(PROCS, CLIENTS)
    assert [g.app_class for g in groups] == ["microsoft-edge", "pavucontrol", "kitty"]
    edge, pavu, kitty = groups
    assert [p.pid for p in edge.processes] == [100, 101, 102]  # owner first, then by CPU
    assert edge.total_cpu == 8.0 and edge.total_rss_kb == 3000
    assert [w.title for w in edge.windows] == ["A", "B"] and edge.workspaces == ["2", "3"]
    # A GUI app started from a terminal is its own app, not part of the terminal
    assert [p.pid for p in kitty.processes] == [200, 201]
    assert [p.pid for p in pavu.processes] == [202]
    assert apps.group_by_app(PROCS, []) == []


def test_group_by_app_survives_ppid_cycle() -> None:
    procs = [P(10, 11), P(11, 10), P(12, 1)]
    groups = apps.group_by_app(procs, [{"pid": 12, "class": "x", "address": "0x1", "workspace": {"name": "1"}}])
    assert [p.pid for g in groups for p in g.processes] == [12]


def test_dispatch_falls_back_to_classic(monkeypatch) -> None:
    calls = []

    def fake_run(cmd, **_kw):
        calls.append(cmd)
        lua = "hl.dsp" in cmd[2]
        return subprocess.CompletedProcess(cmd, 0, "error: 3 lua" if lua else "ok", "")

    monkeypatch.setattr(apps.subprocess, "run", fake_run)
    assert apps.focus_window("0xab") is None
    assert calls[1] == ["hyprctl", "dispatch", "focuswindow", "address:0xab"]


def test_dispatch_reports_missing_window(monkeypatch) -> None:
    monkeypatch.setattr(apps.subprocess, "run", lambda cmd, **_kw: subprocess.CompletedProcess(
        cmd, 0, "warning: =[C]:-1: hl.focus: window not found\n", ""))
    assert "not found" in apps.close_window("0x1")


def test_nice_and_affinity_on_child() -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        start = apps.get_nice(child.pid)
        assert apps.set_nice(child.pid, min(19, start + 5)) is None
        assert apps.get_nice(child.pid) == min(19, start + 5)
        if os.geteuid() != 0:
            assert apps.set_nice(child.pid, start) == "permission"  # raising priority needs root
        cpus = apps.get_affinity(child.pid)
        first = min(cpus)
        assert apps.set_affinity(child.pid, {first}) is None
        assert apps.get_affinity(child.pid) == {first}
        assert apps.set_affinity(child.pid, set()) == "empty"
    finally:
        child.kill()
        child.wait()
    assert apps.get_nice(child.pid) is None
