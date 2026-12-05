"""GTK-free geometry for drawing the monitor layout on the canvas."""

from __future__ import annotations

from waybar_toolkit.monitors.backend import Monitor

Rect = tuple[float, float, float, float]


def fit_rects(
    monitors: list[Monitor], width: float, height: float, padding: float
) -> list[Rect]:
    """Scale and center the monitor layout inside a ``width``×``height`` area.

    Uses the layout's bounding box (positions may be negative) and one
    uniform scale, so every rectangle stays within the area minus
    ``padding`` on each side. Returns ``(x, y, w, h)`` in input order.
    """
    if not monitors:
        return []

    min_x = min(m.x for m in monitors)
    min_y = min(m.y for m in monitors)
    span_w = max(m.x + m.scaled_width for m in monitors) - min_x
    span_h = max(m.y + m.scaled_height for m in monitors) - min_y

    available_w = max(width - padding * 2, 1)
    available_h = max(height - padding * 2, 1)
    scale = min(available_w / max(span_w, 1), available_h / max(span_h, 1))

    offset_x = (width - span_w * scale) / 2
    offset_y = (height - span_h * scale) / 2

    return [
        (
            offset_x + (m.x - min_x) * scale,
            offset_y + (m.y - min_y) * scale,
            m.scaled_width * scale,
            m.scaled_height * scale,
        )
        for m in monitors
    ]
