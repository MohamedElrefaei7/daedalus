"""Settings that Daedalus itself wrote for a plan Mohamed approved (commit 26a), before they're in his project.

A command's settings (daedalus.toml) and its packages (uv.lock, package-lock.json) are read from his checkout, never from an agent's copy:
an agent could widen what it may run. But a plan he approved can bring a package, and its own work needs that before it's added. So what
Daedalus writes for such a plan is kept here too, in the state folder, where no agent can write. ★ A copy's own file counts only when it's
byte for byte one of these; with one byte changed it's the checkout's again.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from typing import Iterable

from daedalus.core import queue

NAMES = ("daedalus.toml", "pyproject.toml", "uv.lock", "package.json", "package-lock.json")


def folder(project: str) -> Path:
    return queue.STATE_ROOT / "settings" / project


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if not path.is_symlink() else None
    except OSError:
        return None


def keep(project: str, source: Path, files: Iterable[str]) -> Path:
    """Keep these files of ``source`` (relative paths) as approved, together, since a lock belongs to its own project file."""
    have = {f: body for f in sorted(files) if (body := _read(source / f)) is not None}
    if not all(os.path.basename(f) in NAMES for f in have):
        raise ValueError(f"only settings can be kept as approved, not {sorted(have)}")
    name = hashlib.sha256(b"".join(f.encode() + b"\0" + hashlib.sha256(b).digest() for f, b in have.items())).hexdigest()[:16]
    at = folder(project) / name
    if not at.is_dir():
        tmp = at.with_name(f".{name}.{os.getpid()}")
        shutil.rmtree(tmp, ignore_errors=True)
        for f, body in have.items():
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            (tmp / f).write_bytes(body)
        try:
            os.replace(tmp, at)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)
    return at


def place(project: str, repo: Path, copy: Path | None, name: str) -> Path:
    """The folder whose ``name`` counts for a command in ``copy``: the kept one that ``copy`` has exactly, else his checkout."""
    if copy is None or os.path.realpath(copy) == os.path.realpath(repo):
        return repo
    mine = _read(copy / name)
    if mine is None or mine == _read(repo / name):
        return repo
    try:
        kept = sorted(p for p in folder(project).iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return repo
    return next((p for p in kept if _read(p / name) == mine), repo)


def is_kept(project: str, name: str, body: bytes | None) -> bool:
    """★ Whether this is, to the byte, something Daedalus wrote for a plan he approved, or a package he said yes to."""
    try:
        return body is not None and any(_read(p / name) == body for p in folder(project).iterdir() if not p.name.startswith("."))
    except OSError:
        return False


__all__ = ["NAMES", "is_kept", "keep", "place"]
