"""Commit 26c: his idea on the page, what's still open in it, and that Claude and the orchestrator go by it. The models are fakes."""

from __future__ import annotations

import json

import pytest
from core_conftest import write_note
from fake_claude import call
from fakes import reply_chunks
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_orchestrator import open_question, tool
from test_parallel import two  # noqa: F401  (a fixture)
from test_planning_with_claude import begin, child, done, handed_in, plan_fm, reads, tells  # noqa: F401  (a fixture)
from test_several import several
from web_helpers import TOKEN, action, client, make_server, tab

from daedalus.app import acts, briefing, describe, ideas, planpage, waiting
from daedalus.core import idea, messages
from daedalus.terminal import prompts

TEXT = ("A dayly list of trips.\n\nA late start costs nothing.  Every trip is saved once.\nThe list: I think 20 trips is enough, but it depends.\n"
        "The names of the badges are placeholders.\n")
BEARER = {"authorization": f"Bearer {TOKEN}"}
TIMER = {"question": "How long is the list on an ordinary day?", "line": "I think 20 trips is enough, but it depends."}
NAMES = {"question": "What are the badges called?", "line": "The names of the badges are placeholders."}


def write(w, text: str = TEXT) -> None:
    now = idea.read(plain(w))
    idea.save(plain(w), text, now.sha if now else "")


def lists(*open_, later=()):
    return lambda said: tells("list_open", open=list(open_), later=list(later)) if "What's still open in his idea?" in said else None


def looked(srv, again: bool = False) -> None:
    assert srv.ideas.nudge(again=again)
    srv.ideas.thread.join(20)
    assert not srv.ideas.busy()


def card(w) -> dict:
    return planpage.cards(plain(w))["idea"]


# On the page ---------------------------------------------------------------------------------------------------------------------------

def test_he_writes_it_on_the_page_and_its_the_first_card(two, fake) -> None:  # noqa: F811
    fake.planning = lists(TIMER, NAMES)
    srv = make_server(two, fake)
    with client(srv) as c, tab(c) as (ws, _):
        assert card(two)["text"] == "" and card(two)["heading"] == ""
        got = action(ws, "idea_save", {"text": TEXT, "was": ""})
        assert got["ok"] and "exactly as you wrote it" in got["html"], got
        assert (two.alpha / "Your idea.md").read_bytes() == TEXT.encode()
        srv.ideas.nudge()
        srv.ideas.thread.join(20)
        d = card(two)
        assert (d["text"], d["heading"], [o["question"] for o in d["open"]]) == (TEXT, "Still open (2)", [TIMER["question"], NAMES["question"]])
        assert waiting.everything(plain(two))["items"] == [], "what's open is a list, and no pile of questions"
        assert not action(ws, "idea_save", {"text": "Newer", "was": ""}, aid="a2")["ok"], "it went over what's there"
        changed = action(ws, "idea_save", {"text": TEXT + "More.", "was": d["sha"]}, aid="a3")
        assert changed["ok"], changed
        (before,) = card(two)["earlier"]
        url = f"/api/idea?commit={before['commit']}"
        assert c.get(url).status_code == 401 and c.get(url, headers=BEARER).json() == {"text": TEXT}
        assert c.get("/api/idea?commit=HEAD", headers=BEARER).status_code != 200, "any file of the project's history could be asked for"


@pytest.mark.parametrize("args", [{"text": TEXT}, {"text": 5, "was": ""}, {"text": TEXT, "was": "abc"}, {"text": " ", "was": ""}, {"text": TEXT, "was": "", "by": "x"}])
def test_whats_not_as_the_page_sends_it_changes_nothing(two, fake, args: dict) -> None:  # noqa: F811
    srv = make_server(two, fake)
    with client(srv) as c, tab(c) as (ws, _):
        assert not action(ws, "idea_save", args)["ok"]
    assert idea.read(plain(two)) is None


def test_no_model_can_run_what_writes_it(two, fake) -> None:  # noqa: F811
    """★ Break 1 target, for the orchestrator: no act of its is this command, and no tool of its writes the file."""
    assert "/idea" in acts.MOHAMEDS and not [a.name for a in acts.ACTS.values() if "/idea" in a.commands]
    write(two)
    srv, _ = several(two, {})
    for name, args in {"act": {"command": "idea", "args": {"text": "x"}}, "write_note": {"rel_path": "Your idea.md", "content": "x", "summary": "x"},
                       "edit_note": {"rel_path": "Your idea.md", "old": "dayly", "new": "daily", "summary": "a typo"},
                       "propose_edit": {"rel_path": "Your idea.md", "content": TEXT.replace("dayly", "daily"), "summary": "a typo"}}.items():
        assert not tool(srv, name, **args).ok, name
    assert (two.alpha / "Your idea.md").read_text() == TEXT, "the orchestrator corrected his spelling"


# What's open ----------------------------------------------------------------------------------------------------------------------------

def test_every_line_and_decision_is_looked_up(two, fake) -> None:  # noqa: F811
    write_note(two.alpha, "decisions/saved-twice.md", "decision", "# Saving\n\n## Decision\n\nA trip can be saved as often as you like.\n")
    write(two)
    told = []

    def answer(said: str):
        if "What's still open" in said:
            told.append(said)
            return tells("list_open", open=[TIMER, {"question": "How much does it cost?", "line": "It costs money."}],
                         later=[{"line": "Every trip is saved once.", "decision": "[[saved-twice]]"}, {"line": "Every trip is saved once.", "decision": "[[nothing-like-it]]"}])
        return None
    fake.planning = answer
    srv = make_server(two, fake)
    looked(srv)
    d = card(two)
    assert [o["question"] for o in d["open"]] == [TIMER["question"]], "a line that isn't his came through"
    (b,) = d["beside"]
    assert (b["line"], b["ref"]) == ("Every trip is saved once.", "[[decisions/saved-twice]]") and "as often as you like" in b["says"]
    assert "A trip can be saved as often as you like" in told[0]
    assert not srv.ideas.nudge(), "it looks again at what it looked at"
    write_note(two.alpha, "decisions/another.md", "decision", "# Another\n\n## Decision\n\nYes.\n")
    fake.planning = lists()
    looked(srv)


def test_a_look_that_fails_is_said_and_waits_for_his_press(two, fake) -> None:  # noqa: F811
    write(two)
    fake.planning = lambda said: reply_chunks("I had a look.")
    srv = make_server(two, fake)
    looked(srv)
    d = card(two)
    assert d["again"] and d["heading"] == "" and "couldn't be listed" in d["state"], "nothing is open, it says, and nobody looked"
    assert not srv.ideas.nudge()
    fake.planning = lists(TIMER)
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "idea_look", {})["ok"]
        srv.ideas.thread.join(20)
    assert len(card(two)["open"]) == 1 and card(two)["state"] == ""


def test_an_answer_of_his_is_a_decision_and_the_line_says_so(two, fake) -> None:  # noqa: F811
    write(two)
    fake.planning = lists(TIMER)
    srv = make_server(two, fake)
    looked(srv)
    (o,) = card(two)["open"]
    with client(srv) as c, tab(c) as (ws, _):
        assert not action(ws, "idea_answer", {"id": o["id"], "text": "  "}, aid="b0")["ok"]
        assert action(ws, "idea_answer", {"id": o["id"], "text": "Thirty, whatever the day."}, aid="b1")["ok"]
    d = card(two)
    (b,) = d["beside"]
    assert d["open"] == [] and b["line"] == TIMER["line"] and "How long is the list" in b["says"]
    assert "Thirty, whatever the day." in (two.alpha / f"{b['ref'].strip('[]')}.md").read_text()
    assert (two.alpha / "Your idea.md").read_text() == TEXT, "his idea was changed with it"


# The orchestrator goes by it ----------------------------------------------------------------------------------------------------------------

def test_the_orchestrator_answers_from_his_words_and_never_past_them(two) -> None:  # noqa: F811
    """★ Breaks 2 and 5 target, for an answer: his very words, only where he's sure, and a later decision counts."""
    write(two)
    idea.found(plain(two), TEXT, [(TIMER["question"], TIMER["line"])], [])
    srv, _ = several(two, {})
    m = open_question(two, "Does a late start cost anything?")
    for basis, why in (("idea:A late start costs a point.", "aren't in his idea"), ("idea:", "no answer without a basis"), ("idea:I think 20 trips is enough", "still open")):
        out = tool(srv, "answer", question=m.id, text="No", basis=basis)
        assert not out.ok and why in out.text, (basis, out.text)
    assert tool(srv, "answer", question=m.id, text="No", basis="idea: A late start costs nothing.").ok
    got = messages.get(m.id)
    assert (got.basis, got.basis_kind) == ("“A late start costs nothing.”", "idea")
    (row,) = waiting.without_you(srv.app.session)
    assert row["label"] == "From your idea"
    write_note(two.alpha, "decisions/slow.md", "decision", "# Slow\n\n## Decision\n\nA late start costs a point.\n")
    idea.found(plain(two), TEXT, [], [("A late start costs nothing.", "A late start costs a point.", "[[decisions/slow]]")])
    m = open_question(two, "And a very slow one?")
    out = tool(srv, "answer", question=m.id, text="No", basis="idea: A late start costs nothing.")
    assert not out.ok and "[[decisions/slow]]" in out.text, "the idea won over his later decision"


def test_who_gets_all_of_it_and_who_gets_quotes(two) -> None:  # noqa: F811
    s = plain(two)
    assert not [b for p in ("ui", "event", "planning") for b in prompts.blocks(s, p) if "His idea" in b], "it speaks of one he hasn't written"
    before = prompts.given_stamp(s)
    write(two)
    assert prompts.given_stamp(s) != before, "a conversation goes on with the idea it started with"
    for profile in ("ui", "event", "planning"):
        assert sum(TEXT in b for b in prompts.blocks(s, profile)) == 1, profile
    for profile in ("coder", "chat"):
        assert not any(TEXT in b for b in prompts.blocks(s, profile)), profile


# Claude goes by it --------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def srv(two, fake, child):  # noqa: F811
    write(two)
    idea.found(plain(two), TEXT, [(TIMER["question"], TIMER["line"])], [])
    idea.looking("alpha", idea.read(plain(two)).sha, ideas.decided_mark(plain(two)), idea.DONE)
    return make_server(two, fake)


def test_claude_gets_the_whole_text_and_whats_open_by_its_id(two, srv, fake, child) -> None:  # noqa: F811
    child.plays({"steps": [*reads(two), handed_in()]})
    begin(srv)
    done(srv)
    said = child.runs()[0]["stdin"]
    (p,) = idea.points("alpha", idea.WAITS)
    assert said.count(TEXT) == 1 and f"- {p.id}: {TIMER['question']}" in said
    assert said.index("Riders  should be able") < said.index(TEXT), "what he asked for now comes first"


def test_he_changes_it_while_claude_plans_and_claude_hears_it(two, srv, fake, child) -> None:  # noqa: F811
    fake.planning = lambda said: write(two, TEXT + "Newest.\n") if "Claude asks" in said and "Newest." not in idea.read(plain(two)).text else None
    child.plays({"steps": [*reads(two), call("ask_orchestrator", question="Is anything new?", about="fact"), handed_in(), call("read_note", ref="Your idea", reason="It changed"), handed_in()]})
    p = begin(srv)
    done(srv)
    *_, early, again, taken = child.answers()
    assert early["status"] != "with_mohamed" and "alpha:Your idea.md" in json.dumps(early), "it was planned from what he doesn't want any more"
    assert "Newest." in json.dumps(again) and taken["status"] == "with_mohamed", (p, taken)


def test_a_line_from_nowhere_goes_back_to_claude_and_then_its_his_choice(two, srv, fake, child) -> None:  # noqa: F811
    """★ Breaks 2 and 4 target, the whole way: Claude hands in what nobody asked for."""
    fm = plan_fm(unseen=["One file for each table"], ideas=["Reminders before a trip leaves"])
    fm["tasks"][0]["source"] = ["idea: Every trip is saved once."]
    fm["tasks"][1]["source"] = ["idea: Every trip has a picture"]
    child.plays({"steps": [*reads(two), handed_in(fm), handed_in(fm)]})
    begin(srv)
    p = done(srv)
    first, last = child.answers()[-2:]
    assert first["status"] == "invalid" and any("tasks[t2].source: those words aren't in his idea" in e for e in first["errors"]), first
    assert last["status"] == "with_mohamed", last
    d = planpage.detail(plain(two), p.made)["plain"]
    assert d["choices"][-1]["question"].startswith("You didn't ask for this: A list of saved trips") and all(c["picked"] == 0 for c in d["choices"])
    one, second = d["from"][:2]
    assert one["lines"] == [{"name": "Your idea", "quote": "Every trip is saved once.", "ref": "", "gone": ""}]
    assert [ln["name"] for ln in second["lines"]] == ["You choose it in this plan"]
    assert d["unseen"] == ["One file for each table"] and d["ideas"] == {"title": "1 idea you didn't ask for", "lines": ["Reminders before a trip leaves"]}
    assert describe.PLAIN_WORDS["pick"].count("{left}") == 1
    write(two, "Trips have pictures.\n")
    assert planpage.detail(plain(two), p.made)["plain"]["from"][0]["lines"][0]["gone"], "it still says it's from his idea"


def test_a_basis_from_his_idea_is_checked_when_claude_asks(two, srv) -> None:  # noqa: F811
    s = plain(two)
    p = begin(srv)
    done(srv)
    assert briefing.check_basis(s, p, True, "idea: A late start costs nothing.")
    for bad in ("idea: A late start costs a point.", "idea: I think 20 trips is enough"):
        with pytest.raises(briefing.Wrong):
            briefing.check_basis(s, p, True, bad)
