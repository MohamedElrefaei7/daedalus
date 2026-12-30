"""The whole test suite, once per version of the code (commit 22e).

Everything that needs the whole suite (a check that is plain ``pytest -q``, what passes before and after a task joins, the
last check of a plan, and the one before a merge) runs the same command here, so one run can answer them all.

★ A result is used again only for exactly the same key: every file in the copy (without ``vault/`` and ``.git``, which a
run can't read), ``uv.lock`` and ``daedalus.toml`` as they are in the checkout, the command, and the environment. One byte
of difference runs it again. ★ Only a run that passed is kept: a failed, stopped or timed-out one is never used again.
The results are only a saving, in the state folder, where no agent can write; losing them costs a run.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from daedalus.core import goals, queue
from daedalus.core.session import Session
from daedalus.sandbox import approved, packages, runner as sandbox_runner
from daedalus.sandbox import venv as venvs
from daedalus.sandbox.config import FILENAME
from daedalus.sandbox.errors import SandboxError
from daedalus.sandbox.runner import RunResult

NO_TESTS = 5  # the exit code that means there were none
KEEP = 200  # results kept; the oldest go
_guard, _running = threading.Lock(), {}  # a key -> its lock: two agents never run the same suite side by side


@dataclass(frozen=True)
class Full:
    result: RunResult  # without the list of passing tests
    passing: tuple[str, ...] | None  # None: its output can't be trusted to name them all
    same_as: str | None = None  # when the run it reuses ended (UTC), or None if it ran just now


def _folder() -> Path:
    return queue.STATE_ROOT / "suites"


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _files(wt: Path) -> bytes:
    """★ What's really on the disk: names, modes, links and every byte, whether or not git knows or ignores a file."""
    whole = hashlib.sha256()
    for folder, dirs, names in os.walk(wt):
        top = Path(folder) == wt
        dirs[:] = sorted(d for d in dirs if not (top and d.casefold() in ("vault", ".git")) and d != "node_modules")  # its lock is in the key
        links = [d for d in dirs if os.path.islink(os.path.join(folder, d))]
        for name in sorted([*names, *links]):
            path = Path(folder, name)
            if top and name.casefold() == ".git":
                continue
            st = path.lstat()
            body = os.readlink(path).encode() if path.is_symlink() else path.read_bytes() if path.is_file() else b""
            whole.update(json.dumps([str(path.relative_to(wt)), st.st_mode, len(body)]).encode())
            whole.update(hashlib.sha256(body).digest())
        whole.update(json.dumps([str(Path(folder).relative_to(wt)), dirs]).encode())
    return whole.digest()


def key(session: Session, wt: Path, argv: tuple[str, ...] | None = None) -> str:
    argv = argv or goals.SUITE_ARGV
    repo = session.active_repo
    at = lambda name: approved.place(session.active, repo, wt, name)  # noqa: E731 - his checkout's, or what an approved plan brought
    try:
        venv = venvs.venv_path(session.active, at("uv.lock"))
    except SandboxError:
        venv = Path("none")
    env = [str(venv), _read(venv / "pyvenv.cfg").decode("utf-8", "replace"), platform.platform(), platform.machine(),
           sandbox_runner.child_env(venv, Path("tmp"))]
    if argv[0] != "pytest":
        env.append([[f, packages.path_of(session.active, p).name] for f, p in packages.folders(session.active, repo, wt)])
        env.append(str(os.path.realpath(packages.find("node") or "")))
    parts = [_files(wt), _read(at("uv.lock") / "uv.lock"), _read(at(FILENAME) / FILENAME), json.dumps(argv).encode(),
             json.dumps(env, sort_keys=True).encode()]
    return hashlib.sha256(b"".join(hashlib.sha256(p).digest() for p in parts)).hexdigest()


def _kept(k: str) -> Full | None:
    try:
        d = json.loads((_folder() / f"{k}.json").read_text("utf-8"))
        return Full(RunResult(0, d["out"], d["err"], 0.0, False), None if d["passing"] is None else tuple(d["passing"]), d["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _keep(k: str, full: Full) -> None:
    folder, tmp = _folder(), f".{k}.{os.getpid()}.{threading.get_ident()}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / tmp).write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "out": full.result.stdout_tail,
                                              "err": full.result.stderr_tail, "passing": full.passing}), encoding="utf-8")
        os.replace(folder / tmp, folder / f"{k}.json")
        for old in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass  # it's only a saving


def run(session: Session, wt: Path, runner: Any, argv: tuple[str, ...] | None = None, *, again: bool = False) -> Full:
    """One check's whole suite in ``wt``. ``again``: run it whatever is kept. Raises what the runner raises; Stop keeps nothing."""
    argv = argv or goals.SUITE_ARGV
    k = key(session, wt, argv)
    with _guard:
        mine = _running.setdefault(k, threading.Lock())
    with mine:
        if not again and (found := _kept(k)) is not None:
            return found
        r = runner(session, list(argv), wt)
        passing = None if r.timed_out else goals.parse_passing(r.exit_code, r.stdout_tail)
        full = Full(RunResult(r.exit_code, goals.without_passed(r.stdout_tail), r.stderr_tail, r.duration_s, r.timed_out), passing)
        if r.exit_code == 0 and not r.timed_out and key(session, wt, argv) == k:  # ★ and nothing changed while it ran
            _keep(k, full)
        return full


def whole(session: Session, wt: Path, runner: Any, *, again: bool = False) -> Full:
    """★ Every test check the project has, one after the other (commit 26a): it passed only if each of them did. With one check, that one's
    own answer, as it is. A project with none is asked with pytest, as before."""
    s = session if session.worktree == wt else replace(session, worktree=wt)
    every = [run(session, wt, runner, argv, again=again) for argv in goals.suites(s) or [goals.SUITE_ARGV]]
    if len(every) == 1:
        return every[0]
    there = [f for f in every if f.result.exit_code != NO_TESTS]  # a check with no tests yet says nothing, unless none has any
    bad = [f for f in there if f.result.exit_code]
    results = [f.result for f in bad or there or every]
    code = bad[0].result.exit_code if bad else 0 if there else NO_TESTS
    counts = [c for f in there if (c := goals.parse_pytest(f.result.stdout_tail)) is not None]
    out = "\n".join(r.stdout_tail for r in results)
    if len(counts) > 1:  # the last line is what's counted, so it has to be about all of them
        total = {k: sum(getattr(c, k) for c in counts) for k in counts[0].__dict__}
        out += "\n=== " + ", ".join(f"{n} {k}" for k, n in total.items() if n) + " in 0.0s ===\n"
    passing = None if any(f.passing is None for f in every) else tuple(sorted(p for f in every for p in f.passing or ()))
    same = [f.same_as for f in there]
    return Full(RunResult(code, out, "\n".join(r.stderr_tail for r in results if r.stderr_tail.strip()), round(sum(f.result.duration_s for f in every), 3),
                          any(f.result.timed_out for f in every)), passing, max(same) if same and all(same) else None)
