from __future__ import annotations

from pathlib import Path

from waybar_toolkit.diagnostics import backend as d


def test_screens() -> None:
    mons = [{"name": "eDP-1", "disabled": False, "dpmsStatus": False},
            {"name": "HDMI-A-1", "disabled": False, "dpmsStatus": True}]
    (f,) = d.screens_findings(mons, lid=True)
    assert f.level == d.WARN and "eDP-1" in f.title and f.fixes[0].action == "screens_on"
    # Lid closed: the internal screen being off is expected
    assert d.screens_findings(mons, lid=False)[0].level == d.OK
    mons[0]["dpmsStatus"] = True
    assert d.screens_findings(mons, lid=True)[0].level == d.OK


def test_lid_open(tmp_path: Path) -> None:
    (tmp_path / "acpi/button/lid/LID0").mkdir(parents=True)
    (tmp_path / "acpi/button/lid/LID0/state").write_text("state:      closed\n")
    assert d.lid_open(tmp_path) is False
    assert d.lid_open(tmp_path / "none") is None


def test_radios() -> None:
    data = {"rfkilldevices": [
        {"id": 1, "type": "wlan", "device": "phy0", "soft": "blocked", "hard": "unblocked"},
        {"id": 2, "type": "bluetooth", "device": "hci0", "soft": "unblocked", "hard": "unblocked"},
    ]}
    wifi, bt = d.radios_findings(data)
    assert wifi.level == d.ERROR and wifi.fixes[0].action == "wifi_on"
    assert bt.level == d.OK
    data["rfkilldevices"][0]["hard"] = "blocked"
    assert d.radios_findings(data)[0].fixes == []


def test_network() -> None:
    conns = [("wlo1", "802-11-wireless", "Casa")]
    assert d.network_findings("connected\n", conns)[0].level == d.OK
    assert d.network_findings("connected (site only)", conns)[0].level == d.WARN
    assert d.network_findings("disconnected", [])[0].level == d.WARN


def test_suspend() -> None:
    lines = [
        "2026-12-13T14:38:39-06:00 host kernel: PM: suspend entry (deep)",
        "2026-12-13T23:06:36-06:00 host kernel: PM: suspend exit",
    ]
    (f,) = d.suspend_findings(lines)
    assert f.level == d.OK and "8 h 27 min" in f.title
    assert d.suspend_findings(lines[:1])[0].level == d.WARN
    assert d.suspend_findings([])[0].level == d.OK


def test_gpu() -> None:
    line = ("2026-12-14T09:43:38-06:00 host kernel: [drm:nv_drm_atomic_commit [nvidia_drm]] *ERROR* "
            "[nvidia-drm] [GPU ID 0x00000100] Flip event timeout on head 0")
    (f,) = d.gpu_findings([line, line, "2026-12-14T09:00:00-06:00 host kernel: Bluetooth: hci0: oops"])
    assert f.level == d.WARN and "2" in f.title and "09:43" in f.title
    assert f.fixes and f.fixes[0].action == "screens_on"
    assert d.gpu_findings([])[0].level == d.OK


def test_units() -> None:
    text = "swaync.service loaded failed failed Swaync notification daemon\n"
    assert d.parse_failed(text) == ["swaync.service"]
    found = d.unit_findings(["foo.service"], ["swaync.service", "bar.service"], {"swaync"})
    levels = {f.title: (f.level, [x.action for x in f.fixes]) for f in found}
    swaync = next(v for k, v in levels.items() if "swaync" in k)
    assert swaync == (d.INFO, ["reset_failed"])
    bar = next(v for k, v in levels.items() if "bar.service" in k)
    assert bar == (d.ERROR, ["restart_user"])
    foo = next(f for f in found if "foo.service" in f.title)
    assert foo.fixes == [] and "sudo systemctl restart foo.service" in foo.command
    assert d.unit_findings([], [], set())[0].level == d.OK


def test_session(tmp_path: Path) -> None:
    (tmp_path / "waybar").mkdir()
    (tmp_path / "hypr").mkdir()
    (tmp_path / "hypr/hypridle.conf").write_text("")
    found = d.session_findings({"waybar", "xdg-desktop-portal-hyprland"}, tmp_path, None)
    titles = [f.title for f in found]
    assert any("hypridle" in f.title and f.fixes[0].arg == "hypridle" for f in found)
    assert not any("hyprpaper" in t for t in titles)  # not configured → not checked
    assert any(f.level == d.WARN and not f.fixes and "notification" in f.title.lower() for f in found)
    ok = [f for f in found if f.level == d.OK][0]
    assert "Waybar" in ok.title


def test_session_other_wallpaper_program(tmp_path: Path) -> None:
    (tmp_path / "hypr").mkdir()
    (tmp_path / "hypr/hyprpaper.conf").write_text("", encoding="utf-8")

    def wallpaper(running: set[str], set_up: bool = False) -> list[str]:
        found = d.session_findings(running, tmp_path, "mako", set_up)
        starts = [fix.arg for f in found for fix in f.fixes]
        return [arg for arg in starts if arg in ("hyprpaper", "awww-daemon")]

    assert wallpaper(set()) == ["hyprpaper"]
    assert wallpaper({"awww-daemon"}) == []
    assert wallpaper({"swaybg"}) == []
    assert wallpaper({"hyprpaper"}, set_up=True) == []
    assert wallpaper(set(), set_up=True) == ["awww-daemon"]


def test_disk() -> None:
    gib = 1024**3
    assert d.disk_findings([("/", 100 * gib, 50 * gib)])[0].level == d.OK
    assert d.disk_findings([("/", 100 * gib, 8 * gib)])[0].level == d.WARN
    assert d.disk_findings([("/", 100 * gib, 1 * gib)])[0].level == d.ERROR
    # Same filesystem mounted twice is reported once
    assert len(d.disk_findings([("/", 100 * gib, 8 * gib), ("/home", 100 * gib, 8 * gib)])) == 1


def test_run_all_survives_a_broken_check(monkeypatch) -> None:
    def boom():
        raise RuntimeError("nope")

    monkeypatch.setattr(d, "CHECKS", (boom, lambda: [d.Finding("x", d.OK, "fine")]))
    found = d.run_all()
    assert found[0].level == d.UNKNOWN and "nope" in found[0].title
    text = d.report(found)
    assert "? " in text and "✔ fine" in text
