"""Claude Code as a child of daedalus (commit 23e): the installed, unmodified ``claude``, started with ``-p`` for one planning conversation.

★ It runs on Mohamed's own Claude login, never on an API key. What the child gets of the environment is a list of what it may have
(``KEPT``), so no key and no other provider can reach it, whatever is set where daedalus was started. That is checked twice: ``claude auth
status`` before, and the start-up message after. Daedalus never reads, copies or stores the login.

★ It gets daedalus's planning tools and nothing else. The flags ask for that, and ``check_start`` makes sure: if the start-up message
lists any other tool, or lacks one of ours, it's stopped and nothing it said is used.

★ It never outlives daedalus: ``Child.stop`` ends its whole process group, and one that a crash left running is ended at the next start
(``reconcile``), found by the session id on its own command line.

The flags and messages are as of Claude Code 2.1.358 (https://code.claude.com/docs/en/headless). ``--bare`` is never used: it ignores
the plan login."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import queue as queues
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from daedalus.core import alive, queue

log = logging.getLogger("daedalus.claude")

SERVER = "daedalus"  # what our connection is called in the child
TOOLS = ("read_file", "search", "read_note", "list_decisions", "ask_orchestrator", "submit_plan")
ALLOWED = frozenset(f"mcp__{SERVER}__{t}" for t in TOOLS)
PROGRAM: str | None = None  # None: the installed one. The tests set theirs, and no test may start the real one

# ★ All the child gets of daedalus's own environment. A key, a token, another provider, another address for the API or a setting that
# changes how it signs in isn't here, so it can't arrive.
KEPT = frozenset(("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "TERM", "TMPDIR", "CLAUDE_CONFIG_DIR", "HTTP_PROXY", "HTTPS_PROXY",
                  "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS"))
TOOL_MS = 10 * 60_000  # a question or a check by the orchestrator may take a while
OURS = {"CLAUDE_CODE_DISABLE_ARTIFACT": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_CRON": "1",
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
        "MCP_TOOL_TIMEOUT": str(TOOL_MS), "CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT": str(TOOL_MS), "CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS": "0"}

STATUS_S = 20.0
START_S = 60.0  # to its start-up message
TERM_S = 3.0  # between asking it to end and ending it
LAST_WORDS_S = 1.0  # for what it wrote just before it ended
STDERR_CHARS = 2_000


class ClaudeStopped(Exception):
    """It can't go on. ``why`` is a key of ``describe.PLANNING_PAUSED``; the text is for "More detail"."""

    def __init__(self, why: str, text: str = "", until: str | None = None) -> None:
        super().__init__(text or why)
        self.why, self.text, self.until = why, text, until


# Before it starts -----------------------------------------------------------------------------------------------------------

def program() -> str:
    """The installed ``claude``, or ClaudeStopped."""
    if PROGRAM is not None:
        return PROGRAM
    places = [shutil.which("claude"), *(os.path.expanduser(p) for p in ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"))]
    for p in places:
        if p and os.access(p, os.X_OK):
            return p
    raise ClaudeStopped("missing")


def environment(base: dict[str, str] | None = None) -> dict[str, str]:
    base = dict(os.environ) if base is None else base
    return {**{k: v for k, v in base.items() if k in KEPT or k.startswith("LC_")}, **OURS}


def signed_in(claude: str) -> None:
    """★ On his plan's login, or ClaudeStopped. Its answer also names his account: only what's needed is read, and none of it is kept."""
    try:
        done = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, timeout=STATUS_S, env=environment(), stdin=subprocess.DEVNULL,
                              cwd=str(Path.home()))
        said = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise ClaudeStopped("signed_out", f"claude auth status couldn't be read ({type(e).__name__})") from None
    if not isinstance(said, dict) or said.get("loggedIn") is not True:
        raise ClaudeStopped("signed_out")
    if said.get("authMethod") != "claude.ai" or said.get("apiProvider") != "firstParty":
        raise ClaudeStopped("not_his_plan", f"claude auth status says {str(said.get('authMethod'))[:40]} with {str(said.get('apiProvider'))[:40]}")


def command(claude: str, session: str, config: Path, prompt: Path, turns: int, resume: bool) -> list[str]:
    """★ The whole command. The briefing isn't in it: that goes in on standard input."""
    return [claude, "-p", "--output-format", "stream-json", "--verbose", "--input-format", "text",
            *(("--resume", session) if resume else ("--session-id", session)),
            "--tools", "", "--strict-mcp-config", "--mcp-config", str(config), "--allowedTools", ",".join(sorted(ALLOWED)),
            "--permission-mode", "dontAsk", "--setting-sources", "", "--disable-slash-commands", "--no-chrome",
            "--system-prompt-file", str(prompt), "--max-turns", str(turns)]


# While it runs --------------------------------------------------------------------------------------------------------------

_END = object()


class Child:
    """The process, what it says line by line, and its end."""

    def __init__(self, argv: list[str], cwd: Path, session: str, briefing: str) -> None:
        self.mark = _runs() / f"{alive.me()}.{session}"
        self.mark.parent.mkdir(parents=True, exist_ok=True)
        self.mark.touch(mode=0o600)  # ★ before it starts, so a crash at any point leaves something to find it by
        try:
            self.proc = subprocess.Popen(argv, cwd=str(cwd), env=environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         start_new_session=True)
        except OSError as e:
            self.mark.unlink(missing_ok=True)
            raise ClaudeStopped("missing", str(e)) from None
        self.lines: queues.Queue[Any] = queues.Queue()
        self.said_wrong = b""
        for fn, arg in ((self._write, briefing.encode("utf-8")), (self._read, None), (self._errors, None)):
            threading.Thread(target=fn, args=(arg,) if arg is not None else (), daemon=True, name="daedalus-claude").start()

    def _write(self, data: bytes) -> None:
        with contextlib.suppress(OSError), self.proc.stdin as f:
            f.write(data)

    def _read(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            for raw in self.proc.stdout:
                try:
                    said = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(said, dict):
                    self.lines.put(said)
        self.lines.put(_END)

    def _errors(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            for raw in self.proc.stderr:
                self.said_wrong = (self.said_wrong + raw)[-STDERR_CHARS:]

    def events(self, stopped: Callable[[], bool], until: Callable[[], float]) -> Iterator[dict[str, Any]]:
        """Every message as it comes. Ends when it does, even if something it started still has its output open; raises KeyboardInterrupt when ``stopped()``, ClaudeStopped past ``until()``."""
        ended = None
        while True:
            if stopped():
                raise KeyboardInterrupt
            if time.monotonic() > until():
                raise ClaudeStopped("time")
            try:
                said = self.lines.get(timeout=0.1)
            except queues.Empty:
                ended = ended or (time.monotonic() if self.proc.poll() is not None else None)
                if ended and time.monotonic() - ended > LAST_WORDS_S:
                    return
                continue
            if said is _END:
                return
            yield said

    def stop(self) -> None:
        """★ End it and everything it started, now."""
        for sig, wait in ((signal.SIGTERM, TERM_S), (signal.SIGKILL, TERM_S)):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.proc.pid, sig)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(wait)
        for f in (self.proc.stdout, self.proc.stderr):
            with contextlib.suppress(OSError, ValueError):
                f.close()
        if self.proc.poll() is not None:
            self.mark.unlink(missing_ok=True)

    @property
    def errors(self) -> str:
        return self.said_wrong.decode("utf-8", "replace").strip()


# What it says ---------------------------------------------------------------------------------------------------------------

@dataclass
class Start:
    session: str
    model: str
    version: str
    tools: list[str] = field(default_factory=list)


def is_start(said: dict[str, Any]) -> bool:
    return said.get("type") == "system" and said.get("subtype") == "init"


def check_start(said: dict[str, Any]) -> Start:
    """★ The check that matters more than the flags: his plan's login, exactly our tools, only our server. Else ClaudeStopped, and nothing it
    said is used."""
    source = said.get("apiKeySource")
    if source != "none":
        raise ClaudeStopped("not_his_plan", f"it would have used {str(source)[:80]}")
    tools = said.get("tools")
    tools = [str(t) for t in tools] if isinstance(tools, list) else []
    if extra := sorted(set(tools) - ALLOWED):
        raise ClaudeStopped("tools", f"it had {', '.join(extra)[:300]}, which isn't on the list")
    if lacking := sorted(ALLOWED - set(tools)):
        raise ClaudeStopped("tools", f"it didn't have {', '.join(lacking)[:300]}")
    servers = [(s.get("name"), s.get("status")) for s in said.get("mcp_servers") or [] if isinstance(s, dict)]
    if servers != [(SERVER, "connected")]:
        raise ClaudeStopped("tools", f"its connections were {servers!r}"[:300])
    return Start(str(said.get("session_id") or ""), str(said.get("model") or ""), str(said.get("claude_code_version") or ""), tools)


_SPENT = re.compile(r"hit your .{0,40}(?:limit|budget)|usage limit|spend limit|usage credits|out of (?:\w+ )?usage|credit balance is too low", re.I)
_SIGNED_OUT = re.compile(r"/login\b|not logged in|authentication|invalid api key|oauth token", re.I)


def limit(said: dict[str, Any]) -> None:
    """★ ClaudeStopped as soon as it says his Claude usage is out, or that it's trying again because of it. Nothing here tries again."""
    if said.get("type") == "rate_limit_event":
        info = said.get("rate_limit_info")
        if isinstance(info, dict) and info.get("status") == "rejected":
            raise ClaudeStopped("usage", str(info.get("errorCode") or ""), _when(info.get("resetsAt")))
    if said.get("type") == "system" and said.get("subtype") == "api_retry":
        if said.get("error") in ("rate_limit", "billing_error"):
            raise ClaudeStopped("usage", f"it answered {said.get('error_status')}")
        if said.get("error") in ("authentication_failed", "oauth_org_not_allowed", "account_on_hold"):
            raise ClaudeStopped("signed_out", str(said["error"]))


def result(said: dict[str, Any]) -> None:
    """How it ended: nothing if it ended well, else ClaudeStopped."""
    if said.get("subtype") == "error_max_turns":
        raise ClaudeStopped("turns")
    if not said.get("is_error") and said.get("subtype") == "success":
        return
    text = str(said.get("result") or "; ".join(map(str, said.get("errors") or [])) or said.get("subtype") or "")[:1_000]
    if said.get("api_error_status") == 429 or _SPENT.search(text):
        raise ClaudeStopped("usage", text)
    if said.get("api_error_status") in (401, 403) or _SIGNED_OUT.search(text):
        raise ClaudeStopped("signed_out", text)
    raise ClaudeStopped("ended", text)


def _when(at: Any) -> str | None:
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 < at < 4e9:
        return None
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


# What a crash left ----------------------------------------------------------------------------------------------------------

def _runs() -> Path:
    return queue.STATE_ROOT / "claude-runs"


def _pids(session: str) -> list[int]:
    """The processes with this session's id on their command line. Only the claude started for it has it."""
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, errors="replace").stdout
    found = [ln.split(None, 1) for ln in out.splitlines()]
    return [int(p[0]) for p in found if len(p) == 2 and re.search(rf"--(?:session-id|resume) {re.escape(session)}\b", p[1])]


def reconcile() -> int:
    """★ End every claude whose daedalus is gone. At startup."""
    ended = 0
    for mark in _runs().glob("*.*"):
        owner, _, session = mark.name.partition(".")
        if not re.fullmatch(r"[0-9a-f-]{36}", session) or not alive.is_dead(owner):
            continue
        for pid in _pids(session):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGKILL) if os.getpgid(pid) == pid else os.kill(pid, signal.SIGKILL)
                ended += 1
        mark.unlink(missing_ok=True)
    return ended


__all__ = ["ALLOWED", "Child", "ClaudeStopped", "SERVER", "TOOLS", "check_start", "command", "environment", "is_start", "limit", "program", "reconcile",
           "result", "signed_in"]
