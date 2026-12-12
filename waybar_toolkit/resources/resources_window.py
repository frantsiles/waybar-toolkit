"""Resources page — CPU, memory, disks, network, GPU, temperatures, battery."""

from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.processes.backend import ProcessBackend  # noqa: E402
from waybar_toolkit.resources import backend as rb  # noqa: E402
from waybar_toolkit.resources.chart import SeriesChart  # noqa: E402
from waybar_toolkit.utils.background import run_in_background  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

REFRESH_MS = 2000

CSS = """
.rs-card {
    border-radius: 10px;
    padding: 10px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.rs-title { font-weight: bold; font-size: 13px; }
.rs-value { font-weight: bold; font-size: 13px; }
.rs-line { font-size: 11px; color: alpha(@window_fg_color, 0.7); }
.rs-legend { font-size: 11px; }
.rs-dot-accent { color: @accent_bg_color; }
.rs-dot-green { color: rgb(89, 204, 115); }
.rs-dot-orange { color: rgb(242, 158, 64); }
"""

_BATTERY_STATUS = {
    "Charging": N_("Charging"),
    "Discharging": N_("On battery"),
    "Full": N_("Full"),
    "Not charging": N_("Plugged in, not charging"),
}


def _temp(value: float | None) -> str | None:
    return None if value is None else f"{value:.0f} °C"


def _pressure(value: float | None) -> str | None:
    return None if value is None else f"{value:.1f}\u00a0%"


def _rate(bps: float) -> str:
    """A rate that never wraps in the middle ("0 B/" + "s")."""
    return rb.format_rate(bps).replace(" ", "\u00a0")


class _Card(Gtk.Box):
    """Title + headline value, optional chart and legend, detail lines."""

    def __init__(self, title: str, chart: SeriesChart | None = None, legend: list[tuple[str, str]] | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("rs-card")
        head = Gtk.Box(spacing=8)
        label = Gtk.Label(label=title, xalign=0, hexpand=True)
        label.add_css_class("rs-title")
        head.append(label)
        self.value = Gtk.Label(xalign=1)
        self.value.add_css_class("rs-value")
        head.append(self.value)
        self.append(head)
        self.chart = chart
        if chart is not None:
            self.append(chart)
        self.legend: list[Gtk.Label] = []
        if legend:
            row = Gtk.Box(spacing=14)
            for color, _text in legend:
                box = Gtk.Box(spacing=4)
                dot = Gtk.Label(label="●")
                dot.add_css_class(f"rs-dot-{color}")
                box.append(dot)
                text = Gtk.Label(xalign=0)
                text.add_css_class("rs-legend")
                box.append(text)
                self.legend.append(text)
                row.append(box)
            self.append(row)
        self._lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.append(self._lines)

    def set_lines(self, lines: list[str | tuple[str, str]]) -> None:
        """Each line: text, or (text, tooltip)."""
        child = self._lines.get_first_child()
        labels = []
        while child:
            labels.append(child)
            child = child.get_next_sibling()
        for i, line in enumerate(lines):
            text, tip = (line, None) if isinstance(line, str) else line
            if i < len(labels):
                label = labels[i]
            else:
                label = Gtk.Label(xalign=0, wrap=True)
                label.add_css_class("rs-line")
                self._lines.append(label)
            label.set_text(text)
            label.set_tooltip_text(tip)
            label.set_visible(True)
        for label in labels[len(lines):]:
            label.set_visible(False)


class ResourcesPage(Page):
    """Live overview of the machine's resources."""

    TITLE = N_("Resources")
    DEFAULT_SIZE = (820, 720)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        self._procs = ProcessBackend()
        self._sampler = rb.Sampler()
        self._busy = False
        self._gpu_cards: list[_Card] = []
        self._battery_card: _Card | None = None

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.append(scroll)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("start", "end", "top", "bottom"):
            getattr(body, f"set_margin_{side}")(12)
        scroll.set_child(body)

        self._grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        body.append(self._grid)

        self._cpu = _Card(_("Processor"), SeriesChart(["accent"]))
        self._mem = _Card(_("Memory"), SeriesChart(["accent"]))
        rate = lambda v: rb.format_rate(v)  # noqa: E731
        self._disk = _Card(_("Disks"), SeriesChart(["accent", "orange"], None, 50_000, rate),
                           [("accent", ""), ("orange", "")])
        self._net = _Card(_("Network"), SeriesChart(["accent", "green"], None, 10_000, rate),
                          [("accent", ""), ("green", "")])
        self._cards = [self._cpu, self._mem, self._disk, self._net]
        self._place()

        self._sensors = Gtk.Expander(label=_("All temperatures"))
        self._sensor_grid = Gtk.Grid(column_spacing=16, row_spacing=2, margin_top=6)
        self._sensors.set_child(self._sensor_grid)
        body.append(self._sensors)

        self._status = Gtk.Label(xalign=0, margin_start=12, margin_bottom=6)
        self._status.add_css_class("rs-line")
        self.append(self._status)

        self._tick()
        self._timer = GLib.timeout_add(REFRESH_MS, self._tick)
        self.connect("unrealize", self._on_unrealize)

    def _place(self) -> None:
        child = self._grid.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self._grid.remove(child)
            child = nxt
        for i, card in enumerate(self._cards):
            self._grid.attach(card, i % 2, i // 2, 1, 1)

    # ------------------------------------------------------------------
    # Sampling (in a worker thread; nvidia-smi takes ~50-100 ms)
    # ------------------------------------------------------------------

    def _tick(self) -> bool:
        if self._busy:
            return True
        self._busy = True

        def work():
            try:
                return self._procs.get_system_stats(), self._sampler.sample()
            except Exception as exc:  # reported in the status line, keeps ticking
                return exc

        def done(result) -> bool:
            self._busy = False
            if isinstance(result, BaseException):
                self._status.set_text("✘ " + str(result))
            else:
                try:
                    self._show(*result)
                except Exception:  # never let the timer die on a display bug
                    logger.exception("Could not show resource sample")
            return False

        run_in_background(work, done, GLib.idle_add)
        return True

    def _on_unrealize(self, *_args) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------

    def _show(self, stats, sample: rb.Sample) -> None:
        cpu_temp = rb.cpu_temperature(sample.sensors)
        pressure = sample.pressure
        psi_tip = _("Share of the last 10 seconds in which some programs had to wait for this resource. "
                    "High values mean the system is really struggling, not just busy")

        # CPU
        self._cpu.chart.push(stats.cpu_percent_total)
        self._cpu.value.set_text(f"{stats.cpu_percent_total:.0f}%")
        line = [_("Load {load}").format(load=", ".join(f"{v:.2f}" for v in stats.load_avg))]
        if cpu_temp is not None:
            line.append(_temp(cpu_temp))
        lines: list = [" · ".join(line)]
        if "cpu" in pressure:
            lines.append((_("Pressure: {value}").format(value=_pressure(pressure["cpu"][0])), psi_tip))
        self._cpu.set_lines(lines)

        # Memory
        total = stats.mem_total_kb or 1
        used_pct = stats.mem_used_kb / total * 100
        self._mem.chart.push(used_pct)
        self._mem.value.set_text(f"{used_pct:.0f}%")
        lines = [_("{used} of {total} in use").format(
            used=rb.format_bytes(stats.mem_used_kb * 1024), total=rb.format_bytes(stats.mem_total_kb * 1024))]
        if sample.swap_total_kb:
            lines.append(_("Swap: {used} of {total}").format(
                used=rb.format_bytes(sample.swap_used_kb * 1024), total=rb.format_bytes(sample.swap_total_kb * 1024)))
        if "memory" in pressure:
            lines.append((_("Pressure: {value}").format(value=_pressure(pressure["memory"][0])), psi_tip))
        self._mem.set_lines(lines)

        # Disks
        self._disk.chart.push(sample.disk_read, sample.disk_write)
        self._disk.value.set_text(rb.format_rate(sample.disk_read + sample.disk_write))
        self._disk.legend[0].set_text(_("Read {rate}").format(rate=rb.format_rate(sample.disk_read)))
        self._disk.legend[1].set_text(_("Write {rate}").format(rate=rb.format_rate(sample.disk_write)))
        lines = []
        for d in sample.disks:
            name = d.disk.name + (f" · {d.disk.model}" if d.disk.model else "")
            lines.append(f"{name} ({rb.format_bytes(d.disk.size_bytes)}) — "
                         f"↓\u00a0{_rate(d.read_bps)}  ↑\u00a0{_rate(d.write_bps)}")
        extra = []
        disk_temp = rb.disk_temperature(sample.sensors)
        if disk_temp is not None:
            extra.append(_temp(disk_temp))
        if "io" in pressure:
            extra.append(_("Pressure: {value}").format(value=_pressure(pressure["io"][0])))
        if extra:
            lines.append((" · ".join(extra), psi_tip))
        self._disk.set_lines(lines)

        # Network
        self._net.chart.push(sample.net_rx, sample.net_tx)
        self._net.value.set_text(rb.format_rate(sample.net_rx + sample.net_tx))
        self._net.legend[0].set_text(_("Download {rate}").format(rate=rb.format_rate(sample.net_rx)))
        self._net.legend[1].set_text(_("Upload {rate}").format(rate=rb.format_rate(sample.net_tx)))
        self._net.set_lines([f"{n.name} — ↓\u00a0{_rate(n.rx_bps)}  ↑\u00a0{_rate(n.tx_bps)}"
                             for n in sample.nets] or [_("No network interfaces found")])

        self._show_gpus(sample.gpus)
        self._show_battery(sample.batteries)
        self._show_sensors(sample.sensors)

    def _show_gpus(self, gpus: list[rb.Gpu]) -> None:
        if len(gpus) != len(self._gpu_cards):
            self._cards = [c for c in self._cards if c not in self._gpu_cards]
            self._gpu_cards = [_Card(g.name, SeriesChart(["accent"])) for g in gpus]
            self._cards[4:4] = self._gpu_cards
            self._place()
        for card, g in zip(self._gpu_cards, gpus):
            if g.sleeping:
                card.value.set_text(_("Asleep"))
                card.chart.push(0)
                card.set_lines([_("Not woken up to read it, to save battery")])
                continue
            busy = g.busy_percent or 0.0
            card.chart.push(busy)
            card.value.set_text(f"{busy:.0f}%" if g.busy_percent is not None else "—")
            parts = []
            if g.vram_used_mb is not None and g.vram_total_mb:
                parts.append(_("VRAM {used} / {total}").format(
                    used=rb.format_bytes(g.vram_used_mb * 2**20), total=rb.format_bytes(g.vram_total_mb * 2**20)))
            if g.celsius is not None:
                parts.append(_temp(g.celsius))
            if g.watts is not None:
                parts.append(f"{g.watts:.1f} W")
            lines = [" · ".join(parts)] if parts else []
            if g.processes:
                top = ", ".join(f"{p.name} {p.vram_mb} MB" for p in g.processes[:4])
                lines.append((_("Using it: {list}").format(list=top),
                              "\n".join(f"{p.pid}  {p.name}  {p.vram_mb} MB" for p in g.processes)))
            card.set_lines(lines)

    def _show_battery(self, batteries: list[rb.Battery]) -> None:
        if not batteries:
            return
        b = batteries[0]
        if self._battery_card is None:
            self._battery_card = _Card(_("Battery"))
            self._cards.append(self._battery_card)
            self._place()
        self._battery_card.value.set_text(f"{b.percent}%")
        status = _(_BATTERY_STATUS[b.status]) if b.status in _BATTERY_STATUS else b.status
        parts = [status]
        if b.watts:
            parts.append(f"{b.watts:.1f} W")
        if b.hours_left is not None and b.hours_left > 0:
            key = _("{time} left") if b.status == "Discharging" else _("full in {time}")
            parts.append(key.format(time=rb.format_hours(b.hours_left)))
        self._battery_card.set_lines([" · ".join(parts)])

    def _show_sensors(self, sensors: list[rb.Sensor]) -> None:
        self._sensors.set_label(_("All temperatures ({n})").format(n=len(sensors)))
        if not self._sensors.get_expanded():
            return
        child = self._sensor_grid.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self._sensor_grid.remove(child)
            child = nxt
        for row, s in enumerate(sensors):
            for col, text in enumerate((s.chip, s.label, _temp(s.celsius))):
                label = Gtk.Label(label=text, xalign=1 if col == 2 else 0)
                label.add_css_class("rs-line")
                self._sensor_grid.attach(label, col, row, 1, 1)
