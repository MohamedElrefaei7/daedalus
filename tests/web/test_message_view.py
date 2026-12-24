"""Commit 19a: messages between agents, as the workspace shows them."""

from __future__ import annotations

import threading

from parallel import ByTask, writes
from test_asking import ask, reply
from test_loop import plain, proj, turn  # noqa: F401  (proj is a fixture)
from test_parallel import plan, two  # noqa: F401  (two is a fixture)
from test_several import finish, run_it, several
from web_helpers import client, tab

from daedalus.app import workspace
from daedalus.core import items, messages, planruns

EVIL = "<img src=x onerror=alert(1)>"


def lines(entry: dict) -> str:
    return "\n".join(x["text"] for x in entry["lines"])


def cards(srv) -> dict[str, dict]:
    got = workspace.agents(srv.app.session, questions=srv.ui.asking())
    return {**{a["slug"]: a for a in got["agents"]}, "count": got["count"]}


def test_a_message_is_in_both_windows_and_the_asker_waits_on_its_card(two) -> None:  # noqa: F811
    plan(two)
    seen: dict = {}
    building = threading.Event()

    def answering():  # tests' own call is running too, so backend's card is the only one that can be wrong
        seen["cards"] = cards(srv)
        seen["window"] = workspace.transcript(srv.app.session, "backend")["messages"]
        building.set()
        return reply(f"It becomes 0. {EVIL}")

    def t2_first():
        assert building.wait(10)
        return turn(*writes(b="B = 0"))[0]

    srv, _ = several(two, {"t1": [ask("tests", "What does B become?", ["src/b.py"]), *turn(*writes(a="A = 0"))],
                           "t2": [t2_first, turn()[-1]], "answer backend": [answering]})
    with client(srv) as c, tab(c) as (ws, _):
        run_it(ws)
        finish(ws)
    assert planruns.latest("alpha").status == "done"
    back, tests = seen["cards"]["backend"], seen["cards"]["tests"]
    assert back["state"] == "Waiting for Tests" and not back["working"], "waiting isn't chipping away"
    assert tests["working"] and seen["cards"]["count"].startswith("1 of 3")
    assert seen["window"][0]["open"] and "Waiting for Tests" in lines(seen["window"][0])

    (mine,), (theirs,) = (workspace.transcript(srv.app.session, a)["messages"] for a in ("backend", "tests"))
    assert mine["span"] == theirs["span"], "stored once, shown in both"
    assert (mine["label"], theirs["label"]) == ("You asked Tests", "Backend asked you")
    for w, by in ((mine, "Tests answered"), (theirs, "You answered")):
        text = lines(w)
        assert "What does B become?" in text and "About src/b.py" in text and by in text and EVIL in text
        assert not w["open"] and "It becomes 0" not in w["label"]
    raw = [e["label"] for a in ("backend", "tests") for e in workspace.transcript(srv.app.session, a)["entries"]]
    assert not [r for r in raw if r.startswith(("Asking", "Answering", "Waiting"))], "the message itself is what's shown"


def test_a_tell_and_an_open_question_read_as_sentences(two) -> None:  # noqa: F811
    s, place = plain(two), messages.Place("alpha", "backend", "r", 1)
    messages.tell(s, place, "tests", "I renamed it.")
    m = messages.ask(s, place, "orchestrator", "Which one?")
    tell, asked = workspace.transcript(s, "backend")["messages"]
    assert (tell["label"], asked["label"]) == ("You told Tests", "You asked Orchestrator")
    assert "Waiting for the orchestrator" in lines(asked)
    items.hand_over(m)
    assert "Waiting for you" in lines(workspace.transcript(s, "orchestrator")["messages"][0])
