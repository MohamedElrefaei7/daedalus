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


@dataclass
class Trying:
    key: str
    title: str
    link: str = ""  # of a page
    line: str = ""  # to type, for a program in a terminal
    said: str = ""
    detail: str = ""


_live: dict[str, tuple[threading.Event, threading.Thread]] = {}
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
    return argv


def _settings(session: Session, argv: list[str]) -> Any:
    """The project's own sandbox settings, and the one program he named."""
    config = load_config(session.active_repo)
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


def start(session: Session, key: str) -> Trying:
    w, argv = find(session, key), command(session)
    if versions.setting(session.active, "start_kind") == "terminal":
        return Trying(key, w.title, line=f"daedalus try {shlex.quote(session.active)} {shlex.quote(key)}", said=describe.try_terminal(w.title))
    stop(key)
    ready, end, got = threading.Event(), threading.Event(), Trying(key, w.title)
    problem: list[BaseException] = []

    def work() -> None:
        try:
            with _Folder(session, w) as folder, tempfile.TemporaryFile() as out:
                config = _settings(session, argv)
                with runner.prepared(replace(session, worktree=folder), argv, folder, config, spawn) as p:
                    proc = subprocess.Popen(p.argv, cwd=p.cwd, env={**p.env, "PYTHONUNBUFFERED": "1"}, stdin=subprocess.DEVNULL, stdout=out,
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
                if _live.get(key, (None,))[0] is end:
                    del _live[key]
    thread = threading.Thread(target=work, name="daedalus-try", daemon=True)
    with _guard:
        _live[key] = (end, thread)
    thread.start()
    ready.wait(120)  # the first time, its environment is built
    if problem:
        raise problem[0] if isinstance(problem[0], VersionError) else VersionError(describe.TRY_FAILED, str(problem[0]))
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
                got.said = describe.try_stopped(got.title, not localhost and "Operation not permitted" in text)
            return
        if time.monotonic() > deadline:
            ready.set()


def _tail(out: Any) -> str:
    size = os.fstat(out.fileno()).st_size
    return os.pread(out.fileno(), 200_000, max(0, size - 200_000)).decode("utf-8", "replace")[-OUTPUT * 5:]


def live() -> list[str]:
    with _guard:
        return list(_live)


def stop(key: str) -> bool:
    with _guard:
        found = _live.get(key)
    if found is None:
        return False
    found[0].set()
    found[1].join(10)
    return True


def stop_all() -> None:
    for key in live():
        stop(key)


def in_terminal(session: Session, key: str) -> int:
    """``daedalus try <project> <what>``: the program itself in this terminal, in the same sandbox."""
    w, argv = find(session, key), command(session)
    with _Folder(session, w) as folder, runner.prepared(replace(session, worktree=folder), argv, folder, _settings(session, argv), spawn) as p:
        env = {**p.env, "TERM": os.environ.get("TERM", "xterm-256color")}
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
