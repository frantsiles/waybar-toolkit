from __future__ import annotations

from pathlib import Path

import pytest

from waybar_toolkit.monitors.gpu_backend import GPUBackend
from waybar_toolkit.waybar_gpu_module import format_gpu_info


def _make_card(
    root: Path, name: str, vendor: str, boot_vga: str | None = None
) -> Path:
    device = root / name / "device"
    device.mkdir(parents=True)
    (device / "vendor").write_text(f"{vendor}\n")
    if boot_vga is not None:
        (device / "boot_vga").write_text(f"{boot_vga}\n")
    return device


@pytest.fixture
def no_commands(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Record commands instead of running them; all of them 'fail'."""
    calls: list[list[str]] = []

    def fake_run(self: GPUBackend, cmd: list[str], timeout: int = 5) -> None:
        calls.append(cmd)
        return None

    monkeypatch.setattr(GPUBackend, "_run_safe", fake_run)
    return calls


def test_detects_amd_and_reads_sysfs_metrics(
    tmp_path: Path, no_commands: list[list[str]]
) -> None:
    device = _make_card(tmp_path, "card0", "0x1002", boot_vga="1")
    (device / "gpu_busy_percent").write_text("37\n")
    (device / "mem_info_vram_used").write_text(f"{512 * 1024 * 1024}\n")
    (device / "mem_info_vram_total").write_text(f"{8192 * 1024 * 1024}\n")
    hwmon = device / "hwmon" / "hwmon3"
    hwmon.mkdir(parents=True)
    (hwmon / "temp1_input").write_text("54000\n")

    info = GPUBackend(drm_root=tmp_path).get_gpu_info()

    assert info["vendor"] == "AMD"
    assert info["details"] == {
        "usage": "37%",
        "memory": "512/8192 MiB",
        "temperature": "54°C",
    }
    assert no_commands == []  # sysfs only, no lspci / nvidia-smi


def test_prefers_boot_vga_card_on_hybrid_systems(
    tmp_path: Path, no_commands: list[list[str]]
) -> None:
    _make_card(tmp_path, "card0", "0x10de", boot_vga="0")
    _make_card(tmp_path, "card1", "0x8086", boot_vga="1")

    info = GPUBackend(drm_root=tmp_path).get_gpu_info()

    assert info["vendor"] == "Intel"
    # The sleeping Nvidia dGPU must not be woken up via nvidia-smi
    assert not any(cmd[0] == "nvidia-smi" for cmd in no_commands)


def test_ignores_connector_entries_and_unknown_vendors(
    tmp_path: Path, no_commands: list[list[str]]
) -> None:
    _make_card(tmp_path, "card0", "0x1234")
    (tmp_path / "card0-HDMI-A-1").mkdir()

    info = GPUBackend(drm_root=tmp_path).get_gpu_info()

    assert info["vendor"] == "Unknown"
    assert no_commands == [["lspci"]]


def test_lspci_fallback_only_looks_at_gpu_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lspci = (
        "00:00.0 Host bridge: Intel Corporation Device 4621\n"
        "00:14.3 Network controller: Intel Corporation Wi-Fi 6E\n"
        "03:00.0 VGA compatible controller: Advanced Micro Devices, Inc. "
        "[AMD/ATI] Navi 23\n"
    )

    def fake_run(self: GPUBackend, cmd: list[str], timeout: int = 5) -> str | None:
        return lspci if cmd == ["lspci"] else None

    monkeypatch.setattr(GPUBackend, "_run_safe", fake_run)

    info = GPUBackend(drm_root=tmp_path / "missing").get_gpu_info()

    assert info["vendor"] == "AMD"


def test_run_safe_returns_none_on_nonzero_exit() -> None:
    backend = GPUBackend.__new__(GPUBackend)
    assert backend._run_safe(["false"]) is None
    assert backend._run_safe(["true"]) == ""
    assert backend._run_safe(["definitely-not-a-command-xyz"]) is None


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (
            "45, 1234, 8192, 61\n",
            {"usage": "45%", "memory": "1234/8192 MiB", "temperature": "61°C"},
        ),
        (
            "[N/A], 300, 4096, 40\n",
            {"usage": "N/A", "memory": "300/4096 MiB", "temperature": "40°C"},
        ),
        ("", {"usage": "N/A", "memory": "N/A", "temperature": "N/A"}),
    ],
)
def test_parse_nvidia_csv(output: str, expected: dict[str, str]) -> None:
    assert GPUBackend._parse_nvidia_csv(output) == expected


def test_nvidia_query_uses_csv_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_card(tmp_path, "card1", "0x10de", boot_vga="1")
    seen: list[list[str]] = []

    def fake_run(self: GPUBackend, cmd: list[str], timeout: int = 5) -> str | None:
        seen.append(cmd)
        return "10, 100, 200, 50\n" if cmd[0] == "nvidia-smi" else None

    monkeypatch.setattr(GPUBackend, "_run_safe", fake_run)

    info = GPUBackend(drm_root=tmp_path).get_gpu_info()

    assert info["vendor"] == "Nvidia"
    assert info["details"]["usage"] == "10%"
    assert "--format=csv,noheader,nounits" in seen[0]


def test_format_gpu_info_reads_nested_details() -> None:
    info = {
        "vendor": "Nvidia",
        "details": {"usage": "45%", "memory": "1234/8192 MiB", "temperature": "61°C"},
    }
    assert format_gpu_info(info) == "⚡ GPU: 61°C | Uso: 45% | Mem: 1234/8192 MiB"


def test_format_gpu_info_shows_partial_data() -> None:
    info = {
        "vendor": "Intel",
        "details": {"usage": "N/A", "memory": "N/A", "temperature": "48°C"},
    }
    assert format_gpu_info(info) == "⚡ GPU: 48°C"


def test_format_gpu_info_without_data() -> None:
    assert format_gpu_info({"vendor": "Unknown", "details": "x"}).endswith(
        "Datos no disponibles"
    )
