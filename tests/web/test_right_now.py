"""Commit 24.0: the orchestrator says only what's true right now.

In 23's live check it said a version "hadn't been removed" after Mohamed discarded it, and that "nothing has been built yet" while another
version was finished. It had only the conversation, and the one plan the event was about."""

from __future__ import annotations

import dataclasses

import pytest
from core_conftest import git_commit_all, write_note
from fakes import reply_chunks, usage
from test_cards import act_call, pending_plan
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_parallel import two  # noqa: F401  (a fixture)
from test_plan_actions import finished
from web_helpers import action, client, entries, idle_after_job, last_said, make_server, say, tab, until

from daedalus.app import describe, planpage, standing, waiting
from daedalus.core import apply, items, planruns, plans


@pytest.fixture
def built(two):  # noqa: F811
    """A project with a finished plan, ``one-v1``, that isn't in main."""
    for n in ("a", "b"):
        (two.alpha_repo / f"tests/test_{n}.py").unlink()
    write_note(two.alpha, "concepts/spec.md", "concept", "# Spec\n\nWhat we want.\n", related=["[[storage-engine]]"])
    git_commit_all(two.alpha_repo)
    return two, finished(two, "one", "a")


def standing_of(body: dict) -> str:
    """How the plans stood, as this call was told; it's the last thing in it, and there once."""
    told = [str(m["content"]) for m in body["messages"] if str(m["content"]).startswith(describe.STANDING_HEAD)]
    assert len(told) <= 1, "an old one stayed in the conversation"
    assert not told or body["messages"][-1]["content"] == told[0], "it isn't after the conversation"
    return told[0] if told else ""


def ask(ws, text: str) -> list[dict]:
    seen: list[dict] = []
    say(ws, text)
    idle_after_job(ws, seen)
    return seen


def said(c) -> list[tuple[str, str]]:
    return [(ln["cls"], ln["text"]) for e in entries(c) for ln in e["lines"]]


# What it's given ----------------------------------------------------------------------------------------------------------------------

def test_a_discarded_plan_is_discarded_in_the_next_reply(built, fake) -> None:
    """Break 1 target. The conversation says it's ready to merge; the records say he threw it away since."""
    two, run = built
    srv = make_server(two, fake)
    fake.responses += [reply_chunks("one-v1 is finished and can go in."), reply_chunks("It's gone.")]
    with client(srv) as c, tab(c) as (ws, _):
        ask(ws, "How is it going?")
        assert "Ready to add" in standing_of(fake.bodies()[-1])
        assert action(ws, "discard", {"plan": "one-v1", "typed": "one-v1"})["ok"]
        ask(ws, "What's going on?")
    body = fake.bodies()[-1]
    now = standing_of(body)
    assert "Discarded" in now and "Ready to add" not in now, "it was given the state from before he discarded it"
    assert "can go in" in str(body["messages"][:-1]) and last_said(body).endswith("What's going on?")
    assert not planpage.has_work(plain(two), planruns.get(run.id))


def test_an_event_turn_knows_every_version(built, fake) -> None:
    """"Nothing has been built yet" was written about version 2 while version 1 was finished."""
    two, _run = built
    pending_plan(two, "other")
    srv = make_server(two, fake)
    srv.orchestrator.wake("something happened", None, short="Something happened")
    srv.orchestrator.worker.join(20)
    (told,) = fake.events
    assert "one-v1: one plan, version 1: Ready to add" in told and "other-v1: other plan, version 1: Waiting for your approval" in told


def test_a_project_with_no_plans_is_told_nothing(two, fake) -> None:  # noqa: F811
    srv = make_server(two, fake)
    fake.responses.append(reply_chunks("Hello."))
    with client(srv) as c, tab(c) as (ws, _):
        ask(ws, "Hello?")
    assert standing_of(fake.bodies()[-1]) == ""


def test_plans_that_cant_be_read_are_unknown_never_fine(two, fake, monkeypatch) -> None:  # noqa: F811
    def broken(*_a):
        raise OSError("disk")

    monkeypatch.setattr(standing.plans, "every_version", broken)
    now = standing.read(plain(two))
    assert now.stamp is None and describe.STANDING_UNKNOWN in now.text


# A plan that moves while it writes ------------------------------------------------------------------------------------------------------

def moving(change, text: str):
    """A reply during which something happens."""
    def reply(_request):
        import httpx2
        from fakes import sse

        change()
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(reply_chunks(text)))
    return reply


def test_a_reply_a_plan_outran_is_written_again(two, fake) -> None:  # noqa: F811
    """Break 2 target. The plan is turned down while the reply is being written, so the reply isn't what he gets."""
    p = pending_plan(two, "other")
    srv = make_server(two, fake)
    fake.responses += [moving(lambda: apply.reject(p.id, "No."), "other-v1 waits for your approval."), reply_chunks("You turned other-v1 down.")]
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(ws, "How is it going?")
        shown = said(c)
    words = [t for cls, t in shown if cls == "said"]
    assert words == ["You turned other-v1 down."], "a reply from before the plan changed was shown as it was"
    assert ("result", describe.WROTE_AGAIN) in shown
    assert "Rejected" in standing_of(fake.bodies()[1]) and "waits for your approval" not in str(fake.bodies()[1]["messages"]), "the old words stayed"
    assert "".join(m["text"] for m in seen if m["type"] == "token") == "You turned other-v1 down.", "he was shown words that were out of date already"


def test_what_was_streamed_already_is_taken_back(two, fake) -> None:  # noqa: F811
    """The plan moves after the first words are on his screen."""
    p = pending_plan(two, "other")
    srv = make_server(two, fake)
    real, sent = srv.ui.send, []

    def send(msg):
        real(msg)
        if msg.TYPE == "token" and not sent:
            sent.append(msg)
            apply.reject(p.id, "No.")

    srv.ui.send = send
    fake.responses += [reply_chunks("other-v1 waits for your approval."), reply_chunks("You turned it down.")]
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(ws, "How is it going?")
        assert [t for cls, t in said(c) if cls == "said"] == ["You turned it down."]
    assert [m["taken_back"] for m in seen if m["type"] == "message_done"][0] is True, "the old words stayed on his screen"


def test_when_it_changes_again_the_records_speak(two, fake) -> None:  # noqa: F811
    a, b = pending_plan(two, "other"), pending_plan(two, "more")
    srv = make_server(two, fake)
    fake.responses += [moving(lambda: apply.reject(a.id, "No."), "other-v1 waits."), moving(lambda: apply.reject(b.id, "No."), "more-v1 waits.")]
    with client(srv) as c, tab(c) as (ws, _):
        ask(ws, "How is it going?")
        shown = said(c)
    assert len(fake.bodies()) == 2, "it was written a third time"
    assert not [t for cls, t in shown if cls == "said"]
    (records,) = [t for cls, t in shown if cls == "records"]
    assert records.startswith("The plans changed while the orchestrator was answering") and "more plan, version 1: Rejected" in records
    assert srv.app.agent.history[-1]["content"] == records, "the next reply wouldn't know what he was shown"


def test_nothing_a_stale_reply_asked_for_runs(two, fake) -> None:  # noqa: F811
    p, more = pending_plan(two, "other"), pending_plan(two, "more")  # a card for ``more`` could be put up either way
    srv = make_server(two, fake)

    def stale(_request):
        import httpx2
        from fakes import sse

        apply.reject(p.id, "No.")
        return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                               content=sse(reply_chunks(tool_calls=[act_call("approve_plan", {"id": more.id})])))

    fake.responses += [stale, reply_chunks("You turned it down.")]
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(ws, "Approve it.")
    assert not [m for m in seen if m["type"] == "card"], "a card came of a reply that was out of date"


# What the records say, beside what it says ---------------------------------------------------------------------------------------------

def test_a_message_about_a_plan_has_the_records_line_under_it(built, fake) -> None:
    two, _run = built
    srv = make_server(two, fake)
    fake.responses += [reply_chunks("Nothing has been built yet."), reply_chunks("Ask me anything.")]
    with client(srv) as c, tab(c) as (ws, _):
        ask(ws, "How is it going?")
        ask(ws, "Thanks.")
        shown = said(c)
    assert [t for cls, t in shown if cls == "records"] == [
        "From the records: one plan, version 1: Ready to add. 1 of 1 part done. Every part is done and all the tests passed."]


@pytest.mark.parametrize("message, found", [
    ("trip-map-v1 is done.", ["trip-map-v1"]), ("Version 1 was removed.", ["trip-map-v1"]), ("The Trip map is running.", ["trip-map-v2"]),
    ("Versions 1 and 2 are gone.", ["trip-map-v1", "trip-map-v2"]), ("v1 is there.", ["trip-map-v1"]), ("The plan is finished.", ["trip-map-v2"]),
    ("It rained.", []), ("Old thing is merged.", ["old-thing-v1"]), ("trip-map-v11 isn't a plan I know.", ["trip-map-v2"])])
def test_which_plans_a_message_speaks_of(message: str, found: list[str]) -> None:
    ps = tuple(standing.Plan(s, n, t, st, "", str(i)) for i, (s, n, t, st) in enumerate(
        [("old-thing", 1, "Old thing", "merged"), ("trip-map", 1, "Trip map", "discarded"), ("trip-map", 2, "Trip map", "progress")]))
    assert [p.ref for p in standing.spoken_of(ps, message)] == found


# A reply that's cut off ------------------------------------------------------------------------------------------------------------------

def cut(content: str = "Half of it") -> list[dict]:
    return reply_chunks(content, use=usage(completion=8000), cut=True)


def test_a_reply_cut_off_once_is_asked_for_again_with_four_times_the_room(two, fake) -> None:  # noqa: F811
    srv = make_server(two, fake)
    fake.responses += [cut(), reply_chunks("All of it.")]
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(ws, "Tell me everything.")
        assert [t for cls, t in said(c) if cls == "said"] == ["All of it."]
    assert [b["max_tokens"] for b in fake.bodies()] == [8000, 32000]
    assert [m["taken_back"] for m in seen if m["type"] == "message_done"][0] is True
    assert waiting.listed(plain(two)) == []


def test_cut_off_twice_waits_for_him_with_what_he_asked(two, fake) -> None:  # noqa: F811
    srv = make_server(two, fake)
    fake.responses += [cut(), cut("Two thirds"), reply_chunks("All of it.")]
    with client(srv) as c, tab(c) as (ws, _):
        ask(ws, "Tell me everything.")
        assert not [t for cls, t in said(c) if cls == "said"], "half a reply was shown as the answer"
        waits = waiting.listed(plain(two))
        assert [(i["kind"], i["heading"], i["facts"]) for i in waits] == [("unanswered", describe.UNANSWERED_HEADING, ["Tell me everything."])], "what he asked is lost"
        (item,) = waits
        again, leave = item["buttons"]
        assert "Half of it" not in str(srv.app.agent.history) and "Two thirds" not in str(srv.app.agent.history)
        assert action(ws, again["name"], again["args"])["ok"]
        assert [t for cls, t in said(c) if cls == "said"] == ["All of it."]
    assert last_said(fake.bodies()[-1]) == "Tell me everything." and waiting.listed(plain(two)) == []


def test_leaving_it_asks_nothing(two, fake) -> None:  # noqa: F811
    srv = make_server(two, fake)
    fake.responses += [cut(), cut()]
    with client(srv) as c, tab(c) as (ws, _):
        ask(ws, "Tell me everything.")
        (item,) = waiting.listed(plain(two))
        leave = item["buttons"][1]
        assert action(ws, leave["name"], leave["args"])["ok"]
    assert len(fake.bodies()) == 2 and waiting.listed(plain(two)) == [] and items.get(item["id"]).status == "done"


def test_a_failed_plans_card_says_how_its_other_versions_stand(built) -> None:
    two, first = built
    fm = plans._fm_of((plain(two).active_vault / "plans/one-v1.md").read_text())
    p = plans.revise(plain(two), "claude", "one-v1", {k: fm[k] for k in ("title", "summary", "spec", "decisions", "tasks")}, "Again.", 1.0).proposal
    plans.approve_plan(plain(two), p.id, daily_cap=1.0)
    old, new = standing.read(plain(two)).plans
    assert [(old.ref, old.status), (new.ref, new.status)] == [("one-v1", "ready"), ("one-v2", "needs_you")]
    assert [k["text"] for k in waiting._versions_now(plain(two), dataclasses.replace(first, version=2))] == [old.line], "it could say nothing has been built"


def test_its_summary_of_the_plan_has_the_records_line_too(built) -> None:
    two, run = built
    items.set_brief(run.id, "Nothing is done yet.")
    assert waiting.brief(plain(two)) == "Nothing is done yet.\n\nFrom the records: " + standing.read(plain(two)).plans[0].line
