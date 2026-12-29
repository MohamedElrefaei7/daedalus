"""Helpers for the browser tests: a Server on a fake DeepSeek, a TestClient on its exact origin, and a timed
receive (the TestClient's own has no timeout, so a missing event fails the test instead of hanging it)."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from typing import Any, Callable

import anyio
from starlette.testclient import TestClient

from daedalus.app.state import App
from daedalus.app import describe
from daedalus.core.state import load_session
from daedalus.terminal.config import Config
from daedalus.web import protocol as p
from daedalus.web.server import Server, create_app

PORT = 48765
HOST = f"127.0.0.1:{PORT}"
ORIGIN = f"http://{HOST}"
TOKEN = "t" * 43
MADE: list[Server] = []  # every server this test made: conftest closes each one, so none of its threads outlives the test
SENT: list[dict] = []  # every message any test received from the server, for the protocol test


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_server(w, fake, *, cfg: Config | None = None, clock: Callable[[], float] | None = None,
                idle_minutes: int = 30, user_css=None, auth_timeout: float = 2.0, registry=None,
                **kw) -> Server:
    state_file = w.root / "state.json"
    if not state_file.exists():
        state_file.write_text(json.dumps({"active": "alpha", "pulled": ["beta"]}))
    session = load_session(w.registry_path, state_file)
    srv = Server(lambda ui: App(session, cfg or Config(), fake.client(), ui, registry_path=w.registry_path,
                                 state_path=state_file),
                  token=TOKEN, port=PORT, idle_minutes=idle_minutes, clock=clock or time.monotonic,
                  user_css=user_css or (w.root / "no-ui.css"), auth_timeout=auth_timeout, registry=registry,
                  **{"upload_root": w.root / "uploads", **kw})
    MADE.append(srv)
    return srv


@contextmanager
def client(server: Server):
    with TestClient(create_app(server), base_url=ORIGIN) as c:
        yield c


def recv(ws, timeout: float = 10.0) -> dict:
    async def get():
        with anyio.fail_after(timeout):
            return await ws._send_rx.receive()

    message = ws.portal.call(get)
    ws._raise_on_close(message)
    msg = json.loads(message["text"])
    p.validate(msg, p.SERVER)  # ★ every event the server sends validates
    SENT.append(msg)
    if msg["type"] == "agents":
        ws.__dict__["_agents"] = msg
    if msg["type"] == "status" and msg["busy"]:
        ws.__dict__["_job_started"] = True  # a job is running: idle_after_job needn't wait for it to start
    return msg


def until(ws, kind: str | Callable[[dict], bool], timeout: float = 10.0, seen: list | None = None) -> dict:
    """Receive until a message of ``kind`` (or one the predicate accepts); everything before it goes in seen."""
    pred = (lambda m: m["type"] == kind) if isinstance(kind, str) else kind
    while True:
        m = recv(ws, timeout)
        if seen is not None:
            seen.append(m)
        if pred(m):
            return m


def agents_when(ws, pred: Callable[[dict], bool], timeout: float = 30.0, seen: list | None = None) -> dict:
    """The page's cards and list, once ``pred`` holds. ★ The server says a job is done and that the list changed in either order, so
    what came before the last message this test read counts too: waiting for a second one waits for ever."""
    if (last := ws.__dict__.get("_agents")) is not None and pred(last):
        return last
    return until(ws, lambda m: m["type"] == "agents" and pred(m), timeout, seen)


@contextmanager
def tab(c: TestClient, take_over: bool = False, token: str = TOKEN):
    """An authenticated tab: yields (ws, hello)."""
    with c.websocket_connect(f"ws://{HOST}/ws", headers={"origin": ORIGIN}) as ws:
        ws.send_json({"v": 1, "type": "auth", "token": token, "take_over": take_over})
        hello = until(ws, "hello")
        yield ws, hello


def idle_after_job(ws, seen: list | None = None, timeout: float = 20.0) -> list[dict]:
    """Everything up to the job's status busy=false."""
    out = [] if seen is None else seen
    if not ws.__dict__.get("_job_started"):
        until(ws, lambda m: m["type"] == "status" and m["busy"] is True, timeout, out)
    until(ws, lambda m: m["type"] == "status" and m["busy"] is False, timeout, out)
    ws.__dict__["_job_started"] = False
    return out


def text_of(msgs: list[dict]) -> str:
    """The visible text of notices, as the page shows it (tags stripped, entities decoded)."""
    import html
    import re

    out = []
    for m in msgs:
        if m["type"] == "notice":
            body = re.sub(r"</(div|tr|p|caption|li|h\d)>", "\n", m["html"])
            out.append(html.unescape(re.sub(r"<[^>]+>", "", body)))
        elif m["type"] == "error":
            out.append(m["message"])
    return "".join(out)


def say(ws, text: str) -> None:
    ws.send_json({"v": 1, "type": "say", "text": text})


def command(ws, line: str) -> None:
    ws.send_json({"v": 1, "type": "command", "line": line})


def action(ws, name: str, args: dict, aid: str = "a1", seen: list | None = None) -> dict:
    """A panel action; returns its action_done (sent after the job ends, or at once when it's refused)."""
    ws.send_json({"v": 1, "type": "action", "id": aid, "name": name, "args": args})
    return until(ws, lambda m: m["type"] == "action_done" and m["id"] == aid, seen=seen)


def spy_registry() -> tuple[dict, list[tuple[str, str]]]:
    """The one registry, each command wrapped to record (name, rest) before it runs."""
    from daedalus.app import commands

    calls: list[tuple[str, str]] = []
    reg = {}
    for name, cmd in commands.REGISTRY.items():
        def run(app, a, _orig=cmd.run):
            calls.append((a.name, a.rest))
            return _orig(app, a)
        reg[name] = commands.Command(name, run)
    return reg, calls


def auth_headers(**extra) -> dict:
    return {"authorization": f"Bearer {TOKEN}", "origin": ORIGIN, **extra}


def last_said(body: dict) -> str:
    """The last message of a request that isn't the plans' standing, which comes after the conversation (commit 24.0)."""
    return [str(m["content"]) for m in body["messages"] if not str(m["content"]).startswith(describe.STANDING_HEAD)][-1]


def entries(c, agent: str = "orchestrator") -> list[dict]:
    """What an agent's window shows: its actions, oldest first, from the server's records."""
    r = c.get("/api/transcript", params={"agent": agent}, headers={"authorization": f"Bearer {TOKEN}"})
    return r.json()["entries"]


def any_of(msgs: list[dict], kind: str) -> list[dict]:
    return [m for m in msgs if m["type"] == kind]


__all__ = ["Any"]


def on_versions(session) -> dict:
    """The one finished thing that's his to say on the Versions page (commit 25a), with its records whole, as its plan's page has them."""
    from daedalus.app import versioncontrol, waiting
    from daedalus.core import planruns
    from daedalus.terminal import fixes

    (n,) = versioncontrol.needs(session)
    kind, _, ref = n["key"].partition(":")
    return {**n, "facts": waiting.finished_facts(session, planruns.get(ref)) if kind == "plan" else fixes.facts(session, fixes.of_item(ref))}


def add_it(srv, ws, n: dict) -> str:
    """His press on its first button, and what version control said came of it."""
    from daedalus.core import versions

    b, project = n["buttons"][0], srv.app.session.active
    was = [s.id for s in versions.said(project)]
    ws.send_json({"v": 1, "type": "versions_press", "do": b["do"], "args": b["args"]})
    for _ in range(3_000):
        new = [s for s in versions.said(project) if s.id not in was and s.who == versions.IT]
        if new and not srv.version_control.busy:
            return new[0].text
        time.sleep(0.02)
    raise AssertionError("version control said nothing")

