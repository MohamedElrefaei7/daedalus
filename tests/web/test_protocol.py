"""The browser protocol (commit 14a, C4): version 1, every event a dataclass, every message validated."""

from __future__ import annotations

import pytest
from fakes import reply_chunks, usage
from starlette.websockets import WebSocketDisconnect
from web_helpers import HOST, ORIGIN, TOKEN, client, command, idle_after_job, make_server, recv, say, tab, until

from daedalus.core import context
from daedalus.core.session import Session
from daedalus.web import protocol as p


def test_every_event_the_server_sends_validates(gworld, fake) -> None:
    import sys
    import time
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
    from test_plans import BODY, good, plan_world

    from daedalus.app import frontend
    from daedalus.core import planruns, plans

    """Every message a test receives is validated (web_helpers.recv); this session makes every kind of event."""
    from core_conftest import git_commit_all, write_raw

    write_raw(gworld.alpha_repo, "src/app/main.py", "def main():\n    return 1\n")
    git_commit_all(gworld.alpha_repo)
    context.Reader().record(Session(gworld.registry, "alpha", ("beta",)), "code", "src/app/main.py", "read_code",
                            False, "why", 26)
    fake.responses += [reply_chunks(reasoning="Look first.", tool_calls=[{"name": "search", "args": {"query": "x"}}],
                                    use=usage(prompt_miss=500, completion=20, reasoning=4)),
                       reply_chunks("Found **nothing**.", use=usage(prompt_hit=400, prompt_miss=200, completion=9))]
    srv = make_server(gworld, fake, watch_interval=3600)  # the watcher's first look only; jobs check after
    seen: list[dict] = []
    with client(srv) as c, tab(c) as (ws, hello):
        seen.append(hello)
        c.get("/api/graph", headers={"authorization": f"Bearer {TOKEN}"})  # a workspace page: 17b's agents
        until(ws, "agents", seen=seen)
        time.sleep(0.3)  # the watcher's first look is done
        # What daedalus-mcp would do meanwhile: a read and a plan (14b's reads_changed and plans_changed).
        context.Reader().record(Session(gworld.registry, "alpha", ("beta",)), "code", "src/app/main.py",
                                "read_code", False, "again", 26)
        plan_world(gworld)
        plan = plans.submit(gworld.session, "claude", "mathx", good(), BODY, session_cap_usd=1.0).proposal
        planruns.create(plan_change_id=plan.id, project="alpha", slug="mathx", version=1,  # 14c's runs_changed
                        branch="agent/plan-mathx-v1", worktree_path=str(gworld.root / "wt"), wt_slug="plan-mathx-v1",
                        task_rows=[("t1", "task t1")])
        srv.ui.emit(frontend.Progress("iteration_start", {"run_id": "r", "n": 1, "of": 2}))  # 14c's run_progress
        ws.send_json({"v": 1, "type": "action", "id": "a1", "name": "context_add", "args": {"paths": ["tests/test_mathx.py"]}})
        seen.append(until(ws, "action_done", seen=seen))  # and context_changed, after the job
        say(ws, "search for x")
        idle_after_job(ws, seen)
        # 16a's card and card_done: DeepSeek asks to reject the plan; Mohamed cancels the card.
        fake.responses.append(reply_chunks(tool_calls=[{"name": "act", "args": {
            "command": "reject_plan", "args": {"id": plan.id, "reason": "too big"}}}]))
        say(ws, "reject that plan")
        card = until(ws, "card", seen=seen)
        idle_after_job(ws, seen)
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "cancel"})
        seen.append(until(ws, "card_done", seen=seen))
        # 16e's drafts_waiting: four drafts in one reply, three cards and one card counting the fourth.
        fake.responses.append(reply_chunks(tool_calls=[
            {"name": "propose_note", "id": f"d{i}", "args": {"rel_path": f"inbox/idea-{i}.md",
                                                            "content": "# Idea\n\nKeep it tiny.\n", "summary": "idea"}}
            for i in range(4)]))
        say(ws, "draft four ideas")
        idle_after_job(ws, seen)
        # 16b's picker_progress and picker_done: one request that looks and proposes nothing.
        fake.responses += [reply_chunks(tool_calls=[{"name": "where_is", "args": {"query": "main"}}]),
                           reply_chunks("Nothing to change.")]
        ws.send_json({"v": 1, "type": "picker_ask", "id": "k1", "text": "what about main?"})
        seen.append(until(ws, "picker_done", seen=seen))
        idle_after_job(ws, seen)
        command(ws, "/context adopt")
        req = until(ws, "confirm_request", seen=seen)
        ws.send_json({"v": 1, "type": "confirm_response", "id": req["id"], "answer": "n"})
        idle_after_job(ws, seen)
        say(ws, "")  # empty: ignored
        ws.send_json({"v": 1, "type": "command", "line": "plans"})
        seen.append(until(ws, "error"))
    assert {m["type"] for m in seen} == set(p.SERVER), set(p.SERVER) - {m["type"] for m in seen}
    for m in seen:
        assert p.validate(m, p.SERVER) is p.SERVER[m["type"]]


def test_a_malformed_server_event_is_never_sent() -> None:
    with pytest.raises(p.ProtocolError, match="usage: output_tokens has the wrong type"):
        p.Usage(True, 1, None, "12", 0, 0.0, "line").to_json()  # type: ignore[arg-type]
    with pytest.raises(p.ProtocolError, match="status: busy has the wrong type"):
        p.Status(1).to_json()  # type: ignore[arg-type]
    assert p.Token("content", "x").to_json() == {"v": 1, "type": "token", "kind": "content", "text": "x"}


def test_another_protocol_version_is_refused(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    with client(srv) as c:
        with c.websocket_connect(f"ws://{HOST}/ws", headers={"origin": ORIGIN}) as ws:
            ws.send_json({"v": 2, "type": "auth", "token": TOKEN})
            with pytest.raises(WebSocketDisconnect) as e:
                recv(ws, timeout=3)
            assert e.value.code == 4401
        with tab(c) as (ws, _):
            ws.send_json({"v": 2, "type": "say", "text": "hi"})
            assert "protocol version 2 isn't supported" in until(ws, "error")["message"]
            with pytest.raises(WebSocketDisconnect) as e:
                recv(ws, timeout=3)
            assert e.value.code == 4400
    assert fake.requests == []


def test_client_messages_are_checked_field_by_field(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        for bad, why in (({"type": "shout", "text": "x"}, "unknown message type 'shout'"),
                         ({"type": "say"}, "say: missing text"),
                         ({"type": "say", "text": "x", "as": "claude"}, "say: unknown field(s) as"),
                         ({"type": "say", "text": 3}, "say: text has the wrong type"),
                         ({"type": "confirm_response", "id": "x", "answer": "y"}, "isn't open any more")):
            ws.send_json({"v": 1, **bad})
            assert why in until(ws, "error")["message"]
        ws.send_text("not json")
        assert until(ws, "error")["message"] == "not JSON"
        command(ws, "/pending")
        assert "no pending proposals" in until(ws, "notice")["html"]
    assert fake.requests == []
