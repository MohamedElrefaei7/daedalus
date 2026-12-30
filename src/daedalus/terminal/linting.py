"""Lint while an agent works (commit 21a): the project's linter and daedalus's own note checks, on what a try changed.

★ Compared with the task's start. An error that was there before never blocks a task, and one its changes add always does. ★
A suppression or a changed setting is a new error too (``core.codelint``), so silencing the linter doesn't pass.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import tempfile
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from daedalus.core import activity, checks, codelint, freenotes, goals, lint, worktree
from daedalus.core.codelint import Found
from daedalus.core.policy import PolicyError
from daedalus.core.session import Session
from daedalus.sandbox import venv as venvs
from daedalus.sandbox.runner import not_installed, settings
from daedalus.sandbox.errors import SandboxConfigError, SandboxError

LINT_PREFIX = "lint-"  # a temporary copy of the task's start
SHOWN = 20  # findings an agent is shown at once
MAX_CHARS = 400  # of one finding


@dataclass(frozen=True)
class Change:
    path: str
    old: str | None  # its name at the start; None: it's new
    hunks: list[codelint.Hunk]
    gone: bool = False


@dataclass
class Result:
    command: str | None  # the project's linter, or None
    new: list[Found] = field(default_factory=list)
    warnings: list[Found] = field(default_factory=list)
    problem: str | None = None  # the linter couldn't run
    broken_before: bool = False  # ... and couldn't at the start either

    @property
    def held(self) -> bool:
        return not self.new and (self.problem is None or self.broken_before)

    def guard(self) -> goals.Guard | None:
        """None when there was nothing to look at: no linter, and no note with an error."""
        if self.command is None and not self.new:
            return None
        if self.new:
            n = len(self.new)
            return goals.Guard("lint", False, f"{n} new lint {'error' if n == 1 else 'errors'}: " + "; ".join(
                shown(f) for f in self.new[:5]) + (f"; and {n - 5} more" if n > 5 else ""))
        if self.problem:
            return goals.Guard("lint", self.broken_before, f"`{self.command}` couldn't run"
                               + (" now or at the start, so it checked nothing" if self.broken_before else "")
                               + f": {self.problem}")
        return goals.Guard("lint", True, f"`{self.command}` finds nothing your changes added")

    def as_dict(self) -> dict[str, Any]:
        return {"command": self.command, "errors": [shown(f) for f in self.new[:SHOWN]],
                "errors_not_shown": max(0, len(self.new) - SHOWN), "warnings": [shown(f) for f in self.warnings[:SHOWN]],
                "problem": self.problem, "broken_before": self.broken_before}


def shown(f: Found) -> str:
    return f.text if len(f.text) <= MAX_CHARS else f.text[:MAX_CHARS - 1] + "…"


def said(r: dict[str, Any]) -> str:
    """A result as an agent reads it, in its next try's message and from the lint tool."""
    if not r["command"] and not r["errors"]:
        return "This project names no code linter, so only the notes you wrote are checked. Nothing is wrong with them."
    out = []
    if r["problem"]:
        out.append(f"`{r['command']}` couldn't run: {r['problem']}")
    if r["errors"]:
        out += ["Errors your changes added. The task isn't done while there are any:", *(f"- {e}" for e in r["errors"])]
        if r["errors_not_shown"]:
            out.append(f"- and {r['errors_not_shown']} more")
        out.append("Fix each one. Adding `# noqa`, `# type: ignore` or the like, or changing the linter's settings, counts as an "
                   "error itself. If one can't be fixed within your task and your files, ask the orchestrator.")
    if r["warnings"]:
        out += ["Warnings, which don't block it:", *(f"- {w}" for w in r["warnings"])]
    return "\n".join(out) or "Nothing your changes added."


# What changed -------------------------------------------------------------------------------------------

def changes(wt: Path, base: str) -> list[Change]:
    """Every file that differs from ``base`` now, committed or not, with renames followed. ★ Through a copy of the index, so
    the worktree's own is never touched."""
    git = ["git", "-C", str(wt)]
    index = subprocess.run([*git, "rev-parse", "--path-format=absolute", "--git-path", "index"], capture_output=True,
                           text=True, check=True).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="daedalus-index-") as tmp:
        copy = Path(tmp) / "index"
        shutil.copyfile(index, copy)
        env = {**os.environ, "GIT_INDEX_FILE": str(copy)}

        def run(*args: str) -> str:
            return subprocess.run([*git, *args], capture_output=True, text=True, check=True, env=env, errors="replace",
                                  timeout=60).stdout

        run("add", "-A")
        words = run("diff", "--cached", "-M", "--name-status", "-z", base).split("\0")
        out, i = [], 0
        while i < len(words) and words[i]:
            kind = words[i][0]
            if kind in "RC":
                old, path, i = words[i + 1], words[i + 2], i + 3
            else:
                path, i = words[i + 1], i + 2
                old = None if kind == "A" else path
            if kind == "C":
                old = None
            diff = "" if kind == "D" else run("diff", "--cached", "-M", "-U0", "--no-color", base, "--",
                                              *dict.fromkeys(p for p in (old, path) if p))
            out.append(Change(path, old, codelint.parse_diff(diff), kind == "D"))
    return out


@contextmanager
def at_commit(session: Session, sha: str) -> Iterator[Path]:
    """The project as it was at ``sha``, in a temporary copy."""
    repo = session.active_repo
    root = Path(os.path.realpath(worktree.WORKTREE_ROOT)) / session.active
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"{LINT_PREFIX}{secrets.token_hex(4)}"
    try:
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(tmp), sha], check=True,
                       capture_output=True, text=True, timeout=60)
        yield tmp
    finally:
        worktree._remove_temporary(repo, tmp)


# The project's linter --------------------------------------------------------------------------------------

def linters(session: Session) -> tuple[checks.Check, ...]:
    """The project's linters, each with the files it covers, from the daedalus.toml that counts; or ()."""
    try:
        return settings(session).linters
    except SandboxConfigError:
        return ()


def configured(session: Session) -> tuple[str, ...]:
    """The project's lint, in words: its command, or its commands with "and" between them; or ()."""
    return tuple(" and ".join(" ".join(c.argv) for c in linters(session)).split())


def covered(session: Session, files: Iterable[str]) -> list[str]:
    """The files one of the project's linters looks at."""
    found = linters(session)
    return [f for f in codelint.lintable(files) if any(f.endswith(codelint.suffixes(c.argv[0])) and c.covers_file(f) for c in found)]


def of_the_page(check: checks.Check) -> bool:
    """★ A linter of the page's packages runs only in a copy: his own checkout never gets their links (commit 26a)."""
    return check.argv[0] not in codelint.PYTHON


def built(session: Session) -> bool:
    """Whether the project's environment is there: looking never builds it."""
    try:
        return (venvs.venv_path(session.active, session.active_repo) / venvs.READY).is_file()
    except (SandboxError, OSError):
        return False


def missing(session: Session) -> str | None:
    """★ Why the project's linter can't run in its environment, or None: a check that can't run would never pass."""
    for c in linters(session):
        if not_installed(session, (c.argv[0],)):
            return f"`{' '.join(c.argv)}` is this project's lint, but {c.argv[0]} isn't installed in {session.active}"
    return None


def run_linter(session: Session, runner: Callable[..., Any], wt: Path, files: list[str]) -> tuple[list[Found], str | None]:
    """(what the linters say about ``files``, each about the ones it covers; why one couldn't run). ★ Sandboxed, like every command."""
    at_ = None if wt == session.active_repo else wt  # your own checkout is never a session's worktree
    s = replace(session, worktree=at_)
    out: list[Found] = []
    for c in linters(s):
        if at_ is None and of_the_page(c):
            continue
        found, problem = _run_one(s, runner, wt, c.argv, [f for f in files if f.endswith(codelint.suffixes(c.argv[0])) and c.covers_file(f)])
        if problem is not None:
            return [], problem
        out += found
    return out, None


def _run_one(session: Session, runner: Callable[..., Any], wt: Path, argv: tuple[str, ...], files: list[str]) -> tuple[list[Found], str | None]:
    if not files:
        return [], None
    try:
        r = runner(session, codelint.command(argv, files), wt)
    except (PolicyError, SandboxError) as e:
        return [], str(e)
    found = codelint.parse(argv[0], r.stdout_tail, os.path.realpath(wt))
    if codelint.couldnt_run(argv[0], r.exit_code, r.timed_out, found):
        said_ = (r.stderr_tail.strip() or r.stdout_tail.strip()).splitlines()
        return [], ("it timed out" if r.timed_out else " ".join(said_[:3])[:MAX_CHARS] or f"exit {r.exit_code}")
    return found, None


def note_errors(session: Session) -> list[Found]:
    """Daedalus's own checks on the active project's notes: the errors only."""
    return [Found(f.path, f.line, f.check, f"{f.message}. Fix: {f.fix}") for f in lint.lint(session.registry, session.active)
            if f.vault == session.active and f.severity == "error"]


def check(session: Session, wt: Path, base: str, runner: Callable[..., Any], *, asks: str = "",
          files: list[str] | tuple[str, ...] | None = None, run_id: str | None = None,
          notes_before: list[list[str]] | None = None) -> Result:
    """★ What this work adds, against ``base``: the linter's findings, suppressions and settings, and errors in the notes this
    run wrote (``notes_before``: the vault's at its start). ``asks``: the task's own words, the only thing that allows a
    suppression. ``files``: what the task lists, or None."""
    here = session if wt == session.active_repo else replace(session, worktree=wt)
    argv = configured(here)
    with activity.action(session, "lint"):
        result = Result(" ".join(argv) or None)
        if argv:
            changed = changes(wt, base)
            now = covered(here, (c.path for c in changed if not c.gone))
            found, result.problem = run_linter(session, runner, wt, now)
            new: list[Found] = []
            if found or result.problem:
                renamed = {c.path: c.old for c in changed if c.old and c.old != c.path}
                old = covered(here, (c.old for c in changed if c.old and not c.gone))
                before: list[Found] = []
                with at_commit(session, base) as tmp:
                    if not old and result.problem:  # was it as broken at the start? any file will tell
                        old = covered(here, subprocess.run(["git", "-C", str(tmp), "ls-files"], capture_output=True, text=True).stdout.splitlines())[:1]
                    before, broke = run_linter(session, runner, tmp, old)
                result.broken_before = result.problem is not None and broke is not None
                touched = {c.path: {n for h in c.hunks for n, _ in h.added} for c in changed}
                new = codelint.added(found, before, renamed, touched)
            result.new = [f for f in new if f.error]
            result.warnings = [f for f in new if not f.error]
            for c in changed:
                if c.path in now:
                    result.new += codelint.silenced(c.path, c.hunks, asks)
                if codelint.is_settings_file(c.path) or codelint.is_settings_file(c.old or c.path):
                    text = None if c.gone else (wt / c.path).read_text("utf-8", errors="replace")
                    result.new += codelint.loosened(c.path, at(wt, base, c.old), text, asks, files)
        mine = {w.rel_path for w in freenotes.of_run(session.active, run_id)} if run_id else set()
        if mine:
            had = Counter(tuple(k) for k in notes_before or [])
            for f in note_errors(session):
                if f.path in mine:
                    if had[f.key] > 0:
                        had[f.key] -= 1
                    else:
                        result.new.append(f)
        return result


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, errors="replace",
                          timeout=60).stdout


def at(wt: Path, base: str, path: str | None) -> str | None:
    if path is None:
        return None
    got = subprocess.run(["git", "-C", str(wt), "show", f"{base}:{path}"], capture_output=True, text=True, errors="replace")
    return got.stdout if got.returncode == 0 else None
