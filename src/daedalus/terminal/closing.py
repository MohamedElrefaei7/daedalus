"""What happens to a plan's work in the end (commit 20b): merged into main, discarded, and its copies cleaned up.

★ main moves only by Mohamed's click, and only onto something that was tested. If main got code since the plan was tested,
the two are put together in a temporary copy and the whole suite runs there first.
★ Nothing unmerged is ever removed by itself. Cleaning up removes a copy only when everything in it is already in main;
any other copy is reported. Only Mohamed's discard, with the plan's name typed, throws work away.
"""

from __future__ import annotations

import fcntl
import re
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any

from daedalus.app import describe
from daedalus.core import messages, planruns, queue, worktree
from daedalus.core.planruns import PlanRun, RunError
from daedalus.core.session import Session
from daedalus.sandbox.runner import run as sandbox_run

from . import fixes, suite, uptodate
from .linting import LINT_PREFIX
from .planrun import COUNTERFACTUAL_PREFIX, FINAL_OUTPUT_CHARS

MERGE_PREFIX = "merge-"
_FAILED = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.M)


@contextmanager
def _one_merge() -> Iterator[bool]:
    """Whether this is the only merge being tested on this machine. An OS lock: a crash lets go of it."""
    queue.STATE_ROOT.mkdir(parents=True, exist_ok=True)
    with (queue.STATE_ROOT / "merge.lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


# Merging ------------------------------------------------------------------------------------------------------------

def main_moved(session: Session, run: "PlanRun | fixes.Fix") -> int:
    """How many commits main has that the plan's branch was never tested with. ★ Notes don't count: only code does."""
    return worktree.code_commits(session.active_repo, run.branch, "HEAD")


def fits_main(session: Session, run: "PlanRun | fixes.Fix") -> tuple[tuple[str, ...], str]:
    """★ ``(the files that conflict with main as it is now, why that couldn't be checked)``. It's asked every time a finished plan
    is shown, so "Ready to merge" is never said about work that conflicts."""
    repo = session.active_repo
    try:
        return worktree.conflicts(repo, worktree.checkout_head(repo), worktree.head_of(repo, run.branch)), ""
    except (worktree.WorktreeError, subprocess.SubprocessError, OSError) as e:
        return (), describe.sentence(e)


def merge(session: Session, run: "PlanRun | fixes.Fix", runner: Any = None, say: Callable[[str], None] = lambda _t: None) -> str:
    """Merge a plan's branch into main, and return the merge's sha. ★ If main has code the branch doesn't, the full suite
    passes on the two together first, and main moves only if nobody else changed its code meanwhile. When they don't fit,
    main stays as it is: a plan whose tests fail with it needs revision, and one that conflicts stays done, and says so."""
    repo, registry = session.active_repo, session.registry
    with _one_merge() as only:
        if not only:
            raise RunError(describe.MERGE_BUSY)
        worktree.check_merge(registry, session.active, run.wt_slug)
        main, mine = worktree.checkout_head(repo), worktree.head_of(repo, run.branch)
        settled = not isinstance(run, fixes.Fix) and uptodate.landed(run, mine) is not None  # ★ an agent settled its conflicts
        if worktree.code_commits(repo, mine, main) or settled:
            say(describe.MERGE_SETTLED if settled else describe.MERGE_TESTING)
            if not isinstance(run, fixes.Fix) or fixes.has_tests(session):
                _test_together(session, run, main, mine, runner or sandbox_run, again=settled)
        return worktree.merge(registry, session.active, run.wt_slug, since=main, head=mine)


def _test_together(session: Session, run: "PlanRun | fixes.Fix", main: str, mine: str, runner: Any, again: bool) -> None:
    try:
        with worktree.trial_merge(session.active_repo, run.project, main, mine, run.wt_slug, MERGE_PREFIX) as trial:
            result = suite.run(replace(session, worktree=trial.path), trial.path, runner, again=again).result
    except worktree.MergeConflict as e:
        raise RunError(describe.merge_conflicts(e.files)) from None  # nothing about the plan itself failed
    if result.timed_out:  # nothing was learned about the plan, so it stays as it is
        raise RunError(describe.MERGE_TIMED_OUT)
    if result.exit_code != 0:
        output = result.stdout_tail + ("\n" + result.stderr_tail if result.stderr_tail.strip() else "")
        failed = list(dict.fromkeys(_FAILED.findall(result.stdout_tail)))
        _needs_revision(run, describe.merge_breaks(failed, result.exit_code), output[-FINAL_OUTPUT_CHARS:])


def _needs_revision(run: "PlanRun | fixes.Fix", why: str, output: str) -> None:
    if isinstance(run, fixes.Fix):  # it stays in his list, saying so
        fixes.record_problem(fixes.of_item(run.id), why)
        raise RunError(why)
    if run.status == "done":  # an unfinished one keeps the reason it stopped for
        planruns.set_run(run.id, "failed", reason="needs_revision", text=why, final_output=output or None)
    raise RunError(why)


# What's left --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Copy:
    """One of the copies agents work in: what in it isn't in main."""

    slug: str
    branch: str
    commits: int
    files: int
    plan: str | None  # <slug>-v<N>, or None when no plan made it

    @property
    def unsaved(self) -> bool:
        return bool(self.commits or self.files)


def _copy(session: Session, slug: str, rec: worktree.Record, plan: str | None) -> Copy:
    return Copy(slug, rec.branch, *worktree.unmerged(session.active_repo, rec), plan)


def copies(session: Session, run: PlanRun) -> list[Copy]:
    """A plan's own copy and every one its tasks left, the tasks' first."""
    ref = f"{run.slug}-v{run.version}"
    found = [(s, r) for s, r in worktree.records(session.active).items() if s == run.wt_slug or s.startswith(f"{run.wt_slug}--")]
    return [_copy(session, s, r, ref) for s, r in sorted(found, key=lambda x: (x[0] == run.wt_slug, x[0]))]


def discard(session: Session, run: PlanRun, force: bool = False) -> list[Copy]:
    """★ Mohamed throws a plan's work away: its branch and every copy its tasks left. Work that isn't in main goes only
    with ``force``, which the page sends only after the plan's name was typed."""
    if run.status == "running":
        raise RunError(describe.DISCARD_RUNNING)
    mine = copies(session, run)
    if lost := [c for c in mine if c.unsaved]:
        if not force:
            raise RunError(describe.discard_refused(f"{run.slug}-v{run.version}", [describe.copy_line(c) for c in lost], run.wt_slug))
    mine = [c for c in mine if worktree.drop(session.registry, session.active, c.slug, force=force) is not None]  # one pressed twice is said once
    if not run.closed:
        planruns.set_run(run.id, "failed", reason="needs_revision", text=describe.DISCARDED)
        for t in planruns.tasks(run.id):
            if t.run_id and not t.finished:
                messages.close_run(t.run_id)
    return mine


def _unneeded(session: Session, run: PlanRun | None = None) -> Iterator[tuple[Copy, bool]]:
    """Every copy that no open plan needs, and whether a plan made it. ``run``: just that plan's."""
    live = {r.wt_slug: r for r in planruns.runs(session.active)}
    records = worktree.records(session.active)
    for slug, rec in records.items():
        owner = slug if slug in live else slug.rpartition("--")[0]
        owned = live.get(owner)
        if run is not None and (owned is None or owned.id != run.id):
            continue
        if owned is not None and not owned.closed and (owned.status == "running" or owner in records):
            continue  # its plan can still go on, or be merged
        yield (_copy(session, slug, rec, f"{owned.slug}-v{owned.version}" if owned is not None else None),
               owned is not None or slug.startswith("plan-"))


def tidy(session: Session, run: PlanRun | None = None, busy: str | None = None) -> tuple[list[Copy], list[Copy]]:
    """Remove the copies nobody needs any more: ``(removed, kept)``. ★ Only those whose plan is merged or discarded, or that
    no plan made any more, and only when nothing in them is missing from main. ``busy``: the copy Mohamed is coding in."""
    removed, kept = [], []
    for c, planned in _unneeded(session, run):
        # ★ one that isn't from a plan is somebody's: Mohamed's own (/wt new), or a goal's. It's only ever named.
        if c.unsaved or c.slug == busy or not planned:
            kept.append(c)
            continue
        if worktree.drop(session.registry, session.active, c.slug) is not None:  # else another window removed it, and said so
            removed.append(c)
    return removed, kept


def leftovers(session: Session) -> list[Copy]:
    """What cleaning up would keep, for the Plans page. It only looks."""
    waiting = {s["wt_slug"] for s in fixes.all_open(session.active) if fixes.mergeable(session, s) or s["status"] == "paused"}
    return [c for c, planned in _unneeded(session) if (c.unsaved or not planned) and c.slug not in waiting]


def sweep(session: Session) -> None:
    """At startup: the temporary copies a killed check left. They only ever hold what's on a branch already."""
    if any(r.status == "running" for r in planruns.runs(session.active)):
        return
    with _one_merge() as only:
        if only:
            worktree.sweep_temporary(session.active_repo, session.active,
                                     (MERGE_PREFIX, worktree.JOIN_PREFIX, COUNTERFACTUAL_PREFIX, LINT_PREFIX))
