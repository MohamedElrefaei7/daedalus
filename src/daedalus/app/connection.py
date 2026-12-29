"""What Claude can reach while it plans (commit 23e): six tools, over HTTP on 127.0.0.1, for one conversation, gone when that ends.

★ These six are all there is. Approving, starting, merging, writing a note, a shell: none of them has a tool here, so none can be asked for. The
address answers only with the token made for this conversation, and only to a request that comes from no web page."""

from __future__ import annotations

import functools
import hmac
import json
import logging
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from daedalus import toolset
from daedalus.core import activity
from daedalus.terminal import claude

from . import describe

if TYPE_CHECKING:
    from .planner import Talk

log = logging.getLogger("daedalus.planning")

HOST, PATH = "127.0.0.1", "/mcp"
MOST_CHARS = 250_000  # of one result; Claude Code would write a longer one to a file it can't read here
START_S = 15.0


class Connection:
    def __init__(self, talk: "Talk") -> None:
        import uvicorn

        self.token = secrets.token_urlsafe(32)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind((HOST, 0))
        self.port = self.sock.getsockname()[1]
        app = _Guard(tools(talk).http_app(path=PATH, stateless_http=True, json_response=True), self.token, self.port)
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, lifespan="on", proxy_headers=False, server_header=False,
                                                    date_header=False, timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, name="daedalus-planning-tools", daemon=True)
        self.thread.start()
        until = time.monotonic() + START_S
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > until:
                self.close()
                raise claude.ClaudeStopped("ended", "Daedalus couldn't open the connection for Claude")
            time.sleep(0.01)

    def write_config(self, path: Path) -> None:
        """For ``--mcp-config``. ★ The token is in a file only he can read, never on a command line."""
        path.touch(mode=0o600)
        path.write_text(json.dumps({"mcpServers": {claude.SERVER: {
            "type": "http", "url": f"http://{HOST}:{self.port}{PATH}", "headers": {"Authorization": f"Bearer {self.token}"}, "timeout": claude.TOOL_MS}}}))

    def close(self) -> None:
        self.server.should_exit = True
        self.thread.join(5)
        self.sock.close()


class _Guard:
    """★ Only this conversation's Claude: its token, our own address, and never a page's request."""

    def __init__(self, app: Any, token: str, port: int) -> None:
        self.app, self.token, self.hosts = app, f"Bearer {token}".encode(), {f"{HOST}:{port}".encode()}

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            head = dict(scope["headers"])
            if scope["path"] != PATH or head.get(b"host") not in self.hosts or b"origin" in head or not hmac.compare_digest(head.get(b"authorization", b""), self.token):
                await send({"type": "http.response.start", "status": 403, "headers": [(b"content-length", b"0")]})
                await send({"type": "http.response.body", "body": b""})
                return
        await self.app(scope, receive, send)


def tools(talk: "Talk") -> FastMCP:
    """★ Exactly ``claude.TOOLS``. A test compares them with what the server lists."""
    mcp = FastMCP(claude.SERVER, mask_error_details=False)

    def tool(name: str, description: str) -> Callable[[Callable[..., Any]], Any]:
        def wrap(fn: Callable[..., Any]) -> Any:
            @functools.wraps(fn)
            def inner(*args: Any, **kwargs: Any) -> str:
                return _said(talk, name, fn, args, kwargs)

            inner.__annotations__["return"] = str
            return mcp.tool(name=name, description=description, output_schema=None, meta={"anthropic/maxResultSizeChars": MOST_CHARS})(inner)
        return wrap

    @tool("read_file", "Reads one of the project's files. reason: one line saying what you need it for; Mohamed sees it. A long file comes in parts: go on from "
                       "next_start_line.")
    def read_file(path: str, reason: str, start_line: int = 1) -> Any:
        return talk.read_file(path, reason, start_line)

    @tool("search", "Finds a word or a phrase in the project's notes and its code.")
    def search(query: str) -> Any:
        return talk.search(query)

    @tool("read_note", "Reads a note of the project or a shared one. ref: a name, such as a decision's, or vault:path. reason: one line saying what you need it for.")
    def read_note(ref: str, reason: str) -> Any:
        return talk.read_note(ref, reason)

    @tool("list_decisions", "Every decision Mohamed accepted in this project, and how to name each as a basis.")
    def list_decisions() -> Any:
        return talk.list_decisions()

    @tool("ask_orchestrator", "Asks the orchestrator one question. about: 'fact' for how something is, 'choice' for something that has to be chosen. It answers from the files "
                              "and from what's decided. When nothing settles a choice it says so: then that choice is Mohamed's, and has to be one of the plan's choices.")
    def ask_orchestrator(question: str, about: Literal["fact", "choice"]) -> Any:
        return talk.ask_orchestrator(question, about)

    @tool("submit_plan", "Hands in the whole plan, as your instructions describe it. slug names a new plan, and is ignored for a change. questions: for each choice nothing settled, "
                         "{question: its id, decision: the number of the decision in this plan that puts it to Mohamed}. answers: for each point the orchestrator got wrong, "
                         "{objection: its id, answer: one plain line, evidence}.")
    def submit_plan(slug: str, frontmatter: dict[str, Any], body: str, questions: list[dict[str, Any]] | None = None, answers: list[dict[str, Any]] | None = None) -> Any:
        return talk.submit_plan(slug, frontmatter, body, questions or [], answers or [])

    return mcp


def _said(talk: "Talk", name: str, fn: Callable[..., Any], args: tuple, kwargs: dict[str, Any]) -> str:
    """One call, in Claude's name in the activity feed. A refusal is a tool error, never a crash."""
    from daedalus.terminal.agent import cap_result

    with activity.acting("claude", talk.session), activity.tool_call() as calls:
        try:
            talk.open_for_calls()
            out = fn(*args, **kwargs)
        except KeyboardInterrupt:
            raise ToolError("this conversation is over") from None
        except Exception as e:  # noqa: BLE001 - an answer to Claude
            text = toolset.error_text(e) or (str(e) if isinstance(e, ValueError) else None)
            if text is None:
                log.exception("Claude's %s failed", name)
                text = f"daedalus couldn't do that ({type(e).__name__})"
            _record(talk, calls, name, kwargs, False, None, text)
            raise ToolError(text, log_level=logging.DEBUG) from None
        _record(talk, calls, name, kwargs, True, out, "")
    return cap_result(json.dumps(out, ensure_ascii=False)) if name not in ("read_file", "read_note") else json.dumps(out, ensure_ascii=False)


def _record(talk: "Talk", calls: list, name: str, kwargs: dict[str, Any], ok: bool, out: Any, text: str) -> None:
    try:
        activity.result(calls, None if calls or ok else talk.session, name, describe.tool_result(name, kwargs, ok, out if isinstance(out, dict) else None, text), ok)
    except Exception:  # noqa: BLE001 - the feed never stops the conversation
        log.debug("couldn't record %s", name, exc_info=True)


__all__ = ["Connection", "HOST", "PATH", "tools"]
