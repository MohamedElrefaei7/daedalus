"""Sending the project to GitHub (commit 25.0): a normal push of ``main``, after a look at everything that would leave this computer.

★ Never forced: what GitHub has that isn't here comes in first, like any other work. ★ Every version of every file that would be sent is
looked at, not only the newest: a key that was taken out again is still in the history. ★ Nothing found is ever repeated or stored.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from daedalus.app import describe
from daedalus.core import history, versions, worktree
from daedalus.core.policy import secret_match
from daedalus.core.session import Session
from daedalus.core.versions import ADD, ASKED, SEND, Action

from . import versions as acts
from .versions import VersionError

NET_TIMEOUT_S = 120.0
PUBLIC, PRIVATE, UNKNOWN = "public", "private", "unknown"
_KEYS = {
    "a private key": rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    "an API key": rb"\bsk-(?:ant-|proj-|live-)?[A-Za-z0-9_-]{20,}|\bAIza[A-Za-z0-9_-]{30,}|\bsk_live_[A-Za-z0-9]{16,}",
    "an Amazon key": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "a GitHub key": rb"\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}",
    "a Slack key": rb"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "a password": rb"(?i)\b(?:[a-z0-9_]*(?:password|passwd|api_?key|secret|token))[\"']?\s*[:=]\s*[\"']((?=[^\"'\s]*[0-9])(?=[^\"'\s]*[a-zA-Z])[^\"'\s{}$<>]{12,})[\"']",
}
_FOUND = {what: re.compile(p) for what, p in _KEYS.items()}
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


def _net(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=NET_TIMEOUT_S, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise VersionError(describe.SEND_NO_ANSWER, f"git {args[0]} took more than {NET_TIMEOUT_S:.0f} s") from None
    if proc.returncode:
        raise VersionError(describe.SEND_NO_ANSWER, proc.stderr.strip()[:500])
    return proc.stdout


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


def keys_in(repo: Path, main: str, there: str) -> list[tuple[str, str]]:
    """★ (the file, what it looks like) for everything in what would be sent that shouldn't leave: every version of every file."""
    listed = worktree._out(repo, "rev-list", "--objects", main, *([f"^{there}"] if there else []))
    paths: dict[str, str] = {}
    for line in listed.splitlines():
        sha, _, path = line.partition(" ")
        if path:
            paths.setdefault(sha, path)
    kinds = worktree._feed(repo, "".join(f"{s}\n" for s in paths), "cat-file", "--batch-check=%(objectname) %(objecttype)") if paths else ""
    out: list[tuple[str, str]] = []
    for line in kinds.splitlines():
        sha, kind = line.split()
        if kind != "blob":
            continue
        path = paths[sha]
        hit = secret_match(path)
        if hit and not _EXAMPLE.search(path) and not (hit[1] in _BROAD and path.endswith((".md", ".py", ".js", ".ts", ".html"))):
            out.append((path, "a file for keys or passwords"))
            continue
        data = worktree._bytes(repo, "cat-file", "blob", sha)
        if what := next((what for what, p in _FOUND.items() if p.search(data)), None):
            out.append((path, what))
    return list(dict.fromkeys(out))


def send(session: Session, *, runner: Any = None, given: str | None = None) -> Action:
    """He said yes to ``look``. ★ GitHub's own work comes in first, tested like any other; then everything is looked at again and sent."""
    def go() -> Action:
        repo = session.active_repo
        acts._still(session, given, exact=True)
        at = look(session)
        if at.theirs:
            _bring_in(session, at, runner)
            at = look(session)
        if at.theirs:
            raise VersionError(describe.VERSION_MOVED_ON, "GitHub got more work meanwhile")
        if not at.mine:
            raise VersionError(describe.SEND_NOTHING)
        if found := keys_in(repo, at.main, at.there):
            raise VersionError(describe.send_keys(found), "; ".join(f"{p}: {w}" for p, w in found), tuple(p for p, _ in found), why="keys")
        a = versions.begin(session.active, SEND, (), (), ASKED, target=at.main, remote=at.remote, branch=at.branch, n=at.mine)
        try:
            _net(repo, "-c", "push.followTags=false", "push", "-q", at.remote, f"{at.main}:refs/heads/{at.branch}")
            now = _net(repo, "ls-remote", at.remote, f"refs/heads/{at.branch}").split("\t")[0].strip()
        except VersionError as e:
            versions.settle(a.id, "failed", why=e.detail)
            raise
        if now != at.main:
            versions.settle(a.id, "failed", why=f"GitHub is at {now[:7]}")
            raise VersionError(describe.SEND_NO_ANSWER, f"GitHub is at {now[:7]}, not {at.main[:7]}")
        return versions.settle(a.id, "done", who_sees=at.who)
    return acts._one(go)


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


__all__ = ["Look", "keys_in", "look", "send", "visibility"]
