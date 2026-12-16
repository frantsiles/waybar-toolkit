"""Wallpapers through hyprpaper (0.8+) or awww.

:func:`current_engine` picks the one in use, so the page never starts
hyprpaper on top of a running awww (or the other way round).

**awww**: applies with ``awww img``. Its daemon remembers the image of each
output and restores it when it starts, so there is nothing to save.

**hyprpaper**: applies live with ``hyprctl hyprpaper wallpaper "MONITOR,PATH,FIT"`` (an
empty monitor means all of them) and makes it permanent by rewriting the
``wallpaper { … }`` blocks of ``hyprpaper.conf``. Other settings in that
file (``splash``, ``ipc``…) are kept, and the file is backed up first.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from waybar_toolkit.i18n import _
from waybar_toolkit.monitors.persist import hypr_config_dir
from waybar_toolkit.utils.files import atomic_write

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".jxl", ".bmp"}
FIT_MODES = ("cover", "contain", "tile", "fill")
ALL_MONITORS = ""  # both engines: empty monitor = every monitor

HYPRPAPER, AWWW = "hyprpaper", "awww"
AWWW_DAEMON = "awww-daemon"
# Our fit modes -> ``awww img --resize``; awww cannot tile
AWWW_RESIZE = {"cover": "crop", "contain": "fit", "fill": "stretch"}

PREFS_FILE = Path.home() / ".config" / "waybar-toolkit" / "wallpapers.json"
DEFAULT_FOLDER = Path.home() / "Pictures" / "Wallpapers"


class WallpaperError(RuntimeError):
    pass


# ----------------------------------------------------------------------
# Images
# ----------------------------------------------------------------------


def list_images(folder: Path) -> list[Path]:
    try:
        files = [
            p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS and not p.name.startswith(".")
        ]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.name.casefold())


def validate_path(path: Path, engine: str = HYPRPAPER) -> str | None:
    """Error message, or None if ``engine`` can be given this path."""
    if engine == HYPRPAPER and ("," in str(path) or "\n" in str(path)):
        return _("hyprpaper cannot use paths that contain commas.")
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        return _("Unsupported image type {extension}.").format(
            extension=path.suffix or _("(none)")
        )
    if not path.is_file():
        return _("{path} does not exist.").format(path=path)
    return None


# ----------------------------------------------------------------------
# Live (IPC)
# ----------------------------------------------------------------------


def _hyprctl(*args: str) -> str:
    try:
        proc = subprocess.run(["hyprctl", *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise WallpaperError(f"hyprctl failed: {exc}") from exc
    out = (proc.stdout or "").strip()
    if proc.returncode != 0 or out.lower().startswith(("error", "invalid")):
        raise WallpaperError(out or proc.stderr.strip() or f"exit {proc.returncode}")
    return out


def parse_listactive(text: str) -> dict[str, str]:
    """``hyprctl hyprpaper listactive`` → {monitor: path}."""
    active = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        monitor, _sep, path = line.partition(":")
        monitor, path = monitor.strip(), path.strip()
        if monitor and path.startswith(("/", "~")):
            active[monitor] = path
    return active


def active_wallpapers(engine: str = HYPRPAPER) -> dict[str, str]:
    try:
        if engine == AWWW:
            return parse_awww_query(_awww("query"))
        return parse_listactive(_hyprctl("hyprpaper", "listactive"))
    except WallpaperError:
        return {}


def monitor_names() -> list[str]:
    try:
        return [m["name"] for m in json.loads(_hyprctl("monitors", "-j"))]
    except (WallpaperError, ValueError, KeyError, TypeError):
        return []


def hyprpaper_installed() -> bool:
    return shutil.which("hyprpaper") is not None


def _running(process: str) -> bool:
    try:
        return subprocess.run(["pgrep", "-x", process], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def hyprpaper_running() -> bool:
    return _running("hyprpaper")


# ----------------------------------------------------------------------
# awww
# ----------------------------------------------------------------------

# ": eDP-1: 1920x1080, scale: 1, currently displaying: image: /path/x.png"
_AWWW_QUERY_RE = re.compile(
    r"^[^:]*:\s*(?P<monitor>[^:]+):.*?currently displaying: image: (?P<path>.+)$"
)


def parse_awww_query(text: str) -> dict[str, str]:
    """``awww query`` → {monitor: path}; outputs showing a plain colour are skipped."""
    active = {}
    for line in text.splitlines():
        m = _AWWW_QUERY_RE.match(line.strip())
        if m:
            active[m["monitor"].strip()] = m["path"].strip()
    return active


def _awww(*args: str) -> str:
    try:
        proc = subprocess.run(["awww", *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise WallpaperError(f"awww failed: {exc}") from exc
    if proc.returncode != 0:
        raise WallpaperError(proc.stderr.strip() or f"exit {proc.returncode}")
    return proc.stdout


def awww_installed() -> bool:
    return shutil.which(AWWW_DAEMON) is not None


def awww_set_up() -> bool:
    """awww is installed and has shown a wallpaper before (it has a cache)."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return awww_installed() and (cache / "awww").is_dir()


def awww_args(path: Path, monitor: str = ALL_MONITORS, fit: str = "cover") -> list[str]:
    """Arguments for ``awww``. The transition is left to its AWWW_* variables."""
    if fit not in AWWW_RESIZE:
        raise ValueError(f"awww has no fit mode {fit!r}")
    if "," in monitor:
        raise ValueError("invalid monitor name")
    error = validate_path(path, AWWW)
    if error:
        raise WallpaperError(error)
    outputs = ["--outputs", monitor] if monitor else []
    return ["img", "--resize", AWWW_RESIZE[fit], *outputs, "--", str(path)]


def _start_awww(timeout: float = 5.0) -> None:
    if not awww_installed():
        raise WallpaperError(_("awww is not installed"))
    subprocess.Popen(
        [AWWW_DAEMON], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            _awww("query")
            return
        except WallpaperError:
            time.sleep(0.1)
    raise WallpaperError(_("awww-daemon did not start"))


# ----------------------------------------------------------------------
# Engine
# ----------------------------------------------------------------------


def choose_engine(
    *, awww_running: bool, hyprpaper_running: bool, awww_set_up: bool,
    awww_installed: bool, hyprpaper_installed: bool,
) -> str:
    """What is running wins; otherwise what the user last set up."""
    if awww_running:
        return AWWW
    if hyprpaper_running:
        return HYPRPAPER
    if awww_set_up or (awww_installed and not hyprpaper_installed):
        return AWWW
    return HYPRPAPER


def current_engine() -> str:
    return choose_engine(
        awww_running=_running(AWWW_DAEMON),
        hyprpaper_running=hyprpaper_running(),
        awww_set_up=awww_set_up(),
        awww_installed=awww_installed(),
        hyprpaper_installed=hyprpaper_installed(),
    )


def fit_modes(engine: str) -> tuple[str, ...]:
    return tuple(AWWW_RESIZE) if engine == AWWW else FIT_MODES


def wallpaper_request(path: Path, monitor: str = ALL_MONITORS, fit: str = "cover") -> str:
    if fit not in FIT_MODES:
        raise ValueError(f"unknown fit mode {fit!r}")
    if "," in monitor:
        raise ValueError("invalid monitor name")
    error = validate_path(path)
    if error:
        raise WallpaperError(error)
    return f"{monitor},{path},{fit}"


def set_wallpaper(
    path: Path, monitor: str = ALL_MONITORS, fit: str = "cover", engine: str = HYPRPAPER
) -> None:
    if engine == AWWW:
        args = awww_args(path, monitor, fit)
        if not _running(AWWW_DAEMON):
            _start_awww()
        _awww(*args)
        return
    if not hyprpaper_running():
        if not hyprpaper_installed():
            raise WallpaperError(_("hyprpaper is not installed"))
        subprocess.Popen(
            ["hyprpaper"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        raise WallpaperError(_("hyprpaper was not running; it was started — try again"))
    _hyprctl("hyprpaper", "wallpaper", wallpaper_request(path, monitor, fit))


# ----------------------------------------------------------------------
# hyprpaper.conf
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Assignment:
    path: str
    fit: str = "cover"


_BLOCK_RE = re.compile(r"^[ \t]*wallpaper[ \t]*\{.*?^[ \t]*\}[ \t]*\n?", re.S | re.M)
_KV_RE = re.compile(r"^\s*(\w+)\s*=\s*(.*?)\s*$")


def parse_conf(text: str) -> dict[str, Assignment]:
    """``wallpaper { monitor = …; path = …; fit_mode = … }`` blocks."""
    result: dict[str, Assignment] = {}
    for block in _BLOCK_RE.finditer(text):
        values = {}
        for line in block.group(0).splitlines()[1:-1]:
            m = _KV_RE.match(line)
            if m:
                values[m.group(1)] = m.group(2)
        if values.get("path"):
            result[values.get("monitor", "")] = Assignment(
                values["path"], values.get("fit_mode", "cover")
            )
    return result


def _home_short(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


def render_conf(original: str, assignments: Mapping[str, Assignment]) -> str:
    """``original`` without its wallpaper blocks, plus one block per entry.

    The all-monitors entry (``""``) goes first so per-monitor ones override it.
    """
    rest = _BLOCK_RE.sub("", original).rstrip()
    blocks = []
    for monitor in sorted(assignments, key=lambda m: (m != ALL_MONITORS, m)):
        a = assignments[monitor]
        blocks.append(
            "wallpaper {\n"
            f"    monitor ={(' ' + monitor) if monitor else ''}\n"
            f"    path = {_home_short(a.path)}\n"
            f"    fit_mode = {a.fit}\n"
            "}"
        )
    parts = [p for p in (rest, "\n\n".join(blocks)) if p]
    return "\n\n".join(parts) + "\n"


def conf_path(config_dir: Path | None = None) -> Path:
    return (config_dir or hypr_config_dir()) / "hyprpaper.conf"


def save_conf(
    assignments: Mapping[str, Assignment], config_dir: Path | None = None
) -> Path | None:
    """Write ``hyprpaper.conf``; returns the backup path (None if new file)."""
    path = conf_path(config_dir)
    backup = None
    original = ""
    if path.exists():
        original = path.read_text(encoding="utf-8")
        real = path.resolve()
        backup = real.with_name(f"{real.name}.bak-{datetime.now().strftime('%Y%m%d_%H%M%S')}")
        shutil.copy2(real, backup)
    atomic_write(path, render_conf(original, assignments).encode("utf-8"))
    return backup


def assignments_for(
    choice: Path, monitor: str, fit: str, current: Mapping[str, Assignment]
) -> dict[str, Assignment]:
    """New conf entries after choosing ``choice`` for ``monitor``.

    Choosing for all monitors replaces every entry; choosing for one keeps
    the others, including an all-monitors entry as the fallback.
    """
    new = Assignment(str(choice), fit)
    if monitor == ALL_MONITORS:
        return {ALL_MONITORS: new}
    result = dict(current)
    result[monitor] = new
    return result


# ----------------------------------------------------------------------
# Preferences
# ----------------------------------------------------------------------


def load_folder(prefs: Path = PREFS_FILE) -> Path:
    try:
        folder = Path(json.loads(prefs.read_text(encoding="utf-8"))["folder"]).expanduser()
        if folder.is_dir():
            return folder
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return DEFAULT_FOLDER if DEFAULT_FOLDER.is_dir() else Path.home() / "Pictures"


def save_folder(folder: Path, prefs: Path = PREFS_FILE) -> None:
    prefs.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(prefs, json.dumps({"folder": str(folder)}, indent=2).encode("utf-8"))
