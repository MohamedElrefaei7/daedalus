"""Bring up to date (commit 22c): an agent settles a finished plan's conflicts with main, so that it can go in.

★ It starts once by itself, when version control finds the clash (commit 25a), or with ``/update``, on his click or on a card he clicked.
It's the coding loop with a narrower rule: at most 2 tries and $0.05, in a fresh copy of the plan's branch with main merged in, conflicts and all, writing only the
files that conflict. ★ It's done when no conflict marker is left, every test from both sides is still there and passes, and lint
finds nothing that neither side had. Then the plan's branch moves to the result, and the plan waits to be merged as any other
does: main moves only by his Merge, which runs the whole suite again.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from daedalus.app import describe
from daedalus.core import codelint, goals, planruns, plans, roles, worktree
from daedalus.core.codelint import Found
from daedalus.core.goals import Goal, GoalError, Guard
from daedalus.core.planruns import PlanRun
from daedalus.core.session import Session

from . import fixes, linting
from . import loop as goal_loop

TRIES = 2
BUDGET_USD = 0.05
KIND = "update"
SUFFIX = "--update"  # ★ under the plan's own name, so its copy is the plan's: discarded with it, and never merged by itself
MARKERS = re.compile(r"^(?:<{7}|>{7}|\|{7})(?:\s|$)|^={7}\s*$")
DIFF_CHARS = 6_000  # of one side's change to one file


class UpdateError(GoalError):
    """Why nothing was started."""


# What there is --------------------------------------------------------------------------------------------------------

def states(run: PlanRun) -> list[dict[str, Any]]:
    """Every time this plan was brought up to date, or tried to be, oldest first."""
    return [s for s in goal_loop.all_runs(run.project) if s.get("goal") == KIND and s.get("for_run") == run.id]


def heads(session: Session, run: PlanRun) -> tuple[str, str]:
    """The commits that don't fit: (main's, the plan's)."""
    return worktree.checkout_head(session.active_repo), worktree.head_of(session.active_repo, run.branch)


def landed(run: PlanRun, head: str) -> dict[str, Any] | None:
    """The update that made ``head``, the plan branch's commit. ★ It's tested again before it's merged."""
    return next((s for s in reversed(states(run)) if s.get("landed") == head), None)


def paused(run: PlanRun) -> dict[str, Any] | None:
    """One that was stopped partway, or done with its result not on the plan's branch yet: pressing again goes on with it."""
    return next((s for s in reversed(states(run)) if Path(s["wt_path"]).is_dir() and not s.get("landed")
                 and (s["status"] in ("paused", "running") or s["done"])), None)


def failed(session: Session, run: PlanRun) -> dict[str, Any] | None:
    """The try that didn't work on this very conflict: the plan's commit, and main's code as it was then (the try's own logs
    are commits on main too). ★ A cap that stopped it says nothing about the work."""
    main, mine = heads(session, run)
    return next((s for s in reversed(states(run)) if s["status"] == "stopped" and not s["done"]
                 and s["stop_reason"] != goal_loop.DAILY_CAP and s["plan_head"] == mine
                 and not worktree.code_commits(session.active_repo, s["main"], main)), None)


def why_failed(state: dict[str, Any]) -> str:
    last = state["iterations"][-1] if state["iterations"] else None
    return describe.update_failed([g["detail"] for g in last["guards"] if not g["held"]] if last else [], state["stop_reason"])


def protected(pv: plans.PlanView) -> tuple[str, ...]:
    """What the plan said no task may touch. One that a task was given is that task's to change."""
    given = {f for t in pv.tasks for f in t.files}
    return tuple(sorted({p for t in pv.tasks for p in t.protected} - given))


def agent_for(session: Session, pv: plans.PlanView, files: tuple[str, ...]) -> roles.Role:
    """★ Who settles it: of the plan's agents, in its order, the first that owns one of the files."""
    team = roles.workers(session)
    mine = [team[a] for a in dict.fromkeys(t.agent for t in pv.tasks) if a in team]
    owner = next((r for r in mine if any(r.may_write(f) for f in files)), None)
    if owner is None:
        raise UpdateError(f"no agent of this plan that can work now owns {', '.join(files)}")
    return owner


def view_of(session: Session, run: PlanRun) -> plans.PlanView:
    rel = f"plans/{run.slug}-v{run.version}.md"
    try:
        return plans.view((session.active_vault / rel).read_text("utf-8"), rel)
    except OSError:
        raise UpdateError(f"the plan's note, {rel}, can't be read") from None


def find(session: Session, ref: str) -> PlanRun:
    slug, _, version = ref.rpartition("-v")
    found = [r for r in planruns.runs(session.active) if (r.slug, str(r.version)) == (slug, version)]
    if not found:
        raise UpdateError(f"{ref} isn't a plan that has run in {session.active}")
    return found[-1]


def check_can_start(session: Session, run: PlanRun) -> tuple[roles.Role, tuple[str, ...]]:
    """(who does it, the files that conflict). Why it can't start is an UpdateError."""
    from . import closing

    if run.status != "done" or run.closed:
        raise UpdateError("only a finished plan that isn't merged yet can be brought up to date")
    if any(r.status == "running" for r in planruns.runs(session.active)):
        raise UpdateError("a plan is running; do this when it's finished")
    files, unknown = closing.fits_main(session, run)
    if unknown:
        raise UpdateError(unknown)
    if not files:
        raise UpdateError("it fits with main as it is, so there's nothing to bring up to date")
    if (last := failed(session, run)) is not None:
        raise UpdateError(why_failed(last))
    return agent_for(session, view_of(session, run), files), files


def offer(session: Session, run: PlanRun) -> tuple[bool, str]:
    """(whether Bring up to date is there, why not or what's worth knowing), for a plan that conflicts."""
    if (last := failed(session, run)) is not None:
        return False, why_failed(last)
    if paused(run) is not None:
        return True, describe.UPDATE_STOPPED
    try:
        role, _ = check_can_start(session, run)
    except UpdateError as e:
        return False, describe.sentence(e)
    return True, describe.update_note(role.name, TRIES, BUDGET_USD)


# Doing it ----------------------------------------------------------------------------------------------------------------

def run(lo: goal_loop.Loop, session: Session, ref: str) -> dict[str, Any]:
    plan_run = find(session, ref)
    lo.check_red = lambda state: check(lo, state)
    lo.lint_of = lambda state: lint(lo, state)
    state = paused(plan_run)
    if state is not None:
        if state["done"]:
            return settle(session, plan_run, state)
        if state["status"] == "running":  # its process died
            state["status"], state["pause"] = "paused", "asking" if state.get("asking") else "interrupted"
        return settle(session, plan_run, lo.continue_run(state))
    role, _ = check_can_start(session, plan_run)
    pv = view_of(session, plan_run)
    main, mine = heads(session, plan_run)
    base = goal_loop._git(session.active_repo, "merge-base", main, mine).strip()
    n = 1
    while (slug := f"{plan_run.wt_slug}{SUFFIX}{f'-{n}' if n > 1 else ''}") in worktree.records(session.active):
        n += 1
    rec, files = worktree.create_conflicted(session, slug, mine, main)
    try:
        text = describe.update_task(pv.title or ref, [(f, side(session, base, main, f), side(session, base, mine, f)) for f in files])
        goal = Goal(f"update:{ref}", slug, None, text, ("pytest", "-q") if fixes.has_tests(session) else ("lint",), TRIES, BUDGET_USD, 99,
                    tuple(p for p in protected(pv) if p not in files), role.slug, files=files)
        state = lo.new_state(goal, rec, worktree.head_of(session.active_repo, rec.branch))
        state.update(goal=KIND, asks="", goal_text=text, goal_link=f"[[plans/{ref}]]", resume_hint=f"/update {ref}", for_run=plan_run.id,
                     plan_ref=ref, main=main, plan_head=mine, merge_base=base)
        baseline = measure(lo, state)
    except BaseException:
        worktree.drop(session.registry, session.active, slug, force=True)  # nothing in it that isn't on one of the two
        raise
    return settle(session, plan_run, lo.begin(state, baseline, ""))


def settle(session: Session, plan_run: PlanRun, state: dict[str, Any]) -> dict[str, Any]:
    """★ The result goes on the plan's branch, never on main: one merge of the two sides, with no marker in its history. A try
    that didn't work is kept in its copy, and the plan stays as it was."""
    if not state["done"]:
        return state
    repo = session.active_repo
    rec = worktree.get(session.active, state["wt_slug"])
    sha = worktree.join_sides(repo, worktree.head_of(repo, rec.branch), state["plan_head"], state["main"], plan_run.wt_slug)
    if not worktree.advance(plan_run.worktree_path, state["plan_head"], sha):
        state["done"], state["stop_reason"] = False, "plan_moved"
        goal_loop.save(state)
        raise UpdateError("the plan's branch changed while this was being done, so it stayed as it is. Bring it up to date again")
    state["landed"] = sha
    goal_loop.save(state)
    worktree.drop(session.registry, session.active, rec.slug, force=True)  # all of it is on the plan's branch now
    planruns.set_run(plan_run.id, "done", text=describe.update_suite(len(state["baseline"].get("passing") or [])), ended=True)
    return state


# The rule --------------------------------------------------------------------------------------------------------------------

def side(session: Session, base: str, head: str, path: str) -> str:
    """What one side changed in a file since the two parted."""
    text = goal_loop._git(session.active_repo, "diff", "--no-color", "--no-renames", base, head, "--", path)
    header, at, hunks = text.partition("\n@@")
    text = (f"@@{hunks}" if at else header).rstrip()  # with no hunk (a binary file), git's own words
    return text if len(text) <= DIFF_CHARS else f"{text[:DIFF_CHARS]}\n… cut: {len(text) - DIFF_CHARS:,} more characters"


def measure(lo: goal_loop.Loop, state: dict[str, Any]) -> dict[str, Any]:
    """★ What each side has, looked at apart: its tests, which of them pass, and what the linter says about the files. A test
    that one side removed on purpose isn't one of its tests any more, so nothing asks for it back."""
    s = lo.session
    seen = {}
    for name in ("merge_base", "main", "plan_head"):
        with linting.at_commit(s, state[name]) as tmp:
            here = replace(s, worktree=tmp)
            found, problem = linting.run_linter(s, lo.runner, tmp, codelint.lintable(f for f in state["files"] if (tmp / f).is_file()))
            suite = lo.collect_suite(here, tmp) if fixes.has_tests(s) else None
            passing = lo.passing(here, tmp) if suite is not None and name != "merge_base" else ()
            if suite is not None and name != "merge_base" and (suite["suite_error"] or passing is None):
                raise UpdateError("the test suite couldn't be run on both sides, so nothing could show that each side's tests are kept. "
                                  "Nothing was started")
            seen[name] = {"tests": set((suite or {}).get("suite_node_ids", [])), "errors": set((suite or {}).get("suite_collection_errors", [])),
                          "passing": set(passing or ()), "lint": found, "problem": problem}
    base, main, mine = seen["merge_base"], seen["main"], seen["plan_head"]
    gone = base["tests"] - (main["tests"] & mine["tests"])
    had = main["lint"] + codelint.added(mine["lint"], base["lint"], {}, {})
    state["sides"] = {"main": sorted(main["tests"] - gone), "plan": sorted(mine["tests"] - gone),
                      "lint": [[f.path, f.line, f.code, f.message, f.error] for f in had],
                      "lint_problem": main["problem"] or mine["problem"]}
    tests = [f for f in state["files"] if roles.is_test_file(f)]
    return fixes.empty(reason="bringing a plan up to date is judged by both sides' tests and by lint", test_files=tests,
                       passing=sorted((main["passing"] | mine["passing"]) - gone), suite_error=None,
                       suite_node_ids=sorted((main["tests"] | mine["tests"]) - gone),
                       suite_collection_errors=sorted(main["errors"] | mine["errors"]))


def lint(lo: goal_loop.Loop, state: dict[str, Any]) -> linting.Result:
    """★ New means that neither side had it: a finding, a silenced one, or a changed setting."""
    s, wt, sides = lo.session, Path(state["wt_path"]), state["sides"]
    argv = linting.configured(s)
    result = linting.Result(" ".join(argv) or None)
    if not argv:
        return result
    here = [f for f in state["files"] if (wt / f).is_file()]
    found, result.problem = linting.run_linter(s, lo.runner, wt, codelint.lintable(here))
    result.broken_before = result.problem is not None and sides["lint_problem"] is not None
    new = codelint.added(found, [Found(*f) for f in sides["lint"]], {}, {})
    hidden = []
    for head in (state["main"], state["plan_head"]):
        one = []
        for c in linting.changes(wt, head):
            if c.path in here:
                one += codelint.silenced(c.path, c.hunks, "")
                if codelint.is_settings_file(c.path):
                    one += codelint.loosened(c.path, linting.at(wt, head, c.old), (wt / c.path).read_text("utf-8", errors="replace"), "", None)
        hidden.append(one)
    both = Counter(f.key for f in hidden[0]) & Counter(f.key for f in hidden[1])
    result.new = [f for f in new if f.error] + [f for f in hidden[1] if both[f.key] > 0]
    result.warnings = [f for f in new if not f.error]
    return result


def markers(wt: Path, sides: tuple[str, ...], files: list[str]) -> list[str]:
    """``path:line`` of every conflict marker left. A line that one side has as it is (a heading's underline) isn't one."""
    out = []
    for f in files:
        if not (wt / f).is_file():
            continue
        theirs = {ln.rstrip() for head in sides for ln in (linting.at(wt, head, f) or "").splitlines() if MARKERS.match(ln)}
        out += [f"{f}:{n}" for n, ln in enumerate((wt / f).read_text("utf-8", errors="replace").splitlines(), 1)
                if MARKERS.match(ln) and ln.rstrip() not in theirs]
    return out


def check(lo: goal_loop.Loop, state: dict[str, Any]) -> tuple[list[Guard], bool, str]:
    s, wt, files = lo.run_session(state), Path(state["wt_path"]), list(state["files"])
    both = (state["main"], state["plan_head"])
    left = markers(wt, both, files)
    guards = [Guard("no_markers", not left, "no conflict marker is left" if not left else f"conflict markers are left at {', '.join(left[:10])}")]
    extra = sorted({p for c in linting.changes(wt, state["base"]) for p in (c.path, c.old) if p and p not in files})
    guards.append(Guard("only_its_files", not extra, "only the files that conflicted changed" if not extra else f"it also changed {', '.join(extra)}"))
    touched = goals.protected_changes(wt, state["base"], tuple(state["protected"]))
    guards.append(Guard("protected", not touched, "no protected path changed" if not touched else f"protected paths changed: {', '.join(touched)}"))
    baseline = goals.Baseline.from_dict(state["baseline"])
    if fixes.has_tests(s):
        suite = lo.collect_suite(s, wt)
        now = set(suite["suite_node_ids"])
        gone = [f"{who}'s {t}" for who, key in (("main", "main"), ("the plan", "plan")) for t in state["sides"][key]
                if t not in now and (key == "main" or t not in state["sides"]["main"])]
        broken = sorted(set(suite["suite_collection_errors"]) - set(baseline.suite_collection_errors))
        held = not gone and not broken and not suite["suite_error"]
        guards.append(Guard("both_sides", held, "every test from both sides is still there" if held else
                            "the tests couldn't be listed" if suite["suite_error"] else
                            f"{len(gone)} of the two sides' tests {'is' if len(gone) == 1 else 'are'} gone: {', '.join(gone[:10])}" if gone else
                            f"tests can't be read in {', '.join(broken)}"))
        guards.append(goals.passing_guard(state["baseline"].get("passing"), lo.passing(s, wt)))
    weaker = [w for f in state["baseline"]["test_files"] for w in dropped_checks(
        f, linting.at(wt, state["merge_base"], f), [linting.at(wt, head, f) for head in both],
        (wt / f).read_text("utf-8", errors="replace") if (wt / f).is_file() else "")]
    guards.append(Guard("tests_kept", not weaker, "no test checks less than it did" if not weaker else "; ".join(weaker)))
    return guards, False, describe.UPDATE_JUDGED


def dropped_checks(path: str, base: str | None, sides: list[str | None], now: str) -> list[str]:
    """★ Which tests check less than on either side that has them. One that a side removed on purpose isn't asked for."""
    def read(text: str | None) -> dict[str, Counter[str]] | None:
        try:
            return fixes._tests(text or "")
        except SyntaxError:
            return None

    after = read(now)
    if after is None:
        return [f"{path} doesn't parse"]
    before, had = [t for t in map(read, sides) if t is not None], read(base) or {}
    out = []
    for name in dict.fromkeys(n for t in before for n in t):
        have = [t[name] for t in before if name in t]
        if len(have) < len(before) and name in had:
            continue
        got = after.get(name, Counter())
        if got["checks"] < min(h["checks"] for h in have):
            out.append(f"{path}::{name or 'the file'} checks less than it did")
        if got["off"] > max(h["off"] for h in have):
            out.append(f"{path}::{name or 'the file'} can now be skipped")
    return out


# What it left, for the merge item ----------------------------------------------------------------------------------------------

def facts(session: Session, run: PlanRun) -> list[str]:
    """★ For each file that conflicted: what main changed, what the plan changed, and how it is now. From git, not from the agent."""
    head = worktree.head_of(session.active_repo, run.branch)
    state = landed(run, head)
    if state is None:
        return []
    names = {r.slug: r.name for r in roles.load(session)}
    out = [describe.updated(names.get(state["agent"], state["agent"]), state["files"], len(state["iterations"]))]
    for f in state["files"]:
        out += describe.update_sides(f, side(session, state["merge_base"], state["main"], f), side(session, state["merge_base"], state["plan_head"], f),
                                     side(session, state["merge_base"], head, f))
    return out
