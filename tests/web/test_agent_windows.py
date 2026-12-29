"""Commit 25d: an agent's window starts with what it does now and the last five things it did, in plain words, and the orchestrator talks to
him in the words his decisions use."""

from __future__ import annotations

import pytest
from fakes import reply_chunks
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_plain_text import running
from test_parallel import two  # noqa: F401  (a fixture)
from test_right_now import ask, said
from test_several import BEARER
from web_helpers import client, make_server, tab

from daedalus.app import describe, workspace
from daedalus.core import activity, plain as words


def act(session, agent: str, name: str, kind: str | None = None, target: str | None = None, back: str = "", outcome: str = "ok") -> None:
    with activity.acting(agent, session), activity.action(session, name, kind, target) as span:
        if back:
            span.say("tool", back)
        span.outcome = outcome


def test_the_last_five_things_are_whole_and_newest_first(two) -> None:  # noqa: F811
    s = plain(two)
    assert workspace.lately(s, "backend") == []
    for f in ("src/a.py", "src/b.py", "src/b.py"):
        act(s, "backend", "read_code", "file", f)
    act(s, "backend", "search_code", None, None)
    act(s, "backend", "say")
    act(s, "backend", "edit_code", "file", "src/a.py")
    act(s, "backend", "run", "command", "pytest -q tests/test_a.py", "• Ran `pytest -q tests/test_a.py`: exit 1\nboom")
    act(s, "backend", "edit_code", "file", "src/a.py", outcome="refused")
    act(s, "backend", "run", "command", "pytest -q tests/test_a.py", "✓ Ran `pytest -q tests/test_a.py`: it passed")
    act(s, "tests", "read_note", "note", "alpha:concepts/x.md")
    assert workspace.lately(s, "backend") == ["Ran the checks. They passed", "Changed a file, and it didn't go through", "Ran the checks. Something isn't right yet",
                                              "Changed a file", "Looked something up"]
    assert workspace.lately(s, "tests") == ["Read a note"]


def test_what_it_does_now_is_one_plain_sentence_with_the_part(two) -> None:  # noqa: F811
    with running(two):
        with activity.acting("backend", plain(two)), activity.action(plain(two), "edit_code", "file", "src/c.py"):
            (now,) = [a for a in workspace.agents(plain(two))["agents"] if a["slug"] == "backend"]
    assert now["now"] == "Changing the code, for “A list of saved trips on the first screen”."
    assert now["doing"] == "Changing the code" and now["state"] == "A list of saved trips on the first screen, try 2 of 2"


def test_every_step_is_still_there_whole(two, fake) -> None:  # noqa: F811
    s = plain(two)
    act(s, "backend", "run", "command", "pytest -q tests/test_a.py", "• Ran `pytest -q tests/test_a.py`: exit 1\nboom")
    with client(make_server(two, fake)) as c, tab(c):
        got = c.get("/api/transcript?agent=backend", headers=BEARER).json()
        his = c.get("/api/transcript?agent=orchestrator", headers=BEARER).json()
    assert got["every"] == "Every step" and got["lately"] == ["Ran the checks. Something isn't right yet"]
    (e,) = got["entries"]
    assert (e["rest"], e["doing"], [ln["text"] for ln in e["lines"]]) == ("pytest -q tests/test_a.py", "running pytest -q tests/test_a.py", ["Exit 1", "boom"])
    assert his["lately"] == [], "its window is the conversation"


def test_a_closed_line_in_the_orchestrators_conversation_is_plain(two) -> None:  # noqa: F811
    act(plain(two), "orchestrator", "lint")
    act(plain(two), "orchestrator", "read_code", "file", "src/a.py")
    assert [e["doing"] for e in workspace.transcript(plain(two), "orchestrator")["entries"]] == ["looking for small problems", "reading the code"]


# What it says to him -------------------------------------------------------------------------------------------------------------------

def test_a_technical_word_is_said_again_and_then_changed(two, fake) -> None:  # noqa: F811
    fake.responses += [reply_chunks("I'll merge the branch into main."), reply_chunks("I'll add it to your project."),
                       reply_chunks("It has a conflict."), reply_chunks("The branch has a conflict, in src/merge.py.")]
    with client(make_server(two, fake)) as c, tab(c) as (ws, _):
        ask(ws, "What happens next?")
        assert ("said", "I'll add it to your project.") in said(c) and "merge the branch" not in str(said(c)), "he read the technical one"
        sent = str(fake.bodies()[-1]["messages"][-2:])
        assert "words he doesn't use: merge, branch, main" in sent
        assert "merge the branch" not in str(fake.bodies()[-1]["messages"][1:]), "it's still in the conversation"
        ask(ws, "And the other one?")
        assert ("said", "The version has a clash, in src/merge.py.") in said(c), "the second time the words are changed here"
    assert len(fake.bodies()) == 4, "it's asked again once, never more"


@pytest.mark.parametrize("his", ["Did you merge it?", "Give me the technical version.", "What does git say?"])
def test_he_gets_the_technical_version_when_he_asks(two, fake, his) -> None:  # noqa: F811
    fake.responses += [reply_chunks("The branch is merged into main.")]
    with client(make_server(two, fake)) as c, tab(c) as (ws, _):
        ask(ws, his)
        assert ("said", "The branch is merged into main.") in said(c)
    assert len(fake.bodies()) == 1


def test_words_that_only_look_technical_are_left_alone() -> None:
    fine = "The main reason is that push notifications come late. See src/merge/diff.py and Branch Finder."
    assert words.spoken(fine, ["Branch Finder"]) == [] and words.swapped(fine, ["Branch Finder"]) == fine
    assert words.spoken(fine) == ["Branch"]
    assert words.swapped("Merged the Branch Finder branch into main, with 2 commits.", ["Branch Finder"]) == "Added the Branch Finder version into your project, with 2 saves."
    assert describe.SAYS_SIMPLER and not words.spoken(describe.SAYS_SIMPLER)


@pytest.mark.parametrize("asked", ["What happens when a rider saves the same trip twice in TripStore.add()?", "Is an empty list 0 in src/empty.py?", "Do I merge the branch when total() fails?"])
def test_what_it_asked_is_on_its_card_without_names_from_the_code(asked) -> None:
    """An agent asks in its own words, and its card is on the page he reads first."""
    now = workspace._asked(asked)
    assert now and not words.not_for_a_page(now) and "()" not in now and ".py" not in now, now
    assert workspace._asked("What does an empty list give?") == "What does an empty list give?" and workspace._asked("") == ""
