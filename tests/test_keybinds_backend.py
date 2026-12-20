from __future__ import annotations

import pytest

from waybar_toolkit.i18n import set_language
from waybar_toolkit.keybinds.backend import (
    CAT_APPS,
    CAT_FOCUS,
    CAT_MEDIA,
    CAT_MOUSE,
    CAT_WINDOWS,
    CAT_WORKSPACES,
    display_key_label,
    group_by_category,
    key_label,
    modifier_names,
    parse_binds,
    to_markdown,
)


def _entry(**kw):
    base = {
        "locked": False, "mouse": False, "release": False, "repeat": False,
        "longPress": False, "non_consuming": False, "has_description": False,
        "modmask": 64, "submap": "", "key": "Q", "keycode": 0,
        "catch_all": False, "description": "",
        "dispatcher": "HL.Dispatcher(exec_cmd)", "arg": "7",
    }
    base.update(kw)
    return base


@pytest.mark.parametrize(
    ("mask", "names"),
    [
        (0, ()),
        (64, ("Super",)),
        (65, ("Super", "Shift")),
        (76, ("Super", "Ctrl", "Alt")),
        (72, ("Super", "Alt")),
    ],
)
def test_modifier_names(mask: int, names: tuple[str, ...]) -> None:
    assert modifier_names(mask) == names


@pytest.mark.parametrize(
    ("key", "label"),
    [
        ("Return", "Enter"),
        ("ESCAPE", "Esc"),
        ("left", "←"),
        ("mouse:272", "Left click"),
        ("mouse:280", "Mouse button 280"),
        ("mouse_down", "Scroll down"),
        ("XF86AudioRaiseVolume", "Volume up"),
        ("q", "Q"),
        ("F12", "F12"),
        ("Caps_Lock", "Caps Lock"),
        ("Delete", "Delete"),
        ("BackSpace", "Backspace"),
        ("Home", "Home"),
        ("End", "End"),
        ("Prior", "Page Up"),
        ("Page_Down", "Page Down"),
        ("Insert", "Insert"),
        ("slash", "/"),
        ("comma", ","),
        ("period", "."),
        ("mouse:275", "Back button"),
        ("KP_Enter", "KP Enter"),
    ],
)
def test_key_label(key: str, label: str) -> None:
    assert key_label(key) == label


@pytest.mark.parametrize(
    ("key", "label"),
    [
        ("Caps_Lock", "Bloq Mayús"),
        ("Delete", "Supr"),
        ("BackSpace", "Retroceso"),
        ("Home", "Inicio"),
        ("End", "Fin"),
        ("Page_Up", "Re Pág"),
        ("Next", "Av Pág"),
        ("Return", "Intro"),
        ("slash", "/"),
        ("F5", "F5"),
    ],
)
def test_display_key_label_in_spanish(key: str, label: str) -> None:
    set_language("es")
    try:
        assert display_key_label(key) == label
    finally:
        set_language("en")


def test_lua_exec_bind_hides_internal_arg() -> None:
    (bind,) = parse_binds([_entry(key="Return")])
    assert bind.dispatcher == "exec_cmd"
    assert bind.arg == ""  # "7" is an internal handle, not the command
    assert bind.combo == "Super + Enter"
    assert bind.summary == "Run a command"
    assert not bind.has_description


def test_conf_style_bind_keeps_command() -> None:
    (bind,) = parse_binds([_entry(dispatcher="exec", arg="kitty")])
    assert bind.summary == "Run: kitty"
    assert bind.category == CAT_APPS


def test_description_wins() -> None:
    (bind,) = parse_binds(
        [_entry(description="Open terminal", has_description=True)]
    )
    assert bind.summary == "Open terminal"
    assert bind.has_description


@pytest.mark.parametrize(
    ("entry", "category"),
    [
        (_entry(dispatcher="HL.Dispatcher(close)"), CAT_WINDOWS),
        (_entry(dispatcher="HL.Dispatcher(resize)", key="right", modmask=72), CAT_WINDOWS),
        (_entry(dispatcher="HL.Dispatcher(focus)", key="left"), CAT_FOCUS),
        (_entry(dispatcher="HL.Dispatcher(move)", key="left", modmask=65), CAT_FOCUS),
        (_entry(dispatcher="HL.Dispatcher(focus)", key="3"), CAT_WORKSPACES),
        (_entry(dispatcher="HL.Dispatcher(move)", key="3", modmask=65), CAT_WORKSPACES),
        (_entry(dispatcher="HL.Dispatcher(focus)", key="mouse_down"), CAT_WORKSPACES),
        (_entry(dispatcher="HL.Dispatcher(toggle_special)", key="S"), CAT_WORKSPACES),
        (_entry(key="XF86AudioMute", modmask=0, locked=True), CAT_MEDIA),
        (_entry(dispatcher="HL.Dispatcher(drag)", key="mouse:272", mouse=True), CAT_MOUSE),
    ],
)
def test_categories(entry: dict, category: str) -> None:
    (bind,) = parse_binds([entry])
    assert bind.category == category


def test_flags_are_readable() -> None:
    (bind,) = parse_binds([_entry(key="XF86AudioMute", locked=True, repeat=True)])
    assert bind.flags == ("works when locked", "repeats")


def test_search_matches_combo_summary_and_category() -> None:
    binds = parse_binds(
        [
            _entry(key="Return", description="Open terminal"),
            _entry(key="Q", dispatcher="HL.Dispatcher(close)"),
        ]
    )
    assert [b.key for b in binds if b.matches("terminal")] == ["Return"]
    assert [b.key for b in binds if b.matches("super enter")] == ["Return"]
    assert [b.key for b in binds if b.matches("windows")] == ["Q"]
    assert len([b for b in binds if b.matches("")]) == 2


def test_group_and_markdown() -> None:
    binds = parse_binds(
        [
            _entry(key="Q", dispatcher="HL.Dispatcher(close)", description="Close | kill"),
            _entry(key="Return", description="Open terminal"),
        ]
    )
    groups = group_by_category(binds)
    assert [cat for cat, _ in groups] == [CAT_APPS, CAT_WINDOWS]

    md = to_markdown(binds)
    assert "## Apps & commands" in md
    assert "| `Super + Enter` | Open terminal |" in md
    assert "Close \\| kill" in md  # pipes escaped for the table
