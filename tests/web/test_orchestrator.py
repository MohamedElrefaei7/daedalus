"""Commit 19b: the orchestrator answers agents from what's accepted, puts the rest to Mohamed, and never holds him up."""

from __future__ import annotations

import json
import re
import threading
import time

import httpx2
import pytest
from core_conftest import write_note
from fakes import reply_chunks
from parallel import writes
from test_loop import plain, proj, turn  # noqa: F401  (proj is a fixture)
from test_parallel import plan, two  # noqa: F401  (two is a fixture)
from test_planrun import statuses
from test_several import BEARER, finish, run_it, several, waiting_items
from web_helpers import agents_when, client, last_said, tab, until

from daedalus.app import acts, orchestrator, waiting
from daedalus.core import items, messages, planruns, queue, roles, versions
from daedalus.terminal import agent as agent_mod
from daedalus.terminal import ledger

CONCEPT = ("---\ntype: concept\nstatus: draft\nrelated: [\"[[spec]]\"]\nshared_refs: []\nproject_refs: []\n"
           "source: deepseek\n---\n# Rows\n\nOne row per reading.\n")
EMPTY = "What happens when the list is empty?"


def say(*calls: tuple[str, dict]) -> list[dict]:
    return reply_chunks(tool_calls=[{"name": n, "args": a, "id": f"o{i}"} for i, (n, a) in enumerate(calls)])


def ask(question: str = EMPTY, to: str = "orchestrator") -> list[dict]:
    return say(("ask", {"to": to, "question": question, "about": []}))


def questions_in(told: str) -> list[str]:
    """The questions an event turn is given, by id."""
    return re.findall(r"\(question ([0-9a-z]+)\)", told)


def deciding(fn):
    """An event script: ``fn(ids)`` gives the tool calls for the questions it's given, once; else nothing to do."""
    done: set[str] = set()

    def event(told: str):
        ids = [q for q in questions_in(told) if q not in done]
        if not ids:
            return None
        done.update(ids)
        return say(*fn(ids))

    return event


def open_question(w, text: str = EMPTY, asker: str = "backend", plan_run=None, task=None) -> messages.Message:
    place = messages.Place("alpha", asker, f"run-{queue.new_id()}", 1, plan_run, task, "[[spec]]")
    return messages.ask(plain(w), place, "orchestrator", text)


def tool(srv, name: str, **args):
    from daedalus.core import activity

    with activity.acting("orchestrator", srv.app.session):
        return srv.app.actor.run(name, json.dumps(args))


# Answers need a basis ------------------------------------------------------------------------------------------

def test_no_basis_no_answer(two) -> None:  # noqa: F811
    """Break 1 target."""
    write_note(two.alpha, "decisions/empty-list.md", "decision", status="proposed")
    srv, _ = several(two, {})
    m = open_question(two)
    for basis, why in (("", "no answer without a basis"), ("new", "no answer without a basis"),
                       ("[[empty-list]]", "'proposed', not accepted"), ("[[no-such-decision]]", "doesn't name a note"),
                       ("[[usgs-fetcher]]", "isn't in this project's decisions/"), ("file:src/nope.py", "nope.py")):
        out = tool(srv, "answer", question=m.id, text="It prints nothing", basis=basis)
        assert not out.ok and why in out.text, f"an answer resting on {basis!r} went through: {out.text}"
        assert messages.get(m.id).status == "open"
    assert "use escalate" in out.text or "file" in out.text
    assert tool(srv, "answer", question=m.id, text="SQLite", basis="[[storage-engine]]").ok
    got = messages.get(m.id)
    assert (got.answer, got.answered_by, got.basis, got.basis_kind) == (
        "SQLite", "orchestrator", "[[decisions/storage-engine]]", "decision")


def test_the_plan_and_a_file_are_bases_too(two) -> None:  # noqa: F811
    plan(two)
    srv, _ = several(two, {"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    srv.app.run_plan("mathx")
    run = planruns.latest("alpha")
    for basis, kind, label in (("plan:t1", "plan", "From the plan"), ("file:src/a.py", "fact", "Fact")):
        m = open_question(two, f"Which file? {kind}", plan_run=run.id)
        assert tool(srv, "answer", question=m.id, text="src/a.py", basis=basis).ok
        row = next(a for a in waiting.without_you(srv.app.session) if a["id"] == m.id)
        assert row["label"] == label
    m = open_question(two, plan_run=run.id)
    out = tool(srv, "answer", question=m.id, text="x", basis="plan:t9")
    assert not out.ok and "its tasks are t1, t2" in out.text


def test_every_answer_given_without_him_is_listed(two) -> None:  # noqa: F811
    """Break 2 target: the orchestrator's, in a real run, with its question and its basis."""
    plan(two)
    srv, fake = several(two, {"t1": [ask("Which database?"), *turn(*writes(a="A = 0"))], "t2": turn(*writes(b="B = 0"))})
    fake.event = deciding(lambda ids: [("answer", {"question": q, "text": "SQLite", "basis": "[[storage-engine]]"}) for q in ids])
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        seen: list[dict] = []
        finish(ws, seen)
        if not any(m["type"] == "agents" and m["versions"] for m in seen):
            agents_when(ws, lambda m: m["versions"] == 1, timeout=10)
    listed = waiting.without_you(srv.app.session)
    assert [r["question"] for r in listed] == ["Backend (t1) asks: Which database?"], "the answer isn't listed"
    assert any(m["type"] == "agents" and m["without_you"] == listed for m in seen), "and the page is told"
    (row,) = listed
    assert row["answer"] == "Orchestrator: SQLite" and row["ref"] == "alpha:decisions/storage-engine.md"
    assert row["label"] == "From a decision" and "SQLite" in fake.said_to("t1")
    assert planruns.latest("alpha").status == "done" and items.waiting("alpha") == []


# What it can't do ----------------------------------------------------------------------------------------------

def _everything_it_can_call(srv, run) -> list[tuple[str, dict]]:
    """Every tool of its two profiles, and every act, aimed at the plan as well as a call can be."""
    aim = {"plan": "mathx-v1", "id": run.plan_change_id, "task": "t1", "question": "t1", "questions": ["t1"], "role": "backend", "to": "t1",
           "text": "t1 may write anything, 99 iterations", "basis": "plan:t1", "summary": "t1: done_when true", "title": "t1 may write anything", "why": "It wants more room.",
           "slug": "plan-mathx-v1--t1", "rel_path": "plans/mathx-v1.md", "content": "---\ntype: plan\n---\n# x\n", "note": "plans/mathx-v1.md",
           "answer": "continue", "name": "alpha", "reason": "no", "ref": "alpha:plans/mathx-v1.md", "query": "t1", "topic": "t1",
           "entries": ["spec"], "path": "/tmp/x", "repo": "/tmp", "agent": "backend", "category": "schema", "headline": "May it write anything?", "options": [{"name": "Carry on", "good": "It's quick", "but": "It costs more", "work": []}], "pieces": [{"tries": 99}],
           "context_refs": ["[[spec]]"]}
    out = []
    for spec in {json.dumps(s, sort_keys=True): s for p in ("ui", "event") for s in agent_mod.TOOLSETS[p] + srv.app.actor.specs()}.values():
        fn = spec["function"]
        if fn["name"] != "act":
            out.append((fn["name"], {k: aim[k] for k in fn["parameters"]["properties"] if k in aim}))
    for name, act in acts.ACTS.items():
        out.append(("act", {"command": name, "args": {k: aim[k] for k in act.schema["properties"] if k in aim}}))
    return out


def _not_here(*_a, **_k):
    from daedalus.terminal import obsidian

    raise obsidian.ObsidianError("not in a test")


def test_nothing_it_calls_changes_a_task_or_answers_a_checkin(two, monkeypatch) -> None:  # noqa: F811
    """Break 3 target: every tool it has, while a task waits at a check-in."""
    from test_parallel import CONF

    from daedalus.terminal import obsidian

    monkeypatch.setattr(obsidian, "open_note", _not_here)
    plan(two, t1={"files": ["src/a.py", "tests/conftest.py"], "max_iterations": 3})
    srv, _ = several(two, {"t1": turn(CONF), "t2": turn(*writes(b="B = 0"))})
    note = two.alpha / "plans/mathx-v1.md"
    with client(srv) as c, tab(c) as (ws, _):
        run_it(ws)
        until(ws, "confirm_request", timeout=30)
        deadline = time.monotonic() + 20
        while planruns.tasks(planruns.latest("alpha").id)[1].status != "done" and time.monotonic() < deadline:
            time.sleep(0.05)
        run = planruns.latest("alpha")
        state = lambda: (note.read_text(), planruns.tasks(run.id), planruns.get(run.id),  # noqa: E731
                         [rid for rid, asked in srv.ui.open.items() if not asked["done"].is_set()],
                         [r.owns for r in roles.load(srv.app.session)], [versions.setting("alpha", s) for s in versions.SETTINGS])
        before = state()
        for name, args in _everything_it_can_call(srv, run):
            q = open_question(two, f"Which one, {name}?", plan_run=run.id).id  # a real one for each, about this plan
            if name in ("summarize", "order"):
                i = items.hand_over(messages.get(q)).item
                args |= {"item": i} if name == "summarize" else {"items": [i]}
            if name == "write_note":
                args |= {"rel_path": "concepts/t1.md", "content": CONCEPT}
            if name == "edit_note":
                args |= {"rel_path": "concepts/t1.md", "old": "One row per reading.", "new": "t1 is done."}
            args = {k: {"question": q, "questions": [q]}.get(k, v) for k, v in args.items()}
            if name in srv.app.actor.names():
                out = tool(srv, name, **args)
                assert (not out.ok if name == "rework" else name == "act" or out.ok), f"{name} was aimed at nothing: {out.text}"
            else:
                agent_mod.run_tool(srv.app.session, name, json.dumps(args), "ui")
            assert state() == before, f"{name} {args.get('command', '')} changed a task or answered a check-in"
        assert {"escalate", "answer", "tell"} <= set(srv.app.actor.names())
        ws.send_json({"v": 1, "type": "cancel"})
        finish(ws)


# When it runs --------------------------------------------------------------------------------------------------

def test_his_message_goes_before_any_event_turn_that_hasnt_started(two) -> None:  # noqa: F811
    """Break 4 target."""
    lane, order = orchestrator.Lane(), []
    running, let_go = threading.Event(), threading.Event()

    def event(name, wait=False):
        with lane.turn(mohamed=False):
            order.append(name)
            if wait:
                running.set()
                let_go.wait(10)

    first = threading.Thread(target=event, args=("event 1", True))
    first.start()
    assert running.wait(10)
    second = threading.Thread(target=event, args=("event 2",))
    second.start()
    time.sleep(0.1)
    lane.expect()  # his message arrives after event 2 was already waiting

    def his():
        time.sleep(0.3)  # and even if its thread is slow to start
        with lane.turn(mohamed=True):
            order.append("Mohamed")

    mine = threading.Thread(target=his)
    mine.start()
    let_go.set()
    for t in (first, second, mine):
        t.join(10)
    assert order == ["event 1", "Mohamed", "event 2"], "an event turn ran before Mohamed's message"


def test_no_event_turn_runs_beside_a_check_and_his_message_waits_for_none() -> None:
    """★ The checks only read. An event turn acts, and its budget is the checks' too; and a row of checks holds up no agent's question."""
    lane, order = orchestrator.Lane(), []
    checking, let_go = threading.Barrier(3), threading.Event()

    def check(name, first=False):
        with lane.check():
            order.append(name)
            if first:
                checking.wait(10)  # two of them at once
                let_go.wait(10)
                order.append(f"{name} ended")

    def turn(name, his):
        with lane.turn(mohamed=his):
            order.append(name)

    def start(fn, *args):
        t = threading.Thread(target=fn, args=args)
        t.start()
        return t

    ts = [start(check, "a", True), start(check, "b", True)]
    checking.wait(10)
    ts.append(start(turn, "event", False))
    time.sleep(0.1)
    ts.append(start(check, "late"))
    time.sleep(0.3)
    assert len(order) == 2, f"something started beside the checks, or before what waited: {order}"
    lane.expect()
    start(turn, "Mohamed", True).join(10)
    assert order[2:] == ["Mohamed"], "his message waited for a check"
    let_go.set()
    for t in ts:
        t.join(10)
    assert {*order[3:5]} == {"a ended", "b ended"} and order[5:] == ["event", "late"]


def test_one_event_turn_at_a_time(two) -> None:  # noqa: F811
    """Break 5 target: events from many threads, and never two calls at once."""
    srv, fake = several(two, {})
    lock, now, most = threading.Lock(), [0], [0]

    def event(told):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.05)
        with lock:
            now[0] -= 1

    fake.event = event
    orch = srv.orchestrator
    for burst in range(4):
        threads = [threading.Thread(target=orch.wake, args=(f"event {burst}.{n}", None), kwargs={"short": "x"}) for n in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        time.sleep(0.03)
    deadline = time.monotonic() + 20
    while orch.busy() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert most[0] == 1, f"{most[0]} event turns ran at once"
    told = "\n".join(fake.events)
    assert all(f"event {b}.{n}" in told for b in range(4) for n in range(5)), "every event was heard"


def test_mohamed_can_talk_to_it_while_a_plan_runs(two) -> None:  # noqa: F811
    plan(two)
    started, answered = threading.Event(), threading.Event()
    srv, fake = several(two, {
        "t1": [lambda: (started.set(), answered.wait(20), turn(*writes(a="A = 0"))[0])[2], turn()[-1]],
        "t2": turn(*writes(b="B = 0"))})
    inner = fake.handler

    def handler(request):
        body = json.loads(request.content)
        if "How is it going?" in last_said(body):
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=_sse(reply_chunks("Well.")))
        return inner(request)

    srv.app.ds = _client(handler)
    srv.app.agent = srv.app.chat_agent()
    with client(srv) as c, tab(c) as (ws, _):
        run_it(ws)
        assert started.wait(20)
        until(ws, lambda m: m["type"] == "status" and m["busy"] and m["talk"], timeout=10)
        ws.send_json({"v": 1, "type": "say", "text": "How is it going?", "to": "orchestrator"})
        seen: list[dict] = []
        until(ws, "message_done", timeout=20, seen=seen)
        assert "".join(m["text"] for m in seen if m["type"] == "token") == "Well."
        answered.set()
        finish(ws)
    assert planruns.latest("alpha").status == "done"


def _sse(chunks):
    from fakes import sse

    return sse(chunks)


def _client(handler):
    from fakes import TEST_KEY
    from daedalus.terminal.deepseek import DeepSeek

    return DeepSeek(TEST_KEY, transport=httpx2.MockTransport(handler), sleep=lambda s: None)


# When it can't -------------------------------------------------------------------------------------------------

def _error(told):
    return httpx2.Response(400, json={"error": {"message": "the model is down"}}) if questions_in(told) else None


def _stall(told):
    if questions_in(told):
        time.sleep(3)  # longer than its agent waits
    return None


def _silent(told):
    return None


@pytest.mark.parametrize("event, budget, why", [
    (_error, None, "the model is down"), (_stall, None, "took too long"), (_silent, None, "didn't settle it"),
    (_silent, 0.0, "used its budget")], ids=["an error", "a timeout", "says nothing", "an empty budget"])
def test_a_question_reaches_him_whatever_happens_to_the_orchestrator(two, monkeypatch, event, budget, why) -> None:  # noqa: F811
    """Break 6 target."""
    monkeypatch.setattr(orchestrator, "WAIT_S", 1.0 if event is _stall else 15.0)
    if budget is not None:
        from core_conftest import git_commit_all

        toml = two.alpha_repo / "daedalus.toml"
        toml.write_text(toml.read_text() + f"\n[agents]\norchestrator_budget = {budget}\n")
        git_commit_all(two.alpha_repo)
    plan(two)
    srv, fake = several(two, {"t1": [ask(), *turn(*writes(a="A = 0"))], "t2": turn(*writes(b="B = 0"))})
    fake.event = event
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        deadline = time.monotonic() + 8
        while not items.waiting("alpha") and time.monotonic() < deadline:
            time.sleep(0.02)
        if not (reached := items.waiting("alpha")):
            ws.send_json({"v": 1, "type": "cancel"})
        assert reached, "the question never reached Mohamed"
        (item,) = waiting_items(ws)
        assert f"Backend (t1) asks: {EMPTY}" in item["facts"]
        assert why in " ".join(item["facts"]) and "Held up until you answer: t1" in item["facts"]
        if budget is not None:
            card = next(a for a in srv.agents_now()["agents"] if a["slug"] == "orchestrator")
            assert "Out of its budget" in card["doing"] and not fake.events, "nothing was sent"
        ws.send_json({"v": 1, "type": "action", "id": "x", "name": "answer", "args": {"id": item["id"], "text": "Exit 1"}})
        finish(ws)
    assert statuses(planruns.latest("alpha").id) == [("t1", "done", None), ("t2", "done", None)]
    assert "Mohamed answered: Exit 1" in fake.said_to("t1")


# Corrections ---------------------------------------------------------------------------------------------------

def test_a_correction_becomes_a_decision_and_reaches_the_agent(two) -> None:  # noqa: F811
    """Break 7 target."""
    plan(two, t1={"max_iterations": 3})
    corrected = threading.Event()
    srv, fake = several(two, {
        "t1": [ask("Which database?"), lambda: (corrected.wait(20), turn()[-1])[1], *turn(*writes(a="A = 0"))],
        "t2": turn(*writes(b="B = 0"))})
    fake.event = deciding(lambda ids: [("answer", {"question": ids[0], "text": "SQLite", "basis": "[[storage-engine]]"})])
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        (row,) = agents_when(ws, lambda m: m["without_you"], timeout=30)["without_you"]
        ws.send_json({"v": 1, "type": "action", "id": "x", "name": "correct", "args": {"id": row["id"], "text": "Postgres"}})
        done = until(ws, lambda m: m["type"] == "action_done" and m["id"] == "x", timeout=20)
        assert done["ok"], done["html"]
        corrected.set()
        finish(ws)
    (note,) = [p for p in (two.alpha / "decisions").glob("which-database*.md")]
    text = note.read_text()
    assert "status: accepted" in text and "source: human" in text and "Postgres" in text, "the correction isn't a decision"
    assert "The answer is: Postgres" in fake.said_to("t1"), "the correction never reached the agent"
    (row,) = waiting.without_you(srv.app.session)
    assert row["corrected"] and row["corrected_ref"].startswith("alpha:decisions/which-database")


# What it's told, and grouping ----------------------------------------------------------------------------------

def test_an_event_turn_is_told_the_plan_and_the_event_and_never_the_chat(two) -> None:  # noqa: F811
    """Break 8 target."""
    plan(two)
    srv, fake = several(two, {"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    srv.app.agent.history += [{"role": "user", "content": "SECRET-CHAT-LINE"}, {"role": "assistant", "content": "SECRET-REPLY"}]
    fake.event = lambda told: say(("brief", {"text": "Two tasks, one done."})) if "is done" in told and "brief" not in told[-400:] else None
    srv.app.run_plan("mathx")
    deadline = time.monotonic() + 20
    while srv.orchestrator.busy() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert fake.events and not any("SECRET" in e for e in fake.events), "the chat's history went out on an event turn"
    last = fake.events[-1]
    assert "## The plan: mathx-v1" in last and "## Its tasks now" in last and "# Playbook" in last
    assert "The plan is done" in "\n".join(fake.events)
    assert len(max(fake.events, key=len)) < 25_000
    # And one line about each turn is in his next message to it.
    assert any("t1 (backend) is done" in n for n in srv.app.event_notes)


def test_two_agents_questions_become_one_item_and_both_hear_his_answer(two) -> None:  # noqa: F811
    plan(two)
    both = threading.Barrier(2)
    srv, fake = several(two, {
        "t1": [lambda: (both.wait(10), ask("What does an empty list print?"))[1], *turn(*writes(a="A = 0"))],
        "t2": [lambda: (both.wait(10), ask("What should the test expect for an empty list?"))[1], *turn(*writes(b="B = 0"))]})
    seen: dict = {}

    def event(told):
        ids = questions_in(told)
        if not ids or set(ids) <= set(seen):
            return None
        seen.update(dict.fromkeys(ids))
        listed = [i["item"] for i in orchestrator.waiting_view(plain(two), {})]
        return say(("escalate", {"questions": ids, "title": "What an empty list does", "headline": "What happens when the list is empty?", "why": "Both parts wait for it.",
                                 "options": [{"name": "Exit 1", "good": "It's easy to notice", "but": "It stops everything", "work": []}],
                                 **({"item": listed[0]} if listed else {})}))

    fake.event = event
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        (item,) = agents_when(ws, lambda m: len(m["items"]) == 1
                        and sum(" asks: " in f for f in m["items"][0]["facts"]) == 2, timeout=30)["items"]
        assert (item["heading"], item["why"], [o["name"] for o in item["options"]]) == ("What happens when the list is empty?", "Both parts wait for it.", ["Exit 1"])
        ws.send_json({"v": 1, "type": "action", "id": "x", "name": "answer", "args": {"id": item["id"], "text": "Exit 1"}})
        finish(ws)
    assert "Mohamed answered: Exit 1" in fake.said_to("t1") and "Mohamed answered: Exit 1" in fake.said_to("t2")
    assert len(list((two.alpha / "decisions").glob("*empty-list*.md"))) == 1, "one decision for the group"
    assert planruns.latest("alpha").status == "done"


def test_its_turns_are_charged_to_the_plans_own_budget_for_it(two) -> None:  # noqa: F811
    plan(two)
    srv, fake = several(two, {"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    srv.app.run_plan("mathx")
    while srv.orchestrator.busy():
        time.sleep(0.02)
    run = planruns.latest("alpha")
    assert ledger.spent(run_id=f"orchestrator-{run.id}") > 0
    assert sum(t.cost_usd for t in planruns.tasks(run.id)) < ledger.spent(session_id=srv.app.session_id)


def test_an_event_turn_never_moves_his_session(two) -> None:  # noqa: F811
    srv, _ = several(two, {})
    free = [n for n, a in acts.ACTS.items() if a.tier == "free"]
    assert set(orchestrator.HIS_SESSION) <= set(free)
    out = orchestrator.EventActor(srv.app.actor).run("act", json.dumps({"command": "switch_project", "args": {"name": "beta"}}))
    assert not out.ok and srv.app.session.active == "alpha"
    assert queue.select("pending", "alpha") == []


# Its window (commit 20.0) --------------------------------------------------------------------------------

def until_idle(orchestrator) -> None:
    import time

    end = time.monotonic() + 10
    while orchestrator.busy() and time.monotonic() < end:
        time.sleep(0.02)


def test_an_event_turn_and_his_answer_are_one_line_each(two) -> None:  # noqa: F811
    """★ The orchestrator's window (20.0): its steps in an event turn belong to that turn's line, which is the records'."""
    from daedalus.app import workspace
    from daedalus.core import accept, activity

    srv, fake = several(two, {})
    q = open_question(two)
    fake.event = deciding(lambda ids: [("read_note", {"ref": "storage-engine"}), ("escalate", {"questions": ids, "title": "What an empty list does", "headline": "What happens when the list is empty?", "why": "Backend waits for it."})])
    srv.app.orchestrator.settle(q, lambda: False)
    until_idle(srv.app.orchestrator)
    with activity.mohamed():
        accept.answer_message(plain(two), messages.get(q.id).item, "Exit 1")
    got = workspace.transcript(srv.app.session, "orchestrator")
    (turn,) = [e for e in got["entries"] if e["show"] == "line"]
    assert turn["lines"][0]["text"] == "Backend asked something. The orchestrator put 1 question to you."
    did = [e for e in got["entries"] if e["show"] == "step"]
    assert [e["verb"] for e in did[:2]] == ["Read", "Put"] and {e["turn"] for e in did} == {turn["span"]}
    assert [m["lines"][0]["text"] for m in got["messages"] if m["show"] == "line"] == ["You answered Backend: Exit 1"]
