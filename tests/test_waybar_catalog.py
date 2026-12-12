from __future__ import annotations

from waybar_toolkit.waybar import catalog as wc


def test_templates_are_consistent() -> None:
    modules = [t.module for t in wc.TEMPLATES]
    assert len(modules) == len(set(modules))
    for t in wc.TEMPLATES:
        assert t.category in wc.CATEGORIES
        assert t.default_column in ("modules-left", "modules-center", "modules-right")
        assert t.title and t.description and isinstance(t.settings, dict)
        assert (t.check is None) == (t.requirement == "")
        assert isinstance(t.available(), bool)


def test_matches_any_field_and_translation() -> None:
    battery = wc.TEMPLATES_BY_MODULE["battery"]
    assert wc.matches(battery, "")
    assert wc.matches(battery, "BATT")
    assert wc.matches(battery, "charge")
    assert wc.matches(battery, "batería", lambda s: {"Battery": "Batería"}.get(s, s))
    assert not wc.matches(battery, "wifi")


def test_free_name() -> None:
    assert wc.free_name("clock", ["tray"]) == "clock"
    assert wc.free_name("clock", ["clock"]) == "clock#2"
    assert wc.free_name("clock", ["clock", "clock#2"]) == "clock#3"


def test_css_selector() -> None:
    assert wc.css_selector("battery") == "#battery"
    assert wc.css_selector("custom/toolkit") == "#custom-toolkit"
    assert wc.css_selector("hyprland/workspaces") == "#workspaces"
    assert wc.css_selector("group/hw") == "#hw"
    assert wc.css_selector("clock#2") == "#clock.2"
    assert wc.css_selector("power-profiles-daemon") == "#power-profiles-daemon"
