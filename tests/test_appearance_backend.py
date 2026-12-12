from __future__ import annotations

from pathlib import Path

import pytest

from waybar_toolkit.appearance import backend as ab

INI = """[Settings]
gtk-theme-name=Adwaita
gtk-icon-theme-name=Adwaita
gtk-decoration-layout=:close
gtk-xft-antialias=1

[Other]
x=1
"""

HYPR = '''hl.on("hyprland.start", function()
    hl.exec_cmd("waybar")
    hl.exec_cmd("hyprctl setcursor old-cursors 24")
end)
hl.env("XCURSOR_THEME", "old-cursors")
hl.env("XCURSOR_SIZE", "24")
hl.env("HYPRCURSOR_THEME", "old-cursors")
hl.env("HYPRCURSOR_SIZE", "24")
hl.env("LANG", "es_MX.UTF-8")
'''

NEW = ab.Appearance("adw-gtk3-dark", "Papirus-Dark", "new-cursors", 32, "Inter 10", "Mono 10", ab.DARK)


def _theme(root: Path, name: str, *, gtk3=False, icons=False, cursors=False) -> None:
    d = root / name
    d.mkdir(parents=True)
    if gtk3:
        (d / "gtk-3.0").mkdir()
    if cursors:
        (d / "cursors").mkdir()
    if icons:
        (d / "index.theme").write_text("[Icon Theme]\nName=X\nDirectories=16x16/apps\n")
    elif cursors:
        (d / "index.theme").write_text("[Icon Theme]\nName=X\n")


def test_list_themes(tmp_path: Path) -> None:
    themes, icons = tmp_path / "themes", tmp_path / "icons"
    _theme(themes, "adw-gtk3", gtk3=True)
    _theme(themes, "Default", gtk3=True)
    _theme(themes, "NoGtk3")
    _theme(icons, "Papirus", icons=True)
    _theme(icons, "Adwaita", icons=True, cursors=True)
    _theme(icons, "cat-cursors", cursors=True)
    _theme(icons, "hicolor", icons=True)
    (icons / "default").mkdir()
    assert ab.list_gtk_themes([themes]) == ["adw-gtk3"]
    assert ab.list_icon_themes([icons]) == ["Adwaita", "Papirus"]
    assert ab.list_cursor_themes([icons]) == ["Adwaita", "cat-cursors"]
    assert ab.list_cursor_themes([tmp_path / "missing", icons]) == ["Adwaita", "cat-cursors"]


def test_update_settings_ini_keeps_other_keys() -> None:
    out = ab.update_settings_ini(INI, ab.settings_ini_values(NEW, gtk4=False))
    assert "gtk-theme-name=adw-gtk3-dark" in out
    assert "gtk-icon-theme-name=Papirus-Dark" in out
    assert "gtk-decoration-layout=:close" in out and "[Other]\nx=1" in out
    assert "gtk-cursor-theme-size=32\ngtk-font-name=Inter 10\ngtk-application-prefer-dark-theme=1\n\n[Other]" in out
    gtk4 = ab.update_settings_ini("", ab.settings_ini_values(NEW, gtk4=True))
    assert gtk4.startswith("[Settings]\n") and "gtk-theme-name" not in gtk4
    assert ab.update_settings_ini(out, ab.settings_ini_values(NEW, gtk4=False)) == out


def test_update_hypr_cursor() -> None:
    text, count = ab.update_hypr_cursor(HYPR, "new-cursors", 32)
    assert count == 5
    assert 'hl.exec_cmd("hyprctl setcursor new-cursors 32")' in text
    assert 'hl.env("XCURSOR_THEME", "new-cursors")' in text
    assert 'hl.env("HYPRCURSOR_SIZE", "32")' in text
    assert 'hl.env("LANG", "es_MX.UTF-8")' in text
    assert ab.update_hypr_cursor("local x = 1\n", "a", 1) == ("local x = 1\n", 0)


def test_update_cursor_index() -> None:
    text = "[Icon Theme]\nInherits=old\n"
    assert ab.update_cursor_index(text, "new") == "[Icon Theme]\nInherits=new\n"
    assert ab.update_cursor_index(text, "old") == text
    assert ab.update_cursor_index("", "x") == "[Icon Theme]\nInherits=x\n"


def test_render_cursor_lua() -> None:
    lua = ab.render_cursor_lua("my-cursors", 28)
    assert 'hl.env("XCURSOR_THEME", "my-cursors")' in lua
    assert 'hl.exec_cmd("hyprctl setcursor my-cursors 28")' in lua


def test_gvariant() -> None:
    assert ab.gvariant("Inter 10") == "'Inter 10'"
    assert ab.gvariant("it's") == "'it\\'s'"
    assert ab.gvariant(24) == "24"


def test_apply_files_only(tmp_path: Path) -> None:
    home, hypr = tmp_path / "home", tmp_path / "hypr"
    (home / ".config" / "gtk-3.0").mkdir(parents=True)
    (home / ".config" / "gtk-3.0" / "settings.ini").write_text(INI)
    hypr.mkdir()
    (hypr / "hyprland.lua").write_text(HYPR)
    old = ab.Appearance(cursor_theme="old-cursors", cursor_size=24)
    result = ab.apply(NEW, old, home=home, hypr_dir=hypr, live=False)
    assert not result.errors
    assert set(result.changed) == {
        "~/.config/gtk-3.0/settings.ini", "~/.config/gtk-4.0/settings.ini",
        "~/.icons/default/index.theme", "~/.config/hypr/hyprland.lua",
    }
    assert "Inherits=new-cursors" in (home / ".icons/default/index.theme").read_text()
    assert result.backup is not None and result.backup.read_text() == HYPR
    assert "setcursor new-cursors 32" in (hypr / "hyprland.lua").read_text()
    # Applying the same again changes nothing
    again = ab.apply(NEW, NEW, home=home, hypr_dir=hypr, live=False)
    assert again.changed == [] and again.backup is None


def test_apply_adds_include_when_config_has_no_cursor(tmp_path: Path) -> None:
    hypr = tmp_path / "hypr"
    hypr.mkdir()
    (hypr / "hyprland.lua").write_text("local x = 1\n")
    result = ab.apply(NEW, ab.Appearance(), home=tmp_path / "home", hypr_dir=hypr, live=False)
    assert "~/.config/hypr/waybar_toolkit_appearance.lua" in result.changed
    assert 'pcall(require, "waybar_toolkit_appearance")' in (hypr / "hyprland.lua").read_text()
    assert "new-cursors" in (hypr / "waybar_toolkit_appearance.lua").read_text()


@pytest.mark.parametrize("raw,expected", [("'Inter 10'", "Inter 10"), ("uint32 24", "24"), ("prefer-dark", "prefer-dark")])
def test_gsettings_get_unquotes(monkeypatch, raw: str, expected: str) -> None:
    class R:
        returncode = 0
        stdout = raw + "\n"
    monkeypatch.setattr(ab.subprocess, "run", lambda *a, **k: R())
    assert ab._gsettings_get("x") == expected
