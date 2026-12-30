"""Whose lint errors are whose (commit 21a): each one in exactly one place, so none is shown nowhere.

* In a file a role ``owns``, or in a concept or component note that role wrote last: that agent's card.
* In what only Mohamed changes (decisions, plans, roles, goals, shared practices, ...): one item in his list.
* Everything else: the orchestrator's card.

★ It only reads. Nothing here starts a fix (``terminal.fixes`` does, on his click).

★ There are three answers (commit 22a): clean, some errors, or **not checked**, with why. No errors found by a check that didn't
run is never "clean".
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from daedalus.core import activity, codelint, freenotes, lint, policy, roles
from daedalus.core.codelint import Found
from daedalus.core.roles import ORCHESTRATOR, Role
from daedalus.core.session import Session
from daedalus.sandbox.config import FILENAME, SandboxConfigError, load_config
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
    problem: str = ""  # ★ why the code wasn't checked, for everyone who asks: "" only when it was
    can_check: bool = False  # building the project's environment would let it be checked
    skipped: dict[str, list[str]] = field(default_factory=dict)  # role -> its files that were left out of the check, with why

    def of(self, role: str) -> list[Err]:
        return self.nobody if role == ORCHESTRATOR else self.agents.get(role, [])

    def not_checked(self, role: str) -> str:
        """Why "no errors" can't be said for this role, or ""."""
        return self.problem or "; ".join(self.skipped.get(role, []))


def notes(session: Session) -> list[Err]:
    return [Err(f.vault, Found(f.path, f.line, f.check, f.message), f.fix) for f in lint.lint(session.registry, session.active)
            if f.severity == "error"]


@dataclass(frozen=True)
class Code:
    errors: list[Err]
    problem: str = ""
    can_check: bool = False
    skipped: tuple[tuple[str, str], ...] = ()  # (a lintable file that was left out, why)


_code: dict[tuple[str, str], tuple[str, list[Err], str]] = {}  # (project, repo) -> the last look at its code, and what it was a look at


def _state(session: Session) -> tuple[str, list[str], tuple[tuple[str, str], ...]]:
    """(what the code is now, the files to look at, the ones left out): tracked ones as they're committed, since a fix starts from
    there."""
    git = lambda *a: linting.git(session.active_repo, *a)  # noqa: E731
    dirty = set(git("diff", "--name-only", "-z", "HEAD", "--", ":!vault").split("\0"))
    listing = git("ls-files", "-s", "-z", "--", ":!vault")
    names = [x.partition("\t")[2] for x in listing.split("\0") if x]
    key = hashlib.sha256(repr((listing, git("diff", "HEAD", "--", ":!vault"), linting.configured(session))).encode()).hexdigest()
    left = {f: describe.ON_SECRETS_LIST if policy.secret_match(f) else describe.not_committed(f) for f in linting.covered(session, names)
            if policy.secret_match(f) or f in dirty}
    return key, [f for f in linting.covered(session, names) if f not in left], tuple(left.items())


def code(session: Session, runner: Callable[..., Any]) -> Code:
    """The linter's errors in the whole checkout, looked at again only when the code changed. ★ Sandboxed. ★ When it couldn't look,
    it says why. It never builds the project's environment: that's for the first plan, approving one, or "Check now"."""
    if not (session.active_repo / FILENAME).is_file():
        return Code([], describe.NO_LINTER)
    try:
        load_config(session.active_repo)
    except SandboxConfigError as e:
        return Code([], describe.one_line(str(e), 300))
    looks = linting.linters(session)
    if not looks:
        return Code([], describe.NO_LINTER)
    argv = next((c.argv for c in looks if not linting.of_the_page(c)), ())
    if not argv:
        return Code([], describe.PAGE_LINT_LATER)
    if why := linting.missing(session):
        return Code([], why)
    key, files, skipped = _state(session)
    at = (session.active, str(session.active_repo))
    was = _code.get(at)
    if was is None or was[0] != key:
        if not linting.built(session):
            return Code([], describe.NOT_BUILT, can_check=(session.active_repo / "uv.lock").is_file())
        found, problem = linting.run_linter(session, runner, session.active_repo, files)
        was = _code[at] = (key, [Err(None, f) for f in found if f.error], problem or "")
    if was[2]:
        return Code([], f"{argv[0]} couldn't run: {was[2]}", can_check=True)
    return Code(was[1], skipped=(*skipped, *((f, describe.PAGE_LINT_LATER) for f in files if not f.endswith(codelint.suffixes(argv[0])))))


def check_now(session: Session, runner: Callable[..., Any], spawn: Callable[..., Any]) -> Sorted:
    """His "Check now": the environment is built if it's missing, and what an earlier look said is forgotten."""
    from daedalus.sandbox import venv as venvs

    if any(not linting.of_the_page(c) for c in linting.linters(session)):
        venvs.ensure_venv(session.active, session.active_repo, spawn)
    _code.pop((session.active, str(session.active_repo)), None)
    return look(session, runner)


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
        in_code = code(session, runner)
        out = sort_out(session, notes(session) + in_code.errors, in_code.problem)
        out.can_check = in_code.can_check
        team = [r for r in roles.load(session) if not r.problems and r.slug != ORCHESTRATOR]
        for f, why in in_code.skipped:
            out.skipped.setdefault(_owner(team, session.active, Err(None, Found(f, None, "", ""))) or ORCHESTRATOR, []).append(why)
        return out


def card(found: Sorted | None, slug: str, idle: bool, to_merge: str = "") -> dict[str, Any]:
    """What one agent's card says about its errors. ``fix``: whether it can be told to fix them now. ``to_merge``: the item its last
    fix waits in, if it does: ★ the errors are fixed in there, so Fix isn't offered until it's merged or thrown away."""
    waits = {"merge": describe.FIX_TO_MERGE if to_merge else "", "item": to_merge}
    if found is None:
        return {"text": describe.LINT_LOOKING, "lines": [], "fix": "", "check": "", **waits}
    mine, skipped = found.of(slug), found.skipped.get(slug, [])
    lines = [describe.sentence(found.problem)] if found.problem else [f"{s}." for s in dict.fromkeys(skipped[:SHOWN])]
    lines += [e.text for e in mine[:SHOWN]]
    if len(mine) > SHOWN:
        lines.append(describe.more_errors(len(mine) - SHOWN))
    text = describe.lint_state(len(mine), bool(found.problem), len(skipped), slug == ORCHESTRATOR)
    return {"text": text, "lines": lines, "fix": describe.FIX if mine and idle and slug != ORCHESTRATOR and not to_merge else "",
            "check": describe.CHECK_NOW if found.problem and found.can_check else "", **waits}


def digest(errs: list[Err]) -> str:
    return hashlib.sha256(repr(sorted((e.vault or "", *e.found.key) for e in errs)).encode()).hexdigest()


