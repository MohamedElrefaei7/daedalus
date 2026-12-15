"""The chat in the browser (commit 14a): the same agent, caps, and meter as the REPL, over the WebSocket."""

from __future__ import annotations

import io
import json
import time
from decimal import Decimal

import httpx2
from fakes import WED_OFF, chunk, reply_chunks, sse, usage
from rich.console import Console
from web_helpers import (ORIGIN, Clock, any_of, client, command, idle_after_job, make_server, recv, say, tab,
                         text_of, until)

from daedalus.core import context
from daedalus.core.session import Session
from daedalus.core.state import load_session
from daedalus.terminal import ledger
from daedalus.terminal.config import Config
from daedalus.terminal.meter import render, session_snapshot
from daedalus.terminal.pricing import Usage
from daedalus.terminal.repl import Repl


def test_a_reply_streams_its_tokens_then_settles_as_server_rendered_html(gworld, fake) -> None:
    fake.responses.append(reply_chunks("Hello **there**.", reasoning="Short answer.",
                                       use=usage(prompt_hit=0, prompt_miss=900, completion=40, reasoning=6)))
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, hello):
        assert hello["role"] == "live" and hello["project"] == "alpha"
        say(ws, "hi")
        msgs = idle_after_job(ws)
    tokens = any_of(msgs, "token")
    assert "".join(t["text"] for t in tokens if t["kind"] == "content") == "Hello **there**."
    assert "".join(t["text"] for t in tokens if t["kind"] == "reasoning") == "Short answer."
    (done,) = any_of(msgs, "message_done")
    assert done["html"] == "<p>Hello <strong>there</strong>.</p>\n"
    usages = any_of(msgs, "usage")
    assert usages[0]["estimated"] and not usages[-1]["estimated"] and usages[-1]["output_tokens"] == 40


def repl_meter_line(gworld, fake, reply) -> str:
    """The REPL's meter line for one call, as it prints it."""
    fake.responses.append(reply)
    buf = io.StringIO()
    state = gworld.root / "state.json"
    state.write_text(json.dumps({"active": "alpha", "pulled": ["beta"]}))
    r = Repl(load_session(gworld.registry_path, state), Config(), fake.client(),
             Console(file=buf, width=300, force_terminal=False, color_system=None),
             registry_path=gworld.registry_path, state_path=state)
    r.ask("hi")
    return next(line for line in buf.getvalue().splitlines() if "this call" in line)


def test_one_meter_for_both_front_ends(gworld, fake) -> None:
    """Break 8 target. The browser shows the REPL's own meter: each call's line is exactly the REPL's, and the header
    is the ledger plus the live call's Reading (meter.session_meter), never a count of its own."""
    use = usage(prompt_hit=9100, prompt_miss=3380, completion=312, reasoning=180)
    reply = reply_chunks("The meter is shared.", reasoning="Count nothing twice." * 20, use=use, pieces=6)
    repl_line = repl_meter_line(gworld, fake, reply)
    fake.responses.append(reply_chunks("The meter is shared.", reasoning="Count nothing twice." * 20, use=use,
                                       pieces=6))
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, hello):
        assert hello["meter"]["input_tokens"] == 0 and hello["meter"]["output_tokens"] == 0
        say(ws, "hi")
        msgs = idle_after_job(ws)
    usages, meters = any_of(msgs, "usage"), any_of(msgs, "meter")
    strip = lambda line: line.split(" this call")[0]  # noqa: E731  (today's total differs: two sessions spent)
    assert strip(usages[-1]["line"]) == strip(repl_line) == "↑ 12,480 (9,100 cached)   ↓ 312 (reasoning 180)   $0.0" \
        + repl_line.split("↓ 312 (reasoning 180)   $0.0")[1].split(" this call")[0]
    streaming = [m for m in meters if m["approx"]]
    assert len(streaming) >= 3, "the output counts up while it streams"
    paired = [(u, m) for u, m in zip(usages, meters) if u["estimated"]]
    for u, m in paired:
        assert m["approx"] and m["output_tokens"] == u["output_tokens"] and m["input_tokens"] == 0
        assert m["text"].startswith(f"↑ 0   ↓ ≈{u['output_tokens']:,}   ")
    final = meters[-1]
    snap = session_snapshot(Config(), srv.app.session_id)
    assert not final["approx"] and "≈" not in final["text"]
    assert (final["input_tokens"], final["output_tokens"]) == (snap.input_tokens, snap.output_tokens) == (12480, 312)
    assert final["session_usd"] == snap.session_usd == ledger.totals(session_id=srv.app.session_id).cost_usd


def test_the_cap_is_checked_before_sending_on_the_web_path_too(gworld, fake) -> None:
    """Break 9 target: test_cap_message_in_repl and test_session_cap_blocks_before_any_request, through the socket."""
    fake.responses.append(reply_chunks("never sent"))
    srv = make_server(gworld, fake, cfg=Config(session_cap_usd=0.0001))
    with client(srv) as c, tab(c) as (ws, _):
        say(ws, "hello")
        msgs = idle_after_job(ws)
    assert fake.requests == [] and ledger.rows() == []
    assert "session cap" in text_of(msgs) and "Not sent" in text_of(msgs)
    other = ledger.reserve(session_id="other-terminal", model="deepseek-flash", when=ledger.utc_now(), peak=False,
                           input_tokens=0, max_tokens=0, worst_case=Decimal("2.999"), session_cap=10, daily_cap=10)
    ledger.settle(other, Usage(), Decimal("2.999"), estimated=False)
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        say(ws, "hello")
        msgs = idle_after_job(ws)
    assert fake.requests == [] and "daily cap" in text_of(msgs)


class Gated(httpx2.SyncByteStream):
    """A stream that sends its first chunks, then waits until the server has the cancel before sending the rest."""

    def __init__(self, first: list[dict], rest: list[dict], ready) -> None:
        self.first, self.rest, self.ready = sse(first, done=False), sse(rest), ready

    def __iter__(self):
        yield self.first
        deadline = time.monotonic() + 10
        while not self.ready() and time.monotonic() < deadline:
            time.sleep(0.01)
        yield self.rest


def test_a_cancelled_reply_is_still_metered(gworld, fake) -> None:
    """Break 11 target: stop mid-stream; what streamed is recorded as an estimate and counts toward the caps."""
    srv = make_server(gworld, fake)
    first = [chunk({"role": "assistant", "content": ""}), chunk({"reasoning_content": "Thinking about it. " * 30}),
             chunk({"content": "The first half of a long answer, "})]
    rest = [chunk({"content": "and the half nobody waited for."}), chunk({"content": ""}, "stop", usage())]
    fake.responses.append(lambda request: httpx2.Response(200, headers={"content-type": "text/event-stream"},
                                                          stream=Gated(first, rest, srv.ui.cancelled.is_set)))
    fake.responses.append(reply_chunks("Back again."))
    with client(srv) as c, tab(c) as (ws, _):
        say(ws, "a long one, please")
        seen: list[dict] = []
        until(ws, lambda m: m["type"] == "token" and m["kind"] == "content", seen=seen)
        ws.send_json({"v": 1, "type": "cancel"})
        msgs = idle_after_job(ws, seen)
        say(ws, "again")
        again = idle_after_job(ws)
    assert not any_of(msgs, "message_done"), "the cut reply never settles"
    assert "interrupted (cancelled); recorded as an estimate" in text_of(msgs)
    rows = ledger.rows(session_id=srv.app.session_id)
    assert len(rows) == 2, f"the cancelled call's ledger row is missing: {len(rows)} row(s) for 2 calls"
    row, second = rows
    assert row["estimated"] == 1 and row["cost_usd"] > 0 and row["completion"] > 0
    assert any_of(again, "message_done"), "the next message works: the cancel was for that reply only"
    final = any_of(again, "meter")[-1]
    assert abs(final["session_usd"] - (row["cost_usd"] + second["cost_usd"])) < 1e-12


def test_input_waits_while_a_reply_runs(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    fake.responses.append(lambda request: httpx2.Response(
        200, headers={"content-type": "text/event-stream"},
        stream=Gated([chunk({"role": "assistant", "content": ""}), chunk({"content": "x"})],
                     [chunk({"content": ""}, "stop", usage())], lambda: srv.ui.cancelled.is_set())))
    with client(srv) as c, tab(c) as (ws, _):
        say(ws, "first")
        until(ws, "token")
        say(ws, "second")
        command(ws, "/plans")
        errors = [until(ws, "error")["message"], until(ws, "error")["message"]]
        ws.send_json({"v": 1, "type": "cancel"})
        idle_after_job(ws)
    assert all(e.startswith("Busy: wait for the current reply or command") for e in errors)
    assert len(fake.bodies()) == 1


def repl_output(gworld, fake, line: str) -> str:
    buf = io.StringIO()
    state = gworld.root / "state.json"
    r = Repl(load_session(gworld.registry_path, state), Config(), fake.client(),
             Console(file=buf, width=400, force_terminal=False, color_system=None),
             registry_path=gworld.registry_path, state_path=state)
    r.command(line)
    return "\n".join(x.rstrip() for x in buf.getvalue().splitlines())


def web_output(ws, line: str) -> str:
    command(ws, line)
    return "\n".join(x.rstrip() for x in text_of(idle_after_job(ws)).rstrip("\n").splitlines())


def test_commands_show_the_same_content_as_in_the_repl(gworld, fake) -> None:
    from core_conftest import git_commit_all, write_raw

    write_raw(gworld.alpha_repo, "src/app/main.py", "def main():\n    return 1\n")
    git_commit_all(gworld.alpha_repo)
    context.add(Session(gworld.registry, "alpha", ("beta",)), ["src/app/main.py", "usgs-fetcher"])
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        for line in ("/plans", "/context", "/context list", "/pending", "/vaults", "/help", "/runs", "/nope"):
            web = web_output(ws, line)
            assert web == repl_output(gworld, fake, line), line
            assert web.strip(), line


def test_the_sidebar_switch_is_vault_through_the_command_layer(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, hello):
        assert [(x["name"], x["active"], x["pulled"]) for x in hello["projects"]] == [
            ("alpha", True, False), ("beta", False, True), ("gamma", False, False)]
        assert hello["shared"] == "shared"
        command(ws, "/vault gamma")
        msgs = idle_after_job(ws)
    assert "Switched to gamma. Fresh conversation" in text_of(msgs)
    assert [m["project"] for m in any_of(msgs, "hello")] == ["gamma"]
    assert json.loads((gworld.root / "state.json").read_text())["active"] == "gamma"
    assert srv.app.session.active == "gamma" and srv.app.agent.history == []


def test_upload_works_from_the_input_box_with_a_path(gworld, fake) -> None:
    doc = gworld.root / "field notes.md"
    doc.write_text("# Field notes\n\nThe quake catalogue is fetched hourly from the USGS feed, every hour.\n")
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        out = web_output(ws, f"/upload {doc}")
    assert out.startswith("→ added alpha:sources/field-notes.md") and "sent to DeepSeek" in out
    assert (gworld.alpha / "sources" / "field-notes.md").exists()


def test_a_confirmation_is_a_modal_with_its_choices(gworld, fake) -> None:
    from core_conftest import git_commit_all, write_raw

    write_raw(gworld.alpha_repo, "src/app/main.py", "def main():\n    return 1\n")
    git_commit_all(gworld.alpha_repo)
    reader = context.Reader()
    s = Session(gworld.registry, "alpha", ("beta",))
    reader.record(s, "code", "src/app/main.py", "read_code", False, "the spec links it", 26)
    reader.record(s, "note", "alpha:decisions/storage-engine.md", "read_note", False, "precedent", 20)
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        command(ws, "/context adopt")
        asks, msgs = [], []
        for answer in ("y", "n"):
            req = until(ws, "confirm_request", seen=msgs)
            asks.append((req["prompt"], req["choices"]))
            ws.send_json({"v": 1, "type": "confirm_response", "id": req["id"], "answer": answer})
            assert until(ws, "confirm_done", seen=msgs)["id"] == req["id"]
        idle_after_job(ws, msgs)
    assert asks == [("add src/app/main.py to alpha's context set? [y/n] ", ["y", "n"]),
                    ("add alpha:decisions/storage-engine.md to alpha's context set? [y/n] ", ["y", "n"])]
    assert "added code  src/app/main.py" in text_of(msgs)
    assert [e.path for e in context.active("alpha").entries] == ["src/app/main.py"]


def test_a_second_tab_is_read_only_until_it_takes_over(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (first, hello):
        assert hello["role"] == "live"
        with tab(c) as (second, hello2):
            assert hello2["role"] == "readonly"
            say(second, "hi")
            assert until(second, "error")["message"].startswith("This tab is read-only")
        with tab(c, take_over=True) as (third, hello3):
            assert hello3["role"] == "live" and srv.live is not None
            ended = until(first, "notice")
            assert ended["level"] == "ended" and "Another tab took over" in text_of([ended])
            import pytest
            from starlette.websockets import WebSocketDisconnect

            with pytest.raises(WebSocketDisconnect) as e:
                recv(first, timeout=3)
            assert e.value.code == 4409
            command(third, "/pending")
            assert "no pending proposals" in text_of(idle_after_job(third))
    assert fake.requests == []


def test_a_tab_without_the_session_can_change_nothing(gworld, fake) -> None:
    """14b A1, break 8 target: a second tab that hasn't taken over sends say, command, confirm_response (even the
    right answer to the live tab's open question) and a panel action; each gets an error, and nothing reaches
    DeepSeek or the queue."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
    from test_plans import BODY, good, plan_world

    from daedalus.core import plans, queue

    plan_world(gworld)
    v1 = plans.submit(gworld.session, "claude", "mathx", good(), BODY, session_cap_usd=1.0).proposal
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (live, _):
        command(live, f"/approve {v1.id}")
        asked = until(live, "confirm_request")
        with tab(c) as (second, hello):
            assert hello["role"] == "readonly"
            say(second, "hello")
            command(second, "/pending")
            second.send_json({"v": 1, "type": "confirm_response", "id": asked["id"], "answer": "y"})
            second.send_json({"v": 1, "type": "action", "id": "a1", "name": "context_clear", "args": {}})
            errors = [until(second, "error")["message"] for _ in range(4)]
        assert all(e.startswith("This tab is read-only") for e in errors), errors
        assert queue.get(v1.id).status == "pending", "the read-only tab's y answered nothing"
        live.send_json({"v": 1, "type": "cancel"})
        out = idle_after_job(live)
    assert f"not approved; {v1.id} stays pending" in text_of(out)
    assert queue.get(v1.id).status == "pending" and fake.requests == []


def test_the_server_exits_when_idle(gworld, fake) -> None:
    """Break 10 target, on an injected clock: 30 minutes with no tab (and nothing running) and it exits."""
    clock = Clock()
    srv = make_server(gworld, fake, clock=clock)
    clock.now += 29 * 60
    assert srv.check_idle() is False
    clock.now += 60
    assert srv.check_idle() is True and srv.exit_reason == "idle"
    clock, = [Clock()]
    srv = make_server(gworld, fake, clock=clock, idle_minutes=1)
    with client(srv) as c:
        with tab(c):
            clock.now += 3600
            assert srv.check_idle() is False, "a connected tab is never idle"
        clock.now += 59
        assert srv.check_idle() is False, "the minute starts when the last tab leaves"
        clock.now += 1
        assert srv.check_idle() is True and srv.exit_reason == "idle"


def test_a_run_waiting_on_a_prompt_nobody_can_see_is_idle_and_shutdown_declines_it(gworld, fake) -> None:
    from core_conftest import git_commit_all, write_raw

    write_raw(gworld.alpha_repo, "src/app/main.py", "def main():\n    return 1\n")
    git_commit_all(gworld.alpha_repo)
    context.Reader().record(Session(gworld.registry, "alpha", ("beta",)), "code", "src/app/main.py", "read_code",
                            False, "why", 26)
    clock = Clock()
    srv = make_server(gworld, fake, clock=clock)
    with client(srv) as c:
        with tab(c) as (ws, _):
            command(ws, "/context adopt")
            until(ws, "confirm_request")
        clock.now += 30 * 60
        assert srv.busy and srv.ui.waiting() and srv.check_idle() is True
        srv.shutdown_work()
        assert not srv.worker.is_alive() and context.active("alpha").entries == ()


def test_end_and_quit_stop_the_server(gworld, fake) -> None:
    for line in ("/end", "/quit"):
        srv = make_server(gworld, fake)
        with client(srv) as c, tab(c) as (ws, _):
            command(ws, line)
            msgs = idle_after_job(ws)
            ended = until(ws, lambda m: m["type"] == "notice" and m["level"] == "ended")
        assert "The server is stopping" in text_of([ended]) and srv.exit_reason == "ended"
        assert line == "/quit" or "Nothing happened in this session" in text_of(msgs)


def test_the_user_stylesheet_is_served_after_the_built_in_one(gworld, fake) -> None:
    css = gworld.root / "ui.css"
    srv = make_server(gworld, fake, user_css=css)
    with client(srv) as c:
        page = c.get("/").text
        assert page.index('href="/static/style.css"') < page.index('href="/user.css"')
        assert c.get("/user.css").text == ""
        css.write_text(":root { --accent: #c2410c; }\n")
        r = c.get("/user.css")
        assert r.text == ":root { --accent: #c2410c; }\n" and r.headers["content-type"].startswith("text/css")
    import re

    builtin = (srv_static := __import__("daedalus.web.server", fromlist=["STATIC"]).STATIC / "style.css").read_text()
    rules = re.sub(r":root\s*\{[^}]*\}", "", builtin)
    literal = re.findall(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\b\d+px\b|font-family:(?!\s*var\()", rules)
    assert not literal, f"every colour, font and spacing value in {srv_static.name} is a variable: {literal}"
    assert "prefers-color-scheme: dark" in builtin and "--mono" in builtin


__all__ = ["ORIGIN", "WED_OFF", "render"]


def test_stop_ends_a_sandboxed_command_at_once(gworld, fake, tmp_path) -> None:
    """Commit 16: Stop (cancel) during a job's sandboxed command kills the command's process group at once, not at
    the next model call. The job runs exec.spawn, as every sandboxed check does."""
    import sys

    from daedalus.app import frontend
    from daedalus.sandbox import exec as sandbox_exec

    srv = make_server(gworld, fake)
    started = tmp_path / "started"
    outcome: list[BaseException] = []

    def job() -> None:
        try:
            sandbox_exec.spawn([sys.executable, "-c", f"open({str(started)!r}, 'w').write('x'); "
                                "import time; time.sleep(60)"], cwd=tmp_path, env={"PATH": "/usr/bin:/bin"},
                               timeout_s=60, limits=None)
        except BaseException as e:
            outcome.append(e)
            raise

    t0 = time.monotonic()
    assert srv.run_job(job)
    while not started.exists():
        assert time.monotonic() - t0 < 10, "the command never started"
        time.sleep(0.02)
    srv.ui.cancel()
    srv.worker.join(10)
    assert not srv.worker.is_alive() and time.monotonic() - t0 < 8
    assert [type(e) for e in outcome] == [frontend.Cancelled]
    assert not srv.busy
