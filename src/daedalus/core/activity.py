"""The activity feed (commit 17a): what each agent is doing, action by action, for the workspace to show.

One SQLite file, ``~/.local/state/daedalus/activity.sqlite`` (WAL, mode 0600), apart from the queue: it's written all
the time and is safe to lose. Two tables matter:

* ``events``: a ``start`` row before each action and an ``end`` row after it, sharing a ``span``. Who (``agent``), on
  what (``kind``, ``target_kind``, ``target``), how it ended (``outcome``), and one plain sentence (``label``, from
  ``app.describe.doing``). ★ Never file contents, and never an absolute path.
* ``transcript``: what the agent said, what Mohamed said, and a tool's result in the form the chat shows it. At most
  4,000 characters a row, and a cut row says so. ★ An action on a file on the secrets list has no transcript, however
  it ended.

★ Recorded at the lowest shared point: the core functions (``@recorded`` or ``with action(...)``) and the model
client, never in each tool. A recorded function called by another one is part of that action, not one of its own.

★ Who is acting is context, not an argument: ``acting(agent, session, ...)`` sets it where a session or a loop
starts. ``mohamed()`` is his own work (a panel, a command he typed), which isn't an agent's and isn't recorded. With
neither set, the event says ``agent = unknown``, and a test fails.

★ The feed never stops an agent. Nothing here raises into an action: a write that fails is kept in memory (the newest
``PENDING_MAX``) and tried again before the next one, and until then ``behind()`` says why.
"""

from __future__ import annotations

import contextlib
import contextvars
import fcntl
import functools
import json
import logging
import os
import posixpath
import re
import secrets
import sqlite3
import threading
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator

if TYPE_CHECKING:
    from .session import Session

log = logging.getLogger("daedalus.activity")

UNKNOWN = "unknown"
KEEP_DAYS = 30
BODY_MAX = 4_000
SNAPSHOT = 200  # the events a new tab starts from
PENDING_MAX = 2_000  # writes kept in memory while the file can't be written
BUSY_MS = 250  # an action waits at most this long for the file
OUTSIDE = "(outside the project)"

KINDS = ("read", "write", "search", "ask", "answer", "run", "lint", "say", "state")
PHASES = ("start", "end")
OUTCOMES = ("ok", "refused", "failed")
TARGET_KINDS = ("note", "file", "folder", "agent", "plan", "command")
ROLES = ("agent", "tool", "mohamed", "records")

# Each recorded action by name, and its kind. Its sentence is app.describe.DOING's, under the same name.
ACTIONS: dict[str, str] = {
    "read_note": "read", "read_code": "read", "read_context": "read", "read_head": "read", "plan_status": "read",
    "list_plans": "read", "read_runs": "read", "list_files": "read", "code_links": "read",
    "list_notes": "search", "search": "search", "backlinks": "search", "find_precedent": "search",
    "where_is": "search", "find_files": "search", "search_code": "search",
    "propose_note": "write", "propose_edit": "write", "submit_plan": "write", "revise_plan": "write",
    "write_log": "write", "write_note": "write", "edit_note": "write", "edit_code": "write", "write_code": "write", "delete_code": "write",
    "propose_context": "write",
    "ask_user": "ask", "card": "ask", "ask": "ask", "show_plan": "ask", "tell": "ask", "need_package": "ask", "placeholder": "state", "waiting": "ask", "reply": "answer", "escalate": "ask",
    "save_for_claude": "ask", "read_messages": "read", "brief": "state", "summarize": "state", "rework": "state", "order": "state", "open_questions": "read", "suggest_answer": "ask",
    "run": "run", "lint": "lint", "say": "say",
    "get_scope": "state", "act": "state", "report_already_satisfied": "state", "failed_call": "state", "event_turn": "state",
}

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS event_kinds (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS event_phases (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS event_outcomes (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS target_kinds (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS transcript_roles (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,  -- the feed's order
    span        TEXT NOT NULL,                      -- groups an action's start and end
    at          TEXT NOT NULL,                      -- UTC, milliseconds
    project     TEXT NOT NULL,
    agent       TEXT NOT NULL,
    plan_run    TEXT,
    task        TEXT,
    iteration   INTEGER,
    kind        TEXT NOT NULL REFERENCES event_kinds (name),
    phase       TEXT NOT NULL REFERENCES event_phases (name),
    outcome     TEXT REFERENCES event_outcomes (name),
    target_kind TEXT REFERENCES target_kinds (name),
    target      TEXT,
    label       TEXT NOT NULL,
    CHECK ((phase = 'end') = (outcome IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS events_project ON events (project, id);
CREATE INDEX IF NOT EXISTS events_span ON events (span);
CREATE TABLE IF NOT EXISTS transcript (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events (id),
    role     TEXT NOT NULL REFERENCES transcript_roles (name),
    body     TEXT NOT NULL CHECK (length(body) <= {BODY_MAX})
);
CREATE INDEX IF NOT EXISTS transcript_event ON transcript (event_id);
CREATE TABLE IF NOT EXISTS open_spans (  -- a start with no end yet, and the process that owes it
    span     TEXT PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events (id),
    process  TEXT NOT NULL
);
"""
# What each conversation has read and still holds (commit 21b): replaced whole whenever it changes, gone when it ends.
_HELD = """CREATE TABLE IF NOT EXISTS held (
    conversation TEXT PRIMARY KEY, project TEXT NOT NULL, agent TEXT NOT NULL, targets TEXT NOT NULL, process TEXT NOT NULL
)"""
_REFERENCE = {"event_kinds": KINDS, "event_phases": PHASES, "event_outcomes": OUTCOMES,
              "target_kinds": TARGET_KINDS, "transcript_roles": ROLES}
COLUMNS = ("id", "span", "at", "project", "agent", "plan_run", "task", "iteration", "kind", "phase", "outcome",
           "target_kind", "target", "label")
_COLS = ", ".join(COLUMNS)


def _root() -> Path:
    from . import queue  # STATE_ROOT is redirected in tests, so read it at call time

    return queue.STATE_ROOT


def activity_path() -> Path:
    return _root() / "activity.sqlite"


def _procs() -> Path:
    return _root() / "activity-procs"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# Who is acting --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Who:
    agent: str | None = None  # None: nobody said, so UNKNOWN
    human: bool = False  # Mohamed himself: not recorded
    project: str = ""
    plan_run: str | None = None
    task: str | None = None
    iteration: int | None = None
    roots: tuple[str, ...] = ()  # the folders cut from paths in anything stored


_who: contextvars.ContextVar[Who] = contextvars.ContextVar("daedalus_who", default=Who())
_inside: contextvars.ContextVar[bool] = contextvars.ContextVar("daedalus_inside_action", default=False)
_calls: contextvars.ContextVar[list["Span"] | None] = contextvars.ContextVar("daedalus_calls", default=None)
_said: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("daedalus_said", default=None)


@contextlib.contextmanager
def _set(var: contextvars.ContextVar, value: Any) -> Iterator[None]:
    token = var.set(value)
    try:
        yield
    finally:
        var.reset(token)


def _roots_of(session: "Session") -> tuple[str, ...]:
    reg = session.registry
    paths = [session.worktree, *reg.projects.values(), *reg.repos.values(), reg.shared]
    found: set[str] = set()
    for path in paths:
        if path is not None:
            for text in (str(path), os.path.realpath(path)):
                found.add(text)
                found.add(text.removeprefix("/private"))
    return tuple(sorted(found, key=lambda t: (-len(t), t)))  # the longest first: a vault before the repo around it


def acting(agent: str, session: "Session | None" = None, *, plan_run: str | None = None, task: str | None = None,
           iteration: int | None = None):
    """``agent`` does everything inside. What isn't given is kept from the context around it, if that's the same
    agent: the loop says which run and task, the agent it starts says nothing."""
    cur = _who.get()
    base = cur if cur.agent == agent else Who(project=cur.project, roots=cur.roots)
    given = {k: v for k, v in (("plan_run", plan_run), ("task", task), ("iteration", iteration)) if v is not None}
    if session is not None:
        given |= {"project": session.active, "roots": _roots_of(session)}
    return _set(_who, replace(base, agent=agent, human=False, **given))


def acting_unless_set(agent: str, session: "Session"):
    """An Agent's turn: ``agent``, unless a loop around it already said who is acting."""
    return acting(_who.get().agent or agent, session)


def who() -> str | None:
    """The agent acting here, or None."""
    return _who.get().agent


def task() -> str:
    """The plan task the agent acting here is on, or ""."""
    return _who.get().task or ""


def mohamed():
    """Mohamed's own work: not recorded. Inside an agent's turn it changes nothing (an agent's ``act`` runs his
    commands, and stays the agent's)."""
    cur = _who.get()
    return contextlib.nullcontext() if cur.agent is not None else _set(_who, replace(cur, human=True))


def quiet():
    """The server's own bookkeeping during an agent's turn (making its cards): part of no action, so not recorded."""
    return _set(_inside, True)


def aside():
    """Work of its own inside another agent's action (the answer to a question, while its asker waits): recorded."""
    return _set(_inside, False)


def saying(text: str):
    """What Mohamed said to start a turn: it goes on the turn's first model call."""
    return _set(_said, [text])


# What is stored -------------------------------------------------------------------------------------

_HOME = str(Path.home())
_ABSOLUTE = re.compile(r"(?<![\w.:/~-])/(?:[^\s/'\"`]+/)+")


def scrub(text: str, roots: tuple[str, ...] = ()) -> str:
    """``text`` with every project, vault, worktree and home folder cut from the paths in it."""
    for root in roots or _who.get().roots:
        if root in text:
            text = text.replace(root + "/", "").replace(root, ".")
    return text.replace(_HOME, "~") if _HOME in text else text


def clean_target(kind: str | None, target: Any, roots: tuple[str, ...] = ()) -> str | None:
    """★ A target is relative to a vault or the checkout, or it's OUTSIDE. Never absolute, whatever the model sent."""
    if target is None:
        return None
    text = " ".join(scrub(str(target), roots).split())[:300]
    if kind in (None, "agent"):
        return text
    if kind == "command":
        return _ABSOLUTE.sub("…/", text)
    path = text.rpartition(":")[2]
    if path.startswith(("/", "~")) or ".." in path.split("/"):
        return OUTSIDE
    return text


def cut(body: str) -> str:
    """★ At most BODY_MAX characters, and a cut one says so in its last line."""
    if len(body) <= BODY_MAX:
        return body
    note = f"\n[cut: this is the start of {len(body):,} characters]"
    return body[:BODY_MAX - len(note)] + note


def _is_secret(row: dict[str, Any]) -> bool:
    from .policy import secret_match

    return (row["target_kind"] in ("note", "file") and bool(row["target"])
            and secret_match(row["target"].rpartition(":")[2]) is not None)


def outcome_of(e: BaseException) -> str:
    """``refused``: a rule, a cap or a check said no. ``failed``: anything else."""
    from daedalus.sandbox.errors import SandboxError
    from daedalus.terminal.ledger import CapExceeded

    from .context import ContextError
    from .errors import ProposalError
    from .policy import PolicyError

    return "refused" if isinstance(e, (PolicyError, ProposalError, ContextError, SandboxError, CapExceeded)) \
        else "failed"


# The file -------------------------------------------------------------------------------------------

class _Store:
    """This process's writer: one connection, one lock, and an OS lock that says the process is alive."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self.con: sqlite3.Connection | None = None
        self.pending: deque[Callable[[sqlite3.Connection], None]] = deque(maxlen=PENDING_MAX)
        self.behind: str | None = None
        self.process = secrets.token_hex(8)
        self._alive: int | None = None

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600))
        for side in ("-wal", "-shm"):  # made while the file was read-only, they'd stay read-only after it
            with contextlib.suppress(OSError):
                os.chmod(f"{self.path}{side}", 0o600)
        con = sqlite3.connect(self.path, timeout=BUSY_MS / 1000, isolation_level=None, check_same_thread=False)
        try:
            con.execute("PRAGMA journal_mode = WAL")
            con.execute("PRAGMA synchronous = NORMAL")
            con.execute("PRAGMA foreign_keys = ON")
            if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'open_spans'").fetchone() is None:
                con.executescript("BEGIN IMMEDIATE;" + _SCHEMA + "COMMIT;")
            con.execute(_HELD)
            for table, names in _REFERENCE.items():  # a value added later is a row, never a new table
                if con.execute(f"SELECT count(*) FROM {table}").fetchone()[0] < len(names):
                    con.executemany(f"INSERT OR IGNORE INTO {table} VALUES (?)", [(n,) for n in names])
        except BaseException:
            con.close()
            raise
        if self._alive is None:
            _procs().mkdir(exist_ok=True)
            self._alive = os.open(_procs() / f"{self.process}.lock", os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(self._alive, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return con

    def write(self, op: Callable[[sqlite3.Connection], None] | None) -> bool:
        """Do ``op`` (and first whatever is waiting), in order. False, and behind, if the file can't be written."""
        with self.lock:
            if op is not None:
                self.pending.append(op)
            try:
                if self.con is None:
                    self.con = self._open()
                while self.pending:
                    self.con.execute("BEGIN IMMEDIATE")
                    self.pending[0](self.con)
                    self.con.execute("COMMIT")
                    self.pending.popleft()
            except Exception as e:  # noqa: BLE001 - ★ the feed never stops an agent
                self._drop()
                if self.pending and not isinstance(e, OSError) and \
                        type(e) not in (sqlite3.OperationalError, sqlite3.DatabaseError):
                    log.exception("dropped an event that can't be stored")  # the row's fault, not the file's
                    self.pending.popleft()
                    return self.write(None)
                if self.behind is None:
                    log.warning("the activity feed is behind: %s: %s", type(e).__name__, e)
                self.behind = f"{type(e).__name__}: {e}"
                return False
            self.behind = None
            return True

    def _drop(self) -> None:
        con, self.con = self.con, None
        if con is not None:
            with contextlib.suppress(Exception):
                con.close()  # rolls an open transaction back

    def close(self) -> None:
        with self.lock:
            self._drop()
            if self._alive is not None:
                os.close(self._alive)
                self._alive = None


_store: _Store | None = None
_store_lock = threading.Lock()
_listeners: list[Callable[[], None]] = []


def _get_store() -> _Store:
    global _store
    path = activity_path()
    with _store_lock:
        if _store is None or _store.path != path:
            if _store is not None:
                _store.close()
            _store = _Store(path)
        return _store


def close() -> None:
    """Let go of the file and of this process's lock; the next event opens both again."""
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
            _store = None


def _write(op: Callable[[sqlite3.Connection], None]) -> None:
    _get_store().write(op)
    for tell in list(_listeners):
        with contextlib.suppress(Exception):
            tell()


def behind() -> str | None:
    """Why this process's events aren't in the file yet, or None. Tries again first."""
    store = _get_store()
    if store.behind is not None:
        store.write(None)
    return store.behind


@contextlib.contextmanager
def listening(tell: Callable[[], None]) -> Iterator[None]:
    """``tell()`` after every event this process writes, from whichever thread wrote it."""
    _listeners.append(tell)
    try:
        yield
    finally:
        _listeners.remove(tell)


# Recording ------------------------------------------------------------------------------------------

@dataclass
class Span:
    """One action while it runs. ``outcome`` can be set by an action that is refused without raising."""

    name: str
    row: dict[str, Any] = field(default_factory=dict)  # empty: not recorded
    outcome: str | None = None
    roots: tuple[str, ...] = ()
    ended: str | None = None  # how it ended; never put in ``row``, which may still be waiting to be written

    def say(self, role: str, body: str) -> None:
        """A transcript row on this action. ★ Never for a file on the secrets list."""
        body = scrub(body, self.roots).strip("\n")
        if not self.row or not body.strip() or _is_secret(self.row):
            return
        span, text = self.row["span"], cut(body)

        def op(con: sqlite3.Connection) -> None:
            con.execute("INSERT INTO transcript (event_id, role, body) SELECT max(id), ?, ? FROM events "
                        "WHERE span = ? HAVING max(id) IS NOT NULL", (role, text, span))

        _write(op)


def _insert(con: sqlite3.Connection, row: dict[str, Any]) -> int:
    cols = COLUMNS[1:]
    cur = con.execute(f"INSERT INTO events ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                      [row[c] for c in cols])
    return cur.lastrowid  # type: ignore[return-value]


def _begin(session: "Session | None", name: str, target_kind: str | None, target: Any, detail: str,
           project: str | None) -> Span:
    from daedalus.app import describe

    who = _who.get()
    roots = who.roots if session is None else _roots_of(session)
    where = clean_target(target_kind, target, roots)
    detail = _ABSOLUTE.sub("…/", scrub(str(detail or ""), roots))
    row = {"span": secrets.token_hex(8), "at": now(),
           "project": (session.active if session is not None else who.project or project or ""),
           "agent": who.agent or UNKNOWN, "plan_run": who.plan_run, "task": who.task, "iteration": who.iteration,
           "kind": ACTIONS[name], "phase": "start", "outcome": None, "target_kind": target_kind, "target": where,
           "label": describe.doing(name, where, detail)}
    process = _get_store().process

    def op(con: sqlite3.Connection) -> None:
        event_id = _insert(con, row)
        con.execute("INSERT INTO open_spans VALUES (?, ?, ?)", (row["span"], event_id, process))

    _write(op)
    return Span(name, row, roots=roots)


def _end(span: Span, outcome: str) -> None:
    if not span.row:
        return
    row = {**span.row, "at": now(), "phase": "end", "outcome": outcome}
    span.ended = outcome

    def op(con: sqlite3.Connection) -> None:
        _insert(con, row)
        con.execute("DELETE FROM open_spans WHERE span = ?", (row["span"],))

    _write(op)


@contextlib.contextmanager
def action(session: "Session | None", name: str, target_kind: str | None = None, target: Any = None,
           detail: str = "", *, project: str | None = None, through: bool = False) -> Iterator[Span]:
    """★ One action: ``start`` is written before the body runs and ``end`` after it, when it raises too.

    Inside another action, or while Mohamed is the one acting, nothing is written. ``through`` lets the actions
    inside this one be recorded as well (read_context's files, a command ``act`` runs)."""
    who = _who.get()
    if _inside.get() or (who.human and name != "say"):  # a model call is always some agent's: unknown, if unsaid
        yield Span(name)
        return
    try:
        span = _begin(session, name, target_kind, target, detail, project)
    except Exception:  # noqa: BLE001 - ★ the feed never stops an agent
        log.exception("couldn't record %s", name)
        span = Span(name)
    outcome = "failed"
    with _set(_inside, not through):
        try:
            yield span
            outcome = span.outcome or "ok"
        except BaseException as e:
            outcome = span.outcome or outcome_of(e)
            if isinstance(e, KeyboardInterrupt):
                span.say("tool", "stopped")
            raise
        finally:
            try:
                _end(span, outcome)
                calls = _calls.get()
                if calls is not None:
                    calls.append(span)
            except Exception:  # noqa: BLE001
                log.exception("couldn't record the end of %s", name)


def recorded(name: str, describe_target: Callable[..., tuple] = lambda *a, **k: ()) -> Callable:
    """Decorate a core function whose first argument is the Session. ``describe_target`` gets the call's arguments
    and returns ``(target_kind, target[, detail])``."""
    assert name in ACTIONS, name

    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def inner(session: "Session", *args: Any, **kwargs: Any) -> Any:
            try:
                about = describe_target(session, *args, **kwargs)
            except Exception:  # noqa: BLE001 - arguments the function itself will refuse
                about = ()
            with action(session, name, *about):
                return fn(session, *args, **kwargs)

        return inner

    return wrap


@contextlib.contextmanager
def tool_call() -> Iterator[list[Span]]:
    """Around one of a client's tool calls: collects the actions it recorded, for ``result``."""
    calls: list[Span] = []
    with _set(_calls, calls):
        yield calls


def result(calls: list[Span], session: "Session | None", tool: str, body: str, ok: bool, outcome: str = "failed") -> None:
    """Put a tool call's result, as the chat shows it, on the action it was. A call that failed before reaching any
    action (arguments that aren't valid, a tool that isn't there) is recorded as a failed call of its own."""
    if not calls and not ok:
        with tool_call() as calls, action(session, "failed_call", detail=tool) as span:
            span.outcome = outcome
    if calls:  # a refusal names the path it refused, wherever that was
        calls[-1].say("tool", body if ok else _ABSOLUTE.sub("…/", scrub(body, calls[-1].roots)))


def take_said() -> str | None:
    said = _said.get()
    return said.pop() if said else None


# What an agent is working from (commit 21b) ----------------------------------------------------------

def reads_of(calls: list[Span]) -> list[str]:
    """The files and notes these actions read, and got: a refused or failed read put nothing in the conversation."""
    out = []
    for s in calls:
        kind, target = s.row.get("target_kind"), s.row.get("target")
        if s.row.get("kind") == "read" and s.ended == "ok" and kind in ("note", "file") and target != OUTSIDE:
            vault, colon, rel = target.rpartition(":")
            out.append(f"{vault}{colon}{posixpath.normpath(rel)}")
    return out


def hold(conversation: str, project: str, targets: list[str]) -> None:
    """★ Exactly what this conversation has read and still has, by the agent acting here. Empty: it's over."""
    agent, process = _who.get().agent or UNKNOWN, _get_store().process

    def op(con: sqlite3.Connection) -> None:
        if targets:
            con.execute("INSERT OR REPLACE INTO held VALUES (?, ?, ?, ?, ?)",
                        (conversation, project, agent, json.dumps(targets), process))
        else:
            con.execute("DELETE FROM held WHERE conversation = ?", (conversation,))

    _write(op)


def holding(project: str) -> dict[str, list[str]]:
    """Each agent's files, from every conversation it has open, in the order it read them."""
    out: dict[str, list[str]] = {}
    with _reading() as con:
        if con is None or con.execute("SELECT 1 FROM sqlite_master WHERE name = 'held'").fetchone() is None:
            return out
        for agent, targets in con.execute("SELECT agent, targets FROM held WHERE project = ? ORDER BY rowid", (project,)):
            mine = out.setdefault(agent, [])
            mine += [t for t in json.loads(targets) if t not in mine]
    return out


# Startup --------------------------------------------------------------------------------------------

def startup() -> None:
    """A front end is starting: close what dead processes left open, and drop what is older than KEEP_DAYS. ★ Pruned
    here only, never during a run."""
    close_dead()
    before = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat(timespec="milliseconds")

    def op(con: sqlite3.Connection) -> None:
        old = "SELECT id FROM events WHERE at < ? AND span NOT IN (SELECT span FROM open_spans)"
        con.execute(f"DELETE FROM transcript WHERE event_id IN ({old})", (before,))
        con.execute(f"DELETE FROM events WHERE id IN ({old})", (before,))

    _write(op)


def _is_dead(process: str) -> bool:
    path = _procs() / f"{process}.lock"
    try:
        fd = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(fd)
    return True


def close_dead() -> int:
    """End every span whose process is gone, as ``failed``. Returns how many."""
    closed = 0

    def op(con: sqlite3.Connection) -> None:
        nonlocal closed
        mine = _get_store().process
        others = [p for (p,) in con.execute("SELECT process FROM open_spans WHERE process != ? UNION SELECT process FROM held "
                                            "WHERE process != ?", (mine, mine))]
        for process in [p for p in others if _is_dead(p)]:
            rows = con.execute(f"SELECT {', '.join('e.' + c for c in COLUMNS)} FROM events e JOIN open_spans o "
                               "ON o.event_id = e.id WHERE o.process = ? ORDER BY e.id", (process,)).fetchall()
            for r in rows:
                _insert(con, {**dict(zip(COLUMNS, r)), "at": now(), "phase": "end", "outcome": "failed"})
            con.execute("DELETE FROM open_spans WHERE process = ?", (process,))
            con.execute("DELETE FROM held WHERE process = ?", (process,))
            closed += len(rows)
            with contextlib.suppress(OSError):
                (_procs() / f"{process}.lock").unlink()

    _write(op)
    return closed


# Reading --------------------------------------------------------------------------------------------

@contextlib.contextmanager
def _reading() -> Iterator[sqlite3.Connection | None]:
    path = activity_path()
    if not path.exists():
        yield None
        return
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=BUSY_MS / 1000, isolation_level=None)
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'open_spans'").fetchone() is None:
            yield None  # another process is creating it right now
            return
        con.execute("BEGIN")  # one view of the file for everything read here
        yield con
    finally:
        con.close()


def _dicts(rows: Any) -> list[dict[str, Any]]:
    return [dict(zip(COLUMNS, r)) for r in rows]


def _open_in(con: sqlite3.Connection, project: str) -> list[dict[str, Any]]:
    return _dicts(con.execute(f"SELECT {', '.join('e.' + c for c in COLUMNS)} FROM open_spans o JOIN events e "
                              "ON e.id = o.event_id WHERE e.project = ? ORDER BY e.id", (project,)))


def since(event_id: int, project: str) -> list[dict[str, Any]]:
    """★ ``project``'s events after ``event_id``, oldest first. Ids are given in commit order, so asking again from
    the last id seen misses nothing and repeats nothing."""
    with _reading() as con:
        if con is None:
            return []
        return _dicts(con.execute(f"SELECT {_COLS} FROM events WHERE project = ? AND id > ? ORDER BY id",
                                  (project, event_id)))


def last_said(project: str) -> int:
    """The id of ``project``'s newest transcript row: when it moves, a window has something new to show."""
    with _reading() as con:
        row = None if con is None else con.execute(
            "SELECT t.id FROM transcript t JOIN events e ON e.id = t.event_id WHERE e.project = ? "
            "ORDER BY t.id DESC LIMIT 1", (project,)).fetchone()
        return row[0] if row else 0


def last_read(project: str, agent: str) -> str | None:
    """When ``agent`` last read something in ``project``."""
    with _reading() as con:
        row = None if con is None else con.execute(
            "SELECT at FROM events WHERE project = ? AND agent = ? AND kind = 'read' ORDER BY id DESC LIMIT 1",
            (project, agent)).fetchone()
        return row[0] if row else None


def transcript(project: str, agent: str, event: int = 0, row: int = 0, limit: int = 500,
               back_to: tuple[str, str, int] | None = None) -> dict[str, Any]:
    """``agent``'s actions, oldest first, as ``(start, end or None, [(role, body)])``. With a cursor, only those
    with an event after ``event`` or a transcript row after ``row``; without one, the last ``limit``, and
    ``earlier`` counts those before them. ``back_to``: a plan run, a task and a try that must be among them."""
    out: dict[str, Any] = {"actions": [], "event": event, "row": row, "earlier": 0}
    with _reading() as con:
        if con is None:
            return out
        if event or row:
            spans = [r[0] for r in con.execute(
                "SELECT span FROM events WHERE project = ? AND agent = ? AND id > ? UNION SELECT e.span FROM "
                "transcript t JOIN events e ON e.id = t.event_id WHERE t.id > ? AND e.project = ? AND e.agent = ?",
                (project, agent, event, row, project, agent))]
        else:
            spans = [r[0] for r in con.execute(
                "SELECT span FROM events WHERE project = ? AND agent = ? AND phase = 'start' ORDER BY id DESC LIMIT ?",
                (project, agent, limit))]
            if back_to is not None and (first := con.execute(
                    "SELECT min(id) FROM events WHERE project = ? AND agent = ? AND plan_run = ? AND task = ? AND iteration = ?",
                    (project, agent, *back_to)).fetchone()[0]) is not None:
                more = [r[0] for r in con.execute("SELECT span FROM events WHERE project = ? AND agent = ? AND phase = 'start' "
                                                  "AND id >= ? ORDER BY id DESC", (project, agent, first))]
                spans = max(spans, more, key=len)
            total = con.execute("SELECT count(*) FROM events WHERE project = ? AND agent = ? AND phase = 'start'",
                                (project, agent)).fetchone()[0]
            out["earlier"] = total - len(spans)
        for span in spans:
            pair = {e["phase"]: e for e in _dicts(con.execute(f"SELECT {_COLS} FROM events WHERE span = ?", (span,)))}
            if "start" not in pair:  # pruned
                continue
            said = con.execute("SELECT t.id, t.role, t.body FROM transcript t JOIN events e ON e.id = t.event_id "
                               "WHERE e.span = ? ORDER BY t.id", (span,)).fetchall()
            out["actions"].append((pair["start"], pair.get("end"), [(r, b) for _, r, b in said]))
            out["event"] = max(out["event"], *(e["id"] for e in pair.values()))
            out["row"] = max(out["row"], 0, *(i for i, _, _ in said))
        out["actions"].sort(key=lambda a: a[0]["id"])
    return out


def recent(project: str, agent: str, limit: int = 120) -> list[tuple[dict[str, Any], dict[str, Any] | None, str]]:
    """``agent``'s newest actions, newest first, as ``(start, end or None, the first line of what came back)``."""
    with _reading() as con:
        if con is None:
            return []
        cols = _COLS.split(", ")
        rows = con.execute(f"SELECT {', '.join('s.' + c for c in cols)}, {', '.join('e.' + c for c in cols)}, "
                           "(SELECT substr(t.body, 1, 200) FROM transcript t WHERE t.role = 'tool' AND t.event_id IN (s.id, e.id) ORDER BY t.id LIMIT 1) "
                           "FROM events s LEFT JOIN events e ON e.span = s.span AND e.phase = 'end' "
                           "WHERE s.project = ? AND s.agent = ? AND s.phase = 'start' ORDER BY s.id DESC LIMIT ?", (project, agent, limit)).fetchall()
    n = len(cols)
    return [(dict(zip(cols, r[:n])), dict(zip(cols, r[n:2 * n])) if r[n] is not None else None, (r[-1] or "").partition("\n")[0]) for r in rows]


def spans_labelled(project: str, agent: str, label: str, limit: int = 200) -> list[dict[str, Any]]:
    """The newest actions of ``agent`` with this label, as ``{span, start, end}``: where each begins and ends in the feed."""
    with _reading() as con:
        if con is None:
            return []
        return [{"span": s, "start": a, "end": b} for s, a, b in con.execute(
            "SELECT s.span, s.id, e.id FROM events s LEFT JOIN events e ON e.span = s.span AND e.phase = 'end' "
            "WHERE s.project = ? AND s.agent = ? AND s.phase = 'start' AND s.label = ? ORDER BY s.id DESC LIMIT ?",
            (project, agent, label, limit))]


def open_spans(project: str) -> list[dict[str, Any]]:
    """The start of every action still running in ``project``."""
    with _reading() as con:
        return [] if con is None else _open_in(con, project)


def snapshot(project: str, n: int = SNAPSHOT) -> dict[str, Any]:
    """What a new tab starts from: the open spans, the last ``n`` events, and the id everything after it follows."""
    with _reading() as con:
        if con is None:
            return {"open": [], "events": [], "last": 0}
        rows = _dicts(con.execute(f"SELECT {_COLS} FROM events WHERE project = ? ORDER BY id DESC LIMIT ?",
                                  (project, n)))[::-1]
        return {"open": _open_in(con, project), "events": rows, "last": rows[-1]["id"] if rows else 0}
