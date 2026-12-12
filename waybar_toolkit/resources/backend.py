"""Read disk, network, GPU, temperature, battery and pressure data.

Everything comes from procfs/sysfs, except NVIDIA GPUs (``nvidia-smi``).
No root needed and no GTK import. Paths are parameters so the parsers can
be tested on a fake tree.

Laptops with a hybrid NVIDIA GPU: ``nvidia-smi`` wakes the GPU up if it is
suspended, which costs battery. :func:`read_gpus` checks the PCI runtime
power state first and only reports "sleeping" in that case.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

SECTOR = 512
SYS = Path("/sys")
PROC = Path("/proc")


def _read(path: Path | str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def _int(path: Path | str) -> int | None:
    text = _read(path)
    try:
        return int(text) if text is not None else None
    except ValueError:
        return None


# ----------------------------------------------------------------------
# Rates
# ----------------------------------------------------------------------


class RateMeter:
    """Turns ever-growing counters into per-second rates."""

    def __init__(self) -> None:
        self._prev: dict[str, tuple[float, tuple[int, ...]]] = {}

    def rates(self, counters: dict[str, tuple[int, ...]], now: float | None = None) -> dict[str, tuple[float, ...]]:
        now = time.monotonic() if now is None else now
        out = {}
        for key, values in counters.items():
            prev = self._prev.get(key)
            if prev is None or now <= prev[0]:
                out[key] = tuple(0.0 for _ in values)
            else:
                dt = now - prev[0]
                out[key] = tuple(max(0.0, (v - p) / dt) for v, p in zip(values, prev[1]))
        self._prev = {k: (now, v) for k, v in counters.items()}
        return out


# ----------------------------------------------------------------------
# Disks
# ----------------------------------------------------------------------


@dataclass
class Disk:
    name: str
    model: str
    size_bytes: int


def physical_disks(sys_root: Path = SYS) -> list[Disk]:
    """Whole disks backed by hardware (skips loop, zram, dm, partitions)."""
    disks = []
    try:
        names = sorted(os.listdir(sys_root / "block"))
    except OSError:
        return []
    for name in names:
        base = sys_root / "block" / name
        if not (base / "device").exists() or name.startswith(("loop", "ram", "zram")):
            continue
        model = (_read(base / "device" / "model") or "").strip()
        disks.append(Disk(name, model, (_int(base / "size") or 0) * SECTOR))
    return disks


def read_diskstats(text: str, names: set[str]) -> dict[str, tuple[int, int]]:
    """Bytes read/written per disk from /proc/diskstats."""
    out = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 10 and parts[2] in names:
            out[parts[2]] = (int(parts[5]) * SECTOR, int(parts[9]) * SECTOR)
    return out


# ----------------------------------------------------------------------
# Network
# ----------------------------------------------------------------------


def physical_interfaces(sys_root: Path = SYS) -> list[str]:
    """Interfaces with real hardware behind them (no lo, docker, veth…)."""
    try:
        names = sorted(os.listdir(sys_root / "class" / "net"))
    except OSError:
        return []
    return [n for n in names if (sys_root / "class" / "net" / n / "device").exists()]


def read_netdev(text: str, names: set[str]) -> dict[str, tuple[int, int]]:
    """Bytes received/sent per interface from /proc/net/dev."""
    out = {}
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        name, data = line.split(":", 1)
        name = name.strip()
        fields_ = data.split()
        if name in names and len(fields_) >= 9:
            out[name] = (int(fields_[0]), int(fields_[8]))
    return out


# ----------------------------------------------------------------------
# Temperatures
# ----------------------------------------------------------------------


@dataclass
class Sensor:
    chip: str
    label: str
    celsius: float


def read_temperatures(sys_root: Path = SYS) -> list[Sensor]:
    sensors = []
    base = sys_root / "class" / "hwmon"
    try:
        hwmons = sorted(os.listdir(base), key=lambda n: int(re.sub(r"\D", "", n) or 0))
    except OSError:
        return []
    for hw in hwmons:
        chip = _read(base / hw / "name") or hw
        try:
            files = sorted(f for f in os.listdir(base / hw) if re.fullmatch(r"temp\d+_input", f))
        except OSError:
            continue
        for f in sorted(files, key=lambda f: int(re.sub(r"\D", "", f))):
            value = _int(base / hw / f)
            if value is None:
                continue
            label = _read(base / hw / f.replace("_input", "_label")) or ""
            sensors.append(Sensor(chip, label, value / 1000))
    return sensors


def cpu_temperature(sensors: list[Sensor]) -> float | None:
    """Package temperature (Intel coretemp, AMD k10temp/zenpower)."""
    for chip, labels in (("coretemp", ("Package id 0",)), ("k10temp", ("Tctl", "Tdie")),
                         ("zenpower", ("Tdie", "Tctl")), ("cpu_thermal", ("",))):
        for s in sensors:
            if s.chip == chip and (s.label in labels or labels == ("",)):
                return s.celsius
    hits = [s.celsius for s in sensors if s.chip == "coretemp"]
    return max(hits) if hits else None


def disk_temperature(sensors: list[Sensor]) -> float | None:
    for s in sensors:
        if s.chip in ("nvme", "drivetemp") and s.label in ("Composite", ""):
            return s.celsius
    return None


# ----------------------------------------------------------------------
# Battery
# ----------------------------------------------------------------------


@dataclass
class Battery:
    name: str
    percent: int
    status: str  # Charging / Discharging / Full / Not charging / Unknown
    watts: float | None
    hours_left: float | None  # to empty when discharging, to full when charging


def read_batteries(sys_root: Path = SYS) -> list[Battery]:
    base = sys_root / "class" / "power_supply"
    out = []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    for name in names:
        d = base / name
        if _read(d / "type") != "Battery" or _read(d / "present") == "0":
            continue
        percent = _int(d / "capacity") or 0
        status = _read(d / "status") or "Unknown"
        power = _int(d / "power_now")  # µW
        current, voltage = _int(d / "current_now"), _int(d / "voltage_now")  # µA, µV
        if power is None and current is not None and voltage is not None:
            power = current * voltage // 1_000_000
        watts = power / 1_000_000 if power else None
        hours = None
        energy_now, energy_full = _int(d / "energy_now"), _int(d / "energy_full")  # µWh
        charge_now, charge_full = _int(d / "charge_now"), _int(d / "charge_full")  # µAh
        if status == "Discharging":
            if energy_now and power:
                hours = energy_now / power
            elif charge_now and current:
                hours = charge_now / current
        elif status == "Charging":
            if energy_now is not None and energy_full and power:
                hours = (energy_full - energy_now) / power
            elif charge_now is not None and charge_full and current:
                hours = (charge_full - charge_now) / current
        out.append(Battery(name, percent, status, watts, hours))
    return out


# ----------------------------------------------------------------------
# Pressure stall information
# ----------------------------------------------------------------------


def parse_pressure(text: str) -> tuple[float, float]:
    """(some avg10, full avg10) percentages."""
    values = {"some": 0.0, "full": 0.0}
    for line in text.splitlines():
        kind, _, rest = line.partition(" ")
        m = re.search(r"avg10=([\d.]+)", rest)
        if kind in values and m:
            values[kind] = float(m.group(1))
    return values["some"], values["full"]


def read_pressure(proc_root: Path = PROC) -> dict[str, tuple[float, float]]:
    out = {}
    for kind in ("cpu", "memory", "io"):
        text = _read(proc_root / "pressure" / kind)
        if text is not None:
            out[kind] = parse_pressure(text)
    return out


# ----------------------------------------------------------------------
# GPU
# ----------------------------------------------------------------------


@dataclass
class GpuProcess:
    pid: int
    name: str
    vram_mb: int


@dataclass
class Gpu:
    name: str
    vendor: str  # "nvidia" | "amd" | "intel" | other driver name
    sleeping: bool = False
    busy_percent: float | None = None
    vram_used_mb: int | None = None
    vram_total_mb: int | None = None
    celsius: float | None = None
    watts: float | None = None
    processes: list[GpuProcess] = field(default_factory=list)


def _drm_cards(sys_root: Path) -> list[Path]:
    base = sys_root / "class" / "drm"
    try:
        names = sorted(n for n in os.listdir(base) if re.fullmatch(r"card\d+", n))
    except OSError:
        return []
    return [base / n / "device" for n in names]


def parse_nvidia_query(text: str) -> list[Gpu]:
    gpus = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            continue

        def num(s: str) -> float | None:
            try:
                return float(s)
            except ValueError:
                return None

        util, used, total, temp, power = (num(p) for p in parts[:5])
        gpus.append(Gpu(", ".join(parts[5:]), "nvidia", busy_percent=util,
                        vram_used_mb=int(used) if used is not None else None,
                        vram_total_mb=int(total) if total is not None else None,
                        celsius=temp, watts=power))
    return gpus


def parse_nvidia_pmon(text: str) -> list[GpuProcess]:
    """``nvidia-smi pmon -c 1 -s m``: VRAM per process (graphics too)."""
    out = []
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 5 or not parts[1].isdigit():
            continue
        fb = next((p for p in parts[3:] if p.isdigit()), None)
        out.append(GpuProcess(int(parts[1]), parts[-1], int(fb) if fb else 0))
    out.sort(key=lambda p: -p.vram_mb)
    return out


def _run(cmd: list[str]) -> str | None:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def read_gpus(sys_root: Path = SYS, with_processes: bool = True, proc_root: Path = PROC) -> list[Gpu]:
    gpus: list[Gpu] = []
    nvidia_awake = False
    nvidia_seen = False
    for dev in _drm_cards(sys_root):
        driver = os.path.basename(os.path.realpath(dev / "driver")) if (dev / "driver").exists() else ""
        if driver == "nvidia":
            nvidia_seen = True
            if _read(dev / "power" / "runtime_status") == "suspended":
                gpus.append(Gpu("NVIDIA", "nvidia", sleeping=True))
            else:
                nvidia_awake = True
            continue
        busy = _int(dev / "gpu_busy_percent")
        used, total = _int(dev / "mem_info_vram_used"), _int(dev / "mem_info_vram_total")
        if busy is None and used is None:
            continue  # nothing useful to show (e.g. Intel without i915 stats)
        temp = None
        try:
            for hw in os.listdir(dev / "hwmon"):
                value = _int(dev / "hwmon" / hw / "temp1_input")
                if value is not None:
                    temp = value / 1000
        except OSError:
            pass
        vendor = {"amdgpu": "amd", "i915": "intel", "xe": "intel"}.get(driver, driver)
        gpus.append(Gpu(vendor.upper() if vendor in ("amd",) else vendor.capitalize(), vendor,
                        busy_percent=busy, celsius=temp,
                        vram_used_mb=used // 2**20 if used is not None else None,
                        vram_total_mb=total // 2**20 if total is not None else None))
    if nvidia_awake or (not nvidia_seen and (proc_root / "driver" / "nvidia").exists()):
        text = _run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,"
                     "temperature.gpu,power.draw,name", "--format=csv,noheader,nounits"])
        found = parse_nvidia_query(text or "")
        if found and with_processes:
            procs = parse_nvidia_pmon(_run(["nvidia-smi", "pmon", "-c", "1", "-s", "m"]) or "")
            for proc in procs:  # pmon cuts the command name; /proc has it whole
                proc.name = _read(f"/proc/{proc.pid}/comm") or proc.name
            found[0].processes = procs
        gpus = found + gpus
    return gpus


# ----------------------------------------------------------------------
# One sample of everything
# ----------------------------------------------------------------------


@dataclass
class DiskRate:
    disk: Disk
    read_bps: float
    write_bps: float


@dataclass
class NetRate:
    name: str
    rx_bps: float
    tx_bps: float


@dataclass
class Sample:
    disks: list[DiskRate]
    nets: list[NetRate]
    sensors: list[Sensor]
    batteries: list[Battery]
    pressure: dict[str, tuple[float, float]]
    gpus: list[Gpu]
    swap_used_kb: int = 0
    swap_total_kb: int = 0

    @property
    def disk_read(self) -> float:
        return sum(d.read_bps for d in self.disks)

    @property
    def disk_write(self) -> float:
        return sum(d.write_bps for d in self.disks)

    @property
    def net_rx(self) -> float:
        return sum(n.rx_bps for n in self.nets)

    @property
    def net_tx(self) -> float:
        return sum(n.tx_bps for n in self.nets)


class Sampler:
    """Keeps the previous counters so each sample() gives rates."""

    def __init__(self, sys_root: Path = SYS, proc_root: Path = PROC) -> None:
        self._sys, self._proc = sys_root, proc_root
        self._disks = physical_disks(sys_root)
        self._ifaces = physical_interfaces(sys_root)
        self._disk_meter = RateMeter()
        self._net_meter = RateMeter()

    def sample(self, with_gpu_processes: bool = True) -> Sample:
        now = time.monotonic()
        disk_counts = read_diskstats(_read(self._proc / "diskstats") or "", {d.name for d in self._disks})
        disk_rates = self._disk_meter.rates(disk_counts, now)
        net_counts = read_netdev(_read(self._proc / "net" / "dev") or "", set(self._ifaces))
        net_rates = self._net_meter.rates(net_counts, now)
        swap_total = swap_free = 0
        for line in (_read(self._proc / "meminfo") or "").splitlines():
            if line.startswith("SwapTotal:"):
                swap_total = int(line.split()[1])
            elif line.startswith("SwapFree:"):
                swap_free = int(line.split()[1])
        return Sample(
            disks=[DiskRate(d, *disk_rates.get(d.name, (0.0, 0.0))) for d in self._disks],
            nets=[NetRate(n, *net_rates[n]) for n in self._ifaces if n in net_rates],
            sensors=read_temperatures(self._sys),
            batteries=read_batteries(self._sys),
            pressure=read_pressure(self._proc),
            gpus=read_gpus(self._sys, with_gpu_processes, self._proc),
            swap_used_kb=swap_total - swap_free,
            swap_total_kb=swap_total,
        )


# ----------------------------------------------------------------------
# Formatting
# ----------------------------------------------------------------------


def format_rate(bps: float) -> str:
    for unit, size in (("GB/s", 1e9), ("MB/s", 1e6), ("kB/s", 1e3)):
        if bps >= size:
            return f"{bps / size:.1f} {unit}"
    return f"{bps:.0f} B/s"


def format_bytes(n: float) -> str:
    """Binary sizes (like the rest of the app: 31.2 GB of RAM = 31.2 GiB)."""
    for unit, size in (("TB", 2**40), ("GB", 2**30), ("MB", 2**20), ("kB", 2**10)):
        if n >= size:
            return f"{n / size:.1f} {unit}"
    return f"{n:.0f} B"


def format_hours(hours: float) -> str:
    total = int(round(hours * 60))
    return f"{total // 60}:{total % 60:02d}"
