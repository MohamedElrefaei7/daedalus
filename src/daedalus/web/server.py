"""`daedalus ui [project]`: the browser front end (commit 14a). A local FastAPI server, one WebSocket, a static page.

★ Security (every web page Mohamed visits can send requests to localhost, and this server approves plans, writes
the vault, and spends money):

* It binds 127.0.0.1 only, on a free port, from a socket made here (``loopback_socket``).
* A token per launch: 32 bytes from ``secrets``. The URL carries it once, in the fragment (``/#t=…``, never sent to
  the server); the page moves it to sessionStorage and clears the URL. Every API request needs
  ``Authorization: Bearer <token>``; every WebSocket must send it in its first message within 2 seconds, or it's
  closed. Compared with ``hmac.compare_digest``. (The page and its static files carry no state and need no token:
  a browser can't put a header on a navigation or a ``<script src>``.)
* The Host header must be exactly ``127.0.0.1:<port>`` or ``localhost:<port>`` (DNS rebinding), else 403.
* A state-changing request, and the WebSocket upgrade, must carry ``Origin`` exactly equal to the server's own
  origin (``http://`` + that Host), else 403.
* Every response has the CSP below, ``nosniff``, ``no-referrer``, ``DENY`` framing, and ``no-store``. No CORS
  headers, ever.
* Model output is rendered to HTML here (``render``), never by the page.

* Uploads (``POST /api/upload``, commit 14b) are streamed to a private temp folder with a running byte count and
  refused with 413 the moment the limit is passed, never after buffering. The client's filename is only ever a
  basename; it then goes through ``/add``, the same command the input box runs.

★ The panels (commit 14b) change nothing themselves: each button or checkbox is an ``action`` message that becomes a
slash command dispatched through the one registry (``ACTIONS`` below); the panels' GET endpoints only read. A watcher
checks the queue database every 2 seconds, so a change daedalus-mcp or the REPL makes reaches the page.

One live session per server: a second tab is read-only until it takes over, which closes the first tab's socket.
With no tab connected for ``ui_idle_minutes`` (30), and nothing running, the server exits. One server per user:
a second ``daedalus ui`` finds the first through ``ui.lock`` in the state directory and opens its URL.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import contextvars
import dataclasses
import fcntl
import hmac
import json
import logging
import os
import re
import secrets as _stdlib_secrets
import shlex
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import webbrowser
from collections import deque
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, unquote

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from python_multipart.multipart import MultipartParser, parse_options_header

from daedalus import places, secrets
from daedalus.app import acts, commands, describe, errors, frontend, newagent, newproject, panels, planpage, ready, refs, startup, strip, versioncontrol, versiontree, versioning, waiting, workspace
from daedalus.app.ideas import Ideas, mark as idea_mark
from daedalus.app.orchestrator import Orchestrator
from daedalus.app.planner import Planner
from daedalus.app.state import App
from daedalus.app.versioncontrol import VersionControl
from daedalus.core import activity, beginning, firsttime, idea, items, messages, planning, planruns, playbook, plans, queue, roles, versions, worktree
from daedalus.core.ingest import MAX_INPUT_BYTES
from daedalus.core.registry import SHARED_NAME, RegistryError
from daedalus.core.state import StateError, load_session, set_active
from daedalus.sandbox import runner as sandbox_runner
from daedalus.sandbox.exec import stopping
from daedalus.terminal import checkup, closing, fixes, ledger, obsidian, planrun, uptodate
from daedalus.terminal import versions as version_acts
from daedalus.terminal.agent import Events, ToolOutcome
from daedalus.terminal.config import Config, ConfigError, load_config
from daedalus.terminal.deepseek import DeepSeek, Reply
from daedalus.terminal.meter import DayMeter, Reading, bar, day_meter, render_day, snapshot

from . import cards
from . import protocol as p
from .house import House, with_pulled
from . import render as html_render

log = logging.getLogger("daedalus.web")

HOST = "127.0.0.1"  # ★ loopback only
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'")
SECURITY_HEADERS = (
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"cache-control", b"no-store"),
)
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
STATIC = Path(__file__).parent / "static"
STATIC_NAME = re.compile(r"^[a-z0-9_-]+\.(js|css|html|svg|woff2|txt)$")
PROJECT_HEADER = "x-daedalus-project"  # which project an answer is about, and which one an upload is for
USER_CSS = places.at(".config/daedalus/ui.css")
AUTH_TIMEOUT_S = 2.0
IDLE_CHECK_S = 15.0
TRANSCRIPT = 2000  # settled events kept for a tab that takes over
LINT_S = 5.0  # at most this often, the cards' lint line is worked out again
ACTIVITY_S = 0.5  # how often the activity file is checked for other processes' events (this one's wake it at once)
WATCH_S = 1.0  # how often the queue database is checked for changes other processes made
UPLOAD_OVERHEAD = 64 * 1024  # multipart headers and boundaries, on top of the file's own limit


def loopback_socket(port: int = 0) -> socket.socket:
    """A listening TCP socket on 127.0.0.1 (a free port by default): uvicorn serves on it, nothing else binds."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((HOST, port))
    sock.listen(64)
    sock.set_inheritable(True)
    return sock


# The front-end interface, for the browser ------------------------------------------------------------

class WebEvents(Events):
    """A model call, streamed to the page: tokens as they come, the call's meter, the session meter, tool calls,
    and the settled reply as server-rendered HTML."""

    task = "chat"

    def __init__(self, ui: "WebUI") -> None:
        self.ui = ui

    def call_start(self) -> None:
        self.ui.live_reading(self.task, None)

    def delta(self, kind: str, text: str) -> None:
        self.ui.check_cancel()  # ★ raised inside the stream: the call is still metered, as an estimate
        if kind == "content" and text:
            self.ui.send(p.Token(text))

    def reading(self, reading: Reading) -> None:
        # ★ One meter for every call, alone or beside others: what's settled today, plus each running call's estimate.
        self.ui.live_reading(self.task, reading if reading.estimated else None)

    def call_done(self, reply: Reply, reading: Reading) -> None:
        self.ui.live_reading(self.task, None)
        self.ui.send(p.MessageDone())

    def end(self) -> None:
        self.ui.live_reading(self.task, None)

    def taken_back(self, why: str) -> None:
        self.ui.send(p.MessageDone(taken_back=True))  # the page takes the streamed words away; the feed says why

    def tool(self, outcome: ToolOutcome) -> None:
        pass  # the agent's window has every step, from the activity feed

    def schema_errors(self, ref: str, errors: list[str]) -> None:
        self.ui.notice("\n".join([f"⚠ {ref} breaks the schema:", *(f"  - {e}" for e in errors)]), "warn")

    def stopped(self, message: str) -> None:
        self.ui.notice(message, "warn")

    def asked(self, result: dict[str, Any]) -> None:
        lines = [f"? {result.get('question', '')}",
                 f"  {result['category']} · {result['vault']}:{result['rel_path']} · proposal {result['id']}",
                 *(f"  {n}. {o}" for n, o in enumerate(result.get("options", []), 1)),
                 "  Tell DeepSeek your answer: an option's number, or your own words. It puts it on a card for "
                 "you to confirm."]
        self.ui.notice("\n".join(lines), "info")


class TaskEvents(WebEvents):
    """One agent's calls while others run beside it (commit 18c). Its tokens and replies stay out of the chat, where
    two agents' words would mix; its window has them. The meter counts every running call."""

    def __init__(self, ui: "WebUI", task: str) -> None:
        self.ui, self.task = ui, task

    def delta(self, kind: str, text: str) -> None:
        self.ui.check_cancel()

    def taken_back(self, why: str) -> None:
        pass  # none of it was in the chat

    def call_done(self, reply: Reply, reading: Reading) -> None:
        self.ui.live_reading(self.task, None)


class Capture:
    """One command's output: its HTML, the same as plain text (for DeepSeek), and whether it was refused."""

    def __init__(self, tee: bool) -> None:
        self.his = False  # it repeats his own words
        self.tee = tee  # still shown in the chat too (a card that runs live: a plan run, /end)
        self.html_parts: list[str] = []
        self.text_parts: list[str] = []
        self.failed = False

    @property
    def html(self) -> str:
        return "".join(self.html_parts)

    @property
    def text(self) -> str:
        return "\n".join(self.text_parts).strip()


_capture_here: contextvars.ContextVar[Capture | None] = contextvars.ContextVar("daedalus_capture_here", default=None)


class WebUI:
    """``frontend.Frontend`` for the browser. Called from the worker thread; every event crosses to the server's
    event loop, which sends it to the live tab."""

    def __init__(self, server: "Server") -> None:
        self.server = server
        self.cancelled = threading.Event()
        self._lock = threading.Lock()
        # ★ The open questions, by id (commit 18c): several agents may be asking at once, and an answer reaches only the
        # one whose id it names. Each: its request, who asked, its event, its answer.
        self.open: dict[str, dict[str, Any]] = {}
        self.parallel = True  # a plan's tasks may run at once: the page shows each agent on its own
        self._live: dict[str, Reading] = {}  # the calls running now, by task (TaskEvents)
        self._settled: ledger.Day | None = None  # the day so far beside them
        self._shown: p.Meter | None = None  # the meter as it was last sent
        self.capture: Capture | None = None  # the job's output, for a panel or a card rather than the chat
        self.held_count = 0  # agents waiting for an answer from Mohamed's list
        # The loop's last progress of each kind: a check-in's facts. ★ By thread, so one agent's check-in never shows
        # another's facts.
        self.progress: dict[tuple[int, str], dict] = {}
        self.preset: tuple[str, str] | None = None  # (the exact prompt, the answer): the approval tick, once

    @contextlib.contextmanager
    def capturing(self, preset: tuple[str, str] | None = None, tee: bool = False, beside: bool = False, his: bool = False):
        """What a command shows, for its panel or card. ``beside``: a command that runs while a plan does, so only
        this thread's output is its own; otherwise everything the job shows, its agents' threads included. ``his``: what it says repeats his own
        words, so it's shown to the letter."""
        cap = Capture(tee)
        cap.his = his
        if beside:
            with activity._set(_capture_here, cap):
                yield cap
            return
        with self._lock:
            self.capture, self.preset = cap, preset
        try:
            yield cap
        finally:
            with self._lock:
                self.capture = self.preset = None

    @contextlib.contextmanager
    def held(self, agent: str):
        """An agent waits for Mohamed's answer (commit 19b)."""
        with self._lock:
            self.held_count += 1
        try:
            yield
        finally:
            with self._lock:
                self.held_count -= 1

    def stopping(self) -> bool:
        return self.server.closing or self.cancelled.is_set()

    def send(self, msg: p.Message) -> None:
        self.server.post(msg.to_json())

    def meter(self, m: DayMeter) -> p.Meter:
        return p.Meter(m.input_tokens, m.output_tokens, m.approx, m.today_usd, m.daily_cap, m.period, render_day(m), bar(m),
                       workspace.tokens(self.server.app.session, m.agents))

    def send_meter(self, m: DayMeter) -> None:
        self._shown = self.meter(m)
        self.send(self._shown)

    def meter_moved(self) -> None:
        """★ With nothing running here: midnight, a cap he just raised, or another process's calls."""
        if not self._live and self._shown is not None and self.meter(m := snapshot(self.server.app.cfg)) != self._shown:
            self.send_meter(m)

    def notice(self, text: str, level: str = "info") -> None:
        self.send(p.Notice(html_render.text(text, {"warn": "yellow"}.get(level, "")), level))

    # emit, confirm, stream
    def emit(self, event: frontend.Event) -> None:
        if isinstance(event, frontend.Progress):  # a check-in's facts, read when it asks
            data = html_render.clean_data(dict(event.data))
            self.progress[(threading.get_ident(), event.kind)] = data
            return
        rendered = html_render.event(event)
        with self._lock:
            cap = _capture_here.get() or self.capture
            if cap is not None:
                if isinstance(event, (frontend.Say, frontend.Plain)) and not cap.his:  # ★ everyday words where he pressed (commit 25d)
                    cap.html_parts.append(html_render.event(dataclasses.replace(event, text=describe.on_page(event.text))))
                else:
                    cap.html_parts.append(rendered)
                cap.text_parts.append(frontend.plain_text(event))
                if isinstance(event, frontend.Say) and "red" in event.style.split():
                    cap.failed = True  # dispatch shows every refusal in red
                if not cap.tee:
                    return
        self.send(p.Notice(rendered))

    def confirm(self, prompt: str, choices: tuple[str, ...] = (), panel: str = "") -> str:
        with self._lock:
            preset, self.preset = self.preset, None
        if preset is not None:  # ★ the panel's tick answers only the exact question it was ticked for
            if prompt == preset[0]:
                return preset[1]
            raise EOFError("the panel's answer was for another question")
        rid = queue.new_id()
        done = threading.Event()
        agent = activity.who()  # whose question it is: the loop's, on the loop's own thread
        heading = describe.question(panel, prompt, self.server.agent_name(agent))
        shown = self.progress.get((threading.get_ident(), panel))
        facts = describe.checkin_facts(panel, shown) if shown is not None else []
        # ★ An agent's check-in is in his list with everything else that waits (commit 19c), at once and with its facts.
        item = items.add(self.server.app.session.active, items.CHECKIN, rid, self.server.app.live_run, activity.task()).id \
            if panel in ("checkin", "satisfied") and activity.task() else ""
        request = p.ConfirmRequest(rid, prompt, list(choices), panel, facts, heading, activity.task(), item)
        asked = {"request": request, "agent": agent, "done": done, "answer": None}
        with self._lock:
            if self.server.closing:
                raise EOFError("the server is stopping")
            self.open[rid] = asked
        self.send(request)
        if item:
            self.server.wake_feed()
            self.server.orchestrator.wake(describe.event_checkin(heading, activity.task()), self.server.app.live_run, short=describe.HEARD_WAITS)
        while not done.wait(0.1):
            if self.server.closing or self.cancelled.is_set():
                break
        with self._lock:
            answer = asked["answer"]
            del self.open[rid]
        if item:
            items.settle(item, "gone" if answer is None else "done")
        self.send(p.ConfirmDone(rid))
        if answer is None:
            raise EOFError("no answer")  # every caller reads this as "no"
        return answer

    def stream(self, task: str = "") -> Events:
        return TaskEvents(self, task) if task else WebEvents(self)

    def forget_settled(self) -> None:
        with self._lock:
            self._settled = None

    def live_reading(self, task: str, reading: Reading | None) -> None:
        """Today's meter while calls run: what's settled, plus each one's estimate."""
        app = self.server.app
        with self._lock:
            had = self._live.pop(task, None)
            if reading is not None:
                self._live[task] = reading
            elif had is None and self._settled is not None:
                return
            if reading is None or self._settled is None:  # a call began or ended: the ledger has moved
                self._settled = ledger.day(settled=True)
            m = day_meter(app.cfg, self._settled, self._live.values())
        self.send_meter(m)

    # From the socket
    def answer(self, rid: str, text: str) -> bool:
        with self._lock:
            asked = self.open.get(rid)
            if asked is None or asked["done"].is_set():
                return False
            asked["answer"] = text
            asked["done"].set()
            return True

    def decline(self) -> None:
        with self._lock:
            for asked in self.open.values():
                asked["done"].set()

    def cancel(self) -> None:
        """Stop the streaming reply (at its next chunk) and decline every open prompt."""
        self.cancelled.set()
        self.decline()

    def check_cancel(self) -> None:
        if self.cancelled.is_set():
            raise frontend.Cancelled()

    def waiting(self) -> bool:
        """Everything still running waits for Mohamed: an agent that's asking, with no other at work beside it."""
        return bool(self.open or self.held_count) and not self.server.app.others_working()

    def open_requests(self) -> list[p.ConfirmRequest]:
        with self._lock:
            return [asked["request"] for asked in self.open.values()]

    def listed(self) -> dict[str, p.ConfirmRequest]:
        """The open questions that are in his list, by id."""
        return {r.id: r for r in self.open_requests() if r.item}

    def about(self) -> dict[str, str]:
        """What each open question is about, by who asked it."""
        with self._lock:
            return {asked["agent"]: describe.question_about(asked["request"]) for asked in self.open.values() if asked["agent"]}

    def asking(self) -> tuple[str | None, ...]:
        """Who asked each open question."""
        with self._lock:
            return tuple(asked["agent"] for asked in self.open.values())


# The server's state ----------------------------------------------------------------------------------

class Server:
    """One project's room in the browser session: the App (state, conversation), the live tab, the worker running a reply or a command,
    and the idle clock. ★ Its project never changes: ``house`` has a room for each one he opens (commit 26.0)."""

    def __init__(self, make_app: Callable[[WebUI], App], *, token: str, port: int, idle_minutes: int = 30,
                 clock: Callable[[], float] = time.monotonic, user_css: Path | None = None,
                 auth_timeout: float = AUTH_TIMEOUT_S, registry: dict | None = None,
                 watch_interval: float = WATCH_S, upload_max_bytes: int = MAX_INPUT_BYTES,
                 upload_root: Path | None = None, house: House | None = None) -> None:
        self.token = token
        self.port = port
        self.idle_s = idle_minutes * 60
        self.clock = clock
        self.user_css = Path(os.path.expanduser(user_css or USER_CSS))
        self.auth_timeout = auth_timeout
        self.registry = commands.REGISTRY if registry is None else registry  # ★ the one registry
        self.ui = WebUI(self)
        self.app = make_app(self.ui)
        # ★ The chat acts through cards (commit 16a): the ui profile, whose act this server's Actor runs, and the
        # Desk that holds the cards only Mohamed's click completes. The playbook is seeded the first time.
        self.desk = cards.Desk(self)
        try:
            playbook.seed(self.app.session.registry)
        except Exception as e:  # noqa: BLE001 - the prompt says there's no playbook; the chat still works
            log.warning("couldn't seed %s: %s", playbook.NAME, e)
        if house is None:
            items.drop_checkins()  # nobody is asking them any more; a resume asks again. ★ Once: another project's may be open right now
        self.orchestrator = self.app.orchestrator = Orchestrator(self.app, self.ui.stopping)  # commit 19b
        self.planner = self.app.planner = Planner(self.app, self.planning_changed)  # commit 23e
        self.ideas = self.app.ideas = Ideas(self.app, self.idea_changed)  # commit 26c
        self.version_control = self.app.version_control = VersionControl(self.app, changed=self.versions_changed, hand_over=lambda text: self.say(text, typed=text),
                                                                         job=self.run_job)  # commit 25a
        self.app.running_changed = self.post_status
        self.app.work_waits = self.go_on
        self.started: set[str] = set()  # what was let go on by itself already: one that couldn't start isn't tried for ever
        self.chatting = False  # a chat turn beside a running plan
        self.beside: set[threading.Thread] = set()
        self.busy = False
        self.app.use_actor(cards.Actor(self))
        self.live: WebSocket | None = None
        self.tabs: set[WebSocket] = set()
        self.last_active = clock()
        self.worker: threading.Thread | None = None
        self.closing = False
        self.loop: asyncio.AbstractEventLoop | None = None
        self.outbox: asyncio.Queue | None = None
        self.sender: asyncio.Task | None = None
        self.early: list[dict] = []  # events posted before the loop started (startup notices)
        self.transcript: deque[dict] = deque(maxlen=TRANSCRIPT)
        self._job_lock = threading.Lock()
        self.watch_interval = watch_interval
        self.upload_max_bytes = upload_max_bytes  # commit 9's limit (25 MB): /add refuses anything bigger anyway
        self.upload_root = upload_root  # None: the system's temp folder
        self._fp: dict[str, Any] | None = None
        # Commit 17a: where each tab is in the activity feed: (project, the last event id it was sent, behind)
        self.feed: dict[WebSocket, tuple[str, int, bool]] = {}
        self.feed_wake: asyncio.Event | None = None
        self.said: dict[WebSocket, int] = {}  # the newest transcript row each tab knows of
        # Commit 17b: the workspace's cards, sent to every tab when they change, once a workspace page has opened
        self.workspace = False
        self.cards_sent: dict[WebSocket, dict] = {}
        self.lint_found: errors.Sorted | None = None  # None: not looked yet
        self.lint_project: str | None = None
        self.lint_due = False
        self.lint_at = 0.0
        self.linting = False
        self._fp_lock = threading.Lock()
        self.house = house or House(self)
        self.app.moves = self.house.open

    def sibling(self, session: Any) -> "Server":
        """Another project's room in the same browser session: the same settings and keys, and nothing of this one's work."""
        def make(ui: WebUI) -> App:
            app = App(session, self.app._cfg, self.app.ds, ui, session_id=self.app.session_id, registry_path=self.app.registry_path,
                      state_path=self.app.state_path, bridge=self.app.bridge)
            app.runner = self.app.runner
            return app
        return Server(make, token=self.token, port=self.port, idle_minutes=self.idle_s // 60, clock=self.clock, user_css=self.user_css,
                      auth_timeout=self.auth_timeout, registry=self.registry, watch_interval=self.watch_interval,
                      upload_max_bytes=self.upload_max_bytes, upload_root=self.upload_root, house=self.house)

    def pulled(self, session: Any) -> None:
        """He's back in this project, and may have pulled others in or out meanwhile."""
        if self.app.session.pulled != session.pulled and not (self.busy or self.chatting):
            self.app.session = with_pulled(self.app.session, session)
            self.app.agent.rebuild(self.app.session)

    @property
    def exit_reason(self) -> str | None:
        return self.house.exit_reason

    @property
    def on_exit(self) -> Callable[[], None]:
        return self.house.on_exit

    @on_exit.setter
    def on_exit(self, fn: Callable[[], None]) -> None:
        self.house.on_exit = fn

    # Hosts and origins
    def hosts(self) -> set[str]:
        return {f"{HOST}:{self.port}", f"localhost:{self.port}"}

    def token_ok(self, given: Any) -> bool:
        return isinstance(given, str) and hmac.compare_digest(given.encode(), self.token.encode())

    # Events out
    def start(self) -> None:
        """On the event loop: the one task that delivers events to the live tab, in order."""
        if self.sender is not None:
            return
        self.loop = asyncio.get_running_loop()
        self.outbox = asyncio.Queue()
        for msg in self.early:
            self.outbox.put_nowait(msg)
        self.early.clear()
        self.sender = self.loop.create_task(self._deliver())

    def post(self, msg: dict) -> None:
        """From any thread."""
        if self.loop is None or self.outbox is None:
            self.early.append(msg)
            return
        try:
            self.loop.call_soon_threadsafe(self.outbox.put_nowait, msg)
        except RuntimeError:  # the loop is closed: the server is gone
            pass

    async def _deliver(self) -> None:
        assert self.outbox is not None
        while True:
            msg = await self.outbox.get()
            if msg["type"] in ("notice", "error", "card", "card_done", "drafts_waiting"):
                self.transcript.append(msg)
            ws = self.live
            if ws is None:
                continue
            try:
                await ws.send_json(msg)
            except Exception:  # noqa: BLE001 - a tab that went away; it detaches itself
                pass

    def hello(self, role: str) -> dict:
        s = self.app.session
        projects = self.house.projects().projects if self.house.now is self else []
        self.ui._shown = self.ui.meter(snapshot(self.app.cfg))
        meter = {k: v for k, v in self.ui._shown.to_json().items() if k not in ("v", "type")}
        return p.Hello(role, s.active, SHARED_NAME, projects, list(commands.names(self.registry)),
                       self.app.coding.branch if self.app.coding is not None else None, meter).to_json()

    # Tabs
    async def attach(self, ws: WebSocket, take_over: bool) -> str:
        self.tabs.add(ws)
        self.last_active = self.clock()
        if self.live is not None and not take_over:
            return "readonly"
        old, self.live = self.live, ws
        if old is not None:
            try:
                await old.send_json(p.Notice(html_render.text("Another tab took over this session."),
                                             "ended").to_json())
                await old.close(code=4409, reason="taken over")
            except Exception:  # noqa: BLE001
                pass
            self.tabs.discard(old)
        return "live"

    async def greet(self, ws: WebSocket, role: str) -> None:
        """A tab that's new here: what this project's page shows, from the start. ★ Nothing of another project comes after its hello."""
        self.tabs.add(ws)
        await ws.send_json(self.hello(role))
        if role == "live":
            self.live = ws
            for old in list(self.transcript):
                if old["type"] == "drafts_waiting" and old["id"] not in self.desk.waiting:
                    continue  # already shown: nothing waits behind it any more
                await ws.send_json(old)
            await ws.send_json(self.status().to_json())
            for req in self.ui.open_requests():
                await ws.send_json(req.to_json())
            warn = playbook.warning(self.app.session.registry)
            if warn is not None:  # ★ never cut silently: Mohamed sees it every time a tab takes the session
                await ws.send_json(p.Notice(html_render.text(warn, "yellow"), "warn").to_json())
        await self.send_snapshot(ws)
        if role == "live":
            asyncio.get_running_loop().run_in_executor(None, self.go_on)  # one that was let go on while nothing ran here

    def detach(self, ws: WebSocket) -> None:
        self.tabs.discard(ws)
        for kept in (self.feed, self.said, self.cards_sent):
            kept.pop(ws, None)
        if self.live is ws:
            self.live = None
        self.last_active = self.clock()

    # Work: one reply or command at a time, in a worker thread
    def run_job(self, fn: Callable[[], Any], after: Callable[[Any], None] | None = None) -> bool:
        with self._job_lock:
            if self.busy or self.chatting or self.closing:
                return False
            self.busy = True
        self.ui.cancelled.clear()
        self.ui._settled = None
        self.post_status()

        def work() -> None:
            result = None
            try:
                # This thread starts with no context: an agent's turn sets its own, and Stop reaches its commands.
                with activity.mohamed(), stopping(self.ui.cancelled):
                    result = fn()
            except Exception as e:  # noqa: BLE001 - shown, never a crash
                log.exception("job failed")
                self.ui.send(p.Error(f"{type(e).__name__}: {e}"))
            finally:
                try:
                    self.add_finished()
                    self.ui.send_meter(snapshot(self.app.cfg))
                    self.post(self.hello("live"))
                    self.check_changes()
                finally:
                    self.busy = False
                    self.lint_due = True
                    self.last_active = self.clock()
                    self.post_status()
            if after is not None:
                after(result)
            self.version_control.settle_waiting()  # a clash the agents settle is a piece of work like this one
            self.go_on()

        self.worker = threading.Thread(target=work, name="daedalus-ui-job", daemon=True)
        self.worker.start()
        return True

    def go_on(self) -> None:
        """★ A plan that goes on by itself (commit 25c), as soon as nothing else runs: after a piece of work, his answer, or an orchestrator's turn."""
        with self._job_lock:
            if self.busy or self.chatting or self.closing or (self.ui.cancelled.is_set() and not self.app.goes_on):
                return  # it's looked at again when that's done. ★ After his Stop, only what he answers himself goes on
        try:
            ref = self.app.next_to_run(self.started)
        except Exception:  # noqa: BLE001 - looked at again after the next thing
            log.exception("what goes on next couldn't be looked up")
            return
        if ref and self.run_job(lambda: commands.dispatch(self.app, f"/run {ref}", self.registry)):
            self.started.add(ref)
        elif ref:
            self.app.goes_on.insert(0, ref)

    def add_finished(self) -> None:
        """★ After every job, his answers too: work that was held up by a question goes in once that's settled (commit 25.0)."""
        if self.closing or self.ui.cancelled.is_set():
            return
        try:
            with stopping(self.ui.cancelled):
                self.app.add_finished()
        except Exception:  # noqa: BLE001 - it's tried again after the next one
            log.exception("finished work couldn't be looked at")

    def say(self, text: str, typed: str | None = None) -> bool:
        """Mohamed's message. ``typed``: what he wrote, without what the server put round it for a reference."""
        lane = self.orchestrator.lane

        def fn() -> None:
            with lane.turn(mohamed=True):
                self.app.ask(text, said=typed)

        lane.expect()  # ★ from now on no event turn starts before his
        if self.run_job(fn) or (self.talk and self.run_beside(fn, chat=True)):
            return True
        lane.forget()
        return False

    @property
    def talk(self) -> bool:
        """A plan is running and the chat is free, so Mohamed can talk to the orchestrator beside it."""
        return self.busy and self.app.plan_runner is not None and not self.chatting

    def post_status(self) -> None:
        self.ui.send(self.status())

    def status(self) -> p.Status:
        return p.Status(self.busy or self.chatting, self.talk)

    def run_beside(self, fn: Callable[[], Any], after: Callable[[Any], None] | None = None,
                   chat: bool = False) -> bool:
        """What doesn't wait for a running plan: Mohamed's answers, and his chat (one message at a time)."""
        with self._job_lock:
            if self.closing or (chat and self.chatting):
                return False
            self.chatting = self.chatting or chat
        if chat:
            self.post_status()

        def work() -> None:
            result = None
            try:
                with activity.mohamed(), stopping(self.ui.cancelled):
                    result = fn()
            except Exception as e:  # noqa: BLE001 - shown, never a crash
                log.exception("a command beside a run failed")
                self.ui.send(p.Error(f"{type(e).__name__}: {e}"))
            finally:
                try:
                    self.check_changes()
                    self.wake_feed()
                finally:
                    self.beside.discard(threading.current_thread())
                    if chat:
                        self.chatting = False
                        self.post_status()
            if after is not None:
                after(result)
            if not chat:
                self.version_control.look()  # his answer may be what finished work was waiting for
            self.go_on()

        thread = threading.Thread(target=work, name="daedalus-ui-beside", daemon=True)
        self.beside.add(thread)
        thread.start()
        return True

    def command(self, line: str) -> bool:
        def after(result: Any) -> None:
            if result == "quit":
                self.ui.notice("The session ended. The server is stopping; you can close this tab.", "ended")
                self.request_exit("ended")

        if line.split()[:1] == ["/vault"]:  # ★ another project opens while this one goes on working
            return self.run_beside(lambda: commands.dispatch(self.app, line, self.registry), after)
        return self.run_job(lambda: commands.dispatch(self.app, line, self.registry), after)

    def run_action(self, aid: str, name: str, line: str, preset: tuple[str, str] | None = None,
                   capture: bool = True, then: str = "") -> bool:
        """A panel action: its slash command, dispatched through the one registry; its output goes to the panel
        (``capture``), or, for a plan run, to the chat and the live view as a typed /run's would. ★ Answering an agent
        doesn't wait for the plan that waits for the answer (``BESIDE``)."""
        beside = name in BESIDE
        if not capture:
            def run_live() -> tuple[str, bool]:
                commands.dispatch(self.app, line, self.registry)
                return "", False

            return self.run_job(run_live, lambda result: self.ui.send(p.ActionDone(aid, name, result is not None,
                                                                                    "")))

        if then:
            return self._and_then_run(aid, name, line, preset, then)

        def fn() -> tuple[str, bool]:
            with self.ui.capturing(preset, beside=beside, his=name in HIS_WORDS) as cap:
                commands.dispatch(self.app, line, self.registry)
            return cap.html, cap.failed

        def after(result: Any) -> None:
            html, failed = result if result else ("", True)
            self.lint_due |= name == "check_lint"
            self.ui.send(p.ActionDone(aid, name, not failed, html))
            if name == "project_new" and not failed:  # it's there, so it opens; what runs in this one goes on
                self.run_beside(lambda: commands.dispatch(self.app, f"/vault {shlex.split(line.partition(chr(10))[0])[1]}", self.registry))

        return self.run_beside(fn, after) if beside else self.run_job(fn, after)

    def _and_then_run(self, aid: str, name: str, line: str, preset: tuple[str, str] | None, then: str) -> bool:
        """★ His answer (commit 22b) or his approval (23d) first, with how it went where he pressed; then the plan runs, shown live like any
        run. If the first didn't go through, nothing runs."""
        def fn() -> None:
            with self.ui.capturing(preset, his=name in HIS_WORDS) as cap:
                commands.dispatch(self.app, line, self.registry)
            self.ui.send(p.ActionDone(aid, name, not cap.failed, cap.html))
            if not cap.failed:
                commands.dispatch(self.app, then, self.registry)

        return self.run_job(fn, lambda _result: None)

    def run_card(self, card, line: str, preset: tuple[str, str] | None) -> bool:
        """An action card's Do it, after the Desk's checks: its command through the one registry, its output on the
        card (or, for a run or /end, in the chat as well), and its result for DeepSeek's next turn."""
        live, beside = acts.ACTS[card.act].live, card.act in BESIDE_CARDS

        def fn() -> tuple[Any, str, bool, str]:
            with self.ui.capturing(preset, tee=live, beside=beside) as cap:
                result = commands.dispatch(self.app, line, self.registry)
            return result, cap.html, cap.failed, cap.text

        def after(out: Any) -> None:
            result, html, failed, text = out if out else (None, "", True, "it raised an error; see the chat")
            self.desk.ran(card, result, html, failed, text)

        return self.run_beside(fn, after) if beside else self.run_job(fn, after)

    # Changes other processes make (daedalus-mcp, the REPL): the queue database, every WATCH_S
    def _main(self) -> str:
        """★ main moving, by hand too, can make a finished plan conflict and an old look at lint wrong (commit 22a)."""
        try:
            return worktree.checkout_head(self.app.session.active_repo)
        except (worktree.WorktreeError, OSError, subprocess.SubprocessError):
            return ""

    def fingerprints(self) -> dict[str, Any] | None:
        path = queue.queue_path()
        project = self.app.session.active
        if not path.exists():  # nothing written yet: empty, so the first write is a change
            return {"project": project, "main": self._main(), "plans": repr(([], [])),
                    "runs": repr(([], [], [])), "pending": [], "idea": ""}
        try:
            con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        except sqlite3.Error:
            return None
        try:
            rows = con.execute("SELECT id, status, updated_at FROM proposals WHERE vault = ? AND rel_path LIKE "
                               "'plans/%' ORDER BY id", (project,)).fetchall()
            runs = con.execute("SELECT * FROM plan_runs WHERE project = ? ORDER BY id", (project,)).fetchall()
            planned = con.execute("SELECT id, status, pauses, updated_at, (SELECT COUNT(*) FROM planning_steps WHERE planning = plannings.id) FROM plannings "
                                  "WHERE project = ? ORDER BY id", (project,)).fetchall()
            tasks = con.execute("SELECT t.* FROM plan_tasks t JOIN plan_runs r ON r.id = t.plan_run_id "
                                "WHERE r.project = ? ORDER BY t.plan_run_id, t.idx", (project,)).fetchall()
        except sqlite3.Error:  # a schema older than this code: the next connect() migrates it
            return None
        finally:
            con.close()
        return {"project": project, "main": self._main(), "plans": repr((rows, runs)),
                "runs": repr((runs, tasks, planned)), "pending": [r[0] for r in rows if r[1] == "pending"], "idea": idea_mark(self.app.session)}

    def check_changes(self) -> list[str]:
        """Compare the queue with the last look; send plans_changed, runs_changed for what moved."""
        try:
            self.ideas.nudge()  # his idea, or a decision of his, may be new
        except Exception as e:  # noqa: BLE001 - what's open in it can wait; what moved can't
            log.warning("his idea couldn't be looked at: %s", e)
        with self._fp_lock:
            fp = self.fingerprints()
            if fp is None:
                return []
            old, self._fp = self._fp, fp
        if old is None:
            return []
        moved = old["project"] != fp["project"]
        sent = []
        if moved or old["plans"] != fp["plans"]:
            self.ui.send(p.PlansChanged(fp["project"], list(fp["pending"])))
            sent.append("plans_changed")
        if old["main"] != fp["main"]:
            self.lint_due = True
        if moved or old["runs"] != fp["runs"] or old["main"] != fp["main"]:  # ★ plan_runs and plan_tasks: a REPL's run shows its progress here
            self.ui.send(p.RunsChanged(fp["project"]))
            sent.append("runs_changed")
        if sent:
            self.versions_changed()
        elif old["idea"] != fp["idea"]:
            self.idea_changed()
        return sent

    def versions_changed(self) -> None:
        """From any thread: the Versions page has something new, and so may the number beside its name."""
        self.ui.send(p.VersionsChanged(self.app.session.active))
        self.wake_feed()

    def idea_changed(self) -> None:
        """From any thread: the first card on the Plans page has something new."""
        self.ui.send(p.PlansChanged(self.app.session.active, list((self._fp or {}).get("pending", []))))
        self.wake_feed()

    def planning_changed(self) -> None:
        """From the planner's threads: a step, a pause, or a plan."""
        self.check_changes()
        self.wake_feed()

    # The activity feed (commit 17a)
    def wake_feed(self) -> None:
        """From any thread: this process wrote an event."""
        if self.loop is not None and self.feed_wake is not None:
            with contextlib.suppress(RuntimeError):  # the loop is closed: the server is gone
                self.loop.call_soon_threadsafe(self.feed_wake.set)

    async def send_snapshot(self, ws: WebSocket) -> None:
        """★ A new or reloaded tab, or a switched project: the open spans and the last events. The tab joins the feed
        at the snapshot's last id, and only once it has the snapshot, so nothing is repeated and nothing is missed."""
        project = self.app.session.active
        run = asyncio.get_running_loop().run_in_executor
        late = await run(None, activity.behind) is not None
        try:
            snap = await run(None, activity.snapshot, project)
        except sqlite3.Error as e:
            log.warning("couldn't read the activity feed: %s", e)
            snap, late = {"open": [], "events": [], "last": 0}, True
        said = await self._last_said(project)
        if ws not in self.tabs:
            return  # he opened another project meanwhile
        await ws.send_json(p.Activity(project, True, snap["events"], snap["open"], snap["last"], late,
                                      said).to_json())
        self.said[ws] = said
        self.cards_sent.pop(ws, None)
        self.feed[ws] = (project, snap["last"], late)

    async def _last_said(self, project: str) -> int:
        try:
            return await asyncio.get_running_loop().run_in_executor(None, activity.last_said, project)
        except sqlite3.Error:
            return 0

    async def push_activity(self) -> None:
        """Every tab's events since its last one."""
        run = asyncio.get_running_loop().run_in_executor
        for ws, (project, last, was) in list(self.feed.items()):
            late = await run(None, activity.behind) is not None
            try:
                events = await run(None, activity.since, last, project)
            except sqlite3.Error:
                events, late = [], True
            said = await self._last_said(project)
            if (not events and late == was and said <= self.said.get(ws, 0)) or ws not in self.feed:
                continue
            if any(e["kind"] == "write" and e["phase"] == "end" for e in events):
                self.lint_due = True
            self.said[ws] = max(said, self.said.get(ws, 0))
            last = events[-1]["id"] if events else last
            self.feed[ws] = (project, last, late)
            try:
                await ws.send_json(p.Activity(project, False, events, [], last, late, self.said[ws]).to_json())
            except Exception:  # noqa: BLE001 - a tab that went away; it detaches itself
                self.feed.pop(ws, None)

    # The workspace's cards (commit 17b)
    def agents_now(self) -> dict[str, Any]:
        cards_open = len(self.desk.open_cards()) + len(self.desk.waiting)
        found_here = self.lint_found if self.lint_project == self.app.session.active else None
        shown = html_render.clean_data(waiting.everything(self.app.session, self.ui.listed(), self.app.cfg))
        works, settling = version_acts.works(self.app.session), self.version_control.settling
        needs = versioncontrol.needs(self.app.session, settling, works, shown=False)
        asked = (*(f"q-{r.id}" for r in self.ui.open_requests() if not r.item), *(f"c-{c.id}" for c in self.desk.open_cards()), *(f"c-{wid}" for wid in list(self.desk.waiting)))
        plans_ = html_render.clean_data(strip.read(self.app.session, shown["items"], asked=asked, settling=settling, works=works, needs=needs, missing=ready.missing(self.app.ds)))
        # ★ One number for everything that needs him (commit 26.0): his decisions, and what only the strip shows, such as a plan that stopped.
        only_there = plans_["count"] - len(asked) - len(shown["items"])
        found = workspace.agents(self.app.session, cards=cards_open, questions=self.ui.asking(),
                                 items=len(shown["items"]) - sum(i["kind"] == items.CHECKIN for i in shown["items"]) + only_there,
                                 lint=found_here, spent=self.orchestrator.out_of_budget(), about=self.ui.about(),
                                 first=next((c.heading for c in self.desk.open_cards()), "") or next((i["heading"] for i in shown["items"]), "") or
                                 next((f"{b['name']}: {b['says']}" for b in plans_["blocks"] if b["needs"]), ""), fixing=self.app.fixing)
        return p.Agents(found["project"], found["agents"], found["count"], found["waiting"], found["waiting_text"],
                        describe.BEHIND if activity.behind() is not None else "", shown["items"], shown["without_you"],
                        shown["brief"], sum(p.status == "pending" and plans._parse_rel(p.rel_path) is not None
                                            for p in queue.select(vault=self.app.session.active)),
                        found["count_said"], self.setup_badge(), shown["kept"], versioncontrol.count(self.app.session, settling, needs), shown["added"],
                        describe.PLANNING_BADGE if planning.current(self.app.session.active) else "",
                        plans_).to_json()

    def setup_badge(self) -> str:
        try:
            n = checkup.known(self.app.session).to_look_at() + len(ready.missing(self.app.ds))
        except Exception:  # noqa: BLE001 - a checkout that's changing under it: the next look has it
            log.exception("the checkup failed")
            return ""
        return describe.setup("badge", n=n) if n else ""

    def agent_name(self, slug: str | None) -> str:
        if slug == "claude":
            return describe.CLAUDE[0]
        return next((r.name for r in roles.load(self.app.session) if r.slug == slug), "The agent")

    async def push_agents(self) -> None:
        if not self.workspace or not self.feed:
            return
        msg = await asyncio.get_running_loop().run_in_executor(None, self.agents_now)
        for ws in list(self.feed):
            if ws in self.feed and self.cards_sent.get(ws) != msg:
                self.cards_sent[ws] = msg
                with contextlib.suppress(Exception):  # a tab that went away; it detaches itself
                    await ws.send_json(msg)

    def lint_now(self) -> None:
        """Whose lint errors are whose, looked at again after something was written (commit 21a). ★ It only looks."""
        session = self.app.session
        try:
            with activity.mohamed():  # the card asked, not an agent
                found = errors.look(session, self.app.runner or sandbox_runner.run)
                waiting.lint_found(session, found)
            self.lint_found, self.lint_project = found, session.active
        except Exception:  # noqa: BLE001 - a vault being written under it: the next look has it
            log.exception("lint for the cards failed")
            # ★ An older look would go on saying "clean" about what's there now.
            self.lint_found, self.lint_project = errors.Sorted(session.active, problem=describe.LOOK_FAILED), session.active
        finally:
            self.linting = False

    # Idle and exit
    def working(self) -> bool:
        # a run waiting on a prompt nobody can see is idle
        return (self.busy and not self.ui.waiting()) or self.chatting or self.orchestrator.busy() or self.planner.busy() or bool(self.version_control.busy)

    def check_idle(self) -> bool:
        if self.house.idle_due():
            self.request_exit("idle")
            return True
        return False

    def request_exit(self, reason: str) -> None:
        self.house.request_exit(reason)

    def shutdown_work(self, timeout: float = 15.0) -> None:
        """Stop what's running the way a REPL exit does: the streaming call is cut (metered as an estimate), an open
        prompt is declined, and a plan run or goal stops as interrupted, to resume later. ★ In every project that's open."""
        self.house.close(timeout)

    def end_work(self, timeout: float) -> None:
        self.planner.close(timeout)  # ★ Claude ends with daedalus
        self.ideas.close(timeout)
        self.orchestrator.close()
        self.version_control.close()
        for w in (self.worker, *list(self.beside), self.orchestrator.worker, self.version_control.worker):
            if w is not None and w.is_alive():
                w.join(timeout)


# The ASGI app --------------------------------------------------------------------------------------

class Guard:
    """Pure ASGI, so it covers the WebSocket too: Host, then Origin, then the security headers on every response."""

    def __init__(self, app, server: Server) -> None:
        self.app = app
        self.server = server

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        host = headers.get(b"host", b"").decode("latin-1")
        origin = headers.get(b"origin")
        bad = None
        if host not in self.server.hosts():
            bad = "host"
        elif scope["type"] == "websocket" or scope.get("method", "GET") not in SAFE_METHODS:
            if origin is None or origin.decode("latin-1") != f"http://{host}":
                bad = "origin"
        if bad is not None:
            log.warning("refused a %s request: bad %s (%r, origin %r)", scope["type"], bad, host, origin)
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})  # before accept: a 403
                return
            body = f"forbidden: {bad}".encode()
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"text/plain"), (b"content-length", str(len(body)).encode()),
                                    *SECURITY_HEADERS]})
            await send({"type": "http.response.body", "body": body})
            return

        async def secured(message):
            if message["type"] == "http.response.start":
                kept = [(k, v) for k, v in message.get("headers", []) if not k.lower().startswith(b"access-control-")]
                message = {**message, "headers": [*kept, *SECURITY_HEADERS]}
            await send(message)

        await self.app(scope, receive, secured)


def create_app(server: Server) -> Any:
    from contextlib import asynccontextmanager

    house = server.house  # ★ below, ``server`` is only what all the projects share: whose page it is, is asked at every request

    @asynccontextmanager
    async def lifespan(_app):
        run, watched = asyncio.get_running_loop().create_task, set()
        tasks = [run(_idle_watch(server)), run(house.watch())]

        def watch(room: Server) -> None:
            if room not in watched:
                watched.add(room)
                room.start()
                tasks.append(run(_activity_watch(room)))
                if room.watch_interval > 0:
                    tasks.append(run(_change_watch(room)))
        house.watches = watch
        for room in list(house.rooms.values()):
            watch(room)
        try:
            with activity.listening(house.wake):
                yield
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.get_running_loop().run_in_executor(None, server.shutdown_work)

    api = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def bearer(request: Request) -> bool:
        auth = request.headers.get("authorization", "")
        return auth.startswith("Bearer ") and server.token_ok(auth[len("Bearer "):])

    @api.get("/")
    @api.get("/plans")
    @api.get("/plans/{ref}")
    @api.get("/versions")
    async def index(ref: str = "") -> Response:  # noqa: ARG001 - ★ the address opens a view; the page reads it, nothing acts on it
        return FileResponse(STATIC / "index.html", media_type="text/html")

    @api.get("/classic")
    async def classic() -> Response:
        """The page from before the workspace, removed in commit 21c: an old bookmark opens the workspace."""
        return RedirectResponse("/", status_code=307)

    @api.get("/static/{name}")
    async def static(name: str) -> Response:
        path = STATIC / name
        if not STATIC_NAME.match(name) or not path.is_file():
            return Response("not found", status_code=404, media_type="text/plain")
        kind = {"js": "text/javascript", "css": "text/css", "html": "text/html", "svg": "image/svg+xml",
                "woff2": "font/woff2", "txt": "text/plain"}
        return FileResponse(path, media_type=kind[name.rsplit(".", 1)[1]])

    @api.get("/user.css")
    async def user_css() -> Response:
        """~/.config/daedalus/ui.css, linked after the built-in stylesheet; empty when there's none."""
        try:
            text = server.user_css.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        return Response(text, media_type="text/css")

    @api.get("/favicon.ico")
    async def favicon() -> Response:
        return Response(status_code=204)

    @api.get("/api/hello")
    async def api_hello(request: Request) -> Response:
        if not bearer(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return JSONResponse(house.now.hello("readonly" if house.now.live is not None else "live"))

    @api.post("/api/shutdown")
    async def api_shutdown(request: Request) -> Response:
        if not bearer(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        server.request_exit("shutdown")
        return JSONResponse({"ok": True})

    # The panels (commit 14b): reads only. Every change is an ``action`` over the socket, through the registry.
    def read(request: Request, fn: Callable[[Server], Any]) -> Response:
        """★ ``fn`` gets the room that's open now, once, and the answer says which project it's about: the page takes no other's."""
        if not bearer(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        room = house.now
        of = {PROJECT_HEADER: quote(room.app.session.active)}
        try:
            with activity.mohamed():  # the panels are his
                return JSONResponse(fn(room), headers=of)
        except (panels.PanelError, queue.ProposalError, worktree.WorktreeError, KeyError, ValueError, OSError) as e:
            return JSONResponse({"error": str(e)}, status_code=404, headers=of)

    # ★ The Plans page (commit 20a): reads only, and everything in them is text, cleaned here
    @api.get("/api/plan_cards")
    def api_plan_cards(request: Request) -> Response:
        return read(request, lambda server: html_render.clean_data(planpage.cards(server.app.session, server.ui.listed(), server.app.live_run,
                                                                              (server.app.cfg.plan_minutes, server.app.cfg.plan_turns))))

    @api.get("/api/idea")  # commit 26c: how his idea read before. ★ Only one of its own earlier texts
    def api_idea(request: Request, commit: str) -> Response:
        def show(server: Server) -> dict:
            try:
                return {"text": idea.earlier(server.app.session, commit)}
            except idea.IdeaError as e:
                raise panels.PanelError(describe.IDEA_REFUSED[e.why]) from None
        return read(request, lambda server: html_render.clean_data(show(server)))

    @api.get("/api/plan_page")
    def api_plan_page(request: Request, plan: str) -> Response:
        return read(request, lambda server: html_render.clean_data(planpage.detail(server.app.session, plan, server.ui.listed(), server.app.live_run,
                                                                               lambda ref: acts.run_cost(server.app, ref))))

    @api.get("/api/plan_file")
    def api_plan_file(request: Request, plan: str, path: str) -> Response:
        return read(request, lambda server: html_render.clean_data(planpage.file_diff(server.app.session, plan, path)))

    @api.get("/api/plan_text")
    def api_plan_text(request: Request, plan: str) -> Response:
        def show(server: Server) -> dict:
            w = planpage.whole(server.app.session, plan)
            return {"ref": w["ref"], "kind": "plan", "html": html_render.note_markdown(w["body"]),
                    "obsidian": obsidian.open_uri(Path(w["path"])) if w["path"] else None}
        return read(request, show)

    @api.get("/api/note")
    def api_note(request: Request, ref: str) -> Response:
        def show(server: Server) -> dict:
            n = panels.note(server.app.session, ref)
            return {"ref": n["ref"], "unchecked": n["unchecked"], "undo": n["undo"], "vault": n["vault"], "rel_path": n["rel_path"],
                    "html": html_render.frontmatter(n["frontmatter"]) + html_render.note_markdown(n["body"]),
                    "obsidian": obsidian.open_uri(Path(n["path"]))}  # ★ the app's own button: by path, never name
        return read(request, show)

    @api.get("/api/checkup")  # commit 22e: as far as it's known; the checkup action asks the rest
    def api_checkup(request: Request) -> Response:
        return read(request, lambda server: html_render.clean_data(checkup.view(checkup.known(server.app.session), ready.rows(server.app.ds))))

    @api.get("/api/versions")  # commit 25a
    def api_versions(request: Request) -> Response:
        return read(request, lambda server: html_render.clean_data(
            versioncontrol.page(server.app.session, server.version_control.settling, server.version_control.busy)))

    @api.get("/api/version_item")  # commit 25b: one line or point of the tree
    def api_versions_item(request: Request) -> Response:
        def show(server: Server) -> dict:
            got = versiontree.item(server.app.session, request.query_params.get("key", ""), server.version_control.settling)
            return html_render.clean_data({"item": got})
        return read(request, show)

    @api.get("/api/newagent")  # commit 23c: what the form offers
    def api_new_agent(request: Request) -> Response:
        return read(request, lambda server: html_render.clean_data(newagent.form(server.app.session)))

    @api.get("/api/newproject")  # commit 26b: the form's words, and what would be made of what he entered. ★ It only looks
    def newproject_(request: Request, name: str = "", place: str = "", frontend: bool = False, idea: bool = False) -> Any:
        return read(request, lambda server: html_render.clean_data({"words": describe.NEW_PROJECT, "most": beginning.IDEA_MAX, **newproject.check(
            name, place, frontend, idea, server.app.registry_path)}))

    @api.get("/api/newagent_check")  # ★ it only looks: the note is written by the agent_new action
    def api_new_agent_check(request: Request) -> Response:
        def show(server: Server) -> dict:
            q = request.query_params
            _asked, wrong, surprises = newagent.check(server.app.session, q.get("name", ""), q.get("good_at", ""), q.getlist("folders"),
                                                      q.getlist("commands"))
            return {"wrong": wrong, "surprises": surprises}
        return read(request, lambda server: html_render.clean_data(show(server)))

    @api.get("/api/graph")
    def api_graph(request: Request) -> Response:
        def show(server: Server) -> dict:
            server.workspace = server.lint_due = True
            return html_render.clean_data(workspace.graph(server.app.session))
        return read(request, show)

    @api.get("/api/transcript")
    def api_transcript(request: Request, agent: str, event: int = 0, row: int = 0, part: str = "") -> Response:
        def show(server: Server) -> dict:
            at = part.split(":")
            back_to = (at[0], at[1], int(at[2])) if len(at) == 3 and at[2].isdigit() else None
            if agent != "claude" and agent not in {r.slug for r in roles.load(server.app.session)}:
                raise ValueError(f"no agent {agent!r}")
            # ★ untrusted text: cleaned here, shown as text by the page
            return html_render.clean_data(workspace.transcript(server.app.session, agent, event, row, back_to))
        return read(request, show)

    @api.post("/api/upload")
    async def api_upload(request: Request) -> Response:
        if not bearer(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        room = house.now
        if (meant := request.headers.get(PROJECT_HEADER)) is not None and unquote(meant) != room.app.session.active:
            return JSONResponse({"error": describe.sent_from(unquote(meant))}, status_code=409)
        return await receive_upload(room, request)

    @api.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        house.now.start()
        await ws.accept()
        try:
            first = await asyncio.wait_for(ws.receive_json(), server.auth_timeout)
            msg = p.parse_client(first)
        except (asyncio.TimeoutError, ValueError, KeyError, WebSocketDisconnect, RuntimeError) as e:
            await _close(ws, 4401, f"authenticate first: {e.__class__.__name__}")
            return
        if not isinstance(msg, p.Auth) or not server.token_ok(msg.token):
            await _close(ws, 4401, "authentication failed")
            return
        house.sockets.add(ws)
        try:
            room = house.now
            await room.greet(ws, await room.attach(ws, msg.take_over))
            while True:
                text = await ws.receive_text()
                try:
                    raw = json.loads(text)
                except ValueError:
                    await ws.send_json(p.Error("not JSON").to_json())
                    continue
                room, meant = house.now, raw.pop("project", None) if isinstance(raw, dict) else None
                try:
                    msg = p.parse_client(raw)
                except p.ProtocolError as e:
                    await ws.send_json(p.Error(str(e)).to_json())
                    if isinstance(raw, dict) and raw.get("v") != p.VERSION:
                        await _close(ws, 4400, "protocol version")
                        return
                    continue
                if meant is not None and meant != room.app.session.active:  # ★ what he did on one project's page never lands in another
                    await ws.send_json(p.Error(describe.sent_from(str(meant)[:80])).to_json())
                    if isinstance(msg, p.Action):
                        await ws.send_json(p.ActionDone(msg.id[:64], msg.name[:64], False, "").to_json())
                    continue
                if room.live is not ws:
                    await ws.send_json(p.Error("This tab is read-only: another tab has the session. Take over to "
                                               "use it here.").to_json())
                    continue
                with activity.mohamed():
                    await _handle(room, ws, msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            house.leave(ws)

    return Guard(api, server)


async def _close(ws: WebSocket, code: int, reason: str) -> None:
    try:
        await ws.close(code=code, reason=reason)
    except Exception:  # noqa: BLE001
        pass


async def _handle(server: Server, ws: WebSocket, msg: p.Message) -> None:
    if isinstance(msg, p.Say) and msg.to != workspace.ORCHESTRATOR:
        # ★ Commit 17b: the orchestrator is the only agent Mohamed talks to. Checked here, not only in the page.
        known = msg.to in {"claude", *(r.slug for r in roles.load(server.app.session))}
        await ws.send_json(p.Error(f"{server.agent_name(msg.to) if known else msg.to[:40]} is view only: talk to it "
                                   "through the orchestrator. Nothing was sent.").to_json())
    elif isinstance(msg, p.Say):
        said = msg.text.strip()
        text, ref = said, None
        if msg.ref is not None:
            try:
                ref = refs.check(msg.ref)
                about = None
                if ref["kind"] == "message":  # ★ an entry of a window, by the server's own id, or an error: never a guess
                    about = workspace.about_entry(server.app.session, ref["id"])
                    if about is None:
                        raise refs.BadReference(f"reference: there's no message {ref['id']} in this session")
                text = refs.framed(said, ref, about) if said else ""
            except refs.BadReference as e:
                await ws.send_json(p.Error(str(e)).to_json())
                return
        if text and not server.say(text, typed=said):
            await ws.send_json(p.Error("Busy: wait for the current reply or command, or press stop.").to_json())
    elif isinstance(msg, p.VersionsSay):  # ★ commit 25a: his own words, from his own page
        if msg.text.strip():
            server.version_control.hear(msg.text)
    elif isinstance(msg, p.VersionsPress):
        try:
            press(server, msg.do, msg.args)
        except ActionRefused as e:
            await ws.send_json(p.Error(str(e)).to_json())
    elif isinstance(msg, p.Command):
        line = msg.line.lstrip()  # ★ its end as he typed it: /plan and /change keep his words to the letter
        if not line.startswith("/"):
            await ws.send_json(p.Error("A command starts with /.").to_json())
        elif not server.command(line):
            await ws.send_json(p.Error("Busy: wait for the current reply or command, or press stop.").to_json())
    elif isinstance(msg, p.ConfirmResponse):
        if not server.ui.answer(msg.id, msg.answer):
            await ws.send_json(p.Error("That question isn't open any more.").to_json())
    elif isinstance(msg, p.Cancel):
        server.ui.cancel()
    elif isinstance(msg, p.Action):
        try:
            line, preset = action_line(server, msg.name, msg.args)
            then = f"/run {_resume_after(server, msg.args['id'])}" if msg.name == "answer_resume" else _start_after(server, msg, preset)
        except ActionRefused as e:
            why = describe.on_page(str(e))
            await ws.send_json(p.Error(why).to_json())
            await ws.send_json(p.ActionDone(msg.id[:64], msg.name[:64], False,
                                            html_render.text(why, "red")).to_json())
            return
        if not server.run_action(msg.id[:64], msg.name, line, preset, capture=msg.name not in LIVE_ACTIONS, then=then):
            await ws.send_json(p.Error("Busy: wait for the current reply or command, or press stop.").to_json())
    elif isinstance(msg, p.ShowDrafts):
        why = server.desk.show_drafts(msg.id)
        if why is not None:
            await ws.send_json(p.Error(why).to_json())
    elif isinstance(msg, p.CardResponse):
        # ★ The only way a card is completed: Mohamed's click, from the tab holding the session (checked above).
        why = server.desk.respond(msg)
        if why is not None:
            await ws.send_json(p.Error(why).to_json())
    elif isinstance(msg, p.Auth):
        await ws.send_json(p.Error("Already authenticated.").to_json())


async def _change_watch(server: Server) -> None:
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, server.check_changes)  # the first look: nothing to announce yet
    while True:
        await asyncio.sleep(server.watch_interval)
        try:
            server.desk.expire_due()
            await loop.run_in_executor(None, server.check_changes)
            await loop.run_in_executor(None, server.ui.meter_moved)
        except Exception:  # noqa: BLE001 - never stop watching over one bad look
            log.exception("change watch failed")


async def _activity_watch(server: Server) -> None:
    loop = asyncio.get_running_loop()
    server.feed_wake = asyncio.Event()
    swept = 0.0
    while True:
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(server.feed_wake.wait(), ACTIVITY_S)
        server.feed_wake.clear()
        try:
            if server.feed and loop.time() - swept > 10:  # a daedalus-mcp or REPL that died mid-action
                swept = loop.time()
                await loop.run_in_executor(None, activity.close_dead)
            await server.push_activity()
            await server.push_agents()
            if server.workspace and server.feed and server.lint_due and not server.linting \
                    and loop.time() - server.lint_at > LINT_S:
                server.lint_due, server.linting, server.lint_at = False, True, loop.time()
                loop.run_in_executor(None, server.lint_now)
        except Exception:  # noqa: BLE001 - never stop watching over one bad look
            log.exception("activity watch failed")


# Panel actions: each one a slash command through the registry ----------------------------------------------

class ActionRefused(ValueError):
    """A panel action that isn't allowed as sent; nothing ran."""


_ID = re.compile(r"^[0-9a-z]{4,40}$")
ACTIONS = ("change", "approve", "reject", "run", "resume", "wt_merge", "discard", "agent_new", "project_new", "answer", "correct", "idea_save", "idea_answer", "idea_look",
           "ask_claude", "undo", "promote", "checked", "fix", "check_lint", "answer_resume", "update", "checkup", "setup", "owns", "takeback", "plan", "planning_again", "planning_stop", "planning_drop", "again", "got_it", "finished", "take_out", "about", "settle", "rework", "ways", "leave", "script")
BESIDE = ("idea_save", "idea_answer", "idea_look", "plan", "planning_again", "planning_stop", "planning_drop", "agent_new", "project_new", "change", "answer", "correct", "ask_claude", "undo", "promote", "takeback", "reject", "checked", "checkup", "got_it", "finished", "take_out", "about", "settle", "rework", "ways", "leave", "script")  # these run while a plan does: an agent may be waiting for one
BESIDE_CARDS = ("answer_question",)
HIS_WORDS = ("plan", "idea_save", "idea_answer", "project_new", "change", "answer", "answer_resume", "correct", "about", "settle", "reject", "again")  # what these say repeats what he wrote
LIVE_ACTIONS = ("run", "resume", "fix", "update", "again")  # their output goes to the chat and the live view, as a typed /run's does
_HANDLED = re.compile(r"^(?:(?:answer|added|way):[0-9a-z]{4,40}|kept:shared:(?:lessons|practices)/[^\0\r\n/]{1,200})\Z")
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,90}$")


def _keys(args: dict, required: set[str], optional: set[str] = frozenset()) -> None:  # type: ignore[assignment]
    missing, extra = required - set(args), set(args) - required - set(optional)
    if missing or extra:
        raise ActionRefused(f"action arguments: missing {sorted(missing)}, unknown {sorted(extra)}")


def _words(text: str) -> str:
    """★ What he typed, line for line: a decision holds exactly what he saw in the field."""
    lines = [" ".join(re.sub(r"[\x00-\x1f\x7f]", " ", ln).split()) if not ln.startswith(("  ", "\t")) else
             re.sub(r"[\x00-\x08\x0a-\x1f\x7f]", "", ln).rstrip() for ln in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _exactly(text: Any, what: str) -> str:
    """★ What he asks Claude for, to the letter. It's refused, never tidied."""
    if not isinstance(text, str) or not text.strip() or len(text) > planning.MAX_WORDS or "\0" in text:
        raise ActionRefused(f"{what}, in at most {planning.MAX_WORDS:,} characters.")
    return text


def _resume_after(server: Server, item: str) -> str:
    """The plan ``answer_resume`` goes on with. ★ The server works it out again: only a plan this answer was all it was stopped for."""
    try:
        ref = waiting.after(server.app.session, item)["resume"]
    except messages.MessageError as e:
        raise ActionRefused(str(e)) from None
    if not ref:
        raise ActionRefused("The plan can't go on with this answer alone, so nothing was saved. Look at the card again.")
    return ref


def _start_after(server: Server, msg: p.Action, preset: tuple[str, str] | None) -> str:
    """★ "Approve and start" (commit 23d) runs exactly the plan it approves, and only when it approves it as it is (``preset``)."""
    if msg.name == "script":  # commit 26a: the last answer it waited for, so it goes on
        ref = waiting.script_goes_on(server.app.session, msg.args["id"])
        return f"/run {ref}" if ref else ""
    if msg.name != "approve" or "picks" not in msg.args or preset is None:
        return ""
    slug, n = plans._parse_rel(queue.get(msg.args["plan"]).rel_path) or ("", 0)
    return f"/run {slug}-v{n}"


PRESSES = {versions.ADD: {"keys"}, versions.OUT: {"keys"}, versions.ASIDE: {"keys"}, versions.PICKUP: {"keys"}, versioning.TRY: {"keys"}, versioning.START: {"keys", "title"}, versioning.STOP: {"keys"},
           versioning.UNDO: {"ref"}, versions.BACK: {"ref"}, versions.COPY: set(), versions.SEND: set(), versions.TIDY: set(), versions.DROP: {"keys"}, "yes": {"id"}, "no": {"id"}}
_KEY = re.compile(r"^(?:(?:plan|fix):[0-9A-Za-z_-]{1,80}|copy:[A-Za-z0-9][A-Za-z0-9_-]{0,90}|step:[0-9a-f]{40}(?:\.\.[0-9a-f]{40})?|github:[0-9a-f]{40})\Z")


def press(server: Server, do: str, args: dict) -> None:
    """★ A button on the Versions page. Which thing, and as he was shown it (``given``); everything else is looked up here."""
    if do not in PRESSES:
        raise ActionRefused(f"no version action {do!r}")
    _keys(args, PRESSES[do], {"given"})
    if "keys" in args and not (isinstance(args["keys"], list) and 1 <= len(args["keys"]) <= 50 and all(isinstance(k, str) and _KEY.match(k) for k in args["keys"])):
        raise ActionRefused("keys: what it's about")
    if "id" in args and not (isinstance(args["id"], str) and _ID.match(args["id"])):
        raise ActionRefused("id: the question")
    if "ref" in args and not (isinstance(args["ref"], str) and re.fullmatch(r"[0-9a-z]{4,40}", args["ref"])):
        raise ActionRefused("ref: which one")
    if not isinstance(args.get("title", ""), str) or len(args.get("title", "")) > 60:
        raise ActionRefused("title: how it starts")
    if not isinstance(args.get("given", ""), str) or len(args.get("given", "")) > 40:
        raise ActionRefused("given: how he was shown it")
    if do in ("yes", "no"):
        server.version_control.answer(args["id"], do == "yes")
        return
    server.version_control.press(do, **{**args, **({"keys": tuple(args["keys"])} if "keys" in args else {})})


def action_line(server: Server, name: str, args: dict) -> tuple[str, tuple[str, str] | None]:
    """The slash command a panel action runs, and the one prompt it answers (the approval tick), if any."""
    if name == "check_lint":
        _keys(args, set())
        return "/lint --code", None
    if name == "checkup":  # commit 22e
        _keys(args, set())
        return "/checkup", None
    if name == "setup":
        _keys(args, {"what"})
        if args["what"] not in (checkup.LOCK, checkup.TOML):
            raise ActionRefused("what: lock or commands")
        return f"/setup {args['what']}", None
    if name == "owns":  # ★ his field, on the checkup: no act runs it
        _keys(args, {"agent", "owns"})
        who, owns = args["agent"], args["owns"]
        if not isinstance(who, str) or not roles.SLUG.fullmatch(who):
            raise ActionRefused("agent: one of this project's")
        if not isinstance(owns, str) or not owns.split() or len(owns) > 1_000 or any(ord(c) < 32 for c in owns):
            raise ActionRefused("Say which files it may write, e.g. src/**")
        return f"/owns {who} {shlex.join(owns.split())}", None
    if name == "approve" and "picks" in args:  # commit 23d: Approve and start, with what he picked
        _keys(args, {"plan", "picks"})
        plan, picks = args["plan"], args["picks"]
        if not isinstance(plan, str) or not _ID.match(plan):
            raise ActionRefused("plan: its id")
        if not isinstance(picks, list) or not all(isinstance(p, int) and not isinstance(p, bool) and 0 < p < 10 for p in picks):
            raise ActionRefused("Pick an answer to each choice first.")  # ★ the page's button waits for it too
        try:
            rec, d = queue.get(plan), panels.plan_detail(server.app.session, plan)
            chosen = plans.picked(server.app.session, plans.view(rec.content, rec.rel_path), picks)
        except (panels.PanelError, queue.ProposalError) as e:
            raise ActionRefused(str(e)) from None
        back = any(o.changes_tasks for _, o in chosen)  # ★ then nothing is approved and nothing runs
        return f"/approve {plan}" + (f" --pick {','.join(map(str, picks))}" if picks else ""), None if back else (d["question"], "y")
    if name == "change":  # commit 23d: his words, for Claude
        _keys(args, {"plan", "text"})
        plan, text = args["plan"], args["text"]
        if not isinstance(plan, str) or not _REF.match(plan):
            raise ActionRefused("plan: a plan reference like <slug>-v<N>")
        return f"/change {plan} {_exactly(text, 'Say what should be different')}", None
    if name == "plan":  # commit 23e: what he wants built
        _keys(args, {"text"})
        return f"/plan {_exactly(args['text'], 'Say what you want to build')}", None
    if name in ("planning_again", "planning_drop"):
        _keys(args, {"id"})
        if not isinstance(args["id"], str) or not _ID.match(args["id"]):
            raise ActionRefused("id: a request's id")
        return f"/planning {name.removeprefix('planning_')} {args['id']}", None
    if name == "planning_stop":
        _keys(args, set(), {"id"})
        return "/planning stop", None
    if name == "approve":
        _keys(args, {"plan", "accept", "new_decisions"})
        plan = args["plan"]
        if not isinstance(plan, str) or not _ID.match(plan):
            raise ActionRefused("plan: its id")
        if args["accept"] is not True:  # ★ the tick: a hand-crafted request can't skip it
            raise ActionRefused("Approve needs the acceptance tick: nothing was approved.")
        try:
            d = panels.plan_detail(server.app.session, plan)
        except (panels.PanelError, queue.ProposalError) as e:
            raise ActionRefused(str(e)) from None
        if args["new_decisions"] != d["new"] or isinstance(args["new_decisions"], bool):
            raise ActionRefused(f"the tick was for {args['new_decisions']!r} new decisions, but the plan has "
                                f"{d['new']}: reload it. Nothing was approved.")
        return f"/approve {plan}", (d["question"], "y")
    if name == "reject":
        _keys(args, {"plan", "reason"})
        plan, reason = args["plan"], args["reason"]
        if not isinstance(plan, str) or not _ID.match(plan):
            raise ActionRefused("plan: its id")
        if not isinstance(reason, str) or not reason.strip() or any(c in reason for c in "\0\r\n"):
            raise ActionRefused("A rejection needs a reason, on one line.")
        return f"/reject {plan} {reason.strip()}", None
    if name in ("run", "resume"):
        _keys(args, {"plan"})
        plan = args["plan"]
        if not isinstance(plan, str) or not _REF.match(plan):
            raise ActionRefused("plan: a plan reference like <slug>-v<N>")
        # ★ the command layer's own rules (planrun.refusal), checked here: a hidden button is not the check
        why = planrun.refusal(server.app.session, plan, resume=name == "resume", cfg=server.app.cfg)
        if why is not None:
            if server.app.live_run is not None and "running in another process" in why:
                why = "a plan run is already running in this session; wait for it, or press Stop"
            raise ActionRefused(why.rstrip(".") + ". Nothing was started.")
        return f"/run {plan}", None
    if name in ("wt_merge", "wt_drop"):
        _keys(args, {"slug"}, {"typed"} if name == "wt_drop" else set())
        slug = args["slug"]
        if not isinstance(slug, str) or not _REF.match(slug):
            raise ActionRefused("slug: which copy")
        if name == "wt_merge":  # ★ the page and the list merge only a finished plan
            run = planruns.for_worktree(server.app.session.active, slug)
            if run is None and fixes.mergeable(server.app.session, fixes.state_of(server.app.session.active, slug)):
                return f"/wt merge {slug}", None
            if run is None or run.closed or run.status != "done":
                raise ActionRefused("That plan isn't finished and waiting to be added. Nothing was added.")
            return f"/wt merge {slug}", None
        rows = {w["slug"]: w for w in panels.worktrees_view(server.app.session)["worktrees"] if w["slug"]}
        w = rows.get(slug)
        if w is None:
            raise ActionRefused(f"There's no copy called {slug} in {server.app.session.active}.")
        if not w["needs_force"]:
            return f"/wt drop {slug}", None
        # ★ unmerged work is thrown away only when the exact branch name was typed; checked here, not only in the page
        typed = args.get("typed")
        if not isinstance(typed, str) or typed.strip() != w["branch"]:
            raise ActionRefused(f"{w['branch']} has work that isn't in your project: type that name exactly to throw it away. "
                                "Nothing was thrown away.")
        return f"/wt drop {slug} --force", None
    if name == "discard":  # commit 20b: a plan's work, thrown away
        _keys(args, {"plan"}, {"typed"})
        try:
            run = planpage.run_of(server.app.session, args["plan"]) if isinstance(args["plan"], str) else None
        except panels.PanelError as e:
            raise ActionRefused(str(e)) from None
        if run is None:
            raise ActionRefused("plan: one that has run")
        # ★ work that isn't in main goes only when the plan's name was typed; checked here, not only on the page
        unsaved = any(c.unsaved for c in closing.copies(server.app.session, run))
        if unsaved and str(args.get("typed", "")).strip() != args["plan"]:
            raise ActionRefused(f"{args['plan']} has work that isn't in your project: type its name exactly to discard it. "
                                "Nothing was discarded.")
        return f"/wt drop {run.wt_slug}" + (" --force" if unsaved else ""), None
    if name == "fix":  # commit 21a: his click, on an idle agent's card
        _keys(args, {"agent"})
        who = args["agent"]
        if not isinstance(who, str) or who not in {r.slug for r in roles.load(server.app.session)}:
            raise ActionRefused("agent: one of this project's")
        try:  # ★ the command's own checks, here too, so why not is said on the card
            fixes.check_can_start(server.app.session, who)
        except fixes.FixError as e:
            raise ActionRefused(f"{str(e)[:1].upper()}{str(e)[1:]}. Nothing was started.") from None
        return f"/fix {who}", None
    if name == "update":  # commit 22c: his click, on a finished plan that conflicts with main
        _keys(args, {"plan"})
        plan = args["plan"]
        if not isinstance(plan, str) or not _REF.match(plan):
            raise ActionRefused("plan: a plan reference like <slug>-v<N>")
        try:  # ★ the command's own checks, here too
            run = uptodate.find(server.app.session, plan)
            if uptodate.paused(run) is None:
                uptodate.check_can_start(server.app.session, run)
        except uptodate.UpdateError as e:
            raise ActionRefused(f"{describe.sentence(e)} Nothing was started.") from None
        return f"/update {plan}", None
    if name == "agent_new":  # commit 23c: his form on the graph; the command writes the note
        _keys(args, {"name", "good_at", "folders", "commands", "seen"})
        asked, wrong, surprises = newagent.check(server.app.session, args["name"], args["good_at"], args["folders"], args["commands"])
        if wrong:
            raise ActionRefused(" ".join(wrong))
        if new := newagent.unseen(surprises, args["seen"]):  # ★ he adds it knowing this, or not at all
            raise ActionRefused(" ".join(new))
        return "/agent new " + shlex.join([asked.name, asked.good_at, "--owns", *asked.owns, "--run", *asked.can_run]), None
    if name == "project_new":  # commit 26b: his form in the project menu; the command makes it, or nothing
        _keys(args, {"name", "place", "idea", "frontend"})
        if not all(isinstance(args[k], str) for k in ("name", "place", "idea")) or not isinstance(args["frontend"], bool):
            raise ActionRefused("name, place and idea are text; frontend: true or false")
        if len(args["idea"]) > beginning.IDEA_MAX:
            raise ActionRefused(describe.NEW_PROJECT["too_long"])
        seen = newproject.check(args["name"], args["place"], args["frontend"], bool(args["idea"].strip()), server.app.registry_path)
        if seen["wrong"]:
            raise ActionRefused(seen["wrong"])
        return newproject.line(seen["name"], args["place"].strip() or seen["place"], args["idea"], args["frontend"]), None
    if name == "idea_save":  # ★ commit 26c: his own text, to the letter, and only from this page
        _keys(args, {"text", "was"})
        if not isinstance(args["text"], str) or not isinstance(args["was"], str) or not re.fullmatch(r"(?:[0-9a-f]{64})?", args["was"]):
            raise ActionRefused("text: your idea; was: the one you were shown")
        if len(args["text"]) > beginning.IDEA_MAX:
            raise ActionRefused(describe.IDEA_REFUSED["too_long"])
        return f"/idea --save {args['was']}\n{args['text']}", None
    if name == "idea_answer":
        _keys(args, {"id", "text"})
        if not isinstance(args["id"], str) or not _ID.match(args["id"]) or not isinstance(args["text"], str):
            raise ActionRefused("id: which one; text: what you decide")
        if not _words(args["text"]):
            raise ActionRefused("Write something first.")
        return f"/idea --answer {args['id']}\n{_words(args['text'])}", None
    if name == "idea_look":
        _keys(args, set())
        return "/idea --look", None
    if name == "again":  # commit 24.0: what he asked, when the answer was cut off
        _keys(args, {"id"}, {"drop"})
        if not isinstance(args["id"], str) or not _ID.match(args["id"]) or not isinstance(args.get("drop", False), bool):
            raise ActionRefused("id: the message that waits")
        return f"/again {args['id']}{' drop' if args.get('drop') else ''}", None
    if name == "script":  # commit 26a: whether a package may run its own program
        _keys(args, {"id", "say"})
        if not isinstance(args["id"], str) or not _ID.match(args["id"]) or args["say"] not in ("yes", "no"):
            raise ActionRefused("id: the package; say: yes or no")
        return f"/script {args['id']} {args['say']}", None
    if name in ("ask_claude", "undo", "promote"):  # commit 19c: on an item, or on a note an agent wrote
        _keys(args, {"id"})
        if not isinstance(args["id"], str) or not _ID.match(args["id"]):
            raise ActionRefused("id: what it's about")
        return f"/{'claude' if name == 'ask_claude' else name} {args['id']}", None
    if name == "takeback":  # commit 23.0: a lesson or practice he kept
        _keys(args, {"ref"})
        if not isinstance(args["ref"], str) or not re.fullmatch(r"shared:(lessons|practices)/[^\0\r\n/]{1,200}", args["ref"]):
            raise ActionRefused("ref: a lesson or practice you kept")
        return f"/takeback {shlex.quote(args['ref'])}", None
    if name == "got_it":  # commit 24a: what was handled for him, exactly the rows he was shown
        _keys(args, {"what"})
        what = args["what"]
        if not isinstance(what, list) or not 1 <= len(what) <= 1_000 or not all(isinstance(w, str) and _HANDLED.match(w) for w in what):
            raise ActionRefused("what: the rows he was shown")
        return f"/gotit {shlex.join(what)}", None
    if name == "finished":  # commit 25a: his switch on the Versions page
        _keys(args, {"value"})
        if args["value"] not in versions.SETTINGS["finished"]:
            raise ActionRefused("value: add or ask")
        return f"/finished {args['value']}", None
    if name == "ways":  # commit 25c: his switch under Decisions
        _keys(args, {"value"})
        if args["value"] not in versions.SETTINGS["ways"]:
            raise ActionRefused("value: handle or ask")
        return f"/ways {args['value']}", None
    if name in ("settle", "rework"):  # commit 25c: his own words are the answer; or one of the ways to go on he was shown
        _keys(args, {"id"} if name == "settle" else {"id", "option"})
        if not isinstance(args["id"], str) or not _ID.match(args["id"]):
            raise ActionRefused("id: what it's about")
        if name == "rework" and (not isinstance(args["option"], int) or isinstance(args["option"], bool) or not 1 <= args["option"] <= items.MAX_OPTIONS):
            raise ActionRefused("option: one of those you were shown")
        return f"/{name} {args['id']}" + (f" {args['option']}" if name == "rework" else ""), None
    if name == "leave":  # commit 25e: a plan that got stuck stays as it is
        _keys(args, {"id"})
        if not isinstance(args["id"], str) or not _ID.match(args["id"]) or not items.exists(args["id"]) or items.get(args["id"]).kind != items.FAILED:
            raise ActionRefused("id: a plan that got stuck")
        return f"/about {args['id']} {describe.LEAVE_PLAN}", None
    if name == "take_out":  # commit 25a: something that was added on his standing instruction, from "Handled for you"
        _keys(args, {"id"})
        if not isinstance(args["id"], str) or not _ID.match(args["id"]):
            raise ActionRefused("id: what was added")
        return f"/version undo {args['id']}", None
    if name == "checked":  # commit 21: the note in the drawer, as he was shown it
        _keys(args, {"ref", "seen"})
        ref, seen = args["ref"], args["seen"]
        if not isinstance(ref, str) or ref.startswith("-") or not re.fullmatch(r"[^\0\r\n]{1,300}", ref):
            raise ActionRefused("ref: a note")
        if not isinstance(seen, str) or not re.fullmatch(r"[0-9a-f]{12}", seen):
            raise ActionRefused("seen: which text he was shown")
        return f"/checked {shlex.join([ref, seen])}", None
    if name in ("answer", "answer_resume", "correct", "about"):  # commit 19b: an item in his list, or an answer given without him
        _keys(args, {"id", "text"})
        text = _words(str(args["text"]))
        if not isinstance(args["id"], str) or not _ID.match(args["id"]) or not isinstance(args["text"], str):
            raise ActionRefused("id: what it answers; text: the answer")
        if not text:
            raise ActionRefused("Write something first.")
        if name == "answer_resume":  # ★ two of his commands, on one press: the second only if the first went through
            return f"/answer {args['id']} {text}", None
        return f"/{name} {args['id']} {text}", None
    raise ActionRefused(f"no panel action {name!r}")


# Uploads: streamed to disk, refused the moment they pass the limit ------------------------------------------

class UploadRefused(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def upload_name(raw: str) -> str:
    """★ The client's filename is never a path: its basename only, and never empty, dots only, or with a control
    character. (/add then names the note from its title, as for any file.)"""
    base = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not base.strip() or set(base) <= {"."}:
        raise UploadRefused(f"{raw!r} isn't a file name")
    if any(ord(c) < 32 or ord(c) == 127 for c in base):
        raise UploadRefused(f"{raw!r}: a file name can't hold control characters")
    if len(base.encode("utf-8")) > 255:
        raise UploadRefused("the file name is longer than 255 bytes")
    return base


def _too_big(limit: int) -> JSONResponse:
    return JSONResponse({"error": f"the file is larger than {limit // 1024 // 1024} MB, /add's limit"},
                        status_code=413)


async def receive_upload(server: Server, request: Request) -> Response:
    """Stream one multipart file to a private temp folder, counting bytes as they arrive, then run /add on it."""
    limit = server.upload_max_bytes
    ctype, opts = parse_options_header(request.headers.get("content-type", ""))
    if ctype != b"multipart/form-data" or not opts.get(b"boundary"):
        return JSONResponse({"error": "an upload is multipart/form-data with one file"}, status_code=400)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit + UPLOAD_OVERHEAD:
        return _too_big(limit)  # refused before reading a byte
    if server.upload_root is not None:
        server.upload_root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="daedalus-upload-", dir=server.upload_root))
    st: dict[str, Any] = {"field": b"", "value": b"", "headers": {}, "fh": None, "name": None, "files": 0,
                          "bytes": 0, "error": None}

    def on_part_begin() -> None:
        st["headers"] = {}

    def on_header_field(data: bytes, start: int, end: int) -> None:
        st["field"] += data[start:end]

    def on_header_value(data: bytes, start: int, end: int) -> None:
        st["value"] += data[start:end]

    def on_header_end() -> None:
        st["headers"][st["field"].lower()] = st["value"]
        st["field"], st["value"] = b"", b""

    def on_headers_finished() -> None:
        _, disp = parse_options_header(st["headers"].get(b"content-disposition", b""))
        if b"filename" not in disp:
            return  # a plain form field: ignored
        st["files"] += 1
        if st["files"] > 1:
            st["error"] = UploadRefused("one file per upload: the page sends several one at a time")
            return
        try:
            st["name"] = disp[b"filename"].decode("utf-8")
        except UnicodeDecodeError:
            st["error"] = UploadRefused("the file name isn't UTF-8")
            return
        st["fh"] = open(tmp / ".upload", "wb")  # noqa: SIM115 - closed at the part's end, or below

    def on_part_data(data: bytes, start: int, end: int) -> None:
        if st["fh"] is None or st["error"] is not None:
            return
        st["bytes"] += end - start
        if st["bytes"] > limit:  # ★ refused while streaming, never after buffering the body
            st["error"] = UploadRefused("too big", 413)
            return
        st["fh"].write(data[start:end])

    def on_part_end() -> None:
        if st["fh"] is not None:
            st["fh"].close()
            st["fh"] = None

    parser = MultipartParser(opts[b"boundary"], {
        "on_part_begin": on_part_begin, "on_header_field": on_header_field, "on_header_value": on_header_value,
        "on_header_end": on_header_end, "on_headers_finished": on_headers_finished, "on_part_data": on_part_data,
        "on_part_end": on_part_end})
    started = False
    try:
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > limit + UPLOAD_OVERHEAD:
                return _too_big(limit)
            try:
                parser.write(chunk)
            except ValueError:  # python-multipart's parse errors
                return JSONResponse({"error": "a malformed multipart body"}, status_code=400)
            if st["error"] is not None:
                break
        if st["error"] is not None:
            e = st["error"]
            return _too_big(limit) if e.status == 413 else JSONResponse({"error": str(e)}, status_code=e.status)
        try:
            parser.finalize()
        except ValueError:
            return JSONResponse({"error": "a malformed multipart body"}, status_code=400)
        if st["name"] is None:
            return JSONResponse({"error": "no file in the upload"}, status_code=400)
        try:
            name = upload_name(st["name"])
        except UploadRefused as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        path = tmp / name
        os.replace(tmp / ".upload", path)
        line = "/add " + shlex.quote(str(path))  # ★ the same command the input box runs
        started = server.run_job(lambda: commands.dispatch(server.app, line, server.registry),
                                 lambda _r: shutil.rmtree(tmp, ignore_errors=True))
        if not started:
            return JSONResponse({"error": "Busy: wait for the current reply or command."}, status_code=409)
        worker = server.worker
        if worker is not None:
            await asyncio.get_running_loop().run_in_executor(None, worker.join)
        return JSONResponse({"ok": True, "name": name})
    finally:
        if st["fh"] is not None:
            st["fh"].close()
        if not started:
            shutil.rmtree(tmp, ignore_errors=True)


async def _idle_watch(server: Server) -> None:
    while True:
        await asyncio.sleep(IDLE_CHECK_S)
        if server.check_idle():
            return


# One server per user: the lock file ----------------------------------------------------------------

def lock_path() -> Path:
    return queue.STATE_ROOT / "ui.lock"


def take_lock() -> tuple[int | None, dict | None]:
    """(our fd, None) if no other server runs; (None, its record) if one does. The record holds its URL."""
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        try:
            record = json.loads(os.pread(fd, 65536, 0).decode() or "{}")
        except ValueError:
            record = {}
        os.close(fd)
        return None, record
    return fd, None


def write_lock(fd: int, record: dict) -> None:
    os.ftruncate(fd, 0)
    os.pwrite(fd, json.dumps(record).encode(), 0)
    os.fchmod(fd, 0o600)


def release_lock(fd: int) -> None:
    try:
        os.ftruncate(fd, 0)
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


# The entry point -----------------------------------------------------------------------------------

def setup_logging() -> Callable[[], None]:
    path = queue.STATE_ROOT / "ui.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger("daedalus")
    before = (logger.level, logger.propagate)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    def undo() -> None:
        logger.removeHandler(handler)
        handler.close()
        logger.setLevel(before[0])
        logger.propagate = before[1]

    return undo


def main(argv: list[str] | None = None, *, transport=None, open_browser: Callable[[str], Any] = webbrowser.open,
         out: Callable[[str], None] | None = None, serve: Callable[..., None] | None = None) -> int:
    out = out or (lambda s: print(s, flush=True))  # flushed: the URL shows at once, even into a pipe or a file
    parser = argparse.ArgumentParser(prog="daedalus ui", description="The Daedalus browser UI.")
    parser.add_argument("project", nargs="?", help="make this the active project first")
    parser.add_argument("--idle-minutes", type=int, help="exit after this long with no tab (default 30)")
    parser.add_argument("--no-browser", action="store_true", help="print the URL; don't open it")
    parser.add_argument("--registry", help=argparse.SUPPRESS)
    parser.add_argument("--state", help=argparse.SUPPRESS)
    parser.add_argument("--config", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if firsttime.no_project(args.registry):
        out(describe.FIRST_PROJECT)
        return 1
    try:
        if args.project:
            set_active(args.project, args.registry, args.state)
        session = load_session(args.registry, args.state)
        cfg: Config = load_config(args.config)
    except (StateError, RegistryError, ConfigError) as e:
        out(f"error: {e}")
        return 1
    if args.idle_minutes is not None and args.idle_minutes < 1:
        out("error: --idle-minutes must be at least 1")
        return 1
    key = secrets.get_key("deepseek")  # ★ without one the page opens all the same, and says what's missing (app.ready)

    fd, running = take_lock()
    if fd is None:
        url = (running or {}).get("url")
        if not url:
            out(f"error: another daedalus ui holds {lock_path()}, but its URL isn't readable")
            return 1
        out(f"daedalus ui is already running (pid {running.get('pid')}): {url}")
        if not args.no_browser:
            open_browser(url)
        return 0

    undo_logging = setup_logging()
    activity.startup()
    startup.reconcile()
    ds = DeepSeek(key, transport=transport, find=secrets.get_key)
    sock = loopback_socket()
    try:
        port = sock.getsockname()[1]
        token = _stdlib_secrets.token_urlsafe(32)  # 32 bytes from secrets
        url = f"http://{HOST}:{port}/#t={token}"
        write_lock(fd, {"pid": os.getpid(), "port": port, "url": url})
        server = Server(lambda ui: App(session, cfg, ds, ui, registry_path=args.registry, state_path=args.state),
                        token=token, port=port, idle_minutes=args.idle_minutes or cfg.ui_idle_minutes)
        server.app.reconcile_plan_runs()
        for note in cfg.notes:
            server.ui.notice(note, "warn")
        ready.start(ds, server.wake_feed)
        if key is None:
            out(secrets.missing_key_message("deepseek"))
        log.info("ui session %s started on %s:%s, project %s", server.app.session_id, HOST, port, session.active)
        out(f"daedalus ui · {session.active} · {url}")
        out("Ctrl-C stops it; it also stops after "
            f"{server.idle_s // 60} minutes with no tab open.")
        if not args.no_browser:
            threading.Timer(0.4, open_browser, [url]).start()
        (serve or _serve)(create_app(server), sock, server)
        log.info("ui session %s ended: %s", server.app.session_id, server.exit_reason or "stopped")
        return 0
    finally:
        sock.close()
        ds.close()
        release_lock(fd)
        undo_logging()


def _serve(asgi: Any, sock: socket.socket, server: Server) -> None:
    import uvicorn

    config = uvicorn.Config(asgi, host=HOST, port=sock.getsockname()[1], log_level="warning", lifespan="on",
                            access_log=False, proxy_headers=False, server_header=False, date_header=False)
    userver = uvicorn.Server(config)
    server.on_exit = lambda: setattr(userver, "should_exit", True)
    server.run_job(lambda: None)  # finished work that was cut off before it went in (``add_finished``)
    with contextlib.suppress(KeyboardInterrupt):  # uvicorn has closed everything by then, and sends the Ctrl-C on
        userver.run(sockets=[sock])
