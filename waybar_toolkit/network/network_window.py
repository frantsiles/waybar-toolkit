"""Network & Bluetooth page — Wi-Fi networks, wired, VPN and Bluetooth devices."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.network import backend as nb  # noqa: E402
from waybar_toolkit.utils.background import run_in_background  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

REFRESH_S = 10

CSS = """
.nw-section { font-weight: bold; font-size: 14px; }
.nw-card {
    border-radius: 10px;
    padding: 2px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.nw-row { padding: 7px 0; }
.nw-name { font-size: 13px; }
.nw-current { font-size: 13px; font-weight: bold; }
.nw-hint { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
.nw-bars { font-family: monospace; font-size: 12px; color: @accent_color; min-width: 36px; }
.nw-bars-weak { color: alpha(@window_fg_color, 0.45); }
.nw-icon { font-size: 18px; min-width: 28px; }
.nw-tag { font-size: 10px; padding: 1px 6px; border-radius: 8px;
          background-color: alpha(@accent_color, 0.18); }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""

_WIRED_STATES = {
    "connected": N_("Connected"),
    "unavailable": N_("Cable unplugged"),
    "disconnected": N_("Disconnected"),
    "connecting": N_("Connecting…"),
}


@dataclass
class _State:
    wifi_on: bool | None = None
    wifi_dev: str | None = None
    networks: list[nb.WifiNetwork] = field(default_factory=list)
    wired: list[nb.Device] = field(default_factory=list)
    details: dict[str, dict[str, str]] = field(default_factory=dict)
    vpns: list[nb.Profile] = field(default_factory=list)
    bt_on: bool | None = None
    bt: list[nb.BtDevice] = field(default_factory=list)


def _read_state(rescan: bool = False) -> _State:
    s = _State()
    if nb.has_nmcli():
        s.wifi_on = nb.wifi_enabled()
        devs = nb.devices()
        s.wifi_dev = next((d.name for d in devs if d.type == "wifi"), None)
        if s.wifi_on and s.wifi_dev:
            s.networks = nb.wifi_networks(rescan)
        s.wired = [d for d in devs if d.type == "ethernet" and d.state != "unmanaged"]
        for d in devs:
            if d.type in ("wifi", "ethernet") and d.state == "connected":
                s.details[d.name] = nb.device_details(d.name)
        s.vpns = nb.vpn_profiles()
    if nb.has_bluetoothctl():
        s.bt_on = nb.bt_powered()
        if s.bt_on:
            s.bt = nb.bt_devices()
    return s


class NetworkPage(Page):
    """Wi-Fi, wired, VPN and Bluetooth in one place."""

    TITLE = N_("Network & Bluetooth")
    DEFAULT_SIZE = (680, 640)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        self._state = _State()
        self._busy = False
        self._loading = False
        self._password_for: str | None = None  # SSID whose password box is open
        self._show_all = False

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for side in ("start", "end", "bottom"):
            getattr(body, f"set_margin_{side}")(16)
        body.set_margin_top(10)
        scroll.set_child(body)
        self.append(scroll)

        # Wi-Fi
        self._wifi_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self._wifi_switch.connect("notify::active", self._on_wifi_switch)
        self._rescan_btn = Gtk.Button(icon_name="view-refresh-symbolic")
        self._rescan_btn.set_tooltip_text(_("Look for networks again"))
        self._rescan_btn.connect("clicked", lambda *_a: self._refresh(rescan=True))
        body.append(self._header("Wi-Fi", self._rescan_btn, self._wifi_switch))
        self._wifi_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._wifi_box.add_css_class("nw-card")
        body.append(self._wifi_box)

        # Wired + VPN
        self._wired_title = self._header(_("Wired"))
        body.append(self._wired_title)
        self._wired_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._wired_box.add_css_class("nw-card")
        body.append(self._wired_box)
        self._vpn_title = self._header("VPN")
        body.append(self._vpn_title)
        self._vpn_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._vpn_box.add_css_class("nw-card")
        body.append(self._vpn_box)

        # Bluetooth
        self._bt_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self._bt_switch.connect("notify::active", self._on_bt_switch)
        self._scan_btn = Gtk.Button(label=_("Search for devices"))
        self._scan_btn.set_tooltip_text(_("Put the device in pairing mode first"))
        self._scan_btn.connect("clicked", self._on_bt_scan)
        body.append(self._header("Bluetooth", self._scan_btn, self._bt_switch))
        self._bt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._bt_box.add_css_class("nw-card")
        body.append(self._bt_box)
        hint = Gtk.Label(label=_("Devices that ask for a PIN code (some keyboards, old car kits) can't be "
                                 "paired here: use bluetoothctl or Blueman for those."),
                         xalign=0, wrap=True)
        hint.add_css_class("nw-hint")
        body.append(hint)

        self.append(Gtk.Separator())
        self._status = Gtk.Label(xalign=0, wrap=True)
        self._status.add_css_class("status-bar")
        for side in ("start", "end", "top", "bottom"):
            getattr(self._status, f"set_margin_{side}")(8)
        self.append(self._status)

        if not nb.has_nmcli():
            self._status.set_text(_("NetworkManager (nmcli) isn't installed: Wi-Fi can't be managed here."))
        self._refresh()
        self._timer = GLib.timeout_add_seconds(REFRESH_S, self._on_timer)
        self.connect("unrealize", self._on_unrealize)

    # ------------------------------------------------------------------
    # Building blocks
    # ------------------------------------------------------------------

    @staticmethod
    def _header(title: str, *widgets: Gtk.Widget) -> Gtk.Widget:
        box = Gtk.Box(spacing=8)
        box.set_margin_top(10)
        label = Gtk.Label(label=title, xalign=0, hexpand=True)
        label.add_css_class("nw-section")
        box.append(label)
        for w in widgets:
            w.set_valign(Gtk.Align.CENTER)
            box.append(w)
        return box

    @staticmethod
    def _clear(box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    @staticmethod
    def _row(icon: Gtk.Widget, title: str, subtitle: str = "", *buttons: Gtk.Widget,
             title_class: str = "nw-name", tag: str = "") -> Gtk.Box:
        row = Gtk.Box(spacing=10)
        row.add_css_class("nw-row")
        icon.set_valign(Gtk.Align.CENTER)
        row.append(icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True,
                       valign=Gtk.Align.CENTER)
        line = Gtk.Box(spacing=6)
        name = Gtk.Label(label=title, xalign=0, ellipsize=3)  # Pango.EllipsizeMode.END
        name.add_css_class(title_class)
        line.append(name)
        if tag:
            t = Gtk.Label(label=tag)
            t.add_css_class("nw-tag")
            line.append(t)
        text.append(line)
        if subtitle:
            sub = Gtk.Label(label=subtitle, xalign=0, wrap=True)
            sub.add_css_class("nw-hint")
            text.append(sub)
        row.append(text)
        for b in buttons:
            b.set_valign(Gtk.Align.CENTER)
            row.append(b)
        return row

    def _button(self, label: str, callback, *args, suggested: bool = False) -> Gtk.Button:
        btn = Gtk.Button(label=label)
        if suggested:
            btn.add_css_class("suggested-action")
        btn.connect("clicked", lambda *_a: callback(*args))
        btn.set_sensitive(not self._busy)
        return btn

    @staticmethod
    def _bars(signal: int) -> Gtk.Label:
        label = Gtk.Label(label=nb.signal_bars(signal), xalign=0)
        label.add_css_class("nw-bars")
        if signal < 40:
            label.add_css_class("nw-bars-weak")
        label.set_tooltip_text(f"{signal} %")
        return label

    def _set_switch(self, switch: Gtk.Switch, value: bool | None) -> None:
        self._loading = True
        switch.set_sensitive(value is not None and not self._busy)
        switch.set_active(bool(value))
        self._loading = False

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _show(self, s: _State) -> None:
        self._state = s
        self._set_switch(self._wifi_switch, s.wifi_on)
        self._rescan_btn.set_sensitive(bool(s.wifi_on) and not self._busy)
        self._show_wifi(s)
        self._show_wired(s)
        self._show_vpn(s)
        self._set_switch(self._bt_switch, s.bt_on)
        self._scan_btn.set_sensitive(bool(s.bt_on) and not self._busy)
        self._show_bt(s)

    def _note(self, box: Gtk.Box, text: str) -> None:
        label = Gtk.Label(label=text, xalign=0, wrap=True)
        label.add_css_class("nw-hint")
        label.set_margin_top(8)
        label.set_margin_bottom(8)
        box.append(label)

    def _show_wifi(self, s: _State) -> None:
        box = self._wifi_box
        self._clear(box)
        if s.wifi_dev is None:
            self._note(box, _("No Wi-Fi adapter found."))
            return
        if not s.wifi_on:
            self._note(box, _("Wi-Fi is off."))
            return
        current = next((n for n in s.networks if n.in_use), None)
        if current is not None:
            det = s.details.get(s.wifi_dev, {})
            sub = " · ".join(x for x in (
                det.get("IP4.ADDRESS", "").split("/")[0],
                _("{n} % signal").format(n=current.signal),
                current.rate,
            ) if x)
            box.append(self._row(
                self._bars(current.signal), current.ssid, sub,
                self._button(_("Disconnect"), self._act, nb.disconnect_wifi,
                             _("Disconnected from {name}").format(name=current.ssid)),
                self._forget_button(current.ssid),
                title_class="nw-current", tag=_("Connected")))
        others = [n for n in s.networks if not n.in_use]
        if not others and current is None:
            self._note(box, _("No networks found. Press ⟳ to look again."))
            return
        limit = len(others) if self._show_all else 6
        for i, net in enumerate(others[:limit]):
            if i or current is not None:
                box.append(Gtk.Separator())
            box.append(self._network_row(net))
        if len(others) > limit:
            more = Gtk.Button(label=_("Show {n} more").format(n=len(others) - limit))
            more.add_css_class("flat")
            more.connect("clicked", self._on_show_all)
            box.append(more)

    def _forget_button(self, ssid: str) -> Gtk.Button:
        btn = Gtk.Button(icon_name="user-trash-symbolic")
        btn.set_tooltip_text(_("Forget this network (its saved password is deleted)"))
        btn.connect("clicked", lambda *_a: self._act(lambda: nb.forget_wifi(ssid),
                                                      _("Forgot {name}").format(name=ssid)))
        btn.set_sensitive(not self._busy)
        return btn

    def _network_row(self, net: nb.WifiNetwork) -> Gtk.Widget:
        bits = []
        if net.secured:
            bits.append("🔒 " + net.security)
        else:
            bits.append(_("Open network"))
        tag = _("Saved") if net.saved else ""
        if net.enterprise and not net.saved:
            return self._row(self._bars(net.signal), net.ssid,
                             " · ".join(bits) + " — " + _("needs a username: connect from nm-applet or nmtui"))
        buttons = []
        if net.saved:
            buttons.append(self._forget_button(net.ssid))
        if net.secured and not net.saved:
            buttons.append(self._button(_("Connect…"), self._ask_password, net))
        else:
            buttons.append(self._button(_("Connect"), self._connect, net, None))
        if self._password_for != net.ssid:
            return self._row(self._bars(net.signal), net.ssid, " · ".join(bits), *buttons, tag=tag)

        # Password box under the row
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrap.append(self._row(self._bars(net.signal), net.ssid, " · ".join(bits), tag=tag))
        line = Gtk.Box(spacing=6)
        line.set_margin_start(46)
        line.set_margin_bottom(8)
        entry = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True)
        entry.set_property("placeholder-text", _("Password"))
        go = Gtk.Button(label=_("Connect"))
        go.add_css_class("suggested-action")
        cancel = Gtk.Button(label=_("Cancel"))

        def submit(*_a):
            pw = entry.get_text()
            if len(pw) < 8:
                self._status.set_text(_("Wi-Fi passwords have at least 8 characters."))
                return
            self._password_for = None
            self._connect(net, pw)

        entry.connect("activate", submit)
        go.connect("clicked", submit)
        cancel.connect("clicked", self._on_cancel_password)
        line.append(entry)
        line.append(cancel)
        line.append(go)
        wrap.append(line)
        GLib.idle_add(entry.grab_focus)
        return wrap

    def _show_wired(self, s: _State) -> None:
        self._clear(self._wired_box)
        visible = bool(s.wired)
        self._wired_title.set_visible(visible)
        self._wired_box.set_visible(visible)
        for i, dev in enumerate(s.wired):
            if i:
                self._wired_box.append(Gtk.Separator())
            state = _WIRED_STATES.get(dev.state)
            text = _(state) if state else dev.state
            det = s.details.get(dev.name, {})
            if det.get("IP4.ADDRESS"):
                text += " · " + det["IP4.ADDRESS"].split("/")[0]
            icon = Gtk.Label(label="🔌")
            icon.add_css_class("nw-icon")
            self._wired_box.append(self._row(icon, dev.connection or "Ethernet", f"{dev.name} · {text}"))

    def _show_vpn(self, s: _State) -> None:
        self._clear(self._vpn_box)
        visible = bool(s.vpns)
        self._vpn_title.set_visible(visible)
        self._vpn_box.set_visible(visible)
        for i, vpn in enumerate(s.vpns):
            if i:
                self._vpn_box.append(Gtk.Separator())
            switch = Gtk.Switch(active=vpn.active)
            switch.set_sensitive(not self._busy)
            switch.connect("notify::active", self._on_vpn_switch, vpn)
            icon = Gtk.Label(label="🛡")
            icon.add_css_class("nw-icon")
            kind = "WireGuard" if vpn.type == "wireguard" else "VPN"
            self._vpn_box.append(self._row(icon, vpn.name, kind, switch))

    def _show_bt(self, s: _State) -> None:
        box = self._bt_box
        self._clear(box)
        if s.bt_on is None:
            self._note(box, _("No Bluetooth adapter found (or the bluetooth service isn't running)."))
            return
        if not s.bt_on:
            self._note(box, _("Bluetooth is off."))
            return
        paired = [d for d in s.bt if d.paired]
        nearby = [d for d in s.bt if not d.paired and d.named]
        if not paired and not nearby:
            self._note(box, _("No devices yet. Put a device in pairing mode and press \"Search for devices\"."))
            return
        first = True
        for dev in paired:
            if not first:
                box.append(Gtk.Separator())
            first = False
            icon = Gtk.Label(label=nb.bt_emoji(dev.icon))
            icon.add_css_class("nw-icon")
            sub = [_("Connected") if dev.connected else _("Not connected")]
            if dev.battery is not None:
                sub.append(_("battery {n} %").format(n=dev.battery))
            action = (self._button(_("Disconnect"), self._act, lambda d=dev: nb.bt_disconnect(d.address),
                                   _("Disconnected {name}").format(name=dev.name))
                      if dev.connected else
                      self._button(_("Connect"), self._act, lambda d=dev: nb.bt_connect(d.address),
                                   _("Connected {name}").format(name=dev.name), suggested=False))
            forget = Gtk.Button(icon_name="user-trash-symbolic")
            forget.set_tooltip_text(_("Forget this device (you'll have to pair it again)"))
            forget.set_sensitive(not self._busy)
            forget.connect("clicked", lambda *_a, d=dev: self._act(
                lambda: nb.bt_forget(d.address), _("Forgot {name}").format(name=d.name)))
            box.append(self._row(icon, dev.name, " · ".join(sub), action, forget,
                                 title_class="nw-current" if dev.connected else "nw-name"))
        if nearby:
            title = Gtk.Label(label=_("Nearby"), xalign=0)
            title.add_css_class("nw-hint")
            title.set_margin_top(8)
            box.append(title)
            for dev in nearby:
                icon = Gtk.Label(label=nb.bt_emoji(dev.icon))
                icon.add_css_class("nw-icon")
                box.append(self._row(icon, dev.name, dev.address,
                                     self._button(_("Pair"), self._act, lambda d=dev: nb.bt_pair(d.address),
                                                  _("Paired {name}").format(name=dev.name), suggested=True)))

    # ------------------------------------------------------------------
    # Refresh and actions
    # ------------------------------------------------------------------

    def _refresh(self, rescan: bool = False, message: str | None = None) -> None:
        if rescan:
            self._status.set_text(_("Looking for networks…"))

        def work() -> _State | None:
            try:
                return _read_state(rescan)
            except Exception:  # noqa: BLE001
                logger.exception("reading network state")
                return None

        def done(state: _State | None) -> bool:
            if state is not None and self._password_for is None:
                self._show(state)
            if message is not None:
                self._status.set_text(message)
            elif rescan:
                self._status.set_text("")
            return False

        run_in_background(work, done, GLib.idle_add)

    def _on_timer(self) -> bool:
        if not self._busy and self._password_for is None and self.get_mapped():
            self._refresh()
        return True

    def _on_unrealize(self, *_args) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _act(self, func, done_msg: str) -> None:
        """Run an action in the background, then refresh."""
        if self._busy:
            return
        self._busy = True
        self._status.set_text(_("Working on it…"))
        self._show(self._state)  # disable buttons

        def work() -> str | None:
            try:
                return func()
            except Exception as exc:  # noqa: BLE001
                logger.exception("network action")
                return str(exc)

        def done(error: str | None) -> bool:
            self._busy = False
            self._refresh(message=("✘ " + error) if error else "✔ " + done_msg)
            return False

        run_in_background(work, done, GLib.idle_add)

    def _connect(self, net: nb.WifiNetwork, password: str | None) -> None:
        self._status.set_text(_("Connecting to {name}…").format(name=net.ssid))
        self._act(lambda: nb.connect_wifi(net, password), _("Connected to {name}").format(name=net.ssid))
        self._status.set_text(_("Connecting to {name}…").format(name=net.ssid))

    def _ask_password(self, net: nb.WifiNetwork) -> None:
        self._password_for = net.ssid
        self._show_wifi(self._state)

    def _on_cancel_password(self, *_args) -> None:
        self._password_for = None
        self._show_wifi(self._state)

    def _on_show_all(self, *_args) -> None:
        self._show_all = True
        self._show_wifi(self._state)

    def _on_wifi_switch(self, switch: Gtk.Switch, _pspec) -> None:
        if self._loading:
            return
        on = switch.get_active()
        self._act(lambda: nb.set_wifi_enabled(on), _("Wi-Fi on") if on else _("Wi-Fi off"))

    def _on_bt_switch(self, switch: Gtk.Switch, _pspec) -> None:
        if self._loading:
            return
        on = switch.get_active()
        self._act(lambda: nb.set_bt_powered(on), _("Bluetooth on") if on else _("Bluetooth off"))

    def _on_vpn_switch(self, switch: Gtk.Switch, _pspec, vpn: nb.Profile) -> None:
        on = switch.get_active()
        self._act(lambda: nb.set_profile_active(vpn.uuid, on),
                  (_("{name} connected") if on else _("{name} disconnected")).format(name=vpn.name))

    def _on_bt_scan(self, *_args) -> None:
        self._act(lambda: nb.bt_scan(8), _("Search finished"))
        self._status.set_text(_("Searching for Bluetooth devices (8 s)…"))
