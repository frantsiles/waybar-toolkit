from __future__ import annotations

from pathlib import Path

import pytest

from waybar_toolkit.startup import backend as sb

LUA = '''local c = require("mocha")

hl.on("hyprland.start", function()
    hl.exec_cmd("hyprpaper")
    hl.exec_cmd("waybar")
    -- hl.exec_cmd("swaync")
    hl.exec_cmd("wl-paste --type text --watch cliphist store")
    hl.exec_cmd(terminal)
    hl.exec_cmd("notify-send \\"hi there\\"")
end)

hl.bind("SUPER + Q", hl.dsp.exec_cmd("kitty"))
'''

CONF = """monitor = , preferred, auto, 1
exec-once = waybar
# exec-once = swaync
exec-once = hypridle
bind = SUPER, Q, exec, kitty
"""


def test_parse_lua_block_only() -> None:
    auto = sb.parse(LUA)
    assert auto.fmt == sb.LUA
    assert [e.label for e in auto.entries] == [
        "hyprpaper", "waybar", "swaync",
        "wl-paste --type text --watch cliphist store", "terminal", 'notify-send "hi there"',
    ]
    assert [e.enabled for e in auto.entries] == [True, True, False, True, True, True]
    assert auto.entries[4].command is None  # a variable, not a literal
    assert auto.indent == "    "
    assert LUA.split("\n")[auto.insert_at] == "end)"


def test_toggle_remove_add_round_trip() -> None:
    auto = sb.parse(LUA)
    waybar, swaync = auto.entries[1], auto.entries[2]
    text = sb.set_enabled(LUA, waybar, False)
    assert '    -- hl.exec_cmd("waybar")' in text
    text = sb.set_enabled(text, swaync, True)
    assert '    hl.exec_cmd("swaync")' in text
    text = sb.add(text, 'kitty --title "Hola mundo"')
    assert '    hl.exec_cmd("kitty --title \\"Hola mundo\\"")\nend)' in text
    added = sb.parse(text).entries[-1]
    assert added.command == 'kitty --title "Hola mundo"'
    text = sb.remove(text, added)
    assert sb.set_enabled(sb.set_enabled(text, swaync, False), waybar, True) == LUA
    # The keybind's exec_cmd outside the block is never touched
    assert 'hl.bind("SUPER + Q", hl.dsp.exec_cmd("kitty"))' in text


def test_add_creates_block_when_missing() -> None:
    text = sb.add('local x = 1\n', "waybar")
    assert text.endswith('hl.on("hyprland.start", function()\n    hl.exec_cmd("waybar")\nend)\n')
    assert [e.command for e in sb.parse(text).entries] == ["waybar"]


def test_conf_format() -> None:
    auto = sb.parse(CONF, sb.CONF)
    assert [(e.command, e.enabled) for e in auto.entries] == [
        ("waybar", True), ("swaync", False), ("hypridle", True)
    ]
    text = sb.set_enabled(CONF, auto.entries[1], True, sb.CONF)
    assert "\nexec-once = swaync\n" in text
    text = sb.add(text, "nm-applet", sb.CONF)
    assert "exec-once = hypridle\nexec-once = nm-applet\nbind" in text


@pytest.mark.parametrize("bad", ["", "   ", "a\nb", 'echo "open'])
def test_validate_command_rejects(bad: str) -> None:
    assert sb.validate_command(bad)
    with pytest.raises(ValueError):
        sb.add(LUA, bad)


def test_lua_string_value() -> None:
    assert sb.lua_string_value('"a \\"b\\" c"') == 'a "b" c'
    assert sb.lua_string_value("'x'") == "x"
    assert sb.lua_string_value('scripts .. "x.sh"') is None
    assert sb.lua_string_value('"a" .. "b"') is None
    assert sb.lua_string_value(sb.lua_quote('C:\\ "q"')) == 'C:\\ "q"'


def test_kinds_and_units() -> None:
    assert sb.user_unit("systemctl --user start hyprpolkitagent") == "hyprpolkitagent"
    assert sb.user_unit("systemctl start foo") is None
    assert sb.is_one_shot("hyprctl setcursor x 24")
    assert not sb.is_one_shot("systemctl --user start hyprpolkitagent")
    assert not sb.is_one_shot("waybar")


def test_matching_pids() -> None:
    procs = [
        (900010, ["/usr/bin/waybar"]),
        (900011, ["wl-paste", "--type", "text", "--watch", "cliphist", "store"]),
        (900012, ["wl-paste", "--type", "image", "--watch", "cliphist", "store"]),
        (900013, ["/usr/bin/python3", "/usr/bin/blueman-applet"]),
        (900014, ["waybar-toolkit"]),
    ]
    assert sb.matching_pids("waybar", procs) == [900010]
    assert sb.matching_pids("wl-paste --type text --watch cliphist store", procs) == [900011]
    assert sb.matching_pids("blueman-applet", procs) == [900013]
    assert sb.matching_pids("swaync", procs) == []


def test_config_file_and_save(tmp_path: Path) -> None:
    (tmp_path / "hyprland.conf").write_text(CONF)
    assert sb.config_file(tmp_path) == (tmp_path / "hyprland.conf", sb.CONF)
    lua = tmp_path / "hyprland.lua"
    lua.write_text(LUA)
    path, fmt = sb.config_file(tmp_path)
    assert (path, fmt) == (lua, sb.LUA)
    backup = sb.save(path, sb.add(LUA, "nm-applet"))
    assert backup.read_text() == LUA
    assert "nm-applet" in lua.read_text()
