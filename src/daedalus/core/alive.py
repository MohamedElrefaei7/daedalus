"""Which daedalus processes are still running, so what a dead one left behind can be told from a live one's work.

Each process holds an OS lock on ``procs/<id>.lock`` in the state folder. The kernel releases it when the process
goes, crashes included, so a free lock (or no file) means that process is gone. Ledger reservations and sandboxed
runs carry their process's id.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import re
import secrets
import threading
from pathlib import Path

from . import queue

_lock = threading.Lock()
_mine: tuple[int, Path, str, int] | None = None  # (pid, folder, id, the locked file)


def _folder() -> Path:
    return queue.STATE_ROOT / "procs"


def me() -> str:
    """This process's id. Its lock is taken on first use and held until the process ends."""
    global _mine
    with _lock:
        folder = _folder()
        if _mine is None or _mine[:2] != (os.getpid(), folder):
            if _mine is not None:
                os.close(_mine[3])
            folder.mkdir(parents=True, exist_ok=True)
            name = secrets.token_hex(8)
            fd = os.open(folder / f"{name}.lock", os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _mine = (os.getpid(), folder, name, fd)
        return _mine[2]


def is_dead(process: str) -> bool:
    if not re.fullmatch(r"[0-9a-f]{16}", process):
        return True
    try:
        fd = os.open(_folder() / f"{process}.lock", os.O_RDWR)
    except FileNotFoundError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(fd)
    return True


def sweep() -> None:
    """Remove dead processes' lock files. At startup, after everything that asks ``is_dead``."""
    for path in _folder().glob("*.lock"):
        if is_dead(path.stem):
            with contextlib.suppress(OSError):
                path.unlink()
