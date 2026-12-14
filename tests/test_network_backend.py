from __future__ import annotations

from waybar_toolkit.network import backend as nb

WIFI = (
    "*:Casa 5g:E8\\:D7\\:65\\:61\\:6B\\:F4:63:WPA2:36:270 Mbit/s\n"
    " :Casa:E8\\:D7\\:65\\:61\\:6B\\:F0:100:WPA2:2:1170 Mbit/s\n"
    " :Cafe:AA\\:AA\\:AA\\:AA\\:AA\\:01:40::6:54 Mbit/s\n"
    " :Cafe:AA\\:AA\\:AA\\:AA\\:AA\\:02:70::11:54 Mbit/s\n"
    " ::BB\\:BB\\:BB\\:BB\\:BB\\:BB:90:WPA2:1:54 Mbit/s\n"
    " :Odd\\:name:CC\\:CC\\:CC\\:CC\\:CC\\:CC:20:WPA2 802.1X:1:54 Mbit/s\n"
)


def test_split_terse() -> None:
    assert nb.split_terse("a\\:b:c\\\\d:") == ["a:b", "c\\d", ""]


def test_parse_wifi_list() -> None:
    nets = nb.parse_wifi_list(WIFI, {"Casa 5g"})
    assert [n.ssid for n in nets] == ["Casa 5g", "Casa", "Cafe", "Odd:name"]  # hidden one skipped
    casa5, casa, cafe, odd = nets
    assert casa5.in_use and casa5.saved and casa5.bssids == ["E8:D7:65:61:6B:F4"]
    assert not casa.saved and casa.signal == 100
    assert cafe.signal == 70 and len(cafe.bssids) == 2 and not cafe.secured
    assert odd.secured and odd.enterprise


def test_profiles_devices_details() -> None:
    profs = nb.parse_profiles("Casa:42e7:802-11-wireless:wlo1:yes\nWork VPN:99aa:vpn::no\n")
    assert profs[1] == nb.Profile("Work VPN", "99aa", "vpn", "", False)
    devs = nb.parse_devices("wlo1:wifi:connected:Casa\neno1:ethernet:unavailable:\n")
    assert devs[0] == nb.Device("wlo1", "wifi", "connected", "Casa")
    info = nb.parse_details("IP4.ADDRESS[1]:192.168.1.5/24\nIP4.ADDRESS[2]:10.0.0.2/8\nIP4.GATEWAY:192.168.1.1\n")
    assert info == {"IP4.ADDRESS": "192.168.1.5/24", "IP4.GATEWAY": "192.168.1.1"}


def test_connect_new_secured_network_uses_stdin_and_cleans_up(monkeypatch) -> None:
    calls = []

    def fake_run(args, timeout=10, stdin=None):
        calls.append((args, stdin))
        if args[:3] == ["nmcli", "connection", "add"]:
            return True, "Connection 'Casa' (0a1b2c3d-0000-1111-2222-333344445555) successfully added."
        if "up" in args:
            return False, "Error: Connection activation failed: Secrets were required, but not provided."
        return True, ""

    monkeypatch.setattr(nb, "_run", fake_run)
    monkeypatch.setattr(nb, "saved_wifi_ssids", lambda: {})
    monkeypatch.setattr(nb, "wifi_device", lambda: "wlo1")
    net = nb.WifiNetwork("Casa", 90, "WPA2")
    err = nb.connect_wifi(net, "s3cret")
    assert err == "Connection activation failed: Secrets were required, but not provided."
    # The password only travels through stdin
    assert all("s3cret" not in " ".join(args) for args, _ in calls)
    up = next(c for c in calls if "up" in c[0])
    assert up[0][-2:] == ["passwd-file", "/dev/stdin"] and up[1] == "802-11-wireless-security.psk:s3cret\n"
    # The half-made profile is deleted
    assert calls[-1][0] == ["nmcli", "connection", "delete", "uuid", "0a1b2c3d-0000-1111-2222-333344445555"]


def test_connect_saved_and_open(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(nb, "_run", lambda args, timeout=10, stdin=None: (calls.append(args), (True, ""))[1])
    monkeypatch.setattr(nb, "saved_wifi_ssids", lambda: {"Casa": "uuid-1"})
    assert nb.connect_wifi(nb.WifiNetwork("Casa", 90, "WPA2")) is None
    assert calls[-1] == ["nmcli", "connection", "up", "uuid", "uuid-1"]
    assert nb.connect_wifi(nb.WifiNetwork("Cafe", 50, "")) is None
    assert calls[-1] == ["nmcli", "device", "wifi", "connect", "Cafe"]
    assert nb.connect_wifi(nb.WifiNetwork("Nueva", 50, "WPA2")) == "password required"


BT_INFO = """Device 11:22:33:44:55:66 (public)
\tName: WH-1000XM4
\tAlias: Audífonos
\tClass: 0x00240404
\tIcon: audio-headset
\tPaired: yes
\tBonded: yes
\tTrusted: yes
\tBlocked: no
\tConnected: yes
\tBattery Percentage: 0x46 (70)
"""


def test_bluetooth_parsers() -> None:
    assert nb.parse_bt_devices("Device 11:22:33:44:55:66 WH-1000XM4\nController x\n") == [
        ("11:22:33:44:55:66", "WH-1000XM4")]
    dev = nb.parse_bt_info("11:22:33:44:55:66", BT_INFO)
    assert (dev.name, dev.icon, dev.paired, dev.connected, dev.trusted, dev.battery) == (
        "Audífonos", "audio-headset", True, True, True, 70)
    assert dev.named and not nb.BtDevice("76:5E:62:7C:0A:A3", "76-5E-62-7C-0A-A3").named
    assert nb.bt_emoji(dev.icon) == "🎧" and nb.bt_emoji("weird") == "🔵"
    show = nb.parse_bt_show("Controller 24:41 (public)\n\tName: arch\n\tPowered: yes\n\tDiscovering: no\n")
    assert show["Powered"] == "yes"


def test_bt_action_errors(monkeypatch) -> None:
    monkeypatch.setattr(nb, "_run", lambda args, timeout=10, stdin=None: (
        True, "Attempting to connect to 11:22\nFailed to connect: org.bluez.Error.Failed br-connection-page-timeout\n"))
    assert "page-timeout" in nb.bt_connect("11:22")
    monkeypatch.setattr(nb, "_run", lambda args, timeout=10, stdin=None: (True, "Connection successful\n"))
    assert nb.bt_connect("11:22") is None


def test_signal_bars() -> None:
    assert nb.signal_bars(100) == "▂▄▆█" and nb.signal_bars(5) == "▂" and nb.signal_bars(60) == "▂▄▆"
