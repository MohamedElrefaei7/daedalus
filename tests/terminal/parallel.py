"""Helpers for several agents at once (commit 18c): checks that are really evaluated, and a DeepSeek that answers each
task by its own script, since their threads interleave."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

import httpx2
from core_conftest import git, write_raw
from fakes import FakeDeepSeek, reply_chunks, sse

from daedalus.core import goals
from daedalus.sandbox.runner import RunResult
from daedalus.terminal.agent import Events


class Truth:
    """A tiny pytest: runs a checkout's own test files, so what passes is what's really there. A test reads the code
    with ``src("a")``, src/a.py's names. ``watch(argv, wt)`` sees every run first."""

    def __init__(self, watch=lambda argv, wt: None) -> None:
        self.watch, self.calls = watch, []

    def __call__(self, session, argv, wt, **_kw) -> RunResult:
        wt = Path(wt)
        self.calls.append((list(argv), wt))
        self.watch(list(argv), wt)
        named = [a for a in argv[1:] if not a.startswith("-")]
        if missing := [a for a in named if not (wt / a.split("::")[0]).is_file()]:
            return RunResult(4, f"ERROR: file or directory not found: {missing[0]}\n\nno tests ran in 0.01s\n", "", 0.1, False)
        ok, bad, broken = [], [], []
        for f in sorted({wt / a.split("::")[0] for a in named} or set((wt / "tests").rglob("test_*.py"))):
            rel = f.relative_to(wt).as_posix()
            names: dict[str, Any] = {"src": lambda n: _names(wt / f"src/{n}.py")}
            try:
                exec(compile(f.read_text(), rel, "exec"), names)  # noqa: S102 - the test's own files
            except SyntaxError:
                broken.append(rel)
                continue
            for n in (n for n in list(names) if n.startswith("test_")):
                tid = f"{rel}::{n}"
                if named and rel not in named and tid not in named:
                    continue
                try:
                    if "--collect-only" not in argv:
                        names[n]()
                    ok.append(tid)
                except Exception:  # noqa: BLE001 - a failing test
                    bad.append(tid)
        errors = "".join(f"ERROR {f}\n" for f in broken)
        if "--collect-only" in argv:
            return RunResult(2 if broken else 0, "\n".join(ok) + f"\n\n{errors}{len(ok)} tests collected"
                             + (f", {len(broken)} errors" if broken else "") + " in 0.01s\n", "", 0.1, False)
        listed = "".join(f"PASSED {i}\n" for i in ok if tuple(argv) == goals.SUITE_ARGV) + "".join(f"FAILED {i}\n" for i in bad)
        summary = ", ".join(f"{len(x)} {w}" for x, w in ((bad, "failed"), (ok, "passed"), (broken, "errors")) if x) or "no tests ran"
        return RunResult(1 if bad or broken else 0 if ok else 5, f"{listed}{errors}{summary} in 0.01s\n", "", 0.1, False)


class _Names:
    def __init__(self, names: dict) -> None:
        self.__dict__.update(names)


def _names(path: Path) -> _Names:
    names: dict[str, Any] = {}
    exec(compile(path.read_text(), str(path), "exec"), names)  # noqa: S102
    return _Names(names)


class ByTask(FakeDeepSeek):
    """``scripts``: a task's id -> its replies, in order. A callable is run first and gives the reply. Asking for more
    than its script has is an error; a lessons call gets an empty answer. An answering call (commit 19a) is scripted by who
    asked: "answer backend"."""

    def __init__(self, scripts: dict[str, list]) -> None:
        super().__init__()
        self.scripts, self.lock = {k: list(v) for k, v in scripts.items()}, threading.Lock()
        self.judge, self.judged = None, []  # what the orchestrator says of a finished change (commit 22a): text -> its answer
        self.about, self.heard = None, []  # what it makes of his words about a decision (commit 25c): everything it was given -> its answer
        self.judge_limits: list[int] = []  # the limit each of those calls was made with
        self.asked: list[tuple[str, str]] = []  # (the task, everything said but the system prompt)

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if (answered := self.event_turn(request)) is not None:
            return answered
        body = json.loads(request.content)
        if "tools" not in body and str(body["messages"][0]["content"]).startswith("You check whether a finished change"):
            said = body["messages"][1]["content"]
            with self.lock:  # several are checked at once
                self.judged.append(said)
                self.judge_limits.append(body["max_tokens"])
            r = self.judge(said) if self.judge is not None else '{"decisions": []}'
            return r if isinstance(r, httpx2.Response) else _stream(r if isinstance(r, list) else reply_chunks(r))
        if "tools" not in body and str(body["messages"][0]["content"]).startswith("Mohamed directs a project and doesn't write code. He has to choose"):
            self.heard.append(body["messages"][1]["content"])
            r = self.about(self.heard[-1]) if self.about is not None else '{"is": "unclear", "reply": ""}'
            return r if isinstance(r, httpx2.Response) else _stream(reply_chunks(r))
        with self.lock:
            self.requests.append(request)
            if "tools" not in body:
                return _stream(reply_chunks('{"lessons": []}'))
            said = "\n".join(str(m["content"]) for m in body["messages"][1:])
            asker = re.match(r"([a-z-]+) asks you:", said)
            tid = f"answer {asker.group(1)}" if asker else "update" if "bringing a finished plan up to date" in said else \
                "lint" if "on the finished code lint finds" in said else re.search(r"# Task (t\d+) of plan", said).group(1)
            self.asked.append((tid, said))
            if not self.scripts.get(tid):
                raise AssertionError(f"{tid} made a call its script doesn't have")
            r = self.scripts[tid].pop(0)
        return _stream(r() if callable(r) else r)

    def said_to(self, tid: str) -> str:
        return "\n".join(text for t, text in self.asked if t == tid)


def _stream(chunks: list[dict]) -> httpx2.Response:
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(chunks))


class Several:
    """A front end that shows several agents at once: one view per task, each with its own check-in answers."""

    parallel = True

    def __init__(self, **answers) -> None:
        self.events, self.said, self.views = Events(), [], {}
        self.answers = answers  # a task's id -> a function called with its check-in, giving the answer

    def say(self, text: str, style: str | None = None) -> None:
        self.said.append(text)

    def for_task(self, agent, tid, waiting, job) -> "View":
        return self.views.setdefault(tid, View(self, agent, tid, lambda: waiting(job)))


class View:
    def __init__(self, ui: Several, agent: str, tid: str, waiting) -> None:
        self.ui, self.agent, self.tid, self.waiting = ui, agent, tid, waiting
        self.events, self.said = Events(), []

    def say(self, text: str, style: str | None = None) -> None:
        self.said.append(text)

    def checkin(self, info):
        with self.waiting():
            return self.ui.answers[self.tid](info)


def writes(**files) -> tuple:
    """write_code calls: writes(a="A = 2") writes src/a.py; test_a="..." writes tests/test_a.py."""
    return tuple(("write_code", {"rel_path": f"{'tests' if n.startswith('test_') else 'src'}/{n}.py", "content": text + "\n"})
                 for n, text in files.items())


def small_repo(w) -> None:
    """src/a.py and src/b.py, one passing test over both, and a failing one for each."""
    for rel in ("tests/test_x.py", "tests/test_y.py"):
        (w.alpha_repo / rel).unlink()
    write_raw(w.alpha_repo, "src/a.py", "A = 1\n")
    write_raw(w.alpha_repo, "src/b.py", "B = 1\n")
    write_raw(w.alpha_repo, "tests/test_a.py", 'def test_a():\n    assert src("a").A != 1\n')
    write_raw(w.alpha_repo, "tests/test_b.py", 'def test_b():\n    assert src("b").B != 1\n')
    write_raw(w.alpha_repo, "tests/test_sum.py", 'def test_sum():\n    assert src("a").A + src("b").B <= 3\n')
    git(w.alpha_repo, "add", "-A")
    git(w.alpha_repo, "commit", "-q", "-m", "a and b")
