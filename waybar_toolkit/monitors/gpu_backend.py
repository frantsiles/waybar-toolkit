"""GPU vendor detection and basic metrics (usage, memory, temperature).

Vendor detection reads the PCI vendor ID of each DRM card from sysfs, so it
never has to spawn a process (and never wakes a sleeping discrete GPU just
to find out what it is). ``lspci`` is only used as a fallback.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

NA = "N/A"

DRM_ROOT = Path("/sys/class/drm")

# PCI vendor IDs
PCI_VENDORS = {
    "0x10de": "Nvidia",
    "0x8086": "Intel",
    "0x1002": "AMD",
}

# lspci device classes that correspond to a GPU
_LSPCI_GPU_CLASS = re.compile(
    r"VGA compatible controller|3D controller|Display controller"
)

_CARD_NAME = re.compile(r"card\d+")


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _empty_metrics() -> dict[str, str]:
    return {"usage": NA, "memory": NA, "temperature": NA}


class GPUBackend:
    """Unified backend for GPU information across vendors (Nvidia, Intel, AMD).

    ``get_gpu_info()`` returns ``{"vendor": str, "details": dict | str}``.
    When a vendor is known, ``details`` is a dict with the string keys
    ``usage``, ``memory`` and ``temperature`` (each ``"N/A"`` if unknown).
    """

    def __init__(self, drm_root: Path = DRM_ROOT) -> None:
        self._drm_root = drm_root
        self._device_path: Path | None = None
        self.gpu_info: dict[str, Any] = {}
        self._detect_gpu_vendor()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _run_safe(self, cmd: list[str], timeout: int = 5) -> str | None:
        """Run a command; return stdout only if it exited successfully."""
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout
            )
        except subprocess.TimeoutExpired:
            logger.warning("Command timed out: %s", " ".join(cmd))
            return None
        except OSError:
            logger.warning("Command not found: %s", cmd[0])
            return None
        if result.returncode != 0:
            logger.warning(
                "Command failed (%s): %s %s",
                result.returncode,
                " ".join(cmd),
                result.stderr.strip(),
            )
            return None
        return result.stdout

    # ------------------------------------------------------------------
    # Vendor detection
    # ------------------------------------------------------------------

    def _detect_from_sysfs(self) -> tuple[str, Path] | None:
        """Return (vendor, device_path) of the primary GPU, via sysfs."""
        try:
            cards = sorted(
                p for p in self._drm_root.iterdir() if _CARD_NAME.fullmatch(p.name)
            )
        except OSError:
            return None

        found: list[tuple[str, Path, bool]] = []
        for card in cards:
            device = card / "device"
            vendor = PCI_VENDORS.get((_read(device / "vendor") or "").lower())
            if vendor is None:
                continue
            is_boot_vga = _read(device / "boot_vga") == "1"
            found.append((vendor, device, is_boot_vga))

        if not found:
            return None
        # Prefer the GPU the firmware booted on (the one driving the displays)
        found.sort(key=lambda item: not item[2])
        vendor, device, _ = found[0]
        return vendor, device

    def _detect_from_lspci(self) -> str | None:
        """Fallback: look for a known vendor on lspci's GPU lines only."""
        output = self._run_safe(["lspci"])
        if not output:
            return None
        for line in output.splitlines():
            if not _LSPCI_GPU_CLASS.search(line):
                continue
            # "01:00.0 VGA compatible controller: NVIDIA Corporation ..."
            description = line.split(":", 2)[-1]
            for vendor, keyword in (
                ("Nvidia", "NVIDIA"),
                ("AMD", "AMD"),
                ("AMD", "ATI"),
                ("Intel", "Intel"),
            ):
                if keyword in description:
                    return vendor
        return None

    def _detect_gpu_vendor(self) -> None:
        vendor = "Unknown"
        details: Any = "Could not determine GPU vendor."

        sysfs = self._detect_from_sysfs()
        if sysfs is not None:
            vendor, self._device_path = sysfs
        else:
            vendor = self._detect_from_lspci() or "Unknown"

        if vendor == "Nvidia":
            details = self._get_nvidia_info()
        elif vendor == "AMD":
            details = self._get_amd_info()
        elif vendor == "Intel":
            details = self._get_intel_info()

        self.gpu_info = {"vendor": vendor, "details": details}

    # ------------------------------------------------------------------
    # Per-vendor metrics
    # ------------------------------------------------------------------

    def _get_nvidia_info(self) -> dict[str, str]:
        """Read metrics with nvidia-smi's machine-readable query mode."""
        output = self._run_safe(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ]
        )
        return self._parse_nvidia_csv(output) if output else _empty_metrics()

    @staticmethod
    def _parse_nvidia_csv(output: str) -> dict[str, str]:
        """Parse 'util, mem_used, mem_total, temp' (first GPU line)."""
        info = _empty_metrics()
        line = output.strip().splitlines()[0] if output.strip() else ""
        fields = [f.strip() for f in line.split(",")]
        if len(fields) < 4:
            return info

        def num(value: str) -> int | None:
            try:
                return int(float(value))
            except ValueError:  # e.g. "[N/A]" or "[Not Supported]"
                return None

        usage, mem_used, mem_total, temp = (num(f) for f in fields[:4])
        if usage is not None:
            info["usage"] = f"{usage}%"
        if mem_used is not None and mem_total is not None:
            info["memory"] = f"{mem_used}/{mem_total} MiB"
        if temp is not None:
            info["temperature"] = f"{temp}°C"
        return info

    def _hwmon_temperature(self) -> str | None:
        if self._device_path is None:
            return None
        for temp_file in sorted(self._device_path.glob("hwmon/hwmon*/temp1_input")):
            raw = _read(temp_file)
            if raw and raw.isdigit():
                return f"{int(raw) // 1000}°C"
        return None

    def _get_amd_info(self) -> dict[str, str]:
        """amdgpu exposes usage, VRAM and temperature directly in sysfs."""
        info = _empty_metrics()
        if self._device_path is None:
            return info
        dev = self._device_path

        busy = _read(dev / "gpu_busy_percent")
        if busy and busy.isdigit():
            info["usage"] = f"{busy}%"

        used = _read(dev / "mem_info_vram_used")
        total = _read(dev / "mem_info_vram_total")
        if used and total and used.isdigit() and total.isdigit():
            mib = 1024 * 1024
            info["memory"] = f"{int(used) // mib}/{int(total) // mib} MiB"

        temp = self._hwmon_temperature()
        if temp:
            info["temperature"] = temp
        return info

    def _get_intel_info(self) -> dict[str, str]:
        """i915/xe have no simple usage counter in sysfs; report temp if any."""
        info = _empty_metrics()
        temp = self._hwmon_temperature()
        if temp:
            info["temperature"] = temp
        return info

    def get_gpu_info(self) -> dict[str, Any]:
        """Return the collected GPU information."""
        return self.gpu_info
