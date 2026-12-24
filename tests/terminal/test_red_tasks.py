"""Commit 18b: a red task is done when its test fails for the right reason and nothing else changed; and an agent works
within its role."""

from __future__ import annotations

import pytest
from core_conftest import own
from test_baselines import real_test
from test_declines import PASSES
from test_loop import UI, Runner, goal, lessons_reply, make_loop, proj, pytest_out, turn  # noqa: F401  (proj is a fixture)
from test_planrun import RED, make_plan, plain, red_task, runner_for, statuses, task

from daedalus.core import planruns, roles
from daedalus.terminal import loop, prompts

FAILS = pytest_out(failed=1)
WRITES = real_test("def test_new():\n    assert X == 1\n")
CLOSES = {"protected": ["tests/test_new.py"], "files": ["src/x.py"], "max_iterations": 1}
BOTH = pytest_out(passed=2)


def red_plan(proj, **kw):  # noqa: F811
    own(proj, "tests", ["**"])
    return make_plan(proj, red_task(**kw), task("t2", **CLOSES))


def test_a_red_task_is_done_when_its_test_fails_and_the_green_one_makes_it_pass(proj, fake) -> None:  # noqa: F811
    red_plan(proj)
    fake.responses += [*turn(WRITES), *turn(("write_code", {"rel_path": "src/x.py", "content": "X = 1\n"}))]
    runner = Runner(RED, RED, BOTH, BOTH, cf=lambda tmp: FAILS)
    run = runner_for(proj, fake, UI(), runner).run("mathx")
    assert statuses(run.id) == [("t1", "done", None), ("t2", "done", None)], planruns.task(run.id, "t2").text
    guards = {g["name"]: g["held"] for g in loop.load_state(planruns.task(run.id, "t1").run_id)["iterations"][-1]["guards"]}
    assert guards == {"red_fails": True, "red_only_tests": True, "suite": True, "still_passing": True, "protected": True}


def test_a_red_test_that_passes_is_never_done(proj, fake) -> None:  # noqa: F811
    """Break 5 target: `assert True` proves nothing. Mohamed is asked, and can send it back."""
    red_plan(proj)
    fake.responses += [*turn(real_test("def test_new():\n    assert True\n")), *turn(WRITES), lessons_reply(), *turn(done="t2 stops")]
    ui = UI()
    ui.satisfied_choices = [("redirect", "make it fail"), ("stop", None)]
    answers = [PASSES, FAILS]
    runner = Runner(RED, RED, RED, cf=lambda tmp: answers.pop(0) if answers else FAILS)
    run = runner_for(proj, fake, ui, runner).run("mathx")
    (asked,) = ui.satisfied_checkins
    assert asked.red and asked.task == "t1"
    first, second = loop.load_state(planruns.task(run.id, "t1").run_id)["iterations"]
    assert (first["done"], second["done"]) == (False, True)
    assert "passes against the code as it was" in first["verdict"]


def test_accepting_it_means_the_behaviour_is_already_there(proj, fake) -> None:  # noqa: F811
    red_plan(proj)
    fake.responses += [*turn(real_test("def test_new():\n    assert True\n")), *turn(done="nothing")]
    run = runner_for(proj, fake, UI(), Runner(RED, RED, RED, RED, cf=lambda tmp: PASSES)).run("mathx")
    assert statuses(run.id)[0] == ("t1", "satisfied_at_base", None)


def test_a_red_task_that_also_changes_the_code_isnt_done(proj, fake) -> None:  # noqa: F811
    """Break 6 target. Its write to src/ is refused at the tool; here the file changed some other way."""
    red_plan(proj, max_iterations=1)
    fake.responses += [*turn(WRITES), *turn(done="t2, if it ever started")]
    made: list = []

    def cf(tmp):  # called once the agent is done, before the guards look at what changed
        (runner.collect_wt / "src").mkdir(exist_ok=True)
        made.append((runner.collect_wt / "src/broken.py").write_text("boom\n"))
        return FAILS

    class Where(Runner):
        def __call__(self, session, argv, wt, **kw):
            if not wt.name.startswith("cf-"):
                self.collect_wt = wt
            return super().__call__(session, argv, wt, **kw)

    runner = Where(RED, RED, RED, cf=cf)
    run = runner_for(proj, fake, UI(), runner).run("mathx")
    t1 = planruns.task(run.id, "t1")
    assert made, "the code never changed, so this proves nothing"
    assert t1.status == "failed" and "the task also changed src/broken.py" in \
        loop.load_state(t1.run_id)["iterations"][-1]["verdict"], t1.text


def test_a_red_test_that_breaks_another_isnt_done(proj, fake) -> None:  # noqa: F811
    red_plan(proj, max_iterations=1)
    fake.responses += [*turn(WRITES)]

    class Breaks(Runner):
        def __call__(self, session, argv, wt, **kw):
            if (wt / "tests/test_new.py").exists():
                self.failing = ("tests/test_x.py::test_x", "tests/test_new.py::test_new", "tests/test_y.py::test_y")
            return super().__call__(session, argv, wt, **kw)

    runner = Breaks(RED, RED, cf=lambda tmp: FAILS)
    run = runner_for(proj, fake, UI(), runner).run("mathx")
    verdict = loop.load_state(planruns.task(run.id, "t1").run_id)["iterations"][-1]["verdict"]
    assert planruns.task(run.id, "t1").status == "failed" and "test_y" in verdict


def test_an_agent_writes_only_its_tasks_files(proj, fake) -> None:  # noqa: F811
    make_plan(proj, task("t1", files=["src/x.py"], max_iterations=1))
    fake.responses += [*turn(("write_code", {"rel_path": "src/other.py", "content": "X = 1\n"}))]
    runner_for(proj, fake, UI(), Runner(RED, RED, RED)).run("mathx")
    (refused,) = [m["content"] for m in fake.bodies()[-1]["messages"] if m["role"] == "tool"]
    assert "rule 6" in refused and "src/x.py" in refused


def test_a_goal_goes_to_the_agent_named_and_its_prompt_says_who_it_is(proj, fake) -> None:  # noqa: F811
    goal(proj, max_iterations=1)
    fake.responses += [*turn(("write_code", {"rel_path": "src/x.py", "content": "X = 1\n"}))]
    state = make_loop(proj, fake, UI(), Runner(RED, RED)).start("hello", agent="tests")
    assert state["agent"] == "tests"
    system = fake.bodies()[0]["messages"][0]["content"]
    assert roles.get(plain(proj), "tests").how in system
    (refused,) = [m["content"] for m in fake.bodies()[-1]["messages"] if m["role"] == "tool"]
    assert "rule 6" in refused and "tests/**" in refused


def test_a_role_that_isnt_there_starts_nothing(proj, fake) -> None:  # noqa: F811
    goal(proj)
    with pytest.raises(roles.RoleError, match="there's no agent 'docs'"):
        make_loop(proj, fake, UI(), Runner()).start("hello", agent="docs")
    assert fake.requests == []


def test_the_roles_text_sits_just_before_the_context(proj) -> None:  # noqa: F811
    role = roles.get(plain(proj), "backend")
    got = prompts.blocks(plain(proj), "coder", role)
    assert role.how in got[-2] and "CONTEXT.md" in got[-1]
    assert got[:-2] == prompts.blocks(plain(proj), "coder", roles.get(plain(proj), "tests"))[:-2], "a shared prefix"
