"""The browser protocol (commit 14a): JSON events over one WebSocket, version 1.

Every event is a dataclass here, and every message, in either direction, is checked by ``validate``: the right
version, a known type, exactly its fields, each of the right type. A message with another version is refused, and
the socket is closed.

Server → client: ``hello`` (who's active, the projects, the commands, whether this tab is live or read-only),
``token``, ``usage``, ``message_done``, ``tool_call``, ``meter``, ``confirm_request``, ``confirm_done``, ``status``,
``error``, ``notice``, and since commit 14b ``context_changed``, ``reads_changed``, ``plans_changed`` and
``action_done``, since 16a ``card`` and ``card_done``. Client → server: ``auth``, ``say``, ``command``,
``confirm_response``, ``cancel``, ``action`` (a panel's button, run as a slash command), since 16a
``card_response`` (Mohamed's click on an action card), and since 16b ``picker_ask`` (the Context tab's prompt bar,
answered with ``picker_progress`` and ``picker_done``).
"""

from __future__ import annotations

import dataclasses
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
    meter: dict  # the SessionMeter fields plus "text"


@dataclass(frozen=True)
class Token(Message):
    TYPE: ClassVar[str] = "token"
    kind: str  # "content" or "reasoning"
    text: str


@dataclass(frozen=True)
class Usage(Message):
    """One call's meter, from the same Reading the REPL renders: ``line`` is exactly the REPL's meter line."""

    TYPE: ClassVar[str] = "usage"
    estimated: bool
    input_tokens: int
    cached_tokens: int | None
    output_tokens: int
    reasoning_tokens: int
    call_usd: float
    line: str


@dataclass(frozen=True)
class MessageDone(Message):
    """A model reply settled: its HTML, rendered on the server (model text is never live HTML)."""

    TYPE: ClassVar[str] = "message_done"
    html: str
    reasoning_tokens: int
    id: str = ""  # commit 16e: the server's id for a reply with text, stable across reloads (highlight-to-ask)


@dataclass(frozen=True)
class Said(Message):
    """What Mohamed said, as the server took it (commit 16e): the chat shows it from here, so a reload or a take-over
    replays it with the same id. ``text`` is his, shown as text; ``ref`` is the reference chip it carried."""

    TYPE: ClassVar[str] = "said"
    id: str
    text: str
    ref: dict | None = None


@dataclass(frozen=True)
class ToolCall(Message):
    TYPE: ClassVar[str] = "tool_call"
    label: str
    ok: bool
    detail: str  # the refusal's first line, or a run's state; plain text
    output: list[str]  # a run's last output lines; plain text
    # Commit 16e: the chat's line, from app.describe.tool_line: a sentence and its mark (✓ ran, ✗ failed, • ran with
    # bad news), and the raw arguments and result behind its chevron, collapsed. All plain text, never HTML.
    text: str = ""
    mark: str = ""
    args: str = ""
    result: str = ""
    task: str = ""  # commit 18c: the plan task whose agent called it, when several run at once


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
    count: str  # "1 of 2 agents chipping away"
    waiting: int
    waiting_text: str
    behind: str  # what to say when the feed is behind; empty when it isn't
    # Commit 19b, all app.waiting's: the list that waits for Mohamed, the answers given without him, and the
    # orchestrator's summary of the plan.
    items: list[dict] = field(default_factory=list)
    without_you: list[dict] = field(default_factory=list)
    brief: str = ""


@dataclass(frozen=True)
class Meter(Message):
    """The session meter (``meter.session_meter``): the same numbers as the REPL's, never counted here."""

    TYPE: ClassVar[str] = "meter"
    input_tokens: int
    output_tokens: int
    approx: bool
    session_usd: float
    session_cap: float
    today_usd: float
    daily_cap: float
    period: str
    text: str
    bar: dict = field(default_factory=dict)  # commit 17b: the same totals in pieces (terminal.meter.bar)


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
class ContextChanged(Message):
    """The project's active set or its saved sets changed (here, in the REPL, or anywhere): refetch /api/context."""

    TYPE: ClassVar[str] = "context_changed"
    project: str


@dataclass(frozen=True)
class ReadsChanged(Message):
    """Claude's read log changed (daedalus-mcp is another process): refetch /api/reads."""

    TYPE: ClassVar[str] = "reads_changed"
    project: str


@dataclass(frozen=True)
class PlansChanged(Message):
    """A plan was submitted, revised, approved, rejected or run: refetch /api/plans. ``pending`` is the pending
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
class RunProgress(Message):
    """A plan run's structured progress for the live view and the check-in panels (commit 14c). ``data`` is plain
    values; every string in it was cleaned on the server, and the page shows it as text."""

    TYPE: ClassVar[str] = "run_progress"
    kind: str  # "run", "task", "iteration_start", "iteration", "checkin", "satisfied", "merge"
    data: dict


@dataclass(frozen=True)
class RunsChanged(Message):
    """A plan run or one of its tasks changed (here, in the REPL, or another terminal): refetch /api/runs."""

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
class PickerProgress(Message):
    """The Context tab's picker at work (commit 16b): one tool call, for the tab's own history, never the chat."""

    TYPE: ClassVar[str] = "picker_progress"
    id: str
    label: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class PickerDone(Message):
    """A picker request finished: what DeepSeek said (plain text), the pick it made if any, or why it failed. The
    page refetches /api/picks and /api/context."""

    TYPE: ClassVar[str] = "picker_done"
    id: str
    ok: bool
    text: str
    pick: str | None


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


@dataclass(frozen=True)
class PickerAsk(Message):
    """The Context tab's prompt bar: "What should Claude see?" (commit 16b)."""

    TYPE: ClassVar[str] = "picker_ask"
    id: str
    text: str


SERVER: dict[str, type[Message]] = {c.TYPE: c for c in (Hello, Token, Usage, MessageDone, ToolCall, Meter,
                                                         ConfirmRequest, ConfirmDone, Status, Error, Notice,
                                                         ContextChanged, ReadsChanged, PlansChanged, ActionDone,
                                                         RunProgress, RunsChanged, Card, CardDone, PickerProgress,
                                                         PickerDone, Said, DraftsWaiting, Activity,
                                                         Agents)}
CLIENT: dict[str, type[Message]] = {c.TYPE: c for c in (Auth, Say, Command, ConfirmResponse, Cancel, Action,
                                                         CardResponse, PickerAsk, ShowDrafts)}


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


def validate(msg: Any, kinds: dict[str, type[Message]]) -> type[Message]:
    """Check one message against the protocol; returns its class. Raises ProtocolError saying what's wrong."""
    if not isinstance(msg, dict):
        raise ProtocolError("a message must be a JSON object")
    if msg.get("v") != VERSION:
        raise ProtocolError(f"protocol version {msg.get('v')!r} isn't supported; this server speaks v{VERSION}")
    cls = kinds.get(msg.get("type"))  # type: ignore[arg-type]
    if cls is None:
        raise ProtocolError(f"unknown message type {msg.get('type')!r}")
    hints = typing.get_type_hints(cls)
    fields = {f.name: f for f in dataclasses.fields(cls)}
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
