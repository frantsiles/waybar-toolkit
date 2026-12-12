"""File helpers shared by the config writers."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path


def atomic_write(path: Path, data: bytes, new_mode: int = 0o644) -> None:
    """Atomically replace ``path`` with ``data``.

    Symlinks (e.g. stow-managed dotfiles) are followed so the link itself
    survives and the real file is updated. The original file mode is kept;
    new files get ``new_mode``.
    """
    target = Path(os.path.realpath(path))
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        mode = new_mode
    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
