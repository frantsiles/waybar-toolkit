from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from waybar_toolkit.idle import backend as ib

REAL = """general {
    lock_cmd = pidof hyprlock || hyprlock
    before_sleep_cmd = loginctl lock-session
    # Enciende pantallas y reintenta
    after_sleep_cmd = ~/.config/hypr/scripts/screens-on.sh &
}

# 4 min: atenuar pantalla
listener {
    timeout = 240
    on-timeout = brightnessctl -s set 15%
    on-resume = brightnessctl -r
}

# 5 min: bloquear
listener {
    timeout = 300
    on-timeout = loginctl lock-session
}

# 6 min: apagar pantalla
listener {
    timeout = 360
    on-timeout = hyprctl dispatch 'hl.dsp.dpms({action = "off"})'
    on-resume = ~/.config/hypr/scripts/screens-on.sh & brightnessctl -r
}

# 30 min: suspender, solo con batería
listener {
    timeout = 1800
    on-timeout = [ "$(cat /sys/class/power_supply/ADP1/online)" = "0" ] && systemctl suspend
}

listener {
    timeout = 60
    on-timeout = notify-send hi
}
"""


def test_read_real_config() -> None:
    cfg = ib.read_settings(REAL)
    s = cfg.settings
    assert s.dim == ib.Action(True, 240) and s.dim_percent == 15
    assert s.lock == ib.Action(True, 300)
    assert s.screen == ib.Action(True, 360)
    assert s.suspend == ib.Action(True, 1800) and s.suspend_on_battery_only
    assert s.lock_before_sleep
    assert cfg.others == ["notify-send hi"]


def test_unchanged_settings_keep_text_identical() -> None:
    cfg = ib.read_settings(REAL)
    assert ib.render(cfg, cfg.settings, adapter="ADP1") is REAL


def test_change_timeouts_dim_and_comments() -> None:
    cfg = ib.read_settings(REAL)
    new = replace(cfg.settings, dim=ib.Action(True, 600), dim_percent=30, lock=ib.Action(True, 90))
    out = ib.render(cfg, new, adapter="ADP1")
    assert "# 10 min: atenuar pantalla\nlistener {\n    timeout = 600\n    on-timeout = brightnessctl -s set 30%" in out
    assert "# 1.5 min: bloquear\nlistener {\n    timeout = 90\n" in out
    # Everything else (user commands, comments) untouched
    assert out.count("screens-on.sh") == 2 and "notify-send hi" in out
    assert ib.read_settings(out).settings == new


def test_disable_and_enable_roundtrip() -> None:
    cfg = ib.read_settings(REAL)
    off = replace(cfg.settings, screen=ib.Action(False, 360))
    out = ib.render(cfg, off, adapter="ADP1")
    assert "#~ listener {\n#~     timeout = 360\n#~     on-timeout = hyprctl dispatch" in out
    cfg2 = ib.read_settings(out)
    assert cfg2.settings == off
    # Changing the time of a turned-off block works too
    off2 = replace(off, screen=ib.Action(False, 420))
    out2 = ib.render(cfg2, off2, adapter="ADP1")
    assert "#~     timeout = 420" in out2
    back = ib.render(ib.read_settings(out2), replace(off2, screen=ib.Action(True, 360)), adapter="ADP1")
    assert back == REAL


def test_battery_condition_toggle() -> None:
    cfg = ib.read_settings(REAL)
    always = replace(cfg.settings, suspend_on_battery_only=False)
    out = ib.render(cfg, always, adapter="ADP1")
    assert "    on-timeout = systemctl suspend\n" in out
    assert ib.render(ib.read_settings(out), cfg.settings, adapter="ADP1") == REAL


def test_lock_before_sleep_toggle() -> None:
    cfg = ib.read_settings(REAL)
    out = ib.render(cfg, replace(cfg.settings, lock_before_sleep=False), adapter="ADP1")
    assert "#~     before_sleep_cmd = loginctl lock-session" in out
    assert not ib.read_settings(out).settings.lock_before_sleep
    assert ib.render(ib.read_settings(out), cfg.settings, adapter="ADP1") == REAL


def test_new_file_from_scratch() -> None:
    cfg = ib.read_settings("")
    assert not cfg.exists
    new = replace(cfg.settings, lock=ib.Action(True, 600), screen=ib.Action(True, 900),
                  suspend=ib.Action(True, 3600), lock_before_sleep=True)
    out = ib.render(cfg, new, lua=False, adapter="AC")
    assert out.startswith("general {\n    lock_cmd = pidof hyprlock || hyprlock\n")
    assert "before_sleep_cmd = loginctl lock-session" in out
    assert "on-timeout = hyprctl dispatch dpms off" in out
    assert '[ "$(cat /sys/class/power_supply/AC/online)" = "0" ] && systemctl suspend' in out
    assert ib.read_settings(out).settings == new


def test_classify() -> None:
    assert ib.classify("brightnessctl -s set 10%") == "dim"
    assert ib.classify("brightnessctl -r") == "other"
    assert ib.classify("pidof hyprlock || hyprlock") == "lock"
    assert ib.classify("hyprctl dispatch dpms off") == "screen"
    assert ib.classify("systemctl suspend-then-hibernate") == "suspend"


def test_ac_adapter_and_lid(tmp_path: Path) -> None:
    ps = tmp_path / "class" / "power_supply"
    for name, kind in (("ADP1", "Mains"), ("BAT0", "Battery")):
        (ps / name).mkdir(parents=True)
        (ps / name / "type").write_text(kind + "\n")
    assert ib.ac_adapter(tmp_path) == "ADP1"
    etc = tmp_path / "etc"
    (etc / "logind.conf.d").mkdir(parents=True)
    (etc / "logind.conf").write_text("#HandleLidSwitch=suspend\n")
    assert ib.lid_behaviour(etc) == {"HandleLidSwitch": "suspend", "HandleLidSwitchDocked": "ignore",
                                     "HandleLidSwitchExternalPower": "suspend"}
    (etc / "logind.conf.d" / "lid.conf").write_text("[Login]\nHandleLidSwitchExternalPower=ignore\n")
    assert ib.lid_behaviour(etc)["HandleLidSwitchExternalPower"] == "ignore"


def test_save_makes_backup(tmp_path: Path) -> None:
    path = tmp_path / "hypridle.conf"
    assert ib.save("a\n", path) is None
    backup = ib.save("b\n", path)
    assert backup is not None and backup.read_text() == "a\n" and path.read_text() == "b\n"
