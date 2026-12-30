"""The browser protocol (commit 14a): JSON events over one WebSocket, version 1.

Every event is a dataclass here, and every message, in either direction, is checked by ``validate``: the right
version, a known type, exactly its fields, each of the right type. A message with another version is refused, and
the socket is closed.

``SERVER`` and ``CLIENT``, at the end, list every event of each direction; each class says what it's for.
"""

from __future__ import annotations

import dataclasses
import functools
import types
import typing
from dataclasses import dataclass, field
from typing import Any, ClassVar

VERSION = 1


class ProtocolError(ValueError):
    """A message that doesn't match the protocol; the socket is closed with it."""


@dataclass(frozen=True)
class Message:
    TYPE: ClassVar[str] = ""

    def to_json(self) -> dict[str, Any]:
        out = {"v": VERSION, "type": self.TYPE, **dataclasses.asdict(self)}
        validate(out, SERVER if type(self) in SERVER.values() else CLIENT)  # ★ never send what doesn't validate
        return out


# Server → client ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Hello(Message):
    TYPE: ClassVar[str] = "hello"
    role: str  # "live": this tab has the session; "readonly": another tab has it (take over to get it)
    project: str
    shared: str
    projects: list[dict]  # [{"name", "active", "pulled"}]
    commands: list[str]  # the command layer's registry, for completion
    coding: str | None  # the worktree branch in coder mode
    meter: dict  # what a Meter message holds


@dataclass(frozen=True)
class Projects(Message):
    """The project menu (commit 26.0): what goes on in the others while this one is open."""

    TYPE: ClassVar[str] = "projects"
    projects: list[dict]  # as in Hello
    waiting: int  # how much waits for him in the others, together
    said: str  # where, in words


@dataclass(frozen=True)
class Token(Message):
    TYPE: ClassVar[str] = "token"
    text: str


@dataclass(frozen=True)
class MessageDone(Message):
    """A model reply settled: the window's own entry has it now, so the streamed copy goes."""

    TYPE: ClassVar[str] = "message_done"
    taken_back: bool = False  # commit 24.0: what was streamed doesn't count (it was cut off, or a plan moved): it goes


@dataclass(frozen=True)
class Activity(Message):
    """The activity feed (commit 17a). A tab gets a ``snapshot`` first (the spans open now and the last events), then
    every event after ``last``, each once. ``behind``: this server's own events aren't reaching the file."""

    TYPE: ClassVar[str] = "activity"
    project: str
    snapshot: bool
    events: list[dict]  # core.activity.COLUMNS, oldest first
    open: list[dict]  # a snapshot's open spans, each its start event; empty otherwise
    last: int
    behind: bool
    said: int = 0  # commit 17b: the newest transcript row, so an open window knows there's more to fetch


@dataclass(frozen=True)
class Agents(Message):
    """The workspace's cards (commit 17b): who is here and what each is doing, in the server's words."""

    TYPE: ClassVar[str] = "agents"
    project: str
    agents: list[dict]  # app.workspace.agents
    count: str  # "1 of 2 agents": the page adds a phrase (static/phrases.js)
    waiting: int
    waiting_text: str
    behind: str  # what to say when the feed is behind; empty when it isn't
    # Commit 19b, all app.waiting's: the list that waits for Mohamed, the answers given without him, and the
    # orchestrator's summary of the plan.
    items: list[dict] = field(default_factory=list)
    without_you: list[dict] = field(default_factory=list)
    brief: str = ""
    plans_waiting: int = 0  # commit 20b: how many plans wait for his approval, on the Plans link
    count_said: str = ""  # commit 22.0: the same count, as a screen reader says it
    setup: str = ""  # commit 22e: what the button to the project's checkup says, or empty with nothing to look at
    kept: dict = field(default_factory=dict)  # commit 23.0: the lessons and practices he kept, to take back (waiting.kept)
    versions: int = 0  # commit 25a: what needs him on the Versions page
    added: dict = field(default_factory=dict)  # commit 25a: what went into the project on his standing instruction (waiting.added)
    planning: str = ""  # commit 23f: what the link to the conversation says while something is planned, or empty
    strip: dict = field(default_factory=dict)  # commit 25d: how each plan is going, and what needs him (app.strip)


@dataclass(frozen=True)
class Meter(Message):
    """Today's meter (``meter.day_meter``): the same numbers as the REPL's, never counted here."""

    TYPE: ClassVar[str] = "meter"
    input_tokens: int
    output_tokens: int
    approx: bool
    today_usd: float
    daily_cap: float
    period: str
    text: str
    bar: dict = field(default_factory=dict)  # commit 17b: the same totals in pieces (terminal.meter.bar)
    agents: list[dict] = field(default_factory=list)  # commit 22.0: the same tokens by agent: name, colour, input, output


@dataclass(frozen=True)
class ConfirmRequest(Message):
    TYPE: ClassVar[str] = "confirm_request"
    id: str
    prompt: str
    choices: list[str]  # empty: a free-text answer
    panel: str = ""  # commit 14c: "checkin", "satisfied", "guidance" or "merge" shows it as a panel; "" the modal
    facts: list[str] = field(default_factory=list)  # commit 17b: what the answer rests on, for the workspace
    heading: str = ""  # commit 17b: the prompt in plain words
    task: str = ""  # commit 18c: whose question it is, when several can be open at once
    item: str = ""  # commit 19c: its item in his list, which the workspace shows instead


@dataclass(frozen=True)
class ConfirmDone(Message):
    TYPE: ClassVar[str] = "confirm_done"
    id: str


@dataclass(frozen=True)
class Status(Message):
    TYPE: ClassVar[str] = "status"
    busy: bool  # a reply or a command is running: the input waits, and stop cancels a reply
    talk: bool = False  # commit 19b: what's running is a plan, and the orchestrator can still be talked to


@dataclass(frozen=True)
class Error(Message):
    TYPE: ClassVar[str] = "error"
    message: str


@dataclass(frozen=True)
class Notice(Message):
    """Command output and other things to show: server-rendered, escaped HTML."""

    TYPE: ClassVar[str] = "notice"
    html: str
    level: str = "info"  # "info", "warn", or "ended" (the session ended: the server is stopping)


@dataclass(frozen=True)
class PlansChanged(Message):
    """A plan was submitted, revised, approved, rejected or run: refetch the plans. ``pending`` is the pending
    plans' ids, so the page can badge the ones it hasn't seen."""

    TYPE: ClassVar[str] = "plans_changed"
    project: str
    pending: list[str]


@dataclass(frozen=True)
class ActionDone(Message):
    """A panel action finished: what its command showed, server-rendered, for the panel (not the chat)."""

    TYPE: ClassVar[str] = "action_done"
    id: str
    name: str
    ok: bool
    html: str


@dataclass(frozen=True)
class RunsChanged(Message):
    """A plan run or one of its tasks changed (here, in the REPL, or another terminal): refetch the plans."""

    TYPE: ClassVar[str] = "runs_changed"
    project: str


@dataclass(frozen=True)
class Card(Message):
    """An action card (commit 16a): DeepSeek asked for something only Mohamed's click completes. ★ ``heading`` and
    ``facts`` are the server's words, written from the real command and arguments; ``note`` is what DeepSeek said
    about it, shown below in smaller text. All plain text, shown with textContent. ``control`` is the exact control
    the matching panel action needs: {"kind": "tick", "label", "n"} or {"kind": "typed", "branch", "label"}.
    ``badge`` is the server's too: "precedent" on an edit to a decision, the record future plans cite."""

    TYPE: ClassVar[str] = "card"
    id: str
    act: str
    heading: str
    facts: list[str]
    note: str
    control: dict | None
    expires_in_s: int
    rejects: bool = False  # commit 16e: a drafted change's card: Cancel asks for a reason, then rejects it
    badge: str = ""  # commit 16f: "precedent" when the card edits an accepted record (a decision)


@dataclass(frozen=True)
class DraftsWaiting(Message):
    """More drafts than get a card of their own in one turn (commit 16e): one card says how many wait. Its button
    asks for theirs (``show_drafts``); each still needs its own click."""

    TYPE: ClassVar[str] = "drafts_waiting"
    id: str
    count: int
    text: str


@dataclass(frozen=True)
class CardDone(Message):
    """A card is settled: done, failed, cancelled, expired, or stale (it changed since DeepSeek suggested it). ``html``
    is what the command showed, server-rendered and escaped."""

    TYPE: ClassVar[str] = "card_done"
    id: str
    status: str
    html: str


@dataclass(frozen=True)
class VersionsChanged(Message):
    """Something on the Versions page is different (commit 25a): the page reads it again."""

    TYPE: ClassVar[str] = "versions_changed"
    project: str


# Client → server ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Auth(Message):
    TYPE: ClassVar[str] = "auth"
    token: str
    take_over: bool = False


@dataclass(frozen=True)
class Say(Message):
    TYPE: ClassVar[str] = "say"
    text: str
    ref: dict | None = None  # commit 16d: highlight-to-ask's {kind, id, title}; checked by app.refs
    to: str = "orchestrator"  # commit 17b: ★ the server refuses any other agent


@dataclass(frozen=True)
class Command(Message):
    TYPE: ClassVar[str] = "command"
    line: str


@dataclass(frozen=True)
class ConfirmResponse(Message):
    TYPE: ClassVar[str] = "confirm_response"
    id: str
    answer: str


@dataclass(frozen=True)
class Cancel(Message):
    TYPE: ClassVar[str] = "cancel"


@dataclass(frozen=True)
class Action(Message):
    """A panel's button or checkbox: ``name`` is one of the server's ACTIONS, each a slash command run through the
    one registry. The server checks ``args`` field by field for each action."""

    TYPE: ClassVar[str] = "action"
    id: str
    name: str
    args: dict


@dataclass(frozen=True)
class VersionsSay(Message):
    """What Mohamed typed to version control, on the Versions page (commit 25a). ★ The only words of his that can lead to a version action."""

    TYPE: ClassVar[str] = "versions_say"
    text: str


@dataclass(frozen=True)
class VersionsPress(Message):
    """A button of his on the Versions page: ``do`` is one of the server's PRESSES, and ``args`` is checked field by field."""

    TYPE: ClassVar[str] = "versions_press"
    do: str
    args: dict


@dataclass(frozen=True)
class ShowDrafts(Message):
    """The drafts card's button: the server puts up a card for each draft it counted that is still pending."""

    TYPE: ClassVar[str] = "show_drafts"
    id: str


@dataclass(frozen=True)
class CardResponse(Message):
    """Mohamed's click on an action card: ``do`` or ``cancel``, with the card's control (the tick, the typed branch
    name), checked again on the server. Only from the tab holding the session."""

    TYPE: ClassVar[str] = "card_response"
    id: str
    choice: str
    tick: bool = False
    typed: str = ""
    reason: str = ""  # commit 16e: Cancel on a drafted change's card rejects it, with this reason (optional)


SERVER: dict[str, type[Message]] = {c.TYPE: c for c in (Hello, Projects, Token, MessageDone, Meter,
                                                         ConfirmRequest, ConfirmDone, Status, Error, Notice,
                                                         PlansChanged, ActionDone,
                                                         RunsChanged, VersionsChanged, Card, CardDone,
                                                         DraftsWaiting, Activity,
                                                         Agents)}
CLIENT: dict[str, type[Message]] = {c.TYPE: c for c in (Auth, Say, Command, ConfirmResponse, Cancel, Action,
                                                         CardResponse, ShowDrafts, VersionsSay, VersionsPress)}


def _ok(value: Any, hint: Any) -> bool:
    origin = typing.get_origin(hint)
    if origin in (typing.Union, types.UnionType):
        return any(_ok(value, h) for h in typing.get_args(hint))
    if hint is type(None):
        return value is None
    if origin is list:
        (item,) = typing.get_args(hint) or (Any,)
        return isinstance(value, list) and all(_ok(v, item) for v in value)
    if hint is Any:
        return True
    if hint is bool:
        return isinstance(value, bool)
    if hint is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if hint is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, hint)


@functools.lru_cache(maxsize=None)  # one for each kind of message there is
def _shape(cls: type[Message]) -> tuple[dict[str, Any], dict[str, dataclasses.Field]]:
    return typing.get_type_hints(cls), {f.name: f for f in dataclasses.fields(cls)}


def validate(msg: Any, kinds: dict[str, type[Message]]) -> type[Message]:
    """Check one message against the protocol; returns its class. Raises ProtocolError saying what's wrong."""
    if not isinstance(msg, dict):
        raise ProtocolError("a message must be a JSON object")
    if msg.get("v") != VERSION:
        raise ProtocolError(f"protocol version {msg.get('v')!r} isn't supported; this server speaks v{VERSION}")
    cls = kinds.get(msg.get("type"))  # type: ignore[arg-type]
    if cls is None:
        raise ProtocolError(f"unknown message type {msg.get('type')!r}")
    hints, fields = _shape(cls)
    extra = sorted(set(msg) - set(fields) - {"v", "type"})
    if extra:
        raise ProtocolError(f"{cls.TYPE}: unknown field(s) {', '.join(extra)}")
    for name, f in fields.items():
        if name not in msg:
            if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:  # type: ignore[misc]
                raise ProtocolError(f"{cls.TYPE}: missing {name}")
            continue
        if not _ok(msg[name], hints[name]):
            raise ProtocolError(f"{cls.TYPE}: {name} has the wrong type ({type(msg[name]).__name__})")
    return cls


def parse_client(msg: Any) -> Message:
    cls = validate(msg, CLIENT)
    return cls(**{k: v for k, v in msg.items() if k not in ("v", "type")})


__all__ = ["VERSION", "ProtocolError", "SERVER", "CLIENT", "validate", "parse_client", "field"]
