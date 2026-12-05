from __future__ import annotations

import pytest

from waybar_toolkit.monitors import brightness
from waybar_toolkit.monitors.brightness import BrightnessBackend, _vcp_arg


def test_vcp_arg_is_hex() -> None:
    # ddcutil parses feature codes as hex: 0x10 must be "10", not "16"
    assert _vcp_arg(0x10) == "10"
    assert _vcp_arg(0x12) == "12"
    assert _vcp_arg(0x0B) == "0B"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> tuple[BrightnessBackend, list]:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int = 10) -> str | None:
        calls.append(cmd)
        if cmd[:2] == ["ddcutil", "getvcp"]:
            return "VCP code 0x10 (Brightness): current value = 70, max value = 100\n"
        return ""

    monkeypatch.setattr(brightness, "_run_safe", fake_run)
    b = BrightnessBackend.__new__(BrightnessBackend)
    b._backlight_device = None
    b._backlight_max = 100
    b._ddc_displays = {"DP-1": 2}
    b._ddc_by_model = {}
    return b, calls


def test_brightness_uses_vcp_10(backend: tuple[BrightnessBackend, list]) -> None:
    b, calls = backend
    assert b.get_brightness("DP-1") == 70
    assert b.set_brightness("DP-1", 55)
    assert calls == [
        ["ddcutil", "getvcp", "10", "--display", "2"],
        ["ddcutil", "setvcp", "10", "55", "--display", "2"],
    ]


def test_contrast_uses_vcp_12(backend: tuple[BrightnessBackend, list]) -> None:
    b, calls = backend
    b.get_contrast("DP-1")
    b.set_contrast("DP-1", 40)
    assert calls[0][2] == "12"
    assert calls[1][2] == "12"
