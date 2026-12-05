"""Tests for fit_rects (canvas geometry, no GTK needed)."""

from __future__ import annotations

from waybar_toolkit.monitors.backend import Monitor
from waybar_toolkit.monitors.layout import fit_rects


def _mon(name: str, w: int, h: int, x: int, y: int, scale: float = 1.0) -> Monitor:
    return Monitor(
        name=name,
        description="",
        make="",
        model="",
        serial="",
        width=w,
        height=h,
        physical_width=0,
        physical_height=0,
        refresh_rate=60.0,
        x=x,
        y=y,
        scale=scale,
        transform=0,
        enabled=True,
    )


def _inside(rects, width, height, padding) -> bool:
    eps = 1e-6
    return all(
        x >= padding - eps
        and y >= padding - eps
        and x + w <= width - padding + eps
        and y + h <= height - padding + eps
        for x, y, w, h in rects
    )


def test_single_monitor_fits_narrow_canvas() -> None:
    # The case from the bug: eDP-1 at 1.5x in a ~600 px wide, 220 px tall canvas.
    rects = fit_rects([_mon("eDP-1", 1920, 1080, 0, 0, 1.5)], 600, 220, 40)
    assert _inside(rects, 600, 220, 40)
    x, _y, w, _h = rects[0]
    assert abs((x + w / 2) - 300) < 1e-6  # centered


def test_small_monitor_next_to_large_does_not_overflow() -> None:
    # Old MIN_RECT_WIDTH override scaled this past the canvas edge.
    mons = [_mon("A", 7680, 2160, 0, 0), _mon("B", 800, 600, 7680, 0)]
    rects = fit_rects(mons, 400, 220, 40)
    assert _inside(rects, 400, 220, 40)


def test_negative_positions_stay_inside() -> None:
    mons = [_mon("A", 1920, 1080, -1920, 0), _mon("B", 2560, 1440, 0, -200)]
    rects = fit_rects(mons, 800, 300, 40)
    assert _inside(rects, 800, 300, 40)


def test_relative_layout_is_preserved() -> None:
    mons = [_mon("A", 1000, 500, 0, 0), _mon("B", 1000, 500, 1000, 0)]
    (ax, ay, aw, _), (bx, by, _, _) = fit_rects(mons, 440, 240, 20)
    assert abs(bx - (ax + aw)) < 1e-6
    assert ay == by


def test_empty_list() -> None:
    assert fit_rects([], 100, 100, 10) == []
