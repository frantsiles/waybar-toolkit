"""Backend for querying and configuring monitors.

Primary backend: hyprctl (Hyprland)
Fallback: wlr-randr (generic wlroots compositors)
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field

from waybar_toolkit.utils.compositor import Compositor, detect_compositor, has_command


class MonitorBackendError(RuntimeError):
    """Base error for monitor backend operations."""


class MonitorBackendUnavailableError(MonitorBackendError):
    """Raised when no supported monitor backend is available."""


class MonitorDetectionError(MonitorBackendError):
    """Raised when monitor discovery fails."""


class MonitorApplyError(MonitorBackendError):
    """Raised when monitor apply operations fail."""


@dataclass
class MonitorMode:
    """A display mode (resolution + refresh rate)."""

    width: int
    height: int
    refresh: float

    @property
    def label(self) -> str:
        return f"{self.width}x{self.height}@{self.refresh:.0f}Hz"

    def __str__(self) -> str:
        return self.label


@dataclass
class Monitor:
    """Represents a connected monitor."""

    name: str
    description: str
    make: str
    model: str
    serial: str
    width: int
    height: int
    physical_width: int
    physical_height: int
    refresh_rate: float
    x: int
    y: int
    scale: float
    transform: int
    enabled: bool
    modes: list[MonitorMode] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        """Friendly name like 'MSI MAG241C (HDMI-A-1)'."""
        if self.model and self.model != self.name:
            return f"{self.model} ({self.name})"
        return self.name

    @property
    def is_rotated(self) -> bool:
        """True for 90°/270° transforms (plain or flipped), which swap axes."""
        return self.transform in (1, 3, 5, 7)

    @property
    def scaled_width(self) -> int:
        """Effective layout width after scale and rotation are applied."""
        size = self.height if self.is_rotated else self.width
        return int(size / self.scale)

    @property
    def scaled_height(self) -> int:
        """Effective layout height after scale and rotation are applied."""
        size = self.width if self.is_rotated else self.height
        return int(size / self.scale)

    @property
    def current_mode(self) -> MonitorMode:
        return MonitorMode(self.width, self.height, self.refresh_rate)

    @property
    def transform_label(self) -> str:
        labels = {
            0: "Normal",
            1: "90°",
            2: "180°",
            3: "270°",
            4: "Flipped",
            5: "Flipped 90°",
            6: "Flipped 180°",
            7: "Flipped 270°",
        }
        return labels.get(self.transform, "Normal")


# ---------------------------------------------------------------------------
# Hyprland backend
# ---------------------------------------------------------------------------


def _run(cmd: list[str], timeout: int = 5) -> str:
    """Run a command and return stdout."""
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    result.check_returncode()
    return result.stdout


def _parse_hyprland_monitors(data: list[dict]) -> list[Monitor]:
    monitors: list[Monitor] = []
    for m in data:
        modes: list[MonitorMode] = []
        for mode_str in m.get("availableModes", []):
            # format: "1920x1080@60.00Hz"
            try:
                res, hz = mode_str.replace("Hz", "").split("@")
                w, h = res.split("x")
                modes.append(MonitorMode(int(w), int(h), float(hz)))
            except (ValueError, IndexError):
                continue

        monitors.append(
            Monitor(
                name=m["name"],
                description=m.get("description", ""),
                make=m.get("make", ""),
                model=m.get("model", ""),
                serial=m.get("serial", ""),
                width=m["width"],
                height=m["height"],
                physical_width=m.get("physicalWidth", 0),
                physical_height=m.get("physicalHeight", 0),
                refresh_rate=m.get("refreshRate", 60.0),
                x=m.get("x", 0),
                y=m.get("y", 0),
                scale=m.get("scale", 1.0),
                transform=m.get("transform", 0),
                enabled=not m.get("disabled", False),
                modes=modes,
            )
        )
    return monitors


def get_monitors_hyprland() -> list[Monitor]:
    """Query monitors via hyprctl."""
    try:
        raw = _run(["hyprctl", "monitors", "-j"])
        data = json.loads(raw)
        return _parse_hyprland_monitors(data)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise MonitorDetectionError(
            "Failed to query monitors via hyprctl"
        ) from exc


def _hyprctl_monitor_arg(mon: Monitor) -> str:
    """Build the monitor config string for ``hyprctl keyword monitor``."""
    mode = f"{mon.width}x{mon.height}@{mon.refresh_rate:.0f}"
    pos = f"{mon.x}x{mon.y}"
    return f"{mon.name},{mode},{pos},{mon.scale},transform,{mon.transform}"


def hyprland_monitor_lua(mon: Monitor) -> str:
    """Build an ``hl.monitor{...}`` call for Hyprland's Lua config (0.57+)."""
    mode = f"{mon.width}x{mon.height}@{mon.refresh_rate:.0f}"
    # json.dumps yields a double-quoted string that is also valid Lua.
    return (
        f"hl.monitor({{ output = {json.dumps(mon.name)}, "
        f'mode = "{mode}", position = "{mon.x}x{mon.y}", '
        f"scale = {mon.scale}, transform = {mon.transform} }})"
    )


def _hyprctl_monitor_command(mon: Monitor, lua: bool) -> list[str]:
    """Return the hyprctl request arguments (without ``hyprctl`` itself)."""
    if lua:
        return ["eval", hyprland_monitor_lua(mon)]
    return ["keyword", "monitor", _hyprctl_monitor_arg(mon)]


def hyprland_uses_lua_config() -> bool:
    """True when Hyprland runs a Lua config, where ``keyword monitor`` is gone.

    ``hyprctl status`` reports ``configProvider: lua`` on those versions;
    older versions do not know the request, which counts as False.
    """
    try:
        output = _run(["hyprctl", "status"])
    except (OSError, subprocess.SubprocessError):
        return False
    return any(
        line.replace(" ", "").lower() == "configprovider:lua"
        for line in output.splitlines()
    )


def _check_hyprctl_reply(output: str) -> None:
    """Raise if any hyprctl reply is not ``ok``.

    hyprctl exits with status 0 even for "unknown request" or Lua errors,
    so the reply text is the only failure signal.
    """
    errors = [
        line.strip()
        for line in output.splitlines()
        if line.strip() and line.strip().lower() != "ok"
    ]
    if errors:
        raise MonitorApplyError("Hyprland rejected the request: " + "; ".join(errors))


def apply_monitor_hyprland(mon: Monitor, lua: bool = False) -> None:
    """Apply one monitor configuration via hyprctl."""
    cmd = ["hyprctl", *_hyprctl_monitor_command(mon, lua)]
    try:
        output = _run(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MonitorApplyError(
            f"Failed to apply monitor configuration for {mon.name}"
        ) from exc
    _check_hyprctl_reply(output)


def apply_all_hyprland(monitors: list[Monitor], lua: bool = False) -> None:
    """Apply all monitor configs atomically via hyprctl --batch."""
    batch_cmds = [" ".join(_hyprctl_monitor_command(mon, lua)) for mon in monitors]
    cmd = ["hyprctl", "--batch", ";".join(batch_cmds)]
    try:
        output = _run(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MonitorApplyError(
            "Failed to apply monitor configuration batch"
        ) from exc
    _check_hyprctl_reply(output)


# ---------------------------------------------------------------------------
# wlr-randr fallback
# ---------------------------------------------------------------------------


def _parse_wlr_randr_output(output: str) -> list[Monitor]:
    """Parse wlr-randr text output into Monitor objects."""
    monitors: list[Monitor] = []
    current: dict | None = None
    modes: list[MonitorMode] = []

    for line in output.splitlines():
        stripped = line.strip()

        # New monitor block — not indented
        if not line.startswith(" ") and not line.startswith("\t") and stripped:
            if current is not None:
                current["modes"] = modes
                monitors.append(Monitor(**current))
                modes = []

            # e.g.: 'eDP-1 "Chimei Innolux Corporation 0x150D (eDP-1)"'
            parts = stripped.split('"', 1)
            name = parts[0].strip()
            desc = parts[1].rstrip('"') if len(parts) > 1 else ""

            current = dict(
                name=name,
                description=desc,
                make="",
                model="",
                serial="",
                width=0,
                height=0,
                physical_width=0,
                physical_height=0,
                refresh_rate=60.0,
                x=0,
                y=0,
                scale=1.0,
                transform=0,
                enabled=True,
            )
        elif current is None:
            continue
        elif stripped.startswith("Make:"):
            current["make"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Model:"):
            current["model"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Serial:"):
            current["serial"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Physical size:"):
            try:
                size = stripped.split(":", 1)[1].strip().replace("mm", "").strip()
                w, h = size.split("x")
                current["physical_width"] = int(w)
                current["physical_height"] = int(h)
            except (ValueError, IndexError):
                pass
        elif stripped.startswith("Position:"):
            try:
                pos = stripped.split(":", 1)[1].strip()
                x, y = pos.split(",")
                current["x"] = int(x)
                current["y"] = int(y)
            except (ValueError, IndexError):
                pass
        elif stripped.startswith("Scale:"):
            try:
                current["scale"] = float(stripped.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif stripped.startswith("Enabled:"):
            current["enabled"] = "yes" in stripped.lower()
        elif stripped.startswith("Transform:"):
            transform_map = {
                "normal": 0,
                "90": 1,
                "180": 2,
                "270": 3,
                "flipped": 4,
                "flipped-90": 5,
                "flipped-180": 6,
                "flipped-270": 7,
            }
            val = stripped.split(":", 1)[1].strip().lower()
            current["transform"] = transform_map.get(val, 0)
        elif "px," in stripped and "Hz" in stripped:
            # Mode line: "1920x1080 px, 60.007999 Hz (preferred, current)"
            try:
                parts = stripped.split("px,")
                res = parts[0].strip()
                hz_part = parts[1].strip().split("Hz")[0].strip()
                w, h = res.split("x")
                mode = MonitorMode(int(w), int(h), float(hz_part))
                modes.append(mode)
                if "current" in stripped:
                    current["width"] = mode.width
                    current["height"] = mode.height
                    current["refresh_rate"] = mode.refresh
            except (ValueError, IndexError):
                pass

    if current is not None:
        current["modes"] = modes
        monitors.append(Monitor(**current))

    return monitors


def get_monitors_wlr() -> list[Monitor]:
    """Query monitors via wlr-randr."""
    try:
        raw = _run(["wlr-randr"])
        return _parse_wlr_randr_output(raw)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MonitorDetectionError(
            "Failed to query monitors via wlr-randr"
        ) from exc


def apply_monitor_wlr(mon: Monitor) -> None:
    """Apply monitor configuration via wlr-randr."""
    cmd = [
        "wlr-randr",
        "--output",
        mon.name,
        "--pos",
        f"{mon.x},{mon.y}",
        "--scale",
        str(mon.scale),
        "--mode",
        f"{mon.width}x{mon.height}@{mon.refresh_rate:.3f}Hz",
    ]
    transform_map = {
        0: "normal",
        1: "90",
        2: "180",
        3: "270",
        4: "flipped",
        5: "flipped-90",
        6: "flipped-180",
        7: "flipped-270",
    }
    cmd.extend(["--transform", transform_map.get(mon.transform, "normal")])
    try:
        _run(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MonitorApplyError(
            f"Failed to apply monitor configuration for {mon.name}"
        ) from exc


# ---------------------------------------------------------------------------
# Public API — auto-selects backend
# ---------------------------------------------------------------------------


class MonitorBackend:
    """Unified monitor backend that auto-selects the right tool."""

    def __init__(self) -> None:
        self.compositor = detect_compositor()
        self._hyprland_lua: bool | None = None  # detected on first apply

    def uses_hyprland_lua(self) -> bool:
        """True when running Hyprland with a Lua config (cached)."""
        return (
            self.compositor == Compositor.HYPRLAND
            and has_command("hyprctl")
            and self._uses_lua()
        )

    def _uses_lua(self) -> bool:
        if self._hyprland_lua is None:
            self._hyprland_lua = hyprland_uses_lua_config()
        return self._hyprland_lua

    def get_monitors(self) -> list[Monitor]:
        """Get list of connected monitors."""
        if self.compositor == Compositor.HYPRLAND and has_command("hyprctl"):
            return get_monitors_hyprland()
        if has_command("wlr-randr"):
            return get_monitors_wlr()
        raise MonitorBackendUnavailableError(
            "No supported monitor backend found. "
            "Install hyprctl (Hyprland) or wlr-randr."
        )

    def apply(self, monitor: Monitor) -> None:
        """Apply configuration for a single monitor."""
        if self.compositor == Compositor.HYPRLAND and has_command("hyprctl"):
            apply_monitor_hyprland(monitor, lua=self._uses_lua())
        elif has_command("wlr-randr"):
            apply_monitor_wlr(monitor)
        else:
            raise MonitorBackendUnavailableError(
                "No supported backend to apply monitor config."
            )

    def apply_all(self, monitors: list[Monitor]) -> None:
        """Apply configuration for all monitors atomically."""
        if self.compositor == Compositor.HYPRLAND and has_command("hyprctl"):
            apply_all_hyprland(monitors, lua=self._uses_lua())
        else:
            for mon in monitors:
                self.apply(mon)

    def swap_positions(
        self, monitors: list[Monitor], idx_a: int, idx_b: int
    ) -> list[Monitor]:
        """Swap the positions of two monitors, keeping the layout coherent.

        The swap happens along the axis that separates the two monitors:
        side-by-side monitors trade places horizontally (each keeps its own
        Y), stacked monitors trade places vertically (each keeps its own X).
        The span the pair occupies, and the gap between them, is preserved,
        so monitors outside that span do not move and no overlap or gap is
        introduced. Monitors lying strictly between the pair shift by the
        size difference of the swapped monitors.

        Monitors are mutated in place (identity is preserved). Returns the
        list sorted by (X, Y) position.
        """
        a, b = monitors[idx_a], monitors[idx_b]
        if a is b:
            return sorted(monitors, key=lambda m: (m.x, m.y))

        def _apart(start_a: int, len_a: int, start_b: int, len_b: int) -> bool:
            return start_a + len_a <= start_b or start_b + len_b <= start_a

        if _apart(a.x, a.scaled_width, b.x, b.scaled_width):
            self._swap_along_axis(monitors, a, b, horizontal=True)
        elif _apart(a.y, a.scaled_height, b.y, b.scaled_height):
            self._swap_along_axis(monitors, a, b, horizontal=False)
        else:
            # Overlapping rectangles: no clear axis, exchange origins.
            a.x, b.x = b.x, a.x
            a.y, b.y = b.y, a.y

        return sorted(monitors, key=lambda m: (m.x, m.y))

    @staticmethod
    def reflow_after_resize(
        monitors: list[Monitor], resized: Monitor, old_width: int, old_height: int
    ) -> None:
        """Keep the layout attached after ``resized`` changed its layout size.

        Call after changing a monitor's scale, mode or transform, passing
        its previous ``scaled_width``/``scaled_height``. The resized monitor
        keeps its origin; every other monitor starting at or past its old
        right edge moves by the width change, and every one starting at or
        below its old bottom edge moves by the height change. Rows, stacks
        and gaps between monitors are preserved.
        """
        dw = resized.scaled_width - old_width
        dh = resized.scaled_height - old_height
        old_right = resized.x + old_width
        old_bottom = resized.y + old_height
        for mon in monitors:
            if mon is resized:
                continue
            if dw and mon.x >= old_right:
                mon.x += dw
            if dh and mon.y >= old_bottom:
                mon.y += dh

    @staticmethod
    def _swap_along_axis(
        monitors: list[Monitor], a: Monitor, b: Monitor, horizontal: bool
    ) -> None:
        """Swap two non-overlapping monitors along one axis, in place."""
        pos_attr = "x" if horizontal else "y"
        size_attr = "scaled_width" if horizontal else "scaled_height"

        def pos(m: Monitor) -> int:
            return getattr(m, pos_attr)

        def size(m: Monitor) -> int:
            return getattr(m, size_attr)

        first, second = (a, b) if pos(a) <= pos(b) else (b, a)
        start = pos(first)
        gap_start = start + size(first)
        gap_end = pos(second)

        # Monitors fully inside the gap between the pair shift by the
        # difference in size so they stay attached to their neighbours.
        between = [
            m
            for m in monitors
            if m is not a
            and m is not b
            and pos(m) >= gap_start
            and pos(m) + size(m) <= gap_end
        ]
        delta = size(second) - size(first)

        new_second_pos = start
        new_first_pos = gap_end + delta

        for m in between:
            setattr(m, pos_attr, pos(m) + delta)
        setattr(second, pos_attr, new_second_pos)
        setattr(first, pos_attr, new_first_pos)
