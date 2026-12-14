from __future__ import annotations

import json

from waybar_toolkit.i18n import set_language
from waybar_toolkit.idle import backend as ib
from waybar_toolkit.idle import waybar_idle as wi

INHIBITORS = """WHO            UID  USER  PID  COMM            WHAT       WHY                                       MODE
NetworkManager 0    root  1445 NetworkManager  sleep      NetworkManager needs to turn off networks delay
Waybar Toolkit 1000 frank 9001 systemd-inhibit idle       Idle actions paused                       block
Firefox        1000 frank 9002 firefox         idle:sleep Playing video                             block

3 inhibitors listed.
"""


def setup_function() -> None:
    set_language("en")


def test_other_inhibitors_skips_ours_and_non_idle() -> None:
    assert wi.other_inhibitors(INHIBITORS) == ["Firefox: Playing video"]
    assert wi.other_inhibitors("") == []


def test_status_states() -> None:
    active = wi.status(None, True, [])
    assert active["class"] == "active" and active["text"] == wi.ICON_ACTIVE
    paused = wi.status(ib.Pause(1, 1000.0 + 30 * 60), True, ["Firefox: Playing video"], now=1000.0)
    assert paused["class"] == "paused" and "30 min left" in paused["tooltip"]
    assert "Firefox" in paused["tooltip"]
    forever = wi.status(ib.Pause(1, None), True, [])
    assert "until you resume" in forever["tooltip"]
    assert wi.status(None, False, [])["class"] == "stopped"
    json.dumps(paused, ensure_ascii=False)  # Waybar needs valid JSON


def test_spanish_tooltip() -> None:
    set_language("es")
    assert "Inactividad en pausa" in wi.status(ib.Pause(1, None), True, [])["tooltip"]


def test_actions(monkeypatch) -> None:
    calls = []
    paused = {"v": None}
    monkeypatch.setattr(wi.ib, "current_pause", lambda: paused["v"])
    monkeypatch.setattr(wi.ib, "start_pause", lambda m: calls.append(("start", m)))
    monkeypatch.setattr(wi.ib, "stop_pause", lambda: calls.append(("stop",)))
    monkeypatch.setattr(wi, "_refresh_bar", lambda s: calls.append(("signal", s)))
    monkeypatch.setattr(wi.time, "sleep", lambda s: None)
    monkeypatch.setattr(wi, "set_language", lambda p: "en")
    wi.main(["toggle", "--signal", "9"])
    paused["v"] = ib.Pause(1, None)
    wi.main(["toggle"])
    wi.main(["pause", "60"])
    wi.main(["resume", "--signal", "9"])
    assert calls == [("start", None), ("signal", 9), ("stop",), ("signal", None),
                     ("start", 60), ("signal", None), ("stop",), ("signal", 9)]
