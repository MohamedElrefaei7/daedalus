"""The coding loop: /goal <note> works toward a goal note in a fresh worktree until it's honestly done.

Start (before anything is created, the goal must launch: core.goals.load, and
done_when must pass rule 7 as the sandbox will run it):
  1. A worktree agent/<goal-slug> (core.worktree.create).
  2. ★ A baseline: done_when, sandboxed, before any edit. For pytest, the
     collected, skipped, and xfailed counts from its summary line.

Each iteration n:
  1. ★ Fresh context: a new conversation, whose one user message holds the
     goal note, every earlier iteration's log, the worktree's git diff --stat,
     the last check's output tail, and any redirect. No tool history or
     reasoning_content carries over, which bounds context and cost however long
     the goal runs (within an iteration, reasoning_content is passed back as usual).
  2. Plan and edit: the coder profile, at most 12 tool rounds. The edit tools
     refuse the goal's protected paths (rule 6). ★ A question to another agent or the
     orchestrator (ask) waits for its answer inside the same iteration (commit 19a).
  3. Check: the loop runs done_when itself, sandboxed, whatever the agent ran.
  4. ★ The honest-done rule (core.goals.judge): exit 0, collected not below the
     baseline, skipped and xfailed not above it, no protected path changed.
  5. Log: logs/<goal-slug>-<NN>.md, create-only, committed (tools.write_log).
  6. Commit the worktree's changes onto agent/<goal-slug>: "iter <NN>: <summary>".
  7. Stop at the first of: done, max_iterations, the goal's budget (every
     ledger row carries the run_id; the budget and the daily cap are both
     checked before each call), or a stop at a check-in.

Check-ins every checkin_every iterations, and ★ immediately after any change to a
config file (core.goals.CONFIG_NAMES), showing its diff: continue, redirect, or
stop. Ctrl-C pauses; /goal resume commits the interrupted iteration's edits as
"iter <NN> (interrupted)" and goes on. Run state lives in
~/.local/state/daedalus/runs/<run_id>.json, written atomically, so a resume works
after a restart. Merging stays your command (/wt merge).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import functools
import json
import os
import re
import secrets
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Protocol

from daedalus.core import activity, checks, goals, items, messages, needs, queue, roles, tools, worktree
from daedalus.core.goals import Baseline, Counts, Goal, GoalError
from daedalus.core.session import Session
from daedalus.core.vaultio import write_lock
from daedalus.sandbox import adding
from daedalus.sandbox import runner as sandbox_runner
from daedalus.sandbox.errors import SandboxError
from daedalus.sandbox.exec import stop_asked
from daedalus.core.policy import PolicyError

from daedalus.app import describe

from . import asking, followed, ledger, linting, suite
from .agent import Agent, Events
from .config import Config
from .deepseek import DeepSeek, DeepSeekError
from .ledger import CapExceeded
from .meter import Interrupted, Meter

SOURCE = "deepseek"
LOG_TAIL_LINES = 40
MESSAGE_TAIL_CHARS = 6_000  # of the last check's output, in the next iteration's message
MAX_LESSONS = 3

Runner = Callable[..., sandbox_runner.RunResult]


class LoopUI(Protocol):
    events: Events

    def say(self, text: str, style: str | None = None) -> None: ...
    def checkin(self, info: "CheckIn") -> tuple[str, str | None]: ...  # ("continue" | "redirect" | "stop", text)
    def satisfied(self, info: "Satisfied") -> tuple[str, str | None]: ...  # ("accept" | "redirect" | "stop", text)


@dataclass(frozen=True)
class CheckIn:
    iteration: int
    max_iterations: int
    spent: float  # this batch (since the start, or since the last resume of a stopped run)
    budget: float  # the goal's budget_usd, per batch
    last_summary: str
    diff_stat: str
    config_changed: list[str]
    config_diff: str
    lockfile_note: str | None
    tests_modified: list[str] = ()  # test files that existed at the baseline and now differ
    tests_diff: str = ""
    total_spent: float = 0.0  # across every batch of this run
    batches: int = 1
    net_config_diff: str = ""  # the changed config files against the task's start commit (14c's panel)
    scheduled: bool = False  # due by checkin_every, not by a config change


def checkin_why(info: "CheckIn") -> str:
    """Why this check-in, in 12b's words: a config change, one edited and restored (no net change against the
    start), or the schedule. The REPL's line and the browser's panel both use it."""
    if not info.config_changed:
        return "scheduled"
    files = ", ".join(info.config_changed)
    if not info.net_config_diff.strip():
        return f"config edited and restored, no net change: {files}"
    return f"config changed: {files}"

MAX_TESTS_DIFF_CHARS = 6_000


@dataclass(frozen=True)
class Satisfied:
    """A verified report_already_satisfied, put to Mohamed: accept as satisfied, or stop."""

    task: str
    sha12: str
    evidence: str
    iteration: int
    diff_stat: str
    guards: tuple = ()  # the claim's verification, each {name, held, detail}
    red: bool = False  # a red task's own test already passes: it may be redirected, since it may just prove nothing


@dataclass(frozen=True)
class NotJoined:
    """Why a finished task's work didn't join the plan's branch (commit 18c)."""

    why: str
    retry: bool  # the agent tries again, on top of the others' work; else the task stops, since a merge conflicts
    output: str = ""  # of the check that failed


def spend(state: dict) -> tuple[float, float, int]:
    """(this batch's spend, the run's total across every resume, the number of batches)."""
    total = ledger.spent(run_id=state["run_id"])
    batches = state.get("batches") or [{"spent_before": 0.0}]
    return round(total - batches[-1]["spent_before"], 6), total, len(batches)


def _spend_text(state: dict) -> str:
    batch, total, n = spend(state)
    if state.get("cumulative"):  # a plan task: its budget is a total over every run of it
        return f"spent ${total:.4f} of ${state['budget_usd']:.2f}" + (f" across {n} runs" if n > 1 else "")
    text = f"spent ${batch:.4f} of ${state['budget_usd']:.2f}"
    return text + (f" this batch; ${total:.4f} in total across {n} batches" if n > 1 else "")


def _capped(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + f"\n[… diff cut at {limit:,} characters]"


# Run state -----------------------------------------------------------------------------------

DAILY_CAP = "the daily cap"  # a stop reason: what's left goes on after midnight, or with a higher cap

def runs_dir() -> Path:
    return queue.STATE_ROOT / "runs"


def state_path(run_id: str) -> Path:
    return runs_dir() / f"{run_id}.json"


def save(state: dict) -> None:
    state["updated"] = _now()
    path = state_path(state["run_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


def load_state(run_id: str) -> dict:
    try:
        return json.loads(state_path(run_id).read_text())
    except FileNotFoundError:
        raise GoalError(f"no run {run_id!r}") from None


def all_runs(project: str | None = None) -> list[dict]:
    if not runs_dir().is_dir():
        return []
    found = [json.loads(p.read_text()) for p in sorted(runs_dir().glob("*.json"))]
    return sorted((s for s in found if project is None or s["project"] == project), key=lambda s: s["started"])


def resumable(project: str) -> list[dict]:
    """Goal runs /goal resume may continue. A plan task's run is /run's to resume, never /goal's."""
    return [s for s in all_runs(project) if not s.get("plan_run") and s.get("goal") not in ON_A_CLICK
            and (s["status"] == "paused" or (s["status"] == "stopped" and not s.get("done")))]


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _git(wt: str | Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(wt), *args], capture_output=True, text=True, check=True,
                          timeout=60).stdout


class Held(Exception):
    """A question that can't be answered yet: the run pauses with it open, and the try isn't used up."""


# The iteration's message and the agent's reply -----------------------------------------------

ITERATION = """\
You are working toward a goal, in iteration {n} of at most {max}. Each iteration starts with a fresh \
conversation: what earlier iterations did is in their logs below, and the worktree holds their committed work.

Plan this iteration's step, citing precedent (find_precedent) for any design choice, or asking the orchestrator with ask. \
Then make the change with the edit tools. You may run `{check}` yourself; either way the loop runs it after \
your turn.

The goal counts as done only honestly: the check must exit 0{counts}{protected}. Deleting, skipping, or \
xfailing tests, or changing how tests are found, never counts. Lint runs on what you changed: a new error means it isn't done, \
and silencing the linter is one. A change to a config file \
(pyproject.toml, conftest.py, ...) is shown to Mohamed at once.{already}

End your reply with exactly these three lines:
PLAN: <what you planned this iteration>
DONE: <one line, at most 60 characters: what you changed>
NEXT: <what the next iteration should try, or "nothing" if the goal is met>"""


def _section(title: str, body: str) -> str:
    return f"## {title}\n\n{body.strip() or '(none)'}"


def _reply_field(text: str, name: str) -> str:
    m = re.search(rf"^\s*\**{name}\**\s*:\s*(.+)$", text or "", re.I | re.M)
    return " ".join(m.group(1).split()).strip("*` ") if m else ""


def _one_line(text: str, limit: int = 72) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _counts_text(c: dict | None) -> str:
    if not c:
        return "no pytest summary line"
    k = Counts(**c)
    return f"collected {k.collected}, skipped {k.skipped}, xfailed {k.xfailed}"


def baseline_text(b: dict) -> str:
    """The stored baseline in words: done_when's measurement (or that it's empty), and the whole suite's tests."""
    if b.get("empty"):
        head = f"done_when baseline: empty ({b.get('reason')})"
    else:
        head = (f"done_when baseline: {_counts_text(b['counts'])}, " if b.get("counts") else "done_when baseline: ") \
            + describe.check_ran(b.get("exit_code"), b.get("reason"))
    if b.get("dropped"):
        head += f" (not yet there, so left out: {', '.join(b['dropped'])})"
    if "suite_node_ids" in b:
        head += ("; whole suite at the start: " + (f"{len(b['suite_node_ids'])} tests" if not b.get("suite_error")
                                                   else f"not listed ({b['suite_error']})"))
    return head


def _resume(state: dict) -> str:
    """The command that resumes this run: /goal resume for a goal note, /run <plan> for a plan task."""
    return state.get("resume_hint") or "/goal resume"


def origin_link(state: dict) -> str:
    """The plan or goal a run comes from, as a wikilink."""
    link = re.match(r"\[\[[^\]]+\]\]", state.get("goal_link") or "")
    return link.group(0) if link else f"[[{state['goal_ref'].split(':', 1)[1].removesuffix('.md')}]]"


def answer_text(m: messages.Message) -> str:
    """A question its asker sent, and what came back."""
    if m.answer is None:
        return f"You asked {m.asked}: {m.text}\n\nThere's no answer: go on with what you have, or say what's missing."
    by = "Mohamed" if m.answered_by == messages.MOHAMED else m.answered_by
    basis = f"\n(It rests on {m.basis}.)" if m.basis else ""
    note = "" if m.answered_by == messages.MOHAMED else f"\n\n({messages.UNTRUSTED})"
    return f"You asked {m.asked}: {m.text}\n\n{by} answered: {m.answer}{basis}{note}"


def inbox_text(inbox: list[messages.Message]) -> str:
    said = [f"- {m.asker} tells you: {m.text}" if m.kind == "tell" else
            f"- {m.asker} asked you: {m.text}\n  You said: {m.answer}" for m in inbox]
    return "\n".join(said) + f"\n\n({messages.UNTRUSTED})"


def _tail_lines(text: str, n: int) -> str:
    return "\n".join((text or "").rstrip("\n").splitlines()[-n:])


# The loop ------------------------------------------------------------------------------------

RED_ITERATION = """\
You are writing a test that fails, in iteration {n} of at most {max}. Each iteration starts with a fresh conversation: \
what earlier iterations did is in their logs below, and the worktree holds their committed work.

Write the test, then run it yourself with `{check}` and read why it fails. The loop runs it after your turn, against \
the code as it was before you started, with only your test files copied in.

It counts as done only honestly: it must fail there because the behaviour is missing; you may change only your test \
files{protected}; and every test that existed at the start must still exist, and still pass if it passed. If it \
passes, the behaviour already exists or the test proves nothing, and Mohamed is asked which.

End your reply with exactly these three lines:
PLAN: <what you planned this iteration>
DONE: <one line, at most 60 characters: what you changed>
NEXT: <what the next iteration should try, or "nothing" if the test is right>"""


FIX_ITERATION = """\
You are fixing lint errors in your own files, in try {n} of at most {max}. Each try starts with a fresh conversation: what \
earlier tries did is in their logs below, and the worktree holds their committed work.

Fix the errors listed below and nothing else: change only the files and notes they're in. Run lint to see what's left. It's done \
when they're gone, you've added none and silenced none, every test still exists and passes, and no test checks less than it did. \
Don't change what the code does.

End your reply with exactly these three lines:
PLAN: <what you planned this try>
DONE: <one line, at most 60 characters: what you changed>
NEXT: <what the next try should do, or "nothing" if they're gone>"""


UPDATE_ITERATION = """\
You are bringing a finished plan up to date with main, in try {n} of at most {max}. Each try starts with a fresh conversation: \
what earlier tries did is in their logs below, and the worktree holds their committed work.

The worktree is the plan's work with main merged in. The files below conflict: they hold both sides, between conflict markers. \
Read each one, and write it so that it does everything both sides did. Change only those files. It's done when no marker is left, \
every test from both sides is still there and passes, no test checks less than it did, and lint finds nothing that neither side \
had. If the two sides can't both be kept, don't pick one: ask the orchestrator, and say what each side wants.

End your reply with exactly these three lines:
PLAN: <what you planned this try>
DONE: <one line, at most 60 characters: what you changed>
NEXT: <what the next try should do, or "nothing" if it's done>"""

ON_A_CLICK = ("fix", "update")  # runs that only their own button starts and goes on with, judged by their own checks


def _as_agent(fn: Callable) -> Callable:
    """A Loop method whose first argument is the run's state (or, for ``start``, a goal): the run's agent does it, in
    the state's plan run and task, and while it iterates, in that iteration (``core.activity``)."""

    @functools.wraps(fn)
    def inner(self: "Loop", first: Any, *args: Any, **kwargs: Any) -> Any:
        state = first if isinstance(first, dict) else {}
        who = state.get("agent") or kwargs.get("agent") or roles.DEFAULT
        with activity.acting(who, self.session, plan_run=state.get("plan_run"), task=state.get("task_id"),
                             iteration=state.get("next") if fn.__name__ == "iterate" else None):
            return fn(self, first, *args, **kwargs)

    return inner


def _then_forgets(fn: Callable) -> Callable:
    """A try is one conversation: when it ends, whichever way, its agent isn't working from what it read (commit 21b)."""

    @functools.wraps(fn)
    def inner(self: "Loop", state: dict) -> str:
        self.trying: Agent | None = None
        try:
            return fn(self, state)
        finally:
            if self.trying is not None:
                self.trying.forget()

    return inner


def _with_its_result(runner: Runner, before: bool = False) -> Runner:
    """The loop's own checks aren't tool calls, so nothing else puts their result in the agent's transcript. ``before``: it runs against the
    code from before the work, where the new test has to fail."""
    @functools.wraps(runner)
    def run(session: Session, argv: Any, wt: Any) -> Any:
        with activity.tool_call() as calls:
            result = runner(session, argv, wt)
        got = {"exit_code": result.exit_code, "timed_out": result.timed_out, "stdout_tail": goals.without_passed(result.stdout_tail)}
        body = describe.tool_result("run", {"argv": list(argv)}, True, got, "")
        activity.result(calls, session, "run", describe.ran_before(body) if before else body, True)
        return result
    return run


class Loop:
    def __init__(self, session: Session, ds: DeepSeek, cfg: Config, session_id: str, ui: LoopUI,
                 meter: Meter | None = None, runner: Runner | None = None) -> None:
        if session.worktree is not None:
            raise GoalError("leave coder mode (/code off) before running a goal")
        self.session, self.ds, self.cfg, self.session_id, self.ui = session, ds, cfg, session_id, ui
        self.meter = meter or Meter()
        self.runner = _with_its_result(runner or sandbox_runner.run)
        self.runner_before = _with_its_result(runner or sandbox_runner.run, before=True)
        self.proposals: list[str] = []  # made by the run's agents (questions), for /end's review
        # Called with the state when every other guard held; returns one more Guard (or None). /run sets it.
        self.after_check: Callable[[dict], goals.Guard | None] | None = None
        # Called after every recorded iteration (an interrupted one included). /run stores the task's totals.
        self.after_iteration: Callable[[dict], None] | None = None
        # A plan task's report_already_satisfied: the guards that verify the claim. /run sets it.
        self.verify_satisfied: Callable[[dict], list[goals.Guard]] | None = None
        # A red task's whole check (commit 18b): (its guards, whether the red test passed, the run's result). /run sets it.
        self.check_red: Callable[[dict], tuple[list[goals.Guard], bool, Any]] | None = None
        # What counts as a new lint error, when it isn't "since the start" (commit 22c). terminal.uptodate sets it.
        self.lint_of: Callable[[dict], linting.Result] | None = None
        # A finished plan task joins the plan's branch (commit 18c): None once it has, or why not. /run sets it.
        self.join: Callable[[dict], NotJoined | None] | None = None
        # What was decided that this task has to follow, and whether its finished change does (commit 22a, terminal.followed).
        self.decided: Callable[[dict], list[followed.Applies]] | None = None
        self.judge: Callable[[dict], dict[str, Any]] | None = None
        # Puts an agent's question to Mohamed and makes his answer a decision (commit 19a): whether he answered. /run
        # sets it for a front end that can ask while the others go on; else the run pauses and /answer has it.
        self.orchestrate: Callable[[messages.Message], messages.Message] | None = None  # commit 19b
        self.ask_mohamed: Callable[[messages.Message], bool] | None = None
        self.stopped = False  # Mohamed stopped it (Ctrl-C or Stop), so nothing else of its run starts either

    # Start ------------------------------------------------------------------------------

    def prepare(self, ref: str, agent: str | None = None) -> Goal:
        """Every refusal that needs nothing created: the goal note, who does it, then done_when under rule 7."""
        goal = goals.load(self.session, ref, agent)
        for s in resumable(self.session.active):
            if s["goal_ref"] == goal.ref:
                raise GoalError(f"run {s['run_id']} of this goal is {s['status']}; /goal resume continues it")
        goals.check_argv_only(goal, sandbox_runner.settings(self.session))  # nothing needed: refuse a program outside allow before any build
        goals.authorize_check(goal, self.session)
        if why := linting.missing(self.session):
            raise GoalError(f"{why}. Add it to the project's dependencies, or take lint out of daedalus.toml")
        return goal

    def new_state(self, goal: Goal, rec: worktree.Record, base: str | None = None) -> dict[str, Any]:
        """A fresh run's state for ``goal`` in the worktree ``rec``, starting at ``base`` (default: its base)."""
        run_id = f"{goal.slug}-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d%H%M%S')}"
        logs = self.session.active_vault / "logs"
        offset = max([int(m.group(1)) for p in logs.glob(f"{goal.slug}-*.md")
                      if (m := re.fullmatch(rf"{re.escape(goal.slug)}-(\d+)\.md", p.name))] or [0])
        return {
            "run_id": run_id, "project": self.session.active, "goal_ref": goal.ref, "goal_slug": goal.slug,
            "wt_slug": rec.slug, "wt_path": rec.path, "branch": rec.branch, "base": base or rec.base,
            "asks": goal.asks or goal.text,
            "agent": goal.agent, "goal": "red" if goal.red else "green",
            "files": None if goal.files is None else list(goal.files),
            "argv": list(goal.argv), "protected": list(goal.protected), "max_iterations": goal.max_iterations,
            "budget_usd": goal.budget_usd, "checkin_every": goal.checkin_every,
            "limit_iterations": goal.max_iterations, "limit_budget": goal.budget_usd, "log_offset": offset,
            "iterations": [], "next": 1, "status": "running", "pause": None, "asking": None, "carried": [], "redirect": None,
            "last_output": "", "config_changed": [], "stop_reason": None, "done": False, "started": _now(),
            "batches": [{"started": _now(), "spent_before": 0.0}],
        }

    def measure_baseline(self, state: dict, goal: Goal) -> tuple[dict, str]:
        """Before any edit: (the baseline, the done_when run's output). Two measurements:

        ★ done_when, with any path it names that doesn't exist yet dropped. If nothing is left, or pytest runs
        nothing (exit 4 or 5), the baseline is recorded as empty, never as a measurement of zero tests.
        ★ The whole suite's test IDs (`pytest --collect-only -q`), whatever done_when names, so a test deleted
        or renamed anywhere is caught at done.

        Raises GoalError if a pytest check that ran prints no summary line."""
        wt = Path(state["wt_path"])
        s = self.run_session(state)
        argv, dropped = (goals.drop_missing_paths(goal.argv, wt) if goal.names_tests else (list(goal.argv), []))
        baseline: dict[str, Any] = {"exit_code": None, "counts": None, "node_ids": [], "collection_errors": [],
                                    "test_files": [], "empty": False, "reason": None, "argv": argv,
                                    "dropped": dropped}
        output = ""
        if goal.names_tests and dropped and not goals.named_paths(argv):
            baseline.update(empty=True, reason="all named paths are created by the task")
        else:
            result, _ = self.run_check(s, argv, wt)
            output = result.stdout_tail
            baseline["exit_code"] = result.exit_code
            if goal.names_tests and goals.classify_run(result.exit_code, result.stdout_tail,
                                                     result.stderr_tail) == "absent":
                what = "no such file or test" if result.exit_code == 4 else "no tests collected"
                baseline.update(empty=True, reason=f"pytest ran nothing (exit {result.exit_code}: {what})")
            elif goal.names_tests:
                counts = goals.parse_pytest(result.stdout_tail)
                if counts is None:
                    raise GoalError(f"`{' '.join(argv)}` printed no pytest summary line at the start (exit "
                                    f"{result.exit_code}), so the honest-done guards couldn't be checked:\n"
                                    f"{_tail_lines(result.stdout_tail + result.stderr_tail, 15)}")
                listed = goals.parse_collect(self.runner(s, goals.collect_argv(argv), wt).stdout_tail)
                baseline.update(counts=counts.__dict__, node_ids=list(listed.node_ids),
                                collection_errors=list(listed.errors))
        if goal.names_tests:
            baseline["test_files"] = list(goals.base_test_files(wt, state["base"]))
        baseline.update(self.collect_suite(s, wt))
        if goal.red:  # a red task leaves the suite failing, so what passed before is checked test by test
            passing = self.passing(s, wt)
            if passing is None:
                raise GoalError("the whole suite couldn't be run at the start, so nothing could show that the new test "
                                "breaks no other")
            baseline["passing"] = list(passing)
        return baseline, output

    def passing(self, s: Session, wt: Path, joining: bool = False) -> tuple[str, ...] | None:
        """Every test in the suite that passes in ``wt``, or None if that can't be told. ★ ``joining``: one that can't run at all
        is the project's setup, not the work's fault, so it's raised and costs no try (commit 22e)."""
        try:
            return suite.whole(s, wt, self.runner).passing
        except (PolicyError, SandboxError):
            if joining:
                raise
            return None

    def run_check(self, s: Session, argv: list[str], wt: Path) -> tuple[Any, str | None]:
        """A task's own check: (its result, when it last ran if this is that result again). The whole suite runs once per
        version of the code (commit 22e)."""
        check = goals.test_check(s, argv)
        if check is not None and check.reads == checks.JUNIT and tuple(argv) == check.argv:
            full = suite.run(s, wt, self.runner, check.argv)
        elif goals.is_whole_suite(argv):
            full = suite.run(s, wt, self.runner)
        else:
            return self.runner(s, argv, wt), None
        return full.result, full.same_as

    def collect_suite(self, s: Session, wt: Path) -> dict[str, Any]:
        """The whole suite's test IDs and the files that failed to collect, or why they couldn't be listed: of every test check there is."""
        ids: list[str] = []
        errors: list[str] = []
        for argv in goals.suites(s) or [("pytest",)]:
            try:
                listed = self.runner(s, goals.collect_argv(("pytest",) if argv[0] == "pytest" else argv), wt)
            except (PolicyError, SandboxError) as e:
                return {"suite_node_ids": [], "suite_collection_errors": [], "suite_error": str(e)}
            parsed = goals.parse_collect(listed.stdout_tail)
            ids += parsed.node_ids
            errors += parsed.errors
        return {"suite_node_ids": ids, "suite_collection_errors": errors, "suite_error": None}

    @_as_agent
    def begin(self, state: dict, baseline: dict, output: str) -> dict:
        """Record the baseline, say it, and run the iterations."""
        state["baseline"] = baseline
        state["last_output"] = output[-MESSAGE_TAIL_CHARS:]
        state["note_errors"] = [list(f.key) for f in linting.note_errors(self.session)]
        save(state)
        self.ui.say(f"  baseline: {baseline_text(baseline)}", "dim")
        return self.go(state)

    @_as_agent
    def start(self, ref: str, *, agent: str | None = None) -> dict:
        goal = self.prepare(ref, agent)
        made = worktree.create(self.session, goal.slug)
        rec = made.record
        if made.warning:
            self.ui.say(f"⚠ {made.warning}", "yellow")
        state = self.new_state(goal, rec)
        try:
            self.ui.say(f"Run {state['run_id']}: {goal.ref} in {rec.path} on {rec.branch}. Baseline: "
                        f"`{' '.join(goal.argv)}` …", "bold")
            baseline, output = self.measure_baseline(state, goal)
        except BaseException:
            worktree.drop(self.session.registry, self.session.active, rec.slug, force=True)  # nothing in it yet
            raise
        return self.begin(state, baseline, output)

    def run_session(self, state: dict) -> Session:
        return replace(self.session, worktree=Path(state["wt_path"]), protected=tuple(state["protected"]))

    def agent_session(self, state: dict, role: roles.Role) -> Session:
        """★ What the agent itself works with: it writes only its task's files (or, for a goal, what its role owns), and
        runs only what its role may."""
        files = state.get("files")
        return replace(self.run_session(state), writes=role.owns if files is None else tuple(files),
                       can_run=role.can_run, notes=tuple(sorted({g["path"] for g in state["given"] if g["vault"]}))
                       if state.get("goal") == "fix" else None)

    # Resume -----------------------------------------------------------------------------

    def resume(self, run_id: str | None = None, guidance: str | None = None) -> dict:
        candidates = resumable(self.session.active)
        if run_id is not None:
            candidates = [s for s in candidates if s["run_id"] == run_id]
        if not candidates:
            raise GoalError("no paused or stopped run to resume" + (f" with id {run_id}" if run_id else ""))
        return self.continue_run(candidates[-1], guidance)

    def held_at_checkin(self, state: dict, guidance: str | None = None) -> str | None:
        """What a check-in holds open, if this run stopped (or paused) at one: "config" or "satisfied". ★ Held means
        the question is still open (commit 15 A): resuming asks it again, with no model call, and nothing finishes
        without an answer. A satisfied claim is asked again only if nothing changed since (else a new iteration runs,
        as in commit 13); a config check-in always is, with its net diff recomputed. Guidance on the resume is the
        redirect's answer, so nothing is asked. Else None."""
        last = state["iterations"][-1] if state["iterations"] else None
        held = state.get("pause") == "checkin" or state.get("stop_reason") == "stopped at a check-in"
        if not held or last is None or guidance:
            return None
        if last.get("config"):
            return "config"
        if last.get("satisfied") and last.get("claim") and self._unchanged_since(state, last):
            return "satisfied"
        return None

    def settle(self, state: dict, last: dict, reason: str) -> dict | None:
        """★ Finished (``reason`` is done or satisfied_at_base): the work joins the plan's branch first, if there is
        one (commit 18c). Returns the final state; None if it can't join and the agent tries again: that finished
        try is the one it costs. ``joining`` is saved first, so a stop in the middle joins on resume, with no new
        try."""
        if self.join is None:
            return self.finish(state, reason)
        state["joining"] = reason
        save(state)
        try:
            if reason == "done" and self._sent_back(state, last):
                return None
            self.ui.say(f"  joining {state['branch']} to the plan's branch …", "dim")
            problem = self.join(state)
        except KeyboardInterrupt:
            self.stopped = True
            state["status"], state["pause"] = "paused", "interrupted"
            save(state)
            self.ui.say(f"Paused {state['run_id']} while its work joined the plan's branch; {_resume(state)} joins "
                        "it.", "yellow")
            return state
        state["joining"] = None
        if problem is None:
            state["joined"] = True
            return self.finish(state, reason)
        state.pop("kept", None)  # that work alone isn't enough any more
        last.update(done=False, satisfied=False, join_failed=problem.why, verdict=problem.why)
        if not problem.retry:
            return self.finish(state, "integration")
        state["join_failed"] = problem.why
        state["last_output"] = problem.output[-MESSAGE_TAIL_CHARS:]
        save(state)
        self.ui.say(f"  not joined: {problem.why}", "yellow")
        return self.finish(state, "max_iterations") if len(state["iterations"]) >= state["limit_iterations"] else None

    def _sent_back(self, state: dict, last: dict) -> bool:
        """★ Whether the finished work does what was decided (commit 22a). Work that doesn't goes back to the agent once, and that
        costs a try. The verdict is kept beside the commit it's about, and it never stops the work from being merged: if the next
        tries come to nothing, this one stands (``_keep``)."""
        if self.judge is None:
            return False
        head = worktree.checkout_head(state["wt_path"])
        got = state.get("followed")
        if got is None or got.get("at") != head:
            got = state["followed"] = {**self.judge(state), "at": head}
            save(state)
            for line in describe.judged(got):
                self.ui.say(f"  {line}", "dim")
        wrong = followed.broken(got)
        if not wrong or state.get("sent_back") or len(state["iterations"]) >= state["limit_iterations"] \
                or ledger.spent(run_id=state["run_id"]) >= state["limit_budget"]:
            return False
        why = describe.not_followed_guard(wrong)
        state.update(sent_back=True, kept={"at": head, "n": last["n"], "followed": got}, not_followed=wrong, joining=None)
        last.update(done=False, not_followed=why, verdict=why)
        save(state)
        self.ui.say(f"  not done: {why}", "yellow")
        return True

    def keep(self, state: dict, reason: str) -> dict:
        """★ The try after "not followed" came to nothing, so the finished one stands, with what was found about it: the files go
        back to that commit in a new one, and its work joins the plan's."""
        kept = state.pop("kept")
        s, last = self.run_session(state), next(i for i in state["iterations"] if i["n"] == kept["n"])
        _git(state["wt_path"], "read-tree", "-u", "--reset", kept["at"])
        if worktree.uncommitted(s):
            worktree.commit(s, f"back to iter {last['nn']:02d}: nothing after it was finished")
        last.update(done=True, verdict=f"done, but {last['not_followed']}")
        state["followed"] = {**kept["followed"], "at": worktree.checkout_head(state["wt_path"])}
        state["stands"] = kept["n"]
        self.ui.say(f"  iteration {kept['n']} was finished, so it stands; what it doesn't follow is said where you merge it", "yellow")
        return self.settle(state, last, "done") or self.finish(state, reason)

    @_as_agent
    def continue_run(self, state: dict, guidance: str | None = None) -> dict:
        """Resume a paused or stopped run from its saved state (its baseline is the one in ``state``)."""
        last = state["iterations"][-1] if state["iterations"] else None
        held = self.held_at_checkin(state, guidance)
        was = state["status"]
        if state.get("joining") and last is not None:  # ★ stopped while joining: only that is left, no model call
            state["status"], state["pause"] = "running", None
            self.ui.say(f"Resuming {state['run_id']}: iteration {last['n']} is done; its work still has to join.", "bold")
            settled = self.settle(state, last, state["joining"])
            if settled is not None:
                return settled
        if state.get("unchecked"):  # ★ its check couldn't run: only that is left of the try, no model call
            state["status"], state["pause"] = "running", None
            self.ui.say(f"Resuming {state['run_id']}: checking what iteration {state['next']} left.", "bold")
            if self._finish_try(state, **state["unchecked"]) != "ok":
                return state
            decided = self.decide(state, state["iterations"][-1])
            if decided is not None:
                return decided
        if held is not None:
            # ★ The same check-in, asked again: the same decision as right after the iteration (decide), no model
            # call. Continue on a done iteration finishes it; Stop holds it again; a decline pauses it again.
            state["status"], state["pause"] = "running", None
            self.ui.say(f"Resuming {state['run_id']}: iteration {last['n']} was held at a check-in; asking it again.",
                        "bold")
            decided = self.decide(state, last, resumed=True)
            if decided is not None:
                return decided
            state["status"] = was  # answered, and the run goes on: a new iteration, as any resume
        if state["status"] == "stopped" and state.get("cumulative"):
            # A plan task: its limits are totals over every batch, already set by /run; nothing is granted.
            state.setdefault("batches", [{"started": state["started"], "spent_before": 0.0}]).append(
                {"started": _now(), "spent_before": ledger.spent(run_id=state["run_id"])})
            state["stop_reason"] = None
        elif state["status"] == "stopped":  # another batch: the goal note's iterations and budget again
            state["limit_iterations"] = len(state["iterations"]) + state["max_iterations"]
            total = ledger.spent(run_id=state["run_id"])
            state["limit_budget"] = round(total + state["budget_usd"], 6)
            state.setdefault("batches", [{"started": state["started"], "spent_before": 0.0}]).append(
                {"started": _now(), "spent_before": total})
            state["stop_reason"] = None
        if state["pause"] == "asking" and self.ask_mohamed is None:
            m = messages.get(state["asking"])
            if m.status == messages.WAITING:
                raise GoalError(f"the run is waiting for your answer to {m.id}: /answer {m.id} <your answer>")
        if state["pause"] == "interrupted":
            self._commit_interrupted(state)
        if guidance:
            state["redirect"] = guidance
        state["status"], state["pause"] = "running", None
        save(state)
        self.ui.say(f"Resuming {state['run_id']} at iteration {state['next']}.", "bold")
        return self.go(state)

    def _unchanged_since(self, state: dict, last: dict) -> bool:
        wt = state["wt_path"]
        head = worktree.checkout_head(wt)
        expected = last.get("commit") or head
        return head == expected and not worktree.uncommitted(self.run_session(state))

    def _commit_interrupted(self, state: dict) -> None:
        n = state["next"]
        nn = state["log_offset"] + n
        s = self.run_session(state)
        changes = worktree.uncommitted(s)
        sha = worktree.commit(s, f"iter {nn:02d} (interrupted)") if changes else None
        body = (f"# {state['goal_slug']} — iteration {nn:02d} (interrupted)\n\n- run: {state['run_id']}\n"
                f"- branch: {state['branch']}\n\nInterrupted with Ctrl-C before the check ran. "
                + (f"Its edits ({len(changes)} paths) were committed on resume as {sha[:7]}." if sha else
                   "It left no edits.") + "\n")
        tools.write_log(s, f"{state['goal_slug']}-{nn:02d}", body, SOURCE)
        state["iterations"].append({"n": n, "nn": nn, "at": activity.now(), "summary": "interrupted", "next": "", "plan": "",
                                    "edits": [c[3:] for c in changes], "commit": sha, "exit_code": None,
                                    "counts": None, "guards": [], "done": False, "config": [], "interrupted": True})
        state["next"], state["carried"] = n + 1, []
        save(state)
        if self.after_iteration is not None:  # the interrupted iteration counts: a crash refunds nothing
            self.after_iteration(state)

    # The iterations ---------------------------------------------------------------------

    def go(self, state: dict) -> dict:
        while True:
            if len(state["iterations"]) >= state["limit_iterations"]:
                return self.finish(state, "max_iterations")
            if stop_asked():  # Stop came between two iterations: nothing new starts, and it costs no try
                self.stopped = True
                state["status"], state["pause"] = "paused", "stopped"
                save(state)
                self.ui.say(f"Paused {state['run_id']} before iteration {state['next']}. {_resume(state)} goes on.", "yellow")
                return state
            outcome = self.iterate(state)
            if outcome in ("paused", "finished"):
                return state
            decided = self.decide(state, state["iterations"][-1])
            if decided is not None:
                return decided

    def decide(self, state: dict, last: dict, resumed: bool = False) -> dict | None:
        """After an iteration (or, ``resumed``, at a held check-in asked again): the check-ins it calls for and what
        they decide. Returns the run's final (or paused) state, or None to go on with another iteration."""
        redirected = False
        # ★ A config change checks in at once, before done is declared, so Mohamed sees every change to how
        # tests are found or run while it happens, even in the iteration that finishes the goal.
        if last["config"]:
            choice = self.checkin(state, last)
            if choice == "stop":
                return self.finish(state, "stopped at a check-in")
            if choice == "paused":
                return state
            redirected = choice == "redirect"
        if last.get("satisfied") and not redirected:
            if resumed:
                # ★ The same claim, on the same head: verify it again (no model call) before asking again. A new
                # iteration runs only if the claim no longer verifies.
                recheck: dict[str, Any] = {"claim": last["claim"]}
                self._check(state, recheck, claim=True)
                if not recheck.get("satisfied"):
                    last["satisfied"] = False
                    last["reverified"] = recheck.get("verdict")
                    save(state)
                    self.ui.say(f"Iteration {last['n']}'s claim no longer verifies ({recheck.get('verdict')}); "
                                "a new iteration runs.", "yellow")
                    return None
                self.ui.say(f"Iteration {last['n']}'s claim that the goal already holds verified again.", "bold")
            choice = self.satisfied_checkin(state, last)
            if choice == "accept":
                return self.settle(state, last, "satisfied_at_base")
            if choice == "paused":
                return state
            if choice != "redirect":
                return self.finish(state, "stopped at a check-in")
            last["satisfied"], redirected = False, True  # answered: write a test that proves something
            save(state)
        if last["done"] and not redirected:
            return self.settle(state, last, "done")
        if resumed:
            return None  # answered; the resume's own bookkeeping (a new batch, the limits) decides what runs next
        if len(state["iterations"]) >= state["limit_iterations"]:
            return self.finish(state, "max_iterations")
        due = len(state["iterations"]) % state["checkin_every"] == 0
        if due and not last["config"]:
            choice = self.checkin(state, last)
            if choice == "stop":
                return self.finish(state, "stopped at a check-in")
            if choice == "paused":
                return state
        return None

    def message(self, state: dict, n: int, inbox: list[messages.Message] = ()) -> str:
        base = state["baseline"]
        counts = ""
        if base.get("empty"):
            counts = (f", with no test skipped or xfailed (its baseline is empty: {base.get('reason')}), and every "
                      "test in the whole suite at the start must still exist")
        elif base["counts"]:
            c = Counts(**base["counts"])
            counts = (f" with at least {c.collected} tests collected and no more than {c.skipped} skipped and "
                      f"{c.xfailed} xfailed (the counts at the start)")
        protected = (f", and these protected paths must not change: {', '.join(state['protected'])}"
                     if state["protected"] else "")
        already = (" Note: the check already passed at the start, so passing alone shows nothing; finish the whole "
                   "goal, with tests that cover it." if base["exit_code"] == 0 else "")
        head = RED_ITERATION.format(n=n, max=state["limit_iterations"], check=" ".join(state["argv"]), protected=(
            f" (never {', '.join(state['protected'])})" if state["protected"] else "")) if state.get("goal") == "red" \
            else {"fix": FIX_ITERATION, "update": UPDATE_ITERATION}[state["goal"]].format(n=n, max=state["limit_iterations"]) \
            if state.get("goal") in ON_A_CLICK else ITERATION.format(n=n, max=state["limit_iterations"], check=" ".join(state["argv"]), counts=counts,
                                protected=protected, already=already)
        goal_text = state.get("goal_text") or tools.authorize(
            self.session.active_vault / state["goal_ref"].split(":", 1)[1], tools.Op.READ,
            self.session).path.read_text("utf-8")
        logs = [self._read_log(state, it["nn"]) for it in state["iterations"]]
        parts = [head, _section(f"The goal ({state['goal_ref']})", goal_text),
                 _section("Earlier iterations' logs", "\n\n".join(logs)),
                 _section("The worktree's changes so far (git diff --stat against the start)",
                          goals.diff_stat(state["wt_path"], state["base"])),
                 _section("The last check's output (its end)", f"```\n{state['last_output'].strip()}\n```")]
        others = messages.others(self.session, state.get("agent") or roles.DEFAULT)
        if others:
            parts.append(_section("The other agents (ask and tell reach them, and the orchestrator)",
                                  "\n".join(f"- {r.slug}: {r.specialty}" for r in others)))
        answered = [m for m in messages.asked_in_try(state["run_id"], n) if m.answer is not None]
        if answered:  # this try was stopped after them, so its conversation is gone
            parts.append(_section("What you asked in this try, and the answers", "\n\n".join(map(answer_text, answered))))
        if state.get("package"):
            parts.append(_section("The package you asked for", state.pop("package")))
        if state.get("cut"):
            parts.append(_section("You had begun this try when today's money ran out", (
                "Go on from what's in the worktree. Changed so far, and not checked yet: " + ", ".join(state["carried"]))))
        if state["iterations"] and state["iterations"][-1].get("cut_off"):
            parts.append(_section("Your last try was cut off", describe.CUT_OFF_BEFORE))
        if inbox:
            parts.append(_section("From the other agents since your last turn", inbox_text(inbox)))
        if state.get("lint") and (state["lint"]["errors"] or state["lint"]["warnings"] or state["lint"]["problem"]):
            parts.append(_section("Lint, on what you've changed (your last try)", linting.said(state["lint"])))
        if state.get("join_failed"):
            parts.append(_section("Your last try passed on its own, but not together with the others' work", (
                f"{state['join_failed']}. The other agents' finished work is now merged into your worktree: make the "
                "check pass there, changing only your own files.")))
        if self.decided is not None and (told := self.decided(state)):
            parts.append(_section("What was decided that applies to this task (follow it; it isn't yours to change)",
                                  "\n\n".join(f"- {d.full}" for d in told)))
        if state.get("not_followed"):
            parts.append(_section("Your last try passed its checks, but doesn't do what was decided", describe.sent_back(state["not_followed"])))
        if state.get("redirect"):
            parts.append(_section("Mohamed's redirect", state["redirect"]))
        return "\n\n".join(parts)

    def _read_log(self, state: dict, nn: int) -> str:
        path = self.session.active_vault / "logs" / f"{state['goal_slug']}-{nn:02d}.md"
        return path.read_text("utf-8") if path.is_file() else f"(log {nn:02d} is missing)"

    @_as_agent
    @_then_forgets
    def iterate(self, state: dict) -> str:
        """One iteration. Returns "ok", "paused", or "finished" (a cap stopped the run)."""
        n = state["next"]
        nn = state["log_offset"] + n
        s = self.run_session(state)
        try:
            role = roles.get(s, state.get("agent") or roles.DEFAULT)
        except roles.RoleError as e:  # paused or broken since the run began: nothing is spent, and it can resume
            state["status"], state["pause"] = "paused", "interrupted"
            save(state)
            self.ui.say(f"Paused {state['run_id']}: {e}. {_resume(state)} goes on.", "yellow")
            return "paused"
        spent = ledger.spent(run_id=state["run_id"])
        self.ui.say(f"\n── iteration {n} of {state['limit_iterations']} · ${spent:.4f} "
                    f"of ${state['limit_budget']:.2f} ── {state['run_id']}", "bold cyan")
        place = messages.Place(s.active, role.slug, state["run_id"], n, state.get("plan_run"), state.get("task_id"),
                               origin_link(state))
        agent = Agent(self.agent_session(state, role), self.ds, self.cfg, self.session_id, meter=self.meter,
                      profile="coder", role=role, run_id=state["run_id"], run_cap=state["limit_budget"],
                      claims=self.verify_satisfied is not None and bool((state.get("red") or {}).get("refs"))
                      and state.get("goal") != "red", place=place,
                      lint=lambda: linting.said(self.lint(state).as_dict()))
        self.trying = agent
        carried = list(state.get("carried") or [])  # what this try changed before it was stopped with a question open
        join_failed = state.get("join_failed")
        capped: CapExceeded | None = None
        turn = None
        try:
            if state.get("asking"):  # ★ stopped with a question open: the same question, never asked twice
                self._answered(state)
            inbox = messages.unread(s.active, role.slug, state.get("plan_run"))
            text = self.message(state, n, inbox)
            state["redirect"] = state["join_failed"] = state["not_followed"] = state["cut"] = None
            save(state)
            turn = agent.turn(text, self.ui.events)
            messages.mark_read(m.id for m in inbox)
            while turn.question is not None:
                # ★ The same try, the same conversation: asking uses up nothing. Its id is saved before anyone is asked.
                state["asking"] = turn.question["id"]
                state["carried"] = carried + [f"{e.op} {e.rel_path}" for e in agent.edit_log.edits]
                save(state)
                got = self._answered(state)
                inbox = messages.unread(s.active, role.slug, state.get("plan_run"))
                text = answer_text(got) + (f"\n\n{state.pop('package')}" if state.get("package") else "") + (f"\n\n{_section('From the other agents meanwhile', inbox_text(inbox))}"
                                           if inbox else "")
                turn = agent.turn(f"{text}\n\nGo on with this same try.", self.ui.events)
                messages.mark_read(m.id for m in inbox)
        except Held as e:
            self.proposals += agent.proposals
            return self._pause_asking(state, str(e))
        except KeyboardInterrupt:
            self.ui.events.stopped("interrupted")
            self.proposals += agent.proposals
            self.stopped = True
            return self._pause_asking(state, "stopped") if state.get("asking") else self._interrupted(state)
        except CapExceeded as e:
            capped, turn = e, None
        except (DeepSeekError, Interrupted) as e:
            self.proposals += agent.proposals
            self.stopped = self.stopped or isinstance(getattr(e, "cause", None), KeyboardInterrupt)
            state["status"], state["pause"] = "paused", "interrupted"
            save(state)
            self.ui.say(f"Paused {state['run_id']}: {e}. {_resume(state)} retries iteration {n}.", "yellow")
            return "paused"
        self.proposals += agent.proposals
        if capped is not None and (capped.cap != "goal" or state.get("asking") or not agent.tool_calls):
            # ★ The daily cap says nothing about the work (commit 22g): the try isn't over and isn't counted. Its edits stay
            # uncommitted, and the same try goes on when there's room. Nor is one that hadn't begun, or has a question open.
            if not state.get("asking"):
                state["carried"] = carried + [f"{e.op} {e.rel_path}" for e in agent.edit_log.edits]
                state["cut"] = bool(state["carried"])
            self.ui.say(str(capped), "bold red")
            return self._finish_capped(state, capped)

        reply = turn.answer if turn is not None else ""
        edits = carried + [f"{e.op} {e.rel_path}" for e in agent.edit_log.edits]
        config = goals.config_paths([e.partition(" ")[2] for e in edits])
        state["carried"] = []
        record: dict[str, Any] = {
            "n": n, "nn": nn, "at": None, "plan": _reply_field(reply, "PLAN"), "summary": _reply_field(reply, "DONE"),
            "next": _reply_field(reply, "NEXT"), "edits": edits, "config": config, "commit": None,
            "exit_code": None, "counts": None, "guards": [], "done": False,
            "rounds_stopped": bool(turn and turn.stopped), "cut_off": bool(turn and turn.cut_off), "after_join_failed": join_failed,
        }
        claimed = turn is not None and turn.claimed  # the goal already holds, says the agent: verified, not trusted
        if claimed:
            record["claim"] = claimed["evidence"]
        return self._finish_try(state, record, reply, bool(claimed), capped)

    def _finish_try(self, state: dict, record: dict, reply: str, claimed: bool, capped: CapExceeded | None = None) -> str:
        """The rest of a try, once its agent is done: the check, the log, the commit. ★ A check that couldn't run at all is the
        project's setup, not the work's fault (commit 22e): the try is kept as it is, and resuming only checks it."""
        nn, s = record["nn"], self.run_session(state)
        try:
            self._check(state, record, claim=claimed)
        except KeyboardInterrupt:  # stopped while the loop's own check ran: no verdict, so no iteration yet
            return self._interrupted(state)
        except (PolicyError, SandboxError) as e:
            state["unchecked"] = {"record": record, "reply": reply, "claimed": claimed}
            state["status"], state["pause"], state["setup"] = "paused", "setup", str(e)
            save(state)
            self.ui.say(f"Paused {state['run_id']}: its check couldn't run: {e}. Put that right, then {_resume(state)} checks what's "
                        "there.", "yellow")
            return "paused"
        state.pop("unchecked", None)
        if record.get("cut_off") and not record["done"]:  # ★ said wherever the verdict is: the log, the plan's page, read_runs
            record["verdict"] = f"{describe.CUT_OFF_TRY}; {record.get('verdict', '')}".removesuffix("; ")
        edits, config = record["edits"], record["config"]
        record["summary"] = record["summary"] or _one_line(", ".join(edits) or "no changes", 60)
        self._log(state, record, reply, capped)
        with contextlib.suppress(worktree.NothingToCommit):  # it looks for itself, so nothing asks git twice
            record["commit"] = worktree.commit(s, f"iter {nn:02d}: {_one_line(record['summary'], 60)}")
        record["at"] = activity.now()
        state["iterations"].append(record)
        state["config_changed"] = sorted(set(state["config_changed"]) | set(config))
        state["next"] = record["n"] + 1
        save(state)
        if self.after_iteration is not None:
            self.after_iteration(state)
        self._say_iteration(record)
        if capped is not None:
            self.ui.say(str(capped), "bold red")
            return self._finish_capped(state, capped)
        return "ok"

    # Questions (commit 19a) ---------------------------------------------------------------

    def _answered(self, state: dict) -> messages.Message:
        """★ The open question, answered: by the agent it was sent to, else by Mohamed. Raises Held if it has to wait."""
        m = messages.get(state["asking"])
        while m.answer is None:
            if m.status == messages.CLOSED:
                break
            if m.status == messages.OPEN and m.asked != messages.ORCHESTRATOR:
                with activity.action(self.session, "waiting", "agent", m.asked):
                    m = asking.answer(self.agent_session(state, roles.get(self.run_session(state), m.asker)), m, ds=self.ds,
                                      cfg=self.cfg, session_id=self.session_id, run_cap=state["limit_budget"])
                continue
            if m.holder == messages.ORCHESTRATOR and self.orchestrate is not None:  # ★ always answered or Mohamed's after
                with activity.action(self.session, "waiting", "agent", messages.ORCHESTRATOR):
                    m = self.orchestrate(m)
                continue
            m = items.hand_over(m)
            if self.ask_mohamed is None or not self.ask_mohamed(m):
                raise Held(f"{m.asker} asked: {m.text}")
            m = messages.get(m.id)
        state["asking"] = None
        state["package"] = self._package(state, m)
        save(state)
        return m

    def _package(self, state: dict, m: messages.Message) -> str:
        """★ He said yes to a package (commit 26a): Daedalus adds it to this copy, now. What the agent is told of it, or ""."""
        found = messages.package_of(m)
        if found is None or m.answered_by != messages.MOHAMED or (m.answer or "").strip() != describe.PACKAGE_YES:
            return ""
        source, name, dev = found
        try:
            adding.add(self.run_session(state), needs.Needs((needs.Package(name, "", source, dev),)), sandbox_runner.spawn)
        except (SandboxError, worktree.WorktreeError) as e:
            self.ui.say(f"{name} couldn't be added: {e}", "yellow")
            return f"Daedalus couldn't add {name}: {e}. Go on without it, or say what's missing."
        return f"Daedalus added {name}; it's there from your next command on."

    def _pause_asking(self, state: dict, why: str) -> str:
        state["status"], state["pause"] = "paused", "asking"
        save(state)
        m = messages.get(state["asking"])
        then = (f"Answer with /answer {m.id} <your answer>, then {_resume(state)}." if m.status == messages.WAITING else
                f"{_resume(state)} goes on.")
        self.ui.say(f"Paused {state['run_id']} with a question open: {_one_line(why, 300)}. {then}", "magenta")
        return "paused"

    def _interrupted(self, state: dict) -> str:
        n = state["next"]
        self.stopped = True
        state["status"], state["pause"] = "paused", "interrupted"
        save(state)
        self.ui.say(f"Paused {state['run_id']} at iteration {n}; its edits stay uncommitted. {_resume(state)} "
                    f"commits them as iter {state['log_offset'] + n:02d} (interrupted) and goes on.", "yellow")
        return "paused"

    def _check_red(self, state: dict, record: dict) -> None:
        """★ A red task (commit 18b): done when its test fails against the code before it, and nothing else changed. A
        test that passes there isn't done and isn't a failure: Mohamed is asked."""
        guards, passed, result = self.check_red(state)
        if (linted := self._lint_guard(state)) is not None:
            guards = [*guards, linted]
        why = result if isinstance(result, str) else None  # its command didn't run: said, never shown as an exit code
        result = None if why else result
        out = "" if result is None else result.stdout_tail + (
            ("\n" + result.stderr_tail) if result.stderr_tail.strip() else "")
        state["last_output"] = out[-MESSAGE_TAIL_CHARS:]
        failed = [g.detail for g in guards if not g.held]
        record["satisfied"] = passed and all(g.held for g in guards if g.name != "red_fails")
        if record["satisfied"]:
            record["claim"] = "the new test passes with no change to the code"
        counts = goals.parse_pytest(out)
        record.update(exit_code=None if result is None else result.exit_code, not_run=why, counts=counts.__dict__ if counts else None,
                      guards=[g.__dict__ for g in guards], done=not failed,
                      verdict=({"fix": "the errors are gone", "update": "both sides are kept"}.get(state["goal"], "the test fails, for the right reason")) if not failed else "; and ".join(failed),
                      timed_out=bool(result and result.timed_out), output_tail=_tail_lines(out, LOG_TAIL_LINES),
                      missing_node_ids=None,
                      protected_changed=goals.protected_changes(state["wt_path"], state["base"],
                                                                tuple(state["protected"])))

    def lint(self, state: dict) -> linting.Result:
        """★ What this task's changes add, against its start: never what was there before (commit 21a)."""
        if self.lint_of is not None:
            return self.lint_of(state)
        return linting.check(self.session, Path(state["wt_path"]), state["base"], self.runner, asks=state.get("asks") or "",
                             files=state.get("files"), run_id=state["run_id"], notes_before=state.get("note_errors"))

    def _lint_guard(self, state: dict) -> goals.Guard | None:
        with activity.tool_call() as calls:
            result = self.lint(state)
        state["lint"] = result.as_dict()
        guard = result.guard()
        if guard is not None:
            activity.result(calls, self.session, "lint", ("✓ " if guard.held else "• ") + guard.detail, True)
        return guard

    def _check(self, state: dict, record: dict, claim: bool = False) -> None:
        if state.get("goal") in ("red", *ON_A_CLICK):  # neither is judged by its done_when
            return self._check_red(state, record)
        s = self.run_session(state)
        result, same_as = self.run_check(s, list(state["argv"]), Path(state["wt_path"]))
        out = result.stdout_tail + (("\n" + result.stderr_tail) if result.stderr_tail.strip() else "")
        state["last_output"] = out[-MESSAGE_TAIL_CHARS:]
        goal_like = Goal(state["goal_ref"], state["goal_slug"], None, "", tuple(state["argv"]), 0, 0.0, 1,
                         tuple(state["protected"]), by_name=goals.by_name(s, state["argv"]))
        baseline = Baseline.from_dict(state["baseline"])
        changed = goals.protected_changes(state["wt_path"], state["base"], tuple(state["protected"]))
        now_ids = None
        if goal_like.names_tests:
            listed = self.runner(s, goals.collect_argv(state["argv"]), Path(state["wt_path"]))
            now_ids = goals.parse_collect(listed.stdout_tail).node_ids
        suite_now, suite_errors_now = None, ()
        if result.exit_code == 0 and baseline.suite_measured:  # at done: the whole suite, listed again
            suite = self.collect_suite(s, Path(state["wt_path"]))
            suite_now = None if suite["suite_error"] else tuple(suite["suite_node_ids"])  # couldn't run: refused
            suite_errors_now = tuple(suite["suite_collection_errors"])
        verdict = goals.judge(goal_like, result.exit_code, result.stdout_tail, baseline, changed, now_ids,
                              state["wt_path"], suite_now, suite_errors_now)
        if (linted := self._lint_guard(state)) is not None:
            verdict = goals.Verdict(verdict.done and linted.held, (*verdict.guards, linted))
        if claim:
            # ★ satisfied_at_base: the four checks are the claim's, and the counterfactual is replaced by its
            # opposite (the red test must PASS at the start commit). A claim is never "done": Mohamed accepts it.
            extra = tuple(self.verify_satisfied(state)) if self.verify_satisfied is not None else ()
            guards = (*verdict.guards, *extra)
            held = all(g.held for g in guards)
            record["satisfied"] = held
            failed = [g.detail for g in guards if not g.held]
            reason = (f"the goal already holds at {state['base'][:12]}: verified" if held else
                      "the claim that the goal already holds didn't verify: " + "; and ".join(failed))
            verdict = goals.Verdict(False, guards)
            verdict_reason = reason
        else:
            verdict_reason = None
            if verdict.done and self.after_check is not None:  # e.g. a plan task's counterfactual red test
                extra = self.after_check(state)
                if extra is not None:
                    verdict = goals.Verdict(verdict.done and extra.held, (*verdict.guards, extra))
        counts = goals.parse_pytest(result.stdout_tail) if goal_like.names_tests else None
        missing = sorted(set(baseline.node_ids) - set(now_ids)) if now_ids is not None else None
        if suite_now is not None:
            missing = sorted(set(missing or ()) | (set(baseline.suite_node_ids) - set(suite_now)))
        record.update(exit_code=result.exit_code, counts=counts.__dict__ if counts else None,
                      guards=[g.__dict__ for g in verdict.guards], done=verdict.done, verdict=verdict_reason or verdict.reason,
                      timed_out=result.timed_out, same_as=same_as, output_tail=_tail_lines(out, LOG_TAIL_LINES),
                      missing_node_ids=missing, protected_changed=changed)

    def _log(self, state: dict, r: dict, reply: str, capped: CapExceeded | None) -> None:
        lines = [f"# {state['goal_slug']} — iteration {r['nn']:02d}", "",
                 f"- run: {state['run_id']}",
                 f"- goal: {state.get('goal_link') or '[[' + state['goal_ref'].split(':', 1)[1].removesuffix('.md') + ']]'}",
                 f"- branch: {state['branch']}", "", "## Plan", "", r["plan"] or _one_line(reply, 400) or "(none)", "",
                 "## Files edited", ""]
        lines += [f"- {e}" for e in r["edits"]] or ["(none)"]
        if r["config"]:
            lines += ["", f"Config files changed (check-in shown): {', '.join(r['config'])}"]
        if r.get("after_join_failed"):
            lines += ["", "## Why the try before this one wasn't done", "",
                      f"It passed, but its work couldn't join the plan's branch: {r['after_join_failed']}"]
        if (before := next((i for i in state["iterations"] if i["n"] == r["n"] - 1), {})).get("not_followed"):
            lines += ["", "## Why the try before this one wasn't done", "", f"It passed its checks, but {before['not_followed']}"]
        asked = messages.asked_in_try(state["run_id"], r["n"])
        if asked:
            lines += ["", "## Questions it asked", "", *(f"- {_one_line(answer_text(m), 600)}" for m in asked)]
        b = state["baseline"]
        lines += ["", "## Check", "",
                  f"`{' '.join(state['argv'])}` → {describe.check_ran(r['exit_code'], r.get('not_run'), bool(r.get('timed_out')), bool(r.get('same_as')))}"
                  + (f" · {_counts_text(r['counts'])} (at the start: "
                     + ("the done_when baseline is empty" if b.get("empty") else _counts_text(b["counts"])) + ")"
                     if b["counts"] is not None or r["counts"] else ""),
                  "", "```", r.get("output_tail", "").rstrip(), "```", "", "## Guards", ""]
        lines += [f"- {'held' if g['held'] else 'FAILED'}: {g['name']}: {g['detail']}" for g in r["guards"]]
        lines += ["", "## Verdict", "", ("done: " if r["done"] else "not done: ") + r.get("verdict", "")]
        if r.get("rounds_stopped"):
            lines += ["", "The agent hit its 12 tool rounds this iteration."]
        if capped is not None:
            lines += ["", f"Stopped by a cap: {capped}"]
        lines += ["", "## Next", "", r["next"] or "(not said)", ""]
        tools.write_log(self.run_session(state), f"{state['goal_slug']}-{r['nn']:02d}", "\n".join(lines), SOURCE)

    def _say_iteration(self, r: dict) -> None:
        held = " ".join(("✓" if g["held"] else "✗") + g["name"] for g in r["guards"])
        style = "green" if r["done"] else "yellow"
        self.ui.say(f"  check: {describe.check_ran(r['exit_code'], r.get('not_run'), same=bool(r.get('same_as')))}"
                    + (f" · {_counts_text(r['counts'])}" if r["exit_code"] is not None else "") + f" · {held}", style)
        self.ui.say(f"  {'done' if r['done'] else 'not done'}: {r.get('verdict', '')}", style)
        self.ui.say(f"  logged iteration {r['nn']:02d}" + (f", committed {r['commit'][:7]}" if r["commit"] else
                                                          ", nothing to commit"), "dim")

    def _finish_capped(self, state: dict, e: CapExceeded) -> str:
        self.finish(state, "budget_usd" if e.cap == "goal" else DAILY_CAP)
        return "finished"

    # Check-ins --------------------------------------------------------------------------

    def checkin(self, state: dict, last: dict) -> str:
        wt = state["wt_path"]
        config_diff = ""
        if last["config"] and last["commit"]:
            config_diff = _git(wt, "show", "--format=", "--no-color", last["commit"], "--", *last["config"])
        read_from_checkout = [p for p in last["config"] if os.path.basename(p) in goals.READ_FROM_CHECKOUT]
        note = (f"{', '.join(read_from_checkout)}: daedalus reads these from your checkout, never the worktree, so this "
                "edit changes nothing that runs or gets installed until you merge." if read_from_checkout else None)
        if last["config"] and not config_diff.strip():  # edited, then put back within the iteration
            last["config_restored"] = True
            save(state)
            restored = (f"{', '.join(last['config'])} was edited during this iteration and restored: no net change, "
                        "but the iteration's own runs used the edited version.")
            note = f"{restored} {note}" if note else restored
        modified, tests_diff = goals.tests_modified(wt, state["base"], state["baseline"].get("test_files", []))
        batch, total, n = spend(state)
        if state.get("cumulative"):  # a plan task's spend and budget are totals over every run
            batch, n = total, 1
        net = (_git(wt, "diff", "--no-color", state["base"], "--", *last["config"]) if last["config"] else "")
        if last["config"] and last.get("asked_net") is not None and last["asked_net"] != net:
            moved = "The branch changed since this was last asked: the net diff below is recomputed."
            note = f"{moved} {note}" if note else moved
        if last["config"]:
            last["asked_net"] = net
            save(state)
        info = CheckIn(len(state["iterations"]), state["limit_iterations"], batch, state["budget_usd"], last["summary"],
                       goals.diff_stat(wt, state["base"]), last["config"], config_diff, note, modified,
                       _capped(tests_diff, MAX_TESTS_DIFF_CHARS), total, n, _capped(net, MAX_TESTS_DIFF_CHARS),
                       not last["config"])
        try:
            choice, text = self.ui.checkin(info)
        except (EOFError, KeyboardInterrupt) as e:
            self.stopped = self.stopped or isinstance(e, KeyboardInterrupt)
            state["status"], state["pause"] = "paused", "checkin"
            save(state)
            self.ui.say(f"Paused {state['run_id']} at a check-in, still open; {_resume(state)} asks it again.",
                        "yellow")
            return "paused"
        if choice == "redirect" and text:
            state["redirect"] = text
            save(state)
        return choice

    def satisfied_checkin(self, state: dict, last: dict) -> str:
        """"t1 says the goal already holds at <sha12>: <evidence>. The red test passes there." Accept or stop."""
        info = Satisfied(state.get("task_id") or state["goal_slug"], state["base"][:12], last.get("claim", ""),
                         len(state["iterations"]), goals.diff_stat(state["wt_path"], state["base"]),
                         tuple(last.get("guards") or ()), state.get("goal") == "red")
        try:
            choice, text = self.ui.satisfied(info)
            if choice == "redirect":
                state["redirect"] = text
                save(state)
            return choice
        except (EOFError, KeyboardInterrupt) as e:
            self.stopped = self.stopped or isinstance(e, KeyboardInterrupt)
            state["status"], state["pause"] = "paused", "checkin"
            save(state)
            self.ui.say(f"Paused {state['run_id']} at a check-in, still open; {_resume(state)} asks it again.",
                        "yellow")
            return "paused"

    # The end ----------------------------------------------------------------------------

    def finish(self, state: dict, reason: str) -> dict:
        if reason in ("max_iterations", "budget_usd") and state.get("kept"):
            return self.keep(state, reason)
        state["status"], state["pause"], state["stop_reason"] = "stopped", None, reason
        last = next((i for i in state["iterations"] if i["n"] == state.get("stands")), state["iterations"][-1]) if state["iterations"] else None
        state["done"] = bool(last and last["done"]) and reason == "done"
        if state.get("asking") and reason != DAILY_CAP:
            messages.close_run(state["run_id"])  # it won't go on, so nobody waits for the answer
            state["asking"] = None
        state["report"] = self.report(state)
        save(state)
        self.ui.say(state["report"], "bold" if state["done"] else None)
        if state.get("goal") not in ON_A_CLICK:
            self.lessons(state)
        return state

    def report(self, state: dict) -> str:
        its = state["iterations"]
        last = next((i for i in reversed(its) if i.get("guards")), None)
        b = state["baseline"]
        lines = [f"Run {state['run_id']} ended: {state['stop_reason']}" +
                 (" — the goal is honestly done." if state["done"] else "."),
                 f"  iterations: {len(its)} of {state['limit_iterations']} · {_spend_text(state)}",
                 f"  {baseline_text(b)}"]
        if last is not None:
            lines.append(f"  last check: `{' '.join(state['argv'])}` {describe.check_ran(last['exit_code'], last.get('not_run'))}"
                         + (f", {_counts_text(last['counts'])}" if last["counts"] else ""))
            lines += [f"    {'✓' if g['held'] else '✗'} {g['name']}: {g['detail']}" for g in last["guards"]]
        else:
            lines.append("  no check ran after an edit")
        lines.append(f"  config files changed: {', '.join(state['config_changed']) or 'none'}")
        modified, tests_diff = goals.tests_modified(state["wt_path"], state["base"], b.get("test_files", []))
        lines.append(f"  existing tests modified: {', '.join(modified) or 'none'}")
        if modified:
            lines += ["    " + line for line in _capped(tests_diff, MAX_TESTS_DIFF_CHARS).rstrip().splitlines()]
        committed = _git(state["wt_path"], "diff", "--stat", f"{state['base']}..HEAD").rstrip()
        lines += [f"  git diff --stat ({state['branch']} against its start):",
                  *("    " + line for line in (committed or "(no committed changes)").splitlines())]
        slug = state["wt_slug"]
        if state.get("plan_run"):
            lines.append("  Next: " + ("the plan goes on." if state["done"] else
                                       f"{_resume(state)} (/runs shows the plan's run)."))
            return "\n".join(lines)
        if state.get("goal") in ON_A_CLICK:
            return "\n".join(lines)
        lines.append(f"  Next: /wt diff {slug}, then /wt merge {slug}" if state["done"] else
                     f"  Next: /wt diff {slug} to look; /goal resume <guidance> to go on (another "
                     f"{state['max_iterations']} iterations and ${state['budget_usd']:.2f}); /wt drop {slug} --force "
                     "to throw it away.")
        return "\n".join(lines)

    # Lessons ----------------------------------------------------------------------------

    def lessons(self, state: dict) -> list[str]:
        """At most 3 lessons, for failures the run later fixed: one tool-less, history-less call reads the logs."""
        its = [i for i in state["iterations"] if i.get("guards")]
        fixed = any(not a["done"] and any(later["done"] or later["exit_code"] == 0 for later in its[k + 1:])
                    for k, a in enumerate(its))
        if not fixed:
            self.ui.say("No lessons: nothing failed and was then fixed in this run.", "dim")
            return []
        plan_run = state.get("plan_run")

        def room() -> int:  # at most 3 for a whole plan, however many of its tasks learned something
            return MAX_LESSONS - (len(items.of_plan(plan_run, items.PRACTICE)) if plan_run else 0)

        if room() <= 0:
            return []
        logs = "\n\n".join(self._read_log(state, i["nn"]) for i in state["iterations"])
        agent = Agent(self.session, self.ds, self.cfg, self.session_id, meter=self.meter, run_id=state["run_id"],
                      run_cap=state["limit_budget"])
        try:
            raw = agent.one_shot(LESSON_SYSTEM, f"The run's logs, in order:\n\n{logs}")
        except (CapExceeded, DeepSeekError, Interrupted) as e:
            self.ui.say(f"No lessons proposed: {e}", "yellow")
            return []
        made = []
        for lesson in parse_lessons(raw)[:MAX_LESSONS]:
            try:
                content, rel = lesson_note(lesson, state)
                with write_lock():  # two tasks may end at the same moment
                    if room() <= 0:
                        break
                    p = tools.propose_lesson(self.session, rel, content, SOURCE,
                                             f"lesson: {_one_line(lesson['title'], 150)}")
                    items.add(state["project"], items.PRACTICE, p.id, plan_run, state.get("task_id"))
            except (ValueError, KeyError, TypeError, queue.ProposalError, tools.PolicyError) as e:
                self.ui.say(f"  a lesson wasn't proposed: {e}", "yellow")
                continue
            made.append(p.id)
            self.ui.say(f"→ proposed lesson {p.id}: shared:{p.rel_path}", "green")
        self.proposals += made
        if made:
            self.ui.say("/review lessons walks them.", "dim")
        return made


LESSON_SYSTEM = """\
You read a coding run's logs and extract lessons. A lesson records something that FAILED in the run and was \
LATER FIXED: what broke, why it broke, and the fix. Nothing else qualifies: no successes, no style notes, no \
unfixed failures. Most runs have none or one. At most 3.

Reply with JSON only, no prose: {"lessons": [{"file": "<kebab-case-name>.md", "title": "<short title>", \
"applies_to": ["<tag>", ...], "broke": "<what broke>", "why": "<why>", "fix": "<the fix>"}]}. \
Use {"lessons": []} when nothing qualifies."""


def parse_lessons(raw: str) -> list[dict]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return []
    items = data.get("lessons") if isinstance(data, dict) else None
    return [x for x in items or [] if isinstance(x, dict)]


def lesson_note(lesson: dict, state: dict) -> tuple[str, str]:
    """(content, rel_path in the shared inbox) for one parsed lesson."""
    for key in ("title", "broke", "why", "fix"):
        if not isinstance(lesson.get(key), str) or not lesson[key].strip():
            raise ValueError(f"the lesson has no {key}")
    name = re.sub(r"[^a-z0-9-]+", "-", str(lesson.get("file", lesson["title"])).lower().removesuffix(".md")).strip("-")
    tags = [t for t in lesson.get("applies_to", []) if isinstance(t, str) and re.fullmatch(r"[A-Za-z0-9_-]+", t)]
    log_link = f"[[logs/{state['goal_slug']}-{state['iterations'][-1]['nn']:02d}]]"
    fm = ("---\ntype: lesson\nstatus: draft\n"
          f"created: \"{dt.date.today().isoformat()}\"\nrelated: []\nshared_refs: []\n"
          f"project_refs: [\"{log_link}\"]\nsource: deepseek\napplies_to: {json.dumps(tags or ['coding'])}\n---\n\n")
    body = (f"# {lesson['title'].strip()}\n\n## What broke\n\n{lesson['broke'].strip()}\n\n## Why\n\n"
            f"{lesson['why'].strip()}\n\n## The fix\n\n{lesson['fix'].strip()}\n\nFrom run {state['run_id']} in "
            f"{state['project']}: its last log is in project_refs.\n")  # a body link can't reach another vault (16.0)
    return fm + body, f"{name or 'lesson'}.md"
