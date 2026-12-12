from __future__ import annotations

import json
from pathlib import Path

import pytest

from waybar_toolkit.waybar import jsonc_edit as je
from waybar_toolkit.waybar.config_backend import WaybarConfig, _parse_jsonc

SAMPLE = """// My bar
{
    "layer": "top",
    // Columns
    "modules-left":   ["custom/logo", "hyprland/workspaces"],
    "modules-center": ["clock"],
    "modules-right":  ["tray"],

    /* clock, with a "quoted } brace" in a string */
    "clock": {
        "format": "{:%H:%M}",   // 24 h
        "tooltip-format": "a, ] b"
    },
    "tray": { "spacing": 8 },
}
"""


def test_members_skip_comments_and_strings() -> None:
    keys = [m.key for m in je.members(SAMPLE)]
    assert keys == ["layer", "modules-left", "modules-center", "modules-right", "clock", "tray"]


def test_replace_value_keeps_everything_else() -> None:
    text = je.replace_value(SAMPLE, "modules-right", ["tray", "battery"])
    assert '"modules-right":  ["tray", "battery"],' in text
    assert text.replace('["tray", "battery"]', '["tray"]') == SAMPLE


def test_add_member_after_trailing_comma_and_without() -> None:
    text = je.add_member(SAMPLE, "battery", {"format": "{capacity}%"})
    assert "// 24 h" in text and "/* clock" in text
    assert _parse_jsonc(text)["battery"] == {"format": "{capacity}%"}
    assert '    "battery": {\n        "format": "{capacity}%"\n    }' in text
    no_comma = '{\n  "a": 1\n}\n'
    out = je.add_member(no_comma, "b", [1, 2])
    assert out == '{\n  "a": 1,\n\n  "b": [1, 2]\n}\n'
    assert json.loads(out) == {"a": 1, "b": [1, 2]}
    assert json.loads(je.add_member("{}", "x", 1)) == {"x": 1}


def test_update_applies_only_differences() -> None:
    old = _parse_jsonc(SAMPLE)
    new = json.loads(json.dumps(old))
    new["modules-left"].append("hyprland/window")
    new["hyprland/window"] = {"max-length": 40}
    text = je.update(SAMPLE, old, new)
    assert _parse_jsonc(text) == new
    assert text.count("//") == SAMPLE.count("//")
    assert je.update(SAMPLE, old, old) == SAMPLE
    with pytest.raises(je.JsoncEditError):
        je.update(SAMPLE, old, {k: v for k, v in old.items() if k != "tray"})


def test_errors_on_non_object() -> None:
    with pytest.raises(je.JsoncEditError):
        je.members("[1, 2]")
    with pytest.raises(je.JsoncEditError):
        je.members('{ "a": "unterminated }')


def test_waybar_config_save_keeps_comments(tmp_path: Path) -> None:
    path = tmp_path / "config.jsonc"
    path.write_text(SAMPLE, encoding="utf-8")
    cfg = WaybarConfig(path)
    cfg.set_modules("modules-right", ["battery", "tray"])
    cfg.set_definition("battery", {"format": "{capacity}% {icon}"})
    text, kept = cfg.render()
    assert kept
    cfg.save()
    saved = path.read_text(encoding="utf-8")
    assert "// My bar" in saved and "// 24 h" in saved and "/* clock" in saved
    assert WaybarConfig(path).get_modules("modules-right") == ["battery", "tray"]
    assert cfg.has_definition("battery")
    assert "battery" in cfg.module_names()
    # A second save builds on the saved text
    cfg.set_modules("modules-center", [])
    cfg.save()
    assert _parse_jsonc(path.read_text())["modules-center"] == []
    assert "// My bar" in path.read_text()


def test_multi_bar_falls_back_to_json(tmp_path: Path) -> None:
    path = tmp_path / "config.jsonc"
    path.write_text('// two bars\n[{"modules-left": []}, {"modules-left": ["clock"]}]\n')
    cfg = WaybarConfig(path)
    cfg.set_modules("modules-left", ["tray"])
    text, kept = cfg.render()
    assert not kept and json.loads(text)[0]["modules-left"] == ["tray"]
