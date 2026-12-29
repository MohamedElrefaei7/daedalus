"""Commit 25e: what his words come to where they don't ask for something plain and simple. ★ When they ask, wait, pass on what somebody else
says, or want a thing left alone, nothing is saved, started or thrown away because of them."""

from __future__ import annotations

import pytest
from test_compare import SAID, TWO, answering, listed, option, running_one  # noqa: F401  (running_one is a fixture)
from test_decisions import decided
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_orchestrator import tool
from test_parallel import two  # noqa: F401  (a fixture)
from test_rework import calc, failed, the_plan  # noqa: F401  (calc is a fixture)
from test_several import several
from web_helpers import action, client, tab

from daedalus.app import about, describe, orchestrator, planpage, waiting
from daedalus.core import items, messages, planning, versions
from daedalus.core import plain as words


# Under a decision --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["Say nothing?", "say nothing ?", "the first one?", "the first?", "2?", "I'd go with the first?"])
def test_an_options_name_with_a_question_mark_is_a_question(running_one, text) -> None:  # noqa: F811
    """Break 1 target: this was saved as his decision."""
    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    before, item = decided(w), listed(w)["id"]
    fake.about = answering("question", "People see an empty page.")
    about.hear(srv.app, item, text)
    assert items.get(item).open and messages.get(q.id).answer is None and decided(w) == before


@pytest.mark.parametrize("text", ["my brother says take the first", "The README says to say nothing", "backend wants the second", "first one but only if it's cheap",
                                  "say nothing when it's a phone", "forget it", "drop it", "never mind", "delete the whole plan", "leave it as it is"])
def test_what_isnt_quite_his_answer_waits_for_his_yes(running_one, text) -> None:  # noqa: F811
    """Break 2 target. ★ Even when the model takes it for an answer."""
    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    before, item = decided(w), listed(w)["id"]
    fake.about = answering("answer")
    about.hear(srv.app, item, text)
    assert items.get(item).open and decided(w) == before and listed(w)["talk"]["mine"], f"{text!r} was saved"


def test_the_last_one_is_the_last(running_one) -> None:  # noqa: F811
    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    about.hear(srv.app, listed(w)["id"], "the last one")
    assert messages.get(q.id).answer == "Say that it's empty" and not fake.heard


# Under a plan that got stuck ------------------------------------------------------------------------------------------------

@pytest.fixture
def stuck(calc):  # noqa: F811
    the_plan(calc)
    run = failed(calc)
    versions.set_setting("alpha", "ways", "ask")
    srv, fake = several(calc, {})
    return calc, srv, fake, run


def quiet(w, run) -> None:
    """★ Nothing was started, spent or thrown away, and it isn't his any more."""
    assert not planning.waiting("alpha"), "Claude was asked to change the plan"
    assert waiting.listed(plain(w)) == [] and versions.aside("alpha") == {f"plan:{run.id}"}
    assert planpage.has_work(plain(w), run) or run.wt_slug


@pytest.mark.parametrize("text", ["forget it", "Drop it.", "stop it", "delete the whole plan", "I don't want this any more", "leave it as it is", "never mind", "Stop this plan here", "just leave it"])
def test_leaving_a_stuck_plan_starts_nothing(stuck, text) -> None:
    """Break 3 target: every one of these used to start Claude."""
    w, srv, fake, run = stuck
    fake.about = answering("answer")
    said = about.hear(srv.app, listed(w)["id"], text)
    quiet(w, run)
    assert "set aside" in said and "Nothing is lost" in said


def test_an_option_that_ends_it_does_just_that(stuck) -> None:
    """Break 4 target: "nothing more is spent on it" was a button that started Claude, and said "Big. It needs a new plan"."""
    w, srv, _, run = stuck
    end = option("Leave the buttons out", "Nothing more is spent on it", "There are no buttons", "end")
    told = tool(srv, "summarize", item=listed(w)["id"], headline="How should the buttons go on?", why="They stopped at their first part.",
                options=[option("Try it with a list", "It's simpler", "It looks plainer", None), end])
    assert told.ok, told.text
    other, last = listed(w)["options"]
    assert (last["do"], last["extra"]) == ("leave", "None") and (other["do"], other["extra"]) == ("change", describe.EXTRA_WORK["big"])
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, last["do"], last["args"])["ok"]
    quiet(w, run)


@pytest.mark.parametrize("name, good, ends", [("Stop this plan here", "Nothing else changes", True), ("Leave it out", "Nothing more is spent on it", True),
                                              ("Ask for less", "The rest is built", False), ("Wait", "Nothing more is built until you say so", False)])
def test_an_option_that_only_says_it_ends_is_one_too(name, good, ends) -> None:
    """Those that were written before, or by a model that forgot to say so."""
    assert words.ends({"name": name, "good": good, "but": "", "work": None}) is ends


def test_the_button_leaves_it_and_picking_it_up_brings_it_back(stuck) -> None:
    from daedalus.app import versioning

    w, srv, _, run = stuck
    i = listed(w)
    assert [b["label"] for b in i["buttons"]] == [describe.HAVE_CLAUDE["name"], describe.LEAVE_PLAN]
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, i["buttons"][1]["name"], i["buttons"][1]["args"])["ok"]
        assert not action(ws, "leave", {"id": "nothing"})["ok"]
    quiet(w, run)
    assert versioning.do(plain(w), versions.PICKUP, keys=(f"plan:{run.id}",)).what == "did"
    assert listed(w)["id"] == i["id"], "it's stuck again, and nobody said so"


@pytest.mark.parametrize("text", ["run it again", "try again", "Backend says use a list"])
def test_starting_claude_on_unclear_words_is_asked_first(stuck, text) -> None:
    w, srv, fake, _ = stuck
    fake.about = answering("answer")
    said = about.hear(srv.app, listed(w)["id"], text)
    assert not planning.waiting("alpha") and "Claude" in said and said.count("?") == 1 and listed(w)["talk"]["mine"]
    assert versions.aside("alpha") == set()


def test_the_orchestrator_is_told_the_id_of_what_it_has_to_sum_up(stuck) -> None:
    """Break 5 target: it was woken about a plan whose item it wasn't shown, and guessed at names."""
    w, _, _, run = stuck
    waiting.sync(plain(w))
    item = next(i.id for i in items.waiting("alpha") if i.kind == items.FAILED)
    waiting.being_handled.add(run.id)
    try:
        assert waiting.listed(plain(w)) == [], "it isn't his yet"
        assert [v["item"] for v in orchestrator.waiting_view(plain(w), {}) if "item" in v] == [item]
    finally:
        waiting.being_handled.discard(run.id)


def test_why_it_stopped_is_in_what_an_answer_rests_on(stuck) -> None:
    """Break 28 target: "Why did it stop?" was answered with "I don't know"."""
    w, srv, fake, run = stuck
    told = []
    fake.about = lambda said: (told.append(said), answering("question", "It ran out of tries.")(said))[1]
    about.hear(srv.app, listed(w)["id"], "Why did it stop?")
    assert "How the plan stopped" in told[0] and "out of tries" in told[0] and "Failed: " in told[0]
