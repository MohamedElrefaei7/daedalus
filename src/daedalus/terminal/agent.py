"""The DeepSeek agent: the daedalus tools and the tool-calling loop for one user turn.

* Two profiles. "chat": exactly the twelve tools in daedalus.toolset.AGENT_NAMES
  (daedalus-mcp's nine plus propose_edit and propose_lesson, which /end needs,
  and ask_user). "coder": exactly CODER_NAMES, for an agent that works in a
  worktree. "answer": exactly ANSWER_NAMES, for a question another agent
  asked (commit 19a): it reads and replies. None takes a source: proposals
  are made with source="deepseek" here, never by the model.
* A successful ask_user, ask, or reply ENDS THE TURN: no further model call is made, and
  any later tool calls in the same reply get a "not run" result.
* Each tool result is capped at 60,000 characters, with a note when cut.
* At most 12 tool rounds per user turn; then the turn stops and says so.
* ★ A reply that was cut off at max_tokens is never taken for an answer: nothing in it runs, and the model is told and goes
  on with more room (ROOM times the usual). Cut off again, the turn ends and says so.
* Refusals (PolicyError and friends) go back to the model as the tool
  result, naming the rule, so it can adjust. They don't end the turn.
* Schema errors that read_note reports are also surfaced to the user.
* Every assistant message keeps its reasoning_content, which DeepSeek
  requires on later requests that carry tools.
"""

from __future__ import annotations

import json
import logging
import secrets
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from daedalus import toolset
from daedalus.app import describe
from daedalus.app.describe import failure_line
from daedalus.core import activity, messages, roles, tools
from daedalus.core.schema import DESIGN_CATEGORIES
from daedalus.core.session import Session

from .config import Config
from .deepseek import DeepSeek, Reply
from .meter import Meter, Reading, metered_call, render
from .prompts import given_stamp, system_prompt

SOURCE = "deepseek"
MAX_TOOL_ROUNDS = 12
MAX_RESULT_CHARS = 60_000

log = logging.getLogger("daedalus.terminal")

_STR = {"type": "string"}
_OPT_STR = {"type": "string"}  # optional: left out of "required"; a null the model sends is dropped
_OPT_INT = {"type": "integer"}

# JSON Schemas for the tool arguments. Property names match daedalus-mcp's
# (a test compares them), and none of them is "source".
PARAMETERS: dict[str, dict[str, Any]] = {
    "get_scope": {"type": "object", "properties": {}},
    "list_notes": {"type": "object", "properties": {
        "folder": {**_OPT_STR, "description": "top-level folder, e.g. 'decisions'"},
        "type": {**_OPT_STR, "description": "note type, e.g. 'practice'"},
        "status": {**_OPT_STR, "description": "draft, proposed, accepted, superseded, or INVALID"},
    }},
    "read_note": {"type": "object", "properties": {
        "ref": {**_STR, "description": "'vault:path/to/note.md' or a bare wikilink target"},
    }, "required": ["ref"]},
    "search": {"type": "object", "properties": {
        "query": {**_STR, "description": "full-text query"},
        "limit": {"type": "integer", "description": f"max hits, default 20, capped at {toolset.MAX_SEARCH}"},
    }, "required": ["query"]},
    "backlinks": {"type": "object", "properties": {
        "ref": {**_STR, "description": "the note, named like read_note's ref"},
    }, "required": ["ref"]},
    "list_files": {"type": "object", "properties": {
        "subdir": {**_STR, "description": "repo-relative folder; empty for the whole repo"},
    }},
    "read_code": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "repo-relative file path"},
        "start_line": {**_OPT_INT, "description": "1-based first line"},
        "end_line": {**_OPT_INT, "description": "1-based last line, inclusive"},
    }, "required": ["rel_path"]},
    "propose_note": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "path in the vault, e.g. 'inbox/idea.md'"},
        "content": {**_STR, "description": "the whole note"},
        "summary": {**_STR, "description": "one line, at most 200 characters"},
        "vault": {**_OPT_STR, "description": "'shared' for the shared inbox; omit for the active project"},
    }, "required": ["rel_path", "content", "summary"]},
    "find_precedent": {"type": "object", "properties": {
        "topic": {**_STR, "description": "a few words about the choice, e.g. 'storage database'"},
        "category": {**_OPT_STR, "enum": list(DESIGN_CATEGORIES), "description": "the design category"},
    }, "required": ["topic"]},
    "ask_user": {"type": "object", "properties": {
        "question": {**_STR, "description": "the design question, one sentence"},
        "category": {**_STR, "enum": list(DESIGN_CATEGORIES), "description": "the design category"},
        "options": {"type": "array", "items": _STR, "minItems": 2, "description": "the choices, at least two"},
        "context_refs": {"type": "array", "items": _STR, "minItems": 1,
                         "description": "wikilinks to notes giving context, e.g. ['[[usgs-fetcher]]']"},
    }, "required": ["question", "category", "options", "context_refs"]},
    "ask": {"type": "object", "properties": {
        "to": {**_STR, "description": "an agent's name, or 'orchestrator'"},
        "question": {**_STR, "description": f"one question, at most {messages.MAX_TEXT:,} characters"},
        "about": {"type": "array", "items": _STR, "maxItems": messages.MAX_ABOUT,
                  "description": "files (worktree-relative) or notes it's about; [] if none"},
    }, "required": ["to", "question"]},
    "need_package": {"type": "object", "properties": {
        "name": {**_STR, "description": "its name, e.g. 'vitest'"},
        "origin": {**_STR, "enum": ["npm", "python"], "description": "where it's from"},
        "use": {**_STR, "description": "what it's for, one line in everyday words, at most 80 characters"},
        "program_uses_it": {"type": "boolean", "description": "true if the finished program needs it"},
    }, "required": ["name", "origin", "use"]},
    "placeholder": {"type": "object", "properties": {
        "what": {**_STR, "description": "what isn't decided, in everyday words, at most 80 characters"},
        "rel_path": {**_STR, "description": "the file it's in, one of yours"},
        "stands": {**_STR, "description": "the exact text that's there for now"},
    }, "required": ["what", "rel_path", "stands"]},
    "tell": {"type": "object", "properties": {
        "to": {**_STR, "description": "an agent's name, or 'orchestrator'"},
        "text": {**_STR, "description": f"at most {messages.MAX_TEXT:,} characters"},
    }, "required": ["to", "text"]},
    "reply": {"type": "object", "properties": {
        "answer": {**_STR, "description": "the answer, or what's missing"},
        "known": {"type": "boolean", "description": "false if you don't know"},
    }, "required": ["answer", "known"]},
    "write_note": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "the new note, e.g. 'components/parser.md'"},
        "content": {**_STR, "description": "the whole note, frontmatter included"},
        "summary": {**_STR, "description": "one line, at most 200 characters"},
    }, "required": ["rel_path", "content", "summary"]},
    "edit_note": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "the note to change"},
        "old": {**_STR, "description": "text that occurs exactly once in the note"},
        "new": {**_STR, "description": "what it becomes"},
        "summary": {**_STR, "description": "one line, at most 200 characters"},
    }, "required": ["rel_path", "old", "new", "summary"]},
    "propose_edit": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "the note to replace, e.g. 'CONTEXT.md', 'inbox/idea.md' or "
                                            "'decisions/storage-engine.md'"},
        "content": {**_STR, "description": "the complete new file"},
        "summary": {**_STR, "description": "one line, at most 200 characters"},
        "vault": {**_OPT_STR, "description": "'shared' for the shared inbox; omit for the active project"},
    }, "required": ["rel_path", "content", "summary"]},
    "edit_code": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "worktree-relative file path"},
        "old": {**_STR, "description": "the exact text to replace; must occur exactly once"},
        "new": {**_STR, "description": "the replacement text"},
    }, "required": ["rel_path", "old", "new"]},
    "write_code": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "worktree-relative file path"},
        "content": {**_STR, "description": "the whole file, at most 64 KB"},
    }, "required": ["rel_path", "content"]},
    "delete_code": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "worktree-relative file path"},
    }, "required": ["rel_path"]},
    "run": {"type": "object", "properties": {
        "argv": {"type": "array", "items": _STR, "minItems": 1,
                 "description": "the command as a list, e.g. [\"pytest\", \"-q\"]"},
    }, "required": ["argv"]},
    "lint": {"type": "object", "properties": {}},
    "report_already_satisfied": {"type": "object", "properties": {
        "evidence": {**_STR, "description": "what you read and ran that shows the goal already holds, one paragraph"},
    }, "required": ["evidence"]},
    "propose_lesson": {"type": "object", "properties": {
        "rel_path": {**_STR, "description": "file name in the shared inbox/, e.g. 'git-hooks-path.md'"},
        "content": {**_STR, "description": "the whole lesson note"},
        "summary": {**_STR, "description": "one line, at most 200 characters"},
    }, "required": ["rel_path", "content", "summary"]},
}
for _schema in PARAMETERS.values():
    _schema["additionalProperties"] = False

# The browser chat (commit 16a): the chat tools plus act, which the front end's actor runs (``Actor``): free acts
# at once, card acts as an action card that ends the turn. The REPL keeps the chat profile and its slash commands.
PROFILES: dict[str, tuple[str, ...]] = {"chat": toolset.AGENT_NAMES, "coder": toolset.CODER_NAMES, "answer": toolset.ANSWER_NAMES,
                                        "ui": toolset.AGENT_NAMES + ("act",) + toolset.ORCHESTRATOR_NAMES,
                                        "planning": ("read_note", "read_code"),  # and its actor's: looking, and one thing to hand in (app.briefing)
                                        "event": toolset.READ_NAMES + ("act",) + toolset.ORCHESTRATOR_NAMES}
ACTOR_TOOLS = ("act",) + toolset.ORCHESTRATOR_NAMES  # their spec and their running come from the actor, never from toolset
ACTOR_PROFILES = ("ui", "event", "planning")  # the profiles that run tools through a front end's actor, and only they


def tools_for(profile: str) -> list[dict[str, Any]]:
    return [
        {"type": "function", "function": {
            "name": name, "description": toolset.description(name, SOURCE, profile), "parameters": PARAMETERS[name],
        }}
        for name in PROFILES[profile] if profile not in ACTOR_PROFILES or name not in ACTOR_TOOLS
    ]


# The tools arrays, built once in a fixed order: they're part of the cached prefix.
TOOLSETS: dict[str, list[dict[str, Any]]] = {profile: tools_for(profile) for profile in PROFILES}
TOOLS = TOOLSETS["chat"]
# Who a profile's conversation is in the activity feed (commit 17a), unless a loop around it already said.
FEED_NAMES = {"chat": "orchestrator", "ui": "orchestrator", "event": "orchestrator", "coder": roles.DEFAULT, "answer": roles.DEFAULT,
              "planning": "orchestrator"}
PROPOSING = ("propose_note", "propose_edit", "propose_lesson", "ask_user")
DRAFTING = ("propose_note", "propose_edit", "propose_lesson")  # commit 16e: in the browser, each gets its card
ENDS_TURN = ("ask_user", "report_already_satisfied", "ask", "need_package", "reply")
ROOM, MOST_TOKENS = 4, 393_216  # a reply after one that was cut off may be this many times longer; the API's own limit


def more_room(cfg: Config) -> int:
    """The limit on the reply after one that was cut off."""
    return min(ROOM * cfg.max_tokens, MOST_TOKENS)

CUT_OFF = ("[From Daedalus, not Mohamed] Your last reply was cut off: it reached the limit on one reply, which counts your thinking. "
           "Nothing in it was kept and nothing ran. Think briefly, and act now. If you're writing files, write a small part "
           "first with one tool call, then add to it in the next ones.")
SIMPLER = ("[From Daedalus, not Mohamed] Mohamed doesn't write code, and your last reply used words he doesn't use: {words}. He hasn't seen it. "
           "Say the same thing again in everyday words, without those.")
NOT_RUN = "Not run: ask_user ended this turn. Wait for Mohamed's answer."
NOT_RUN_CLAIM = "Not run: report_already_satisfied ended this turn. The loop verifies the claim now."
NOT_RUN_ASK = "Not run: ask ended this turn. Go on when the answer comes."
NOT_RUN_REPLY = "Not run: reply ended this turn."
NOT_RUN_CARD = "Not run: an action card ended this turn (one card per turn). Wait for Mohamed's click."
NOT_RUN_HANDED_IN = "Not run: you had already handed in your answer."
AWAITING = "awaiting_mohamed"
PROPOSED = "proposed"
ENDS_TURN_STATUSES = (AWAITING, PROPOSED)  # an actor's result with one of these ends the turn


class Now(Protocol):
    """How every plan stands at one moment (``app.standing.Now``)."""

    @property
    def stamp(self) -> Any: ...
    @property
    def text(self) -> str: ...
    def beside(self, message: str) -> str: ...
    def instead(self, message: str) -> str: ...


class _Fresh:
    """★ One call against the records (commit 24.0): how the plans stood just before it, and whether that still held when it ended. What's
    streamed stops being shown as soon as it's out of date."""

    def __init__(self, read: Callable[[], Now] | None, holds: bool, ev: "Events") -> None:
        self.read, self.ev = read, ev
        self.before = read() if read is not None else None
        self.checks = holds and self.before is not None and self.before.stamp is not None
        self.after = self.before
        self.held: bool | None = None  # known at the first word he'd see
        self.stale = False
        self.words: Callable[[str], list[str]] | None = None  # the technical words in a reply to him (commit 25d)
        self.simpler: Callable[[str], str] = lambda text: text
        self.technical: list[str] = []
        self.last = False  # it was asked to say it more simply already

    def _moved(self) -> bool:
        self.after = self.read() if self.checks and self.read is not None else self.after
        return self.checks and self.after is not None and self.after.stamp != self.before.stamp  # type: ignore[union-attr]

    def messages(self) -> list[dict[str, Any]]:
        return [{"role": "user", "content": self.before.text}] if self.before is not None and self.before.text else []

    def delta(self, kind: str, text: str) -> None:
        if kind == "content" and text and self.held is None:
            self.held = self._moved()
        self.ev.delta("held" if self.held and kind == "content" else kind, text)

    def rows(self, again: bool) -> Callable[[Reply], list[tuple[str, str]]]:
        """What the feed keeps of the reply. ★ One that's out of date is never recorded as what it said."""
        def keep(reply: Reply) -> list[tuple[str, str]]:
            self.stale = self._moved()
            if self.stale:
                return [("tool", describe.WROTE_AGAIN if again else describe.WROTE_AGAIN_TWICE)] + ([] if again else [("records", self.instead(reply))])
            found = self.words(reply.content) if self.words is not None else []
            if found and not self.last and not reply.ordered_tool_calls():
                self.technical = found
                return [("tool", describe.SAYS_SIMPLER)]
            if found:
                reply.content = self.simpler(reply.content)
            return [("agent", reply.content), ("records", self.beside(reply))]
        return keep

    def beside(self, reply: Reply) -> str:
        return self.after.beside(reply.content) if self.after is not None and reply.content.strip() else ""

    def instead(self, reply: Reply) -> str:
        return self.after.instead(reply.content) if self.after is not None else ""


class Actor(Protocol):
    """What runs the actor's tools for the ui, event and planning profiles: the front end, which owns the cards (``app.acts``),
    or one turn's job (``app.briefing``)."""

    def specs(self) -> list[dict[str, Any]]: ...  # the tools' specs, after the profile's own, in a fixed order
    def names(self) -> tuple[str, ...]: ...
    def run(self, name: str, raw_args: str) -> "ToolOutcome": ...  # a result whose status ends the turn, ends it
    # Optional (commit 16e): ``for_model(text)``, every tool result as the model gets it (the browser rewrites
    # slash commands into acts); ``drafted(ids, notes)``, the cards for what this round's propose calls queued.


def call_tool(session: Session, name: str, args: dict[str, Any],
              edit_log: tools.EditLog | None = None, claims: bool = False, profile: str = "chat",
              place: messages.Place | None = None, lint: Callable[[], str] | None = None) -> dict[str, Any]:
    """Run one tool. source is fixed here; the model can't pass it (the schemas refuse extras). The browser's
    profile (``ui``) gets the browser's wording for where Mohamed approves (``toolset.QUEUED``)."""
    client = "browser" if profile in ("ui", "event") else "terminal"
    if name == "report_already_satisfied":
        return toolset.report_already_satisfied(session, args["evidence"], allowed=claims)
    if name == "lint":  # what the loop runs after the try, on the same files
        with activity.action(session, "lint"):
            return {"lint": lint() if lint is not None else "There's nothing to lint here."}
    if name in ("ask", "tell", "need_package", "placeholder", "write_note", "edit_note"):
        return getattr(toolset, name)(session, place, **args)
    if name == "reply":
        return toolset.reply(session, args["answer"], args["known"], to=place.asker if place else "")
    if name == "find_precedent":
        return toolset.find_precedent(session, **args, asker={"coder": "worker", "answer": "answer", "event": "event"}.get(profile, "agent"))
    if name in ("edit_code", "write_code", "delete_code"):
        return getattr(toolset, name)(session, **args, edit_log=edit_log)
    if name in ("propose_note", "propose_edit"):
        fn = getattr(toolset, name)
        return fn(session, SOURCE, args["rel_path"], args["content"], args["summary"], args.get("vault"),
                  client=client)
    if name == "propose_lesson":
        return toolset.propose_lesson(session, SOURCE, args["rel_path"], args["content"], args["summary"],
                                      client=client)
    if name == "ask_user":
        return toolset.ask_user(session, SOURCE, args["question"], args["category"], args["options"],
                                args["context_refs"], client=client)
    fn = getattr(toolset, name)
    return fn(session, **args)


def cap_result(text: str) -> str:
    if len(text) <= MAX_RESULT_CHARS:
        return text
    note = (f"\n[truncated: showing {MAX_RESULT_CHARS:,} of {len(text):,} characters. Narrow the request, "
            "e.g. read_code with start_line/end_line or list_files with subdir.]")
    return text[:MAX_RESULT_CHARS] + note


@dataclass
class ToolOutcome:
    name: str
    args: dict[str, Any]
    ok: bool
    text: str  # what goes back to the model
    schema_errors: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None


def run_tool(session: Session, name: str, raw_args: str, profile: str = "chat",
             edit_log: tools.EditLog | None = None, claims: bool = False,
             place: messages.Place | None = None, lint: Callable[[], str] | None = None) -> ToolOutcome:
    """Execute one model tool call; every failure becomes a tool result, never an exception."""
    names = PROFILES[profile]
    if name not in names:
        return ToolOutcome(name, {}, False, f"Unknown tool {name!r}. Tools: {', '.join(names)}.")
    try:
        args = json.loads(raw_args or "{}")
        if not isinstance(args, dict):
            raise ValueError("arguments must be a JSON object")
        args = {k: v for k, v in args.items() if v is not None}  # null means "not given"
    except ValueError as e:
        return ToolOutcome(name, {}, False, f"Arguments for {name} aren't valid JSON ({e}); send a JSON object.")
    allowed = set(PARAMETERS[name]["properties"])
    extra = sorted(set(args) - allowed)
    missing = [k for k in PARAMETERS[name].get("required", []) if k not in args]
    if extra or missing:
        parts = []
        if extra:
            parts.append(f"unknown argument(s) {', '.join(extra)}")
        if missing:
            parts.append(f"missing {', '.join(missing)}")
        return ToolOutcome(name, args, False, f"{name}: {'; '.join(parts)}. Allowed: {', '.join(sorted(allowed))}.")
    try:
        result = call_tool(session, name, args, edit_log, claims, profile, place, lint)
    except Exception as e:
        text = toolset.error_text(e)
        if text is None:
            log.exception("tool %s failed", name)
            text = f"internal error in {name} ({type(e).__name__}: {e})"
        return ToolOutcome(name, args, False, text)
    errors = list(result.get("schema_errors") or []) if name == "read_note" else []
    return ToolOutcome(name, args, True, cap_result(json.dumps(result, ensure_ascii=False)), errors, result)


def tool_label(name: str, args: dict[str, Any]) -> str:
    """The one-line form shown in the terminal: → read_note shared:practices/red-test-first.md"""
    main = {"read_note": "ref", "backlinks": "ref", "search": "query", "list_files": "subdir",
            "read_code": "rel_path", "list_notes": "folder", "edit_code": "rel_path", "write_code": "rel_path",
            "delete_code": "rel_path", "ask": "to", "tell": "to", "need_package": "name", "placeholder": "what", "write_note": "rel_path", "edit_note": "rel_path"}.get(name)
    if name == "run":
        argv = args.get("argv") or []
        return f"→ run {' '.join(str(a) for a in argv)}".rstrip()
    if name in ("propose_note", "propose_edit"):
        target = f"{args.get('vault') or ''}:{args.get('rel_path', '')}".lstrip(":")
        return f"→ {name} {target}"
    if name == "propose_lesson":
        return f"→ propose_lesson shared:inbox/{args.get('rel_path', '')}"
    if name == "act":
        return f"→ act {args.get('command', '')}".rstrip()
    value = args.get(main) if main else None
    return f"→ {name} {value}" if value else f"→ {name}"


class Events:
    """What the REPL shows. Every method is optional to override."""

    def call_start(self) -> None: ...
    def delta(self, kind: str, text: str) -> None: ...
    def reading(self, reading: Reading) -> None: ...
    def call_done(self, reply: Reply, reading: Reading) -> None: ...
    def tool(self, outcome: ToolOutcome) -> None: ...
    def schema_errors(self, ref: str, errors: list[str]) -> None: ...
    def stopped(self, message: str) -> None: ...
    def asked(self, result: dict[str, Any]) -> None: ...
    def end(self) -> None: ...  # nothing more is streaming: a front end settles its live view
    def taken_back(self, why: str) -> None: ...  # what was streamed of this reply doesn't count: it goes (commit 24.0)
    def records(self, text: str) -> None: ...  # what the records say, beside or instead of a reply


@dataclass
class TurnResult:
    answer: str
    rounds: int  # tool rounds run
    stopped: bool  # hit MAX_TOOL_ROUNDS
    asked: dict[str, Any] | None = None  # ask_user's result, when it ended the turn
    claimed: dict[str, Any] | None = None  # report_already_satisfied's result, when it ended the turn
    question: dict[str, Any] | None = None  # ask's result: the turn waits for its answer (commit 19a)
    reply: dict[str, Any] | None = None  # reply's result, when an answering call ended its turn
    card: dict[str, Any] | None = None  # act's result, when a card ended the turn
    cut_off: bool = False  # its last reply reached the limit, so it hadn't finished
    outrun: bool = False  # the plans moved twice while it was written, so ``answer`` is the records' own words


class Agent:
    """A conversation: the fixed system prompt, history, and the metered calls."""

    def __init__(self, session: Session, ds: DeepSeek, cfg: Config, session_id: str,
                 meter: Meter | None = None, profile: str = "chat", run_id: str | None = None,
                 run_cap: float | None = None, claims: bool = False, actor: Actor | None = None,
                 role: roles.Role | None = None, place: messages.Place | None = None,
                 lint: Callable[[], str] | None = None, now: Callable[[], Now] | None = None, holds: bool = True) -> None:
        if profile not in PROFILES:
            raise ValueError(f"unknown agent profile {profile!r}")
        if (profile in ACTOR_PROFILES) != (actor is not None):
            raise ValueError("the ui, event and planning profiles, and only they, run tools through an actor")
        if profile == "coder" and session.worktree is None:
            raise ValueError("the coder profile needs a session with a worktree")
        self.session = session
        self.ds = ds
        self.cfg = cfg
        self.session_id = session_id
        self.meter = meter or Meter()
        self.profile = profile
        self.run_id, self.run_cap = run_id, run_cap  # a goal run's tag and budget, checked before every call
        self.now, self.holds = now, holds  # how every plan stands, read before each call; whether a reply it outran is written again
        self.lint = lint  # what the lint tool runs: this work's changes, against its start
        self.claims = claims  # report_already_satisfied works only in a plan task's run
        self.actor = actor
        self.tools = TOOLSETS[profile] + (actor.specs() if actor is not None else [])
        self.place = place  # whose try this is, for ask and tell; for reply, whose question it is
        self.role = role  # which agent this is, when it works in code (commit 18b): its note goes into the prompt
        self.feed_name = role.slug if role is not None else FEED_NAMES[profile]
        self.wording: tuple[Callable[[str], list[str]], Callable[[str], str]] | None = None  # (the technical words in a reply, the reply without), for one turn
        self.system, self._given = system_prompt(session, profile, role), given_stamp(session)
        self.history: list[dict[str, Any]] = []
        self.tool_calls = 0  # tools run this conversation
        self.proposals: list[str] = []  # ids of proposals made this conversation, in order
        self.edit_log = tools.EditLog()  # this conversation's code edits (coder mode)
        self.runs: list[dict[str, Any]] = []  # this conversation's run results: exit code, duration, timed out
        self.conversation = secrets.token_hex(8)
        self.held: list[str] = []  # the files whose contents are in ``history`` (commit 21b): the graph lights them

    def rebuild(self, session: Session) -> None:
        """Point at a new session (a /pull or /drop) and rebuild the system prompt; history is kept."""
        self.session = session
        self.system, self._given = system_prompt(session, self.profile, self.role), given_stamp(session)

    def _still_given(self) -> None:
        """★ A lesson or practice Mohamed took back or kept counts from the next call on, in work already going too (commit 23.0)."""
        if given_stamp(self.session) != self._given:
            self.rebuild(self.session)

    def _hold(self, held: list[str]) -> None:
        if held != self.held:
            self.held = held
            activity.hold(self.conversation, self.session.active, held)

    def forget(self) -> None:
        """This conversation is over, so its agent isn't working from its files any more."""
        with activity.acting_unless_set(self.feed_name, self.session):
            self._hold([])

    def one_shot(self, system: str, user: str) -> str:
        """One metered call outside the conversation, with no tools: it can't act, and history is untouched."""
        with activity.acting_unless_set(self.feed_name, self.session):
            for room in (None, more_room(self.cfg)):
                reply, reading = metered_call(self.ds, self.meter, self.cfg, self.session_id,
                                              [{"role": "system", "content": system}, {"role": "user", "content": user}],
                                              None, run_id=self.run_id, run_cap=self.run_cap, room=room)
                log.info("session %s one-shot call: %s%s", self.session_id, render(reading), " (cut off)" if reply.cut_off else "")
                if not reply.cut_off:
                    return reply.content.strip()
        return ""  # ★ cut off twice: nothing half-written is used

    def messages(self) -> list[dict[str, Any]]:
        return [{"role": "system", "content": self.system}, *self.history]

    def turn(self, text: str, events: Events | None = None) -> TurnResult:
        """Answer one user message, running tools as the model asks, at most MAX_TOOL_ROUNDS rounds.

        If anything raises (a cap, an API error, an interrupt), the turn is
        rolled back out of history so the next turn starts clean.
        """
        with activity.acting_unless_set(self.feed_name, self.session):
            return self._turn(text, events)

    def _turn(self, text: str, events: Events | None) -> TurnResult:
        ev = events or Events()
        mark, had = len(self.history), self.held
        self.history.append({"role": "user", "content": text})
        try:
            rounds, cuts, room, outrun, simpler = 0, 0, None, 0, False
            while True:
                ev.call_start()
                self._still_given()
                fresh = _Fresh(self.now, self.holds, ev)
                if self.wording is not None:
                    fresh.words, fresh.simpler, fresh.last = *self.wording, simpler
                reply, reading = metered_call(
                    self.ds, self.meter, self.cfg, self.session_id, [*self.messages(), *fresh.messages()], self.tools, rows=fresh.rows(not outrun),
                    on_reading=ev.reading, on_delta=fresh.delta, run_id=self.run_id, run_cap=self.run_cap, room=room,
                )
                if reply.cut_off or fresh.stale:
                    ev.taken_back(describe.CUT_OFF if reply.cut_off else describe.WROTE_AGAIN if not outrun else describe.WROTE_AGAIN_TWICE)
                ev.call_done(reply, reading)
                log.info("session %s call: %s%s", self.session_id, render(reading), " (cut off)" if reply.cut_off else "")
                if reply.cut_off:
                    # ★ Its thinking and a half-written call go: neither is whole, and a call that isn't would be refused.
                    cuts, room = cuts + 1, more_room(self.cfg)
                    self.history.append({"role": "user", "content": CUT_OFF})
                    if cuts > 1:
                        ev.stopped(describe.CUT_OFF_TWICE)
                        return TurnResult("", rounds, False, cut_off=True)
                    continue
                cuts = 0
                if fresh.stale:  # ★ a plan moved while it was written: nothing in it is said or run, and it's written again once
                    outrun += 1
                    if outrun > 1:
                        said = fresh.instead(reply)
                        self.history.append({"role": "assistant", "content": said})
                        ev.records(said)
                        return TurnResult(said, rounds, False, outrun=True)
                    continue
                if fresh.technical:  # ★ he didn't ask for the technical version: it's said once more, and after that the words are changed here
                    simpler = True
                    ev.taken_back(describe.SAYS_SIMPLER)
                    self.history.append({"role": "user", "content": SIMPLER.format(words=", ".join(fresh.technical))})
                    continue
                self.history.append(reply.message())
                if beside := fresh.beside(reply):
                    ev.records(beside)
                calls = reply.ordered_tool_calls()
                if not calls:
                    return TurnResult(reply.content, rounds, False)
                asked: dict[str, Any] | None = None
                claimed: dict[str, Any] | None = None
                carded: dict[str, Any] | None = None
                said: dict[str, dict[str, Any]] = {}  # ask's or reply's result
                drafts: list[tuple[str, str]] = []  # (proposal id, DeepSeek's summary) queued this round
                for call in calls:
                    if asked is not None or claimed is not None or carded is not None or said:
                        # the turn ended; every call still needs a result
                        self.history.append({"role": "tool", "tool_call_id": call.id,
                                             "content": NOT_RUN if asked is not None else
                                             NOT_RUN_ASK if "ask" in said else NOT_RUN_REPLY if said else
                                             NOT_RUN_CLAIM if claimed is not None else
                                             NOT_RUN_CARD if carded.get("status") == AWAITING else NOT_RUN_HANDED_IN})
                        continue
                    with activity.tool_call() as acted:
                        if self.actor is not None and call.name in self.actor.names():
                            outcome = self.actor.run(call.name, call.arguments)
                        else:
                            outcome = run_tool(self.session, call.name, call.arguments, self.profile, self.edit_log,
                                               self.claims, self.place, self.lint)
                    for_model = getattr(self.actor, "for_model", None)
                    if for_model is not None:
                        outcome.text = for_model(outcome.text)
                    if outcome.ok and outcome.name == "run" and outcome.result:
                        self.runs.append({k: outcome.result[k] for k in ("exit_code", "duration_s", "timed_out")}
                                         | {"argv": outcome.args.get("argv")})
                    log.info("session %s %s %s", self.session_id, tool_label(outcome.name, outcome.args),
                             "ok" if outcome.ok else f"refused: {failure_line(outcome.text, 400)}")
                    activity.result(acted, self.session, outcome.name, describe.tool_result(
                        outcome.name, outcome.args, outcome.ok, outcome.result, outcome.text), outcome.ok)
                    self._hold(self.held + [t for t in dict.fromkeys(activity.reads_of(acted)) if t not in self.held])
                    ev.tool(outcome)
                    self.tool_calls += 1
                    if outcome.ok and outcome.name in PROPOSING and outcome.result:
                        self.proposals.append(outcome.result["id"])
                        if outcome.name in DRAFTING:
                            drafts.append((outcome.result["id"], str(outcome.args.get("summary", ""))))
                    if outcome.schema_errors:
                        ev.schema_errors(str(outcome.args.get("ref", "")), outcome.schema_errors)
                    self.history.append({"role": "tool", "tool_call_id": call.id, "content": outcome.text})
                    if outcome.ok and outcome.name == "ask_user":
                        asked = outcome.result
                    elif outcome.ok and outcome.name == "report_already_satisfied":
                        claimed = outcome.result
                    elif outcome.ok and outcome.name in ("ask", "need_package", "reply"):
                        said = {"reply" if outcome.name == "reply" else "ask": outcome.result}
                    elif (outcome.ok and self.actor is not None and outcome.name in self.actor.names()
                          and (outcome.result or {}).get("status") in ENDS_TURN_STATUSES):
                        carded = outcome.result  # ★ a card or a pick: no further model call this turn, one at most
                rounds += 1
                drafted = getattr(self.actor, "drafted", None)
                if drafts and drafted is not None:
                    # ★ Commit 16e: what this round drafted gets its cards now, and the turn ends, as with any card.
                    # The cards are the server's (apply_proposal's), never DeepSeek's; only Mohamed's click applies.
                    with activity.quiet():
                        carded = drafted(drafts) or carded
                if asked is not None:  # no further model call this turn
                    ev.asked(asked)
                    return TurnResult(reply.content, rounds, False, asked)
                if claimed is not None:
                    return TurnResult(reply.content, rounds, False, None, claimed)
                if said:
                    return TurnResult(reply.content, rounds, False, question=said.get("ask"), reply=said.get("reply"))
                if carded is not None:
                    return TurnResult(reply.content, rounds, False, card=carded)
                if rounds >= MAX_TOOL_ROUNDS:
                    message = (f"Stopped after {MAX_TOOL_ROUNDS} tool rounds without an answer. Ask again more "
                               "narrowly, or say what to look at.")
                    ev.stopped(message)
                    return TurnResult(reply.content, rounds, True)
        except BaseException:
            del self.history[mark:]
            self._hold(had)  # what this turn read went with it
            raise
