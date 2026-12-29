"""Commit 18c: a plan's tasks run at once, each in its own copy of the plan's branch, and join it when they're done.

Worktrees, edits, commits and joins are real, and so is what a check says (parallel.Truth runs the tests that are
there). Only DeepSeek is scripted, by task, because the agents' threads interleave.
"""

from __future__ import annotations

import subprocess
import threading
import time

import pytest
from core_conftest import git, head, own
from parallel import ByTask, Several, Truth, small_repo, writes
from test_loop import Runner, goal, plain, proj, project, pytest_out, turn  # noqa: F401  (proj is a fixture)
from test_planrun import make_plan, runner_for, statuses, task, with_spec

from daedalus.core import activity, planruns, worktree
from daedalus.core.planruns import RunError
from daedalus.sandbox import config
from daedalus.sandbox.exec import stopping
from daedalus.terminal import loop, planrun, schedule

A = {"files": ["src/a.py"], "red_test": ["tests/test_a.py::test_a"], "done_when": "pytest -q tests/test_a.py", "after": []}
B = {"files": ["src/b.py"], "red_test": ["tests/test_b.py::test_b"], "done_when": "pytest -q tests/test_b.py", "after": []}


@pytest.fixture
def two(tmp_path, monkeypatch, _golden_git_world):
    """Two tasks that need nothing from each other: backend's t1 changes src/a.py, tests' t2 changes src/b.py."""
    return project(tmp_path, monkeypatch, "two", lambda w: (small_repo(w), own(w, "tests", ["**"]), with_spec(w)))


def plan(w, *more, t1=(), t2=(), slug="mathx"):
    return make_plan(w, task("t1", **{**A, **dict(t1)}), task("t2", **{**B, "agent": "tests", **dict(t2)}), *more,
                     slug=slug)


def show(w, run, path: str) -> str:
    return git(w.alpha_repo, "show", f"{run.branch}:{path}")


def gate(barrier: threading.Barrier, replies: list) -> list:
    """The first reply only once every other agent has asked for its first: they really are at work together."""
    first, *rest = replies
    return [lambda: (barrier.wait(10), first)[1], *rest]


# Both at once --------------------------------------------------------------------------------------------

def test_two_agents_work_at_once_and_their_work_joins_the_plans_branch(two) -> None:
    """Break 8's target too: nothing but Mohamed's merge moves main."""
    plan(two)
    main, both = head(two.alpha_repo), threading.Barrier(2)
    fake = ByTask({"t1": gate(both, turn(*writes(a="A = 0"))), "t2": gate(both, turn(*writes(b="B = 0")))})
    run = runner_for(two, fake, Several(), Truth()).run("mathx")
    assert (run.status, statuses(run.id)) == ("done", [("t1", "done", None), ("t2", "done", None)])
    assert (show(two, run, "src/a.py"), show(two, run, "src/b.py")) == ("A = 0\n", "B = 0\n")
    assert git(two.alpha_repo, "diff", "--name-only", main, "HEAD", "--", ".", ":!vault") == "", \
        "main is Mohamed's: only his merge brings it code"  # the agents' log notes are committed there, as before
    for branch_commit in git(two.alpha_repo, "rev-list", f"{main}..{run.branch}").split():
        assert not worktree.contains(two.alpha_repo, "HEAD", branch_commit), "an agent's commit reached main"
    assert (two.alpha_repo / "src/a.py").read_text() == "A = 1\n"
    assert set(worktree.records("alpha")) == {run.wt_slug}, "a joined task's copy is gone"
    assert "agent/plan-mathx-v1--" not in git(two.alpha_repo, "branch", "--list")


def test_every_event_belongs_to_the_agent_and_task_that_did_it(two) -> None:
    """Break 9 target: two loops interleaved call by call, and nothing of one shows as the other's."""
    plan(two)
    turns, order, both = [threading.Event() for _ in range(5)], [], threading.Barrier(2)

    def step(n, reply):  # both are in their first call before either goes on; then t1 and t2 take strict turns
        def go():
            if n < 2:
                both.wait(10)
            assert turns[n].wait(10)
            order.append(n)
            turns[n + 1].set()
            return reply
        return go

    turns[0].set()
    one, two_ = turn(*writes(a="A = 0"), done="one is done"), turn(*writes(b="B = 0"), done="two is done")
    fake = ByTask({"t1": [step(0, one[0]), step(2, one[1])], "t2": [step(1, two_[0]), step(3, two_[1])]})
    run = runner_for(two, fake, Several(), Truth()).run("mathx")
    assert order == [0, 1, 2, 3] and run.status == "done"
    events = [e for e in activity.since(0, "alpha") if e["plan_run"] == run.id]
    mine = {"t1": ("backend", "src/a.py"), "t2": ("tests", "src/b.py")}
    wrote = [(e["agent"], e["task"], e["target"]) for e in events if e["kind"] == "write" and e["target"].startswith("src/")]
    assert sorted(set(wrote)) == [("backend", "t1", "src/a.py"), ("tests", "t2", "src/b.py")]
    assert {(e["agent"], e["task"]) for e in events if e["kind"] == "say"} == {("backend", "t1"), ("tests", "t2")}
    for e in events:
        assert e["agent"] in ("orchestrator", mine[e["task"]][0] if e["task"] else "orchestrator"), e


# Its own files, its own copy ------------------------------------------------------------------------------

def test_an_agent_writes_only_its_tasks_files(two) -> None:
    """Break 1 target: src/b.py is backend's to own, but it isn't in its task."""
    plan(two)
    fake = ByTask({"t1": turn(*writes(b="B = 7"), *writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    run = runner_for(two, fake, Several(), Truth()).run("mathx")
    assert show(two, run, "src/b.py") == "B = 0\n"
    assert "B = 7" not in git(two.alpha_repo, "log", "-p", "--all", "--", "src/b.py"), "it was never written"
    told = fake.said_to("t1")
    assert "rule 6" in told and "src/a.py" in told, "the refusal names the files it may change"


def test_a_task_starts_from_the_plans_branch_with_what_it_waits_for(two) -> None:
    """Break 2 target: cut from main, t2 wouldn't have t1's work."""
    plan(two, t2={"after": ["t1"]})
    fake = ByTask({"t1": turn(*writes(a="A = 0")),
                   "t2": turn(("read_code", {"rel_path": "src/a.py"}), *writes(b="B = 0"))})
    run = runner_for(two, fake, Several(), Truth()).run("mathx")
    joined = git(two.alpha_repo, "log", "--first-parent", "--format=%H", "--reverse", f"{head(two.alpha_repo)}..{run.branch}").split()
    assert planruns.task(run.id, "t2").base == joined[0], "the plan's branch when t2 started, not main"
    assert "A = 0" in fake.said_to("t2")


# Joining ---------------------------------------------------------------------------------------------------

def test_the_branch_never_holds_work_whose_checks_havent_passed_together(two) -> None:
    """Break 3 target: A = 2 and B = 2 each pass alone and break test_sum together. The second one doesn't join; its
    agent is told, tries again on top of the first, and that costs it the one try."""
    plan(two, t2={"max_iterations": 3})
    main, moved = head(two.alpha_repo), []

    def watch(argv, wt):
        if wt.name.startswith("join-"):
            moved.append(head(wt) == git(two.alpha_repo, "rev-parse", "agent/plan-mathx-v1").strip())

    started, joined = threading.Barrier(2), threading.Event()
    one = turn(*writes(a="A = 2"))
    second = turn(*writes(b="B = 2"))
    fake = ByTask({"t1": gate(started, one),
                   "t2": [*gate(started, second[:1]), lambda: (joined.wait(10), second[1])[1], *turn(*writes(b="B = 0"))]})
    ui = Several()
    real = worktree.advance

    def advance(*a):
        try:
            return real(*a)
        finally:
            joined.set()

    with pytest.MonkeyPatch.context() as m:
        m.setattr(worktree, "advance", advance)
        run = runner_for(two, fake, ui, Truth(watch)).run("mathx")
    values = [(git(two.alpha_repo, "show", f"{c}:src/a.py").strip(), git(two.alpha_repo, "show", f"{c}:src/b.py").strip())
              for c in git(two.alpha_repo, "log", "--first-parent", "--reverse", "--format=%H", f"{main}..{run.branch}").split()]
    assert values == [("A = 2", "B = 1"), ("A = 2", "B = 0")], "never both 2"
    assert moved and not any(moved), "every check ran before the branch moved"
    t2 = planruns.task(run.id, "t2")
    assert (run.status, t2.iterations, planruns.task(run.id, "t1").iterations) == ("done", 2, 1)
    assert "not together with the others' work" in fake.said_to("t2") and "tests/test_sum.py::test_sum" in fake.said_to("t2")
    assert any("not joined" in s for s in ui.views["t2"].said)


def test_out_of_tries_after_a_failed_join_is_a_failure(two) -> None:
    plan(two, t2={"after": [], "max_iterations": 1})
    joined = threading.Event()
    fake = ByTask({"t1": turn(*writes(a="A = 2")), "t2": turn(*writes(b="B = 2"))})
    last = fake.scripts["t2"].pop()
    fake.scripts["t2"].append(lambda: (joined.wait(10), last)[1])

    class UI(Several):
        def for_task(self, *a):
            v = super().for_task(*a)
            say = v.say
            v.say = lambda text, style=None: (say(text, style), " joined agent/" in text and joined.set())
            return v

    run = runner_for(two, fake, UI(), Truth()).run("mathx")
    assert (run.status, run.stop_reason) == ("failed", "needs_revision")
    assert statuses(run.id) == [("t1", "done", None), ("t2", "failed", "max_iterations")]
    assert run.stop_text.startswith("t2: ") and "with the others' work" in run.stop_text
    assert show(two, run, "src/b.py") == "B = 1\n"
    assert "plan-mathx-v1--t2" in worktree.records("alpha"), "kept until the plan is closed"


def test_two_tasks_that_finish_together_both_join(two) -> None:
    """Break 7 target: each one's join would start from the same head."""
    plan(two)
    finished = threading.Barrier(2)

    def watch(argv, wt):
        checked = argv[-1] in ("tests/test_a.py", "tests/test_b.py") and "--collect-only" not in argv
        if checked and "--t" in wt.name and "= 0" in (wt / "src/a.py").read_text() + (wt / "src/b.py").read_text():
            finished.wait(10)

    fake = ByTask({"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    real = worktree.advance

    def slowly(*a):  # what a race needs: time between the checks and the move
        time.sleep(0.2)
        return real(*a)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(worktree, "advance", slowly)
        run = runner_for(two, fake, Several(), Truth(watch)).run("mathx")
    assert (show(two, run, "src/a.py"), show(two, run, "src/b.py")) == ("A = 0\n", "B = 0\n"), "one task's work was lost"
    assert run.status == "done"


def test_the_branch_moves_only_from_where_the_checks_were(two) -> None:
    s = plain(two)
    made = worktree.create(s, "base").record
    first = head(two.alpha_repo)
    git(made.path, "commit", "-q", "--allow-empty", "-m", "someone else's")
    now = head(two.alpha_repo.__class__(made.path))
    assert worktree.advance(made.path, first, first) is False
    assert git(made.path, "rev-parse", "HEAD").strip() == now


def test_a_conflict_with_the_plans_branch_stops_the_task(two) -> None:
    """Two tasks can't share a file, so this takes a commit made on the plan's branch by hand."""
    plan(two)
    fake = ByTask({"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    last = fake.scripts["t1"].pop()

    def by_hand():
        wt = worktree.get("alpha", "plan-mathx-v1").path
        with open(f"{wt}/src/a.py", "w") as f:
            f.write("A = 5\n")
        git(wt, "commit", "-qam", "by hand")
        return last

    fake.scripts["t1"].append(by_hand)
    run = runner_for(two, fake, Several(), Truth()).run("mathx")
    assert statuses(run.id) == [("t1", "failed", "integration"), ("t2", "done", None)]
    assert "src/a.py" in planruns.task(run.id, "t1").text and show(two, run, "src/a.py") == "A = 5\n"
    assert not [p for p in (planrun.Path(worktree.WORKTREE_ROOT) / "alpha").iterdir() if p.name.startswith("join-")]


# One stops, the others go on ---------------------------------------------------------------------------------

def test_a_failed_task_stops_only_what_waits_for_it(two) -> None:
    """Break 4 target."""
    plan(two, task("t3", files=["tests/test_c.py"], red_test=["tests/test_c.py"], after=["t1"]),
         task("t4", files=["src/d.py", "tests/test_d.py"], red_test=["tests/test_d.py"], agent="tests", after=["t2"],
              done_when="pytest -q tests/test_d.py"), t1={"max_iterations": 1})
    failed = threading.Event()
    fake = ByTask({"t1": turn(done="gave up"), "t2": turn(*writes(b="B = 0")),
                   "t4": turn(*writes(d="D = 1", test_d='def test_d():\n    assert src("d").D == 1'))})
    first = fake.scripts["t2"].pop(0)

    class UI(Several):
        def for_task(self, *a):
            v = super().for_task(*a)
            say = v.say
            v.say = lambda text, style=None: (say(text, style), "Plan run failed at t1" in text and failed.set())
            return v

    fake.scripts["t2"].insert(0, lambda: (failed.wait(10), first)[1])
    ui = UI()
    run = runner_for(two, fake, ui, Truth()).run("mathx")
    assert statuses(run.id) == [("t1", "failed", "max_iterations"), ("t2", "done", None), ("t3", "pending", None),
                                ("t4", "done", None)], "t4, which started after t1 failed, has nothing to do with it"
    assert (run.status, run.stop_reason) == ("failed", "needs_revision") and run.stop_text.startswith("t1: ")
    assert "needs a revised plan: t1 failed, so t3 never started" in ui.said[-1]


CONF = ("write_code", {"rel_path": "tests/conftest.py", "content": "# config\n"})


def _held_t2(two, plan_kw=None):
    """t1 joins; t2 stops at its check-in."""
    plan(two, t2={"files": ["src/b.py", "tests/conftest.py"], "max_iterations": 3, **(plan_kw or {})})
    fake = ByTask({"t1": turn(*writes(a="A = 0")), "t2": turn(CONF)})
    run = runner_for(two, fake, Several(t2=lambda info: ("stop", None)), Truth()).run("mathx")
    assert (run.status, run.stop_reason) == ("stopped", "checkin")
    assert statuses(run.id) == [("t1", "done", None), ("t2", "stopped", "checkin")]
    return run


def test_resume_goes_on_from_each_tasks_own_record(two) -> None:
    """Break 6 target: the finished task isn't run again, and the other keeps its baseline, tries and spend."""
    run = _held_t2(two)
    before = {t.task_id: t for t in planruns.tasks(run.id)}
    fake = ByTask({"t1": [], "t2": turn(*writes(b="B = 0"))})
    checks = Truth()
    again = runner_for(two, fake, Several(t2=lambda info: ("continue", None)), checks).run("mathx")
    after = {t.task_id: t for t in planruns.tasks(run.id)}
    assert again.id == run.id and again.status == "done"
    assert {t for t, _ in fake.asked} == {"t2"}, "a finished task never runs again"
    assert after["t1"] == before["t1"]
    assert after["t2"].baseline == before["t2"].baseline and after["t2"].base == before["t2"].base
    assert loop.load_state(after["t2"].run_id)["baseline"] == before["t2"].baseline
    assert after["t2"].iterations == 2 and after["t2"].cost_usd > before["t2"].cost_usd
    own_copy = [argv for argv, wt in checks.calls if "--t2" in wt.name and "--collect-only" not in argv
                and argv[-1] == "tests/test_b.py"]
    assert len(own_copy) == 1, "one check, for the new try: the baseline isn't measured again"


def test_stop_stops_every_agent_and_resume_finishes_the_joins(two) -> None:
    """Stopped while t1's work was joining: resume joins it with no model call."""
    plan(two)
    asked = threading.Event()

    def watch(argv, wt):
        if wt.name.startswith("join-"):
            asked.set()
            raise KeyboardInterrupt

    busy = turn(done="waits")
    fake = ByTask({"t1": turn(*writes(a="A = 0")), "t2": [lambda: (asked.wait(10), busy[0])[1]]})
    with stopping(asked):
        run = runner_for(two, fake, Several(), Truth(watch)).run("mathx")
    assert (run.status, run.stop_reason) == ("stopped", "interrupted")
    t1 = planruns.task(run.id, "t1")
    assert (t1.status, t1.stop_reason) == ("stopped", "interrupted") and show(two, run, "src/a.py") == "A = 1\n"
    assert loop.load_state(t1.run_id)["joining"] == "done"
    fake = ByTask({"t1": [], "t2": turn(*writes(b="B = 0"))})
    run = runner_for(two, fake, Several(), Truth()).run("mathx")
    assert run.status == "done" and planruns.task(run.id, "t1").iterations == 1, (statuses(run.id), run.stop_text)
    assert (show(two, run, "src/a.py"), show(two, run, "src/b.py")) == ("A = 0\n", "B = 0\n")


# main is Mohamed's -------------------------------------------------------------------------------------------

def test_a_tasks_own_copy_never_merges_into_main(two) -> None:
    from fakes import FakeDeepSeek
    from test_run_integrity import drive, repl_for

    run = _held_t2(two)
    main = head(two.alpha_repo)
    repl, buf = repl_for(two, FakeDeepSeek(), Runner(pytest_out(passed=2)))
    drive(repl, "/wt merge plan-mathx-v1--t2")
    assert head(two.alpha_repo) == main
    assert "is t2's own copy" in buf.getvalue()
    drive(repl, f"/wt merge {run.wt_slug}", "y")
    assert head(two.alpha_repo) != main and planruns.get(run.id).closed
    assert set(worktree.records("alpha")) == {"plan-mathx-v1--t2"}, "t2's work isn't in main, so its copy is kept and named"
    assert "plan-mathx-v1--t2: 1 saved change, not in your project" in buf.getvalue()


def test_a_plan_merged_by_hand_names_the_merge_not_a_join(two) -> None:
    run = _held_t2(two)
    git(two.alpha_repo, "merge", "-q", "--no-ff", "-m", "by hand", run.branch)
    worktree.drop(two.registry, "alpha", run.wt_slug)
    assert [sha for _r, sha in planrun.reconcile_merged(plain(two))] == [head(two.alpha_repo)]


# The schedule ------------------------------------------------------------------------------------------------

def J(tid, agent, *after, status=schedule.PENDING):
    return schedule.Job(tid, agent, after, status)


def test_what_may_start() -> None:
    jobs = [J("t1", "backend"), J("t2", "backend"), J("t3", "tests"), J("t4", "docs"), J("t5", "ops", "t1")]
    s = schedule.Schedule(jobs, 2, lambda job: schedule.DONE)
    assert [j.id for j in s.ready()] == ["t1", "t3"], "one task per agent, at most two at once"
    jobs[0].status = schedule.WAITING
    assert [j.id for j in s.ready()] == ["t3", "t4"], "one waiting for Mohamed keeps its agent, not its place"
    jobs[0].status = schedule.FAILED
    assert [j.id for j in s.never()] == ["t5"] and [j.id for j in s.ready()] == ["t2", "t3"]
    s.stop()
    assert s.ready() == []


def test_a_waiting_task_gives_up_its_place_and_takes_one_back() -> None:
    order, asked, go = [], threading.Event(), threading.Event()
    jobs = [J("t1", "a"), J("t2", "b")]

    def work(job):
        if job.id == "t1":
            with s.waiting(job):
                asked.set()
                assert go.wait(10)
        else:
            assert asked.is_set()
            order.append(("t2 ran while t1 waited", s._count(schedule.WAITING)))
            go.set()
        return schedule.DONE

    s = schedule.Schedule(jobs, 1, work, threads=True)
    s.run()
    assert order == [("t2 ran while t1 waited", 1)] and {j.status for j in jobs} == {schedule.DONE}


def test_max_agents_is_a_setting(proj) -> None:  # noqa: F811
    toml = proj.alpha_repo / "daedalus.toml"
    assert config.max_agents(proj.alpha_repo) == 3
    toml.write_text(toml.read_text() + "\n[agents]\nmax_agents = 1\n")
    assert config.max_agents(proj.alpha_repo) == 1
    for bad in ("0", "9", '"two"', "true"):
        toml.write_text(f"[agents]\nmax_agents = {bad}\n")
        with pytest.raises(Exception, match="max_agents"):
            config.max_agents(proj.alpha_repo)


def test_a_locked_plan_cant_run_twice(two) -> None:
    run = _held_t2(two)
    with planruns.claim("alpha", run.id), pytest.raises((RunError, Exception), match="running|one"):
        runner_for(two, ByTask({}), Several(), Truth()).run("mathx")
    assert subprocess.run(["git", "-C", str(two.alpha_repo), "status", "--porcelain"], capture_output=True).stdout == b""
