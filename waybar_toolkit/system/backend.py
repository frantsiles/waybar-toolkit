"""System & maintenance: pending reboot, disks, updates and services.

No GTK here; every function that touches the system takes its inputs
(paths, command output) as arguments or has a thin wrapper, so the logic
is testable without root or real hardware.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from waybar_toolkit.i18n import N_, _
from waybar_toolkit.utils.privileged import PrivilegedCommand

# ----------------------------------------------------------------------
# Pending reboot
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class KernelStatus:
    running: str
    installed: tuple[str, ...]  # module directories in /usr/lib/modules

    @property
    def reboot_required(self) -> bool:
        # The running kernel's modules are removed when its package is
        # upgraded; until reboot, loading any new module (ntfs3, veth…) fails.
        return self.running not in self.installed


def kernel_status(
    running: str | None = None, modules_dir: Path = Path("/usr/lib/modules")
) -> KernelStatus:
    running = running or platform.release()
    try:
        installed = tuple(
            sorted(p.name for p in modules_dir.iterdir() if (p / "modules.dep").exists()
                   or (p / "kernel").is_dir())
        )
    except OSError:
        installed = ()
    return KernelStatus(running=running, installed=installed)


# ----------------------------------------------------------------------
# Disks
# ----------------------------------------------------------------------

SYSTEM_MOUNT_PREFIXES = ("/boot", "/efi", "/home", "/var", "/usr", "/opt", "/srv", "/root")
_SKIP_FSTYPES = {"swap", "crypto_LUKS", "LVM2_member", "linux_raid_member", "iso9660"}

# fstab filesystem type and options per detected filesystem
_FSTAB_TYPES = {
    "ntfs": "ntfs3",
    "ntfs3": "ntfs3",
    "exfat": "exfat",
    "vfat": "vfat",
    "ext4": "ext4",
    "ext3": "ext3",
    "btrfs": "btrfs",
    "xfs": "xfs",
    "f2fs": "f2fs",
}
_OWNER_FS = {"ntfs3", "exfat", "vfat"}  # no unix permissions: set owner at mount
_FSCK_PASS = {"ext4": 2, "ext3": 2, "xfs": 2, "f2fs": 2}


@dataclass(frozen=True)
class Partition:
    name: str
    path: str
    fstype: str
    label: str
    uuid: str
    size: int
    used: int | None
    avail: int | None
    mountpoints: tuple[str, ...]
    removable: bool
    disk: str

    @property
    def mounted(self) -> bool:
        return bool(self.mountpoints)

    @property
    def display_name(self) -> str:
        return self.label or self.name

    @property
    def is_system(self) -> bool:
        return any(
            m == "/" or any(m == p or m.startswith(p + "/") for p in SYSTEM_MOUNT_PREFIXES)
            for m in self.mountpoints
        )

    @property
    def can_unmount(self) -> bool:
        return self.mounted and not self.is_system

    @property
    def can_auto_mount(self) -> bool:
        """Whether we know how to write an fstab entry for this filesystem."""
        return bool(self.uuid) and self.fstype in _FSTAB_TYPES and not self.is_system

    @property
    def usage_fraction(self) -> float | None:
        if self.used is None or not self.size:
            return None
        total = self.used + (self.avail or 0)
        return self.used / total if total else None


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_lsblk(data: dict) -> list[Partition]:
    """Flatten ``lsblk -J -b`` output into mountable filesystems."""
    out: list[Partition] = []

    def walk(devices: Iterable[dict], disk: str) -> None:
        for dev in devices or ():
            name = dev.get("name") or ""
            top = disk or name
            fstype = dev.get("fstype") or ""
            if (
                fstype
                and fstype not in _SKIP_FSTYPES
                and not name.startswith(("zram", "loop"))
            ):
                mps = tuple(m for m in (dev.get("mountpoints") or []) if m)
                out.append(
                    Partition(
                        name=name,
                        path=dev.get("path") or f"/dev/{name}",
                        fstype=fstype,
                        label=dev.get("label") or "",
                        uuid=dev.get("uuid") or "",
                        size=_int(dev.get("size")) or 0,
                        used=_int(dev.get("fsused")),
                        avail=_int(dev.get("fsavail")),
                        mountpoints=mps,
                        removable=bool(dev.get("rm") or dev.get("hotplug")),
                        disk=top,
                    )
                )
            walk(dev.get("children") or [], top)

    walk(data.get("blockdevices") or [], "")
    return out


LSBLK_COLUMNS = "NAME,PATH,TYPE,FSTYPE,LABEL,UUID,SIZE,FSUSED,FSAVAIL,MOUNTPOINTS,RM,HOTPLUG"


def list_partitions() -> list[Partition]:
    proc = subprocess.run(
        ["lsblk", "-J", "-b", "-o", LSBLK_COLUMNS],
        capture_output=True, text=True, timeout=10, check=True,
    )
    return parse_lsblk(json.loads(proc.stdout))


@dataclass(frozen=True)
class FstabEntry:
    spec: str
    mountpoint: str
    fstype: str
    options: str


def parse_fstab(text: str) -> list[FstabEntry]:
    entries = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        options = parts[3] if len(parts) > 3 else "defaults"
        entries.append(FstabEntry(parts[0], parts[1].replace("\\040", " "), parts[2], options))
    return entries


def read_fstab(path: Path = Path("/etc/fstab")) -> list[FstabEntry]:
    try:
        return parse_fstab(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return []


def fstab_entry_for(part: Partition, entries: Iterable[FstabEntry]) -> FstabEntry | None:
    specs = {part.path}
    if part.uuid:
        specs |= {f"UUID={part.uuid}", f"/dev/disk/by-uuid/{part.uuid}"}
    if part.label:
        specs |= {f"LABEL={part.label}", f"/dev/disk/by-label/{part.label}"}
    for entry in entries:
        if entry.spec.strip('"') in specs or entry.spec.replace('"', "") in specs:
            return entry
    return None


def default_mountpoint(part: Partition) -> str:
    base = part.label or part.uuid[:8] or part.name
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or part.name
    return f"/mnt/{safe}"


def fstab_line(part: Partition, mountpoint: str, uid: int, gid: int) -> str:
    fstype = _FSTAB_TYPES[part.fstype]
    opts = ["defaults", "noatime"]
    if fstype in _OWNER_FS:
        opts += [f"uid={uid}", f"gid={gid}", "umask=022"]
    if fstype == "ntfs3":
        opts.append("windows_names")
    # Never block boot if the disk is missing or slow
    opts += ["nofail", "x-systemd.device-timeout=10s"]
    passno = _FSCK_PASS.get(fstype, 0)
    return f"UUID={part.uuid} {mountpoint} {fstype} {','.join(opts)} 0 {passno}"


_FSTAB_SCRIPT = """set -e
cp -p /etc/fstab "/etc/fstab.bak-$3"
mkdir -p "$2"
printf '%s\\n' "$1" >> /etc/fstab
systemctl daemon-reload
mount "$2" 2>/dev/null || true
"""


def add_fstab_command(line: str, mountpoint: str, stamp: str | None = None) -> PrivilegedCommand:
    """Back up fstab, create the mount point, append ``line`` and mount it."""
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    return PrivilegedCommand(_FSTAB_SCRIPT, (line, mountpoint, stamp))


def validate_mountpoint(mountpoint: str, entries: Iterable[FstabEntry]) -> str | None:
    """Error message, or None if ``mountpoint`` is usable for a new entry."""
    if not mountpoint.startswith("/") or mountpoint.rstrip("/") in ("", "/"):
        return _("The mount point must be an absolute path such as /mnt/DATA.")
    if any(c.isspace() for c in mountpoint):
        return _("The mount point cannot contain spaces.")
    if ".." in Path(mountpoint).parts:
        return _("The mount point cannot contain '..'.")
    norm = mountpoint.rstrip("/")
    if any(e.mountpoint.rstrip("/") == norm for e in entries):
        return _("{path} is already used in /etc/fstab.").format(path=norm)
    if norm == "/" or any(norm == p or norm.startswith(p + "/") for p in SYSTEM_MOUNT_PREFIXES):
        return _("{path} is a system location; use /mnt/… instead.").format(path=norm)
    if os.path.ismount(norm):
        return _("Something is already mounted on {path}.").format(path=norm)
    return None


def mount_command(part: Partition) -> list[str]:
    return ["udisksctl", "mount", "--block-device", part.path, "--no-user-interaction"]


def unmount_command(part: Partition) -> list[str]:
    return ["udisksctl", "unmount", "--block-device", part.path]


# ----------------------------------------------------------------------
# Updates
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Update:
    name: str
    old: str
    new: str
    aur: bool = False


def parse_updates(text: str, aur: bool = False) -> list[Update]:
    """Parse ``checkupdates`` / ``paru -Qua`` lines: ``name old -> new``."""
    updates = []
    for line in text.splitlines():
        m = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)", line.strip())
        if m:
            updates.append(Update(m.group(1), m.group(2), m.group(3), aur))
    return updates


@dataclass
class UpdatesResult:
    repo: list[Update] = field(default_factory=list)
    aur: list[Update] = field(default_factory=list)
    available: bool = True  # False when checkupdates is missing
    error: str = ""

    @property
    def total(self) -> int:
        return len(self.repo) + len(self.aur)


AUR_HELPERS = ("paru", "yay")


def check_updates() -> UpdatesResult:
    result = UpdatesResult()
    if shutil.which("checkupdates") is None:
        result.available = False
    else:
        try:
            # Exit code 2 means "no updates"
            proc = subprocess.run(["checkupdates"], capture_output=True, text=True, timeout=120)
            if proc.returncode not in (0, 2):
                result.error = proc.stderr.strip() or f"checkupdates exit {proc.returncode}"
            result.repo = parse_updates(proc.stdout)
        except (OSError, subprocess.SubprocessError) as exc:
            result.error = str(exc)
    helper = next((h for h in AUR_HELPERS if shutil.which(h)), None)
    if helper:
        try:
            proc = subprocess.run([helper, "-Qua"], capture_output=True, text=True, timeout=120)
            result.aur = parse_updates(proc.stdout, aur=True)
        except (OSError, subprocess.SubprocessError):
            pass
    return result


# ----------------------------------------------------------------------
# Services
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class KnownService:
    unit: str
    title: str  # marked with N_(); translate with _() when shown
    # Extra units stopped/started with it (e.g. a socket that would
    # otherwise start the service again on demand)
    companions: tuple[str, ...] = ()


KNOWN_SERVICES: tuple[KnownService, ...] = (
    KnownService("docker.service", "Docker", ("docker.socket",)),
    KnownService("containerd.service", "containerd"),
    KnownService("podman.service", "Podman", ("podman.socket",)),
    KnownService("ollama.service", "Ollama"),
    KnownService("libvirtd.service", N_("libvirt (VMs)"), ("libvirtd.socket",)),
    KnownService("postgresql.service", "PostgreSQL"),
    KnownService("mariadb.service", "MariaDB"),
    KnownService("mysqld.service", "MySQL"),
    KnownService("redis.service", "Redis"),
    KnownService("valkey.service", "Valkey"),
    KnownService("nginx.service", "nginx"),
    KnownService("httpd.service", "Apache"),
    KnownService("sshd.service", N_("SSH server")),
    KnownService("cups.service", N_("Printing (CUPS)"), ("cups.socket",)),
    KnownService("bluetooth.service", "Bluetooth"),
    KnownService("tailscaled.service", "Tailscale"),
)


@dataclass(frozen=True)
class ServiceState:
    service: KnownService
    active: str  # active, inactive, failed, activating…
    enabled: str  # enabled, disabled, static, masked…

    @property
    def running(self) -> bool:
        return self.active in ("active", "activating", "reloading")

    @property
    def enabled_at_boot(self) -> bool:
        return self.enabled in ("enabled", "enabled-runtime", "alias")


def parse_unit_files(text: str) -> set[str]:
    """Unit names from ``systemctl list-unit-files --no-legend``."""
    return {line.split()[0] for line in text.splitlines() if line.strip()}


def parse_show(text: str) -> dict[str, dict[str, str]]:
    """Parse ``systemctl show -p Id,ActiveState,UnitFileState u1 u2…``."""
    units: dict[str, dict[str, str]] = {}
    for block in text.strip().split("\n\n"):
        props = dict(
            line.split("=", 1) for line in block.splitlines() if "=" in line
        )
        if props.get("Id"):
            units[props["Id"]] = props
    return units


def service_states(
    installed_units: set[str], show: dict[str, dict[str, str]]
) -> list[ServiceState]:
    states = []
    for svc in KNOWN_SERVICES:
        if svc.unit not in installed_units:
            continue
        props = show.get(svc.unit, {})
        states.append(
            ServiceState(svc, props.get("ActiveState", "unknown"), props.get("UnitFileState", "unknown"))
        )
    return states


def list_services() -> list[ServiceState]:
    files = subprocess.run(
        ["systemctl", "list-unit-files", "--type=service", "--no-legend", "--no-pager"],
        capture_output=True, text=True, timeout=10,
    ).stdout
    installed = parse_unit_files(files)
    present = [s.unit for s in KNOWN_SERVICES if s.unit in installed]
    if not present:
        return []
    show = subprocess.run(
        ["systemctl", "show", "-p", "Id,ActiveState,UnitFileState", "--no-pager", *present],
        capture_output=True, text=True, timeout=10,
    ).stdout
    return service_states(installed, parse_show(show))


def service_command(state: ServiceState, action: str) -> list[str]:
    """systemctl command; polkit asks for the password when needed."""
    if action not in ("start", "stop", "enable", "disable"):
        raise ValueError(action)
    units = [state.service.unit]
    if action in ("stop", "disable"):
        units = [*state.service.companions, *units]
    return ["systemctl", action, *units]


# ----------------------------------------------------------------------
# Formatting
# ----------------------------------------------------------------------


def human_size(num: int | None) -> str:
    if num is None:
        return "—"
    size = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1000 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.1f} TB"
