from __future__ import annotations

import pytest

from waybar_toolkit.quick import backend
from waybar_toolkit.quick.backend import (
    AudioDevice,
    clamp_temperature,
    mute_command,
    parse_devices,
    parse_power_profiles,
    set_power_profile,
    volume_command,
)

SINKS = [
    {
        "index": 61,
        "name": "alsa_output.hdmi-stereo",
        "description": "HDMI [MSI MAG241C]",
        "mute": False,
        "volume": {
            "front-left": {"value_percent": "40%"},
            "front-right": {"value_percent": "42%"},
        },
    },
    {
        "index": 63,
        "name": "alsa_output.analog-stereo",
        "description": "Built-in Audio Analog Stereo",
        "mute": True,
        "volume": {"front-left": {"value_percent": "69%"}},
    },
]

SOURCES = [
    {
        "name": "alsa_output.hdmi-stereo.monitor",
        "description": "Monitor of HDMI",
        "monitor_source": "alsa_output.hdmi-stereo",
        "volume": {"front-left": {"value_percent": "100%"}},
    },
    {
        "name": "alsa_input.usb-Q9-1.mono-fallback",
        "description": "Q9-1 Mono",
        "monitor_source": "",
        "volume": {"mono": {"value_percent": "100%"}},
    },
    {
        "name": "weird-monitor",
        "description": "Monitor without suffix",
        "properties": {"device.class": "monitor"},
        "volume": {},
    },
]


def test_parse_sinks() -> None:
    devs = parse_devices(SINKS, "alsa_output.analog-stereo")
    assert [(d.label, d.volume, d.muted, d.is_default) for d in devs] == [
        ("HDMI [MSI MAG241C]", 41, False, False),
        ("Built-in Audio Analog Stereo", 69, True, True),
    ]


def test_parse_sources_skips_monitors() -> None:
    devs = parse_devices(SOURCES, "alsa_input.usb-Q9-1.mono-fallback", inputs=True)
    assert [d.name for d in devs] == ["alsa_input.usb-Q9-1.mono-fallback"]
    assert devs[0].is_default and devs[0].volume == 100


def test_volume_and_mute_commands() -> None:
    dev = AudioDevice("alsa_output.x", "X", 50, False, True)
    assert volume_command(dev, 73.6, output=True) == [
        "pactl", "set-sink-volume", "alsa_output.x", "73%"
    ]
    assert volume_command(dev, 400, output=False)[-1] == "150%"
    assert volume_command(dev, -5, output=True)[-1] == "0%"
    assert mute_command(dev, True, output=False) == [
        "pactl", "set-source-mute", "alsa_output.x", "1"
    ]


def test_set_default_moves_streams(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run_user(argv, timeout=60):
        calls.append(list(argv))
        return backend.RunResult(True, "")

    monkeypatch.setattr(backend, "run_user", fake_run_user)
    monkeypatch.setattr(backend, "_pactl", lambda *a: '[{"index": 7}, {"index": 9}]')
    dev = AudioDevice("alsa_output.x", "X", 50, False, False)
    assert backend.set_default(dev, output=True).ok
    assert calls == [
        ["pactl", "set-default-sink", "alsa_output.x"],
        ["pactl", "move-sink-input", "7", "alsa_output.x"],
        ["pactl", "move-sink-input", "9", "alsa_output.x"],
    ]


PROFILES = """\
  performance:
    CpuDriver:\tintel_pstate
    Degraded:   no

* balanced:
    CpuDriver:\tintel_pstate
    PlatformDriver:\tplaceholder

  power-saver:
    CpuDriver:\tintel_pstate
    PlatformDriver:\tplaceholder
"""


def test_parse_power_profiles() -> None:
    pp = parse_power_profiles(PROFILES)
    assert pp.profiles == ("power-saver", "balanced", "performance")
    assert pp.active == "balanced"
    assert pp.degraded == ""


def test_power_profiles_degraded_and_missing_performance() -> None:
    text = PROFILES.replace("Degraded:   no", "Degraded:   yes (lap-detected)")
    assert parse_power_profiles(text).degraded == "yes (lap-detected)"
    two = "* balanced:\n    CpuDriver: x\n\n  power-saver:\n    CpuDriver: x\n"
    assert parse_power_profiles(two).profiles == ("power-saver", "balanced")


def test_set_power_profile_rejects_unknown() -> None:
    assert not set_power_profile("turbo; rm -rf ~").ok


@pytest.mark.parametrize(
    ("kelvin", "expected"),
    [(4500, 4500), (4549, 4500), (4551, 4600), (1000, 2500), (9000, 6000)],
)
def test_clamp_temperature(kelvin: int, expected: int) -> None:
    assert clamp_temperature(kelvin) == expected
