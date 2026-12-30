"""Commit 26c: what an agent put in for something he hasn't decided is noted, said when the work is added, and stays open until he decides."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import reply_chunks
from test_loop import plain, proj, turn  # noqa: F401  (a fixture)
from test_planrun import make_plan, statuses
from test_web_work import PAGE, TEST, WAITS, computer, go, green, put, web, write  # noqa: F401  (two are fixtures)
from versions_help import finished, key, suite, w  # noqa: F401  (two are fixtures)

from daedalus import toolset
from daedalus.app import describe, ideas
from daedalus.core import idea, messages, queue, worktree
from daedalus.core.session import Session
from daedalus.sandbox import runner
from daedalus.terminal import closing, versions as acts

MARKED = "export const tick = 1;\n// PLACEHOLDER\nexport const NAMES = [\"Badge two\", \"Badge three\"];\n"
SAYS = {"name": "placeholder", "args": {"what": "the names of the badges", "rel_path": PAGE, "stands": '["Badge two", "Badge three"]'}, "id": "p1"}


def test_the_message_and_the_open_list_have_what_the_agent_said(web, fake) -> None:  # noqa: F811
    """★ Break 6 target: said by the agent in its task, then in the message that it's in the project, and on his open list."""
    put(web, {TEST: WAITS})
    make_plan(web, green("t1"), slug="clock")
    wrote, *rest = turn(write(PAGE, MARKED))
    fake.responses += [wrote, reply_chunks(tool_calls=[SAYS]), *rest]
    run, ui = go(web, fake)
    assert statuses(run.id) == [("t1", "done", None)], ui.said
    left = ideas.shown_open(plain(web))
    assert [(p.said, p.place, p.task) for p in left] == [("the names of the badges", PAGE, "t1")], "it isn't on the open list"
    a = acts.add(plain(web), key(run), runner=runner.run)
    assert "One thing is a placeholder until you decide: the names of the badges." in describe.version_done(a), "the message says it's done, and not what's missing"
    assert [o["question"] for o in ideas.view(plain(web))["open"]] == ['The names of the badges. For now it says “["Badge two", "Badge three"]”']
    acts.take_out(plain(web), [key(run)], runner=runner.run)
    assert ideas.shown_open(plain(web)) == [], "it isn't in the project any more"
    acts.add(plain(web), key(run), runner=runner.run)
    assert [o.id for o in ideas.shown_open(plain(web))] == [left[0].id]


def place(run) -> messages.Place:
    return messages.Place("alpha", "backend", "r1", 1, plan_run=run.id, task="t1", origin="[[plans/levels-v1]]")


def at_work(w, run) -> Session:  # noqa: F811
    return Session(w.registry, "alpha", worktree=Path(run.worktree_path), writes=("src/**",), can_run=())


def test_only_what_really_stands_there_is_taken(w, suite) -> None:  # noqa: F811
    run = finished(w, "levels", {"src/levels.py": "# PLACEHOLDER\nNAMES = ['Badge two']\n"})
    s = at_work(w, run)
    good = {"what": "the names of the badges", "rel_path": "src/levels.py", "stands": "NAMES = ['Badge two']"}
    for change, why in (({"stands": "NAMES = []"}, "doesn't have that text"), ({"rel_path": "tests/test_x.py"}, "isn't one of your files"), ({"rel_path": "src/none.py"}, "doesn't have that text"),
                        ({"what": "NAMES in src/levels.py"}, "Mohamed reads it"), ({"stands": " "}, "2 to 400")):
        with pytest.raises(messages.MessageError, match=why):
            toolset.placeholder(s, place(run), **{**good, **change})
    with pytest.raises(messages.MessageError, match="only while you work on a plan's task"):
        toolset.placeholder(s, messages.Place("alpha", "backend", "r1", 1), **good)
    first = toolset.placeholder(s, place(run), **good)["id"]
    assert toolset.placeholder(s, place(run), **good)["id"] == first, "every try says it again"
    assert len(idea.points("alpha")) == 1


def test_one_that_was_replaced_meanwhile_isnt_said(w, suite) -> None:  # noqa: F811
    run = finished(w, "levels", {"src/levels.py": "A = 1\nB = 2\n"})
    s = at_work(w, run)
    for what, stands in (("the first number", "A = 1"), ("the second number", "B = 2")):
        toolset.placeholder(s, place(run), what, "src/levels.py", stands)
    (Path(run.worktree_path) / "src/levels.py").write_text("A = 7\nB = 2\n")
    worktree.commit(s, "settled")
    a = acts.add(plain(w), key(run), runner=suite)
    assert a.detail["placeholders"] == ["the second number"] and [p.said for p in ideas.shown_open(plain(w))] == ["the second number"]


def test_work_thats_thrown_away_takes_its_placeholders_with_it(w, suite) -> None:  # noqa: F811
    run = finished(w, "levels", {"src/levels.py": "A = 1\n"})
    toolset.placeholder(at_work(w, run), place(run), "the first number", "src/levels.py", "A = 1")
    closing.discard(plain(w), run, force=True)
    assert idea.points("alpha") == []


def test_his_answer_is_a_decision_and_takes_it_off_the_list(w, suite) -> None:  # noqa: F811
    run = finished(w, "levels", {"src/levels.py": "A = 1\n"})
    pid = toolset.placeholder(at_work(w, run), place(run), "the first number", "src/levels.py", "A = 1")["id"]
    p, done = ideas.answer(plain(w), pid, "Seven, always.")
    note = (w.alpha / done.decision_ref.partition(":")[2]).read_text()
    assert "Seven, always." in note and "status: accepted" in note and ideas.shown_open(plain(w)) == []
    with pytest.raises(idea.IdeaError, match="settled"):
        ideas.answer(plain(w), pid, "Eight.")
    assert queue.select(status="pending") == []


def test_how_many_there_are_is_said_plainly() -> None:
    two = describe.stand_ins(["the names of the badges", "the price"])
    assert two == "Two things are placeholders until you decide: the names of the badges and the price."
