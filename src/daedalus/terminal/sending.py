"""Sending the project to GitHub (commit 25.0): a normal push of ``main``, after a look at everything that would leave this computer.

★ Whether it arrived is never guessed (commit 26.0): when the connection is cut or Daedalus is closed halfway, GitHub is asked what it has,
and until it answers he's told that it isn't known (``settle_cut``).
★ Never forced: what GitHub has that isn't here comes in first, like any other work. ★ Every version of every file that would be sent is
looked at, not only the newest: a key that was taken out again is still in the history. ★ Nothing found is ever repeated or stored.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Container, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from daedalus.app import describe
from daedalus.core import history, versions, worktree
from daedalus.core.policy import secret_match
from daedalus.core.session import Session
from daedalus.core.versions import ADD, ASKED, SEND, Action
from daedalus.sandbox.exec import stop_asked

from . import versions as acts
from .versions import VersionError

NET_TIMEOUT_S = 120.0
AGAIN_S = 3.0  # before "it isn't there" is believed, after a cut
PUBLIC, PRIVATE, UNKNOWN = "public", "private", "unknown"
KEY_FILE = "a file for keys or passwords"
_KEYS = {
    "a private key": rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    "an API key": rb"\bsk-(?:ant-|proj-|live-)?[A-Za-z0-9_-]{20,}|\bAIza[A-Za-z0-9_-]{30,}|\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}|\bnpm_[A-Za-z0-9]{36}\b|\bglpat-[A-Za-z0-9_-]{20,}",
    "an Amazon key": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|(?i:aws_?secret_?(?:access_?)?key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])",
    "a sign-in key": rb"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{16,}",
    "a GitHub key": rb"\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}",
    "a Slack key": rb"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "a password": rb"(?i)\b(?:[a-z0-9_]*(?:password|passwd|api_?key|secret|token))[\"']?\s*[:=]\s*[\"']((?=[^\"'\s]*[0-9])(?=[^\"'\s]*[a-zA-Z])[^\"'\s{}$<>]{12,})[\"']",
}
_FOUND = {what: re.compile(p) for what, p in _KEYS.items()}
# ★ In an address, whatever kind of file it's in; and in a file of settings, where a password needs no quotes (commit 25e).
_IN_ADDRESS = re.compile(rb"\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@\"'<>]{0,100}:([^\s:/@\"'<>]{4,200})@([A-Za-z0-9.-]{1,200}|\[[0-9a-f:]+\])", re.I)
_SETTINGS = re.compile(r"(?:\.(?:ya?ml|ini|cfg|conf|toml|properties|sh|bash|zsh|tf|tfvars|json|env)|(?:^|/)\.env[\w.-]*)$", re.I)
_UNQUOTED = re.compile(rb"(?im)^[ \t]*(?:export[ \t]+|-[ \t]+)?[\"']?[a-z0-9_.-]*(password|passwd|api[_-]?key|secret(?:[_-](?:access[_-])?key)?|token)[\"']?[ \t]*[:=][ \t]*[\"']?([^\s\"'#,]{8,200})[\"']?,?[ \t]*(?:#.*)?$")
_STANDS_IN = re.compile(rb"[${}<>()*]|^(?:pass(?:word|wd)?|secret|token|user(?:name)?|postgres|root|admin|example|changeme|change[_-]me|your[_-].*|x+|\.+|none|null|true|false|placeholder|dummy)$", re.I)
_HERE = re.compile(rb"^(?:localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1\]|(?:[\w-]+\.)*example(?:\.\w+)?|[\w-]*host[\w-]*)$", re.I)


@dataclass(frozen=True)
class Found:
    """★ Which file and what kind of thing; never the thing itself. ``mark``: git's name for the content it's in."""

    path: str
    what: str
    mark: str


def _looks_like(path: str, data: bytes) -> str:
    """What kind of key ``data`` has in it, or ""."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):  # written the way some Windows programs do
        data = data.decode("utf-16", "replace").encode()
    if what := next((what for what, p in _FOUND.items() if p.search(data)), ""):
        return what
    if any(not _STANDS_IN.search(m[1]) and not _HERE.match(m[2]) for m in _IN_ADDRESS.finditer(data)):
        return "a password"
    if _SETTINGS.search(path) and any(not _STANDS_IN.search(m[2]) and (m[1].lower().startswith(b"passw") or re.search(rb"\d", m[2])) for m in _UNQUOTED.finditer(data)):
        return "a password"
    return ""


_EXAMPLE = re.compile(r"\.(?:example|sample|template|dist)$")
_BROAD = ("*credentials*", "*secret*")  # a note or a test may be called that; what's in it is looked at all the same


@dataclass(frozen=True)
class Look:
    """What sending would do, before it's done."""

    remote: str
    branch: str  # its name there
    there: str  # GitHub's newest commit, "" when it has none
    theirs: int  # commits GitHub has that aren't here
    mine: int  # commits that would be sent
    who: str  # who can see it
    main: str


_NO_LOGIN = re.compile(r"Authentication failed|could not read (?:Username|Password)|Permission denied|terminal prompts disabled|Invalid username or (?:password|token)|"
                       r"returned error: 40[13]|Host key verification failed", re.I)
LOGIN, REFUSED, CUT = "login", "refused", "cut"  # why the net didn't do it: GitHub didn't let him in, it said no, or nobody knows


def _net(repo: Path, *args: str, began: Callable[[int], None] | None = None) -> str:
    """One git command that talks to GitHub. ★ It ends when Daedalus does, so nothing goes on sending behind his back. ``began`` gets its process."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    git = subprocess.Popen(["git", "-C", str(repo), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, stdin=subprocess.DEVNULL,
                           start_new_session=True)
    until, why = time.monotonic() + NET_TIMEOUT_S, ""
    try:
        if began is not None:
            began(git.pid)
        while True:
            try:
                out, err = git.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                why = "Daedalus was closed" if stop_asked() else f"git {args[0]} took more than {NET_TIMEOUT_S:.0f} s" if time.monotonic() > until else ""
                if why:
                    raise VersionError(describe.SEND_NO_ANSWER, why, why=CUT) from None
    finally:
        if git.poll() is None:
            os.killpg(git.pid, signal.SIGKILL)  # its ssh too
            git.communicate()
    if git.returncode:
        said = err.strip()[:500]
        if _NO_LOGIN.search(said):
            raise VersionError(describe.SEND_NO_LOGIN, said, why=LOGIN)
        raise VersionError(describe.SEND_NO_ANSWER, said, why=REFUSED if re.search(r"\[(?:remote )?rejected\]", said) else CUT)
    return out


def _where(repo: Path) -> tuple[str, str]:
    """(the remote, the branch there). GitHub's, or the only one there is."""
    branch = worktree._git(repo, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip()
    if not branch:
        raise VersionError(describe.VERSION_BUSY, "the checkout isn't on a branch")
    remotes = worktree._out(repo, "remote").split()
    urls = {r: worktree._out(repo, "remote", "get-url", "--push", r).strip() for r in remotes}
    hub = [r for r in remotes if "github.com" in urls[r]] or (remotes if len(remotes) == 1 else [])
    if not hub:
        raise VersionError(describe.SEND_NOWHERE)
    up = worktree._git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}", check=False).stdout.strip()
    remote, _, there = up.partition("/")
    return (remote, there) if remote in hub and there else (hub[0], branch)


def visibility(url: str) -> str:
    """Who can see it. ★ GitHub is asked without his login: what a stranger can read is public. No clear answer is "unknown"."""
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url)
    if not m:
        return UNKNOWN
    env = {"PATH": os.environ.get("PATH", ""), "HOME": "/var/empty", "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "/usr/bin/false", "GIT_CONFIG_NOSYSTEM": "1"}
    try:
        proc = subprocess.run(["git", "-c", "credential.helper=", "ls-remote", "-q", f"https://github.com/{m[1]}", "HEAD"], capture_output=True, text=True,
                              timeout=20, env=env, stdin=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired, OSError):
        return UNKNOWN
    if proc.returncode == 0:
        return PUBLIC
    return PRIVATE if re.search(r"not found|could not read Username|Authentication failed", proc.stderr) else UNKNOWN


def look(session: Session) -> Look:
    """What there is to send. ★ It asks GitHub first, so "GitHub has nothing you don't have" is never a guess."""
    repo = session.active_repo
    remote, branch = _where(repo)
    _net(repo, "fetch", "-q", "--no-tags", remote)
    main = worktree.checkout_head(repo)
    there = worktree._git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/{remote}/{branch}", check=False).stdout.strip()
    count = lambda *a: int(worktree._out(repo, "rev-list", "--count", *a).strip())  # noqa: E731
    return Look(remote, branch, there, count(f"{main}..{there}") if there else 0, count(main, *([f"^{there}"] if there else [])),
                visibility(worktree._out(repo, "remote", "get-url", "--push", remote).strip()), main)


def address(session: Session) -> str:
    """Where on GitHub this project goes, or "". ★ Nothing is asked over the net."""
    try:
        remote, _ = _where(session.active_repo)
        return worktree._out(session.active_repo, "remote", "get-url", "--push", remote).strip()
    except (VersionError, worktree.WorktreeError):
        return ""


def _contents(repo: Path, shas: list[str]) -> Iterator[tuple[str, bytes]]:
    """Each of these that's a file's content, read one after the other by a single git."""
    with tempfile.TemporaryFile() as asked:
        asked.write("".join(f"{s}\n" for s in shas).encode())
        asked.seek(0)
        with subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"], stdin=asked, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as git:
            for _ in shas:
                head = git.stdout.readline().split()
                if len(head) != 3:
                    raise VersionError(describe.VERSION_FAILED, "what would leave couldn't be read")  # ★ never "nothing found" about that
                data = git.stdout.read(int(head[2]))
                git.stdout.read(1)
                if head[1] == b"blob":
                    yield head[0].decode(), data


def keys_in(repo: Path, main: str, there: str, safe: Container[str] = ()) -> list[Found]:
    """★ Everything in what ``main`` has and ``there`` hasn't that shouldn't leave: every version of every file, wherever the same content is.
    ``safe``: content he has said holds nothing that still works (``versions.said_safe``)."""
    what_goes = [main, *([f"^{there}"] if there else [])]
    paths: dict[str, dict[str, None]] = {}
    for line in worktree._out(repo, "rev-list", "--objects", *what_goes).splitlines():
        sha, _, path = line.partition(" ")
        if path and sha not in safe:
            paths[sha] = {path: None}
    # ★ That names one place for each content. The same content may be in a second file, and that one be called .env.
    raw = worktree._out(repo, "-c", "log.showRoot=true", "log", "-m", "--raw", "--no-abbrev", "--no-renames", "--diff-filter=AMT", "--format=", "-z", *what_goes).split("\0")
    for change, path in zip(raw[::2], raw[1::2]):
        if (sha := change.split(" ")[3] if change.count(" ") >= 4 else "") in paths:
            paths[sha][path] = None
    out: list[Found] = []
    for sha, data in _contents(repo, list(paths)):
        for path in paths[sha]:
            hit = secret_match(path)
            if hit and not _EXAMPLE.search(path) and not (hit[1] in _BROAD and path.endswith((".md", ".py", ".js", ".ts", ".html"))):
                out.append(Found(path, KEY_FILE, sha))
            elif what := _looks_like(path, data):
                out.append(Found(path, what, sha))
    return list(dict.fromkeys(out))


def refuse_keys(session: Session, at: Look) -> None:
    if found := keys_in(session.active_repo, at.main, at.there, versions.said_safe(session.active)):
        raise VersionError(describe.send_keys([(f.path, f.what) for f in found]), "; ".join(f"{f.path}: {f.what}" for f in found),
                           tuple(dict.fromkeys(f.path for f in found)), why="keys", marks=tuple(dict.fromkeys(f.mark for f in found)))


def send(session: Session, *, runner: Any = None, given: str | None = None) -> Action:
    """He said yes to ``look``. ★ GitHub's own work comes in first, tested like any other; then everything is looked at again and sent."""
    def go() -> Action:
        repo = session.active_repo
        acts._still(session, given, exact=True)
        for a in unsure(session):
            settle_cut(session, a)
        at = look(session)
        if at.theirs:
            _bring_in(session, at, runner)
            at = look(session)
        if at.theirs:
            raise VersionError(describe.VERSION_MOVED_ON, "GitHub got more work meanwhile")
        if not at.mine:
            raise VersionError(describe.SEND_NOTHING)
        refuse_keys(session, at)
        a = versions.begin(session.active, SEND, (), (), ASKED, target=at.main, remote=at.remote, branch=at.branch, n=at.mine, who_sees=at.who)
        try:
            _net(repo, "-c", "push.followTags=false", "push", "-q", at.remote, f"{at.main}:refs/heads/{at.branch}",
                 began=lambda pid: versions.settle(a.id, "moving", pid=pid))
        except VersionError as e:
            if e.why in (LOGIN, REFUSED):  # ★ GitHub said no, so nothing arrived
                versions.settle(a.id, "failed", why=e.detail)
                raise
            done = settle_cut(session, a, e.detail)
            if done.status == "done":
                return done
            raise VersionError(describe.SEND_NO_ANSWER if done.status == "failed" else describe.SEND_UNSURE, e.detail) from None
        return versions.settle(a.id, "done")  # git says so itself: GitHub took it
    return acts._one(go)


# When nobody knows whether it arrived (commit 26.0) -----------------------------------------------------------------------------------------

def _still_sending(pid: Any) -> bool:
    """Whether the git that a killed Daedalus had started is at it yet."""
    if not isinstance(pid, int):
        return False
    said = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    return "git" in said and " push " in said


def settle_cut(session: Session, a: Action, why: str = "") -> Action:
    """★ Only GitHub can say whether it arrived: ``done`` when it has it, ``failed`` when it answers and hasn't, and otherwise it stays as it was,
    and is asked again later."""
    repo, there = session.active_repo, f"refs/heads/{a.detail['branch']}"
    until = time.monotonic() + NET_TIMEOUT_S
    while _still_sending(a.detail.get("pid")):
        if stop_asked() or time.monotonic() > until:
            return versions.settle(a.id, "moving", unsure=why or "it's still being sent")
        time.sleep(0.2)
    if stop_asked():
        return versions.settle(a.id, "moving", unsure=why or "Daedalus was closed")
    try:
        ask = lambda: _net(repo, "ls-remote", a.detail["remote"], there).split("\t")[0].strip()  # noqa: E731
        if (now := ask()) != a.target:  # ★ what was all there when the line was cut may be taken a moment later
            time.sleep(AGAIN_S)
            now = ask()
        if now and now != a.target:  # somebody may have added to it since
            _net(repo, "fetch", "-q", "--no-tags", a.detail["remote"], there)
    except (VersionError, worktree.WorktreeError) as e:
        return versions.settle(a.id, "moving", unsure=getattr(e, "detail", "") or str(e))
    if now and worktree.contains(repo, now, a.target):
        return versions.settle(a.id, "done", found_later=True)
    return versions.settle(a.id, "failed", why=why or "Daedalus stopped before it was sent")


def unsure(session: Session) -> list[Action]:
    return [a for a in versions.actions(session.active) if a.kind == SEND and a.status == "moving"]


def reconcile(session: Session) -> list[Action]:
    """What was cut off before, asked about again. ★ One at a time with every other change, so one that's being sent right now isn't touched."""
    if not unsure(session):
        return []
    return acts._one(lambda: [settle_cut(session, a) for a in unsure(session)])


def _bring_in(session: Session, at: Look, runner: Any) -> None:
    repo, title = session.active_repo, describe.FROM_GITHUB

    def make(main: str) -> str:
        if worktree.contains(repo, at.there, main):
            return at.there  # nothing of his is newer: it's one step forward
        return history.added(repo, main, at.there, "merge: what GitHub had", notes_too=True)
    target = make(at.main)
    acts._clear(session, at.main, target)
    checked = acts._check(session, target, runner)
    acts._land(session, ADD, (f"github:{at.there}",), (title,), ASKED, make, target, at.main, checked, tip=at.there)


__all__ = ["Look", "keys_in", "look", "reconcile", "send", "settle_cut", "unsure", "visibility"]
