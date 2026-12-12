from __future__ import annotations

from pathlib import Path

from waybar_toolkit.resources import backend as rb


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_rate_meter() -> None:
    m = rb.RateMeter()
    assert m.rates({"a": (100, 0)}, now=10.0) == {"a": (0.0, 0.0)}
    assert m.rates({"a": (300, 50)}, now=12.0) == {"a": (100.0, 25.0)}
    assert m.rates({"a": (200, 50)}, now=13.0) == {"a": (0.0, 0.0)}  # counter reset never goes negative
    assert m.rates({"b": (1, 1)}, now=14.0) == {"b": (0.0, 0.0)}  # new device


def test_physical_disks_and_diskstats(tmp_path: Path) -> None:
    for name, model in (("nvme0n1", "KINGSTON  "), ("sda", "ST1000")):
        _w(tmp_path / "block" / name / "device" / "model", model)
        _w(tmp_path / "block" / name / "size", "2048")
    for name in ("zram0", "dm-0", "loop0"):
        _w(tmp_path / "block" / name / "size", "1")
    (tmp_path / "block" / "loop0" / "device").mkdir()
    disks = rb.physical_disks(tmp_path)
    assert [(d.name, d.model, d.size_bytes) for d in disks] == [
        ("nvme0n1", "KINGSTON", 1048576), ("sda", "ST1000", 1048576)]
    stats = (" 259 0 nvme0n1 10 0 200 5 20 0 400 9 0 0 0\n"
             " 259 1 nvme0n1p1 1 0 2 0 1 0 2 0 0 0 0\n"
             " 254 0 dm-0 1 0 99 0 1 0 99 0 0 0 0\n")
    assert rb.read_diskstats(stats, {"nvme0n1"}) == {"nvme0n1": (200 * 512, 400 * 512)}


def test_interfaces_and_netdev(tmp_path: Path) -> None:
    for name in ("wlo1", "eno1"):
        (tmp_path / "class" / "net" / name / "device").mkdir(parents=True)
    for name in ("lo", "docker0"):
        (tmp_path / "class" / "net" / name).mkdir(parents=True)
    assert rb.physical_interfaces(tmp_path) == ["eno1", "wlo1"]
    text = ("Inter-|   Receive |  Transmit\n face |bytes packets\n"
            "    lo: 15813 1 0 0 0 0 0 0 15813 1 0 0 0 0 0 0\n"
            "  wlo1: 1000 5 0 0 0 0 0 0 2000 7 0 0 0 0 0 0\n")
    assert rb.read_netdev(text, {"wlo1"}) == {"wlo1": (1000, 2000)}


def test_temperatures(tmp_path: Path) -> None:
    hw = tmp_path / "class" / "hwmon"
    _w(hw / "hwmon2" / "name", "nvme")
    _w(hw / "hwmon2" / "temp1_input", "44850")
    _w(hw / "hwmon2" / "temp1_label", "Composite")
    _w(hw / "hwmon10" / "name", "coretemp")
    _w(hw / "hwmon10" / "temp1_input", "57000")
    _w(hw / "hwmon10" / "temp1_label", "Package id 0")
    _w(hw / "hwmon10" / "temp10_input", "61000")
    _w(hw / "hwmon10" / "temp10_label", "Core 8")
    _w(hw / "hwmon3" / "name", "acpitz")
    _w(hw / "hwmon3" / "temp1_input", "bogus")
    sensors = rb.read_temperatures(tmp_path)
    assert [(s.chip, s.label, s.celsius) for s in sensors] == [
        ("nvme", "Composite", 44.85), ("coretemp", "Package id 0", 57.0), ("coretemp", "Core 8", 61.0)]
    assert rb.cpu_temperature(sensors) == 57.0
    assert rb.disk_temperature(sensors) == 44.85
    amd = [rb.Sensor("k10temp", "Tctl", 70.0)]
    assert rb.cpu_temperature(amd) == 70.0 and rb.cpu_temperature([]) is None


def test_batteries(tmp_path: Path) -> None:
    ps = tmp_path / "class" / "power_supply"
    _w(ps / "ADP1" / "type", "Mains")
    for k, v in {"type": "Battery", "present": "1", "capacity": "50", "status": "Discharging",
                 "current_now": "2000000", "voltage_now": "15000000", "charge_now": "3000000",
                 "charge_full": "6000000"}.items():
        _w(ps / "BAT0" / k, v)
    for k, v in {"type": "Battery", "capacity": "80", "status": "Charging", "power_now": "20000000",
                 "energy_now": "40000000", "energy_full": "50000000"}.items():
        _w(ps / "BAT1" / k, v)
    b0, b1 = rb.read_batteries(tmp_path)
    assert (b0.percent, b0.status, b0.watts, b0.hours_left) == (50, "Discharging", 30.0, 1.5)
    assert (b1.watts, b1.hours_left) == (20.0, 0.5)
    assert rb.format_hours(1.5) == "1:30"


def test_pressure() -> None:
    text = ("some avg10=1.50 avg60=0.00 avg300=0.00 total=11\n"
            "full avg10=0.25 avg60=0.00 avg300=0.00 total=11\n")
    assert rb.parse_pressure(text) == (1.5, 0.25)
    assert rb.parse_pressure("some avg10=3.00 avg60=0 avg300=0 total=1\n") == (3.0, 0.0)


def test_nvidia_parsers() -> None:
    gpus = rb.parse_nvidia_query("10, 712, 6144, 54.69, 8.21, NVIDIA GeForce RTX 2060\n"
                                 "[N/A], 1, 2, [N/A], [N/A], Other, GPU\n")
    assert (gpus[0].name, gpus[0].busy_percent, gpus[0].vram_used_mb, gpus[0].vram_total_mb) == (
        "NVIDIA GeForce RTX 2060", 10.0, 712, 6144)
    assert gpus[1].busy_percent is None and gpus[1].name == "Other, GPU"
    pmon = ("# gpu  pid  type  sm  mem  enc  dec  jpg  ofa  fb  ccpm  command\n"
            "# Idx    #   C/G   %    %    %    %    %    %  MB    MB  name\n"
            "    0  1986    G    -    -    -    -    -    -  85     0  Hyprland\n"
            "    0  2617  C+G    -    -    -    -    -    - 279     0  renderD128 --cr\n"
            "    0     -    -    -    -    -    -    -    -   -     -  -\n")
    procs = rb.parse_nvidia_pmon(pmon)
    assert [(p.pid, p.vram_mb) for p in procs] == [(2617, 279), (1986, 85)]


def test_sleeping_nvidia_is_not_woken(tmp_path: Path, monkeypatch) -> None:
    dev = tmp_path / "class" / "drm" / "card1" / "device"
    _w(dev / "power" / "runtime_status", "suspended")
    (tmp_path / "drivers" / "nvidia").mkdir(parents=True)
    (dev / "driver").symlink_to(tmp_path / "drivers" / "nvidia")
    called = []
    monkeypatch.setattr(rb, "_run", lambda cmd: called.append(cmd))
    gpus = rb.read_gpus(tmp_path, proc_root=tmp_path / "proc")
    assert [(g.vendor, g.sleeping) for g in gpus] == [("nvidia", True)] and called == []


def test_amd_gpu_from_sysfs(tmp_path: Path) -> None:
    dev = tmp_path / "class" / "drm" / "card0" / "device"
    _w(dev / "gpu_busy_percent", "37")
    _w(dev / "mem_info_vram_used", str(512 * 2**20))
    _w(dev / "mem_info_vram_total", str(8192 * 2**20))
    _w(dev / "hwmon" / "hwmon5" / "temp1_input", "61000")
    (tmp_path / "drivers" / "amdgpu").mkdir(parents=True)
    (dev / "driver").symlink_to(tmp_path / "drivers" / "amdgpu")
    (g,) = rb.read_gpus(tmp_path, proc_root=tmp_path / "proc")
    assert (g.vendor, g.busy_percent, g.vram_used_mb, g.vram_total_mb, g.celsius) == ("amd", 37, 512, 8192, 61.0)


def test_formatting() -> None:
    assert rb.format_rate(0) == "0 B/s"
    assert rb.format_rate(156_300) == "156.3 kB/s"
    assert rb.format_rate(2.5e9) == "2.5 GB/s"
    assert rb.format_bytes(6144 * 2**20) == "6.0 GB"
    assert rb.format_bytes(1000204886016) == "931.5 GB"


def test_waybar_tooltip_extra() -> None:
    from waybar_toolkit.processes.waybar_stats import tooltip_extra

    sample = rb.Sample(
        disks=[rb.DiskRate(rb.Disk("nvme0n1", "X", 1), 2_000_000, 0)],
        nets=[rb.NetRate("wlo1", 1500, 300)],
        sensors=[rb.Sensor("coretemp", "Package id 0", 57.0), rb.Sensor("nvme", "Composite", 45.0)],
        batteries=[rb.Battery("BAT0", 50, "Discharging", 10.0, 2.25)],
        pressure={},
        gpus=[rb.Gpu("RTX", "nvidia", busy_percent=10, vram_used_mb=512, vram_total_mb=6144, celsius=55),
              rb.Gpu("NVIDIA", "nvidia", sleeping=True)],
    )
    assert tooltip_extra(sample) == [
        "Temp: CPU 57 °C · Disk 45 °C",
        "GPU: 10% · 55 °C · VRAM 0.5/6.0 GB",
        "GPU: NVIDIA asleep",
        "Disk: ↓ 2.0 MB/s  ↑ 0 B/s",
        "Net: ↓ 1.5 kB/s  ↑ 300 B/s",
        "Battery: 50% (Discharging), 2:15 left",
    ]
