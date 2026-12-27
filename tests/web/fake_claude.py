"""A ``claude`` for the tests (commit 23e). ★ No test may start the real one: core_conftest puts a path that isn't there in its place, and a
test that needs one makes this.

It writes down its arguments, environment and what came in on standard input, then plays the next of the conversations it was given: the
start-up message, calls to the connection it was told about, whatever else it should say, and its last message."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from daedalus.terminal import claude

TOOLS = [f"mcp__daedalus__{t}" for t in claude.TOOLS]
OK = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "email": "nobody@example.com"}

PROGRAM = r'''#!{python} -I
import json, os, signal, sys, time, urllib.request
here = os.path.dirname(os.path.abspath(__file__))

def path(name): return os.path.join(here, name)

if sys.argv[1:3] == ["auth", "status"]:
    print(open(path("auth.json")).read())
    sys.exit(0)

n = 0
while True:
    try:
        os.mkdir(path("run-%d" % n))
        break
    except FileExistsError:
        n += 1
said = {"argv": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd(), "files": sorted(os.listdir(".")), "pid": os.getpid(), "stdin": sys.stdin.read(), "calls": []}
arg = lambda name: sys.argv[sys.argv.index(name) + 1] if name in sys.argv else None
said["prompt"] = open(arg("--system-prompt-file")).read()
said["config"] = json.load(open(arg("--mcp-config")))
said["config_mode"] = oct(os.stat(arg("--mcp-config")).st_mode & 0o777)
session = arg("--session-id") or arg("--resume")

def keep():
    with open(path("run-%d/said.tmp" % n), "w") as f: json.dump(said, f)
    os.rename(path("run-%d/said.tmp" % n), path("run-%d/said.json" % n))

def out(msg):
    print(json.dumps(msg), flush=True)

def ask(method, params, server=said["config"]["mcpServers"]["daedalus"]):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(server["url"], body, {**server["headers"], "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=60) as r: return json.load(r)

keep()
plays = json.load(open(path("plays.json")))
play = plays[n] if n < len(plays) else {"steps": []}
start = {"type": "system", "subtype": "init", "session_id": session, "model": "claude-fake-1", "claude_code_version": "9.9.9", "apiKeySource": "none",
         "tools": json.load(open(path("tools.json"))), "mcp_servers": [{"name": "daedalus", "status": "connected"}], **play.get("start", {})}
if not play.get("silent"): out(start)
for i, step in enumerate(play["steps"]):
    if "call" in step:
        out({"type": "assistant", "session_id": session, "message": {"id": "msg_%d" % i, "content": [{"type": "tool_use", "name": step["call"]}]}})
        try:
            got = ask("tools/call", {"name": step["call"], "arguments": step.get("args", {})})
        except Exception as e:
            got = {"broken": repr(e)}
        said["calls"].append(got); keep()
    elif "list" in step:
        said["listed"] = ask("tools/list", {}); keep()
    elif "say" in step: out(step["say"])
    elif "write" in step: open(step["write"][0], "w").write(step["write"][1])
    elif "wait" in step:
        until = time.monotonic() + 60  # never for good: a test that failed to end it leaves nothing behind
        while not os.path.exists(path(step["wait"])) and time.monotonic() < until: time.sleep(0.01)
    elif "child" in step:  # something it started itself
        if os.fork() == 0:
            open(path("child"), "w").write(str(os.getpid()))
            time.sleep(60)
end = play.get("end", {"subtype": "success", "is_error": False, "result": "Done.", "total_cost_usd": 1.23})
if end is not None: out({"type": "result", "session_id": session, **end})
'''


class FakeClaude:
    def __init__(self, root: Path) -> None:
        self.root = root / "fake-claude"
        self.root.mkdir()
        self.program = self.root / "claude"
        self.program.write_text(PROGRAM.replace("{python}", sys.executable))
        self.program.chmod(self.program.stat().st_mode | stat.S_IXUSR)
        self.auth(**OK)
        self.tools(TOOLS)
        self.plays()

    def _put(self, name: str, value: Any) -> None:
        (self.root / name).write_text(json.dumps(value))

    def auth(self, **said: Any) -> None:
        self._put("auth.json", said)

    def tools(self, names: list[str]) -> None:
        self._put("tools.json", names)

    def plays(self, *conversations: dict[str, Any]) -> None:
        """What each start plays, in order."""
        self._put("plays.json", list(conversations))

    def go(self, name: str) -> None:
        """Let a ``{"wait": name}`` step go on."""
        (self.root / name).touch()

    def runs(self) -> list[dict[str, Any]]:
        """What each start was given, and what its calls gave."""
        out = []
        while (at := self.root / f"run-{len(out)}" / "said.json").is_file():
            out.append(json.loads(at.read_text()))
        return out

    def answers(self, run: int = 0) -> list[Any]:
        """Each call's result as Claude gets it: the tool's own JSON, or its error text."""
        return [answer(c) for c in self.runs()[run]["calls"]]


def answer(got: dict[str, Any]) -> Any:
    if "result" not in got:
        return got
    text = "".join(c.get("text", "") for c in got["result"].get("content", []))
    if got["result"].get("isError"):
        return {"error": text}
    return json.loads(text)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def call(tool: str, **args: Any) -> dict[str, Any]:
    return {"call": tool, "args": args}


__all__ = ["FakeClaude", "OK", "TOOLS", "alive", "answer", "call"]
