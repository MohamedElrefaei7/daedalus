"""Version control's model, played by a test (commit 25a), and a small project it can be talked to about without any git."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Callable

import httpx2
from fakes import FakeDeepSeek, reply_chunks, sse
from web_helpers import make_server

from daedalus.app import versioncontrol, versioning
from daedalus.core import versions
from daedalus.terminal import trying, uptodate
from daedalus.terminal import versions as acts
from daedalus.terminal.versions import Point, Work

UNDERSTAND, WHICH, ANSWER, ADVISE = "understand", "which", "answer", "advise"


def which_call(system: str) -> str:
    return (UNDERSTAND if system.startswith("You read one message Mohamed wrote") else WHICH if system.startswith("Mohamed wrote a message about") else
            ADVISE if system.startswith("You are the orchestrator of a team") else ANSWER if "Mohamed asks about his project" in system else "")


class Talker(FakeDeepSeek):
    """Each kind of call has an answer: a text, a dict (sent as JSON), a list of them in order, or a function of what it was told."""

    def __init__(self, **says: Any) -> None:
        super().__init__()
        self.says, self.told = says, []  # told: (which call, its system prompt, what it was given)

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if (answered := self.event_turn(request)) is not None:
            return answered
        body = json.loads(request.content)
        system, user = body["messages"][0]["content"], body["messages"][-1]["content"]
        kind = which_call(system)
        assert kind, f"nobody expected this call: {system[:80]}"
        assert "tools" not in body, "version control's model was given a tool"
        self.told.append((kind, system, user))
        r = self.says.get(kind, "")
        r = r.pop(0) if isinstance(r, list) else r(user) if callable(r) else r
        text = r if isinstance(r, str) else json.dumps(r)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(reply_chunks(text)))

    def calls(self, kind: str) -> list[str]:
        return [user for k, _s, user in self.told if k == kind]


def talking(w, runner: Any = None, **says: Any):
    """The server, its version control and the model it asks. Nothing else runs."""
    fake = Talker(**says)
    srv = make_server(w, fake)
    srv.app.runner = runner
    srv.version_control.job = lambda fn: (fn(), True)[1]
    return srv, srv.version_control, fake


def say(vc, text: str) -> list[versions.Said]:
    """One message of his, and everything that was said because of it."""
    project = vc.app.session.active
    was = {s.id for s in versions.said(project, 500)}
    vc.hear(text)
    assert vc.idle(60), "it never finished"
    return [s for s in versions.said(project, 500) if s.id not in was and s.who != versions.HIM]


# A project to talk about: its name, where it stands, and what it's called behind the scenes
WORLD = [("plan:maps", "Map of stops", acts.IN), ("plan:fares", "Fare calculator", acts.IN), ("plan:look", "New first screen", acts.IN),
         ("plan:accounts", "Rider accounts", acts.READY), ("plan:trips", "Saved trips", acts.BUILDING), ("plan:night", "Night mode", acts.SET_ASIDE),
         ("plan:login", "Old login", acts.TAKEN_OUT)]
DAY = 86_400


def small_world(monkeypatch, now: float, extra: tuple = ()) -> list[tuple[str, dict[str, Any]]]:
    """``WORLD``, with three additions over the last days. Returns what would really have been done, in order, as it's done."""
    did: list[tuple[str, dict[str, Any]]] = []
    found = [Work(k, t, k.partition(":")[2], "", f"tip-{k}", state, (f"step-{k}",) if state == acts.IN else ()) for k, t, state in (*WORLD, *extra)]
    points = [Point("start", "start", "Project started", int(now - 40 * DAY), ("s0",)),
              Point("plan:maps", "work", "Map of stops", int(now - 9 * DAY), ("step-plan:maps",), ("plan:maps",)),
              Point("step:own", "own", "Your own changes", int(now - 5 * DAY), ("s2",)),
              Point("plan:fares", "work", "Fare calculator", int(now - 3 * DAY), ("step-plan:fares",), ("plan:fares",)),
              Point("plan:look", "work", "New first screen", int(now - DAY), ("step-plan:look",), ("plan:look",))]
    titles = {w.key: w.title for w in found}

    def do(_session: Any, kind: str, *, runner: Any = None, stop: Callable = lambda _r: None, **what: Any) -> versioning.Outcome:  # noqa: ARG001
        what = {k: v for k, v in what.items() if k != "given"}
        keys = tuple(what.get("keys", ()))
        many = kind in versioning.MANY and len(keys) > 1
        did.append((f"ask {kind}" if many or kind in (versions.BACK, versions.SEND, versions.TIDY, versions.DROP) else kind, what))
        if did[-1][0].startswith("ask "):
            text = {versions.ADD: "Do you want me to add them?", versions.OUT: "Do you want me to take them out?"}.get(kind, f"Do you want me to do that ({kind})?")
            return versioning.Outcome("ask", text, asked=versions.ask("alpha", kind, {}, "", text))
        if kind in versions.KINDS:
            a = versions.settle(versions.begin("alpha", kind, keys, tuple(titles[k] for k in keys), versions.ASKED, path="/copies/alpha/yours").id, "done", steps=[])
            return versioning.Outcome("did", versioning.describe.version_done(a), a)
        return versioning.Outcome("try" if kind == versioning.TRY else "did", "Here's a running copy." if kind == versioning.TRY else "Done.")

    monkeypatch.setattr(acts, "works", lambda *_a: found)
    monkeypatch.setattr(acts, "points", lambda *_a: points)
    monkeypatch.setattr(acts, "seen", lambda *_a, **_k: "seen")
    monkeypatch.setattr(acts, "judged", lambda *_a: ([], []))
    monkeypatch.setattr(trying, "live", lambda _project: {"plan:accounts": SimpleNamespace(key="plan:accounts")})
    monkeypatch.setattr(uptodate, "paused", lambda _r: None)
    monkeypatch.setattr(versioncontrol.versioning, "do", do)
    return did


def before(monkeypatch, vc, what: str) -> None:  # noqa: ARG001
    """What had just happened when he wrote."""
    project = "alpha"
    if what.startswith("added ") and "," in what:
        for one in what[6:].split(","):
            before(monkeypatch, vc, f"added {one}")
    elif what.startswith("added "):
        key = f"plan:{what[6:]}"
        a = versions.settle(versions.begin(project, versions.ADD, (key,), (dict((k, t) for k, t, _s in WORLD)[key],), versions.STANDING).id, "done", steps=[f"step-{key}"], checked=1)
        vc.say(versioning.describe.version_done(a), action=a.id)
    elif what.startswith("ready "):
        vc.say(versioning.describe.vc_ready("Rider accounts"), needs=[f"plan:{what[6:]}"])
    elif what.startswith("asked "):
        kind = what[6:]
        ask = versions.ask(project, kind, {}, "", "Do you want me to do that?")
        vc.say("Do you want me to do that?", ask=ask.id)
    elif what:
        raise ValueError(what)
