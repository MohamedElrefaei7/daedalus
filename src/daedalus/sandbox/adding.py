"""Writing what Mohamed approved a plan to bring: packages and checks (commit 26a).

★ Only Daedalus does this, outside the agents' sandbox, in a plan's own copy: it writes the lock, daedalus.toml and what the package files
depend on, as one commit of its own, and keeps them as approved (``approved``), so the plan's work can use them before it's in his project.
★ Nothing of a package runs here: npm is told ``--ignore-scripts`` and only makes the lock, and uv takes only packages that are ready
made (``--no-build``), since building one runs its own program.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import Any, Iterable

from daedalus.core import history, worktree
from daedalus.core.needs import NPM, PYTHON, Needs, Package
from daedalus.core.session import Session

from . import approved, packages
from .config import FILENAME, load_config
from .errors import PackagesError
from .exec import Executor

TIMEOUT_S = 300
OURS = ("package.json", "package-lock.json", "pyproject.toml", "uv.lock", "daedalus.toml", ".gitignore")  # what an approved plan brings; installing reads them
PYPROJECT = """[project]
name = "{name}"
version = "0.0.0"
requires-python = ">=3.11"
dependencies = []

[tool.uv]
no-build = true
"""


def _read(path: Path) -> str:
    try:
        return path.read_text("utf-8")
    except OSError:
        return ""


def _has(copy: Path, p: Package) -> bool:
    if p.source == NPM:
        try:
            data = json.loads(_read(copy / p.folder / "package.json") or "{}")
            return (copy / p.folder / packages.LOCK).is_file() and any(p.bare in (data.get(k) or {}) for k in ("dependencies", "devDependencies"))
        except (ValueError, AttributeError, TypeError):
            return False
    try:
        data = tomllib.loads(_read(copy / "pyproject.toml")) if (copy / "uv.lock").is_file() else {}
        project, uv = data.get("project", {}), data.get("tool", {}).get("uv", {})
        groups = [project.get("dependencies", []), uv.get("dev-dependencies", []), *data.get("dependency-groups", {}).values(), *project.get("optional-dependencies", {}).values()]
        return p.bare in {Package(d, "", PYTHON).bare for g in groups for d in g if isinstance(d, str)}
    except (ValueError, AttributeError, TypeError):
        return False


def missing(copy: Path, needs: Needs) -> Needs:
    """What of it isn't in this copy yet."""
    try:
        config = load_config(copy)
    except Exception:  # noqa: BLE001 - none, or a broken one, which writing it says
        config = None
    have = {c.name for c in config.more} if config else set()
    left = tuple(p for p in needs.packages if not _has(copy, p))
    allowed = config is not None and set(needs.programs) <= set(config.allow)
    return Needs(needs.packages if not allowed and not left else left, tuple(c for c in needs.checks if c.get("name") not in have))


def _ran(argv: list[str], cwd: Path, executor: Executor, env: dict[str, str], what: str) -> None:
    done = executor(argv, cwd=cwd, env=env, timeout_s=TIMEOUT_S, limits=None)
    if done.exit_code != 0 or done.timed_out:
        why = "it took too long" if done.timed_out else (done.stderr_tail.strip() or f"exit {done.exit_code}")[-1500:]
        raise PackagesError(f"{what} couldn't be added: {why}")


def _npm(copy: Path, folder: str, wanted: list[Package], executor: Executor) -> None:
    at = copy / folder
    npm = packages.node("npm")
    at.mkdir(exist_ok=True)
    if not (at / "package.json").is_file():
        (at / "package.json").write_text(json.dumps({"private": True}, indent=2) + "\n", "utf-8")
    env = {**os.environ, "npm_config_ignore_scripts": "true", "npm_config_update_notifier": "false"}
    with tempfile.TemporaryDirectory(prefix="daedalus-npm-") as tmp:  # ★ apart: an .npmrc an agent wrote could name another place to fetch from
        there = Path(tmp)
        for name in ("package.json", packages.LOCK):
            if (at / name).is_file():
                shutil.copyfile(at / name, there / name)
        for dev in (True, False):
            if names := [p.name for p in wanted if p.dev == dev]:
                _ran([str(npm), "install", "--package-lock-only", "--ignore-scripts", "--save-exact", "--no-audit", "--no-fund", *(["--save-dev"] if dev else []), "--", *names],
                     there, executor, env, ", ".join(names))
        packages.check(there)
        for name in ("package.json", packages.LOCK):
            shutil.copyfile(there / name, at / name)


def _python(copy: Path, name: str, wanted: list[Package], executor: Executor) -> None:
    if not (copy / "pyproject.toml").is_file():
        (copy / "pyproject.toml").write_text(PYPROJECT.format(name=re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "project"), "utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")}
    for dev in (True, False):
        if names := [p.name for p in wanted if p.dev == dev]:
            _ran(["uv", "add", "--no-sync", "--no-build", *(["--dev"] if dev else []), "--", *names], copy, executor, env, ", ".join(names))


def _uv(text: str) -> Any:
    """Where uv fetches from, and how: nothing an agent may have a say in."""
    try:
        return (tomllib.loads(text).get("tool") or {}).get("uv")
    except (ValueError, AttributeError):
        return "unreadable"


def _as_they_were(session: Session, copy: Path, files: Iterable[str]) -> None:
    """★ Raises if something other than Daedalus and Mohamed wrote these: what's built on them is kept as approved."""
    repo, base = session.active_repo, ""
    with contextlib.suppress(worktree.WorktreeError, subprocess.SubprocessError):
        base = worktree.merge_base(repo, worktree.checkout_head(repo), worktree.checkout_head(copy))
    for f in files:
        now = _read(copy / f)
        known = [_read(repo / f), _read(approved.place(session.active, repo, copy, f) / f), ((history._content(repo, base, f) if base else None) or b"").decode("utf-8", "replace")]
        same = (lambda a, b: _uv(a) == _uv(b)) if f == "pyproject.toml" else (lambda a, b: a == b)
        if now and not any(same(now, k) for k in known if k):
            raise PackagesError(f"{f} was changed by something other than Daedalus, so nothing is added to it")


def _toml(text: str, config, needs: Needs) -> str:
    """daedalus.toml with what's needed added, and every line that was there kept as it is."""
    allow = list(dict.fromkeys([*(config.allow if config else ()), *needs.programs]))
    line = f"allow = {json.dumps(allow)}"
    if not text.strip():
        text = f"[sandbox]\n{line}\ntimeout_s = 300\nallow_localhost = false\n"
    else:
        text, n = re.subn(r"(?m)^allow\s*=\s*\[[^\]]*\]", lambda _: line, text, count=1)
        if n != 1:
            raise PackagesError(f"{FILENAME} couldn't be read well enough to change it. Add {', '.join(needs.programs)} to allow yourself")
    if any(p.bare == "ruff" and p.source == PYTHON for p in needs.packages) and not (config and config.lint):
        text = text.replace(line, f"{line}\nlint = \"ruff check\"", 1)
    for c in needs.checks:
        rows = [f"{k} = {json.dumps(c[k], ensure_ascii=False)}" for k in ("name", "kind", "run", "covers") if c.get(k) is not None]
        text = text.rstrip("\n") + "\n\n[[check]]\n" + "\n".join(rows) + "\n"
    return text


def _ignore(copy: Path) -> None:
    path = copy / ".gitignore"
    text = _read(path)
    if not any(ln.strip().strip("/") == "node_modules" for ln in text.splitlines()):
        path.write_text(text + ("" if not text or text.endswith("\n") else "\n") + "node_modules/\n", "utf-8")


def brought(session: Session, rel: str, commit: str, main: str) -> bool:
    """★ Whether a changed file is only what Daedalus itself wrote for what he approved, so it isn't work outside the plan."""
    repo, name = session.active_repo, os.path.basename(rel)
    now = history._content(repo, commit, rel)
    if rel == ".gitignore":
        was = (history._content(repo, main, rel) or b"").decode("utf-8", "replace").splitlines()
        return now is not None and [ln for ln in now.decode("utf-8", "replace").splitlines() if ln not in was] == ["node_modules/"]
    return name in approved.NAMES and approved.is_kept(session.active, rel, now)


def add(session: Session, needs: Needs, executor: Executor) -> str | None:
    """★ Write what's needed into the session's copy, in one commit of Daedalus's own, or put every file back and raise. None: it was all there."""
    copy = session.worktree
    assert copy is not None
    needs = missing(copy, needs)
    if not needs:
        return None
    folders = sorted({p.folder for p in needs.packages if p.source == NPM})
    touched = [FILENAME, ".gitignore", "pyproject.toml", "uv.lock", *(f"{f}/{n}" if f else n for f in ("", *(f for f in folders if f)) for n in ("package.json", packages.LOCK))]
    if links := [f for f in touched if os.path.islink(copy / f)]:
        raise PackagesError(f"{', '.join(links)} is a link, so nothing was changed")
    _as_they_were(session, copy, [f for f in touched if os.path.basename(f) in (FILENAME, "pyproject.toml", "uv.lock", packages.LOCK)])
    before = {f: (copy / f).read_bytes() if (copy / f).is_file() else None for f in touched}
    made = [copy / f for f in folders if f and not (copy / f).exists()]
    try:
        for folder in folders:
            _npm(copy, folder, [p for p in needs.packages if p.source == NPM and p.folder == folder], executor)
        if folders:
            _ignore(copy)
        if python := [p for p in needs.packages if p.source == PYTHON and not _has(copy, p)]:
            _python(copy, session.active, python, executor)
        config = load_config(copy) if (copy / FILENAME).is_file() else None
        (copy / FILENAME).write_text(_toml(_read(copy / FILENAME), config, needs), "utf-8")
        load_config(copy)
        approved.keep(session.active, copy, [f for f in touched if os.path.basename(f) in approved.NAMES and (copy / f).is_file()])
        what = ", ".join(dict.fromkeys([*(p.name for p in needs.packages), *(str(c["name"]) for c in needs.checks)]))
        there = [f for f in touched if (copy / f).is_file() or before[f] is not None]
        worktree._git(copy, "add", "--", *there)
        worktree._git(copy, "commit", "-q", "-m", f"setup: {what[:200]}", "--", *there)  # ★ its own files alone: an agent's edits stay as they are
        return worktree.checkout_head(copy)
    except BaseException:
        for f, body in before.items():
            (copy / f).write_bytes(body) if body is not None else (copy / f).unlink(missing_ok=True)
        for folder in made:
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        raise


__all__ = ["OURS", "add", "brought", "missing"]
