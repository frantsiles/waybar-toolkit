from __future__ import annotations

from pathlib import Path

from waybar_toolkit.waybar import style_backend as sb

CSS = """/* top */
@define-color accent #cba6f7;
#clock, #battery.warning { color: @accent; }
/* #tray { } is only a comment */
#custom-toolkit:hover { opacity: 1; }
"""


def test_has_rule() -> None:
    assert sb.has_rule(CSS, "#clock")
    assert sb.has_rule(CSS, "#battery")
    assert sb.has_rule(CSS, "#custom-toolkit")
    assert not sb.has_rule(CSS, "#tray")
    assert not sb.has_rule(CSS, "#custom")  # prefix of #custom-toolkit


def test_add_rule() -> None:
    new, offset = sb.add_rule(CSS, "tray")
    assert new.startswith(CSS.rstrip("\n"))
    assert new.endswith("/* tray */\n#tray {\n    padding: 0 8px;\n}\n")
    assert new[offset:].startswith("padding")
    same, offset = sb.add_rule(CSS, "clock")
    assert same == CSS and CSS[offset:].startswith("#clock")
    assert sb.add_rule("", "custom/x")[0] == "\n/* custom/x */\n#custom-x {\n    padding: 0 8px;\n}\n"


def test_save_with_backup(tmp_path: Path) -> None:
    style = sb.style_path(tmp_path / "config.jsonc")
    assert style == tmp_path / "style.css"
    assert sb.read_style(style) == ""
    assert sb.save_style(style, "a{}") is None  # nothing to back up yet
    backup = sb.save_style(style, "b{}")
    assert backup is not None and backup.read_text() == "a{}"
    assert sb.read_style(style) == "b{}"
    assert sb.list_backups(style) == [backup]
