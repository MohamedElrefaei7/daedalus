"""Commit 22a: "clean", "ready", "done" and "nothing to do" are said only when they were checked. Otherwise the page says what's
missing. (Ready to add is in test_plan_actions.py; decisions are in test_followed.py; Claude's texts in tests/mcp.)"""

from __future__ import annotations

import time

import pytest
from core_conftest import git_commit_all, write_raw
from parallel import writes
from test_fixes import CLEAN, last, own, owned, press, rewrite, server  # noqa: F401  (owned is a fixture)
from test_linting import ruffed  # noqa: F401  (owned's)
from test_loop import Runner, plain, proj, turn  # noqa: F401  (proj is ruffed's)
from test_orchestrator import ask
from test_parallel import plan, two  # noqa: F401  (two is a fixture)
from test_several import BEARER, finish, run_it, several, waiting_items
from web_helpers import action, agents_when, client, on_versions, tab

from daedalus.app import describe, errors, workspace
from daedalus.core import planruns
from daedalus.sandbox import venv
from daedalus.sandbox.runner import RunResult
from daedalus.terminal import loop as goal_loop


@pytest.fixture(autouse=True)
def fresh_look():
    errors._code.clear()  # no earlier test's look at the same code


def unbuilt(w) -> None:
    ready = venv.venv_path("alpha", w.alpha_repo) / venv.READY
    ready.unlink()


def cards(w, runner=None, **kw) -> dict:
    s = plain(w)
    return {a["slug"]: a for a in workspace.agents(s, lint=errors.look(s, runner or Runner()), **kw)["agents"]}


# Lint --------------------------------------------------------------------------------------------------------------------

def test_lint_is_never_clean_when_nothing_was_checked(owned) -> None:  # noqa: F811
    """Break 22a/1 target: src/old.py has an error, and with no environment nothing can see it."""
    unbuilt(owned)
    got = cards(owned)
    for who in ("backend", "tests"):
        assert got[who]["lint"]["text"] == "Not checked for small problems", got[who]["lint"]
        assert got[who]["lint"]["check"] == "Check now" and got[who]["lint"]["lines"][0].startswith(describe.sentence(describe.NOT_BUILT))
        assert got[who]["lint"]["fix"] == ""


@pytest.mark.parametrize("break_it, why, check", [
    (lambda w: (w.alpha_repo / "daedalus.toml").write_text('[sandbox]\nallow = ["pytest", "ruff"]\n'), describe.NO_LINTER, ""),
    (lambda w: (w.alpha_repo / "daedalus.toml").unlink(), describe.NO_LINTER, ""),
    (lambda w: (w.alpha_repo / "daedalus.toml").write_text("[sandbox]\nallow = 3\n"), "allow", ""),
    (lambda w: (venv.venv_path("alpha", w.alpha_repo) / "bin/ruff").unlink(), "isn't installed", "")])
def test_every_way_it_cant_look_says_why(owned, break_it, why, check) -> None:  # noqa: F811
    break_it(owned)
    lint = cards(owned)["backend"]["lint"]
    assert lint["text"] == "Not checked for small problems" and why.lower() in lint["lines"][0].lower() and lint["check"] == check


def test_a_linter_that_breaks_down_is_not_a_clean_answer(owned) -> None:  # noqa: F811
    class Broken(Runner):
        def __call__(self, session, argv, wt, **kw):
            return RunResult(2, "", "ruff: unknown rule X999", 0.1, False) if argv[0] == "ruff" else super().__call__(session, argv, wt, **kw)

    lint = cards(owned, Broken())["backend"]["lint"]
    assert lint["text"] == "Not checked for small problems" and "X999" in lint["lines"][0] and lint["check"] == "Check now"


def test_a_file_that_wasnt_looked_at_is_named(owned) -> None:  # noqa: F811
    write_raw(owned.alpha_repo, "src/old.py", CLEAN)
    git_commit_all(owned.alpha_repo)
    assert cards(owned)["backend"]["lint"]["text"] == "No small problems", "it was all checked"
    (owned.alpha_repo / "src/old.py").write_text("import os\n")
    got = cards(owned)
    assert got["backend"]["lint"]["text"] == "No small problems, but 1 file not checked"
    assert "src/old.py" in got["backend"]["lint"]["lines"][0] and got["tests"]["lint"]["text"] == "No small problems"


def test_check_now_builds_the_environment_and_then_says_what_it_found(owned, monkeypatch) -> None:  # noqa: F811
    unbuilt(owned)
    built: list = []

    def ensure(project, repo, spawn, *a, **k):
        built.append(project)
        (venv.venv_path(project, repo) / venv.READY).touch()
        return venv.venv_path(project, repo)

    monkeypatch.setattr(venv, "ensure_venv", ensure)
    srv, fake = server(owned)
    lint = lambda m: m["agents"][1]["lint"]["text"]  # noqa: E731
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        agents_when(ws, lambda m: lint(m) == "Not checked for small problems")
        assert built == [], "looking built it by itself"
        done = action(ws, "check_lint", {})
        assert done["ok"], done
        assert "src/old.py" in done["html"], done
        agents_when(ws, lambda m: lint(m) == "1 small problem")
    assert built == ["alpha"] and not fake.requests


def test_a_look_that_fails_doesnt_leave_an_old_clean_behind(owned, monkeypatch) -> None:  # noqa: F811
    write_raw(owned.alpha_repo, "src/old.py", CLEAN)
    git_commit_all(owned.alpha_repo)
    srv, _ = server(owned)
    srv.lint_now()
    assert not srv.lint_found.not_checked("backend")
    monkeypatch.setattr(errors, "look", lambda *a: 1 / 0)
    srv.lint_now()
    assert srv.lint_found.not_checked("backend") == describe.LOOK_FAILED


# Fix ------------------------------------------------------------------------------------------------------------------------

def test_fix_isnt_offered_while_the_last_one_waits_to_be_merged(owned) -> None:  # noqa: F811
    """Break 22a/5 target: main still has the error, but a fix of it is done."""
    srv, _ = server(owned, [rewrite("src/old.py", CLEAN)])
    press(srv)
    item = on_versions(srv.app.session)
    card = cards(owned)["backend"]
    assert card["lint"]["text"] == "1 small problem" and card["lint"]["fix"] == "", "it's offered again"
    assert (card["lint"]["merge"], card["lint"]["item"]) == (describe.FIX_TO_MERGE, item["key"])
    assert card["doing"] == describe.FIX_TO_MERGE


def test_a_fixes_log_never_shows_a_command_that_didnt_run_as_an_exit(owned) -> None:  # noqa: F811
    """Break 22a/6 target."""
    srv, _ = server(owned, [rewrite("src/old.py", CLEAN)])
    press(srv)
    state = last(owned)
    log = (owned.alpha / f"logs/{state['goal_slug']}-{state['iterations'][-1]['nn']:02d}.md").read_text()
    assert state["done"] and "exit None" not in log + state["report"], "it says a command that never ran exited"
    assert f"didn't run: {describe.FIX_JUDGED}" in log and f"didn't run: {describe.FIX_JUDGED}" in state["report"]
    assert "exit None" not in goal_loop.baseline_text(state["baseline"])


# Agents that wait ------------------------------------------------------------------------------------------------------------

def test_an_agent_that_waits_says_what_for(two) -> None:  # noqa: F811
    """Break 22a/4 target."""
    plan(two)
    question = "What does an empty list give?"
    srv, _ = several(two, {"t1": [ask(question), *turn(*writes(a="A = 0"))], "t2": turn(*writes(b="B = 0"))})
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        (item,) = waiting_items(ws)
        deadline = time.monotonic() + 10
        while (now := {a["slug"]: a for a in srv.agents_now()["agents"]})["orchestrator"]["working"] and time.monotonic() < deadline:
            time.sleep(0.02)  # the turn that put it in the list may still be ending
        assert now["backend"]["doing"] == "Waiting for you: What does an empty list give?"
        assert now["orchestrator"]["doing"] == f"Waiting for you: {item['heading'].rstrip('.')}"
        assert action(ws, "answer", {"id": item["id"], "text": "ValueError"}, aid="a")["ok"]
        finish(ws)
    assert planruns.latest("alpha").status == "done"


def test_an_agent_held_up_by_its_plan_doesnt_have_nothing_to_do(two) -> None:  # noqa: F811
    plan(two, t2={"after": ["t1"]}, t1={"max_iterations": 1})
    srv, _ = several(two, {"t1": turn(*writes(a="A = 1")), "t2": []})
    srv.app.run_plan("mathx")
    got = {a["slug"]: a["doing"] for a in workspace.agents(plain(two))["agents"]}
    assert "didn't finish: out of tries" in got["backend"] and got["tests"].endswith("hasn't started: the plan is stopped")
    assert describe.next_task("t2", ["t1"], True) == "“t2” comes after “t1”"


def test_nothing_to_do_is_said_when_its_true(owned) -> None:  # noqa: F811
    assert {a["doing"] for a in cards(owned).values()} == {describe.NOTHING}
