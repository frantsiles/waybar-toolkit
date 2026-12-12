from __future__ import annotations

from pathlib import Path

import pytest

from waybar_toolkit.hyprsettings import backend
from waybar_toolkit.hyprsettings.backend import (
    INCLUDE_LINE,
    SETTINGS_BY_KEY,
    add_include_at_end,
    changed_values,
    load_saved,
    lua_table,
    parse_option,
    parse_saved,
    render_settings_lua,
    save_overrides,
)

GAPS = SETTINGS_BY_KEY["general.gaps_in"]
OPACITY = SETTINGS_BY_KEY["decoration.active_opacity"]
BLUR = SETTINGS_BY_KEY["decoration.blur.enabled"]
PASSES = SETTINGS_BY_KEY["decoration.blur.passes"]


@pytest.mark.parametrize(
    ("setting", "data", "expected"),
    [
        (GAPS, {"option": "general:gaps_in", "css": "6 6 6 6", "set": True}, 6),
        (GAPS, {"css": "10 4 10 4"}, 10),
        (OPACITY, {"float": 0.85}, 0.85),
        (OPACITY, {"float": 1.0}, 1.0),
        (BLUR, {"bool": True}, True),
        (PASSES, {"int": 3}, 3),
        (PASSES, {"int": 99}, 6),  # clamped to the slider range
        (GAPS, {"str": "x"}, None),
        (GAPS, {"css": ""}, None),
    ],
)
def test_parse_option(setting, data, expected) -> None:
    value = parse_option(setting, data)
    assert value == expected
    if expected is not None:
        assert type(value) is setting.kind


def test_lua_table_nests_and_formats() -> None:
    table = lua_table(
        {
            "general.gaps_in": 6,
            "decoration.blur.enabled": False,
            "decoration.blur.size": 8.4,
            "decoration.dim_strength": 0.08,
            "decoration.active_opacity": 1,
        }
    )
    assert table == (
        "{ general = { gaps_in = 6 }, decoration = { blur = { enabled = false, size = 8 }, "
        "dim_strength = 0.08, active_opacity = 1.0 } }"
    )


def test_lua_table_rejects_unknown_keys() -> None:
    with pytest.raises(KeyError):
        lua_table({'general.gaps_in"}) os.execute("x': 1})


def test_apply_live_builds_eval(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(backend, "_hyprctl", lambda *a: calls.append(a) or "ok")
    backend.apply_live({"general.gaps_in": 7})
    backend.apply_live({})
    assert calls == [("eval", "hl.config({ general = { gaps_in = 7 } })")]


def test_render_and_parse_saved_round_trip() -> None:
    overrides = {"decoration.rounding": 8, "decoration.blur.enabled": False, "bogus": 3}
    text = render_settings_lua(overrides)
    assert "hl.config({ decoration = { blur = { enabled = false }, rounding = 8 } })" in text
    assert parse_saved(text) == {"decoration.rounding": 8, "decoration.blur.enabled": False}
    empty = render_settings_lua({})
    assert "hl.config" not in empty and parse_saved(empty) == {}
    assert parse_saved("-- waybar-toolkit-data: {broken") == {}


def test_add_include_at_end() -> None:
    text = 'hl.config({ general = { gaps_in = 6 } })\n'
    updated = add_include_at_end(text)
    assert updated.endswith(INCLUDE_LINE + "\n")
    assert updated.startswith(text)
    assert add_include_at_end(updated) is None
    assert add_include_at_end("").endswith(INCLUDE_LINE + "\n")


def test_save_overrides_writes_file_include_and_backup(tmp_path: Path) -> None:
    main = tmp_path / "hyprland.lua"
    main.write_text('hl.config({ general = { gaps_in = 6 } })\n', encoding="utf-8")

    first = save_overrides({"general.gaps_in": 10}, tmp_path)
    assert first.include_added and first.backup is not None and first.backup.exists()
    assert main.read_text(encoding="utf-8").rstrip().endswith(INCLUDE_LINE)
    assert load_saved(tmp_path) == {"general.gaps_in": 10}

    second = save_overrides({}, tmp_path)
    assert not second.include_added and second.backup is None
    assert load_saved(tmp_path) == {}
    assert main.read_text(encoding="utf-8").count(INCLUDE_LINE) == 1


def test_save_overrides_needs_main_config(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        save_overrides({"general.gaps_in": 1}, tmp_path)


def test_changed_values() -> None:
    base = {"general.gaps_in": 6, "decoration.dim_strength": 0.08, "animations.enabled": True}
    now = {"general.gaps_in": 6, "decoration.dim_strength": 0.0800000001, "animations.enabled": False}
    assert changed_values(now, base) == {"animations.enabled": False}
    assert changed_values({"general.gaps_out": 3}, {}) == {"general.gaps_out": 3}
