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

One live session per server: a second tab is read-only until it takes over, which closes the first tab's socket.
With no tab connected for ``ui_idle_minutes`` (30), and nothing running, the server exits. One server per user:
a second ``daedalus ui`` finds the first through ``ui.lock`` in the state directory and opens its URL.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hmac
import json
import logging
import os
import re
import secrets as _stdlib_secrets
import socket
import threading
import time
import webbrowser
from collections import deque
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

from daedalus import secrets
from daedalus.app import commands, frontend
from daedalus.app.state import App
from daedalus.core import queue
from daedalus.core.registry import SHARED_NAME, RegistryError, load_registry
from daedalus.core.state import StateError, load_session, set_active
from daedalus.terminal import ledger
from daedalus.terminal.agent import Events, ToolOutcome, tool_label
from daedalus.terminal.config import Config, ConfigError, load_config
from daedalus.terminal.deepseek import DeepSeek, Reply
from daedalus.terminal.meter import Reading, render, render_session, session_meter, session_snapshot

from . import protocol as p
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
STATIC_NAME = re.compile(r"^[a-z0-9_-]+\.(js|css|html|svg)$")
USER_CSS = Path("~/.config/daedalus/ui.css")
AUTH_TIMEOUT_S = 2.0
IDLE_CHECK_S = 15.0
TRANSCRIPT = 2000  # settled events kept for a tab that takes over
RUN_TAIL_LINES = 12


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

    def __init__(self, ui: "WebUI") -> None:
        self.ui = ui
        self.base = ledger.totals(session_id=ui.server.app.session_id)
        self.today_before = ledger.spent(since_utc=ledger.start_of_day(ledger.utc_now()))

    def call_start(self) -> None:
        # The session's totals before this call: the live call is added on top (meter.session_meter), never
        # counted twice and never counted here.
        self.base = ledger.totals(session_id=self.ui.server.app.session_id)
        self.today_before = ledger.spent(since_utc=ledger.start_of_day(ledger.utc_now()))

    def delta(self, kind: str, text: str) -> None:
        self.ui.check_cancel()  # ★ raised inside the stream: the call is still metered, as an estimate
        if kind in ("content", "reasoning") and text:
            self.ui.send(p.Token(kind, text))

    def reading(self, reading: Reading) -> None:
        self.ui.send(p.Usage(reading.estimated, reading.input_tokens, reading.cached_tokens, reading.output_tokens,
                             reading.reasoning_tokens, reading.call_usd, render(reading)))
        self.ui.send_meter(session_meter(self.ui.server.app.cfg, self.base, self.today_before, reading))

    def call_done(self, reply: Reply, reading: Reading) -> None:
        self.ui.send(p.MessageDone(html_render.markdown(reply.content) if reply.content.strip() else "",
                                   reading.reasoning_tokens))

    def tool(self, outcome: ToolOutcome) -> None:
        label = tool_label(outcome.name, outcome.args)
        out: list[str] = []
        if outcome.ok and outcome.name == "run" and outcome.result:
            r = outcome.result
            detail = ("timed out" if r.get("timed_out") else f"exit {r.get('exit_code')}") + \
                f" in {r.get('duration_s', 0):.2f} s, sandboxed"
            out = (r.get("stdout_tail") or "").rstrip("\n").splitlines()[-RUN_TAIL_LINES:]
            ok = r.get("exit_code") == 0 and not r.get("timed_out")
        elif outcome.ok:
            detail, ok = "", True
        else:
            detail, ok = (outcome.text.splitlines()[0] if outcome.text else "refused"), False
        self.ui.send(p.ToolCall(label, ok, detail, out))

    def schema_errors(self, ref: str, errors: list[str]) -> None:
        self.ui.notice("\n".join([f"⚠ {ref} breaks the schema:", *(f"  - {e}" for e in errors)]), "warn")

    def stopped(self, message: str) -> None:
        self.ui.notice(message, "warn")

    def asked(self, result: dict[str, Any]) -> None:
        lines = [f"? {result.get('question', '')}",
                 f"  {result['category']} · {result['vault']}:{result['rel_path']} · proposal {result['id']}",
                 *(f"  {n}. {o}" for n, o in enumerate(result.get("options", []), 1)),
                 f"  Answer with /answer {result['id']} <number>, or /answer {result['id']} \"your own answer\". "
                 "The agent waits."]
        self.ui.notice("\n".join(lines), "info")


class WebUI:
    """``frontend.Frontend`` for the browser. Called from the worker thread; every event crosses to the server's
    event loop, which sends it to the live tab."""

    def __init__(self, server: "Server") -> None:
        self.server = server
        self.cancelled = threading.Event()
        self._lock = threading.Lock()
        self.pending: dict[str, Any] | None = None  # the open confirm: id, prompt, choices, event, answer

    def send(self, msg: p.Message) -> None:
        self.server.post(msg.to_json())

    def send_meter(self, m) -> None:
        self.send(p.Meter(m.input_tokens, m.output_tokens, m.approx, m.session_usd, m.session_cap, m.today_usd,
                          m.daily_cap, m.period, render_session(m)))

    def notice(self, text: str, level: str = "info") -> None:
        self.send(p.Notice(html_render.text(text, {"warn": "yellow"}.get(level, "")), level))

    # emit, confirm, stream
    def emit(self, event: frontend.Event) -> None:
        self.send(p.Notice(html_render.event(event)))

    def confirm(self, prompt: str, choices: tuple[str, ...] = ()) -> str:
        rid = queue.new_id()
        done = threading.Event()
        with self._lock:
            if self.server.closing:
                raise EOFError("the server is stopping")
            self.pending = {"id": rid, "prompt": prompt, "choices": list(choices), "done": done, "answer": None}
        self.send(p.ConfirmRequest(rid, prompt, list(choices)))
        while not done.wait(0.1):
            if self.server.closing:
                break
        with self._lock:
            answer = self.pending["answer"] if self.pending and self.pending["id"] == rid else None
            self.pending = None
        self.send(p.ConfirmDone(rid))
        if answer is None:
            raise EOFError("no answer")  # every caller reads this as "no"
        return answer

    def stream(self) -> Events:
        return WebEvents(self)

    # From the socket
    def answer(self, rid: str, text: str) -> bool:
        with self._lock:
            if self.pending is None or self.pending["id"] != rid:
                return False
            self.pending["answer"] = text
            self.pending["done"].set()
            return True

    def decline(self) -> None:
        with self._lock:
            if self.pending is not None:
                self.pending["done"].set()

    def cancel(self) -> None:
        """Stop the streaming reply (at its next chunk) and decline an open prompt."""
        self.cancelled.set()
        self.decline()

    def check_cancel(self) -> None:
        if self.cancelled.is_set():
            raise frontend.Cancelled()

    def waiting(self) -> bool:
        return self.pending is not None

    def pending_request(self) -> p.ConfirmRequest | None:
        with self._lock:
            if self.pending is None:
                return None
            return p.ConfirmRequest(self.pending["id"], self.pending["prompt"], list(self.pending["choices"]))


# The server's state ----------------------------------------------------------------------------------

class Server:
    """One browser session: the App (state, conversation), the live tab, the worker running a reply or a command,
    and the idle clock."""

    def __init__(self, make_app: Callable[[WebUI], App], *, token: str, port: int, idle_minutes: int = 30,
                 clock: Callable[[], float] = time.monotonic, user_css: Path | None = None,
                 auth_timeout: float = AUTH_TIMEOUT_S, registry: dict | None = None) -> None:
        self.token = token
        self.port = port
        self.idle_s = idle_minutes * 60
        self.clock = clock
        self.user_css = Path(os.path.expanduser(user_css or USER_CSS))
        self.auth_timeout = auth_timeout
        self.registry = commands.REGISTRY if registry is None else registry  # ★ the one registry
        self.ui = WebUI(self)
        self.app = make_app(self.ui)
        self.live: WebSocket | None = None
        self.tabs: set[WebSocket] = set()
        self.last_active = clock()
        self.worker: threading.Thread | None = None
        self.busy = False
        self.closing = False
        self.exit_reason: str | None = None
        self.on_exit: Callable[[], None] = lambda: None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.outbox: asyncio.Queue | None = None
        self.sender: asyncio.Task | None = None
        self.early: list[dict] = []  # events posted before the loop started (startup notices)
        self.transcript: deque[dict] = deque(maxlen=TRANSCRIPT)
        self._job_lock = threading.Lock()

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
            if msg["type"] in ("notice", "message_done", "tool_call", "error"):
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
        try:
            names = sorted(load_registry(self.app.registry_path).projects)
        except RegistryError:
            names = [s.active]
        projects = [{"name": n, "active": n == s.active, "pulled": n in s.pulled} for n in names]
        m = session_snapshot(self.app.cfg, self.app.session_id)
        meter = {**{k: getattr(m, k) for k in ("input_tokens", "output_tokens", "approx", "session_usd",
                                               "session_cap", "today_usd", "daily_cap", "period")},
                 "text": render_session(m)}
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

    def detach(self, ws: WebSocket) -> None:
        self.tabs.discard(ws)
        if self.live is ws:
            self.live = None
        self.last_active = self.clock()

    # Work: one reply or command at a time, in a worker thread
    def run_job(self, fn: Callable[[], Any], after: Callable[[Any], None] | None = None) -> bool:
        with self._job_lock:
            if self.busy or self.closing:
                return False
            self.busy = True
        self.ui.cancelled.clear()
        self.ui.send(p.Status(True))

        def work() -> None:
            result = None
            try:
                result = fn()
            except Exception as e:  # noqa: BLE001 - shown, never a crash
                log.exception("job failed")
                self.ui.send(p.Error(f"{type(e).__name__}: {e}"))
            finally:
                try:
                    self.ui.send_meter(session_snapshot(self.app.cfg, self.app.session_id))
                    self.post(self.hello("live"))
                finally:
                    self.busy = False
                    self.last_active = self.clock()
                    self.ui.send(p.Status(False))
            if after is not None:
                after(result)

        self.worker = threading.Thread(target=work, name="daedalus-ui-job", daemon=True)
        self.worker.start()
        return True

    def say(self, text: str) -> bool:
        return self.run_job(lambda: self.app.ask(text))

    def command(self, line: str) -> bool:
        def after(result: Any) -> None:
            if result == "quit":
                self.ui.notice("The session ended. The server is stopping; you can close this tab.", "ended")
                self.request_exit("ended")

        return self.run_job(lambda: commands.dispatch(self.app, line, self.registry), after)

    # Idle and exit
    def idle_due(self) -> bool:
        working = self.busy and not self.ui.waiting()  # a run waiting on a prompt nobody can see is idle
        return not self.tabs and not working and self.clock() - self.last_active >= self.idle_s

    def check_idle(self) -> bool:
        if self.idle_due():
            self.request_exit("idle")
            return True
        return False

    def request_exit(self, reason: str) -> None:
        if self.exit_reason is None:
            self.exit_reason = reason
            log.info("exit requested: %s", reason)
        self.on_exit()

    def shutdown_work(self, timeout: float = 15.0) -> None:
        """Stop what's running the way a REPL exit does: the streaming call is cut (metered as an estimate), an open
        prompt is declined, and a plan run or goal stops as interrupted, to resume later."""
        self.closing = True
        self.ui.cancel()
        w = self.worker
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

    @asynccontextmanager
    async def lifespan(_app):
        server.start()
        idle = asyncio.get_running_loop().create_task(_idle_watch(server))
        try:
            yield
        finally:
            idle.cancel()
            await asyncio.get_running_loop().run_in_executor(None, server.shutdown_work)

    api = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def bearer(request: Request) -> bool:
        auth = request.headers.get("authorization", "")
        return auth.startswith("Bearer ") and server.token_ok(auth[len("Bearer "):])

    @api.get("/")
    async def index() -> Response:
        return FileResponse(STATIC / "index.html", media_type="text/html")

    @api.get("/static/{name}")
    async def static(name: str) -> Response:
        path = STATIC / name
        if not STATIC_NAME.match(name) or not path.is_file():
            return Response("not found", status_code=404, media_type="text/plain")
        kind = {"js": "text/javascript", "css": "text/css", "html": "text/html", "svg": "image/svg+xml"}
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
        return JSONResponse(server.hello("readonly" if server.live is not None else "live"))

    @api.post("/api/shutdown")
    async def api_shutdown(request: Request) -> Response:
        if not bearer(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        server.request_exit("shutdown")
        return JSONResponse({"ok": True})

    @api.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        server.start()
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
        role = await server.attach(ws, msg.take_over)
        try:
            await ws.send_json(server.hello(role))
            if role == "live":
                for old in list(server.transcript):
                    await ws.send_json(old)
                await ws.send_json(p.Status(server.busy).to_json())
                req = server.ui.pending_request()
                if req is not None:
                    await ws.send_json(req.to_json())
            while True:
                text = await ws.receive_text()
                try:
                    raw = json.loads(text)
                except ValueError:
                    await ws.send_json(p.Error("not JSON").to_json())
                    continue
                try:
                    msg = p.parse_client(raw)
                except p.ProtocolError as e:
                    await ws.send_json(p.Error(str(e)).to_json())
                    if isinstance(raw, dict) and raw.get("v") != p.VERSION:
                        await _close(ws, 4400, "protocol version")
                        return
                    continue
                if server.live is not ws:
                    await ws.send_json(p.Error("This tab is read-only: another tab has the session. Take over to "
                                               "use it here.").to_json())
                    continue
                await _handle(server, ws, msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            server.detach(ws)

    return Guard(api, server)


async def _close(ws: WebSocket, code: int, reason: str) -> None:
    try:
        await ws.close(code=code, reason=reason)
    except Exception:  # noqa: BLE001
        pass


async def _handle(server: Server, ws: WebSocket, msg: p.Message) -> None:
    if isinstance(msg, p.Say):
        text = msg.text.strip()
        if text and not server.say(text):
            await ws.send_json(p.Error("Busy: wait for the current reply or command, or press stop.").to_json())
    elif isinstance(msg, p.Command):
        line = msg.line.strip()
        if not line.startswith("/"):
            await ws.send_json(p.Error("A command starts with /.").to_json())
        elif not server.command(line):
            await ws.send_json(p.Error("Busy: wait for the current reply or command, or press stop.").to_json())
    elif isinstance(msg, p.ConfirmResponse):
        if not server.ui.answer(msg.id, msg.answer):
            await ws.send_json(p.Error("That question isn't open any more.").to_json())
    elif isinstance(msg, p.Cancel):
        server.ui.cancel()
    elif isinstance(msg, p.Auth):
        await ws.send_json(p.Error("Already authenticated.").to_json())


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
    key = secrets.get_key("deepseek")
    if key is None:
        out(secrets.missing_key_message("deepseek"))
        return 1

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
    ds = DeepSeek(key, transport=transport)
    sock = loopback_socket()
    try:
        port = sock.getsockname()[1]
        token = _stdlib_secrets.token_urlsafe(32)  # 32 bytes from secrets
        url = f"http://{HOST}:{port}/#t={token}"
        write_lock(fd, {"pid": os.getpid(), "port": port, "url": url})
        server = Server(lambda ui: App(session, cfg, ds, ui, registry_path=args.registry, state_path=args.state),
                        token=token, port=port, idle_minutes=args.idle_minutes or cfg.ui_idle_minutes)
        server.app.reconcile_plan_runs()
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
    userver.run(sockets=[sock])
