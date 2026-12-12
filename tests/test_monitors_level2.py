from __future__ import annotations

from pathlib import Path

from waybar_toolkit.monitors import autoprofile as ap
from waybar_toolkit.monitors import workspaces as ws
from waybar_toolkit.utils.hypr_include import append_include, ensure_include

DOCKED = [
    {"name": "HDMI-A-1", "width": 1920, "height": 1080, "refresh_rate": 60.0, "x": 0, "y": 0,
     "scale": 1.25, "transform": 0},
    {"name": "eDP-1", "width": 1920, "height": 1080, "refresh_rate": 60.0, "x": 1536, "y": 0,
     "scale": 1.0, "transform": 0},
]
LAPTOP = [
    {"name": "eDP-1", "width": 1920, "height": 1080, "refresh_rate": 60.0, "x": 0, "y": 0,
     "scale": 1.5, "transform": 0},
]


# ---------------------------------------------------------------- includes

def test_append_include_once() -> None:
    text = append_include("local x = 1\n", "mod_a", "Saved by X")
    assert text == 'local x = 1\n\n-- Saved by X\npcall(require, "mod_a")\n'
    assert append_include(text, "mod_a", "Saved by X") is None
    assert append_include("", "mod_a", "c") == '-- c\npcall(require, "mod_a")\n'


def test_ensure_include_backs_up(tmp_path: Path) -> None:
    main = tmp_path / "hyprland.lua"
    main.write_text("local x = 1\n")
    backup = ensure_include(tmp_path, "mod_a", "c")
    assert backup is not None and backup.read_text() == "local x = 1\n"
    assert 'pcall(require, "mod_a")' in main.read_text()
    assert ensure_include(tmp_path, "mod_a", "c") is None


# -------------------------------------------------------------- workspaces

def test_workspace_rules_and_defaults() -> None:
    assignment = {1: "HDMI-A-1", 2: "HDMI-A-1", 6: "eDP-1", 7: "eDP-1"}
    assert ws.defaults(assignment) == {"HDMI-A-1": 1, "eDP-1": 6}
    assert ws.rule_calls(assignment) == [
        'hl.workspace_rule({ workspace = "1", monitor = "HDMI-A-1", default = true })',
        'hl.workspace_rule({ workspace = "2", monitor = "HDMI-A-1" })',
        'hl.workspace_rule({ workspace = "6", monitor = "eDP-1", default = true })',
        'hl.workspace_rule({ workspace = "7", monitor = "eDP-1" })',
    ]


def test_workspaces_round_trip_and_save(tmp_path: Path) -> None:
    (tmp_path / "hyprland.lua").write_text("-- cfg\n")
    assignment = {3: "eDP-1", 1: "HDMI-A-1"}
    assert ws.parse(ws.render(assignment)) == assignment
    assert ws.parse("garbage") == {}
    result = ws.save(assignment, tmp_path)
    assert result.backup is not None
    assert ws.load(tmp_path) == assignment
    assert 'pcall(require, "waybar_toolkit_workspaces")' in (tmp_path / "hyprland.lua").read_text()
    assert ws.save({}, tmp_path).backup is None  # include already there
    assert ws.load(tmp_path) == {}


def test_moves_only_existing_misplaced_workspaces() -> None:
    assignment = {1: "HDMI-A-1", 2: "HDMI-A-1", 7: "eDP-1", 9: "eDP-1"}
    current = {1: "HDMI-A-1", 2: "eDP-1", 7: "eDP-1"}
    assert ws.moves(assignment, current) == [(2, "HDMI-A-1")]
    lua = ws.live_lua(assignment, current)
    assert lua.endswith(
        'hl.dispatch(hl.dsp.workspace.move({ workspace = "2", monitor = "HDMI-A-1" }))'
    )
    assert ws.live_lua({}, current) == ""


# ------------------------------------------------------------ autoprofiles

def test_monitor_spec() -> None:
    assert ap.monitor_spec(DOCKED[0]) == (
        '{ output = "HDMI-A-1", mode = "1920x1080@60", position = "0x0", scale = 1.25, transform = 0 }'
    )
    assert "scale = 1," in ap.monitor_spec(DOCKED[1])


def test_render_data_keeps_only_existing_enabled_profiles() -> None:
    profiles = {"Docked": DOCKED, "Laptop": LAPTOP}
    text = ap.render_data(["Laptop", "Gone", "Docked"], profiles)
    assert ap.parse_enabled(text) == ["Laptop", "Docked"]
    assert '{ name = "Docked", outputs = { "HDMI-A-1", "eDP-1" }, monitors = {' in text
    assert text.rstrip().endswith("}")
    assert ap.parse_enabled(ap.render_data([], profiles)) == []


def test_matching_is_exact_set() -> None:
    profiles = {"Docked": DOCKED, "Laptop": LAPTOP}
    enabled = ["Docked", "Laptop"]
    assert ap.matching(enabled, profiles, ["eDP-1", "HDMI-A-1"]) == "Docked"
    assert ap.matching(enabled, profiles, ["eDP-1"]) == "Laptop"
    assert ap.matching(enabled, profiles, ["eDP-1", "DP-2"]) is None
    assert ap.matching(["Laptop"], profiles, ["eDP-1", "HDMI-A-1"]) is None


def test_handler_registers_events_and_reads_data(tmp_path: Path) -> None:
    handler = ap.render_handler(tmp_path / "data.lua")
    assert 'hl.on("monitor.added"' in handler and 'hl.on("monitor.removed"' in handler
    assert 'pcall(dofile, __wbt_data)' in handler
    assert str(tmp_path / "data.lua") in handler
    assert '"FALLBACK"' in handler


def test_eval_argument_never_looks_like_an_option(tmp_path: Path) -> None:
    arg = ap.eval_argument(ap.render_handler(tmp_path / "d.lua"))
    assert not arg.startswith("-")
    assert ap.eval_argument("hl.monitor({})") == "hl.monitor({})"


def test_autoprofile_save(tmp_path: Path) -> None:
    (tmp_path / "hyprland.lua").write_text("-- cfg\n")
    new, backup = ap.save(["Docked"], {"Docked": DOCKED}, tmp_path)
    assert new and backup is not None
    assert ap.load_enabled(tmp_path) == ["Docked"]
    new, backup = ap.save([], {"Docked": DOCKED}, tmp_path)
    assert not new and backup is None
    assert ap.load_enabled(tmp_path) == []


def test_generated_lua_compiles(tmp_path: Path) -> None:
    import shutil
    import subprocess

    import pytest

    luac = shutil.which("luac")
    if luac is None:
        pytest.skip("luac not installed")
    files = {
        "ws.lua": ws.render({1: "HDMI-A-1", 6: "eDP-1"}),
        "ws_live.lua": ws.live_lua({1: "HDMI-A-1"}, {1: "eDP-1"}),
        "data.lua": ap.render_data(["Docked", "Laptop"], {"Docked": DOCKED, "Laptop": LAPTOP}),
        "handler.lua": ap.render_handler(tmp_path / "data.lua"),
    }
    for name, text in files.items():
        path = tmp_path / name
        path.write_text(text)
        result = subprocess.run([luac, "-p", str(path)], capture_output=True, text=True)
        assert result.returncode == 0, f"{name}: {result.stderr}"
