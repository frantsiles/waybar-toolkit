"""Waybar module to pause/resume idle actions (dim, lock, screen off, suspend).

Usage in Waybar config (also in the Waybar page's module catalog)::

    "custom/idle": {
        "exec": "waybar-toolkit-idle",
        "return-type": "json",
        "interval": 30,
        "signal": 9,
        "on-click": "waybar-toolkit-idle toggle --signal 9",
        "on-click-right": "waybar-toolkit-idle pause 60 --signal 9",
        "on-click-middle": "waybar-toolkit -i"
    }

Left click pauses until clicked again (or resumes), right click pauses for
an hour. It is the same pause as on the Idle & Lock page — a
``systemd-inhibit --what=idle`` lock that hypridle honours — so both stay
in sync. After a click the bar is refreshed right away with
``SIGRTMIN+<signal>``.

CSS classes: ``active`` (idle actions on), ``paused``, ``stopped``
(hypridle isn't running).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time

from waybar_toolkit.i18n import _, set_language
from waybar_toolkit.idle import backend as ib

ICON_ACTIVE = "󰾪"  # crossed-out cup: the screen will sleep when idle
ICON_PAUSED = "󰅶"  # coffee cup: kept awake


def other_inhibitors(text: str) -> list[str]:
    """Who else blocks idle, from ``systemd-inhibit --list --no-pager``."""
    found = []
    lines = text.splitlines()
    if not lines:
        return found
    header = lines[0]
    what_at, why_at, mode_at = header.find("WHAT"), header.find("WHY"), header.find("MODE")
    if min(what_at, why_at, mode_at) < 0:
        return found
    for line in lines[1:]:
        if len(line) < mode_at:
            continue
        what = line[what_at:why_at].strip()
        if "idle" not in what.split(":"):
            continue
        who = re.split(r"\s{2,}|\s\d", line, maxsplit=1)[0].strip()
        if who == ib.INHIBIT_WHO:
            continue
        why = line[why_at:mode_at].strip()
        found.append(f"{who}: {why}" if why else who)
    return found


def _inhibitor_text() -> str:
    try:
        out = subprocess.run(["systemd-inhibit", "--list", "--no-pager"], capture_output=True,
                             text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout


def status(pause: ib.Pause | None, running: bool, others: list[str], now: float | None = None) -> dict:
    """The JSON object Waybar shows."""
    now = time.time() if now is None else now
    if pause is not None:
        if pause.until:
            left = max(0, int((pause.until - now + 59) // 60))
            tip = _("Idle actions paused until {time} ({n} min left)").format(
                time=time.strftime("%H:%M", time.localtime(pause.until)), n=left)
        else:
            tip = _("Idle actions paused until you resume")
        state, icon = "paused", ICON_PAUSED
        hint = _("Click: resume")
    elif not running:
        state, icon = "stopped", ICON_ACTIVE
        tip = _("hypridle isn't running: nothing dims, locks or suspends")
        hint = _("Middle click: Idle & Lock settings")
    else:
        state, icon = "active", ICON_ACTIVE
        tip = _("Idle actions on: the screen dims, locks and turns off when you're away")
        hint = _("Click: pause until resumed · Right click: pause 1 hour")
    lines = [tip]
    if others:
        lines.append(_("Also keeping it awake: {list}").format(list=", ".join(others)))
    lines.append(hint)
    return {"text": icon, "alt": state, "class": state, "tooltip": "\n".join(lines)}


def _refresh_bar(signal: int | None) -> None:
    if signal:
        subprocess.run(["pkill", f"-RTMIN+{signal}", "-x", "waybar"], capture_output=True)


def main(argv: list[str] | None = None) -> int:
    try:
        from waybar_toolkit.settings import load_settings

        set_language(load_settings().get("language"))
    except Exception:  # noqa: BLE001 - never break the bar over the language
        set_language(None)

    parser = argparse.ArgumentParser(prog="waybar-toolkit-idle",
                                     description="Waybar module: pause/resume idle actions")
    parser.add_argument("action", nargs="?", default="status",
                        choices=("status", "toggle", "pause", "resume"))
    parser.add_argument("minutes", nargs="?", type=int, default=None,
                        help="for pause: minutes (default: until resumed)")
    parser.add_argument("--signal", type=int, default=None,
                        help="Waybar 'signal' of the module, to refresh it right away")
    args = parser.parse_args(argv)

    if args.action == "toggle":
        if ib.current_pause():
            ib.stop_pause()
        else:
            ib.start_pause(None)
    elif args.action == "pause":
        ib.start_pause(args.minutes)
    elif args.action == "resume":
        ib.stop_pause()
    if args.action != "status":
        time.sleep(0.2)  # let systemd-inhibit start/stop before Waybar asks again
        _refresh_bar(args.signal)
        return 0

    print(json.dumps(status(ib.current_pause(), bool(ib.hypridle_pids()),
                            other_inhibitors(_inhibitor_text())), ensure_ascii=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
