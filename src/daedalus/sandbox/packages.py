"""A web project's packages (commit 26a): installed by Daedalus from package-lock.json, outside the agents' sandbox, once for every copy.

    ~/.cache/daedalus/packages/<project>-<sha12 of package.json, its lock and what may run a script>/node_modules

★ **No package's own program runs while it's installed** (``npm ci --ignore-scripts``). One that has such a script runs it only after
Mohamed says yes to that version of it, and then without a network, and able to write only in this folder.
★ Every package comes from an https address and is checked against the lock's own fingerprint; a lock with anything else is refused.
★ Read only for the agents, like the Python environment. Each copy gets a ``node_modules`` of links to it, which git doesn't see and no
agent can write. The names tools write their caches under lead to a folder of that copy's own, emptied before each command, so a command
can't leave something for the next one.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import approved, marks, profile
from .errors import NodeMissing, PackagesError
from .exec import Executor, Limits
from .venv import READY, SYNC_TIMEOUT_S, venv_root

LOCK = "package-lock.json"
CACHES = (".cache", ".vite", ".vite-temp")  # what tools write inside node_modules
MARKER = ".daedalus"
NODE_PLACES = ("/opt/homebrew/bin", "/usr/local/bin")
SCRIPT_TIMEOUT_S = 300


@dataclass(frozen=True)
class Installed:
    folder: str  # where in the project its package.json is; "" is the top
    modules: Path


def root() -> Path:
    return venv_root().parent / "packages"


def find(name: str) -> Path | None:
    """The installed Node, or its npm. ★ Daedalus's own PATH, and Node's usual places: never a copy's folder, never the project's."""
    found = shutil.which(name) or next((f"{p}/{name}" for p in NODE_PLACES if os.access(f"{p}/{name}", os.X_OK)), None)
    return Path(found) if found else None


def node(name: str = "node") -> Path:
    path = find(name)
    if path is None:
        raise NodeMissing("Node isn't installed on this computer, and the page's tests and tools need it. Install it from nodejs.org, then "
                          "start Daedalus again.")
    return path


def folders(project: str, repo: Path, copy: Path | None) -> list[tuple[str, Path]]:
    """(the folder in the project, where its approved package.json and lock are). At the top, or one folder down."""
    found: dict[str, Path] = {}
    for base in dict.fromkeys(p for p in (copy, repo) if p is not None):
        for lock in (base / LOCK, *sorted(base.glob(f"*/{LOCK}"))):
            rel = lock.parent.relative_to(base).as_posix().removeprefix(".")
            if rel.startswith((".", "node_modules", "vault")) or rel in found:
                continue
            at = approved.place(project, repo, copy, f"{rel}/{LOCK}" if rel else LOCK) / rel
            if (at / LOCK).is_file() and (at / "package.json").is_file():
                found[rel] = at
    return sorted(found.items())


# What may run a script -------------------------------------------------------------------------------------------------------------------

def _lock(source: Path) -> dict[str, dict]:
    try:
        found = json.loads((source / LOCK).read_text("utf-8")).get("packages")
    except (OSError, ValueError, AttributeError) as e:
        raise PackagesError(f"{LOCK} can't be read: {e}") from None
    if not isinstance(found, dict):
        raise PackagesError(f"{LOCK} is from an npm that's too old; make it again with npm 7 or newer")
    return {k: v for k, v in found.items() if k and isinstance(v, dict)}


def _name(path: str) -> str:
    return path.rsplit("node_modules/", 1)[-1]


def check(source: Path) -> None:
    """★ Everything in the lock comes over https, with a fingerprint. Raises PackagesError naming what doesn't."""
    for path, p in _lock(source).items():
        if p.get("inBundle"):
            continue  # part of another package, and of its fingerprint
        if p.get("link") or not re.match(r"https://", str(p.get("resolved") or "")) or not p.get("integrity"):
            raise PackagesError(f"the package {_name(path)} doesn't come from the package site with a fingerprint, so it isn't installed")


def scripts(source: Path) -> list[str]:
    """The packages that want to run a program of their own while they're installed, each as ``name@version``. ★ Not one the lock calls
    optional: npm itself goes on without those, so nothing needs its program."""
    return sorted({f"{_name(k)}@{p.get('version')}" for k, p in _lock(source).items() if p.get("hasInstallScript") and not p.get("optional")})


def _answers(project: str) -> Path:
    return approved.folder(project) / "scripts.json"


def answers(project: str) -> dict[str, bool]:
    try:
        found = json.loads(_answers(project).read_text("utf-8"))
        return {k: v for k, v in found.items() if isinstance(v, bool)}
    except (OSError, ValueError, AttributeError):
        return {}


def answer(project: str, package: str, yes: bool) -> None:
    """★ Mohamed's own word on one package's script, for that version only."""
    path = _answers(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({**answers(project), package: yes}, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


def unanswered(project: str, repo: Path, copy: Path | None = None) -> list[str]:
    said = answers(project)
    return sorted({s for _, at in folders(project, repo, copy) for s in scripts(at) if s not in said})


def _allowed(project: str, source: Path) -> list[str]:
    said = answers(project)
    return [s for s in scripts(source) if said.get(s) is True]


# Installing ------------------------------------------------------------------------------------------------------------------------------

def path_of(project: str, source: Path) -> Path:
    parts = [(source / "package.json").read_bytes(), (source / LOCK).read_bytes(), json.dumps(_allowed(project, source)).encode()]
    return root() / f"{project}-{hashlib.sha256(b''.join(hashlib.sha256(p).digest() for p in parts)).hexdigest()[:12]}"


def ensure(project: str, source: Path, executor: Executor) -> Path:
    """The installed packages of one package.json and its lock: its ``node_modules``."""
    npm = node("npm")
    path = path_of(project, source)
    if (path / READY).is_file():
        return path / "node_modules"
    check(source)
    root().mkdir(parents=True, exist_ok=True)
    with open(root() / f".{project}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (path / READY).is_file():
            return path / "node_modules"
        if os.path.lexists(path):
            shutil.rmtree(path)
        path.mkdir()
        try:
            for name in ("package.json", LOCK):
                shutil.copyfile(source / name, path / name)
            env = {**os.environ, "npm_config_ignore_scripts": "true", "npm_config_update_notifier": "false"}
            done = executor([str(npm), "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=path, env=env, timeout_s=SYNC_TIMEOUT_S, limits=None)
            if done.exit_code != 0 or done.timed_out:
                raise PackagesError(f"installing the page's packages {'timed out' if done.timed_out else f'failed ({done.exit_code})'}:\n{done.stderr_tail[-4000:]}")
            (path / "node_modules").mkdir(exist_ok=True)
            for package in _allowed(project, source):
                _run_script(path, package, npm, executor)
        except BaseException:
            shutil.rmtree(path, ignore_errors=True)
            raise
        (path / READY).write_text(path.name + "\n")
    return path / "node_modules"


def _run_script(path: Path, package: str, npm: Path, executor: Executor) -> None:
    """★ One package's own program, because he said yes: no network, no home folder, and it writes only here."""
    mark = marks.new()
    try:
        inputs = profile.ProfileInputs(str(profile.home()), str(path), str(path), str(path), (), False, mark, reads=node_reads())
        prof = path / ".profile.sb"
        prof.write_text(profile.render(inputs))
        env = {"PATH": f"{node().parent}:/usr/bin:/bin", "HOME": str(path), "TMPDIR": str(path), "LANG": "en_US.UTF-8", "npm_config_cache": str(path / ".npm")}
        done = executor(profile.sandbox_argv(prof, inputs, npm, ["rebuild", package.rsplit("@", 1)[0], "--ignore-scripts=false"]), cwd=path, env=env,
                        timeout_s=SCRIPT_TIMEOUT_S, limits=Limits(SCRIPT_TIMEOUT_S))
        if done.exit_code != 0 or done.timed_out:
            raise PackagesError(f"{package}'s own setup program didn't work without a network:\n{done.stderr_tail[-2000:]}")
    finally:
        marks.kill(mark)
        marks.done(mark)
        (path / ".profile.sb").unlink(missing_ok=True)


def node_reads() -> tuple[str, ...]:
    """Node's own folder, when it's under the home folder (a version manager keeps it there)."""
    out = []
    for path in filter(None, (find("node"), find("npm"))):
        real = Path(os.path.realpath(path))
        home = profile.home()
        if home in real.parents:
            out.append(str(real.parent.parent if real.parent.name == "bin" and real.name == "node" else real.parent.parent))
    return tuple(dict.fromkeys(out))


# In each copy ------------------------------------------------------------------------------------------------------------------------------

def _hide(copy: Path) -> None:
    """git never sees the links: they're named in the repository's own local list, which is never sent anywhere."""
    got = subprocess.run(["git", "-C", str(copy), "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"], capture_output=True, text=True)
    if got.returncode != 0:
        return
    path = Path(got.stdout.strip())
    lines = path.read_text("utf-8").splitlines() if path.is_file() else []
    if "node_modules" not in lines:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join([*lines, "node_modules"]) + "\n")


def cache_of(copy: Path) -> Path:
    return root().parent / "nodecache" / hashlib.sha256(os.path.realpath(copy).encode()).hexdigest()[:16]


def link(copy: Path, installed: list[Installed]) -> Path:
    """Give ``copy`` its links, and an empty folder for the caches, which is returned."""
    cache = cache_of(copy)
    shutil.rmtree(cache, ignore_errors=True)
    for one in installed:
        at, theirs = copy / one.folder / "node_modules", str(one.modules)
        caches = cache / (one.folder or "top")
        for name in CACHES:
            (caches / name).mkdir(parents=True, exist_ok=True)
        try:
            if (at / MARKER).read_text("utf-8") == theirs:
                continue
        except OSError:
            pass
        _hide(copy)
        if (at / MARKER).is_file() or at.is_symlink():
            shutil.rmtree(at) if not at.is_symlink() else at.unlink()
        elif at.is_dir() and any(at.iterdir()) or at.is_file():  # ★ he may have installed them himself, in a copy of his
            raise PackagesError(f"{at} is there already and Daedalus didn't make it. Move it away, and it makes its own")
        elif at.is_dir():
            at.rmdir()
        at.mkdir(parents=True)
        for entry in sorted(os.listdir(one.modules)):
            if entry not in CACHES:
                os.symlink(one.modules / entry, at / entry)
        for name in CACHES:
            os.symlink(caches / name, at / name)
        (at / MARKER).write_text(theirs)
    cache.mkdir(parents=True, exist_ok=True)
    return cache


def program(installed: list[Installed], name: str) -> Path | None:
    """A package's own program."""
    return next((p for one in installed if os.access(p := one.modules / ".bin" / name, os.X_OK)), None)


def forget(copy: Path) -> None:
    shutil.rmtree(cache_of(copy), ignore_errors=True)
