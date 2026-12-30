"""Commit 25d: the strip above the graph. How each plan is going, whether anything needs him, and where a press leads."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fakes import FakeDeepSeek
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_orchestrator import open_question
from test_parallel import two  # noqa: F401  (a fixture)
from test_several import BEARER
from test_plain_text import DONE, SUITE, a_run, asked, failed, now_, running, trips
from versions_help import finished, key, suite, w  # noqa: F401  (two are fixtures)
from web_helpers import client, make_server, tab, until

from daedalus.app import describe, strip, versioncontrol, waiting
from daedalus.core import items, planning, planruns, rework, versions
from daedalus.core.apply import reject
from daedalus.terminal import versions as acts

SAYS, NOTHING = describe.STRIP, describe.STRIP["nothing"]


def shown(w, prompts=None, **kw) -> dict:  # noqa: F811
    s = plain(w)
    return strip.read(s, waiting.listed(s, prompts), **kw)


def one(w, **kw) -> dict:  # noqa: F811
    (b,) = shown(w, **kw)["blocks"]
    return b


# How a plan is going ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("done", "parts", "says"), [(0, 4, "Just started"), (1, 4, "Being built"), (2, 4, "Being built"), (5, 7, "Being built"), (3, 4, "Nearly done"), (4, 5, "Nearly done"), (4, 4, "Final checks"),
                                                     (1, 1, "Final checks"), (0, 1, "Just started")])
def test_nearly_done_is_at_least_three_quarters(done, parts, says) -> None:
    """Break 25d/3 target."""
    assert strip.far(done, parts) == says


def test_the_bar_and_the_words_come_from_the_plans_own_parts(two) -> None:  # noqa: F811
    with running(two) as run:
        b = one(two)
        assert (b["name"], b["says"], b["done"], b["parts"], b["needs"]) == ("Saved trips", "Being built", 1, 4, False)
        assert b["go"] == {"to": "plan", "ref": "saved-trips-v1"}
        now_(run, "running", ("t2", "done"), ("t3", "done"))
        assert (one(two)["says"], one(two)["done"]) == ("Nearly done", 3)
        q = asked(two, run)
        b = one(two)
        assert (b["says"], b["go"], b["needs"], b["tone"]) == ("Nearly done. One question for you", {"to": "decision", "ref": q.item}, True, "warn")


def test_a_plan_that_waits_to_be_read(two) -> None:  # noqa: F811
    trips(two, approve=False)
    b = one(two)
    assert (b["says"], b["go"], b["needs"], b["done"]) == ("Plan ready for you to read", {"to": "plan", "ref": "saved-trips-v1"}, True, None)


def test_a_plan_that_got_stuck_leads_to_its_own_question(two) -> None:  # noqa: F811
    run = failed(two)
    (item,) = waiting.listed(plain(two))
    b = one(two)
    assert (b["says"], b["go"], b["done"]) == ("Stuck. Needs your choice", {"to": "decision", "ref": item["id"]}, 2)
    planning.change(plain(two), "saved-trips-v1", "Fewer parts.")
    b = one(two)
    assert (b["says"], b["needs"], b["go"]["to"]) == ("Goes back to Claude next", False, "plan"), "he has said what he wants already"
    assert planruns.get(run.id).status == "failed"


def test_while_the_orchestrator_looks_for_another_way_he_isnt_asked(two, monkeypatch) -> None:  # noqa: F811
    run = failed(two)
    monkeypatch.setattr(waiting, "being_handled", {run.id})
    b = shown(two)
    assert [x["says"] for x in b["blocks"]] == ["Stuck. Looking for another way"] and not b["quiet"] and not b["blocks"][0]["needs"]


@pytest.mark.parametrize(("reason", "says"), [("question", "Your answer is in. It can go on"), ("interrupted", "Paused. It can go on"), ("setup", "Needs something set up first")])
def test_a_plan_that_stopped_and_can_go_on_leads_to_its_page(two, reason, says) -> None:  # noqa: F811
    a_run(two, trips(two), "stopped", ("t1", "done"), ("t2", "stopped"), reason=reason)
    b = one(two)
    assert (b["says"], b["needs"], b["go"]) == (says, True, {"to": "plan", "ref": "saved-trips-v1"})


def test_one_he_approved_that_hasnt_started_needs_him_and_one_going_on_another_way_doesnt(two, monkeypatch) -> None:  # noqa: F811
    trips(two)
    assert (one(two)["says"], one(two)["needs"]) == ("Approved. Not started yet", True)
    monkeypatch.setattr(rework, "waiting_to_start", lambda _s: "saved-trips-v1")
    assert (one(two)["says"], one(two)["needs"]) == ("Going on another way", False)


@pytest.mark.as_shipped
def test_finished_work_leads_to_its_line_and_stays_a_day_once_its_in(w, suite) -> None:  # noqa: F811
    run = finished(w, "fares", {"src/fares.py": "PRICE = 1\n"})
    b = one(w)
    assert (b["says"], b["go"], b["needs"]) == ("Finished. Final checks", {"to": "version", "ref": key(run)}, False), "it goes in by itself"
    versions.set_setting("alpha", "finished", "ask")
    b = one(w)
    assert (b["says"], b["needs"], b["go"]) == ("Finished. Ready to add", True, {"to": "version", "ref": key(run)})
    a = acts.add(plain(w), key(run), runner=suite)
    b = shown(w)
    assert [(x["says"], x["tone"], x["go"]["ref"], x["done"], x["parts"]) for x in b["blocks"]] == [("Finished and in the project", "good", key(run), 1, 1)]
    assert b["quiet"] == NOTHING, "nothing runs and nothing waits"
    at = datetime.fromisoformat(a.created_at.replace("Z", "+00:00"))
    assert shown(w, now=at + timedelta(hours=23, minutes=59))["blocks"] and not shown(w, now=at + timedelta(hours=24, minutes=1))["blocks"]
    acts.take_out(plain(w), [key(run)], runner=suite)
    assert not shown(w)["blocks"], "it was taken out"


# Whether anything needs him ------------------------------------------------------------------------------------------------------------

def every_kind(w) -> list:  # noqa: F811
    """Each way something can wait for him without a plan of its own, as what makes it."""
    return [lambda: items.hand_over(open_question(w, "Which colour is the button?")),
            lambda: items.add("alpha", items.PLANNING, planning_paused()),
            lambda: versions.ask("alpha", "send", {}, "seen", "Shall I send it?")]


def planning_paused() -> str:
    p = planning.ask("alpha", "A map")
    planning.begin(p.id)
    planning.pause(p.id, "stopped")
    return f"{p.id}:{planning.get(p.id).pauses}"


@pytest.mark.parametrize("n", range(3))
def test_nothing_needs_you_is_never_said_while_something_waits(two, n) -> None:  # noqa: F811
    """Break 25d/1 target: what waits belongs to no plan, so no plan's block says it."""
    assert (shown(two)["blocks"], shown(two)["quiet"]) == ([], NOTHING)
    every_kind(two)[n]()
    d = shown(two)
    assert not d["quiet"], "it says that nothing needs him while a decision is open"
    assert [b["needs"] for b in d["blocks"]] == [True]


def test_a_card_or_a_question_on_his_page_counts_too(two) -> None:  # noqa: F811
    d = shown(two, asked=("q-1", "c-2"))
    assert (d["quiet"], [(b["says"], b["go"]) for b in d["blocks"]]) == ("", [("2 things need you", {"to": "decision", "ref": "q-1"})])


def test_every_plans_wait_is_seen_once(two) -> None:  # noqa: F811
    """What waits is on one block each: its plan's, or the one for everything else."""
    with running(two) as run:
        q = asked(two, run)
        other = items.hand_over(open_question(two, "Which colour is the button?"))
        items.order("alpha", [other.item, q.item])
        d = shown(two)
        assert [(b["name"], b["says"], b["go"]["ref"]) for b in d["blocks"]] == [("Something else", "One thing needs you", other.item), ("Saved trips", "Being built. One question for you", q.item)]


def test_a_checkin_of_a_running_plan_is_a_question(two) -> None:  # noqa: F811
    with running(two) as run:
        items.add("alpha", items.CHECKIN, "c1", run.id, "t2")
        prompt = SimpleNamespace(id="c1", panel="checkin", heading="How should it go on?", facts=[], choices=("c", "s"))
        (i,) = waiting.listed(plain(two), {"c1": prompt})
        assert shown(two, {"c1": prompt})["blocks"][0]["go"] == {"to": "decision", "ref": i["id"]}


def test_a_block_leads_to_the_same_thing_after_another_was_settled(two) -> None:  # noqa: F811
    """Break 25d/2 target: it carries the name of what it leads to, never its place."""
    with running(two) as run:
        first = items.hand_over(open_question(two, "Which colour is the button?"))
        second = asked(two, run)
        before = {b["name"]: b["go"]["ref"] for b in shown(two)["blocks"]}
        assert before == {"Something else": first.item, "Saved trips": second.item}
        items.settle(first.item)
        after = {b["name"]: b["go"]["ref"] for b in shown(two)["blocks"]}
        assert after == {"Saved trips": second.item} and items.get(before["Saved trips"]).open


# How many, and in which order -------------------------------------------------------------------------------------------------------------------

@pytest.mark.as_shipped
def test_what_needs_him_is_first_and_only_the_rest_is_ever_folded(w, suite, monkeypatch) -> None:  # noqa: F811
    versions.set_setting("alpha", "finished", "ask")
    runs = [finished(w, f"plan-{n}", {f"src/p{n}.py": "A = 1\n"}) for n in "abcdefg"]
    acts.add(plain(w), key(runs[0]), runner=suite)
    d = shown(w)
    assert [b["needs"] for b in d["blocks"]] == [True] * 6 and d["more"] == "1 more" and d["count"] == 6
    acts.add(plain(w), key(runs[1]), runner=suite)
    acts.add(plain(w), key(runs[2]), runner=suite)
    d = shown(w)
    assert [b["needs"] for b in d["blocks"]] == [True] * 4 + [False] and d["more"] == "2 more" and d["count"] == 4
    assert d["blocks"][4]["go"]["ref"] == key(runs[2]), "what went in last isn't the first of those"


def test_a_stopped_plan_past_five_is_there_and_counted(w) -> None:  # noqa: F811
    """★ Break 26.0/1 target: seven plans, and the stopped one is the last."""
    versions.set_setting("alpha", "finished", "ask")
    for n in "abcdef":
        finished(w, f"plan-{n}", {f"src/p{n}.py": "A = 1\n"})
    stopped = finished(w, "zoo", {"src/zoo.py": "A = 1\n"}, status="stopped")
    d = shown(w)
    assert (d["blocks"][-1]["go"], d["blocks"][-1]["needs"]) == ({"to": "plan", "ref": "zoo-v1"}, True), "the stopped plan is folded away"
    assert len(d["blocks"]) == 7 and d["more"] == "" and d["count"] == 7, "the stopped plan isn't counted"
    assert planruns.get(stopped.id).status == "stopped"
    with client(make_server(w, FakeDeepSeek())) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        got = until(ws, "agents")
        assert got["waiting"] == 7 and got["waiting_text"] == "7 waiting for you", "the number at the orchestrator leaves something out"


def test_each_thing_that_needs_him_is_counted_once(two) -> None:  # noqa: F811
    trips(two, approve=False)
    assert shown(two)["count"] == 1
    q = items.hand_over(open_question(two, "Which colour is the button?"))
    d = shown(two, asked=("q-1",))
    assert d["count"] == 3 and q.item, "a plan to read, a decision, and a question that's open on his page"


def test_what_waits_and_two_questions_of_one_plan_are_counted_as_they_are(two) -> None:  # noqa: F811
    with running(two) as run:
        assert shown(two)["count"] == 0, "work that needs nothing is counted"
        asked(two, run), items.hand_over(open_question(two, "How many are shown?", plan_run=run.id, task="t3"))
        d = shown(two)
        assert len(d["blocks"]) == 1 and d["count"] == 2


def test_the_words_and_the_number_dont_ask_a_model(two, monkeypatch) -> None:  # noqa: F811
    from daedalus.terminal import meter

    monkeypatch.setattr(meter, "metered_call", lambda *_a, **_k: pytest.fail("a model was asked"))
    a_run(two, trips(two), "done", *DONE, text=SUITE)
    assert one(two)["name"] == "Saved trips"


def test_it_reaches_the_page_with_the_decisions_it_leads_to(two) -> None:  # noqa: F811
    """★ In one message, so a block can't lead to something his list hasn't got."""
    items.hand_over(open_question(two, "Which colour is the button?"))
    srv = make_server(two, FakeDeepSeek())
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        m = until(ws, lambda m: m["type"] == "agents")
        assert m["strip"]["blocks"][0]["go"]["ref"] in [i["id"] for i in m["items"]] and m["strip"]["quiet"] == ""
        assert m["strip"]["blocks"][0]["go"]["ref"] == m["items"][0]["id"]


def test_the_number_beside_versions_and_the_strip_agree(w, suite) -> None:  # noqa: F811
    finished(w, "fares", {"src/fares.py": "PRICE = 1\n"})
    finished(w, "maps", {"src/maps.py": "M = 1\n"})
    s = plain(w)
    assert versioncontrol.count(s) == sum(b["go"]["to"] == "version" and b["needs"] for b in shown(w)["blocks"]) == 2


def test_a_plan_he_turned_down_isnt_there(two) -> None:  # noqa: F811
    p = trips(two, approve=False)
    reject(p.id, "no")
    assert shown(two)["blocks"] == []
