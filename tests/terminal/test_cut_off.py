"""A reply that reached the limit on one reply is never taken for an answer, and it's always said.

In 23's live check a tests agent spent its whole limit thinking in four tries out of four. Each was recorded as "no changes",
so nobody was told why, and every try began the same way.
"""

from __future__ import annotations

from fakes import reply_chunks, usage
from test_agent import Recorder, agent  # noqa: F401  (agent is a fixture)
from test_loop import UI, Runner, proj, turn  # noqa: F401  (proj is a fixture)
from test_planrun import RED, runner_for
from test_red_tasks import BOTH, FAILS, WRITES as MADE, red_plan

from daedalus.app import describe
from daedalus.core import planruns
from daedalus.terminal import agent as agent_mod, ledger, loop, planrun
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


def test_an_answer_he_is_reading_is_kept_and_said_to_be_cut(agent, fake) -> None:  # noqa: F811
    events = Recorder()
    fake.responses += [cut(content="The first half"), reply_chunks("All of it, again.")]
    got = agent.turn("Tell me all of it.", events)
    assert (got.answer, got.cut_off, events.stops) == ("The first half", True, [describe.ANSWER_CUT_OFF])
    assert agent.history[-1]["content"] == "The first half"


def test_more_room_is_never_a_reason_to_stop(gworld, fake) -> None:
    """★ What's left covers a usual reply but not a long one, at worst: it's sent with the usual limit, not refused."""
    fake.responses += [cut(), reply_chunks("Short.")]
    a = Agent(gworld.session, fake.client(), Config(), "s1", run_id="r1", run_cap=0.018)
    try:
        said = a.turn("Go.").answer
    except ledger.CapExceeded:
        said = "refused"
    assert said == "Short.", "asking for more room stopped it"
    assert [b["max_tokens"] for b in fake.bodies()] == [8000, 8000]
    assert ledger.spent(run_id="r1") <= 0.018


def test_a_one_off_call_gets_more_room_too(agent, fake) -> None:  # noqa: F811
    fake.responses += [cut(), reply_chunks("Add the calculator")]
    assert agent.one_shot("Write a commit message.", "the diff") == "Add the calculator"
    assert [b["max_tokens"] for b in fake.bodies()] == [8000, 32000]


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
