"""Commit 23f: planning starts from the page, and is watched there. ★ ``claude`` here is ``fake_claude``; no test starts the real one."""

from __future__ import annotations

import contextlib

import pytest
from fake_claude import call
from test_cards import act_call, ask
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_parallel import two  # noqa: F401  (a fixture)
from test_planning_with_claude import WORDS, begin, child, done, handed_in, his_words, reads, srv, started, tells  # noqa: F401  (child, srv: fixtures)
from web_helpers import TOKEN, action, agents_when, client, make_server, recv, tab, until

from daedalus.app import describe, planpage, workspace
from daedalus.core import activity, planning, plans, queue
from daedalus.core.apply import reject

BEARER = {"authorization": f"Bearer {TOKEN}"}


def talk_of(c) -> dict | None:
    r = c.get("/api/plan_cards", headers=BEARER)
    assert r.status_code == 200, r.text
    return r.json()["talk"]


def claude_in(w) -> dict | None:
    return next((a for a in workspace.agents(plain(w))["agents"] if a["slug"] == "claude"), None)


def conversations() -> int:
    with queue.connect() as con:
        return con.execute("SELECT COUNT(*) FROM plannings").fetchone()[0]


# Starting ---------------------------------------------------------------------------------------------------

def test_pressing_plan_it_twice_starts_one_conversation(two, srv, child) -> None:  # noqa: F811
    """Break 1 target."""
    child.plays({"steps": [{"child": True}, {"wait": "never"}]}, {"steps": [{"child": True}, {"wait": "never"}]})
    with client(srv) as c, tab(c) as (ws, _):
        assert talk_of(c) is None
        first, second = (action(ws, "plan", {"text": WORDS}, aid=f"p{n}") for n in range(2))
        started(child)
        assert conversations() == 1 and len(child.runs()) == 1, "two conversations were started"
        assert first["ok"] and not second["ok"] and "One at a time" in second["html"]
        action(ws, "planning_stop", {})
        done(srv)


def test_asking_the_orchestrator_does_the_same_with_his_exact_words(two, srv, fake, child) -> None:  # noqa: F811
    child.plays({"steps": [*reads(two), handed_in()]})
    with client(srv) as c, tab(c) as (ws, _):
        ask(fake, ws, "Riders  want to save trips.", then="Shall I plan that with Claude?")
        ask(fake, ws, "Yes,  plan it\nnow.", act_call("plan_it", {"messages": 2, "words": "Build a trip database"}), then="It has started.")
        assert conversations() == 0, "an argument it made up is refused, not passed over"
        ask(fake, ws, "Go on.", act_call("plan_it", {"messages": 3}), then="It has started.")
        p = done(srv)
        assert p.words == "Riders  want to save trips.\n\nYes,  plan it\nnow.\n\nGo on." and p.typed
        assert p.words in child.runs()[0]["stdin"], "Claude was given something else"
        ask(fake, ws, "Thanks.", act_call("plan_it", {"messages": 5}), then="Once more.")
        with queue.connect() as con:
            said = [r[0] for r in con.execute("SELECT words FROM plannings ORDER BY created_at, id")]
        assert said == [p.words, "Thanks."], "what was planned already went out again"
        done(srv)


def test_only_what_he_said_can_start_it(two, srv, fake) -> None:  # noqa: F811
    """★ A turn the orchestrator takes by itself, on an event, has no request of his in it."""
    srv.app.agent.event = True
    with pytest.raises(ValueError, match="nothing new he asked for"):
        srv.app.his_words(1)
    with pytest.raises(ValueError, match="1 to 5"):
        srv.app.his_words(6)
    from daedalus.app import orchestrator
    assert "plan_it" in orchestrator.HIS_SESSION, "an event turn could start Claude"


# Watching ---------------------------------------------------------------------------------------------------

def test_a_reload_keeps_the_conversation(two, srv, fake, child) -> None:  # noqa: F811
    """Break 2 target: everything on the panel comes from the records."""
    child.plays({"steps": [call("ask_orchestrator", question="Do saved trips belong to a rider, or to a device?", about="fact"), *reads(two), {"child": True}, {"wait": "on"},
                           handed_in()]})
    with client(srv) as c:
        with tab(c) as (ws, _):
            action(ws, "plan", {"text": WORDS})
            started(child)
            before = talk_of(c)
        with tab(c) as (ws, _):
            after = talk_of(c)
            assert after is not None and after["state"] == "planning", "a reload lost it"
            assert after == before and after["words"] == WORDS, "a reload lost it"
            assert (after["title"], after["state"]) == ("Planning", "planning")
            asked = next(s for s in after["steps"] if s["line"].startswith("Asked:"))
            assert (asked["who"], asked["line"]) == ("Claude", "Asked: “Do saved trips belong to a rider, or to a device?”")
            assert [b["label"] for b in after["buttons"]] == ["Stop planning"]
            child.go("on")
            done(srv)
            ready = talk_of(c)
            assert (ready["title"], ready["plan"], ready["buttons"], ready["now"]) == ("Ready for you: Saved trips", "saved-trips-v1", [], "")
            cards = c.get("/api/plan_cards", headers=BEARER).json()["cards"]
            assert cards[0]["ref"] == "saved-trips-v1", "it isn't at the front"
            reject(plans.resolve(plain(two), "saved-trips-v1")[1].id, "no")
            assert talk_of(c) is None, "he has dealt with it"


def test_each_step_reaches_the_page_and_the_top_bar_says_it_goes_on(two, fake, child) -> None:  # noqa: F811
    child.plays({"steps": [{"child": True}, {"wait": "on"}, call("ask_orchestrator", question="Which database?", about="fact"), {"wait": "never"}]})
    srv = make_server(two, fake, watch_interval=0.05)  # noqa: F811
    srv.workspace = True
    with client(srv) as c, tab(c) as (ws, _):
        action(ws, "plan", {"text": WORDS})
        started(child)
        assert agents_when(ws, lambda m: m["planning"])["planning"] == describe.PLANNING_BADGE
        while ws_quiet(ws) is not None:  # all it said so far
            pass
        n = len(talk_of(c)["steps"])
        child.go("on")
        told = []
        with contextlib.suppress(Exception):  # nothing comes: said below
            while len(told) < 2:  # one for its question, one for what came back
                told.append(until(ws, "runs_changed", timeout=5))
        assert told and len(talk_of(c)["steps"]) > n, "the page wasn't told of a new step"
        action(ws, "planning_stop", {})
        agents_when(ws, lambda m: not m["planning"])
        done(srv)


def ws_quiet(ws) -> dict | None:
    """The next message, or None once there's nothing for a moment."""
    try:
        return recv(ws, timeout=0.4)
    except Exception:  # noqa: BLE001 - nothing came
        return None


@pytest.mark.parametrize("end", ["ready", "stopped", "failed"])
def test_claude_is_on_the_graph_while_it_plans_and_never_after(two, srv, child, end) -> None:  # noqa: F811
    """Break 3 target."""
    last = [handed_in()] if end == "ready" else []
    child.plays({"steps": [*reads(two), {"child": True}, {"wait": "on"}, *last]})
    assert claude_in(two) is None
    begin(srv)
    started(child)
    now = claude_in(two)
    assert now and now["working"] and "Working with the orchestrator." in now["about"], now
    assert set(now["from"]["files"]) >= {c["args"]["path"] for c in reads(two)}, "what it has lights up"
    assert "claude" in workspace.graph(plain(two))["agents"]
    srv.planner.stop() if end == "stopped" else child.go("on")
    p = done(srv)
    assert (p.status == "done") is (end == "ready"), p
    assert claude_in(two) is None, f"it's still there after it was {end}"
    assert "claude" not in workspace.graph(plain(two))["agents"]


def test_its_window_shows_what_it_asked_and_the_line_runs_to_the_orchestrator(two, srv, fake, child) -> None:  # noqa: F811
    child.plays({"steps": [call("ask_orchestrator", question="Which database?", about="fact"), {"child": True}, {"wait": "on"}]})
    talking = []
    fake.planning = lambda said: talking.append(activity.open_spans("alpha"))  # and it answers nothing of its own
    begin(srv)
    started(child)
    assert any((e["agent"], e["kind"], e["target"]) == ("claude", "ask", "orchestrator") for spans in talking for e in spans), "no line while they talked"
    entries = workspace.transcript(plain(two), "claude")["entries"]
    (e,) = [e for e in entries if e["kind"] == "ask"]
    assert [ln["text"] for ln in e["lines"]] == ["Which database?", f"The orchestrator: {describe.DOESNT_KNOW}"], e
    child.go("on")
    done(srv)


# What it was given -------------------------------------------------------------------------------------------

def test_the_plan_lists_exactly_what_claude_was_given(two, srv, fake, child) -> None:  # noqa: F811
    """Break 5 target: each file, with its reason, and none besides."""
    fake.planning = lambda said: tells("brief_claude", files=[{"path": "src/a.py", "reason": "Where trips would be kept."}], notes=[
        {"note": "storage-engine", "reason": "It says how things are kept."}], unclear=[]) if "Prepare what Claude needs" in said else None
    child.plays({"steps": [*[r for r in reads(two) if r["args"]["path"] != "src/a.py"], handed_in()]})
    begin(srv)
    p = done(srv)
    assert p.made, child.answers()
    r = planpage.detail(plain(two), p.made)["reads"]
    given, read = r["parts"]
    held = planning.held(p.id)
    assert sorted(given["lines"]) == sorted(["src/a.py: Where trips would be kept.", "alpha:decisions/storage-engine.md: It says how things are kept."])
    assert sorted(given["lines"]) == sorted(describe.read_sentence(h.target, h.reason) for h in held if h.given)
    assert sorted(read["lines"]) == sorted(describe.read_sentence(h.target, h.reason) for h in held if not h.given) and read["lines"]
    assert (given["heading"], r["missing"]) == ("The orchestrator gave it 2 files, and why:", "If something was missing, say so in Ask for changes.")
