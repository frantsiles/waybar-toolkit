"""Tests for saving the monitor layout to Hyprland's Lua config."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from waybar_toolkit.monitors.backend import Monitor
from waybar_toolkit.monitors.persist import (
    INCLUDE_LINE,
    add_include,
    make_permanent,
    render_monitors_lua,
)

CONFIG = """local c = require("mocha")

------------------
---- MONITORS ----
------------------
hl.monitor({ output = "eDP-1", mode = "preferred", position = "0x0", scale = 1.5 })
-- external
hl.monitor({ output = "", mode = "preferred", position = "auto", scale = "auto" })

---------------------
local terminal = "kitty"
"""


def _mon(name: str = "eDP-1", scale: float = 1.25, enabled: bool = True) -> Monitor:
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
        x=0,
        y=0,
        scale=scale,
        transform=0,
        enabled=enabled,
    )


def test_render_writes_enabled_monitors() -> None:
    text = render_monitors_lua([_mon(), _mon("DP-1", enabled=False)])
    assert (
        'hl.monitor({ output = "eDP-1", mode = "1920x1080@60", '
        'position = "0x0", scale = 1.25, transform = 0 })'
    ) in text
    assert 'output = "DP-1"' not in text


def test_include_goes_after_last_monitor_call() -> None:
    lines = add_include(CONFIG).splitlines()
    idx = lines.index(INCLUDE_LINE)
    assert lines[idx - 2].startswith('hl.monitor({ output = ""')
    assert lines[idx + 1] == ""  # rest of the file untouched
    assert add_include(CONFIG).endswith('local terminal = "kitty"\n')


def test_include_handles_multiline_call() -> None:
    text = 'hl.monitor({\n  output = "eDP-1",\n  scale = 1.5,\n})\nlocal x = 1\n'
    lines = add_include(text).splitlines()
    assert lines.index(INCLUDE_LINE) == 5
    assert lines[-1] == "local x = 1"


def test_include_without_monitor_calls_appends() -> None:
    assert add_include("local x = 1\n").splitlines()[-1] == INCLUDE_LINE


def test_include_is_idempotent() -> None:
    assert add_include(add_include(CONFIG)) is None


def test_make_permanent_first_time_backs_up_and_includes(tmp_path: Path) -> None:
    main = tmp_path / "hyprland.lua"
    main.write_text(CONFIG, encoding="utf-8")

    result = make_permanent([_mon()], tmp_path)

    assert result.include_added
    assert result.backup is not None
    assert result.backup.read_text(encoding="utf-8") == CONFIG
    assert INCLUDE_LINE in main.read_text(encoding="utf-8")
    assert "scale = 1.25" in (tmp_path / "waybar_toolkit_monitors.lua").read_text(
        encoding="utf-8"
    )

    # Second time: only the monitors file changes, no new backup.
    again = make_permanent([_mon(scale=1.0)], tmp_path)
    assert not again.include_added and again.backup is None
    assert main.read_text(encoding="utf-8").count(INCLUDE_LINE) == 1
    assert "scale = 1.0" in again.monitors_file.read_text(encoding="utf-8")


def test_make_permanent_keeps_symlinked_config(tmp_path: Path) -> None:
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    real = dotfiles / "hyprland.lua"
    real.write_text(CONFIG, encoding="utf-8")
    hypr = tmp_path / "hypr"
    hypr.mkdir()
    (hypr / "hyprland.lua").symlink_to(real)

    result = make_permanent([_mon()], hypr)

    assert (hypr / "hyprland.lua").is_symlink()
    assert INCLUDE_LINE in real.read_text(encoding="utf-8")
    assert result.backup is not None and result.backup.parent == dotfiles
    assert (os.stat(result.monitors_file).st_mode & 0o777) == 0o644


def test_make_permanent_requires_lua_config(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        make_permanent([_mon()], tmp_path)
