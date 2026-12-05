"""Tests for MonitorBackend.swap_positions and rotation-aware sizes."""

from __future__ import annotations

import itertools

from waybar_toolkit.monitors.backend import Monitor, MonitorBackend


def _mon(
    name: str, w: int, h: int, x: int, y: int, scale: float = 1.0, transform: int = 0
) -> Monitor:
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
        transform=transform,
        enabled=True,
    )


def _backend() -> MonitorBackend:
    # Bypass __init__ (compositor detection) — swap_positions is pure.
    return MonitorBackend.__new__(MonitorBackend)


def _rects(mons: list[Monitor]) -> dict[str, tuple[int, int, int, int]]:
    return {m.name: (m.x, m.y, m.scaled_width, m.scaled_height) for m in mons}


def _overlaps(mons: list[Monitor]) -> bool:
    for a, b in itertools.combinations(mons, 2):
        if (
            a.x < b.x + b.scaled_width
            and b.x < a.x + a.scaled_width
            and a.y < b.y + b.scaled_height
            and b.y < a.y + a.scaled_height
        ):
            return True
    return False


def test_scaled_size_swaps_axes_for_rotated_transforms() -> None:
    for transform in (1, 3, 5, 7):
        m = _mon("DP-1", 2560, 1440, 0, 0, scale=2.0, transform=transform)
        assert (m.scaled_width, m.scaled_height) == (720, 1280)
    for transform in (0, 2, 4, 6):
        m = _mon("DP-1", 2560, 1440, 0, 0, scale=2.0, transform=transform)
        assert (m.scaled_width, m.scaled_height) == (1280, 720)


def test_swap_horizontal_pair() -> None:
    a = _mon("DP-1", 2560, 1440, 0, 0)
    b = _mon("HDMI-A-1", 1920, 1080, 2560, 180)
    result = _backend().swap_positions([a, b], 0, 1)
    assert [m.name for m in result] == ["HDMI-A-1", "DP-1"]
    assert (b.x, b.y) == (0, 180)
    assert (a.x, a.y) == (1920, 0)
    assert not _overlaps(result)


def test_swap_vertical_stack_stays_vertical() -> None:
    # Regression: used to become diagonal (eDP-1 at (0,1440), DP-1 at (1920,0)).
    a = _mon("DP-1", 2560, 1440, 0, 0)
    b = _mon("eDP-1", 1920, 1080, 320, 1440)
    result = _backend().swap_positions([a, b], 0, 1)
    assert (b.x, b.y) == (320, 0)
    assert (a.x, a.y) == (0, 1080)
    assert not _overlaps(result)


def test_swap_with_rotated_monitor() -> None:
    # Portrait monitor (1080 wide after rotation) to the left of a landscape one.
    portrait = _mon("DP-2", 1920, 1080, 0, 0, transform=1)
    land = _mon("DP-1", 2560, 1440, 1080, 0)
    result = _backend().swap_positions([portrait, land], 0, 1)
    assert (land.x, land.y) == (0, 0)
    assert (portrait.x, portrait.y) == (2560, 0)
    assert not _overlaps(result)


def test_swap_outer_monitors_shifts_middle_and_keeps_span() -> None:
    left = _mon("A", 2560, 1440, 0, 0)
    mid = _mon("B", 1920, 1080, 2560, 0)
    right = _mon("C", 1280, 1024, 4480, 0)
    others_before = 4480 + 1280
    result = _backend().swap_positions([left, mid, right], 0, 2)
    assert _rects(result) == {
        "C": (0, 0, 1280, 1024),
        "B": (1280, 0, 1920, 1080),
        "A": (3200, 0, 2560, 1440),
    }
    assert max(m.x + m.scaled_width for m in result) == others_before
    assert not _overlaps(result)


def test_swap_leaves_unrelated_monitors_untouched() -> None:
    # Two side-by-side monitors with a third stacked under the left one.
    a = _mon("A", 1920, 1080, 0, 0)
    b = _mon("B", 2560, 1440, 1920, 0)
    c = _mon("C", 1920, 1080, 0, 1440)
    _backend().swap_positions([a, b, c], 0, 1)
    assert (c.x, c.y) == (0, 1440)
    assert (b.x, a.x) == (0, 2560)


def test_swap_preserves_object_identity() -> None:
    a = _mon("DP-1", 2560, 1440, 0, 0)
    b = _mon("HDMI-A-1", 1920, 1080, 2560, 0)
    result = _backend().swap_positions([a, b], 0, 1)
    assert result[0] is b and result[1] is a


# ------------------------------------------------------------------
# reflow_after_resize (scale / mode / transform changes)
# ------------------------------------------------------------------


def _resize(mons: list[Monitor], mon: Monitor, **changes: object) -> None:
    old = (mon.scaled_width, mon.scaled_height)
    for key, value in changes.items():
        setattr(mon, key, value)
    MonitorBackend.reflow_after_resize(mons, mon, *old)


def test_scale_change_keeps_vertical_stack() -> None:
    # Regression: used to lay every monitor out in one row.
    top = _mon("DP-1", 2560, 1440, 0, 0)
    bottom = _mon("eDP-1", 1920, 1080, 320, 1440)
    _resize([top, bottom], top, scale=2.0)
    assert (top.x, top.y) == (0, 0)
    assert (bottom.x, bottom.y) == (320, 720)
    assert not _overlaps([top, bottom])


def test_scale_change_keeps_row_attached() -> None:
    a = _mon("A", 1920, 1080, 0, 0)
    b = _mon("B", 2560, 1440, 1920, 0)
    c = _mon("C", 1920, 1080, 4480, 0)
    _resize([a, b, c], b, scale=1.25)  # 2560 -> 2048
    assert [m.x for m in (a, b, c)] == [0, 1920, 3968]
    assert not _overlaps([a, b, c])


def test_scale_change_moves_monitors_left_and_above_nothing() -> None:
    left = _mon("L", 1920, 1080, 0, 0)
    mon = _mon("M", 2560, 1440, 1920, 0)
    _resize([left, mon], mon, scale=0.5)
    assert (left.x, left.y) == (0, 0)
    assert (mon.x, mon.y) == (1920, 0)


def test_rotation_reflows_neighbours() -> None:
    a = _mon("A", 2560, 1440, 0, 0)
    b = _mon("B", 1920, 1080, 2560, 0)
    below = _mon("C", 1920, 1080, 0, 1440)
    _resize([a, b, below], a, transform=1)  # 2560x1440 -> 1440x2560
    assert (b.x, b.y) == (1440, 0)
    assert (below.x, below.y) == (0, 2560)
    assert not _overlaps([a, b, below])


def test_mode_change_preserves_gap() -> None:
    a = _mon("A", 1920, 1080, 0, 0)
    b = _mon("B", 1920, 1080, 2000, 0)  # 80 px gap
    _resize([a, b], a, width=2560, height=1440)
    assert b.x == 2560 + 80
