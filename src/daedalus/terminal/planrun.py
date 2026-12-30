"""/run <plan>: an approved plan's tasks, several at once, each by its agent in its own copy of the plan's branch.

★ One branch per plan, agent/plan-<slug>-v<N>, cut from your checkout's HEAD by the first /run. Each task gets its own
worktree and branch, agent/plan-<slug>-v<N>--<task>, cut from the plan's branch when the task starts, and when it's done
its work joins the plan's branch by itself (``join``): checked together with the others' first, one task at a time.
Only you merge the plan's branch into main (/wt merge).

``schedule`` decides what runs when. ★ Only an approved plan runs: goals.load accepts the provenance
plan:<change_id>#<task id> only when the proposal row is applied and the note in plans/ is accepted.

Before each task (its start, not a resume):
  0. The daily cap: if today has no room left for a call or two, stop with daily_cap. Each call is checked again before it's sent.
     That isn't a failure.
  1. Preflight: every protected path exists, and every test file the red test names exists (or this task writes it).
  2. done_when passes rule 7, including the venv pin.
  3. The red test runs, sandboxed; if it already passes, stop with preflight: a task whose test is green before it
     starts has no honest done-condition.
  4. ★ The baseline is measured and STORED in plan_tasks before the first iteration. A resume uses the stored one.

Then the coding loop runs the task. ★ A task that doesn't finish stops only what waits for it. question, checkin,
daily_cap and interrupted are resumable (/run again); the rest are failures, and when nothing can go on the run ends
needs_revision: Claude reads it (read_runs) and revises the plan.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import secrets
import shutil
import subprocess
import threading
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from daedalus.app import describe
from daedalus.core import activity, goals, messages, needs, planruns, plans, queue, rework, roles, worktree
from daedalus.core.goals import Goal, GoalError
from daedalus.core.planruns import PlanRun, PlanTask, RunError
from daedalus.core.policy import PolicyError, check_argv
from daedalus.core.session import Session
from daedalus.sandbox import adding, approved, packages
from daedalus.sandbox import venv as venvs
from daedalus.sandbox.config import max_agents
from daedalus.sandbox.errors import SandboxError
from daedalus.sandbox.exec import stop_asked

from . import checkup, followed, lastlint, ledger, linting
from . import loop as goal_loop
from . import schedule, suite

MAX_READ_RUNS_CHARS = 12_000
FINAL_OUTPUT_CHARS = 4_000  # of the failing full suite's output, kept for read_runs
COUNTERFACTUAL_PREFIX = "cf-"
ROOM_TO_GO_ON = 0.02  # ★ dollars left today for a task to start or go on: a call or two, never its whole budget (commit 22g)
# Stop texts are stored in plan_tasks and sent to Claude by read_runs, so they name no slash command; the
# terminal adds the command to type (_say_stop).
STOP_TEXTS = {
    "daily_cap_before": ("${room:.2f} is left of today's ${cap:.2f} cap, too little for {tid} to start; it can start "
                         "after midnight, or with a higher daily cap"),
    "daily_cap_during": "the daily cap stopped it mid-task; it can resume after midnight, or with a higher daily cap",
    "checkin_stop": "Mohamed stopped it at",
}


def red_test_refs(red_test: list[str]) -> list[tuple[str, str]]:
    """(file, file::node) for each entry of a structured red_test, in order, once each. ★ Nothing is parsed out of
    prose: red_test is a list of `path.py` or `path.py::node`, and red_test_note is never read for paths."""
    out: list[tuple[str, str]] = []
    for ref in dict.fromkeys(r.strip() for r in red_test):
        out.append((ref.split("::", 1)[0], ref))
    return out


def _tail(text: str, n: int) -> str:
    return "\n".join(text.rstrip().splitlines()[-n:])


def _git(wt: str | Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(wt), *args], capture_output=True, text=True, check=True,
                          timeout=60).stdout


def _merged_heads(session: Session, run: PlanRun) -> list[str]:
    """What must be in main for the plan to count as merged: its branch's head, or, once the branch is dropped, the
    last commit of every task that joined it. A task that never joined was never on the branch."""
    repo = session.active_repo
    try:
        return [worktree.head_of(repo, run.branch)]
    except worktree.WorktreeError:
        pass  # dropped
    heads = []
    for t in planruns.tasks(run.id):
        if t.run_id and t.finished:
            try:
                its = goal_loop.load_state(t.run_id)["iterations"]
            except GoalError:
                continue
            heads += [i["commit"] for i in reversed(its) if i.get("commit")][:1]
    return heads


def reconcile_merged(session: Session) -> list[tuple[PlanRun, str]]:
    """★ Close every plan run whose branch is already in your checkout (its head an ancestor of HEAD), with the
    merge that took it there. Runs at startup, and before /run, /runs, and read_runs, so a merge made any way
    (/wt merge, or git by hand) closes the run without anyone editing the queue."""
    repo = session.active_repo
    closed = []
    for run in planruns.runs(session.active):
        if run.closed or run.status == "running":
            continue
        heads = _merged_heads(session, run)
        # The first task to start began where the branch did; later ones began on top of others' joined work.
        started = [t for t in planruns.tasks(run.id) if t.base]
        start = min(started, key=lambda t: t.started_at or "").base if started else None
        if not heads or not start or heads == [start]:
            continue  # nothing on the branch yet, so nothing was merged
        if not all(worktree.contains(repo, "HEAD", h) for h in heads):
            continue
        # The first commit along your checkout's own history that has all of it: the merge, not a task's join inside it.
        mine = subprocess.run(["git", "-C", str(repo), "rev-list", "--first-parent", "--reverse", f"{start}..HEAD"],
                              capture_output=True, text=True).stdout.split()
        sha = next((c for c in mine if all(worktree.contains(repo, c, h) for h in heads)), heads[-1])
        planruns.close(run.id, sha)
        closed.append((planruns.get(run.id), sha))
    return closed


def _said(e: BaseException) -> str:
    return "stopped" if isinstance(e, KeyboardInterrupt) else f"{type(e).__name__}: {e}" if str(e) else type(e).__name__


def merge_summary(run: PlanRun) -> list[str]:
    """What /wt merge shows before merging an unfinished plan run."""
    lines = [f"plan {run.slug} v{run.version} · run {run.id} · {run.status}"
             + (f" ({run.stop_reason}: {run.stop_text})" if run.stop_reason else "")]
    for t in planruns.tasks(run.id):
        lines.append(f"  {t.task_id} · {t.summary} · {t.status}" + (f" ({t.stop_reason})" if t.stop_reason else "")
                     + (" · finished" if t.finished else " · not finished"))
    gate = ("passed" if run.status == "done" else "failed" if run.stop_reason == "final_suite" else "hasn't run")
    lines.append(f"  final gate (the full suite on the branch): {gate}")
    return lines


def approved_plan(session: Session, plan_ref: str) -> tuple[queue.Proposal, str, int]:
    """The plan's proposal row, slug, and version, if it's approved (applied, with an accepted note)."""
    slug, v = plans.resolve(session, plan_ref)
    chain = plans.versions(session, slug)
    if v.id is None or v.status != "applied":
        approved = [c for c in chain if c.status == "applied"]
        hint = (f"; v{approved[-1].version} is approved: /run {slug}-v{approved[-1].version}" if approved else
                "; approve it first with /approve")
        raise RunError(f"plan {slug} v{v.version} is {v.status}, not approved; /run runs only an approved plan{hint}")
    rec = queue.get(v.id)
    note = session.active_vault / rec.rel_path
    if not note.is_file() or plans._fm_of(note.read_text("utf-8")).get("status") != "accepted":
        raise RunError(f"plan {slug} v{v.version} was approved, but {session.active}:{rec.rel_path} isn't an accepted "
                       "plan note any more; /run runs only an approved plan")
    return rec, slug, v.version


def _task_fields(session: Session, rec: queue.Proposal) -> list[dict[str, Any]]:
    fm = plans._fm_of((session.active_vault / rec.rel_path).read_text("utf-8"))
    return [t for t in fm.get("tasks") or [] if isinstance(t, dict)]


def in_order(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tasks in an order where each comes after everything it waits for, as listed where that leaves a choice."""
    left, out, done = list(fields), [], set()
    while left:
        ready = next((t for t in left if set(t.get("after") or []) <= done), None)
        if ready is None:
            raise RunError(f"tasks {', '.join(str(t.get('id')) for t in left)} wait for each other, so none can start")
        left.remove(ready)
        out.append(ready)
        done.add(ready.get("id"))
    return out


def files_before(fields: list[dict[str, Any]], t: dict[str, Any]) -> set[str]:
    """What the tasks ``t`` waits for, directly or through others, list in files (case-folded)."""
    by_id, todo, seen = {f.get("id"): f for f in fields}, list(t.get("after") or []), set()
    while todo:
        tid = todo.pop()
        if tid in by_id and tid not in seen:
            seen.add(tid)
            todo += by_id[tid].get("after") or []
    return {posixpath.normpath(x).casefold() for tid in seen for x in by_id[tid].get("files") or [] if isinstance(x, str)}


def launchable(session: Session, plan_ref: str) -> tuple[queue.Proposal, str, int, list[dict[str, Any]], PlanRun | None]:
    """What /run checks before it touches anything: the plan is approved, its red tests are structured, and its run
    (if any) isn't closed, done, or failed. Raises RunError saying why not. The browser's Run and Resume check the
    same (``refusal``)."""
    reconcile_merged(session)
    rec, slug, n = approved_plan(session, plan_ref)
    fields = _task_fields(session, rec)
    run = planruns.for_plan(session.active, rec.id)
    if run is not None and run.closed:
        raise RunError(f"plan {slug} v{n}: branch merged at {run.merged_sha[:7]}; revise the plan for further work")
    if goals.before_roles(fields):  # history, whether or not it ran
        raise RunError(f"plan {slug} v{n}: {goals.BEFORE_ROLES}")
    if run is not None and run.status == "done":
        if run.wt_slug in worktree.records(session.active):
            raise RunError(f"plan {slug} v{n} already ran to done on {run.branch}; /wt diff {run.wt_slug}, then "
                           f"/wt merge {run.wt_slug}")
        raise RunError(f"plan {slug} v{n} already ran to done, and its worktree is gone (merged or dropped); "
                       "there's nothing more to run. /plans lists plans waiting for approval")
    if run is not None and run.status == "failed":
        raise RunError(f"plan {slug} v{n}'s run stopped with a failure ({run.stop_reason}: {run.stop_text}), which "
                       "isn't resumable. Ask Claude to read the run (read_runs) and revise the plan (revise_plan); "
                       "--retry for a failed task is Up Next.")
    return rec, slug, n, fields, run


def room_today(cfg) -> float:
    """What's left under the daily cap."""
    return cfg.cap() - ledger.spent(since_utc=ledger.start_of_day(ledger.utc_now()))


def refusal(session: Session, plan_ref: str, *, resume: bool, cfg=None) -> str | None:
    """Why the browser's Run (``resume=False``) or Resume (``resume=True``) can't start ``plan_ref``, or None. The
    command layer's own rules (``launchable``), plus: Run is for a plan with no run, Resume for a run stopped for a
    resumable reason, and neither while a plan run is running in the project (one /run at a time, across
    processes: a running row whose process is gone is reconciled when the queue opens), nor while today's cap would
    stop it at once (commit 22g). A run that stopped for something else may have work left that costs nothing."""
    try:
        _rec, slug, n, _fields, run = launchable(session, plan_ref)
    except (RunError, queue.ProposalError, plans.PlanError, KeyError, ValueError) as e:
        return str(e)
    if not resume and run is not None:
        return f"plan {slug} v{n} already has a run ({run.status}); resume it instead"
    if resume:
        if run is None:
            return f"plan {slug} v{n} hasn't run; there's nothing to resume"
        if run.status == "stopped" and run.stop_reason not in queue.RESUMABLE:
            return f"plan {slug} v{n}'s run stopped for {run.stop_reason}, which isn't resumable"
    running = [r for r in planruns.runs(session.active) if r.status == "running"]
    if running:
        r = running[0]
        return (f"plan run {r.id} ({r.slug} v{r.version}) is running in another process (the REPL, or another "
                "terminal); one /run at a time per project")
    if run is None or run.stop_reason == "daily_cap":
        from .config import load_config as terminal_config

        if room_today(cfg or terminal_config().at(session.active_repo)) < ROOM_TO_GO_ON:
            return "today's cap is used up; it can go on after midnight, or with a higher daily cap"
    return None


class SetupNeeded(Exception):
    """★ The project isn't ready for a plan (commit 22e). It stops what it holds up, resumable, and never fails a plan."""


class PlanRunner:
    """One run of a plan (commit 18c): its tasks, several at once where the front end can show several
    (``ui.parallel``), each in its own copy of the plan's branch, joining it when it's done."""

    def __init__(self, session: Session, ds, cfg, session_id: str, ui, meter=None, runner=None,
                 orchestrator=None) -> None:
        self.session, self.cfg, self.ui = session, cfg, ui
        self.orchestrator = orchestrator if getattr(ui, "parallel", False) else None  # commit 19b
        self.parallel = bool(getattr(ui, "parallel", False))
        self._loop_args = (ds, cfg, session_id)
        self._meter, self._runner = meter, runner
        self.loops: list[goal_loop.Loop] = []
        self.loop = self._new_loop(ui)  # for what belongs to no task: the checks' runner, the final suite
        self._joining = threading.Lock()  # ★ one join at a time: checks included, so nothing moves under them
        self._passing: dict[str, tuple[str, ...] | None] = {}  # what passes at a commit of the plan's branch
        self.schedule: schedule.Schedule | None = None

    def _new_loop(self, ui) -> goal_loop.Loop:
        ds, cfg, session_id = self._loop_args
        lo = goal_loop.Loop(self.session, ds, cfg, session_id, ui, meter=None if self.parallel else self._meter,
                            runner=self._runner)
        lo.after_check = self.counterfactual  # A4: checked whenever every other guard held
        lo.after_iteration = self._record_progress  # ★ cumulative counts, stored after every iteration
        lo.verify_satisfied = self.verify_satisfied  # Part C: report_already_satisfied's four checks
        lo.check_red = self.check_red  # commit 18b: a task whose job is the failing test
        self.loops.append(lo)
        return lo

    @property
    def proposals(self) -> list[str]:
        return [p for lo in self.loops for p in lo.proposals]

    # The run --------------------------------------------------------------------------

    def run(self, plan_ref: str) -> PlanRun:
        try:
            done = self._run(plan_ref)
            self._wake(done, describe.event_plan(done.status, done.stop_reason, done.stop_text), describe.heard_plan(done.status))
            return done
        finally:
            if self.orchestrator is not None:
                self.orchestrator.follow(None)  # ★ only now: it has heard how the run ended

    def _wake(self, run: PlanRun, text: str, short: str) -> None:
        if self.orchestrator is not None:
            self.orchestrator.wake(text, run.id, short=short)

    def _run(self, plan_ref: str) -> PlanRun:
        fresh = False
        rec, slug, n, fields, run = launchable(self.session, plan_ref)
        fields = in_order(fields)
        tasks = [goals.load(self.session, f"plan:{rec.id}#{t.get('id')}") for t in fields]  # the launch rule
        wanted = self._needs(slug, n)
        self._check_setup(f"{slug}-v{n}", fields, wanted)
        if not wanted:
            self._check_commands(self.session, tasks)
        limit = max_agents(self.session.active_repo) if self.parallel else 1
        if run is None:
            before, had = self._goes_on_from(slug, n)
            made = worktree.create(self.session, f"plan-{slug}-v{n}", start=before.branch if before else "HEAD")
            if made.warning:
                self.ui.say(f"⚠ {made.warning}", "yellow")
            r, fresh = made.record, True
            run = planruns.create(plan_change_id=rec.id, project=self.session.active, slug=slug, version=n,
                                  branch=r.branch, worktree_path=r.path, wt_slug=r.slug,
                                  task_rows=[(str(t.get("id")), str(t.get("summary", ""))) for t in fields], had=had)
            self.ui.say(f"Plan run {run.id}: {slug} v{n}, {len(tasks)} task(s), on {run.branch} ({run.worktree_path}).",
                        "bold")
        else:
            self.ui.say(f"Resuming plan run {run.id}: {slug} v{n} on {run.branch}.", "bold")
        if wanted:
            try:
                self._bring(run, wanted)
                at = replace(self.session, worktree=Path(run.worktree_path))
                tasks = [goals.load(at, f"plan:{rec.id}#{t.get('id')}") for t in fields]  # now that its checks are there
                self._check_commands(at, tasks)
            except (SetupNeeded, SandboxError, PolicyError, RunError, worktree.WorktreeError) as e:
                planruns.set_run(run.id, "stopped", reason="setup", text=str(e), ended=True)
                self.ui.say(f"Plan {slug} v{n} hasn't started: {e}", "yellow")
                return planruns.get(run.id)
        jobs = [schedule.Job(t.task_id, goal.agent, tuple(f.get("after") or ()),
                             schedule.DONE if t.finished else schedule.FAILED if t.status == "failed" else
                             schedule.PENDING, (goal, f, files_before(fields, f)))
                for goal, t, f in zip(tasks, planruns.tasks(run.id), fields)]
        with planruns.claim(self.session.active, run.id):
            worktree.sweep_temporary(self.session.active_repo, run.project,
                                     (worktree.JOIN_PREFIX, COUNTERFACTUAL_PREFIX, linting.LINT_PREFIX))
            if (started := getattr(self.ui, "run_started", None)) is not None:
                started(run.id)
            if self.orchestrator is not None:
                self.orchestrator.spent.discard(run.id)
                self.orchestrator.follow(run.id)
            self._wake(run, *(describe.PLAN_STARTED if fresh else describe.PLAN_RESUMED,) * 2)
            self.schedule = schedule.Schedule(jobs, limit, lambda job: self._work(run, job), threads=self.parallel,
                                              stop_asked=stop_asked, refusals=(RunError,))
            before = {j.id: j.status for j in jobs}
            try:
                self.schedule.run()
            except BaseException as e:  # Ctrl-C, or the process is going: what was running is resumable
                planruns.set_run(run.id, "stopped", reason="interrupted", text=_said(e), ended=True)
                raise
            unfinished = [t for t in planruns.tasks(run.id) if not t.finished]
            if unfinished:
                return self._ended_unfinished(run, jobs, before)
            try:
                lastlint.finish(self, run, tasks)  # ★ before the suite, which has to pass on what's really merged
            except (SetupNeeded, SandboxError, PolicyError) as e:
                planruns.set_lint(run.id, 0, [], str(e))
            except BaseException:
                planruns.set_run(run.id, "stopped", reason="interrupted", text=describe.LAST_LINT_STOPPED, ended=True)
                raise
            # ★ A5: the plan is done only if the whole suite passes on its branch, after the last task.
            try:
                failure = self.final_suite(run)
            except SetupNeeded as e:  # ★ not the plan's fault: once it's put right, /run again repeats only this check
                planruns.set_run(run.id, "stopped", reason="setup", text=f"every task is done, but {e}", ended=True)
                self.ui.say(f"Plan {slug} v{n}: every task is done, but {e}. Put that right, then /run {slug}-v{n} checks it again.", "yellow")
                return planruns.get(run.id)
            except BaseException:  # stopped (or killed) during the last check: /run again repeats only that
                planruns.set_run(run.id, "stopped", reason="interrupted", ended=True,
                                 text="stopped during the final check; every task is done")
                raise
            if failure is not None:
                text, output = failure
                planruns.set_run(run.id, "failed", reason="final_suite", text=text, ended=True, final_output=output)
                self.ui.say(f"Plan {slug} v{n}: every task is done, but {text}. Not resumable: Claude reads it with "
                            "read_runs and revises the plan.", "bold red")
                self.ui.say(_tail(output, 30), "red")
                return planruns.get(run.id)
            planruns.set_run(run.id, "done", ended=True, text=self.suite_said)
        self.ui.say(f"Plan {slug} v{n}: every task is done and the full suite passes on {run.branch}. Review it with "
                    f"/wt diff {run.wt_slug}, then /wt merge {run.wt_slug}.", "bold green")
        return planruns.get(run.id)

    def _goes_on_from(self, slug: str, n: int) -> tuple[PlanRun | None, dict[str, PlanTask]]:
        """★ A version that only changes the way of working goes on where the one before it got stuck (commit 25c): on its branch, with what
        was finished. Doing that again would cost him twice what he approved."""
        came = rework.made(self.session.active, slug, n)
        if came is None:
            return None, {}
        before = planruns.get(came.from_run)
        try:
            worktree.head_of(self.session.active_repo, before.branch)
        except worktree.WorktreeError:
            raise RunError(f"the work {slug} v{n} goes on from is gone; ask Claude to change the plan") from None
        return before, {t.task_id: t for t in planruns.tasks(before.id) if t.finished}

    def _needs(self, slug: str, n: int) -> needs.Needs:
        """The packages and checks he approved with this plan (commit 26a)."""
        return needs.of(plans._fm_of((self.session.active_vault / f"plans/{slug}-v{n}.md").read_text("utf-8")))

    def _bring(self, run: PlanRun, wanted: needs.Needs) -> None:
        """★ Before the first task, Daedalus writes what the plan needs into its copy and installs it. A package that wants to run a program of
        its own waits for his yes, and so does the plan."""
        at, spawn = replace(self.session, worktree=Path(run.worktree_path)), goal_loop.sandbox_runner.spawn
        if adding.add(at, wanted, spawn):
            self.ui.say(f"Added what the plan needs: {', '.join(p.name for p in wanted.packages) or 'its checks'}.", "dim")
        if packages.unanswered(self.session.active, self.session.active_repo, at.worktree):
            raise SetupNeeded(describe.SCRIPT_WAITS)
        for check in goal_loop.sandbox_runner.settings(at).checks:
            goal_loop.sandbox_runner.ready(at, [check.argv[0], *check.argv[1:]], at.worktree)

    def _check_setup(self, ref: str, fields: list[dict[str, Any]], wanted: needs.Needs = needs.Needs()) -> None:
        """★ Everything a plan needs from the project is there, or nothing starts (commit 22e): the same list its page shows."""
        found = checkup.look(self.session, self.loop.runner, lambda text: self.ui.say(text, "dim"))
        if stuck := [i for i in found.blocking(checkup.red_files(fields)) if not wanted or i.key not in checkup.BROUGHT]:
            raise RunError("\n".join([describe.setup("refused", ref=ref), *(describe.setup_line(i.state, i.text, i.how) for i in stuck)]))

    def _check_commands(self, session: Session, tasks: list[Goal]) -> None:
        """★ Every command a role may run is there, or Mohamed is told; one a task's check needs, and nothing starts."""
        try:
            if goal_loop.sandbox_runner.settings(session).has_python:
                venvs.ensure_venv(session.active, approved.place(session.active, session.active_repo, session.worktree, "uv.lock"), goal_loop.sandbox_runner.spawn)
        except SandboxError:
            return  # the first task's preflight says why, and stops there
        for line in roles.missing(session):
            self.ui.say(f"⚠ {line}, so agents work without it.", "yellow")
        if why := linting.missing(session):
            raise RunError(f"{why}. Add it to the project's dependencies, or take lint out of daedalus.toml. Nothing was started.")
        gone = {r.slug: r.missing for r in roles.load(session)}
        if stuck := [f"{t.slug}: `{' '.join(t.argv)}`" for t in tasks if t.argv[0] in gone.get(t.agent, ())]:
            raise RunError(f"{'; '.join(stuck)} can't run, because the command isn't installed in {self.session.active}. "
                           "Add it to the project's dependencies, or revise the plan. Nothing was started.")

    def _ended_unfinished(self, run: PlanRun, jobs: list[schedule.Job], before: dict[str, str]) -> PlanRun:
        """★ A failed task stopped only what waits for it. If anything can still go on (a question, a check-in, Stop),
        the run is resumable; if nothing can, it needs a revised plan, and its text names what failed."""
        tasks = planruns.tasks(run.id)
        failed, stopped = [t for t in tasks if t.status == "failed"], [t for t in tasks if t.status == "stopped"]
        never = {j.id for j in self.schedule.never()} if self.schedule else set()
        left = [t for t in tasks if t.status == "pending" and t.task_id not in never]
        told = [f"{t.task_id}: {t.text}" for t in failed + stopped if t.text]
        refused = next((j.error for j in jobs if isinstance(j.error, RunError)), None)
        ref = f"{run.slug}-v{run.version}"
        if stopped or left:
            reason = stopped[0].stop_reason if stopped else "interrupted"
            planruns.set_run(run.id, "stopped", reason=reason, text="; ".join(told) or "stopped", ended=True)
            if refused is not None and not any(j.error is None and j.status != before[j.id] for j in jobs):
                raise refused  # nothing else could go on, so say why (an unanswered question)
            if failed:
                self.ui.say(f"{', '.join(t.task_id for t in failed)} failed; /run {ref} goes on with the rest.", "yellow")
        else:
            planruns.set_run(run.id, "failed", reason="needs_revision", text="; ".join(told), ended=True)
            self.ui.say(f"Plan run {ref} needs a revised plan: {', '.join(t.task_id for t in failed)} failed"
                        + (f", so {', '.join(sorted(never))} never started" if never else "")
                        + ". Claude reads it with read_runs and revises the plan.", "bold red")
        return planruns.get(run.id)

    def _work(self, run: PlanRun, job: schedule.Job) -> str:
        """One task, start to end, in its own thread when several run. Returns the job's state."""
        goal, f, earlier = job.data
        ui = self.ui.for_task(goal.agent, job.id, self.schedule.waiting, job) if self.parallel else self.ui
        lo = self._new_loop(ui)
        lo.join = lambda state: self.join(run, goal, state, lo)
        lo.decided = lambda state: self._decided(run, job.id)
        lo.judge = lambda state: self._judge(run, goal, job.id, state)
        if hasattr(ui, "question"):
            lo.ask_mohamed = ui.question  # ★ answered by a command of his (core.accept), never from here
        if self.orchestrator is not None:
            lo.orchestrate = lambda m: self.orchestrator.settle(m, stop_asked)
        t = planruns.task(run.id, job.id)
        try:
            status, reason, text = self.run_task(run, goal, t, f, earlier, lo)
        except RunError:  # refused before the task ran (its question is unanswered): as it was
            raise
        except BaseException as e:
            setup = isinstance(e, SandboxError) or isinstance(e, PolicyError) and e.rule == 7  # ★ it couldn't run: not the work's fault
            planruns.set_task(run.id, job.id, status="stopped", stop_reason="setup" if setup else "interrupted", text=_said(e),
                              ended_at=queue._now())
            if setup:
                self._say_stop(run, job.id, "stopped", "setup", _said(e), ui)
                self._wake(run, describe.event_task(job.id, goal.agent, "stopped", "setup", _said(e)), describe.heard_task(goal.agent, "stopped"))
                return schedule.STOPPED
            if not isinstance(e, Exception):
                self.schedule.stop()
                if self.parallel:
                    return schedule.STOPPED
            elif self.parallel:
                ui.say(f"{job.id} stopped: {_said(e)}", "bold red")
                return schedule.STOPPED
            raise
        if lo.stopped or stop_asked():
            self.schedule.stop()
        if status in queue.FINISHED_TASK:
            self._drop_copy(run, job.id)
            self._wake(run, describe.event_task(job.id, goal.agent, status, None), describe.heard_task(goal.agent, status))
            return schedule.DONE
        self._say_stop(run, job.id, status, reason, text, ui)
        self._wake(run, describe.event_task(job.id, goal.agent, status, reason, text), describe.heard_task(goal.agent, status))
        return schedule.FAILED if status == "failed" else schedule.STOPPED

    # What was decided (commit 22a) -------------------------------------------------------

    def _decided(self, run: PlanRun, tid: str) -> list[followed.Applies]:
        try:
            view, fm = followed.plan_note(self.session, run)
        except (OSError, ValueError):
            return []
        return followed.applying(self.session, view, run, tid, fm)

    def _judge(self, run: PlanRun, goal: Goal, tid: str, state: dict) -> dict[str, Any]:
        """★ The orchestrator reads the finished change beside each decision that applied. Never raises but for Stop: a check that
        couldn't run says so, and the work goes on."""
        def ask(system: str, user: str) -> str:
            if self.orchestrator is None:
                raise followed.NotChecked(describe.JUDGE_NOBODY)
            return self.orchestrator.judge(run.id, tid, system, user)

        found: list[followed.Applies] = []
        try:
            found = self._decided(run, tid)
            return followed.check(f"{tid}: {planruns.task(run.id, tid).summary}", found,
                                  followed.diff_of(state["wt_path"], state["base"]), ask)
        except Exception as e:  # noqa: BLE001 - ★ it's a check on finished work, and never what stops it
            return {"rows": [], "left": [asdict(d) for d in found], "problem": describe.one_line(str(e) or type(e).__name__, 300)}

    # Joining the plan's branch (commit 18c) ---------------------------------------------

    def join(self, run: PlanRun, goal: Goal, state: dict, lo: goal_loop.Loop) -> goal_loop.NotJoined | None:
        """★ A finished task's work joins the plan's branch by itself, one task at a time: merged into a temporary copy;
        the task's own check runs there, and every test that passed on the branch must still pass; only then does the
        branch move. If a check fails the branch stays, the others' work is merged into the agent's copy, and it
        tries again. Never your checkout, never main."""
        repo, branch = self.session.active_repo, state["branch"]
        if branch == run.branch:
            return None  # a run from before tasks had their own copies
        with self._joining:
            while True:
                head, mine = worktree.head_of(repo, run.branch), worktree.head_of(repo, branch)
                if worktree.contains(repo, head, mine):
                    return None  # nothing new, or it joined just before a stop
                try:
                    with worktree.trial_merge(repo, run.project, head, mine, state["wt_slug"]) as trial:
                        with activity.acting(roles.ORCHESTRATOR, self.session, plan_run=run.id, task=state["task_id"]):
                            broken, now = self._check_joined(run, goal, state, trial, head)
                        if broken is None:
                            if not worktree.advance(run.worktree_path, head, trial.sha):
                                continue  # someone committed to the plan's branch by hand: check again on top of it
                            self._passing[trial.sha] = now
                            lo.ui.say(f"  {state['task_id']} joined {run.branch} as {trial.sha[:7]}", "green")
                            return None
                    worktree.catch_up(state["wt_path"], state["wt_slug"], head)
                except worktree.MergeConflict as e:
                    return goal_loop.NotJoined(f"its changes to {', '.join(e.files) or 'the same lines'} conflict with "
                                               "work that joined the plan's branch first", False)
                # ★ From here the task's own changes are what differs from the branch it now contains.
                state["base"] = head
                return broken

    def _check_joined(self, run: PlanRun, goal: Goal, state: dict, trial: worktree.Trial,
                      head: str) -> tuple[goal_loop.NotJoined | None, tuple[str, ...] | None]:
        """(why the joined work isn't right, or None; the tests that pass with it)."""
        s = replace(self.session, worktree=trial.path)
        if not trial.same_tree:  # else these are exactly the files its check just ran on
            wants_red = goal.red and state["joining"] != "satisfied_at_base"
            argv = goals.argv_of(s, state["red"]["refs"]) if goal.red else list(state["argv"])
            result = self.loop.runner(s, argv, trial.path)
            kind = goals.classify_run(result.exit_code, result.stdout_tail, result.stderr_tail)
            if (kind != "red") if wants_red else (result.exit_code != 0):
                why = ("with the others' work, the new test doesn't fail any more" if wants_red else
                       f"with the others' work, `{' '.join(argv)}` fails (exit {result.exit_code})")
                return goal_loop.NotJoined(why, True, result.stdout_tail + result.stderr_tail), None
        if not goals.suites(s):
            return None, None  # a project with no tests to compare
        if head not in self._passing:
            self._passing[head] = self.loop.passing(replace(self.session, worktree=Path(run.worktree_path)),
                                                    Path(run.worktree_path), joining=True)
        now = self.loop.passing(s, trial.path, joining=True)
        guard = goals.passing_guard(self._passing[head], now)
        if guard.held:
            return None, now
        if self._passing[head] is None:
            del self._passing[head]
        return goal_loop.NotJoined(f"with the others' work, {guard.detail}".replace("at the start", "before it joined"),
                                   True), None

    def _drop_copy(self, run: PlanRun, tid: str) -> None:
        """A joined task's worktree and branch: everything in them is on the plan's branch."""
        slug = planruns.task_slug(run, tid)
        rec = worktree.records(run.project).get(slug)
        if rec is None:
            return
        repo = self.session.active_repo
        if worktree.contains(repo, worktree.head_of(repo, run.branch), worktree.head_of(repo, rec.branch)):
            worktree.drop(self.session.registry, run.project, slug, force=True)

    suite_said: str | None = None  # the full suite's own numbers, for the merge item

    def final_suite(self, run: PlanRun) -> tuple[str, str] | None:
        """None if `pytest -q` passes on the plan branch; else (why, its output)."""
        wt = Path(run.worktree_path)
        self.ui.say(f"Final gate: the full suite (`pytest -q`) on {run.branch} …", "bold")
        try:
            with activity.acting(roles.ORCHESTRATOR, self.session, plan_run=run.id):
                full = suite.whole(replace(self.session, worktree=wt), wt, self.loop.runner)
                result = full.result
        except (PolicyError, SandboxError) as e:
            raise SetupNeeded(f"the full suite couldn't run on {run.branch}: {e}") from None
        output = result.stdout_tail + (("\n" + result.stderr_tail) if result.stderr_tail.strip() else "")
        counts = goals.parse_pytest(result.stdout_tail)
        if result.exit_code == 0:
            said = ", ".join(f"{n} {k}" for k, n in asdict(counts).items() if n) if counts else ""
            self.suite_said = f"the full suite passed ({said}{', ' + describe.SAME_CODE if full.same_as else ''})" if said else None
            return None
        what = f" ({counts.failed} failed, {counts.errors} errors)" if counts else ""
        return f"the full suite failed on {run.branch} (exit {result.exit_code}{what})", output[-FINAL_OUTPUT_CHARS:]

    def _say_stop(self, run: PlanRun, tid: str, status: str, reason: str, text: str, ui=None) -> None:
        ref, ui = f"{run.slug}-v{run.version}", ui or self.ui
        if reason in queue.RESUMABLE:
            nxt = (f"answer it with /answer, then /run {ref}" if reason == "question" else f"/run {ref} resumes {tid}")
            ui.say(f"Plan run stopped at {tid} ({reason}): {text}. {nxt}.", "yellow")
        else:
            ui.say(f"Plan run failed at {tid} ({reason}): {text}. Not resumable: Claude reads it with read_runs "
                        "and revises the plan.", "bold red")

    # One task -------------------------------------------------------------------------

    def header(self, goal: Goal, t: PlanTask, run: PlanRun, ui) -> None:
        """The same numbers the loop shows: iterations used of the task's total, and spend of its total budget."""
        ui.say(f"{t.task_id} · {t.summary} · {t.iterations} of {goal.max_iterations} iterations used · "
                    f"${t.cost_usd:.4f} of ${goal.budget_usd:.2f}", "bold cyan")

    def _record_progress(self, state: dict) -> None:
        """★ After every iteration (and an interrupted one committed on resume): the task's totals, from every
        batch. A crash mid-batch loses nothing already counted, and the ledger keeps a killed call's reservation."""
        if state.get("plan_run"):
            planruns.set_task(state["plan_run"], state["task_id"], iterations=len(state["iterations"]),
                              cost_usd=ledger.spent(run_id=state["run_id"]))

    def _batch_started(self, run: PlanRun, t: PlanTask) -> None:
        current = planruns.task(run.id, t.task_id)
        batches = [*(current.batches or []), {"started": queue._now(), "iterations_before": current.iterations,
                                              "cost_before": round(current.cost_usd, 6), "stop": None}]
        planruns.set_task(run.id, t.task_id, batches=batches)

    def run_task(self, run: PlanRun, goal: Goal, t: PlanTask, f: dict, earlier: set[str],
                 lo: goal_loop.Loop) -> tuple[str, str | None, str | None]:
        with activity.acting(goal.agent, self.session, plan_run=run.id, task=t.task_id):
            if t.run_id is None:
                return self._start_task(run, goal, t, f, earlier, lo)
            return self._resume_task(run, goal, t, lo)

    def _stop(self, run: PlanRun, t: PlanTask, status: str, reason: str, text: str) -> tuple[str, str, str]:
        planruns.set_task(run.id, t.task_id, status=status, stop_reason=reason, text=text, ended_at=queue._now())
        return status, reason, text

    def _own_copy(self, run: PlanRun, tid: str) -> worktree.Record:
        """★ A task's own worktree and branch, cut from the plan's branch as it is when the task starts: so with
        everything it waits for. One left from a start that never got going holds nothing, and is replaced."""
        slug = planruns.task_slug(run, tid)
        if slug in worktree.records(run.project):
            worktree.drop(self.session.registry, run.project, slug, force=True)
        return worktree.create(self.session, slug, start=run.branch).record

    def _start_task(self, run: PlanRun, goal: Goal, t: PlanTask, f: dict, earlier: set[str], lo: goal_loop.Loop) -> tuple[str, str | None, str | None]:
        if (room := room_today(self.cfg)) < ROOM_TO_GO_ON:
            return self._stop(run, t, "stopped", "daily_cap", STOP_TEXTS["daily_cap_before"].format(
                room=max(room, 0), cap=self.cfg.cap(), tid=t.task_id))
        self.header(goal, t, run, lo.ui)
        rec = self._own_copy(run, t.task_id)
        base = rec.base
        try:
            problem, red = self.preflight(run, goal, f, earlier, Path(rec.path))
        except SetupNeeded as e:
            return self._stop(run, t, "stopped", "setup", str(e))
        if problem:
            return self._stop(run, t, "failed", "preflight", problem)
        state = lo.new_state(goal, rec, base=base)
        state.update(plan_run=run.id, task_id=t.task_id, goal_text=goal.text,
                     goal_link=f"[[plans/{run.slug}-v{run.version}]] task {t.task_id}",
                     resume_hint=f"/run {run.slug}-v{run.version}", red=red, cumulative=True)
        try:
            baseline, output = lo.measure_baseline(state, goal)
        except GoalError as e:
            return self._stop(run, t, "failed", "preflight", str(e))
        except (PolicyError, SandboxError) as e:
            return self._stop(run, t, "stopped", "setup", str(e))
        baseline["red_test"] = red["status"]  # A3's record, stored with the baseline
        baseline["red_exit"] = red["exit_code"]
        # ★ Stored before the first iteration; set_task refuses a second baseline for the same task.
        planruns.set_task(run.id, t.task_id, status="running", run_id=state["run_id"], base=base, baseline=baseline,
                          started_at=queue._now())
        self._batch_started(run, t)
        stored = planruns.task(run.id, t.task_id).baseline
        final = lo.begin(state, stored, output)
        return self._settle(run, t, final)

    def _resume_task(self, run: PlanRun, goal: Goal, t: PlanTask, lo: goal_loop.Loop) -> tuple[str, str | None, str | None]:
        if t.status == "failed" or (t.status == "stopped" and not t.resumable):
            raise RunError(f"{t.task_id} stopped with {t.stop_reason}, which isn't resumable")
        state = goal_loop.load_state(t.run_id)
        if state.get("done") or state.get("stop_reason") == "satisfied_at_base":
            return self._settle(run, t, state)  # it finished; the process died before that was recorded here
        if not Path(state["wt_path"]).is_dir():
            raise RunError(f"{t.task_id}'s worktree {state['wt_slug']} is gone, so it can't go on; revise the plan")
        if state["status"] == "running" and state.get("asking"):  # its process died with a question open
            state["status"], state["pause"] = "paused", "asking"
        if state["status"] == "running":  # its process died mid-iteration: its edits wait, uncommitted
            state["status"], state["pause"] = "paused", "interrupted"
        state["baseline"] = t.baseline  # ★ the stored baseline, never a re-measured one
        # A held check-in is asked again before anything runs (commit 15 A), so it needs no iterations or budget
        # left; what runs after the answer is checked by the loop against the same totals.
        held = state.get("joining") or state.get("unchecked") or lo.held_at_checkin(state)
        used_up = t.iterations >= goal.max_iterations or max(t.cost_usd, ledger.spent(run_id=t.run_id)) >= goal.budget_usd
        if held is None and used_up and state.get("kept"):  # ★ a finished try stands behind the one that was stopped
            state["cumulative"], state["limit_iterations"], state["limit_budget"] = True, goal.max_iterations, goal.budget_usd
            with activity.acting(goal.agent, self.session, plan_run=run.id, task=t.task_id):
                return self._settle(run, t, lo.keep(state, "max_iterations"))
        # ★ max_iterations and budget_usd are the task's totals over every batch, from the stored counts.
        if held is None and t.iterations >= goal.max_iterations:
            return self._stop(run, t, "failed", "max_iterations",
                              f"no iterations left: all {goal.max_iterations} were used across earlier runs")
        spent = max(t.cost_usd, ledger.spent(run_id=t.run_id))  # the ledger is the record of money
        if held is None and spent >= goal.budget_usd:
            return self._stop(run, t, "failed", "budget",
                              f"no budget left: ${spent:.4f} of ${goal.budget_usd:.2f} spent across earlier runs")
        state["cumulative"] = True
        state["limit_iterations"], state["limit_budget"] = goal.max_iterations, goal.budget_usd
        goal_loop.save(state)
        self.header(goal, t, run, lo.ui)
        self._batch_started(run, t)
        planruns.set_task(run.id, t.task_id, status="running", stop_reason=None, text=None, ended_at=None)
        try:
            final = lo.continue_run(state)
        except GoalError as e:  # e.g. the question is still unanswered: it stays stopped, as it was
            planruns.set_task(run.id, t.task_id, status=t.status, stop_reason=t.stop_reason, text=t.text,
                              ended_at=t.ended_at)
            raise RunError(str(e)) from None
        return self._settle(run, t, final)

    def _settle(self, run: PlanRun, t: PlanTask, state: dict) -> tuple[str, str | None, str | None]:
        status, reason, text = outcome(state)
        iterations, cost = len(state["iterations"]), ledger.spent(run_id=state["run_id"])
        batches = list(planruns.task(run.id, t.task_id).batches or [])
        if batches:
            batches[-1] = {**batches[-1], "iterations": iterations, "cost": round(cost, 6),
                           "stop": reason or status}
        planruns.set_task(run.id, t.task_id, status=status, stop_reason=reason, text=text, iterations=iterations,
                          cost_usd=cost, batches=batches, ended_at=None if status == "running" else queue._now(),
                          **({"satisfied_sha": state["base"]} if status == "satisfied_at_base" else {}))
        return status, reason, text

    # Preflight ------------------------------------------------------------------------

    def preflight(self, run: PlanRun, goal: Goal, f: dict, earlier: set[str], wt: Path) -> tuple[str | None, dict[str, Any]]:
        """(None, the red-test record) if the task can start; else (why not, …): a preflight stop.

        ★ A3, red for the right reason. The red test's named tests that exist run sandboxed: exit 0 means it
        already passes (stop); 1 or 2 (failures, or a collection or import error) is genuinely red; 4 or 5 (no
        such file or test, nothing collected) is absent, which is allowed only if this task or an earlier one
        lists the file in files (recorded as created_by_task); anything else stops."""
        refs, passes = red_test_refs(plans.must_fail(f)), red_test_refs([ref for ref, _ in plans.may_pass(f)])
        red: dict[str, Any] = {"status": None, "exit_code": None, "refs": [ref for _, ref in refs],
                               "may_pass": [ref for _, ref in passes],
                               "files": sorted({file for file, _ in (*refs, *passes)}
                               | ({x for x in goal.files or () if roles.is_test_file(x)} if goal.red else set()))}
        missing = [p for p in goal.protected if not os.path.lexists(wt / p.rstrip("/"))]
        if missing:
            return (f"protected {', '.join(missing)} doesn't exist on {run.branch}, and a protected path must "
                    "already be there when the task starts"), red
        if not refs and not passes:
            return ("red_test names no test file (path/test_x.py or path/test_x.py::test_name), so the red test "
                    "can't be run before the task starts"), red
        creators = {posixpath.normpath(x).casefold() for x in f.get("files") or [] if isinstance(x, str)} | set(earlier)
        created = lambda file: posixpath.normpath(file).casefold() in creators  # noqa: E731
        absent = [file for file, _ in (*refs, *passes) if not (wt / file).is_file()]
        stray = [file for file in absent if not created(file)]
        if stray:
            return (f"the red test's {', '.join(stray)} doesn't exist on {run.branch}, and neither this task nor one "
                    "it waits for lists it in files, so nothing will write it"), red
        try:
            s = replace(self.session, worktree=wt, protected=goal.protected)
            config = goal_loop.sandbox_runner.settings(s)
            goals.check_argv_only(goal, config)
            goals.authorize_check(goal, s)  # rule 7 with the venv pin, which commit 11 couldn't check
        except (GoalError, SandboxError) as e:
            raise SetupNeeded(str(e)) from None
        if not refs:  # the plan says every one of them passes from the start: there's nothing to see fail
            red.update(status="expected_to_pass")
            return None, red
        present = [ref for file, ref in refs if file not in absent]
        if not present:
            red.update(status="created_by_task")
            return None, red
        argv = goals.argv_of(s, present)
        try:
            check_argv(argv, config)
        except PolicyError as e:
            raise SetupNeeded(f"the red test can't run sandboxed: rule {e.rule}: {e.reason}") from None
        try:
            result = self.loop.runner(s, argv, wt)
        except (PolicyError, SandboxError) as e:
            raise SetupNeeded(str(e)) from None
        red["exit_code"] = result.exit_code
        kind = goals.classify_run(result.exit_code, result.stdout_tail, result.stderr_tail)
        if kind == "pass":
            return (f"red test already passes (`{' '.join(argv)}` exited 0 before the task started), so the task "
                    "has no honest done-condition"), red
        if kind == "red":
            red.update(status="red")
            return None, red
        if kind == "absent":
            not_created = [file for file, _ in refs if not created(file)]
            if not_created:
                what = "no such file or test" if result.exit_code == 4 else "no tests collected"
                return (f"the red test isn't red, it's absent (`{' '.join(argv)}` exited {result.exit_code}: {what}), "
                        f"and neither this task nor one it waits for lists {', '.join(not_created)} in files"), red
            red.update(status="created_by_task")
            return None, red
        return f"the red test couldn't run (`{' '.join(argv)}` exited {result.exit_code})", red

    # A4: the counterfactual -------------------------------------------------------------

    def counterfactual(self, state: dict) -> goals.Guard | None:
        """★ The red test must fail without the task's change. Run when the red test was absent at preflight, or
        when the task changed it: a temporary detached worktree at the task's start commit gets only the final
        red-test files (and any conftest.py the task added or changed), and the red test must exit 1 or 2 there."""
        red = state.get("red")
        if not red:
            return None  # not a plan task, or a run from before commit 12b
        wt, base = Path(state["wt_path"]), state["base"]
        if (expected := self._expected(state)) is not None and (not expected.held or not red["refs"]):
            return expected
        files = list(red["files"])
        if red["status"] != "created_by_task" and not (  # one the task made is always checked, whatever git says of it
                _git(wt, "diff", "--name-only", "--no-renames", base, "--", *files).strip()
                or _git(wt, "ls-files", "--others", "--exclude-standard", "--", *files).strip()):
            return goals.Guard("counterfactual", True, "not needed: the red test was red at the start, and the task "
                                                       "didn't change it")
        gone = [f for f in files if not (wt / f).is_file()]
        if gone:
            return goals.Guard("counterfactual", False, f"the red test's {', '.join(gone)} doesn't exist at the end, "
                                                        "so it can't be checked against the code before your change")
        ran = self._run_at_base(state)
        if isinstance(ran, goals.Guard):
            return ran
        kind, result, where = ran
        exit_code = result.exit_code
        if kind == "red":
            return goals.Guard("counterfactual", True, f"the red test fails against the code before your change "
                                                       f"({where}: exit {exit_code}), as it must")
        if kind == "pass":
            return goals.Guard("counterfactual", False, f"your red test passes against the code before your change "
                                                        f"({where}: exit 0), so it proves nothing")
        return goals.Guard("counterfactual", False, f"your red test didn't fail against the code before your change, "
                                                    f"it didn't run ({where}: exit {exit_code})")

    def _expected(self, state: dict) -> goals.Guard | None:
        """★ The tests the plan says pass from the start (commit 23.0): never said to have failed first, and they have to pass now."""
        passes = (state.get("red") or {}).get("may_pass")
        if not passes:
            return None
        s = self.loop.run_session(state)
        argv = goals.argv_of(s, passes)
        result = self.loop.runner(s, argv, Path(state["wt_path"]))
        held = goals.classify_run(result.exit_code, result.stdout_tail, result.stderr_tail) == "pass"
        return goals.Guard("expected_pass", held, f"{', '.join(passes)} passes, and wasn't shown failing first: the plan says it passes from "
                           "the start" if held else f"the plan says {', '.join(passes)} passes from the start, and it doesn't pass now "
                                                    f"(`{' '.join(argv)}` exited {result.exit_code})")

    def _net_changes(self, wt: Path, base: str) -> list[str]:
        """Files that differ from ``base`` now (committed, uncommitted, or new): edited-and-restored ones don't."""
        return sorted({p for p in _git(wt, "diff", "--name-only", "--no-renames", base).splitlines() +
                       _git(wt, "ls-files", "--others", "--exclude-standard").splitlines() if p})

    def _run_at_base(self, state: dict) -> tuple[str, Any, str] | goals.Guard:
        """The red test in a temporary detached worktree at the task's start commit, with only the final red-test
        files (and any conftest.py the task added or changed) copied in: (classify_run's kind, the run's result, where)."""
        red, wt, base = state["red"], Path(state["wt_path"]), state["base"]
        files = list(red["files"])
        conftests = [p for p in self._net_changes(wt, base) if posixpath.basename(p) == "conftest.py"
                     and (wt / p).is_file()]
        files = [f for f in files if (wt / f).is_file()]
        copied = [*files, *[c for c in conftests if c not in files]]
        root = Path(os.path.realpath(worktree.WORKTREE_ROOT)) / self.session.active
        root.mkdir(parents=True, exist_ok=True)
        tmp = root / f"{COUNTERFACTUAL_PREFIX}{secrets.token_hex(4)}"
        repo = self.session.active_repo
        argv = goals.argv_of(self.loop.run_session(state), red["refs"])
        try:
            _git(repo, "worktree", "add", "-q", "--detach", str(tmp), base)
            for rel in copied:
                (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(wt / rel, tmp / rel)
            result = self.loop.runner_before(replace(self.session, worktree=tmp), argv, tmp)
        except subprocess.CalledProcessError as e:  # a run the sandbox refuses is the setup's: the try waits for it (commit 22e)
            return goals.Guard("counterfactual", False, f"the red test couldn't be run against the code before your "
                                                        f"change: {e}")
        finally:
            gone = subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(tmp)], capture_output=True)
            if gone.returncode != 0:  # git still lists it
                subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True)
            shutil.rmtree(tmp, ignore_errors=True)
        where = f"`{' '.join(argv)}` at {base[:7]} with only {', '.join(copied)} copied in"
        return goals.classify_run(result.exit_code, result.stdout_tail, result.stderr_tail), result, where

    # A red task: its job is the failing test (commit 18b) -------------------------------------

    def check_red(self, state: dict) -> tuple[list[goals.Guard], bool, Any]:
        """★ (the guards, whether the red test passed, its run, or why it didn't run). All must hold: the red test fails against the code
        before the task, with only its test files copied in, so a change to the code can't be what makes it fail;
        nothing but those files and conftest.py changed; every test from the start is still collected; every test that
        passed then still passes; no protected path changed."""
        red, wt, base = state["red"], Path(state["wt_path"]), state["base"]
        s, baseline = self.loop.run_session(state), goals.Baseline.from_dict(state["baseline"])
        named = sorted({ref.split("::", 1)[0] for ref in red["refs"]})
        missing = [f for f in named if not (wt / f).is_file()]
        kind, result, passed = None, None, False
        if missing:
            fails = goals.Guard("red_fails", False, f"the red test's {', '.join(missing)} doesn't exist yet")
        else:
            ran = self._run_at_base(state)
            if isinstance(ran, goals.Guard):
                fails = goals.Guard("red_fails", False, ran.detail)
            else:
                kind, result, where = ran
                passed = kind == "pass"
                fails = goals.Guard("red_fails", kind == "red", {
                    "red": f"the red test fails against the code as it was ({where}: exit {result.exit_code}), as it must",
                    "pass": f"the red test passes against the code as it was ({where}: exit 0), so the behaviour "
                            "already exists or the test proves nothing",
                }.get(kind, f"the red test didn't run ({where}: exit {result.exit_code})"))
        mine = {f.casefold() for f in state.get("files") or []}
        extra = [p for p in self._net_changes(wt, base)
                 if p.casefold() not in mine and posixpath.basename(p) != "conftest.py" and not adding.brought(s, p, worktree.checkout_head(wt), base)]
        suite = self.loop.collect_suite(s, wt)
        expected = self._expected(state) if not missing else None
        return [fails, *([expected] if expected is not None else []),
                goals.Guard("red_only_tests", not extra, "only the task's test files changed" if not extra else
                            f"the task also changed {', '.join(extra)}, and a red task changes only its test files"),
                goals.suite_guard(baseline, None if suite["suite_error"] else tuple(suite["suite_node_ids"]),
                                  tuple(suite["suite_collection_errors"]), wt, tuple(red["files"])),
                goals.passing_guard(state["baseline"].get("passing"), self.loop.passing(s, wt)),
                goals.protected_guard(goals.protected_changes(wt, base, tuple(state["protected"])))], passed, result or fails.detail

    # Part C: a goal that already holds ----------------------------------------------------

    def verify_satisfied(self, state: dict) -> list[goals.Guard]:
        """★ report_already_satisfied, checked by the system, never taken on trust. With the loop's other guards
        (the whole suite's IDs, protected paths, skipped and xfailed), all of these must hold:
          1. the red test exists in the final state;
          2. at the task's start commit, with only the red-test files (and changed conftest.py) copied in, the
             red test PASSES: exit 0, which is exactly the claim;
          3. the task's net change touches only those files and conftest.py."""
        red = state.get("red")
        if not red:
            return [goals.Guard("satisfied", False, "only a plan task's goal can be reported as already satisfied")]
        wt, base = Path(state["wt_path"]), state["base"]
        gone = [f for f in red["files"] if not (wt / f).is_file()]
        exists = goals.Guard("red_test_exists", not gone, "the red test exists" if not gone else
                             f"the red test's {', '.join(gone)} doesn't exist, so nothing shows the goal holds")
        if gone:
            return [exists]
        ran = self._run_at_base(state)
        if isinstance(ran, goals.Guard):
            at_base = goals.Guard("passes_at_base", False, ran.detail)
        else:
            kind, result, where = ran
            exit_code = result.exit_code
            at_base = goals.Guard("passes_at_base", kind == "pass",
                                  f"the red test passes at the start commit ({where}: exit 0)" if kind == "pass" else
                                  f"the red test doesn't pass at the start commit ({where}: exit {exit_code}), so the "
                                  "goal doesn't already hold")
        allowed = {f.casefold() for f in red["files"]}
        extra = [p for p in self._net_changes(wt, base)
                 if p.casefold() not in allowed and posixpath.basename(p) != "conftest.py"]
        only_tests = goals.Guard("only_tests_changed", not extra,
                                 "the task changed only the red-test files" if not extra else
                                 f"the task also changed {', '.join(extra)}, so the goal didn't hold without a change")
        return [exists, at_base, only_tests]


def outcome(state: dict) -> tuple[str, str | None, str | None]:
    """A finished (or paused) coding-loop run, as a plan task's (status, stop reason, text)."""
    if state["status"] == "paused":
        pause = state.get("pause")
        if state.get("joining"):
            return "stopped", "interrupted", "stopped while its finished work joined the plan's branch"
        if pause == "asking":
            m = messages.get(state["asking"])
            if m.status == messages.WAITING:
                return "stopped", "question", f"asked {m.id}: {' '.join(m.text.split())}"
            return "stopped", "interrupted", f"stopped with a question to {m.asked} open, in iteration {state['next']}"
        if pause == "setup":
            return "stopped", "setup", state["setup"]
        if pause == "checkin":
            return "stopped", "checkin", "paused at " + _checkin_text(state)
        return "stopped", "interrupted", f"interrupted in iteration {state['next']}"
    if state.get("done"):
        return "done", None, None
    reason = state.get("stop_reason") or ""
    if reason == "satisfied_at_base":
        claim = next((i.get("claim") for i in reversed(state["iterations"]) if i.get("claim")), "")
        return "satisfied_at_base", None, f"the goal already held at {state['base'][:12]}: {claim}"
    checked = [i for i in state["iterations"] if i.get("guards")]
    last = checked[-1] if checked else None
    cut = describe.tries_cut_off(sum(bool(i.get("cut_off")) for i in state["iterations"]), len(state["iterations"]))
    lost = f"; {cut}" if cut else ""  # ★ why it really ended, said wherever its reason is (commit 24.0)
    if reason == "stopped at a check-in":
        return "stopped", "checkin", f"{STOP_TEXTS['checkin_stop']}: " + _checkin_text(state)
    if reason == goal_loop.DAILY_CAP:
        return "stopped", "daily_cap", STOP_TEXTS["daily_cap_during"]
    if reason == "integration":
        return "failed", "integration", last["join_failed"] if last else "its work conflicts with the plan's branch"
    if last is not None and last.get("join_failed"):
        return "failed", "max_iterations", f"out of tries: {last['join_failed']}"
    if last is not None and last.get("exit_code") == 0 and not last.get("done"):
        return "failed", "honest_done_refused", last.get("verdict", "the check passed, but a guard failed")
    if reason == "budget_usd":
        return "failed", "budget", f"the task's budget ran out after {len(state['iterations'])} iteration(s){lost}"
    return "failed", "max_iterations", (f"{len(state['iterations'])} iteration(s) and not done{lost}"
                                        + (f": {last['verdict']}" if last else ""))


def _checkin_text(state: dict) -> str:
    last = state["iterations"][-1] if state["iterations"] else {}
    why = ((f"config edited and restored, no net change: {', '.join(last['config'])}" if last.get("config_restored")
            else f"config changed: {', '.join(last['config'])}") if last.get("config") else "scheduled")
    done = "; that iteration was otherwise done" if last.get("done") else ""
    return (f"the check-in after iteration {len(state['iterations'])} ({why}{done}): "
            f"{last.get('summary', '')}").rstrip(": ")


# Reading a run: read_runs and /runs ------------------------------------------------------

def _counts(c: dict | None) -> dict[str, int] | None:
    if not c:
        return None
    k = goals.Counts(**c)
    return {"collected": k.collected, "skipped": k.skipped, "xfailed": k.xfailed}


def _log_last_summary(session: Session, state: dict, it: dict) -> str:
    """The last iteration's summary, from its log note: the plan and what's next, besides the DONE line."""
    path = session.active_vault / "logs" / f"{state['goal_slug']}-{it['nn']:02d}.md"
    text = path.read_text("utf-8") if path.is_file() else ""
    plan = re.search(r"^## Plan\s*\n+(.+?)(?=\n## |\Z)", text, re.S | re.M)
    nxt = re.search(r"^## Next\s*\n+(.+?)(?=\n## |\Z)", text, re.S | re.M)
    parts = [it.get("summary") or ""]
    if plan:
        parts.append("plan: " + " ".join(plan.group(1).split()))
    if nxt:
        parts.append("next: " + " ".join(nxt.group(1).split()))
    return " · ".join(p for p in parts if p)


def task_summary(session: Session, t: PlanTask, limits: dict[str, Any] | None = None) -> dict[str, Any]:
    limits = limits or {}
    batches = t.batches or []
    out: dict[str, Any] = {"id": t.task_id, "summary": t.summary, "status": t.status, "stop_reason": t.stop_reason,
                           "iterations": t.iterations, "max_iterations": limits.get("max_iterations"),
                           "cost_usd": round(t.cost_usd, 6), "budget_usd": limits.get("budget_usd"),
                           "tokens_in": 0, "tokens_out": 0, "resumed": max(len(batches) - 1, 0),
                           "batches": [{"started": b.get("started"), "iterations": b.get("iterations"),
                                        "cost_usd": b.get("cost"), "stop": b.get("stop")} for b in batches]}
    if t.status == "satisfied_at_base":
        out["satisfied_at_base"] = {"sha": t.satisfied_sha, "evidence": t.text}
    if t.text:
        out["question" if t.stop_reason == "question" else "checkin" if t.stop_reason == "checkin" else "note"] = t.text
    if t.run_id is None:
        return out
    tot = ledger.totals(run_id=t.run_id)
    out.update(tokens_in=tot.prompt_cache_hit + tot.prompt_cache_miss, tokens_out=tot.completion,
               cost_usd=round(tot.cost_usd, 6))
    try:
        state = goal_loop.load_state(t.run_id)
    except GoalError:
        return out
    b = t.baseline or {}
    out["baseline"] = {"text": goal_loop.baseline_text(b), "empty": bool(b.get("empty")), "reason": b.get("reason"),
                       "exit_code": b.get("exit_code"), "left_out": b.get("dropped") or [],
                       "suite_tests": len(b.get("suite_node_ids") or []) if "suite_node_ids" in b else None,
                       "red_test": b.get("red_test"), "red_test_exit_code": b.get("red_exit")}
    checked = [i for i in state["iterations"] if i.get("guards")]
    last = checked[-1] if checked else None
    guard = lambda name: next((g["detail"] for g in last["guards"] if g["name"] == name), None) if last else None  # noqa: E731
    out["honest_done"] = {
        "baseline": _counts((t.baseline or {}).get("counts")),
        "baseline_exit_code": (t.baseline or {}).get("exit_code"),
        "last_check": None if last is None else {"exit_code": last["exit_code"], **({"not_run": last["not_run"]} if last.get("not_run") else {}), **(_counts(last["counts"]) or {})},
        "missing_node_ids": None if last is None else last.get("missing_node_ids"),
        "protected_changed": None if last is None else last.get("protected_changed"),
        "verdict": None if last is None else last.get("verdict"),
        "whole_suite": guard("suite"),
        "counterfactual": guard("counterfactual") or guard("expected_pass"),
    }
    if state["iterations"]:
        it = state["iterations"][-1]
        out["last_iteration"] = _log_last_summary(session, state, it)
        out["log"] = f"[[logs/{state['goal_slug']}-{it['nn']:02d}]]"
    out["guards"] = [] if last is None else [{"name": g["name"], "held": bool(g["held"]), "detail": g["detail"]}
                                             for g in last["guards"]]
    out["iteration_summaries"] = [{"n": i["n"], "summary": i.get("summary", ""),
                                   "verdict": i.get("verdict")}
                                  for i in state["iterations"]]
    return out


@activity.recorded("read_runs", lambda s, plan_ref=None: (
    ("plan", plan_ref) if plan_ref else ("folder", f"{s.active}:plans/")))
def read_runs(session: Session, plan_ref: str | None = None) -> dict[str, Any]:
    """How a plan run went, as JSON for Claude (and /runs), at most 12,000 characters."""
    reconcile_merged(session)
    if plan_ref:
        slug, v = plans.resolve(session, plan_ref)
        run = planruns.for_plan(session.active, v.id) if v.id else None
        if run is None:
            raise RunError(f"plan {slug} v{v.version} hasn't run; Mohamed starts it from the plan's page")
    else:
        run = planruns.latest(session.active)
        if run is None:
            raise RunError(f"no plan has run in {session.active} yet")
    repo = session.active_repo
    limits: dict[str, dict[str, Any]] = {}
    try:
        for f in _task_fields(session, queue.get(run.plan_change_id)):
            limits[str(f.get("id"))] = {"max_iterations": f.get("max_iterations"), "budget_usd": f.get("budget_usd")}
    except (queue.UnknownProposal, OSError):
        pass
    try:
        head = worktree.head_of(repo, run.branch)
        stat = _git(repo, "diff", "--stat", f"HEAD...{run.branch}").rstrip()
    except (worktree.WorktreeError, subprocess.CalledProcessError):
        head, stat = None, f"(branch {run.branch} is gone)"
    out: dict[str, Any] = {
        "plan": f"{run.slug}-v{run.version}", "slug": run.slug, "version": run.version, "run_id": run.id,
        "branch": run.branch, "head": head, "diffstat_against_main": stat or "(no changes)",
        "status": run.status, "stop_reason": run.stop_reason, "stop_text": run.stop_text,
        "started_at": run.started_at, "ended_at": run.ended_at,
        "merged_sha": run.merged_sha,
        "tasks": [task_summary(session, t, limits.get(t.task_id)) for t in planruns.tasks(run.id)],
    }
    said = followed.of_plan(session, run)
    if said["rows"] or said["left"]:  # the orchestrator's judgement, not a check (commit 22a)
        out["decisions_as_the_orchestrator_judges"] = [
            {"decision": r["text"], "verdict": r["verdict"], "why": r["why"], "tasks": r["tasks"]} for r in said["rows"]] + [
            {"decision": t, "verdict": "not checked", "why": said["why"], "tasks": []} for t in said["left"]]
    if run.final_output is not None or run.stop_reason == "final_suite":
        out["final_suite"] = {"passed": False, "output": run.final_output or ""}
    elif run.status == "done":
        out["final_suite"] = {"passed": True}
        if not run.closed and head is not None:  # ★ it passed alone, and main may have moved since
            from . import closing

            files, unknown = closing.fits_main(session, run)
            out["conflicts_with_main"] = list(files) if not unknown else f"not known: {unknown}"
    return cap_output(out)


def cap_output(out: dict[str, Any], limit: int = MAX_READ_RUNS_CHARS) -> dict[str, Any]:
    """Trim the oldest iteration summaries first (t1's first ones) until the JSON fits, and say so."""
    def size() -> int:
        return len(json.dumps(out, ensure_ascii=False))

    dropped = 0
    for t in out["tasks"]:
        while size() > limit and t.get("iteration_summaries"):
            t["iteration_summaries"].pop(0)
            dropped += 1
            out["trimmed"] = (f"left out the {dropped} oldest iteration summaries to stay under {limit:,} characters; "
                              "each task's last_iteration and log link are kept")
    if size() > limit and out.get("final_suite", {}).get("output"):
        out["final_suite"]["output"] = "[… cut]\n" + out["final_suite"]["output"][-2000:]
        out["trimmed"] = (out.get("trimmed", "") + "; the final suite's output was cut to its end").lstrip("; ")
    if size() > limit:
        out["diffstat_against_main"] = out["diffstat_against_main"][:1000] + "\n[… cut]"
        out["trimmed"] = (out.get("trimmed", "") + "; the diffstat was cut").lstrip("; ")
    return out


def format_runs(summary: dict[str, Any]) -> str:
    """read_runs' summary, for a person (/runs)."""
    lines = [f"plan {summary['plan']} · run {summary['run_id']} · {summary['status']}"
             + (f" ({summary['stop_reason']}: {summary['stop_text']})" if summary.get("stop_reason") else "")
             + (f" · closed: branch merged at {summary['merged_sha'][:7]}" if summary.get("merged_sha") else ""),
             f"branch {summary['branch']} at {(summary['head'] or '?')[:7]}"]
    for t in summary["tasks"]:
        of_iters = f" of {t['max_iterations']}" if t.get("max_iterations") else ""
        of_budget = f" of ${t['budget_usd']:.2f}" if isinstance(t.get("budget_usd"), (int, float)) else ""
        lines.append(f"  {t['id']} · {t['summary']} · {t['status']}"
                     + (f" ({t['stop_reason']})" if t.get("stop_reason") else "")
                     + f" · {t['iterations']}{of_iters} iterations · ${t['cost_usd']:.4f}{of_budget}"
                     + f" · ↑ {t['tokens_in']:,} ↓ {t['tokens_out']:,}")
        if t.get("resumed"):
            stops = ", ".join(str(b.get("stop") or "running") for b in t.get("batches", []))
            lines.append(f"      resumed {t['resumed']} time{'s' if t['resumed'] != 1 else ''}; each run stopped: {stops}")
        if t.get("satisfied_at_base"):
            sat = t["satisfied_at_base"]
            lines.append(f"      satisfied_at_base at {(sat.get('sha') or '?')[:12]}: {sat.get('evidence')}")
        if t.get("baseline"):
            bl = t["baseline"]
            red = f"; red test: {bl['red_test']}" if bl.get("red_test") else ""
            lines.append(f"      {bl['text']}{red}")
        hd = t.get("honest_done")
        if hd and hd.get("last_check"):
            b, c = hd.get("baseline") or {}, hd["last_check"]
            start = "empty" if (t.get("baseline") or {}).get("empty") else b.get("collected")
            lines.append(f"      check: {describe.check_ran(c.get('exit_code'), c.get('not_run'))}, collected {c.get('collected')} (start "
                         f"{start}), skipped {c.get('skipped')}, xfailed {c.get('xfailed')}"
                         + (f"; missing: {', '.join(hd['missing_node_ids'])}" if hd.get("missing_node_ids") else "")
                         + (f"; protected changed: {', '.join(hd['protected_changed'])}"
                            if hd.get("protected_changed") else ""))
            if hd.get("verdict"):
                lines.append(f"      {hd['verdict']}")
            if hd.get("counterfactual"):
                lines.append(f"      counterfactual: {hd['counterfactual']}")
        for key in ("question", "checkin", "note"):
            if t.get(key):
                lines.append(f"      {key}: {t[key]}")
        if t.get("last_iteration"):
            lines.append(f"      last: {t['last_iteration']}  {t.get('log', '')}")
    fs = summary.get("final_suite")
    if fs:
        lines.append("  final suite: " + ("passed" if fs["passed"] else "FAILED"))
        if not fs["passed"] and fs.get("output"):
            lines += ["    " + ln for ln in fs["output"].rstrip().splitlines()[-20:]]
    lines.append("  diff --stat against your checkout:")
    lines += ["    " + ln for ln in summary["diffstat_against_main"].splitlines()]
    if summary.get("trimmed"):
        lines.append(f"  ({summary['trimmed']})")
    return "\n".join(lines)
