"""Lint on a plan's finished code, after its last task (commit 23.0).

Each task's own files are linted while it works, and that isn't enough. A test that imports a module nobody has written yet is
sorted as if the module were someone else's; the task that writes the module never touches the test, so nothing looked at it
again, and three import-order errors reached main.

★ So once every task is done, every file the plan changed is linted once more, on the final code, against where the plan started.
What's left goes back to the agent whose task owns the file: one short run, held to Fix's own rules, on the plan's branch only.
★ What's still left is kept, and the merge item shows it. It never stops the plan: Mohamed decides.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from daedalus.app import describe
from daedalus.core import activity, goals, messages, planruns, plans, roles, worktree
from daedalus.core.codelint import Found
from daedalus.core.goals import Goal, GoalError
from daedalus.core.planruns import PlanRun
from daedalus.core.session import Session
from daedalus.sandbox.exec import stop_asked

from . import fixes, linting
from . import loop as goal_loop

if TYPE_CHECKING:
    from .planrun import PlanRunner

SUFFIX = "--lint-"  # like a task's copy, so discarding a plan takes it too


@dataclass(frozen=True)
class Left:
    """What lint finds that the plan added, or why nobody knows."""

    found: tuple[Found, ...] = ()
    problem: str | None = None


def look(session: Session, run: PlanRun, tasks: list[Goal], runner: Any, wt: Path | None = None) -> Left:
    """Every file the plan changed, as it is in ``wt`` (default: the plan's branch), against where the plan parted from main. A
    suppression a task was told to write, word for word, stays allowed."""
    repo, wt = session.active_repo, wt or Path(run.worktree_path)
    base = worktree.merge_base(repo, worktree.checkout_head(repo), worktree.head_of(repo, run.branch))
    asks = "\n".join(t.asks for t in tasks)
    files = [f for t in tasks for f in t.files or ()]
    got = linting.check(session, wt, base, runner, asks=asks, files=files)
    return Left(tuple(got.new), got.problem)


def owner(tasks: list[Goal], path: str) -> str | None:
    """★ The agent whose task was given the file: the last one, if several were."""
    return next((t.agent for t in reversed(tasks) if any(plans._overlaps(path.casefold(), {f.rstrip("/").casefold()}) for f in t.files or ())),
                None)


def finish(pr: "PlanRunner", run: PlanRun, tasks: list[Goal]) -> None:
    """The whole step: look, send back what's left, look again, and keep what it says. Every task is done by now, so nothing else
    is writing to the plan's branch."""
    session = pr.session
    if not linting.configured(session):
        return
    pr.ui.say(describe.LAST_LINT, "bold")
    with activity.acting(roles.ORCHESTRATOR, session, plan_run=run.id):
        left = look(session, run, tasks, pr.loop.runner)
    had, by = len(left.found), {}
    for f in left.found:
        if (who := owner(tasks, f.path)) is not None:
            by.setdefault(who, []).append(f)
    for who, found in by.items():
        _send_back(pr, run, tasks, who, found)
        if stop_asked():
            raise KeyboardInterrupt
    if by:
        with activity.acting(roles.ORCHESTRATOR, session, plan_run=run.id):
            left = look(session, run, tasks, pr.loop.runner)
    planruns.set_lint(run.id, had, [linting.shown(f) for f in left.found], left.problem)
    for line in describe.last_lint_facts(planruns.lint_of(run.id)):
        pr.ui.say(line, "yellow" if left.found or left.problem else "green")


def _send_back(pr: "PlanRunner", run: PlanRun, tasks: list[Goal], who: str, found: list[Found]) -> None:
    """One agent fixes what lint found in its files, in a copy of the plan's branch. ★ Only work that Fix would call done joins the
    branch; anything else is thrown away with the copy, and the errors stay on the merge item."""
    from .planrun import ROOM_TO_GO_ON, room_today

    session, repo = pr.session, pr.session.active_repo
    if who not in roles.workers(session) or room_today(pr.cfg) < ROOM_TO_GO_ON:
        return
    files, slug = sorted({f.path for f in found}), f"{run.wt_slug}{SUFFIX}{who}"
    if slug in worktree.records(session.active):  # one a stop left: it never joined
        worktree.drop(session.registry, session.active, slug, force=True)
    head = worktree.head_of(repo, run.branch)
    rec = worktree.create(session, slug, start=run.branch).record
    try:
        text = describe.last_lint_task([linting.shown(f) for f in found])
        goal = Goal(f"lint:{run.slug}-v{run.version}", slug, None, text, tuple(linting.configured(session)), fixes.TRIES, fixes.BUDGET_USD, 99,
                    (), who, files=tuple(files))
        lo = pr._new_loop(pr.ui)
        lo.join = lo.judge = lo.after_check = lo.after_iteration = lo.verify_satisfied = None
        lo.check_red = lambda state: _check(lo, run, tasks, state)
        if pr.orchestrator is not None:
            lo.orchestrate = lambda m: pr.orchestrator.settle(m, stop_asked)
        state = lo.new_state(goal, rec, base=head)
        state.update(goal="fix", asks="\n".join(t.asks for t in tasks), goal_text=text, plan_run=run.id, resume_hint=f"/run {run.slug}-v{run.version}",
                     goal_link=f"[[plans/{run.slug}-v{run.version}]]", given=[{"vault": None, "path": f.path, "text": linting.shown(f)} for f in found])
        try:
            state = lo.begin(state, fixes.measure(lo, state), "")
        except GoalError as e:
            pr.ui.say(str(e), "yellow")
            return
        if state["done"]:
            worktree.advance(run.worktree_path, head, worktree.head_of(repo, rec.branch))
        else:
            messages.close_run(state["run_id"])  # nobody goes on with it, so nobody waits for an answer
    finally:
        worktree.drop(session.registry, session.active, slug, force=True)


def _check(lo: goal_loop.Loop, run: PlanRun, tasks: list[Goal], state: dict[str, Any]) -> tuple[list[goals.Guard], bool, str]:
    """Fix's rules, except that what has to be gone is what the plan added: an error that was in the file before it is nobody's."""
    left = look(lo.session, run, tasks, lo.runner, Path(state["wt_path"]))
    return fixes.judge(lo, state, [f for f in left.found if f.path in state["files"]], left.problem)


__all__ = ["Left", "finish", "look", "owner"]
