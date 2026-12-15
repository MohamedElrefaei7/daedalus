"""The project venv: built from the frozen uv.lock, outside the worktree, keyed by the lock's hash.

    ~/.cache/daedalus/venvs/<project>-<sha12 of uv.lock>/

It's built with `UV_PROJECT_ENVIRONMENT=<that path> uv sync --frozen
--no-install-project`, run from your own checkout of the project repo:
  * outside the sandbox, because it needs the network to download wheels;
  * only when the lock's hash changes (a new path), so it's never rebuilt in place;
  * from the lockfile alone. A dependency change is a design decision in the
    `dependency` category, so the gate puts it in front of the human before it
    can reach uv.lock. The install is trusted only because the lock is approved
    and frozen.

`--no-install-project` keeps the project itself out of the venv: an editable
install would point at your checkout, and tests must import the worktree's code.
A venv counts as built only once `.daedalus-ready` exists, so a sync that died
halfway is removed and redone.

Old venvs are pruned (commit 16). Every use touches `.daedalus-ready`, and every
`ensure_venv` removes the project's other venvs that haven't been used for a day
(`PRUNE_AFTER_S`), plus any half-built one. Every terminal builds from the same
checkout's uv.lock, so an older venv is in use only by a run that started before
the lock changed, and no run lasts longer than an hour (`timeout_s` is at most 3600).
It all happens under the project's build lock, so a venv being built is never touched.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import shutil
import time
from pathlib import Path

from .errors import VenvError
from .exec import Executor

VENV_ROOT = Path("~/.cache/daedalus/venvs").expanduser()
READY = ".daedalus-ready"
SYNC_TIMEOUT_S = 900
PRUNE_AFTER_S = 24 * 3600  # an unused venv older than this is pruned; a sandboxed run lasts at most an hour


def venv_root() -> Path:
    return Path(os.path.realpath(VENV_ROOT))


def lock_hash(repo: str | os.PathLike[str]) -> str:
    lock = Path(repo) / "uv.lock"
    try:
        return hashlib.sha256(lock.read_bytes()).hexdigest()[:12]
    except FileNotFoundError:
        raise VenvError(f"{lock} doesn't exist; commit a uv.lock (`uv lock`) so the project venv can be built") \
            from None


def venv_path(project: str, repo: str | os.PathLike[str]) -> Path:
    return venv_root() / f"{project}-{lock_hash(repo)}"


def ensure_venv(project: str, repo: str | os.PathLike[str], executor: Executor) -> Path:
    """The project's venv for its current uv.lock, built first if it doesn't exist yet."""
    path = venv_path(project, repo)
    root = venv_root()
    root.mkdir(parents=True, exist_ok=True)
    with open(root / f".{project}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # another terminal may be building the same venv
        prune(project, keep=path)
        if (path / READY).is_file():
            os.utime(path / READY)  # last used now: prune keeps it
            return path
        if os.path.lexists(path):
            shutil.rmtree(path)  # a half-built venv from a sync that died
        env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")}
        env["UV_PROJECT_ENVIRONMENT"] = str(path)
        done = executor(["uv", "sync", "--frozen", "--no-install-project"], cwd=Path(repo), env=env,
                        timeout_s=SYNC_TIMEOUT_S, limits=None)
        if done.exit_code != 0 or done.timed_out:
            shutil.rmtree(path, ignore_errors=True)
            why = "timed out" if done.timed_out else f"exited {done.exit_code}"
            raise VenvError(f"building the {project} venv from uv.lock {why}:\n{done.stderr_tail[-4000:]}")
        (path / READY).write_text(lock_hash(repo) + "\n")
    return path


def prune(project: str, keep: Path, now: float | None = None) -> list[Path]:
    """Remove ``project``'s other venvs: half-built ones, and built ones unused for ``PRUNE_AFTER_S``. The caller
    holds the project's build lock. Returns what was removed. Another project's venvs are never touched, even one
    whose name starts with this one's (``scratch`` vs ``scratch2``)."""
    now = time.time() if now is None else now
    name = re.compile(re.escape(project) + r"-[0-9a-f]{12}")
    removed: list[Path] = []
    for entry in sorted(keep.parent.iterdir()) if keep.parent.is_dir() else ():
        if entry.name == keep.name or not name.fullmatch(entry.name) or entry.is_symlink() or not entry.is_dir():
            continue
        try:
            stale = now - (entry / READY).stat().st_mtime > PRUNE_AFTER_S
        except FileNotFoundError:
            stale = True  # half-built: nobody else is building it, since we hold the lock
        if stale:
            shutil.rmtree(entry, ignore_errors=True)
            removed.append(entry)
    return removed


def base_python_prefix(venv: Path) -> Path | None:
    """The real install folder of the Python the venv links to (pyvenv.cfg's `home` is its bin/)."""
    try:
        for line in (venv / "pyvenv.cfg").read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "home" and value.strip():
                return Path(os.path.realpath(value.strip())).parent
    except OSError:
        pass
    return None
