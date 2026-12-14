"""Run Hyprland dispatchers with either config flavour (no GTK import)."""

from __future__ import annotations

import subprocess


def dispatch(lua: str, classic: list[str]) -> str | None:
    """Run a dispatcher; None on success, else the error text.

    ``lua`` is the ``hl.dsp…`` form used with a ``hyprland.lua`` config;
    ``classic`` the old ``hyprctl dispatch NAME ARGS`` form, tried when the
    Lua one isn't understood.
    """
    try:
        out = subprocess.run(["hyprctl", "dispatch", lua], capture_output=True, text=True, timeout=3)
        text = (out.stdout + out.stderr).strip()
        if out.returncode == 0 and text.startswith("ok"):
            return None
        if "warning" in text and "not found" in text:
            return text.splitlines()[0]
        out = subprocess.run(["hyprctl", "dispatch", *classic], capture_output=True, text=True, timeout=3)
        text = (out.stdout + out.stderr).strip()
        return None if out.returncode == 0 and text.startswith("ok") else (text or "hyprctl failed")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
