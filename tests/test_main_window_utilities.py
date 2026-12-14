from __future__ import annotations

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
except ValueError:
    pytest.skip("GTK 4 not available", allow_module_level=True)

from waybar_toolkit import main_window  # noqa: E402


def test_every_cli_option_maps_to_a_utility() -> None:
    # app.do_command_line passes these option names as utility keys
    assert {u.key for u in main_window.UTILITIES} == {
        "monitors",
        "processes",
        "resources",
        "waybar",
        "defaults",
        "keybinds",
        "system",
        "quick",
        "hyprsettings",
        "wallpapers",
        "startup",
        "network",
        "diagnostics",
        "idle",
        "appearance",
        "settings",
    }


def test_pages_declare_title_and_size() -> None:
    for utility in main_window.UTILITIES:
        assert utility.page.TITLE
        width, height = utility.page.DEFAULT_SIZE
        assert width > 0 and height > 0
    assert main_window.DEFAULT_WIDTH == max(
        u.page.DEFAULT_SIZE[0] for u in main_window.UTILITIES
    )
