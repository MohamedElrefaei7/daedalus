"""Commit 25c, E1 and E2: options side by side, what may be in them, and what his own words under them do."""

from __future__ import annotations

import json

import pytest
from test_decisions import decided
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_orchestrator import open_question, tool
from test_parallel import two  # noqa: F401  (a fixture)
from test_plain_text import asked, running
from test_rework import PIECES, calc, failed, the_plan  # noqa: F401  (calc is a fixture)
from test_several import several
from web_helpers import action, client, entries, tab

from daedalus.app import about, compare, describe, waiting
from daedalus.core import activity, items, messages, plain as words, planruns, plans, versions

NO_FAVOURITE = "I don't have a favourite here."


def option(name: str, good: str = "It's easy to notice", but: str = "Somebody has to know about it", work=()) -> dict:
    return {"name": name, "good": good, "but": but, "work": list(work) if isinstance(work, tuple) else work}


SAID = {"title": "What an empty list does", "headline": "What happens when the list is empty?", "why": "Nobody has decided it, and the first part waits for it."}
TWO = [option("Say nothing"), option("Say that it's empty")]


@pytest.fixture
def running_one(two):  # noqa: F811
    with running(two) as run:
        srv, fake = several(two, {})
        yield two, srv, fake, asked(two, run)


def listed(w) -> dict:
    (one,) = waiting.listed(plain(w))
    return one


# What may be in an option ------------------------------------------------------------------------------------------------

def test_a_new_plan_never_says_small(running_one) -> None:
    """Break 2 target: the size is the server's, from the files the part may change and what's left of the money."""
    w, srv, _, q = running_one
    small, big = {"files": ["src/c.py"], "budget_usd": 0.05}, {"files": ["src/new.py"], "budget_usd": 0.05}
    out = tool(srv, "escalate", questions=[q.id], **SAID, options=[option("Nothing more"), option("A bit more", work=(small,)), option("Another part", work=(big,))])
    assert out.ok, out.text
    assert [o["extra"] for o in listed(w)["options"]] == ["None", describe.EXTRA_WORK["small"], describe.EXTRA_WORK["big"]]
    s = plain(w)
    m = messages.get(q.id)
    assert compare.extra(s, m, [{"files": ["src/c.py"], "budget_usd": 5}])[0] == words.BIG, "it doesn't fit what the plan may cost"
    assert compare.extra(s, m, [small] * 9)[0] == words.BIG, "together they don't fit"
    assert compare.extra(s, m, [{"files": ["src/c.py"]}])[0] == words.BIG, "what it costs wasn't said"
    planruns.set_task(q.plan_run, "t1", cost_usd=0.28)
    assert compare.extra(s, m, [small])[0] == words.BIG, "what was spent already doesn't count"
    planruns.set_task(q.plan_run, "t1", cost_usd=0)
    assert tool(srv, "summarize", item=listed(w)["id"], headline=SAID["headline"], why=SAID["why"], options=[TWO[0], option("A bit more", work=(small,))]).ok
    assert listed(w)["options"][1]["extra"] == describe.EXTRA_WORK["small"], "worded again, it's another size"
    assert compare.extra(s, None, [small])[0] == words.BIG and compare.extra(s, None, [])[0] == words.NONE
    assert not tool(srv, "summarize", item=listed(w)["id"], headline=SAID["headline"], why=SAID["why"], options=[{k: v for k, v in TWO[0].items() if k != "work"}, TWO[1]]).ok


@pytest.mark.parametrize("but, work, ok", [("", (), False), ("  ", (), False), ("Nothing", ({"files": ["src/c.py"], "budget_usd": 0.05},), False), ("Nothing", (), True),
                                           ("None.", ({"files": ["src/new.py"]},), False)])
def test_what_he_gives_up_is_always_said(running_one, but, work, ok) -> None:
    """Break 7 target."""
    _, srv, _, q = running_one
    out = tool(srv, "escalate", questions=[q.id], **SAID, options=[TWO[0], option("Say that it's empty", but=but, work=work)])
    assert out.ok is ok, out.text
    if not ok:
        assert "options[2].but" in out.text


def test_no_favourite_without_something_he_can_check(running_one) -> None:
    """Break 6 target."""
    w, srv, _, q = running_one
    for suggested in (None, {"option": 2, "why": "It reads better", "basis": "[[no-such-decision]]"}, {"option": 2, "why": "It reads better"}):
        tool(srv, "escalate", questions=[q.id], **SAID, options=TWO, **({"suggested": suggested} if suggested else {}))
    i = listed(w)
    assert not [o for o in i["options"] if o["why"]] and i["none"] == NO_FAVOURITE
    tool(srv, "summarize", item=i["id"], headline=SAID["headline"], why=SAID["why"], options=TWO, suggested={"option": 2, "why": "The plan says so", "basis": "plan:t2"})
    i = listed(w)
    assert [bool(o["why"]) for o in i["options"]] == [True, False] and i["options"][0]["name"] == "Say that it's empty", "the suggested one comes first"
    assert (i["options"][0]["ref"] or i["options"][0]["basis"]) and not i["none"]


def test_what_a_suggestion_rests_on_is_there_to_check() -> None:
    assert compare.option("a", "b", "c", "none", "why", "", "file:src/a.py")["basis"] == "You can check it in src/a.py."
    assert compare.option("a", "b", "c", "none", "why", "[[x]]", "[[x]]")["basis"] == "" == compare.option("a", "b", "c", "none")["basis"]


def test_with_more_than_three_he_sees_the_ones_that_differ_most(running_one) -> None:
    w, srv, _, q = running_one
    five = [option("A list with the newest first", "The newest is on top"), option("A list with the newest last", "The newest is at the end"),
            option("A map", "Where each one goes is easy to see", "It needs more room"), option("A list with the oldest first", "The oldest is on top"),
            option("A search field", "Finds one by its name", "Nothing shows until something is typed")]
    out = tool(srv, "escalate", questions=[q.id], **SAID, options=five, suggested={"option": 4, "why": "The plan says so", "basis": "plan:t2"})
    assert out.ok, out.text
    i = listed(w)
    assert [o["name"] for o in i["options"]] == ["A list with the oldest first", "A search field", "A map"] or \
        [o["name"] for o in i["options"]] == ["A list with the oldest first", "A map", "A search field"]
    assert i["others"] == "There are 2 other options too. Ask, and I'll tell you about them."


@pytest.mark.parametrize("word", ["test", "step", "task", "file", "function", "error code", "merge", "commit", "branch", "rebase", "conflict", "diff", "push", "worktree", "repository", "stash"])
def test_an_option_never_says_how_its_built(word) -> None:
    for kind in ("question", "why", "option", "good", "but", "reason"):
        assert not words.ok(f"One more {word} for it", kind), f"{word!r} got into {kind}"
        assert words.ok(words.made(f"One more {word} for it", kind), kind), "and what stands in for it has the word too"
    assert words.ok("The main screen has a longer list", "good")


# His words under it ------------------------------------------------------------------------------------------------------

def answering(kind: str, reply: str = ""):
    return lambda _said: json.dumps({"is": kind, "reply": reply})


@pytest.mark.parametrize("text", ["What does that mean?", "what does that mean", "I don't get the second one", "Which one is easier for riders", "why not both",
                                  "Say nothing? What would riders see", "explain the first one", "Is the first one slower?"])
def test_a_question_gets_an_answer_and_the_decision_stays_open(running_one, text) -> None:
    """Break 1 target. ★ Even when the model takes it for an answer."""
    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    before, item = decided(w), listed(w)["id"]
    with client(srv) as c, tab(c) as (ws, _):
        for kind, reply in (("question", "People see an empty page, with no words on it."), ("answer", "")):
            fake.about = answering(kind, reply)
            assert action(ws, "about", {"id": item, "text": text})["ok"]
            assert items.get(item).open and decided(w) == before, f"{text!r} was saved as his decision"
            assert messages.get(q.id).answer is None
            said = listed(w)["talk"]["said"]
            assert said[-2]["text"] == text and said[-2]["his"]
            if kind == "question":
                assert said[-1]["text"] == reply and not listed(w)["talk"]["mine"]
                assert describe.READ_HIS_WORDS in str(entries(c)) and "'is'" not in str(entries(c)) and '"is"' not in str(entries(c)), "the raw reply is in his activity"
    assert not [t for t in items.talk(item) if t.who == "it" and words.building(t.text)]


@pytest.mark.parametrize("text, name", [("Say nothing", "Say nothing"), ("say NOTHING.", "Say nothing"), ("the second one", "Say that it's empty"), ("2", "Say that it's empty"),
                                        ("I'd go with the first", "Say nothing"), ("Let's do “Say that it’s empty”", "Say that it's empty")])
def test_naming_an_option_chooses_it_without_a_model(running_one, text, name) -> None:
    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    about.hear(srv.app, listed(w)["id"], text)
    assert not fake.heard and messages.get(q.id).answer == name


def test_his_own_answer_closes_it_word_for_word_and_an_unclear_one_is_asked_about(running_one) -> None:
    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    item = listed(w)["id"]
    fake.about = answering("answer")
    for unclear in ("maybe the first one", "you decide", "ok", "either is fine"):
        about.hear(srv.app, item, unclear)
        i = listed(w)
        assert i["talk"]["mine"] and unclear in i["talk"]["said"][-1]["text"], f"{unclear!r} closed it"
    assert not fake.heard, "nothing had to be asked of a model for those"
    about.settle(srv.app, item)
    assert messages.get(q.id).answer == "either is fine", "his yes saves the last one, as he wrote it"


def test_a_clear_answer_of_his_own_closes_it(running_one) -> None:
    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    fake.about = answering("answer")
    about.hear(srv.app, listed(w)["id"], "Show the last list riders had, greyed out")
    assert messages.get(q.id).answer == "Show the last list riders had, greyed out"
    assert "Show the last list riders had, greyed out" in "".join(decided(w).values())


def test_without_a_model_his_words_wait_for_his_yes(running_one) -> None:
    import httpx2

    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    fake.about = lambda _said: httpx2.Response(500, json={})
    before = decided(w)
    about.hear(srv.app, listed(w)["id"], "Show the last list riders had, greyed out")
    assert decided(w) == before and listed(w)["talk"]["mine"]
    with pytest.raises((messages.MessageError, ValueError)):
        about.settle(srv.app, "nothing")


def test_an_answer_in_technical_words_isnt_shown_unless_he_asks_for_it(running_one) -> None:
    w, srv, fake, q = running_one
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=TWO).ok
    item = listed(w)["id"]
    fake.about = answering("question", "The test expects the function to return an empty file.")
    about.hear(srv.app, item, "What would riders see?")
    assert listed(w)["talk"]["said"][-1]["text"] == describe.cant_explain(SAID["why"])
    about.hear(srv.app, item, "What's the technical version of that?")
    assert "The test expects" in listed(w)["talk"]["said"][-1]["text"]


def test_a_question_in_the_terminal_is_never_saved_as_the_answer(two) -> None:  # noqa: F811
    from daedalus.app import commands

    srv, _ = several(two, {})
    q = open_question(two)
    assert tool(srv, "escalate", questions=[q.id], **SAID, options=[*TWO]).ok
    before = decided(two)
    with activity.mohamed():
        with pytest.raises(ValueError, match="nothing was saved"):
            commands.answer(srv.app, commands.Args("/answer", f"{messages.get(q.id).item} What does that mean?", ""))
        assert decided(two) == before
        commands.answer(srv.app, commands.Args("/answer", f"{messages.get(q.id).item} Say nothing", ""))
    assert messages.get(q.id).answer == "Say nothing"


# The four of commit 24's live check, as they should have been --------------------------------------------------------------

FOUR = {
    "the kind of calculator": {
        "headline": "What should the calculator do next?", "why": "Adding, taking away, multiplying and dividing work already, each by its own word.",
        "options": [option("Take a whole sum at once", "You type 2 + 3 and get 5", "The words you use now do the same thing twice"),
                    option("Stay open and ask for sums", "You do one sum after the other", "You have to close it yourself"),
                    option("Keep it as it is", "Nothing new to learn", "Each sum still needs its own word")]},
    "where it appears": {
        "headline": "Where should the calculator with a display and buttons be?", "why": "You asked for buttons, and there are two places they can go.",
        "options": [option("Inside the terminal", "It opens at once, where you are already", "The buttons are drawn with letters"),
                    option("In a window of its own", "It looks like the calculator on your computer", "It takes longer to open")]},
    "the decimal point": {
        "headline": "Which problem with the decimal point comes first?", "why": "There are two, and fixing one doesn't fix the other.",
        "options": [option("A point pressed first gets lost", "Pressing . and 5 gives 0.5", "Long answers stay untidy for now"),
                    option("Answers are long and untidy", "0.1 + 0.2 gives 0.3", "You still have to press 0 before the point")]}}
STUCK = {"headline": "How should the work on the calculator's buttons go on?", "why": "It stopped at its first part, before any of it was there.",
         "options": [option("In smaller pieces", "Each piece is done and checked by itself", "It may take a little longer", {"task": "t2", "pieces": PIECES}),
                     option("More time for it", "It goes on just as it was", "It may stop in the same place", {"task": "t2", "pieces": [{"tries": 4}]})]}


@pytest.mark.parametrize("which", list(FOUR))
def test_what_he_couldnt_choose_from_last_time_passes_every_check_now(running_one, which) -> None:
    """Break 8 target, for three of the four."""
    w, srv, _, q = running_one
    out = tool(srv, "escalate", questions=[q.id], title="The calculator", **FOUR[which])
    assert out.ok, out.text
    i = listed(w)
    assert (i["heading"], i["why"], i["made"]) == (FOUR[which]["headline"], FOUR[which]["why"], "")
    assert [o["name"] for o in i["options"]] == [o["name"] for o in FOUR[which]["options"]] and i["none"] == NO_FAVOURITE and i["more"] == []
    shown = [i[k] for k in ("label", "heading", "why", "none", "field")] + [o[k] for o in i["options"] for k in ("name", "good", "but", "extra")] + [i["after"].get("text", "")]
    assert not [w for text in shown for w in words.building(text)], shown


def test_the_stuck_one_is_only_about_the_way_of_working(calc) -> None:  # noqa: F811
    """Break 8 target, for the third: it never reaches him, or says that what he gets is the same."""
    the_plan(calc)
    run = failed(calc)
    assert [compare.another_way(plain(calc), run, o["work"]) for o in STUCK["options"]] == [("small", True, ""), ("none", True, "")]
    versions.set_setting("alpha", "ways", "ask")
    srv, _ = several(calc, {})
    out = tool(srv, "summarize", item=listed(calc)["id"], **STUCK)
    assert out.ok, out.text
    i = listed(calc)
    assert (i["heading"], i["same"], i["label"]) == (STUCK["headline"], describe.SAME_RESULT, "Something is stuck")


def test_a_plan_with_a_choice_shows_it_the_same_way(two) -> None:  # noqa: F811
    from test_plain_text import trips

    from daedalus.app import planpage

    trips(two, approve=False)
    (choice,) = planpage.detail(plain(two), "saved-trips-v1")["plain"]["choices"]
    assert choice["picked"] == 0 and choice["options"][0]["why"], "the suggested one is picked for him, or isn't suggested any more"  # commit 26c
    assert [o["back"] for o in choice["options"]] == [False, True, False]
    assert plans.MAX_OPTIONS == items.MAX_OPTIONS
