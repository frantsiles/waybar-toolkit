from __future__ import annotations

from pathlib import Path

import pytest

from waybar_toolkit.system.backend import (
    KNOWN_SERVICES,
    Partition,
    add_fstab_command,
    default_mountpoint,
    fstab_entry_for,
    fstab_line,
    human_size,
    kernel_status,
    parse_fstab,
    parse_lsblk,
    parse_show,
    parse_unit_files,
    parse_updates,
    service_command,
    service_states,
    validate_mountpoint,
)
from waybar_toolkit.utils.privileged import PrivilegedCommand, describe

LSBLK = {
    "blockdevices": [
        {
            "name": "sda", "path": "/dev/sda", "type": "disk", "fstype": None,
            "size": 1000204886016, "mountpoints": [], "rm": False, "hotplug": False,
            "children": [
                {
                    "name": "sda1", "path": "/dev/sda1", "type": "part",
                    "fstype": "ntfs", "label": "DATA", "uuid": "504C63F44C63D2F0",
                    "size": 1000203091968, "fsused": 612962717696,
                    "fsavail": 387240370176, "mountpoints": [None],
                    "rm": False, "hotplug": False,
                }
            ],
        },
        {
            "name": "zram0", "path": "/dev/zram0", "type": "disk", "fstype": "swap",
            "uuid": "x", "size": 4294967296, "mountpoints": ["[SWAP]"],
        },
        {
            "name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "fstype": None,
            "size": 1, "mountpoints": [],
            "children": [
                {
                    "name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "type": "part",
                    "fstype": "vfat", "uuid": "5036-2531", "size": 1073741824,
                    "fsused": "346517504", "fsavail": "725110784",
                    "mountpoints": ["/boot"],
                },
                {
                    "name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "type": "part",
                    "fstype": "btrfs", "uuid": "88f5", "size": 10,
                    "mountpoints": ["/var/log", "/home", "/"],
                },
            ],
        },
        {
            "name": "sdb", "path": "/dev/sdb", "type": "disk", "fstype": None,
            "rm": True, "hotplug": True, "size": 64,
            "children": [
                {
                    "name": "sdb1", "path": "/dev/sdb1", "type": "part",
                    "fstype": "exfat", "label": "USB stick", "uuid": "AB12-CD34",
                    "size": 64, "mountpoints": ["/run/media/me/USB stick"],
                    "rm": True, "hotplug": True,
                }
            ],
        },
    ]
}

FSTAB = """\
# /etc/fstab
UUID=88f5\t/\tbtrfs\trw,subvol=/@\t0 0
UUID=88f5 /home btrfs rw,subvol=/@home 0 0
UUID=5036-2531 /boot vfat rw 0 2
"""


def _parts() -> dict[str, Partition]:
    return {p.name: p for p in parse_lsblk(LSBLK)}


# -- kernel -------------------------------------------------------------


def _modules(tmp_path: Path, *versions: str, empty: tuple[str, ...] = ()) -> Path:
    for v in versions:
        (tmp_path / v / "kernel").mkdir(parents=True)
    for v in empty:  # leftover directory after the package was removed
        (tmp_path / v / "extramodules").mkdir(parents=True)
    return tmp_path


def test_no_reboot_when_running_kernel_has_modules(tmp_path: Path) -> None:
    mods = _modules(tmp_path, "7.3.8-arch1-1", "6.18.67-1-lts")
    st = kernel_status("7.3.8-arch1-1", mods)
    assert not st.reboot_required


def test_reboot_required_after_kernel_upgrade(tmp_path: Path) -> None:
    mods = _modules(tmp_path, "7.3.9-arch1-1", empty=("7.3.8-arch1-1",))
    st = kernel_status("7.3.8-arch1-1", mods)
    assert st.reboot_required
    assert st.installed == ("7.3.9-arch1-1",)


def test_kernel_status_missing_dir(tmp_path: Path) -> None:
    assert kernel_status("x", tmp_path / "nope").reboot_required


# -- disks --------------------------------------------------------------


def test_parse_lsblk_flattens_and_skips_swap() -> None:
    parts = _parts()
    assert set(parts) == {"sda1", "nvme0n1p1", "nvme0n1p2", "sdb1"}
    data = parts["sda1"]
    assert data.display_name == "DATA"
    assert data.disk == "sda"
    assert not data.mounted  # [None] mountpoints
    assert data.usage_fraction == pytest.approx(0.613, abs=0.001)
    assert parts["nvme0n1p1"].used == 346517504  # numeric strings accepted


def test_system_partitions_are_protected() -> None:
    parts = _parts()
    for name in ("nvme0n1p1", "nvme0n1p2"):
        assert parts[name].is_system
        assert not parts[name].can_unmount
        assert not parts[name].can_auto_mount
    usb = parts["sdb1"]
    assert usb.removable and usb.can_unmount and usb.can_auto_mount


def test_fstab_lookup_by_uuid_label_and_path() -> None:
    parts = _parts()
    entries = parse_fstab(FSTAB)
    assert fstab_entry_for(parts["nvme0n1p1"], entries).mountpoint == "/boot"
    assert fstab_entry_for(parts["sda1"], entries) is None
    by_label = parse_fstab("LABEL=DATA /data ntfs3 defaults 0 0")
    assert fstab_entry_for(parts["sda1"], by_label).mountpoint == "/data"
    by_path = parse_fstab("/dev/sda1 /data ntfs3 defaults 0 0")
    assert fstab_entry_for(parts["sda1"], by_path) is not None


def test_fstab_line_matches_the_manual_data_entry() -> None:
    data = _parts()["sda1"]
    assert default_mountpoint(data) == "/mnt/DATA"
    assert fstab_line(data, "/mnt/DATA", 1000, 1000) == (
        "UUID=504C63F44C63D2F0 /mnt/DATA ntfs3 "
        "defaults,noatime,uid=1000,gid=1000,umask=022,windows_names,"
        "nofail,x-systemd.device-timeout=10s 0 0"
    )


def test_fstab_line_other_filesystems() -> None:
    usb = _parts()["sdb1"]
    assert default_mountpoint(usb) == "/mnt/USB_stick"
    line = fstab_line(usb, "/mnt/USB_stick", 1000, 1000)
    assert line.split()[2] == "exfat" and "uid=1000" in line and "windows_names" not in line
    ext = Partition("sdc1", "/dev/sdc1", "ext4", "", "abcd-ef", 1, None, None, (), False, "sdc")
    assert default_mountpoint(ext) == "/mnt/abcd-ef"
    line = fstab_line(ext, "/mnt/x", 1000, 1000)
    assert "uid=" not in line and line.endswith(" 0 2")


@pytest.mark.parametrize(
    ("mountpoint", "ok"),
    [
        ("/mnt/wbt-test-not-mounted", True),
        ("mnt/DATA", False),
        ("/", False),
        ("/mnt/my disk", False),
        ("/mnt/../etc", False),
        ("/home/backup", False),
        ("/boot", False),
    ],
)
def test_validate_mountpoint(mountpoint: str, ok: bool) -> None:
    assert (validate_mountpoint(mountpoint, parse_fstab(FSTAB)) is None) is ok


def test_validate_mountpoint_already_in_fstab() -> None:
    entries = parse_fstab("UUID=1 /mnt/DATA ntfs3 defaults 0 0")
    assert "already used" in validate_mountpoint("/mnt/DATA/", entries)


def test_add_fstab_command_passes_values_as_arguments() -> None:
    line = "UUID=1 /mnt/x ntfs3 defaults 0 0"
    cmd = add_fstab_command(line, "/mnt/x", stamp="20261211_120000")
    argv = cmd.argv()
    assert argv[:3] == ["pkexec", "/bin/sh", "-c"]
    assert line not in argv[3]  # never interpolated into the script
    assert argv[-3:] == [line, "/mnt/x", "20261211_120000"]
    shown = describe(cmd)
    assert "/etc/fstab.bak-20261211_120000" in shown
    assert "'UUID=1 /mnt/x ntfs3 defaults 0 0'" in shown


def test_describe_many_args() -> None:
    cmd = PrivilegedCommand("echo $1 $10", tuple(str(i) for i in range(1, 11)))
    assert describe(cmd) == "echo 1 10"


# -- updates ------------------------------------------------------------


def test_parse_updates() -> None:
    text = "linux 7.3.8.arch1-1 -> 7.3.9.arch1-1\nmesa 1:26.0-1 -> 1:26.1-1\n\ngarbage\n"
    ups = parse_updates(text)
    assert [(u.name, u.new) for u in ups] == [
        ("linux", "7.3.9.arch1-1"),
        ("mesa", "1:26.1-1"),
    ]
    assert parse_updates("paru-bin 2.0-1 -> 2.1-1", aur=True)[0].aur


# -- services -----------------------------------------------------------

SHOW = """\
Id=docker.service
ActiveState=active
UnitFileState=enabled

Id=sshd.service
ActiveState=inactive
UnitFileState=disabled
"""


def test_service_states_only_installed_known_units() -> None:
    installed = parse_unit_files(
        "docker.service enabled disabled\nsshd.service disabled disabled\nfoo.service static -\n"
    )
    states = service_states(installed, parse_show(SHOW))
    assert [(s.service.title, s.running, s.enabled_at_boot) for s in states] == [
        ("Docker", True, True),
        ("SSH server", False, False),
    ]


def test_service_command_stops_companion_socket() -> None:
    docker = next(s for s in KNOWN_SERVICES if s.unit == "docker.service")
    from waybar_toolkit.system.backend import ServiceState

    state = ServiceState(docker, "active", "enabled")
    assert service_command(state, "stop") == ["systemctl", "stop", "docker.socket", "docker.service"]
    assert service_command(state, "start") == ["systemctl", "start", "docker.service"]
    with pytest.raises(ValueError):
        service_command(state, "rm -rf")


def test_human_size() -> None:
    assert human_size(None) == "—"
    assert human_size(512) == "512 B"
    assert human_size(1000204886016) == "1.0 TB"
    assert human_size(1073741824) == "1.1 GB"
