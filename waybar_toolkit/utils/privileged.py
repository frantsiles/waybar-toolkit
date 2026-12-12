"""Run a small shell script as root through polkit (``pkexec``).

The script is passed as a fixed string and every variable part as a
positional argument (``$1``, ``$2``…), so values are never interpolated
into shell code. :func:`describe` gives a readable version of what will
run, to show the user before the password prompt.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

from waybar_toolkit.i18n import _


@dataclass(frozen=True)
class PrivilegedCommand:
    script: str
    args: tuple[str, ...] = ()

    def argv(self) -> list[str]:
        return ["pkexec", "/bin/sh", "-c", self.script, "sh", *self.args]


def describe(cmd: PrivilegedCommand) -> str:
    """The script with ``$1``… replaced by the quoted values, for display."""
    text = cmd.script.strip()
    # Replace higher numbers first so $1 does not eat the start of $10
    for i in range(len(cmd.args), 0, -1):
        value = shlex.quote(cmd.args[i - 1])
        text = text.replace(f'"${i}"', value).replace(f"${i}", value)
    return text


def pkexec_available() -> bool:
    return shutil.which("pkexec") is not None


@dataclass(frozen=True)
class RunResult:
    ok: bool
    message: str


def run_privileged(cmd: PrivilegedCommand, timeout: float = 120) -> RunResult:
    if not pkexec_available():
        return RunResult(False, _("pkexec is not installed (package polkit)"))
    try:
        proc = subprocess.run(
            cmd.argv(), capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return RunResult(False, str(exc))
    if proc.returncode == 0:
        return RunResult(True, proc.stdout.strip())
    if proc.returncode in (126, 127) and not proc.stderr.strip():
        return RunResult(False, _("Authentication was cancelled or denied"))
    return RunResult(False, (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}")


def run_user(argv: Sequence[str], timeout: float = 60) -> RunResult:
    """Run a normal (non-root) command; polkit may still prompt (systemctl, udisksctl)."""
    try:
        proc = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return RunResult(False, str(exc))
    if proc.returncode == 0:
        return RunResult(True, proc.stdout.strip())
    return RunResult(False, (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}")
