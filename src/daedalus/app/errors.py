"""Whose lint errors are whose (commit 21a): each one in exactly one place, so none is shown nowhere.

* In a file a role ``owns``, or in a concept or component note that role wrote last: that agent's card.
* In what only Mohamed changes (decisions, plans, roles, goals, shared practices, ...): one item in his list.
* Everything else: the orchestrator's card.

★ It only reads. Nothing here starts a fix (``terminal.fixes`` does, on his click).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from daedalus.core import activity, freenotes, lint, policy, roles
from daedalus.core.codelint import Found, lintable
from daedalus.core.roles import ORCHESTRATOR, Role
from daedalus.core.session import Session
from daedalus.terminal import linting

from . import describe

AGENTS_NOTES = ("concepts/", "components/")  # where agents write by themselves (Op.WRITE_NOTE); logs are never changed
NOBODYS = (*AGENTS_NOTES, "inbox/")  # a note in any other folder is Mohamed's
SHOWN = 20


@dataclass(frozen=True)
class Err:
    vault: str | None  # None: the project's code
    found: Found
    fix: str = ""

    @property
    def text(self) -> str:
        return linting.shown(self.found) if self.vault is None else describe.error_line(
            self.vault, self.found.path, self.found.line, self.found.message, self.fix)


@dataclass
class Sorted:
    project: str
    agents: dict[str, list[Err]] = field(default_factory=dict)
    mohamed: list[Err] = field(default_factory=list)
    nobody: list[Err] = field(default_factory=list)
    problem: str = ""  # why the code wasn't looked at

    def of(self, role: str) -> list[Err]:
        return self.nobody if role == ORCHESTRATOR else self.agents.get(role, [])


def notes(session: Session) -> list[Err]:
    return [Err(f.vault, Found(f.path, f.line, f.check, f.message), f.fix) for f in lint.lint(session.registry, session.active)
            if f.severity == "error"]


_code: dict[str, tuple[str, list[Err], str]] = {}  # the last look at each project's code, and what it was a look at


def _state(session: Session) -> tuple[str, list[str]]:
    """(what the code is now, the files to look at): tracked ones as they're committed, since a fix starts from there."""
    git = lambda *a: linting.git(session.active_repo, *a)  # noqa: E731
    dirty = set(git("diff", "--name-only", "-z", "HEAD", "--", ":!vault").split("\0"))
    listing = git("ls-files", "-s", "-z", "--", ":!vault")
    names = [x.partition("\t")[2] for x in listing.split("\0") if x]
    key = hashlib.sha256(repr((listing, git("diff", "HEAD", "--", ":!vault"), linting.configured(session))).encode()).hexdigest()
    return key, [f for f in lintable(names) if f not in dirty and not policy.secret_match(f)]


def code(session: Session, runner: Callable[..., Any]) -> tuple[list[Err], str]:
    """The linter's errors in the whole checkout, looked at again only when the code changed. ★ Sandboxed. It never builds the
    project's environment: that's for the first plan, or approving one."""
    if not linting.configured(session):
        return [], ""
    if why := linting.missing(session):
        return [], why
    key, files = _state(session)
    was = _code.get(session.active)
    if was is None or was[0] != key:
        if not linting.built(session):
            return [], ""
        found, problem = linting.run_linter(session, runner, session.active_repo, files)
        was = _code[session.active] = (key, [Err(None, f) for f in found if f.error], problem or "")
    return was[1], was[2] and f"{linting.configured(session)[0]} couldn't run: {was[2]}"


def _owner(team: list[Role], project: str, e: Err) -> str | None:
    if e.vault is None:
        return next((r.slug for r in team if policy.path_matches(e.found.path, r.owns)), None)
    if e.vault != project or not e.found.path.startswith(AGENTS_NOTES):
        return None
    wrote = freenotes.last_writer(project, e.found.path)
    return wrote if wrote in {r.slug for r in team} else None


def sort_out(session: Session, errs: list[Err], problem: str = "") -> Sorted:
    """★ Every one of ``errs`` lands in exactly one place."""
    team = [r for r in roles.load(session) if not r.problems and r.slug != ORCHESTRATOR]
    out = Sorted(session.active, problem=problem)
    for e in errs:
        if (who := _owner(team, session.active, e)) is not None:
            out.agents.setdefault(who, []).append(e)
        elif e.vault is not None and not (e.vault == session.active and e.found.path.startswith(NOBODYS)):
            out.mohamed.append(e)
        else:
            out.nobody.append(e)
    return out


def look(session: Session, runner: Callable[..., Any]) -> Sorted:
    with activity.mohamed():  # he or his page is looking, not an agent
        in_code, problem = code(session, runner)
        return sort_out(session, notes(session) + in_code, problem)


def card(found: Sorted | None, slug: str, idle: bool) -> dict[str, Any]:
    """What one agent's card says about its errors. ``fix``: whether it can be told to fix them now."""
    if found is None:
        return {"text": describe.LINT_LOOKING, "lines": [], "fix": ""}
    mine = found.of(slug)
    extra = [found.problem] if slug == ORCHESTRATOR and found.problem else []
    lines = extra + [e.text for e in mine[:SHOWN]]
    if len(mine) > SHOWN:
        lines.append(describe.more_errors(len(mine) - SHOWN))
    text = describe.errors_nobodys(len(mine)) if slug == ORCHESTRATOR else describe.lint_state(len(mine), 0)
    return {"text": text or (describe.LINT_CANT if extra else ""), "lines": lines,
            "fix": describe.FIX if mine and idle and slug != ORCHESTRATOR else ""}


def digest(errs: list[Err]) -> str:
    return hashlib.sha256(repr(sorted((e.vault or "", *e.found.key) for e in errs)).encode()).hexdigest()


