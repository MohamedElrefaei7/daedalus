"""Commit 22b: a suggested answer is whole, a decision is worth finding later, and after an answer the work goes on."""

from __future__ import annotations

import re

import pytest
from parallel import writes
from test_loop import plain, proj, turn  # noqa: F401  (proj is a fixture)
from test_orchestrator import ask, open_question, tool
from test_parallel import plan, two  # noqa: F401  (two is a fixture)
from test_several import BEARER, finish, run_it, several
from web_helpers import agents_when, action, client, tab, text_of, until

from daedalus.app import describe, waiting
from daedalus.core import accept, activity, items, lint, messages, planruns, titles

TITLE = "What stats does with an empty list"
SAID = {"headline": "What happens when the list is empty?", "why": "Nobody has decided it, and the first part waits for it."}


def options(*names: str) -> list[dict]:
    return [{"name": n, "good": "It's easy to notice", "but": "Somebody has to know about it"} for n in names]


def decided(w) -> dict[str, str]:
    return {p.name: p.read_text() for p in (w.alpha / "decisions").glob("*.md")}


def section(note: str, name: str) -> str:
    return re.search(rf"^## {name}\n+(.*?)(?=^## |\Z)", note, re.M | re.S).group(1).strip()


# Suggested answers ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("option", [
    "exit 1, stderr with your own wording (give it)", "Exit 1, and print <message>", "Exit [code] with an error", "Exit 1 with ...",
    "Print TBD", "Raise ValueError; message to be decided", "Something else", "Other", "Tell me which exit code",
    "Pick one of the two", "Should it exit 1?", "Exit 1 (what about stderr?)", "Say which file it goes in", "Print ____", "Ask Mohamed"])
def test_an_option_that_isnt_a_whole_answer_is_refused(two, option) -> None:  # noqa: F811
    """Break 2 target: what he presses is saved word for word."""
    srv, _ = several(two, {})
    q = open_question(two)
    out = tool(srv, "escalate", questions=[q.id], title=TITLE, **SAID, options=options("Exit 1", option))
    assert not out.ok, f"{option!r} would be saved as his decision"
    assert option in out.text and "Exit 1'" not in out.text and "Rewrite it, or leave it out" in out.text
    assert messages.get(q.id).item is None and not items.waiting("alpha"), "a refused item was made anyway"
    assert tool(srv, "escalate", questions=[q.id], title=TITLE, **SAID, options=options("Exit 1")).ok


@pytest.mark.parametrize("option", [
    "Exit 1, and print \"no numbers given\" on stderr", "Raise ValueError", "Print 'did you mean stats?' and exit 0", "Return list[int]",
    "Write the file atomically", "Give each agent its own file", "Keep state in SQLite, one row per run", "Return `Foo[Bar]`, never `None`",
    "Print nothing", "0", "Use the csv module.\nKeep the header row."])
def test_a_whole_answer_is_never_refused(option) -> None:
    assert items.unfinished(option) == ""


# A decision worth finding ----------------------------------------------------------------------------------------------

def test_a_decision_is_named_by_its_title_and_keeps_what_he_didnt_take(two) -> None:  # noqa: F811
    """Break 3 target."""
    srv, _ = several(two, {})
    plan(two)
    run = a_stopped_run(two)
    q = asked_in(two, run, "t1", "Plan mathx v1 task t1, open question (not settled by precedent): what should stats do when the list is empty?")
    assert tool(srv, "escalate", questions=[q.id], title=TITLE, **SAID, options=options("Exit 1", "Print 0", "Print nothing")).ok
    (item,) = waiting.listed(plain(two))
    asked = "What should stats do when the list is empty?"
    assert item["heading"] == SAID["headline"] and asked in item["saved_as"], "he can't see what it will be called"
    assert q.text in item["facts"][0], "the title took the question's place"
    before = decided(two)
    with activity.mohamed():
        accept.answer_message(plain(two), item["id"], "Print 0")
    (name,) = set(decided(two)) - set(before)
    note = decided(two)[name]
    assert name == "what-stats-does-with-an-empty-list.md"
    assert f"\n# {asked}\n\nPrint 0\n\n## Context" in note, "it isn't called by the question he answered, with his answer under it"
    assert section(note, "Decision") == "Print 0"
    assert section(note, "Rejected options") == "- Exit 1\n- Print nothing", "what he turned down is lost"
    said = section(note, "Consequences")
    assert "[[plans/mathx-v1]] t1" in said and "`src/a.py`" in said and "t2" not in said
    found = [f for f in lint.run(two.registry, "alpha") if name in f.path]
    assert not found, found


def test_his_own_answer_turns_down_every_option_and_keeps_its_lines(two) -> None:  # noqa: F811
    srv, _ = several(two, {})
    q = open_question(two)
    assert tool(srv, "escalate", questions=[q.id], title=TITLE, **SAID, options=options("Exit 1", "Print 0")).ok
    before = decided(two)
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "answer", {"id": messages.get(q.id).item, "text": "Exit 2.\n\n## Why\n- it's a usage error"})["ok"]
    ((name, note),) = [(n, t) for n, t in decided(two).items() if n not in before]
    assert note.startswith("---") and f"\n# {titles.question_of(q.text)}\n\nExit 2.\n\n## Context" in note, "an answer of several lines has its first one on top"
    assert section(note, "Decision") == "Exit 2.\n\n\\## Why\n- it's a usage error", "his words were changed, or made a section of their own"
    assert section(note, "Rejected options") == "- Exit 1\n- Print 0"
    assert section(note, "Consequences") == accept.NO_CONSEQUENCES
    assert not [f for f in lint.run(two.registry, "alpha") if name in f.path]


@pytest.mark.parametrize("question, title", [
    ("Plan stats-cli v1 task t1, open question (not settled by precedent): what should stats print when the list is empty? I'd go with 0.",
     "What should stats print when the list is empty"),
    ("Plan stats-cli v1, task t1 (open question, not decided in the plan): what should `mathx stats` do when given an empty list of numbers "
     "(e.g. `main([\"stats\"])`)? I need the exact answer so I can write the test: exit code, exact stdout.",
     "What should `mathx stats` do when given an empty list of numbers"),
    ("SQLite or Postgres?", "SQLite or Postgres"),
    ("The file is big. Should the reader load it whole, or go through it line by line and keep a running total of every column it sees?",
     "Should the reader load it whole, or go through it line by line"),
    ("???", "A question an agent asked")])
def test_a_title_the_server_makes_is_never_cut_in_a_word(question, title) -> None:
    assert accept.title_from(question) == title


@pytest.mark.parametrize("title", ["x" * 71, "What should it do?", "<name>", "", "—"])
def test_a_title_that_names_nothing_is_refused(two, title) -> None:  # noqa: F811
    srv, _ = several(two, {})
    assert not tool(srv, "escalate", questions=[open_question(two).id], title=title, **SAID).ok
    assert not items.waiting("alpha")


# After an answer ---------------------------------------------------------------------------------------------------------

def a_stopped_run(w) -> planruns.PlanRun:
    from daedalus.core import queue

    run = planruns.create(plan_change_id=queue.new_id(), project="alpha", slug="mathx", version=1, branch="agent/plan-mathx-v1",
                          worktree_path=str(w.alpha_repo), wt_slug="plan-mathx-v1", task_rows=[("t1", "A"), ("t2", "B")])
    planruns.set_run(run.id, "stopped", reason="question", text="waiting")
    return planruns.get(run.id)


def asked_in(w, run, task: str, text: str, asker: str = "backend"):
    return items.hand_over(messages.ask(plain(w), messages.Place("alpha", asker, f"run-{task}", 1, run.id, task, "[[plans/mathx-v1]]"),
                                        "orchestrator", text))


def test_a_plan_stopped_only_by_its_question_goes_on_from_the_item(two) -> None:  # noqa: F811
    """Break 4 target: one press, and no visit to the plan's page."""
    plan(two)
    srv, fake = several(two, {"t1": [ask("What does an empty list print?"), *turn(*writes(a="A = 0"))], "t2": turn(*writes(b="B = 0"))})
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        seen: list = []
        (item,) = agents_when(ws, lambda m: m["items"], timeout=30, seen=seen)["items"]
        if "t2 joined" not in text_of(seen):  # stopped in the middle of its try, it would need another answer from the model
            until(ws, lambda m: "t2 joined" in text_of([m]), timeout=30)
        assert item["after"]["text"] == describe.GOES_ON and not item["after"]["resume"]
        ws.send_json({"v": 1, "type": "cancel"})
        finish(ws)
        assert planruns.latest("alpha").status == "stopped"
        (item,) = [i for i in waiting.listed(plain(two)) if i["kind"] == "decision"]
        assert item["after"]["resume"] == "mathx-v1" and item["after"]["both"] == "Answer and resume", "he has to go and find Resume"
        ws.send_json({"v": 1, "type": "action", "id": "x", "name": "answer_resume", "args": {"id": item["id"], "text": "Exit 1"}})
        assert until(ws, lambda m: m["type"] == "action_done" and m["id"] == "x", timeout=30)["ok"]
        seen.clear()
        until(ws, lambda m: m["type"] == "status" and not m["busy"], timeout=60, seen=seen)
    assert planruns.latest("alpha").status == "done", f"the plan didn't go on: {text_of(seen)}"
    assert "Mohamed answered: Exit 1" in fake.said_to("t1")


def test_one_that_needs_more_than_the_answer_says_what_with_its_button(two) -> None:  # noqa: F811
    plan(two)
    run = a_stopped_run(two)
    a, b = asked_in(two, run, "t1", "What does an empty list print?"), asked_in(two, run, "t2", "Which file format?", "tests")
    first = next(i for i in waiting.listed(plain(two)) if i["id"] == a.item)
    assert not first["after"]["resume"] and first["after"]["open"] == b.item and "Which file format?" in first["after"]["text"]
    srv, _ = several(two, {})
    before = decided(two)
    with client(srv) as c, tab(c) as (ws, _):
        done = action(ws, "answer_resume", {"id": a.item, "text": "Exit 1"})
        assert not done["ok"] and "nothing was saved" in done["html"], "the server took the page's word for it"
    assert decided(two) == before and items.get(a.item).open
    planruns.set_run(run.id, "failed", reason="needs_revision", text="t2 failed")
    first = next(i for i in waiting.listed(plain(two)) if i["id"] == a.item)
    assert first["after"]["text"] == describe.PLAN_ENDED and first["after"]["open"] == "plan"


def test_a_merge_button_names_its_plan(two) -> None:  # noqa: F811
    from test_waiting_list import a_run

    a_run(two, "done", "the full suite passed (3 passed)")
    (item,) = waiting.listed(plain(two))
    assert [b["label"] for b in item["buttons"]] == ["Merge old"]
