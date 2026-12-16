from __future__ import annotations

from pathlib import Path

import pytest

from waybar_toolkit.wallpapers import backend
from waybar_toolkit.wallpapers.backend import (
    ALL_MONITORS,
    AWWW,
    HYPRPAPER,
    Assignment,
    WallpaperError,
    assignments_for,
    awww_args,
    choose_engine,
    fit_modes,
    list_images,
    load_folder,
    parse_awww_query,
    parse_conf,
    parse_listactive,
    render_conf,
    save_conf,
    save_folder,
    validate_path,
    wallpaper_request,
)

CONF = """splash = false

wallpaper {
    monitor =
    path = ~/Pictures/Wallpapers/mocha-aurora.jpg
    fit_mode = cover
}
"""


def test_list_images_filters_and_sorts(tmp_path: Path) -> None:
    for name in ("b.PNG", "a.jpg", "notes.txt", ".hidden.jpg", "c.webp"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "dir.jpg").mkdir()
    assert [p.name for p in list_images(tmp_path)] == ["a.jpg", "b.PNG", "c.webp"]
    assert list_images(tmp_path / "missing") == []


def test_validate_path(tmp_path: Path) -> None:
    good = tmp_path / "w.jpg"
    good.write_bytes(b"x")
    assert validate_path(good) is None
    comma = tmp_path / "a,b.jpg"
    comma.write_bytes(b"x")
    assert "commas" in validate_path(comma)
    assert "Unsupported" in validate_path(tmp_path / "w.gif")
    assert "does not exist" in validate_path(tmp_path / "nope.png")


def test_wallpaper_request(tmp_path: Path) -> None:
    img = tmp_path / "w.png"
    img.write_bytes(b"x")
    assert wallpaper_request(img) == f",{img},cover"
    assert wallpaper_request(img, "eDP-1", "contain") == f"eDP-1,{img},contain"
    with pytest.raises(ValueError):
        wallpaper_request(img, fit="stretch; rm")
    with pytest.raises(ValueError):
        wallpaper_request(img, monitor="a,b")
    with pytest.raises(WallpaperError):
        wallpaper_request(tmp_path / "missing.png")


def test_parse_listactive() -> None:
    text = "HDMI-A-1: /home/me/w.jpg\neDP-1: /home/me/x.png\ngarbage\n"
    assert parse_listactive(text) == {"HDMI-A-1": "/home/me/w.jpg", "eDP-1": "/home/me/x.png"}
    assert parse_listactive("error: invalid hyprpaper request") == {}


def test_conf_round_trip_is_identical() -> None:
    parsed = parse_conf(CONF)
    assert parsed == {ALL_MONITORS: Assignment("~/Pictures/Wallpapers/mocha-aurora.jpg", "cover")}
    assert render_conf(CONF, parsed) == CONF


def test_render_conf_per_monitor_keeps_other_settings() -> None:
    home = str(Path.home())
    out = render_conf(
        CONF + "ipc = true\n",
        {
            "eDP-1": Assignment(f"{home}/Pictures/b.png", "contain"),
            ALL_MONITORS: Assignment("/srv/a.jpg"),
        },
    )
    assert out.startswith("splash = false\n\nipc = true\n\nwallpaper {\n    monitor =\n")
    assert out.index("monitor =\n") < out.index("monitor = eDP-1")
    assert "path = ~/Pictures/b.png" in out and "fit_mode = contain" in out
    assert out.count("wallpaper {") == 2
    assert parse_conf(out)["eDP-1"].fit == "contain"


def test_assignments_for() -> None:
    current = {ALL_MONITORS: Assignment("/a.jpg")}
    one = assignments_for(Path("/b.jpg"), "eDP-1", "cover", current)
    assert one == {ALL_MONITORS: Assignment("/a.jpg"), "eDP-1": Assignment("/b.jpg")}
    every = assignments_for(Path("/c.jpg"), ALL_MONITORS, "tile", one)
    assert every == {ALL_MONITORS: Assignment("/c.jpg", "tile")}


def test_save_conf_backs_up(tmp_path: Path) -> None:
    conf = tmp_path / "hyprpaper.conf"
    conf.write_text(CONF, encoding="utf-8")
    backup = save_conf({ALL_MONITORS: Assignment("/x.jpg")}, tmp_path)
    assert backup is not None and backup.read_text(encoding="utf-8") == CONF
    assert parse_conf(conf.read_text(encoding="utf-8")) == {ALL_MONITORS: Assignment("/x.jpg")}

    fresh = tmp_path / "new"
    fresh.mkdir()
    assert save_conf({"eDP-1": Assignment("/y.jpg")}, fresh) is None
    assert "monitor = eDP-1" in (fresh / "hyprpaper.conf").read_text(encoding="utf-8")


def test_folder_preference(tmp_path: Path) -> None:
    prefs = tmp_path / "wallpapers.json"
    folder = tmp_path / "walls"
    folder.mkdir()
    save_folder(folder, prefs)
    assert load_folder(prefs) == folder
    prefs.write_text("{broken", encoding="utf-8")
    assert load_folder(prefs).is_absolute()


def test_parse_awww_query() -> None:
    text = (
        ": eDP-1: 1920x1080, scale: 1, currently displaying: image: /w/a: b, c.png\n"
        ": HDMI-A-1: 1920x1080, scale: 1, currently displaying: color: 000000\n"
        "extra: DP-1: 2560x1440, scale: 1.5, currently displaying: image: /w/x.jpg\n"
    )
    assert parse_awww_query(text) == {"eDP-1": "/w/a: b, c.png", "DP-1": "/w/x.jpg"}
    assert parse_awww_query("") == {}


def test_awww_args(tmp_path: Path) -> None:
    img = tmp_path / "a,b.png"  # commas are fine here, unlike in hyprpaper
    img.write_bytes(b"x")
    assert awww_args(img) == ["img", "--resize", "crop", "--", str(img)]
    assert awww_args(img, "eDP-1", "contain") == [
        "img", "--resize", "fit", "--outputs", "eDP-1", "--", str(img)
    ]
    with pytest.raises(ValueError):
        awww_args(img, fit="tile")
    with pytest.raises(ValueError):
        awww_args(img, monitor="a,b")
    with pytest.raises(WallpaperError):
        awww_args(tmp_path / "missing.png")
    assert "tile" not in fit_modes(AWWW) and "tile" in fit_modes(HYPRPAPER)


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"awww_running": True, "hyprpaper_running": True}, AWWW),
        ({"hyprpaper_running": True, "awww_set_up": True}, HYPRPAPER),
        ({"awww_set_up": True, "hyprpaper_installed": True}, AWWW),
        ({"awww_installed": True, "hyprpaper_installed": True}, HYPRPAPER),
        ({"awww_installed": True}, AWWW),
        ({}, HYPRPAPER),
    ],
)
def test_choose_engine(state: dict[str, bool], expected: str) -> None:
    flags = dict.fromkeys(
        ("awww_running", "hyprpaper_running", "awww_set_up", "awww_installed",
         "hyprpaper_installed"), False
    )
    assert choose_engine(**{**flags, **state}) == expected


def test_set_wallpaper_with_awww_never_touches_hyprpaper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    img = tmp_path / "w.png"
    img.write_bytes(b"x")
    calls: list[tuple[str, ...]] = []

    def awww(*args: str) -> str:
        calls.append(args)
        return ""

    monkeypatch.setattr(backend, "_running", lambda process: process == "awww-daemon")
    monkeypatch.setattr(backend, "_awww", awww)
    monkeypatch.setattr(backend, "_hyprctl", lambda *_args: pytest.fail("hyprpaper used"))
    backend.set_wallpaper(img, "eDP-1", "cover", AWWW)
    assert calls == [("img", "--resize", "crop", "--outputs", "eDP-1", "--", str(img))]
