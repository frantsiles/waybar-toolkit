"""A small multi-series line chart (Cairo), fixed or auto-scaled."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from waybar_toolkit.processes.charts import HISTORY_SIZE, _lookup_color, _rounded_rect  # noqa: E402

# (r, g, b) per series; the first one is filled
COLORS = {
    "accent": None,  # theme accent
    "green": (0.35, 0.80, 0.45),
    "orange": (0.95, 0.62, 0.25),
    "pink": (0.95, 0.50, 0.65),
}


class SeriesChart(Gtk.DrawingArea):
    def __init__(
        self,
        colors: list[str],
        max_value: float | None = 100.0,
        floor: float = 1.0,
        fmt: Callable[[float], str] = lambda v: f"{v:.0f}%",
        height: int = 70,
    ) -> None:
        super().__init__()
        self._colors = colors
        self._max = max_value  # None = auto-scale
        self._floor = floor
        self._fmt = fmt
        self._history = [deque(maxlen=HISTORY_SIZE) for _ in colors]
        self.set_content_height(height)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)

    def push(self, *values: float) -> None:
        for history, value in zip(self._history, values):
            history.append(max(0.0, float(value)))
        self.queue_draw()

    def _scale(self) -> float:
        if self._max is not None:
            return self._max
        peak = max((max(h) for h in self._history if h), default=0.0)
        return max(self._floor, peak * 1.15)

    def _rgb(self, name: str) -> tuple[float, float, float]:
        rgb = COLORS.get(name)
        if rgb is None:
            r, g, b, _a = _lookup_color(self, "accent_bg_color")
            return (r, g, b)
        return rgb

    def _draw(self, _area, cr, width: int, height: int) -> None:
        bg = _lookup_color(self, "card_bg_color")
        fg = _lookup_color(self, "window_fg_color")
        cr.set_source_rgba(*bg)
        _rounded_rect(cr, 0, 0, width, height, 8)
        cr.fill()
        left, right, top, bottom = 8, 8, 14, 4
        w, h = width - left - right, height - top - bottom
        if w <= 0 or h <= 0:
            return
        scale = self._scale()
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.12)
        cr.set_line_width(0.5)
        for frac in (0.25, 0.5, 0.75):
            y = top + h * (1 - frac)
            cr.move_to(left, y)
            cr.line_to(left + w, y)
            cr.stroke()
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.45)
        cr.set_font_size(9)
        cr.move_to(left, 10)
        cr.show_text(self._fmt(scale))

        step = w / max(HISTORY_SIZE - 1, 1)
        for index in reversed(range(len(self._history))):
            data = self._history[index]
            if len(data) < 2:
                continue
            r, g, b = self._rgb(self._colors[index])
            x0 = left + w - step * (len(data) - 1)
            points = [(x0 + step * i, top + h * (1 - min(v, scale) / scale)) for i, v in enumerate(data)]
            cr.move_to(*points[0])
            for p in points[1:]:
                cr.line_to(*p)
            cr.set_source_rgba(r, g, b, 0.9)
            cr.set_line_width(1.6)
            cr.stroke_preserve()
            if index == 0:
                cr.line_to(points[-1][0], top + h)
                cr.line_to(points[0][0], top + h)
                cr.close_path()
                cr.set_source_rgba(r, g, b, 0.15)
                cr.fill()
            else:
                cr.new_path()
