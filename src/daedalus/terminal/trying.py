"""Trying something before it's in the project (commit 25.0): its own folder, his own "how to start it", in the agents' sandbox.

★ The command is his alone (``versions.setting``, "start"), never one from a note, a file or a model. The real project isn't touched, and
everything that was started ends when he stops it or Daedalus closes; what a crash leaves is ended at the next start (``marks``).
"""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import shlex
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from daedalus.app import describe
from daedalus.core import history, versions, worktree
from daedalus.core.policy import PolicyError
from daedalus.core.session import Session
from daedalus.sandbox import runner
from daedalus.sandbox.errors import NodeMissing, SandboxError
from daedalus.sandbox.exec import Limits, spawn

from .versions import VersionError, Work, find

PREFIX = "try-"
WAIT_S = 8.0  # for a page to say where it is
SETTLES_S = 3.0  # with a part that says nothing beside the page: long enough to see it stop
_LINK = re.compile(r"https?://(?:127\.0\.0\.1|localhost|0\.0\.0\.0|\[::1?\])(?::(\d{2,5}))[^\s\"'<>]*")
OUTPUT = 2_000
_NOT_ALLOWED = re.compile(r"operation not permitted", re.I)
MOST_PARTS = 3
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


def command(session: Session) -> list[list[str]]:
    """What he said starts it: one program, or each part of it, a server and a page (commit 26a)."""
    line = versions.setting(session.active, "start")
    if not line:
        raise VersionError(describe.TRY_NO_START)
    return check_start(line)


def check_start(line: str) -> list[list[str]]:
    """What he typed as "how to start it", a part a line (or with " + " between them), or a ValueError he can read."""
    parts = []
    for one in re.split(r"\s*\n\s*|\s+\+\s+", line.strip()):
        try:
            argv = shlex.split(one)
        except ValueError:
            argv = []
        if not argv or "/" in argv[0]:
            raise ValueError(describe.TRY_BAD_START)
        if "=" in argv[0] or argv[0] == "cd" or any(a in _SHELL or a.endswith(";") for a in argv):  # ★ no shell runs it, so these would only fail later
            raise ValueError(describe.TRY_ONE_PROGRAM)
        parts.append(argv)
    if len(parts) > MOST_PARTS:
        raise ValueError(describe.TRY_TOO_MANY)
    return parts


def offers(session: Session, key: str) -> list[str]:
    """How the project itself says it starts: the names in its package.json. ★ Only ever offered: he presses one, or types his own."""
    w = find(session, key)
    try:
        if rec := (worktree.records(session.active).get(w.slug) if w.kind == "copy" else None):
            text = (Path(rec.path) / "package.json").read_text("utf-8")
        else:
            text = (history._content(session.active_repo, w.tip or (w.steps[-1] if w.steps else ""), "package.json") or b"").decode("utf-8")
        named = json.loads(text).get("scripts")
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError, worktree.WorktreeError):
        return []
    return [line for name, line in (("start", "npm start"), ("dev", "npm run dev")) if isinstance(named, dict) and isinstance(named.get(name), str)]


def _settings(session: Session, folder: Path, argv: list[str]) -> Any:
    """The project's own sandbox settings, and the one program he named. ★ Opening a page on this computer is let through here alone, once he
    has said yes to it (``versions.setting``, "pages"): the agents' own commands keep to daedalus.toml."""
    config = runner.settings(session, folder)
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
    if isinstance(e, NodeMissing):
        return VersionError(str(e))
    if isinstance(e, PolicyError):
        return VersionError(describe.try_no_program(argv[0]), str(e))
    return VersionError(describe.TRY_NO_PLACE if isinstance(e, SandboxError) else describe.TRY_FAILED, str(e))


def start(session: Session, key: str) -> Trying:
    w, parts = find(session, key), command(session)
    if versions.setting(session.active, "start_kind") == "terminal":
        return Trying(key, w.title, line=f"daedalus try {shlex.quote(session.active)} {shlex.quote(key)}", said=describe.try_terminal(w.title))
    at = (session.active, key)
    stop(*at)
    ready, end, got = threading.Event(), threading.Event(), Trying(key, w.title)
    problem: list[tuple[BaseException, list[str]]] = []

    def work() -> None:
        argv = parts[0]
        try:
            with _Folder(session, w) as folder, contextlib.ExitStack() as running:
                started = []
                for argv in parts:
                    config = _settings(session, folder, argv)
                    p = running.enter_context(runner.prepared(replace(session, worktree=folder), argv, folder, config, spawn))
                    out = running.enter_context(tempfile.TemporaryFile())
                    proc = subprocess.Popen(p.argv, cwd=p.cwd, env=_env(p, folder), stdin=subprocess.DEVNULL, stdout=out,
                                            stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=Limits(3600).apply)
                    running.callback(_end, proc)  # ★ whatever happens to the others, or to starting them
                    started.append((proc, out))
                _watch(started, got, ready, end, config.allow_localhost)
        except (VersionError, SandboxError, PolicyError, worktree.WorktreeError, OSError) as e:
            problem.append((e, argv))
        finally:
            ready.set()
            with _guard:
                if _live.get(at, (None,))[0] is end:
                    del _live[at]
    thread = threading.Thread(target=work, name="daedalus-try", daemon=True)
    with _guard:
        _live[at] = (end, thread)
    thread.start()
    ready.wait(300)  # the first time, its environment is built
    if problem:
        raise _why(*problem[0])
    if not got.link and not got.said:
        got.said = describe.try_running(w.title)
    return got


def _end(proc: subprocess.Popen) -> None:
    """The program and what it started itself: `npm start` is only the first of three."""
    with contextlib.suppress(OSError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.kill()
    proc.wait()


def _answers(port: str) -> tuple[str, bool] | None:
    """(the address, whether it's a page), once something answers there. ★ Only on this computer."""
    for host, link in (("127.0.0.1", "127.0.0.1"), ("::1", "localhost")):
        con = http.client.HTTPConnection(host, int(port), timeout=2)
        try:
            con.request("GET", "/", headers={"Accept": "text/html"})
            return f"http://{link}:{port}", "html" in (con.getresponse().getheader("Content-Type") or "")
        except (OSError, http.client.HTTPException):
            continue
        finally:
            con.close()
    return None


def _watch(started: list[tuple[subprocess.Popen, Any]], got: Trying, ready: threading.Event, end: threading.Event, localhost: bool) -> None:
    """★ A link is shown once something answers at it, and it's the page's when a server has one of its own beside it."""
    began, found = time.monotonic(), {}
    deadline = began + WAIT_S
    while not end.wait(0.1):
        texts = [_tail(out) for _, out in started]
        if not got.link:
            for n, text in enumerate(texts):
                if n not in found and (m := _LINK.search(text)) and (answer := _answers(m[1])) is not None:
                    found[n] = answer
            pages = [link for link, page in found.values() if page]
            if len(found) == len(started) or pages and time.monotonic() > began + SETTLES_S or found and time.monotonic() > deadline:
                got.link, got.said = (pages or [link for link, _ in found.values()])[0], describe.try_page(got.title)
                ready.set()
        if over := [n for n, (proc, _) in enumerate(started) if proc.poll() is not None]:
            got.detail = texts[over[0]] = _tail(started[over[0]][1])
            if not ready.is_set():
                got.wants_page = not localhost and _NOT_ALLOWED.search(got.detail) is not None
                got.said = describe.try_stopped(got.title, _last_line(got.detail))
            return  # ★ one part alone isn't the project: the others end with it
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
    w, parts = find(session, key), command(session)
    if len(parts) > 1:
        raise VersionError(describe.TRY_ONE_IN_TERMINAL)
    argv = parts[0]
    with _Folder(session, w) as folder, runner.prepared(replace(session, worktree=folder), argv, folder, _settings(session, folder, argv), spawn) as p:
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
