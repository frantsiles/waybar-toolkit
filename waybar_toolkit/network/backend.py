"""Wi-Fi, wired, VPN (NetworkManager) and Bluetooth (BlueZ) — no GTK import.

Everything goes through ``nmcli`` and ``bluetoothctl``; the parsers take
their text output so they can be tested. Actions return ``None`` on
success or an error message.

Wi-Fi passwords never go on a command line (other users can read
``/proc/*/cmdline``): a new secured network is added without its secret
and activated with ``passwd-file /dev/stdin``.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field

# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _run(args: list[str], timeout: float = 10, stdin: str | None = None) -> tuple[bool, str]:
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=stdin)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    text = (out.stdout if out.returncode == 0 else (out.stderr.strip() or out.stdout.strip()))
    return out.returncode == 0, text


def _err(ok_text: tuple[bool, str]) -> str | None:
    ok, text = ok_text
    if ok:
        return None
    # "Error: Connection activation failed: …" → keep the useful part
    return re.sub(r"^Error:\s*", "", text.strip().splitlines()[-1] if text.strip() else "failed")


def split_terse(line: str) -> list[str]:
    """Split an ``nmcli -t`` line: ``:`` separates, ``\\:`` and ``\\\\`` are escapes."""
    fields, cur, i = [], [], 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if c == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    fields.append("".join(cur))
    return fields


def has_nmcli() -> bool:
    return shutil.which("nmcli") is not None


def has_bluetoothctl() -> bool:
    return shutil.which("bluetoothctl") is not None


# ----------------------------------------------------------------------
# Wi-Fi
# ----------------------------------------------------------------------

WIFI_TYPES = ("802-11-wireless", "wifi")
VPN_TYPES = ("vpn", "wireguard")


@dataclass
class WifiNetwork:
    ssid: str
    signal: int
    security: str  # "" for open networks
    in_use: bool = False
    saved: bool = False  # a NetworkManager profile exists for it
    bssids: list[str] = field(default_factory=list)
    channel: str = ""
    rate: str = ""

    @property
    def secured(self) -> bool:
        return bool(self.security) and self.security != "--"

    @property
    def enterprise(self) -> bool:
        return "802.1X" in self.security or "EAP" in self.security


def parse_wifi_list(text: str, saved_ssids: set[str]) -> list[WifiNetwork]:
    """``nmcli -t -f IN-USE,SSID,BSSID,SIGNAL,SECURITY,CHAN,RATE device wifi list``.

    Access points of the same network are merged (strongest signal wins);
    hidden networks (no SSID) are skipped. Sorted: in use, saved, signal.
    """
    nets: dict[str, WifiNetwork] = {}
    for line in text.splitlines():
        parts = split_terse(line)
        if len(parts) < 7:
            continue
        in_use, ssid, bssid, signal, security, chan, rate = parts[:7]
        if not ssid:
            continue
        try:
            strength = int(signal)
        except ValueError:
            strength = 0
        net = nets.get(ssid)
        if net is None:
            net = nets[ssid] = WifiNetwork(ssid, strength, security.strip(), saved=ssid in saved_ssids)
        if in_use.strip() == "*":
            net.in_use = True
        if strength >= net.signal or in_use.strip() == "*":
            net.signal, net.channel, net.rate = max(strength, net.signal), chan, rate
        net.bssids.append(bssid)
    return sorted(nets.values(), key=lambda n: (not n.in_use, not n.saved, -n.signal, n.ssid.lower()))


@dataclass
class Profile:
    name: str
    uuid: str
    type: str
    device: str
    active: bool


def parse_profiles(text: str) -> list[Profile]:
    """``nmcli -t -f NAME,UUID,TYPE,DEVICE,ACTIVE connection show``."""
    profiles = []
    for line in text.splitlines():
        parts = split_terse(line)
        if len(parts) >= 5:
            profiles.append(Profile(parts[0], parts[1], parts[2], parts[3], parts[4] == "yes"))
    return profiles


def profiles() -> list[Profile]:
    ok, text = _run(["nmcli", "-t", "-f", "NAME,UUID,TYPE,DEVICE,ACTIVE", "connection", "show"])
    return parse_profiles(text) if ok else []


def saved_wifi_ssids() -> dict[str, str]:
    """SSID → profile UUID for saved Wi-Fi profiles."""
    result = {}
    for p in profiles():
        if p.type in WIFI_TYPES:
            ok, text = _run(["nmcli", "-t", "-g", "802-11-wireless.ssid", "connection", "show", p.uuid])
            result[text.strip() if ok and text.strip() else p.name] = p.uuid
    return result


def wifi_enabled() -> bool | None:
    ok, text = _run(["nmcli", "-t", "radio", "wifi"])
    return text.strip() == "enabled" if ok else None


def set_wifi_enabled(on: bool) -> str | None:
    return _err(_run(["nmcli", "radio", "wifi", "on" if on else "off"]))


def wifi_networks(rescan: bool = False) -> list[WifiNetwork]:
    ok, text = _run(["nmcli", "-t", "-f", "IN-USE,SSID,BSSID,SIGNAL,SECURITY,CHAN,RATE",
                     "device", "wifi", "list", "--rescan", "yes" if rescan else "auto"], timeout=20)
    return parse_wifi_list(text, set(saved_wifi_ssids())) if ok else []


def wifi_device() -> str | None:
    for dev in devices():
        if dev.type == "wifi":
            return dev.name
    return None


def connect_wifi(net: WifiNetwork, password: str | None = None) -> str | None:
    """Connect to ``net``: a saved profile, an open network, or a new secured one."""
    saved = saved_wifi_ssids()
    if net.ssid in saved and password is None:
        return _err(_run(["nmcli", "connection", "up", "uuid", saved[net.ssid]], timeout=45))
    if not net.secured:
        return _err(_run(["nmcli", "device", "wifi", "connect", net.ssid], timeout=45))
    if password is None:
        return "password required"
    ifname = wifi_device()
    if ifname is None:
        return "no Wi-Fi device"
    uuid = saved.get(net.ssid)
    if uuid is None:
        # New profile without the secret. nmcli hands the PSK from
        # passwd-file to NetworkManager as an agent secret, and NM saves
        # agent secrets of system-owned profiles, so it's kept for next time.
        ok, text = _run(["nmcli", "connection", "add", "type", "wifi", "ifname", ifname,
                         "con-name", net.ssid, "ssid", net.ssid, "wifi-sec.key-mgmt", "wpa-psk"])
        if not ok:
            return _err((ok, text))
        m = re.search(r"\(([0-9a-f-]{36})\)", text)
        uuid = m.group(1) if m else None
        if uuid is None:
            return "couldn't create the connection"
        created = True
    else:
        created = False
    ok, text = _run(["nmcli", "--wait", "40", "connection", "up", "uuid", uuid, "passwd-file", "/dev/stdin"],
                    timeout=45, stdin=f"802-11-wireless-security.psk:{password}\n")
    if not ok and created:
        _run(["nmcli", "connection", "delete", "uuid", uuid])  # don't leave a broken profile behind
    return _err((ok, text))


def disconnect_wifi() -> str | None:
    ifname = wifi_device()
    return _err(_run(["nmcli", "device", "disconnect", ifname])) if ifname else "no Wi-Fi device"


def forget_wifi(ssid: str) -> str | None:
    uuid = saved_wifi_ssids().get(ssid)
    return _err(_run(["nmcli", "connection", "delete", "uuid", uuid])) if uuid else None


# ----------------------------------------------------------------------
# Devices and details
# ----------------------------------------------------------------------


@dataclass
class Device:
    name: str
    type: str
    state: str
    connection: str


def parse_devices(text: str) -> list[Device]:
    """``nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device``."""
    out = []
    for line in text.splitlines():
        parts = split_terse(line)
        if len(parts) >= 4:
            out.append(Device(*parts[:4]))
    return out


def devices() -> list[Device]:
    ok, text = _run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
    return parse_devices(text) if ok else []


def parse_details(text: str) -> dict[str, str]:
    """``nmcli -t -f IP4.ADDRESS,IP4.GATEWAY,IP4.DNS device show DEV`` → first value of each."""
    info: dict[str, str] = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key = re.sub(r"\[\d+\]$", "", key)
        if value and key not in info:
            info[key] = value
    return info


def device_details(name: str) -> dict[str, str]:
    ok, text = _run(["nmcli", "-t", "-f", "IP4.ADDRESS,IP4.GATEWAY,IP4.DNS", "device", "show", name])
    return parse_details(text) if ok else {}


def vpn_profiles() -> list[Profile]:
    return [p for p in profiles() if p.type in VPN_TYPES]


def set_profile_active(uuid: str, active: bool) -> str | None:
    return _err(_run(["nmcli", "connection", "up" if active else "down", "uuid", uuid], timeout=45))


# ----------------------------------------------------------------------
# Bluetooth
# ----------------------------------------------------------------------


@dataclass
class BtDevice:
    address: str
    name: str
    icon: str = ""  # BlueZ icon name: audio-headset, input-mouse, phone…
    paired: bool = False
    connected: bool = False
    trusted: bool = False
    battery: int | None = None

    @property
    def named(self) -> bool:
        """False for devices BlueZ only knows by address (alias "AA-BB-…")."""
        return self.name.replace("-", ":").upper() != self.address.upper()


_DEV_RE = re.compile(r"^Device\s+([0-9A-F]{2}(?::[0-9A-F]{2}){5})\s+(.*)$", re.I)


def parse_bt_devices(text: str) -> list[tuple[str, str]]:
    """``bluetoothctl devices`` → (address, name)."""
    out = []
    for line in text.splitlines():
        m = _DEV_RE.match(line.strip())
        if m:
            out.append((m.group(1).upper(), m.group(2).strip()))
    return out


def parse_bt_info(address: str, text: str) -> BtDevice:
    """``bluetoothctl info ADDR``."""
    dev = BtDevice(address, address)
    for line in text.splitlines():
        key, _, value = line.strip().partition(":")
        value = value.strip()
        if key == "Alias" or (key == "Name" and dev.name == address):
            dev.name = value
        elif key == "Icon":
            dev.icon = value
        elif key == "Paired":
            dev.paired = value == "yes"
        elif key == "Connected":
            dev.connected = value == "yes"
        elif key == "Trusted":
            dev.trusted = value == "yes"
        elif key == "Battery Percentage":
            m = re.search(r"\((\d+)\)", value) or re.search(r"(\d+)", value)
            if m:
                dev.battery = int(m.group(1))
    return dev


def parse_bt_show(text: str) -> dict[str, str]:
    info = {}
    for line in text.splitlines():
        key, _, value = line.strip().partition(":")
        if key in ("Powered", "PowerState", "Discovering", "Name", "Alias") and key not in info:
            info[key] = value.strip()
    return info


def bt_powered() -> bool | None:
    """None if there's no controller (or no bluetoothd)."""
    ok, text = _run(["bluetoothctl", "show"], timeout=5)
    if not ok or "Controller" not in text:
        return None
    return parse_bt_show(text).get("Powered") == "yes"


def set_bt_powered(on: bool) -> str | None:
    if on:
        _run(["rfkill", "unblock", "bluetooth"])  # power on fails while soft-blocked
    ok, text = _run(["bluetoothctl", "power", "on" if on else "off"], timeout=10)
    if "succeeded" in text or ok and "Failed" not in text:
        return None
    return text.strip().splitlines()[-1] if text.strip() else "failed"


def bt_devices() -> list[BtDevice]:
    ok, text = _run(["bluetoothctl", "devices"], timeout=5)
    if not ok:
        return []
    out = []
    for address, _name in parse_bt_devices(text):
        ok, info = _run(["bluetoothctl", "info", address], timeout=5)
        if ok:
            out.append(parse_bt_info(address, info))
    return sorted(out, key=lambda d: (not d.connected, not d.paired, d.name.lower()))


def bt_scan(seconds: int = 8) -> str | None:
    """Look for nearby devices; they then show up in :func:`bt_devices`."""
    ok, text = _run(["bluetoothctl", "--timeout", str(seconds), "scan", "on"], timeout=seconds + 5)
    return None if ok else (text.strip() or "scan failed")


def _bt_action(*args: str, timeout: float = 30) -> str | None:
    ok, text = _run(["bluetoothctl", *args], timeout=timeout)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    failed = [ln for ln in lines if "Failed" in ln or "not available" in ln or "org.bluez.Error" in ln]
    if ok and not failed:
        return None
    return (failed or lines or ["failed"])[-1].strip()


def bt_pair(address: str) -> str | None:
    """Pair, trust (so it reconnects by itself) and connect."""
    err = _bt_action("pair", address, timeout=40)
    if err and "AlreadyExists" not in err:
        return err
    _bt_action("trust", address)
    return _bt_action("connect", address)


def bt_connect(address: str) -> str | None:
    return _bt_action("connect", address)


def bt_disconnect(address: str) -> str | None:
    return _bt_action("disconnect", address)


def bt_forget(address: str) -> str | None:
    return _bt_action("remove", address)


BT_ICONS = {
    "audio-headset": "🎧", "audio-headphones": "🎧", "audio-card": "🔊", "audio-speakers": "🔊",
    "input-mouse": "🖱", "input-keyboard": "⌨", "input-gaming": "🎮", "input-tablet": "✏",
    "phone": "📱", "computer": "💻", "video-display": "🖥", "printer": "🖨", "camera-photo": "📷",
}


def bt_emoji(icon: str) -> str:
    return BT_ICONS.get(icon, "🔵")


def signal_bars(signal: int) -> str:
    return "▂▄▆█"[: max(1, min(4, (signal + 24) // 25))]
