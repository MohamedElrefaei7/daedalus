"""A reply that reached the limit on one reply is never taken for an answer, and it's always said.

In 23's live check a tests agent spent its whole limit thinking in four tries out of four. Each was recorded as "no changes",
so nobody was told why, and every try began the same way.
"""

from __future__ import annotations

import pytest
from fakes import reply_chunks, usage
from test_agent import Recorder, agent  # noqa: F401  (agent is a fixture)
from test_loop import UI, Runner, proj, turn  # noqa: F401  (proj is a fixture)
from test_planrun import RED, runner_for
from test_red_tasks import BOTH, FAILS, WRITES as MADE, red_plan

from daedalus.app import describe, waiting
from daedalus.core import activity, items, planruns
from daedalus.terminal import agent as agent_mod, ledger, loop, planrun, pricing
from daedalus.terminal.agent import Agent
from daedalus.terminal.config import Config

THINKS = "I should think about every case first. " * 5


def cut(**kw) -> list[dict]:
    return reply_chunks(reasoning=THINKS, use=usage(completion=8000, reasoning=8000), cut=True, **kw)


# One turn ---------------------------------------------------------------------------------------------------------------------

def test_a_cut_off_reply_goes_on_with_more_room(agent, fake) -> None:  # noqa: F811
    fake.responses += [cut(), reply_chunks("Here it is.")]
    got = agent.turn("What's there?")
    assert (got.answer, got.cut_off) == ("Here it is.", False), "a reply that was cut off was taken for the answer"
    first, second = fake.bodies()
    assert (first["max_tokens"], second["max_tokens"]) == (8000, 32000)
    assert second["messages"][-1]["content"] == agent_mod.CUT_OFF
    assert THINKS not in str(second["messages"]), "what it had been thinking would be paid for again"


def test_nothing_in_a_cut_off_reply_runs(agent, fake) -> None:  # noqa: F811
    events = Recorder()
    fake.responses += [cut(tool_calls=[{"name": "read_note", "args": {"ref": "red-test-first"}}, {"name": "search", "args": {"query": "x"}}]),
                       reply_chunks("Done.")]
    agent.turn("Go.", events)
    assert events.tools == [], "a call from a reply that wasn't whole ran"


def test_cut_off_twice_ends_the_turn_and_says_so(agent, fake) -> None:  # noqa: F811
    events = Recorder()
    fake.responses += [cut(), cut(), reply_chunks("A third one.")]
    got = agent.turn("Go.", events)
    assert len(fake.bodies()) == 2, "it went on after a second one"
    assert got.cut_off and got.answer == "" and events.stops == [describe.CUT_OFF_TWICE]


class Watched(Recorder):
    def __init__(self) -> None:
        super().__init__()
        self.gone: list[str] = []

    def taken_back(self, why) -> None:
        self.gone.append(why)


def test_half_an_answer_goes_and_the_whole_one_comes(agent, fake) -> None:  # noqa: F811
    events = Watched()
    fake.responses += [cut(content="The first half"), reply_chunks("All of it.")]
    got = agent.turn("Tell me all of it.", events)
    assert (got.answer, got.cut_off, events.gone) == ("All of it.", False, [describe.CUT_OFF])
    assert "The first half" not in str(agent.history)


def test_half_an_answer_twice_is_no_answer(agent, fake) -> None:  # noqa: F811
    """Break 5 target of commit 24.0: nothing of it is used, kept in the conversation, or in the feed as what it said."""
    fake.responses += [cut(content="The first half"), cut(content="The first two thirds")]
    got = agent.turn("Tell me all of it.")
    assert (got.answer, got.cut_off) == ("", True), "a reply that was cut off twice was used as if it were whole"
    assert "The first" not in str(agent.history)
    said = [ln for a in activity.transcript(agent.session.active, "orchestrator")["actions"] for ln in a[2]]
    assert not [body for role, body in said if role == "agent"], "half a reply was saved as what it said"


def test_more_room_stays_under_the_daily_cap(gworld, fake) -> None:
    """★ Break 6 target of commit 24.0. What's left of the day covers a usual reply and not one with four times the room: it isn't sent."""
    cfg = Config(daily_cap=0.018)
    fake.responses += [cut(), reply_chunks("Never sent.")]
    a = Agent(gworld.session, fake.client(), cfg, "s1")
    with pytest.raises(ledger.CapExceeded) as e:
        a.turn("Go.")
    assert e.value.cap == "daily" and [b["max_tokens"] for b in fake.bodies()] == [8000], "a call that could cost more than the day has left was sent"
    assert a.history == []


@pytest.mark.parametrize("peak", [False, True], ids=["off-peak", "peak"])
def test_a_tasks_own_budget_only_takes_the_extra_room_away(gworld, fake, monkeypatch, peak) -> None:
    """What's left of a task's budget covers a usual reply but not a long one, at worst: it's sent with the usual limit, not refused.
    ★ The price is fixed here: peak hours double it, so with the real clock this failed from 06:00 to 10:00 UTC."""
    monkeypatch.setattr(pricing, "is_peak", lambda _: peak)
    budget = 0.036 if peak else 0.018
    fake.responses += [cut(), reply_chunks("Short.")]
    a = Agent(gworld.session, fake.client(), Config(), "s1", run_id="r1", run_cap=budget)
    assert a.turn("Go.").answer == "Short."
    assert [b["max_tokens"] for b in fake.bodies()] == [8000, 8000]
    assert ledger.spent(run_id="r1") <= budget


def test_a_one_off_call_gets_more_room_too(agent, fake) -> None:  # noqa: F811
    fake.responses += [cut(), reply_chunks("Add the calculator")]
    assert agent.one_shot("Write a commit message.", "the diff") == "Add the calculator"
    assert [b["max_tokens"] for b in fake.bodies()] == [8000, 32000]


def test_a_one_off_call_cut_off_twice_says_nothing(agent, fake) -> None:  # noqa: F811
    fake.responses += [cut(content="Add the"), cut(content="Add the calc")]
    assert agent.one_shot("Write a commit message.", "the diff") == "", "half a commit message would be saved"


# The loop ---------------------------------------------------------------------------------------------------------------------

def test_a_try_that_was_cut_off_says_so_everywhere(proj, fake) -> None:  # noqa: F811
    """★ The verdict, its log, the plan's page, what Claude reads, and what the next try is told."""
    red_plan(proj, max_iterations=2)
    fake.responses += [cut(), cut(), cut(), cut()]
    run = runner_for(proj, fake, UI(), Runner(RED, RED, RED)).run("mathx")
    t1 = planruns.task(run.id, "t1")
    tries = loop.load_state(t1.run_id)["iterations"]
    assert [i["cut_off"] for i in tries] == [True, True]
    assert all(i["verdict"].startswith(describe.CUT_OFF_TRY) for i in tries), "it reads as if the agent had chosen to do nothing"
    assert "its replies were cut off in all 2 tries" in t1.text, "the reason he's given isn't the real one"
    (item,) = [i for i in waiting.listed(proj.session) if i["kind"] == items.FAILED]
    assert item["checks"][0] == {"ok": False, "text": "Its replies were cut off in all 2 tries, at the limit on one reply, so it may not be the plan that was wrong"}
    assert describe.CUT_OFF_TRY in t1.text and describe.CUT_OFF_TRY in str(planrun.read_runs(proj.session, "mathx"))
    assert "Its reply was cut off" in describe.try_sentence(tries[0])
    note = next((proj.session.active_vault / "logs").glob("*t1-01.md")).read_text()
    assert describe.CUT_OFF_TRY in note
    said = [b["messages"][1]["content"] for b in fake.bodies()]
    assert describe.CUT_OFF_BEFORE not in said[0] and describe.CUT_OFF_BEFORE in said[2], "the next try begins as the last one did"


def test_a_try_that_recovers_isnt_called_cut_off(proj, fake) -> None:  # noqa: F811
    red_plan(proj, max_iterations=2)
    fake.responses += [cut(), *turn(MADE), *turn(("write_code", {"rel_path": "src/x.py", "content": "X = 1\n"}))]
    run = runner_for(proj, fake, UI(), Runner(RED, RED, BOTH, BOTH, cf=lambda tmp: FAILS)).run("mathx")
    t1 = planruns.task(run.id, "t1")
    (only,) = loop.load_state(t1.run_id)["iterations"]
    assert t1.status == "done" and only["cut_off"] is False and "cut off" not in only["verdict"]
