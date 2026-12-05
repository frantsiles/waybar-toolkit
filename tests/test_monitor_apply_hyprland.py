"""Tests for building and checking hyprctl monitor requests."""

from __future__ import annotations

import pytest

from waybar_toolkit.monitors import backend
from waybar_toolkit.monitors.backend import (
    Monitor,
    MonitorApplyError,
    apply_all_hyprland,
    apply_monitor_hyprland,
    hyprland_uses_lua_config,
)


def _mon(name: str = "eDP-1", scale: float = 1.0, x: int = 0) -> Monitor:
    return Monitor(
        name=name,
        description="",
        make="",
        model="",
        serial="",
        width=1920,
        height=1080,
        physical_width=0,
        physical_height=0,
        refresh_rate=60.008,
        x=x,
        y=0,
        scale=scale,
        transform=0,
        enabled=True,
    )


class _FakeRun:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str], timeout: int = 5) -> str:
        self.calls.append(cmd)
        return self.reply


def test_lua_batch_uses_eval_hl_monitor(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRun("ok\n\nok\n")
    monkeypatch.setattr(backend, "_run", fake)
    apply_all_hyprland([_mon(scale=1.0), _mon("DP-1", 1.25, 1920)], lua=True)
    assert fake.calls == [
        [
            "hyprctl",
            "--batch",
            'eval hl.monitor({ output = "eDP-1", mode = "1920x1080@60", '
            'position = "0x0", scale = 1.0, transform = 0 });'
            'eval hl.monitor({ output = "DP-1", mode = "1920x1080@60", '
            'position = "1920x0", scale = 1.25, transform = 0 })',
        ]
    ]


def test_legacy_single_apply_uses_keyword(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRun("ok")
    monkeypatch.setattr(backend, "_run", fake)
    apply_monitor_hyprland(_mon(scale=1.5))
    assert fake.calls == [
        ["hyprctl", "keyword", "monitor", "eDP-1,1920x1080@60,0x0,1.5,transform,0"]
    ]


@pytest.mark.parametrize(
    "reply",
    [
        "unknown request",  # keyword on a Lua-config Hyprland (the reported bug)
        "ok\n\nerror: 3 [string \"hl.monitor(\"]:1: '}' expected",
    ],
)
def test_rejected_reply_raises(monkeypatch: pytest.MonkeyPatch, reply: str) -> None:
    monkeypatch.setattr(backend, "_run", _FakeRun(reply))
    with pytest.raises(MonitorApplyError):
        apply_all_hyprland([_mon()], lua=False)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("configProvider: lua\nbackend: drm\n", True),
        ("configProvider: hyprlang\n", False),
        ("unknown request", False),
    ],
)
def test_detects_lua_config(
    monkeypatch: pytest.MonkeyPatch, status: str, expected: bool
) -> None:
    monkeypatch.setattr(backend, "_run", _FakeRun(status))
    assert hyprland_uses_lua_config() is expected
