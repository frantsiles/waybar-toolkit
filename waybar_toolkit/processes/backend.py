"""Backend for querying processes and system stats via /proc.

No external dependencies — reads directly from the Linux procfs.
"""

from __future__ import annotations

import os
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path


class ProcessBackendError(RuntimeError):
    """Base error for process backend operations."""


class ProcessSnapshotError(ProcessBackendError):
    """Raised when process snapshot collection fails."""


class SystemStatsError(ProcessBackendError):
    """Raised when system stats collection fails."""

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ProcessInfo:
    """Information about a single process."""

    pid: int
    ppid: int
    name: str
    user: str
    state: str
    cpu_percent: float
    mem_percent: float
    mem_rss_kb: int
    threads: int
    cmdline: str
    # Storage read+write in bytes/s (/proc/PID/io); None when not readable
    # (other users' processes, unless running as root)
    io_bps: float | None = None

    # Internal — previous CPU jiffies for delta calculation
    _utime: int = field(default=0, repr=False)
    _stime: int = field(default=0, repr=False)


@dataclass
class SystemStats:
    """System-wide resource statistics."""

    cpu_percent_total: float
    cpu_percent_per_core: list[float]
    mem_total_kb: int
    mem_used_kb: int
    mem_available_kb: int
    mem_cached_kb: int
    uptime_seconds: float
    load_avg: tuple[float, float, float]
    process_count: int


@dataclass
class _ProcStaticInfo:
    """Cached process fields that rarely change while PID is alive."""

    ppid: int
    name: str
    user: str
    cmdline: str
    io_readable: bool = True  # False after /proc/PID/io was refused once


def _read_proc_io_bytes(pid_dir: str) -> int | None:
    """read_bytes + write_bytes from /proc/<pid>/io (None if not allowed)."""
    text = _read_file(f"{pid_dir}/io")
    if not text:
        return None
    total = 0
    for line in text.splitlines():
        if line.startswith(("read_bytes:", "write_bytes:")):
            try:
                total += int(line.split(":", 1)[1])
            except ValueError:
                return None
    return total


# ---------------------------------------------------------------------------
# Signal definitions
# ---------------------------------------------------------------------------

SIGNALS = {
    "SIGTERM": signal.SIGTERM,
    "SIGKILL": signal.SIGKILL,
    "SIGSTOP": signal.SIGSTOP,
    "SIGCONT": signal.SIGCONT,
    "SIGHUP": signal.SIGHUP,
}


# ---------------------------------------------------------------------------
# UID → username cache
# ---------------------------------------------------------------------------

_UID_CACHE: dict[int, str] = {}


def _uid_to_user(uid: int) -> str:
    """Resolve UID to username, caching results."""
    if uid in _UID_CACHE:
        return _UID_CACHE[uid]
    try:
        import pwd

        name = pwd.getpwuid(uid).pw_name
    except (KeyError, ImportError):
        name = str(uid)
    _UID_CACHE[uid] = name
    return name


# ---------------------------------------------------------------------------
# /proc readers
# ---------------------------------------------------------------------------

PROC = Path("/proc")


def _read_file(path: str | Path) -> str | None:
    """Read a proc file, returning None on any error.

    Takes plain strings in the hot loop: pathlib costs more than the read.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _parse_proc_stat_line(line: str) -> tuple[int, ...]:
    """Parse a 'cpuN ...' line from /proc/stat into integer jiffies."""
    parts = line.split()
    return tuple(int(p) for p in parts[1:])

def _read_proc_stat_snapshot(
    pid_dir: str,
) -> tuple[str, int, str, int, int, int] | None:
    """Read dynamic process fields from /proc/<pid>/stat."""

    # --- /proc/<pid>/stat ---
    stat_text = _read_file(f"{pid_dir}/stat")
    if not stat_text:
        return None

    # The comm field is enclosed in parens and may contain spaces/parens itself.
    # Find the last ')' to safely split.
    try:
        comm_start = stat_text.index("(")
        comm_end = stat_text.rindex(")")
        comm = stat_text[comm_start + 1 : comm_end]
        fields = stat_text[comm_end + 2 :].split()
    except (ValueError, IndexError):
        return None

    if len(fields) < 20:
        return None

    state = fields[0]       # index 2 in stat(5), but 0 after split past comm
    ppid = int(fields[1])   # index 3
    utime = int(fields[11]) # index 13
    stime = int(fields[12]) # index 14
    threads = int(fields[17])  # index 19
    return comm, ppid, state, utime, stime, threads


def _read_proc_cmdline(pid_dir: str, comm: str) -> str:
    """Read process cmdline once; fallback to [comm] if missing."""
    cmdline_text = _read_file(f"{pid_dir}/cmdline")
    if cmdline_text:
        cmdline = cmdline_text.replace("\x00", " ").strip()
        if cmdline:
            return cmdline
    return f"[{comm}]"


def _read_proc_rss_kb(pid_dir: str, page_size_kb: int) -> int:
    """Read RSS memory from /proc/<pid>/statm in KiB."""
    statm_text = _read_file(f"{pid_dir}/statm")
    if not statm_text:
        return 0
    try:
        rss_pages = int(statm_text.split()[1])
    except (ValueError, IndexError):
        return 0
    return rss_pages * page_size_kb


# ---------------------------------------------------------------------------
# ProcessBackend
# ---------------------------------------------------------------------------


class ProcessBackend:
    """Reads process and system information from /proc."""

    def __init__(self) -> None:
        # Previous snapshots for CPU% delta calculation
        self._prev_procs: dict[int, tuple[int, int]] = {}  # pid → (utime, stime)
        self._prev_io: dict[int, int] = {}  # pid → read+write bytes
        self._static_procs: dict[int, _ProcStaticInfo] = {}
        self._prev_cpu_jiffies: list[tuple[int, ...]] = []  # per core
        self._prev_total_jiffies: tuple[int, ...] = ()
        self._prev_time: float = 0.0
        self._hz: int = os.sysconf("SC_CLK_TCK")  # Usually 100
        self._page_size_kb: int = max(1, os.sysconf("SC_PAGE_SIZE") // 1024)

    # ------------------------------------------------------------------
    # Processes
    # ------------------------------------------------------------------

    def get_processes(self) -> list[ProcessInfo]:
        """Return a list of all running processes with CPU/MEM%."""
        try:
            now = time.monotonic()
            elapsed = now - self._prev_time if self._prev_time else 0.0
            self._prev_time = now

            mem_total = self._get_mem_total_kb()

            procs: list[ProcessInfo] = []
            for name in os.listdir(PROC):
                if not name.isdigit():
                    continue
                pid = int(name)
                entry = f"/proc/{name}"
                snapshot = _read_proc_stat_snapshot(entry)
                if snapshot is None:
                    continue
                comm, ppid, state, utime, stime, threads = snapshot

                static_info = self._static_procs.get(pid)
                if (
                    static_info is None
                    or static_info.name != comm
                    or static_info.ppid != ppid
                ):
                    try:
                        uid = os.stat(entry).st_uid
                    except OSError:
                        continue
                    static_info = _ProcStaticInfo(
                        ppid=ppid,
                        name=comm,
                        user=_uid_to_user(uid),
                        cmdline=_read_proc_cmdline(entry, comm),
                    )
                    self._static_procs[pid] = static_info

                info = ProcessInfo(
                    pid=pid,
                    ppid=static_info.ppid,
                    name=static_info.name,
                    user=static_info.user,
                    state=state,
                    cpu_percent=0.0,
                    mem_percent=0.0,
                    mem_rss_kb=_read_proc_rss_kb(entry, self._page_size_kb),
                    threads=threads,
                    cmdline=static_info.cmdline,
                    _utime=utime,
                    _stime=stime,
                )

                # CPU% delta
                if elapsed > 0 and pid in self._prev_procs:
                    prev_u, prev_s = self._prev_procs[pid]
                    delta_jiffies = (info._utime - prev_u) + (
                        info._stime - prev_s
                    )
                    cpu_seconds = delta_jiffies / self._hz
                    info.cpu_percent = round((cpu_seconds / elapsed) * 100, 1)
                else:
                    info.cpu_percent = 0.0

                # MEM%
                if mem_total > 0:
                    info.mem_percent = round(
                        (info.mem_rss_kb / mem_total) * 100, 1
                    )

                # Disk I/O rate (only processes we may inspect)
                if static_info.io_readable:
                    io_total = _read_proc_io_bytes(entry)
                    if io_total is None:
                        static_info.io_readable = False
                    else:
                        prev_io = self._prev_io.get(pid)
                        if elapsed > 0 and prev_io is not None:
                            info.io_bps = max(0.0, (io_total - prev_io) / elapsed)
                        else:
                            info.io_bps = 0.0
                        self._prev_io[pid] = io_total

                self._prev_procs[pid] = (info._utime, info._stime)
                procs.append(info)

            # Clean stale PIDs from cache
            live_pids = {p.pid for p in procs}
            self._prev_procs = {
                k: v for k, v in self._prev_procs.items() if k in live_pids
            }
            self._static_procs = {
                k: v for k, v in self._static_procs.items() if k in live_pids
            }
            self._prev_io = {k: v for k, v in self._prev_io.items() if k in live_pids}

            return procs
        except (OSError, ValueError) as exc:
            raise ProcessSnapshotError(
                "Failed to read process snapshot from /proc"
            ) from exc

    # ------------------------------------------------------------------
    # System stats
    # ------------------------------------------------------------------

    def get_system_stats(self) -> SystemStats:
        """Return system-wide CPU, memory, uptime, and load average."""
        try:
            # --- CPU from /proc/stat ---
            stat_text = _read_file(PROC / "stat")
            cpu_total = 0.0
            cpu_per_core: list[float] = []

            if stat_text:
                lines = stat_text.splitlines()
                new_total: tuple[int, ...] = ()
                new_cores: list[tuple[int, ...]] = []

                for line in lines:
                    if line.startswith("cpu "):
                        new_total = _parse_proc_stat_line(line)
                    elif line.startswith("cpu"):
                        new_cores.append(_parse_proc_stat_line(line))

                cpu_total = self._calc_cpu_percent(
                    self._prev_total_jiffies, new_total
                )
                for i, core in enumerate(new_cores):
                    prev = (
                        self._prev_cpu_jiffies[i]
                        if i < len(self._prev_cpu_jiffies)
                        else ()
                    )
                    cpu_per_core.append(self._calc_cpu_percent(prev, core))

                self._prev_total_jiffies = new_total
                self._prev_cpu_jiffies = new_cores

            # --- Memory from /proc/meminfo ---
            mem_total, mem_available, mem_cached = 0, 0, 0
            meminfo = _read_file(PROC / "meminfo")
            if meminfo:
                for line in meminfo.splitlines():
                    if line.startswith("MemTotal:"):
                        mem_total = int(line.split()[1])
                    elif line.startswith("MemAvailable:"):
                        mem_available = int(line.split()[1])
                    elif line.startswith("Cached:"):
                        mem_cached = int(line.split()[1])
            mem_used = mem_total - mem_available

            # --- Uptime from /proc/uptime ---
            uptime = 0.0
            uptime_text = _read_file(PROC / "uptime")
            if uptime_text:
                uptime = float(uptime_text.split()[0])

            # --- Load average ---
            load_avg = os.getloadavg()

            # --- Process count ---
            proc_count = sum(1 for n in os.listdir(PROC) if n.isdigit())

            return SystemStats(
                cpu_percent_total=cpu_total,
                cpu_percent_per_core=cpu_per_core,
                mem_total_kb=mem_total,
                mem_used_kb=mem_used,
                mem_available_kb=mem_available,
                mem_cached_kb=mem_cached,
                uptime_seconds=uptime,
                load_avg=(load_avg[0], load_avg[1], load_avg[2]),
                process_count=proc_count,
            )
        except (OSError, ValueError) as exc:
            raise SystemStatsError(
                "Failed to read system statistics from /proc"
            ) from exc

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    @staticmethod
    def send_signal(pid: int, sig: int) -> bool:
        """Send a signal to a process. Returns True on success."""
        try:
            os.kill(pid, sig)
            return True
        except (ProcessLookupError, PermissionError, OSError):
            return False

    # ------------------------------------------------------------------
    # Process details
    # ------------------------------------------------------------------

    @staticmethod
    def get_process_details(pid: int) -> dict | None:
        """Read extended details for a single process."""
        pid_dir = PROC / str(pid)
        if not pid_dir.exists():
            return None

        details: dict = {"pid": pid}

        # cmdline
        cmdline_text = _read_file(pid_dir / "cmdline")
        details["cmdline"] = (
            cmdline_text.replace("\x00", " ").strip() if cmdline_text else ""
        )

        # status fields
        status_text = _read_file(pid_dir / "status")
        if status_text:
            for line in status_text.splitlines():
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip()
                if key in (
                    "Threads", "VmSize", "VmRSS", "VmSwap",
                    "voluntary_ctxt_switches", "nonvoluntary_ctxt_switches",
                ):
                    details[key] = value

        # fd count
        fd_dir = pid_dir / "fd"
        try:
            details["open_fds"] = len(list(fd_dir.iterdir()))
        except (OSError, PermissionError):
            details["open_fds"] = "N/A"

        # cwd
        try:
            details["cwd"] = str((pid_dir / "cwd").resolve())
        except (OSError, PermissionError):
            details["cwd"] = "N/A"

        # exe
        try:
            details["exe"] = str((pid_dir / "exe").resolve())
        except (OSError, PermissionError):
            details["exe"] = "N/A"

        return details

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get_mem_total_kb() -> int:
        """Read MemTotal from /proc/meminfo."""
        meminfo = _read_file(PROC / "meminfo")
        if meminfo:
            for line in meminfo.splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1])
        return 0

    @staticmethod
    def _calc_cpu_percent(
        prev: tuple[int, ...], curr: tuple[int, ...]
    ) -> float:
        """Calculate CPU usage percent from two jiffies snapshots."""
        if not prev or not curr or len(prev) < 4 or len(curr) < 4:
            return 0.0

        prev_idle = prev[3] + (prev[4] if len(prev) > 4 else 0)  # idle + iowait
        curr_idle = curr[3] + (curr[4] if len(curr) > 4 else 0)

        prev_total = sum(prev)
        curr_total = sum(curr)

        total_delta = curr_total - prev_total
        idle_delta = curr_idle - prev_idle

        if total_delta <= 0:
            return 0.0

        return round(((total_delta - idle_delta) / total_delta) * 100, 1)

    @staticmethod
    def format_uptime(seconds: float) -> str:
        """Format uptime seconds into a human-readable string."""
        days = int(seconds // 86400)
        hours = int((seconds % 86400) // 3600)
        minutes = int((seconds % 3600) // 60)
        if days > 0:
            return f"{days}d {hours}h {minutes}m"
        if hours > 0:
            return f"{hours}h {minutes}m"
        return f"{minutes}m"
