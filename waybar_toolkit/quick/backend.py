"""Quick controls: audio devices, power profile and night light.

No GTK here. Audio goes through ``pactl`` (works with PipeWire through
pipewire-pulse and with PulseAudio), using device *names* rather than
numeric ids, which differ between ``wpctl`` and ``pactl``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

from waybar_toolkit.i18n import N_, _
from waybar_toolkit.utils.privileged import RunResult, run_user

# ----------------------------------------------------------------------
# Audio
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class AudioDevice:
    name: str  # pactl name, e.g. alsa_output.pci-0000_00_1f.3.analog-stereo
    description: str
    volume: int  # percent, average of channels
    muted: bool
    is_default: bool

    @property
    def label(self) -> str:
        return self.description or self.name


def _volume_percent(volume: dict) -> int:
    values = []
    for channel in (volume or {}).values():
        text = str(channel.get("value_percent", "")).rstrip("%")
        try:
            values.append(int(float(text)))
        except ValueError:
            continue
    return round(sum(values) / len(values)) if values else 0


def parse_devices(data: Sequence[dict], default: str, inputs: bool = False) -> list[AudioDevice]:
    """Parse ``pactl -f json list sinks|sources``; monitors are skipped."""
    devices = []
    for dev in data:
        name = dev.get("name", "")
        if inputs and (dev.get("monitor_of_sink") or dev.get("monitor_source") == name
                       or name.endswith(".monitor")):
            continue
        if inputs and (dev.get("properties") or {}).get("device.class") == "monitor":
            continue
        devices.append(
            AudioDevice(
                name=name,
                description=dev.get("description", ""),
                volume=_volume_percent(dev.get("volume", {})),
                muted=bool(dev.get("mute")),
                is_default=name == default,
            )
        )
    return devices


class AudioError(RuntimeError):
    pass


def _pactl(*args: str) -> str:
    try:
        proc = subprocess.run(
            ["pactl", *args], capture_output=True, text=True, timeout=5, check=True
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioError(
            _("{command} failed: {error}").format(command="pactl " + " ".join(args), error=exc)
        ) from exc
    return proc.stdout


def list_outputs() -> list[AudioDevice]:
    default = _pactl("get-default-sink").strip()
    return parse_devices(json.loads(_pactl("-f", "json", "list", "sinks")), default)


def list_inputs() -> list[AudioDevice]:
    default = _pactl("get-default-source").strip()
    return parse_devices(
        json.loads(_pactl("-f", "json", "list", "sources")), default, inputs=True
    )


def _kind(output: bool) -> str:
    return "sink" if output else "source"


def set_default(device: AudioDevice, output: bool) -> RunResult:
    """Make ``device`` the default and move playing/recording streams to it."""
    result = run_user(["pactl", f"set-default-{_kind(output)}", device.name], timeout=5)
    if not result.ok:
        return result
    kind = "sink-inputs" if output else "source-outputs"
    move = "move-sink-input" if output else "move-source-output"
    try:
        streams = json.loads(_pactl("-f", "json", "list", kind))
    except (AudioError, ValueError):
        return result
    for stream in streams:
        run_user(["pactl", move, str(stream.get("index")), device.name], timeout=5)
    return result


def volume_command(device: AudioDevice, percent: int, output: bool) -> list[str]:
    percent = max(0, min(150, int(percent)))
    return ["pactl", f"set-{_kind(output)}-volume", device.name, f"{percent}%"]


def mute_command(device: AudioDevice, muted: bool, output: bool) -> list[str]:
    return ["pactl", f"set-{_kind(output)}-mute", device.name, "1" if muted else "0"]


# ----------------------------------------------------------------------
# Power profiles (power-profiles-daemon)
# ----------------------------------------------------------------------

# Values are marked with N_(); translate with _() when shown
PROFILE_LABELS = {
    "power-saver": N_("Power saver"),
    "balanced": N_("Balanced"),
    "performance": N_("Performance"),
}


@dataclass(frozen=True)
class PowerProfiles:
    profiles: tuple[str, ...]
    active: str
    degraded: str = ""  # reason performance is degraded, if any


def parse_power_profiles(text: str) -> PowerProfiles:
    """Parse ``powerprofilesctl list``."""
    profiles: list[str] = []
    active = ""
    degraded = ""
    current = ""
    for line in text.splitlines():
        m = re.match(r"^(\*)?\s*([a-z-]+):\s*$", line)
        if m:
            current = m.group(2)
            profiles.append(current)
            if m.group(1):
                active = current
            continue
        d = re.match(r"^\s+Degraded:\s*(.+)$", line)
        if d and current == "performance" and d.group(1).strip() != "no":
            degraded = d.group(1).strip()
    # Show them from lowest to highest power
    order = list(PROFILE_LABELS)
    profiles.sort(key=lambda p: order.index(p) if p in order else len(order))
    return PowerProfiles(tuple(profiles), active, degraded)


def power_profiles() -> PowerProfiles | None:
    if shutil.which("powerprofilesctl") is None:
        return None
    try:
        out = subprocess.run(
            ["powerprofilesctl", "list"], capture_output=True, text=True, timeout=5, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_power_profiles(out)


def set_power_profile(profile: str) -> RunResult:
    if profile not in PROFILE_LABELS:
        return RunResult(False, _("Unknown profile {profile}").format(profile=repr(profile)))
    return run_user(["powerprofilesctl", "set", profile], timeout=10)


# ----------------------------------------------------------------------
# Night light (hyprsunset)
# ----------------------------------------------------------------------

NIGHT_MIN, NIGHT_MAX, NIGHT_DEFAULT = 2500, 6000, 4500


def clamp_temperature(kelvin: int) -> int:
    return max(NIGHT_MIN, min(NIGHT_MAX, int(round(kelvin / 100.0)) * 100))


def hyprsunset_installed() -> bool:
    return shutil.which("hyprsunset") is not None


def hyprsunset_running() -> bool:
    try:
        return subprocess.run(
            ["pgrep", "-x", "hyprsunset"], capture_output=True, timeout=5
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def night_light_on(kelvin: int) -> RunResult:
    kelvin = clamp_temperature(kelvin)
    if hyprsunset_running():
        # Change the temperature of the running instance through its IPC
        result = run_user(["hyprctl", "hyprsunset", "temperature", str(kelvin)], timeout=5)
        if result.ok and "error" not in result.message.lower():
            return RunResult(True, f"{kelvin} K")
        night_light_off()
    try:
        subprocess.Popen(
            ["hyprsunset", "-t", str(kelvin)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # keep running after the toolkit closes
        )
    except OSError as exc:
        return RunResult(False, str(exc))
    return RunResult(True, f"{kelvin} K")


def night_light_off() -> RunResult:
    return run_user(["pkill", "-x", "hyprsunset"], timeout=5) if hyprsunset_running() else RunResult(True, "")
