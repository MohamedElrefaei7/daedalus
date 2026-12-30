"""Fix (commit 21a): an idle agent fixes the lint errors in its own files and notes, because Mohamed told it to.

★ Nothing starts by itself: only ``/fix`` does, on his click or on a card he clicked. ★ It's the coding loop with a narrower
rule: at most 2 tries and $0.05, in the agent's own copy, writing only the files with the errors. Code comes back as a
merge item; a note is edited in place, as any agent's note is (commit 19c). Decisions, plans, roles and shared practices are
never an agent's to fix.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from daedalus.app import describe
from daedalus.app.errors import Err
from daedalus.core import checks, freenotes, goals, planruns, roles, worktree
from daedalus.core.goals import Goal, GoalError
from daedalus.core.session import Session
from daedalus.sandbox.runner import settings

from . import ledger, linting
from . import loop as goal_loop

TRIES = 2
BUDGET_USD = 0.05
AT_ONCE = 20  # errors one fix takes on, whole files at a time; the rest wait for the next one
PREFIX = "fix-"


class FixError(goal_loop.GoalError):
    """Why nothing was started."""


# What there is -------------------------------------------------------------------------------------------

def state_of(project: str, slug: str) -> dict[str, Any] | None:
    """The run that made a copy, or None if no fix did."""
    if not slug.startswith(PREFIX):
        return None
    found = [goal_loop.load_state(p.stem) for p in sorted(goal_loop.runs_dir().glob(f"{slug}-*.json"))]
    return next((s for s in reversed(found) if s.get("goal") == "fix" and s["wt_slug"] == slug and s["project"] == project), None)


def all_open(project: str) -> list[dict[str, Any]]:
    """Every fix whose copy is still there."""
    return [s for slug in worktree.records(project) if (s := state_of(project, slug)) is not None]


def mergeable(session: Session, state: dict[str, Any] | None) -> bool:
    """★ Done, with code to merge, and not in main yet."""
    if state is None or not state["done"]:
        return False
    rec = worktree.records(state["project"]).get(state["wt_slug"])
    if rec is None or not Path(rec.path).is_dir():
        return False
    return worktree.unmerged(session.active_repo, rec)[0] > 0


@dataclass(frozen=True)
class Fix:
    """A finished fix, as ``closing.merge`` merges one."""

    id: str
    project: str
    branch: str
    wt_slug: str


def as_merge(state: dict[str, Any]) -> Fix:
    return Fix(state["run_id"], state["project"], state["branch"], state["wt_slug"])


# Starting -------------------------------------------------------------------------------------------------

def choose(errs: list[Err]) -> list[Err]:
    """At most ``AT_ONCE`` errors, but never part of a file: a file is right when none is left in it."""
    by_file: dict[tuple[str, str], list[Err]] = {}
    for e in errs:
        by_file.setdefault((e.vault or "", e.found.path), []).append(e)
    out: list[Err] = []
    for group in by_file.values():
        if out and len(out) + len(group) > AT_ONCE:
            continue
        out += group
    return out


def check_can_start(session: Session, who: str, errs: list[Err] | None = None, unchecked: str = "") -> roles.Role:
    """Why a fix can't start is a FixError. ``errs``: the agent's errors, or None when they weren't looked at. ``unchecked``: why
    none being found doesn't mean there are none."""
    if who == roles.ORCHESTRATOR:
        raise FixError("the orchestrator fixes nothing itself")
    try:
        role = roles.get(session, who)
    except roles.RoleError as e:
        raise FixError(str(e)) from None
    if any(r.status == "running" for r in planruns.runs(session.active)):
        raise FixError("a plan is running; fix this when it's finished")
    for s in all_open(session.active):
        if s["agent"] == role.slug and mergeable(session, s):
            raise FixError(f"{role.name}'s last fix, {s['wt_slug']}, waits to be merged first")
    if errs is not None and not errs and paused(session, role.slug) is None:
        raise FixError(f"nothing was found to fix, but not everything was checked. {describe.sentence(unchecked)}" if unchecked else
                       f"{role.name} has no lint errors to fix")
    return role


def paused(session: Session, who: str) -> dict[str, Any] | None:
    """A fix that was stopped in the middle (Stop, or a question): Fix goes on with it."""
    return next((s for s in all_open(session.active) if s["agent"] == who and s["status"] in ("paused", "running")), None)


def run(lo: goal_loop.Loop, session: Session, who: str, errs: list[Err], unchecked: str = "") -> dict[str, Any]:
    """``errs``: the agent's own, from ``app.errors``."""
    role = check_can_start(session, who, errs, unchecked)
    lo.check_red = lambda state: check(lo, state)
    state = paused(session, role.slug)
    if state is not None:
        if state["status"] == "running":  # its process died
            state["status"], state["pause"] = "paused", "asking" if state.get("asking") else "interrupted"
        return settle(session, lo, lo.continue_run(state))
    given = choose(errs)
    files = sorted({e.found.path for e in given if e.vault is None})
    argv = linting.configured(session) if files else ("lint",)
    n = 1
    while f"{PREFIX}{role.slug}{f'-{n}' if n > 1 else ''}" in worktree.records(session.active):
        n += 1
    slug = f"{PREFIX}{role.slug}{f'-{n}' if n > 1 else ''}"
    text = describe.fix_task([e.text for e in given])
    goal = Goal(f"fix:{role.slug}", slug, None, text, tuple(argv), TRIES, BUDGET_USD, 99, (), role.slug, files=tuple(files))
    rec = worktree.create(session, slug).record
    state = lo.new_state(goal, rec)
    state.update(goal="fix", asks="", goal_text=text, goal_link=f"[[agents/{role.slug}]]", resume_hint=f"/fix {role.slug}",
                 given=[{"vault": e.vault, "path": e.found.path, "text": e.text} for e in given])
    try:
        baseline = measure(lo, state) if files else empty()
    except BaseException:
        worktree.drop(session.registry, session.active, slug, force=True)  # nothing in it yet
        raise
    return settle(session, lo, lo.begin(state, baseline, ""))


def settle(session: Session, lo: goal_loop.Loop, state: dict[str, Any]) -> dict[str, Any]:
    """What a fix leaves: code to merge, or nothing. ★ A copy with anything unmerged in it is never removed."""
    slug = state["wt_slug"]
    if state["status"] == "paused":
        return state
    if mergeable(session, state):
        return state
    rec = worktree.get(session.active, slug)
    if worktree.unmerged(session.active_repo, rec) == (0, 0):
        worktree.drop(session.registry, session.active, slug)
    else:
        lo.ui.say(describe.fix_unfinished(slug), "yellow")
    return state


# The rule -------------------------------------------------------------------------------------------------

def empty(**more: Any) -> dict[str, Any]:
    return {"exit_code": None, "counts": None, "node_ids": [], "collection_errors": [], "test_files": [], "empty": True,
            "reason": "a fix is judged by lint and by the tests that passed before it", "argv": [], "dropped": [], **more}


def has_tests(session: Session) -> bool:
    return bool(settings(session).tests)


def measure(lo: goal_loop.Loop, state: dict[str, Any]) -> dict[str, Any]:
    """The whole suite's tests, and which of them pass, before anything is touched."""
    s, wt = lo.run_session(state), Path(state["wt_path"])
    if not has_tests(s):
        return empty()
    passing = lo.passing(s, wt)
    suite = lo.collect_suite(s, wt)
    if passing is None or suite["suite_error"]:
        raise GoalError("the test suite couldn't be run, so nothing could show that a fix breaks nothing. Nothing was started")
    return empty(test_files=list(goals.base_test_files(wt, state["base"])), passing=list(passing), **suite)


def check(lo: goal_loop.Loop, state: dict[str, Any]) -> tuple[list[goals.Guard], bool, str]:
    """★ Done when the errors it was given are gone, only its own files changed, every test is still there and passes, and no
    test checks less. (That it added none, and silenced none, is the loop's own lint guard.) Last: why there's no exit code."""
    s, wt = lo.run_session(state), Path(state["wt_path"])
    notes = {g["path"] for g in state["given"] if g["vault"]}
    left, problem = linting.run_linter(s, lo.runner, wt, [f for f in state["files"] or [] if (wt / f).is_file()])
    return judge(lo, state, [f for f in left if f.error] + [f for f in linting.note_errors(s) if f.path in notes], problem)


def judge(lo: goal_loop.Loop, state: dict[str, Any], left: list[Any], problem: str | None) -> tuple[list[goals.Guard], bool, str]:
    """The same, once it's known which of the errors are ``left``, or why nobody could tell (``problem``)."""
    s, wt, base, files = lo.run_session(state), Path(state["wt_path"]), state["base"], list(state["files"] or [])
    guards = [goals.Guard("fixed", not left and problem is None, "the errors it was given are gone" if not left and not problem else
                          f"the linter couldn't run: {problem}" if problem else
                          f"{len(left)} of its errors {'is' if len(left) == 1 else 'are'} still there: "
                          + "; ".join(linting.shown(f) for f in left[:5]))]
    if not files:
        return guards, False, describe.FIX_NOTES
    changed = {c.path: c for c in linting.changes(wt, base)}
    extra = sorted(p for p in changed if p not in files)
    guards.append(goals.Guard("only_its_files", not extra, "only the files with errors changed" if not extra else
                              f"it also changed {', '.join(extra)}"))
    baseline = goals.Baseline.from_dict(state["baseline"])
    if has_tests(s):
        suite = lo.collect_suite(s, wt)
        guards.append(goals.suite_guard(baseline, None if suite["suite_error"] else tuple(suite["suite_node_ids"]),
                                        tuple(suite["suite_collection_errors"]), wt))
        guards.append(goals.passing_guard(state["baseline"].get("passing"), lo.passing(s, wt)))
    weaker = [w for f in files if f in baseline.test_files for w in weakened(linting.at(wt, base, f) or "", (wt / f).read_text(
        "utf-8", errors="replace") if (wt / f).is_file() else "", f)]
    guards.append(goals.Guard("tests_kept", not weaker, "no test checks less than it did" if not weaker else "; ".join(weaker)))
    return guards, False, problem or describe.FIX_JUDGED


_CHECKS = re.compile(r"^(assert\w*|raises|warns|fail)$")
_OFF = re.compile(r"^(skip|skipif|skipTest|xfail|importorskip|expectedFailure|SkipTest)$")


def _tests(text: str) -> dict[str, Counter[str]]:
    """Each test in a file: how many checks it makes, and how many ways it can be turned off."""
    out: dict[str, Counter[str]] = {}

    def look(node: ast.AST, name: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = name
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = f"{name}.{child.name}" if name else child.name
            here = out.setdefault(inner, Counter())
            if isinstance(child, ast.Assert) and not isinstance(child.test, ast.Constant):
                here["checks"] += 1
            word = child.attr if isinstance(child, ast.Attribute) else child.id if isinstance(child, ast.Name) else ""
            here["checks"] += bool(_CHECKS.match(word))
            here["off"] += bool(_OFF.match(word))
            look(child, inner)

    look(ast.parse(text), "")
    return out


_WEB_CHECKS = re.compile(r"\b(?:expect|assert)\b\s*(?:\.\s*\w+\s*)*\(|\bthrow\s+new\b")
_WEB_OFF = re.compile(r"\.\s*(?:skip|skipIf|runIf|todo|fails|only)\b|\b(?:xit|xtest|xdescribe|fit|fdescribe)\s*\(|\b(?:skip|todo|only)\s*:\s*(?:true|[\"'])")
_WEB_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\"'`])//[^\n]*", re.S)


def _web_weakened(before: str, now: str, path: str) -> list[str]:
    """The same for a web test file, counted over the file: nothing here reads JavaScript, so a check that moved between tests isn't seen."""
    was, after = (_WEB_COMMENT.sub(" ", t) for t in (before, now))
    return [f"{path} {said}" for less, said in (
        (len(_WEB_CHECKS.findall(after)) < len(_WEB_CHECKS.findall(was)), "checks less than it did"),
        (len(_WEB_OFF.findall(after)) > len(_WEB_OFF.findall(was)), "has a test that's now left out")) if less]


def weakened(before: str, now: str, path: str) -> list[str]:
    """★ What a test file checks less of than before. One that didn't parse before can't be compared, and must parse now."""
    if checks.is_web_test(path):
        return _web_weakened(before, now, path)
    try:
        after = _tests(now)
    except SyntaxError:
        return [f"{path} doesn't parse"]
    try:
        was = _tests(before)
    except SyntaxError:
        return []
    return [f"{path}::{name or 'the file'} checks less than it did" for name, n in was.items()
            if after.get(name, Counter())["checks"] < n["checks"]] + \
           [f"{path}::{name or 'the file'} can now be skipped" for name, n in after.items()
            if n["off"] > was.get(name, Counter())["off"]]


# Its merge item -------------------------------------------------------------------------------------------------

def facts(session: Session, state: dict[str, Any]) -> list[str]:
    """What a finished fix holds, from its records."""
    given = state["given"]
    code = [g for g in given if not g["vault"]]
    stat = goals._git(state["wt_path"], "diff", "--stat", f"{state['base']}..HEAD").rstrip()
    tests, _ = goals.tests_modified(state["wt_path"], state["base"], state["baseline"].get("test_files", []))
    written = sorted({w.rel_path for w in freenotes.of_run(session.active, state["run_id"]) if not w.undone_at})
    last = state["iterations"][-1]
    return describe.fix_facts(code, stat, tests, written, len(state["iterations"]), ledger.spent(run_id=state["run_id"]),
                              [g["detail"] for g in last["guards"]], state.get("merge_problem"))


def record_problem(state: dict[str, Any], why: str) -> None:
    state["merge_problem"] = why
    goal_loop.save(state)


def of_item(ref: str | None) -> dict[str, Any] | None:
    try:
        state = goal_loop.load_state(ref or "")
    except GoalError:
        return None
    return state if state.get("goal") == "fix" else None

