"""Trying something before it's in the project (commit 25.0): its own folder, his own "how to start it", in the agents' sandbox.

★ The command is his alone (``versions.setting``, "start"), never one from a note, a file or a model. The real project isn't touched, and
everything that was started ends when he stops it or Daedalus closes; what a crash leaves is ended at the next start (``marks``).
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from daedalus.app import describe
from daedalus.core import versions, worktree
from daedalus.core.policy import PolicyError
from daedalus.core.session import Session
from daedalus.sandbox import runner
from daedalus.sandbox.config import load_config
from daedalus.sandbox.errors import SandboxError
from daedalus.sandbox.exec import Limits, spawn

from .versions import VersionError, Work, find

PREFIX = "try-"
WAIT_S = 8.0  # for a page to say where it is
_LINK = re.compile(r"https?://(?:127\.0\.0\.1|localhost|0\.0\.0\.0|\[::1?\])(?::(\d{2,5}))[^\s\"'<>]*")
OUTPUT = 2_000
_SHELL = frozenset(("&&", "||", "|", ";", "&", ">", ">>", "<", "2>&1"))


@dataclass
class Trying:
    key: str
    title: str
    link: str = ""  # of a page
    line: str = ""  # to type, for a program in a terminal
    said: str = ""
    detail: str = ""
    wants_page: bool = False  # it stopped because it may not open one: he's asked whether it may


# ★ By project and by what's tried: "copy:mine" is another thing in another project (commit 26.0).
_live: dict[tuple[str, str], tuple[threading.Event, threading.Thread]] = {}
_guard = threading.Lock()


def command(session: Session) -> list[str]:
    line = versions.setting(session.active, "start")
    if not line:
        raise VersionError(describe.TRY_NO_START)
    return shlex.split(line)


def check_start(line: str) -> list[str]:
    """What he typed as "how to start it", or a ValueError he can read."""
    try:
        argv = shlex.split(line)
    except ValueError:
        argv = []
    if not argv or "/" in argv[0]:
        raise ValueError(describe.TRY_BAD_START)
    if "=" in argv[0] or argv[0] == "cd" or any(a in _SHELL or a.endswith(";") for a in argv):  # ★ no shell runs it, so these would only fail later
        raise ValueError(describe.TRY_ONE_PROGRAM)
    return argv


def _settings(session: Session, argv: list[str]) -> Any:
    """The project's own sandbox settings, and the one program he named. ★ Opening a page on this computer is let through here alone, once he
    has said yes to it (``versions.setting``, "pages"): the agents' own commands keep to daedalus.toml."""
    config = load_config(session.active_repo)
    if versions.setting(session.active, "pages") == "yes":
        config = replace(config, allow_localhost=True)
    return replace(config, allow=tuple(dict.fromkeys((*config.allow, argv[0]))))


class _Folder:
    """Where it's tried: a copy of his as it is, unsaved changes too; anything else in a fresh one that's gone afterwards."""

    def __init__(self, session: Session, w: Work) -> None:
        self.session, self.w, self.made = session, w, None

    def __enter__(self) -> Path:
        rec = worktree.records(self.session.active).get(self.w.slug) if self.w.kind == "copy" else None
        if rec is not None:
            return Path(rec.path)
        at = self.w.tip or (self.w.steps[-1] if self.w.steps else "")
        if not at:
            raise VersionError(describe.VERSION_NOT_THERE)
        self.made = worktree.at_commit(self.session.active_repo, self.session.active, at, PREFIX)
        return self.made.__enter__()

    def __exit__(self, *a: Any) -> None:
        if self.made is not None:
            self.made.__exit__(*a)


def _env(p: Any, folder: Path) -> dict[str, str]:
    """★ The code that's tried is this folder's, wherever the project keeps it: nothing of it is installed."""
    return {**p.env, "PYTHONUNBUFFERED": "1", "PYTHONPATH": os.pathsep.join(str(d) for d in (folder / "src", folder) if d.is_dir())}


def _why(e: BaseException, argv: list[str]) -> VersionError:
    """What kept it from starting, in words for him; the rest is in the detail."""
    if isinstance(e, VersionError):
        return e
    if isinstance(e, PolicyError):
        return VersionError(describe.try_no_program(argv[0]), str(e))
    return VersionError(describe.TRY_NO_PLACE if isinstance(e, SandboxError) else describe.TRY_FAILED, str(e))


def start(session: Session, key: str) -> Trying:
    w, argv = find(session, key), command(session)
    if versions.setting(session.active, "start_kind") == "terminal":
        return Trying(key, w.title, line=f"daedalus try {shlex.quote(session.active)} {shlex.quote(key)}", said=describe.try_terminal(w.title))
    at = (session.active, key)
    stop(*at)
    ready, end, got = threading.Event(), threading.Event(), Trying(key, w.title)
    problem: list[BaseException] = []

    def work() -> None:
        try:
            with _Folder(session, w) as folder, tempfile.TemporaryFile() as out:
                config = _settings(session, argv)
                with runner.prepared(replace(session, worktree=folder), argv, folder, config, spawn) as p:
                    proc = subprocess.Popen(p.argv, cwd=p.cwd, env=_env(p, folder), stdin=subprocess.DEVNULL, stdout=out,
                                            stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=Limits(3600).apply)
                    try:
                        _watch(proc, out, got, ready, end, config.allow_localhost)
                    finally:
                        proc.kill()
                        proc.wait()
        except (VersionError, SandboxError, PolicyError, worktree.WorktreeError, OSError) as e:
            problem.append(e)
        finally:
            ready.set()
            with _guard:
                if _live.get(at, (None,))[0] is end:
                    del _live[at]
    thread = threading.Thread(target=work, name="daedalus-try", daemon=True)
    with _guard:
        _live[at] = (end, thread)
    thread.start()
    ready.wait(120)  # the first time, its environment is built
    if problem:
        raise _why(problem[0], argv)
    if not got.link and not got.said:
        got.said = describe.try_running(w.title)
    return got


def _watch(proc: subprocess.Popen, out: Any, got: Trying, ready: threading.Event, end: threading.Event, localhost: bool) -> None:
    deadline = time.monotonic() + WAIT_S
    while not end.wait(0.1):
        text = _tail(out)
        if not got.link and (m := _LINK.search(text)):
            got.link, got.said = f"http://127.0.0.1:{m[1]}", describe.try_page(got.title)
            ready.set()
        if proc.poll() is not None:
            got.detail = text
            if not ready.is_set():
                got.wants_page = not localhost and "Operation not permitted" in text
                got.said = describe.try_stopped(got.title, _last_line(text))
            return
        if time.monotonic() > deadline:
            ready.set()


def _last_line(text: str) -> str:
    """The last thing it said, for him to see. ★ It's the program's own text: shown as text, and never more than a line of it."""
    lines = [" ".join(re.sub(r"\x1b\[[0-9;]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]", "", ln).split()) for ln in text.splitlines()]
    return describe.one_line(next((ln for ln in reversed(lines) if ln), ""), 160)


def _tail(out: Any) -> str:
    size = os.fstat(out.fileno()).st_size
    return os.pread(out.fileno(), 200_000, max(0, size - 200_000)).decode("utf-8", "replace")[-OUTPUT * 5:]


def live(project: str) -> list[str]:
    with _guard:
        return [key for p, key in _live if p == project]


def stop(project: str, key: str) -> bool:
    with _guard:
        found = _live.get((project, key))
    if found is None:
        return False
    found[0].set()
    found[1].join(10)
    return True


def stop_all() -> None:
    with _guard:
        every = list(_live)
    for at in every:
        stop(*at)


def in_terminal(session: Session, key: str) -> int:
    """``daedalus try <project> <what>``: the program itself in this terminal, in the same sandbox."""
    w, argv = find(session, key), command(session)
    with _Folder(session, w) as folder, runner.prepared(replace(session, worktree=folder), argv, folder, _settings(session, argv), spawn) as p:
        env = {**_env(p, folder), "TERM": os.environ.get("TERM", "xterm-256color")}
        return subprocess.run(p.argv, cwd=p.cwd, env=env).returncode


def main(argv: list[str]) -> int:
    from daedalus.core.state import load_session

    if len(argv) != 2:
        print("usage: daedalus try <project> <what>")
        return 2
    session = load_session(None, None)
    if argv[0] not in session.registry.projects:
        print(describe.VERSION_NOT_THERE)
        return 2
    try:
        return in_terminal(replace(session, active=argv[0], pulled=(), worktree=None), argv[1])
    except (VersionError, SandboxError, PolicyError, worktree.WorktreeError) as e:
        print(e)
        return 1


__all__ = ["Trying", "check_start", "in_terminal", "live", "start", "stop", "stop_all"]
