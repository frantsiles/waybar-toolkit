"""Waybar stats output — prints JSON with CPU/RAM for a Waybar custom module.

Usage in Waybar config:
    "custom/stats": {
        "exec": "waybar-toolkit-stats",
        "return-type": "json",
        "interval": 2
    }

The bar text shows CPU and RAM; the tooltip adds temperatures, GPU, disk
and network rates, and the battery when there is one. A sleeping NVIDIA
GPU is not woken up to read it.
"""

from __future__ import annotations

import json
import sys
import time

from waybar_toolkit.processes.backend import ProcessBackend
from waybar_toolkit.resources import backend as rb


def tooltip_extra(sample: rb.Sample) -> list[str]:
    """Extra tooltip lines from a resources sample."""
    lines = []
    temps = []
    cpu_t, disk_t = rb.cpu_temperature(sample.sensors), rb.disk_temperature(sample.sensors)
    if cpu_t is not None:
        temps.append(f"CPU {cpu_t:.0f} °C")
    if disk_t is not None:
        temps.append(f"Disk {disk_t:.0f} °C")
    if temps:
        lines.append("Temp: " + " · ".join(temps))
    for g in sample.gpus:
        if g.sleeping:
            lines.append(f"GPU: {g.name} asleep")
            continue
        parts = [f"{g.busy_percent:.0f}%"] if g.busy_percent is not None else []
        if g.celsius is not None:
            parts.append(f"{g.celsius:.0f} °C")
        if g.vram_used_mb is not None and g.vram_total_mb:
            parts.append(f"VRAM {g.vram_used_mb / 1024:.1f}/{g.vram_total_mb / 1024:.1f} GB")
        lines.append(f"GPU: {' · '.join(parts) or g.name}")
    lines.append(f"Disk: ↓ {rb.format_rate(sample.disk_read)}  ↑ {rb.format_rate(sample.disk_write)}")
    lines.append(f"Net: ↓ {rb.format_rate(sample.net_rx)}  ↑ {rb.format_rate(sample.net_tx)}")
    for b in sample.batteries:
        text = f"Battery: {b.percent}% ({b.status})"
        if b.hours_left and b.status == "Discharging":
            text += f", {rb.format_hours(b.hours_left)} left"
        lines.append(text)
    return lines


def main() -> None:
    """Print a single JSON line with system stats for Waybar."""
    backend = ProcessBackend()
    sampler = rb.Sampler()

    # First calls seed the CPU jiffies and I/O counters baseline
    backend.get_system_stats()
    try:
        sampler.sample(with_gpu_processes=False)
    except Exception:
        sampler = None

    # Small delay to get meaningful deltas
    time.sleep(1)

    stats = backend.get_system_stats()
    extra: list[str] = []
    if sampler is not None:
        try:
            extra = tooltip_extra(sampler.sample(with_gpu_processes=False))
        except Exception:  # never break the bar for the optional details
            extra = []

    cpu = stats.cpu_percent_total
    mem_used_gb = stats.mem_used_kb / (1024 * 1024)
    mem_total_gb = stats.mem_total_kb / (1024 * 1024)
    mem_pct = (
        (stats.mem_used_kb / stats.mem_total_kb * 100)
        if stats.mem_total_kb > 0
        else 0
    )

    # Determine CSS class for styling
    if cpu >= 80 or mem_pct >= 90:
        css_class = "critical"
    elif cpu >= 50 or mem_pct >= 70:
        css_class = "warning"
    else:
        css_class = "normal"

    uptime = backend.format_uptime(stats.uptime_seconds)
    load = ", ".join(f"{avg:.2f}" for avg in stats.load_avg)

    tooltip = [
        f"CPU: {cpu:.1f}%",
        f"RAM: {mem_used_gb:.1f}/{mem_total_gb:.1f} GB ({mem_pct:.0f}%)",
        *extra,
        f"Processes: {stats.process_count}",
        f"Load: {load}",
        f"Uptime: {uptime}",
    ]
    output = {
        "text": f"CPU {cpu:.0f}% | RAM {mem_used_gb:.1f}G",
        "tooltip": "\n".join(tooltip),
        "class": css_class,
    }

    json.dump(output, sys.stdout)
    print()  # Newline for Waybar


if __name__ == "__main__":
    main()
