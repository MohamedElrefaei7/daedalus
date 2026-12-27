"""Commit 23d, breaks 1 to 8: what may reach Mohamed's page, who hears about it when it can't, and what his picks do."""

from __future__ import annotations

import copy
import json
import time
from contextlib import closing

import pytest
from core_conftest import git, head
from parallel import ByTask, Truth
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_orchestrator import open_question, tool
from test_parallel import two  # noqa: F401  (a fixture)
from test_plain_text import DONE, SAID, SUITE, TRIPS, a_run, failed, trips
from test_planrun import task
from test_several import several
from web_helpers import action, client, make_server, spy_registry, tab

from daedalus import toolset
from daedalus.app import describe, planpage, plainplan, waiting
from daedalus.core import gate, items, plain as words, planning, planruns, plans, queue


def plan_of(**more) -> dict:
    return {**copy.deepcopy(TRIPS), **more}


def with_adds(text: str) -> dict:
    fm = plan_of()
    fm["tasks"][0]["adds"] = text
    return fm


def submit(w, fm: dict) -> dict:
    return toolset.submit_plan(plain(w), "claude", "saved-trips", fm, "Why.", 1.0)


def shown(w) -> dict:
    return planpage.detail(plain(w), "saved-trips-v1")["plain"]


def seen(p: dict) -> str:
    rows = [(g["name"], r["who"], r["what"]) for g in p["groups"] for r in g["rows"]]  # not its id: the page never shows that
    return repr([p["title"], p["one"], rows, [(c["question"], c["options"]) for c in p["choices"]], p["leaves"], p["not"]])


# What Claude wrote ----------------------------------------------------------------------------------------------------------

BAD = {"a path": ("A place for trips in src/a.py", "src/a.py"), "a function's name": ("TripStore.add() for trips", "add()"), "t1": ("What t1 left out", "t1")}


@pytest.mark.parametrize("what", BAD)
def test_garble_goes_back_to_claude_once_and_then_never_reaches_the_page(two, what: str) -> None:  # noqa: F811
    """Breaks 1 and 4 target: told with the reason, then taken, worded from the task list, and labelled."""
    text, garble = BAD[what]
    first = submit(two, with_adds(text))
    assert first["status"] == "invalid" and queue.select(status="pending") == []
    assert [e for e in first["errors"] if e.startswith("tasks[t1].adds: ") and garble in e], first["errors"]
    again = submit(two, with_adds(text))
    assert again["status"] == "pending" and "tasks[t1].adds" in again["not_in_your_words"]["fields"][0]
    assert garble not in seen(shown(two)), "garble reached the page"
    assert shown(two)["made"] == "Written from the task list"


@pytest.mark.parametrize("what", BAD)
def test_the_page_checks_again_whatever_let_it_through(two, what: str) -> None:  # noqa: F811
    text, garble = BAD[what]
    plans.submit(plain(two), "claude", "saved-trips", with_adds(text), "Why.", daily_cap=1.0)  # no check: as if a note was written by hand
    (card,) = planpage.cards(plain(two))["cards"]
    assert garble not in repr([r["what"] for g in card["groups"] for r in g["rows"]]) + seen(shown(two)), "garble reached the page"
    assert shown(two)["made"] == "Written from the task list"


def test_a_plan_in_claudes_words_isnt_labelled(two) -> None:  # noqa: F811
    assert submit(two, plan_of())["status"] == "pending"
    assert shown(two)["made"] == ""


@pytest.mark.parametrize(("field", "limit"), [("summary", 140), ("adds", 80), ("question", 90)])
def test_a_line_thats_too_long_never_reaches_the_page(two, field: str, limit: int) -> None:  # noqa: F811
    """Break 2 target, for a plan."""
    fm, long = plan_of(), "A " + "x" * (limit - 1)
    {"summary": fm, "adds": fm["tasks"][0], "question": fm["choices"][0]}[field][field] = long
    assert any(f"it's {limit + 1} characters, and the limit is {limit}" in e for e in submit(two, fm).get("errors", [])), "it wasn't sent back"
    assert submit(two, fm)["status"] == "pending"
    assert long not in seen(shown(two)), f"{limit + 1} characters reached the page"


def test_every_field_is_checked_and_every_reason_comes_at_once(two) -> None:  # noqa: F811
    fm = plan_of(leaves_alone="", not_included=["t9"])
    fm["choices"][0]["question"] = "Is `a` right?"
    fm["choices"][0]["options"][1].update(name="x" * 61, but="[[b]]", changes_tasks="maybe")
    fm["choices"][0]["suggested"]["why"] = "see src/a.py"
    del fm["tasks"][1]["adds"]
    where = {e.split(":")[0] for e in submit(two, fm)["errors"]}
    assert {"leaves_alone", "not_included[1]", "choices[1].question", "choices[1].options[2].name", "choices[1].options[2].but",
            "choices[1].options[2].changes_tasks", "choices[1].suggested.why", "tasks[t2].adds"} <= where, where


def test_a_new_decision_without_a_choice_is_told_and_still_shown(two) -> None:  # noqa: F811
    """★ Nothing new is ever approved unseen, whatever Claude left out."""
    fm = plan_of(choices=[])
    assert "choices: decision 2 is new, so it's his to choose: add a choice for it" in submit(two, fm)["errors"]
    submit(two, fm)
    (choice,) = shown(two)["choices"]
    assert (choice["question"], [o["name"] for o in choice["options"]]) == (plans.ONE_WAY, ["A trip row holds two stop ids"])


# What the orchestrator wrote -------------------------------------------------------------------------------------------------

@pytest.fixture
def asked(two):  # noqa: F811
    run = a_run(two, trips(two), "stopped", ("t1", "done"))
    with planruns.claim("alpha", run.id):
        planruns.set_run(run.id, "running")
        planruns.set_task(run.id, "t2", status="running")
        yield two, items.hand_over(open_question(two, "Twice in TripStore.add()?", plan_run=run.id, task="t2"))


def escalate(srv, q, **more):
    return tool(srv, "escalate", questions=[q.id], **{**SAID, **more})


def test_a_headline_thats_too_long_goes_back_and_never_reaches_the_page(asked) -> None:
    """Break 2 target, for a decision."""
    w, q = asked
    srv, _ = several(w, {})
    long = "W" * 90 + "?"
    out = escalate(srv, q, headline=long)
    assert not out.ok and "headline: it's 91 characters, and the limit is 90" in out.text
    escalate(srv, q, headline=long)
    (item,) = waiting.listed(plain(w))
    assert len(item["heading"]) <= 90 and long not in item["heading"]


def test_a_card_checks_again_whatever_let_it_through(asked) -> None:
    """Breaks 2 and 7 target: words that got into the records some other way are never shown."""
    w, _ = asked
    long, option = "W" * 90 + "?", {"name": "Keep one", "good": "See src/a.py", "but": "It's short."}
    with closing(queue.connect()) as con:
        con.execute("UPDATE items SET headline = ?, summary = 'Because t2 waits.', options = ?, suggested = ?",
                    (long, json.dumps([option]), json.dumps({"option": 1, "why": "I think so.", "ref": ""})))
    (item,) = waiting.listed(plain(w))
    assert len(item["heading"]) <= 90, "a 91-character headline reached the page"
    assert "t2" not in item["why"] and "src/a.py" not in repr(item["options"]), "garble reached the page"
    assert item["options"][0]["name"] == "Keep one" and not item["options"][0]["why"], "Suggested, and there's nothing to check"
    assert item["made"] == "Written from the records"


def test_an_item_reaches_him_when_the_writer_fails_twice(asked) -> None:
    """Breaks 3 and 4 target."""
    w, q = asked
    srv, _ = several(w, {})
    assert not escalate(srv, q, headline="Is t2's `add` right?").ok
    second = escalate(srv, q, headline="Is t2's `add` right?")
    assert second.ok, second.text
    found = waiting.listed(plain(w))
    assert [i["kind"] for i in found] == ["decision"], "the item never appeared"
    assert found[0]["made"] == "Written from the records" and "`" not in found[0]["heading"] and "t2" not in found[0]["heading"]
    assert "Twice in TripStore.add()?" in repr(found[0]["more"]), "the agent's own words are one press away"
    assert words.counts() == {"texts": 2, "fields": 2, "templated": 1}


def test_a_better_second_try_is_shown_as_it_was_written(asked) -> None:
    w, q = asked
    srv, _ = several(w, {})
    assert not escalate(srv, q, headline="Is t2 right?").ok
    assert escalate(srv, q).ok
    (item,) = waiting.listed(plain(w))
    assert (item["heading"], item["made"]) == (SAID["headline"], "")


@pytest.mark.parametrize("basis", ["", "I think so", "[[no-such-note]]", "file:../secret.txt", "file:src/none.py"])
def test_a_suggestion_with_no_basis_is_never_shown_as_suggested(asked, basis: str) -> None:
    """Break 7 target, for a decision."""
    w, q = asked
    srv, _ = several(w, {})
    bad = {**SAID["suggested"], "basis": basis}
    out = escalate(srv, q, suggested=bad)
    assert not out.ok and "suggested.basis" in out.text and "Leave suggested out if there's no basis" in out.text
    escalate(srv, q, suggested=bad)
    (item,) = waiting.listed(plain(w))
    assert not any(o["why"] for o in item["options"]), "Suggested, and there's nothing to check"


@pytest.mark.parametrize("basis", ["", "it's simpler", "[[no-such-note]]", "file:src/none.py"])
def test_a_plans_suggestion_with_no_basis_isnt_suggested_or_picked(two, basis: str) -> None:  # noqa: F811
    """Break 7 target, for a plan."""
    fm = plan_of()
    fm["choices"][0]["suggested"]["basis"] = basis
    assert any(e.startswith("choices[1].suggested.basis") for e in submit(two, fm)["errors"])
    submit(two, fm)
    (choice,) = shown(two)["choices"]
    assert not any(o["why"] for o in choice["options"]), "Suggested, and there's nothing to check"
    assert choice["picked"] == 0, "nothing is picked for him without a reason"


def test_a_basis_that_stopped_counting_takes_the_suggestion_with_it(two) -> None:  # noqa: F811
    submit(two, plan_of())
    assert shown(two)["choices"][0]["options"][0]["why"]
    note = two.alpha / "decisions/storage-engine.md"
    note.write_text(note.read_text().replace("status: accepted", "status: superseded"))
    git(two.alpha_repo, "commit", "-qam", "superseded")
    assert not any(o["why"] for o in shown(two)["choices"][0]["options"])


# The order, from the tasks ------------------------------------------------------------------------------------------------------

def groups(w, *tasks: dict, at_once: int = 3) -> list[tuple[str, list[str]]]:
    fm = {"title": "x", "summary": "x", "spec": "[[spec]]", "decisions": [], "tasks": list(tasks)}
    p = plans.submit(plain(w), "claude", "order", fm, "Why.", daily_cap=1.0).proposal
    pv = plans.view(p.content, p.rel_path)
    found = plainplan.groups([(t, None) for t in pv.tasks], {}, at_once, None, set())
    after = {t.id: set(t.after) for t in pv.tasks}
    for g in found:  # ★ whatever the shape: nothing in a group waits, directly or not, for something else in it
        ids = {r["id"] for r in g["rows"]}
        for i in ids:
            waits, more = set(), set(after[i])
            while more:
                waits, more = waits | more, set().union(*(after[m] for m in more)) - waits
            assert not waits & ids, f"{g['name']}: {i} waits for {sorted(waits & ids)}"
    return [(g["name"], [r["id"] for r in g["rows"]]) for g in found]


def t(tid: str, *after: str, agent: str = "backend") -> dict:
    n = tid[1:]
    return task(tid, agent=agent, after=list(after), files=[f"src/x{n}.py"], red_test=["tests/test_a.py::test_a"], budget_usd=0.1)


def test_at_the_same_time_is_only_what_doesnt_wait_for_each_other(two) -> None:  # noqa: F811
    """Break 5 target."""
    assert groups(two, t("t1"), t("t2", "t1"), t("t3", "t1", agent="tests"), t("t4", "t2", "t3")) == \
        [("First", ["t1"]), ("Then, at the same time", ["t2", "t3"]), ("Last", ["t4"])]


def test_a_long_way_round_counts_too(two) -> None:  # noqa: F811
    assert groups(two, t("t1"), t("t2", "t1"), t("t3", "t2", agent="tests"), t("t4", "t1", agent="tests"), t("t5", "t3", "t4")) == \
        [("First", ["t1"]), ("Then, at the same time", ["t2", "t4"]), ("Then", ["t3"]), ("Last", ["t5"])]


def test_one_agent_does_one_part_at_a_time(two) -> None:  # noqa: F811
    assert groups(two, t("t1"), t("t2")) == [("One after the other", ["t1", "t2"])]


def test_only_as_many_as_may_work_at_once_are_said_to(two) -> None:  # noqa: F811
    assert groups(two, t("t1"), t("t2", agent="tests"), at_once=1) == [("One after the other", ["t1", "t2"])]


# His picks ------------------------------------------------------------------------------------------------------------------------

def press(w, picks: list[int]) -> tuple[dict, list[tuple[str, str]]]:
    p = trips(w, approve=False)
    reg, calls = spy_registry()
    srv = make_server(w, ByTask({}), registry=reg)
    srv.app.runner = Truth()
    with client(srv) as c, tab(c) as (ws, _):
        done = action(ws, "approve", {"plan": p.id, "picks": picks})
        while srv.busy:  # what it starts, if anything, goes on after the answer
            time.sleep(0.01)
    return done, calls


def test_a_pick_that_changes_the_tasks_starts_nothing_and_goes_back_to_claude(two) -> None:  # noqa: F811
    """Break 6 target."""
    main = head(two.alpha_repo)
    done, calls = press(two, [2])
    assert done["ok"], done
    assert planruns.runs("alpha") == [] and [c for c, _ in calls] == ["/approve"], "the old plan started"
    (p,) = [p for p in queue.select(vault="alpha") if p.rel_path == "plans/saved-trips-v1.md"]
    assert p.status == "rejected", "the old plan can still be approved"
    (ask,) = planning.waiting("alpha")
    assert ask.plan == "saved-trips-v1" and "What does a saved trip keep? The stops and the time" in ask.words
    note = next((two.alpha / "decisions").glob("*the-stops-and-the-time*.md"))
    assert isinstance(gate.check_basis(plain(two), "schema", "x", f"[[{note.stem}]]"), gate.OK), "his choice is his decision"
    assert git(two.alpha_repo, "diff", "--name-only", main, "HEAD").split() == [f"vault/decisions/{note.name}"]
    assert planpage.detail(plain(two), "saved-trips-v1")["label"] == describe.PLAN_STATUSES["changing"][0]


def test_a_pick_that_doesnt_change_them_goes_into_the_task_text_and_starts(two) -> None:  # noqa: F811
    done, calls = press(two, [3])
    assert done["ok"], done
    assert calls[1] == ("/run", "saved-trips-v1"), calls
    text = (two.alpha / "plans/saved-trips-v1.md").read_text()
    assert text.count("Mohamed chose, for “What does a saved trip keep?”: The stops, with a name") == 4, "every agent reads it"
    note = next((two.alpha / "decisions").glob("*the-stops-with-a-name*.md")).read_text()
    assert "status: accepted" in note and "Easier to find among many. But: one more thing to type." in note
    assert planning.waiting("alpha") == []


@pytest.mark.parametrize("picks", [[], [4], [1, 1], [0], ["1"], [True]])
def test_a_choice_he_didnt_make_approves_nothing(two, picks) -> None:  # noqa: F811
    done, _ = press(two, picks)
    assert not done["ok"]
    assert queue.select(status="pending") and planruns.runs("alpha") == [], "approved without his answer"


# Asking for changes --------------------------------------------------------------------------------------------------------------

def test_asking_for_changes_keeps_his_words_for_claude_until_the_next_version(two) -> None:  # noqa: F811
    p = trips(two, approve=False)
    srv, _ = several(two, {})
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "change", {"plan": "saved-trips-v1", "text": "Fewer parts, please."})["ok"]
    assert (queue.get(p.id).status, queue.get(p.id).status_reason) == ("rejected", "Fewer parts, please.")
    assert toolset.list_plans(plain(two))["mohamed_asked_for"] == [{"change": "saved-trips-v1", "in_his_words": "Fewer parts, please."}]
    assert toolset.plan_status(plain(two), "saved-trips-v1")["mohamed_asked_to_change"] == "Fewer parts, please."
    out = toolset.revise_plan(plain(two), "claude", "saved-trips-v1", plan_of(), "Why.", 1.0)
    assert out["version"] == 2 and planning.waiting("alpha") == []


def test_a_failed_plan_leaves_his_list_only_while_claude_has_it(two) -> None:  # noqa: F811
    failed(two)
    assert [i["kind"] for i in waiting.listed(plain(two))] == ["failed"]
    planning.change(plain(two), "saved-trips-v1", "Another way.")
    assert waiting.listed(plain(two)) == []
    p = plans.revise(plain(two), "claude", "saved-trips-v1", plan_of(), "Why.", daily_cap=1.0).proposal
    assert planning.waiting("alpha") == [] and p.status == "pending"


def test_a_request_for_a_new_plan_is_never_mixed_with_a_change(two) -> None:  # noqa: F811
    trips(two, approve=False)
    planning.change(plain(two), "saved-trips-v1", "Fewer parts.")
    planning.ask("alpha", "A map of every stop")
    planning.ask("alpha", "with their names")
    assert [(p.plan, p.words) for p in planning.waiting("alpha")] == \
        [("saved-trips-v1", "Fewer parts."), (None, "A map of every stop\n\nwith their names")]


# What "Ready to merge" may claim ----------------------------------------------------------------------------------------------------

def test_a_check_that_wasnt_made_isnt_claimed(two) -> None:  # noqa: F811
    run = a_run(two, trips(two), "done", *DONE, text=SUITE)
    texts = lambda: [(c["ok"], c["text"]) for c in waiting.listed(plain(two))[0]["checks"]]  # noqa: E731
    assert texts() == [(True, "All 214 tests pass, with everything the plan added"), (True, "Every test that passed before still passes")]
    planruns.set_run(run.id, "done", text="the full suite: 2 failed, 3 passed")
    assert not any(ok for ok, text in texts() if "pass" in text), texts()
