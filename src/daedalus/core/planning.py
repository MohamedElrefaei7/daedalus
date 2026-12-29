"""What Mohamed asked Claude to plan, or to change in a plan (commit 23d), and the conversation it's planned in (commit 23e).

★ A request is his own words, kept exactly as he wrote them. It approves nothing and runs nothing: what Claude makes of it is a plan like
any other, which waits for him. ★ One conversation per project at a time, and at most ``ROUNDS`` rounds in it. Everything here is a
record: who asked what, what Claude was given and read, and what they didn't settle."""

from __future__ import annotations

import json
import re
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from . import activity, alive, queue
from .errors import ProposalError

MAX_WORDS = 4_000
ROUNDS = 3  # plans the orchestrator looks at in one conversation, at most
WAITING, DONE, DROPPED, PLANNING, PAUSED = queue.PLANNING_STATUSES
OPEN = (WAITING, PLANNING, PAUSED)
CLOSED_DOWN = "closed"  # why it's paused when its daedalus went away


@dataclass(frozen=True)
class Planning:
    id: str
    project: str
    plan: str | None  # the plan he wants changed
    words: str
    status: str
    made: str | None
    created_at: str
    updated_at: str
    claude: str | None = None
    model: str | None = None
    rounds: int = 0
    pauses: int = 0
    paused_for: str | None = None
    paused_text: str | None = None
    until: str | None = None
    held_by: str | None = None
    unsettled: str = "[]"
    unclear: str = "[]"
    seconds: float = 0.0
    typed: int = 1  # ★ 0: some of the words are a button's or the server's, so they're never called his own

    @property
    def not_settled(self) -> list[str]:
        return json.loads(self.unsettled)


@dataclass(frozen=True)
class Step:
    n: int
    who: str
    kind: str
    line: str
    full: str
    at: str


@dataclass(frozen=True)
class Held:
    """One file or note Claude has, at the version it was given or read it."""

    kind: str  # note or code
    target: str
    reason: str
    given: bool
    sha256: str


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    choice: bool
    answer: str | None
    basis: str | None


_COLS = tuple(Planning.__dataclass_fields__)


def _rows(where: str, *args: Any, con: Any = None) -> list[Planning]:
    if con is None:
        with closing(queue.connect()) as own:
            return _rows(where, *args, con=own)
    return [Planning(*r) for r in con.execute(f"SELECT {', '.join(_COLS)} FROM plannings WHERE {where} ORDER BY id", args)]


def _transaction(fn: Callable[[Any], Any]) -> Any:
    with closing(queue.connect()) as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            out = fn(con)
            con.execute("COMMIT")
            return out
        except BaseException:
            con.execute("ROLLBACK")
            raise


# What he asked for ----------------------------------------------------------------------------------------------------------

def ask(project: str, words: str, plan: str | None = None, typed: bool = True) -> Planning:
    """★ ``words`` are kept to the letter. For a plan he wants changed there's one request at a time: asking again adds to what he asked
    before, so nothing he said is lost, unless Claude is at work on it. A new plan is always a request of its own."""
    text = words if isinstance(words, str) else ""
    if not text.strip():
        raise ProposalError("say what should change" if plan else "say what you want to build")
    had = [p for p in waiting(project) if p.plan == plan] if plan else []
    if had and had[0].status == PLANNING:
        raise ProposalError("Claude is changing this plan right now: stop it first, or wait for the new version")
    if had:
        text = f"{had[0].words}\n\n{text}"
    if len(text) > MAX_WORDS:
        raise ProposalError(f"that's {len(text):,} characters, and the most is {MAX_WORDS:,}")
    now = activity.now()
    with closing(queue.connect()) as con:
        if had:
            con.execute("UPDATE plannings SET words = ?, status = ?, rounds = 0, claude = NULL, unsettled = '[]', typed = ?, updated_at = ? WHERE id = ?",
                        (text, WAITING, int(typed and had[0].typed), now, had[0].id))
            pid = had[0].id
        else:
            pid = queue.new_id()
            con.execute("INSERT INTO plannings (id, project, plan, words, status, created_at, updated_at, typed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (pid, project, plan, text, WAITING, now, now, int(typed)))
    return get(pid)


def change(session: Any, plan_ref: str, words: str, typed: bool = True) -> Planning:
    """★ Mohamed wants another version (``<slug>-v<N>``, the latest). One that waits for him is rejected with his words, so it can't be
    approved by mistake; one that ran keeps its work until he throws it away."""
    from . import planruns, plans
    from .apply import reject

    slug, v = plans.resolve(session, plan_ref)
    ref, latest = f"{slug}-v{v.version}", plans.versions(session, slug)[-1]
    if latest.version != v.version:
        raise ProposalError(f"{ref} was replaced by v{latest.version}: ask for changes there")
    run = planruns.for_plan(session.active, v.id) if v.id and v.status == "applied" else None
    if run is not None and run.merged_sha:
        raise ProposalError(f"{ref} is in main already: ask for a new plan instead")
    if run is not None and run.status == "running":
        raise ProposalError(f"{ref} is running: stop it first")
    if v.status == "applying":
        raise ProposalError(f"{ref} is being approved right now")
    made = ask(session.active, words, ref, typed)
    if v.status == "pending":
        reject(str(v.id), made.words)
    return made


def get(pid: str) -> Planning:
    if not (found := _rows("id = ?", pid)):
        raise ProposalError(f"there's no request {pid!r}")
    return found[0]


def waiting(project: str, plan: str | None = None) -> list[Planning]:
    """What no plan came of yet, whether Claude is at work on it, it's paused, or nobody started; with ``plan``, what he wants changed in
    that one."""
    marks = ", ".join("?" * len(OPEN))
    return [_alive(p) for p in _rows(f"project = ? AND status IN ({marks})" + ("" if plan is None else " AND plan = ?"), project, *OPEN,
                                     *([] if plan is None else [plan]))]


def for_claude(session: Any) -> dict[str, Any]:
    """What he asked for, for Claude's app to find when it reads the project: not what's being planned already. {} if nothing."""
    asked = [{"change": p.plan, "in_his_words": p.words} if p.plan else {"new_plan": True, "in_his_words": p.words}
             for p in waiting(session.active) if p.status != PLANNING]
    return {"mohamed_asked_for": asked} if asked else {}


def came(project: str, slug: str, version: int) -> None:
    """A new version of ``slug`` is there: what he asked to change in an earlier one is settled."""
    for p in waiting(project):
        if p.plan and p.plan.rpartition("-v")[0] == slug and int(p.plan.rpartition("-v")[2]) < version:
            _set(p.id, DONE, f"{slug}-v{version}")


def _set(pid: str, status: str, made: str | None = None) -> None:
    with closing(queue.connect()) as con:
        con.execute("UPDATE plannings SET status = ?, made = ?, held_by = NULL, updated_at = ? WHERE id = ?", (status, made, activity.now(), pid))


# The conversation -----------------------------------------------------------------------------------------------------------

def _alive(p: Planning) -> Planning:
    """★ One whose daedalus is gone is paused, whatever its row says: nobody is planning it."""
    if p.status != PLANNING or not (p.held_by is None or alive.is_dead(p.held_by)):
        return p

    def go(con: Any) -> None:
        con.execute("UPDATE plannings SET status = ?, paused_for = ?, paused_text = NULL, until = NULL, held_by = NULL, pauses = pauses + 1, updated_at = ? "
                    "WHERE id = ? AND status = ? AND held_by IS ?", (PAUSED, CLOSED_DOWN, activity.now(), p.id, PLANNING, p.held_by))
    _transaction(go)
    return get(p.id)


def current(project: str) -> Planning | None:
    """The one being planned now."""
    return next((p for p in waiting(project) if p.status == PLANNING), None)


def paused(project: str) -> list[Planning]:
    return [p for p in waiting(project) if p.status == PAUSED]


def begin(pid: str) -> Planning:
    """★ This process plans it now. Refused while another conversation goes on in the project, whichever process has it."""
    project = get(pid).project
    current(project)  # one that died is paused first

    def go(con: Any) -> None:
        if _rows("project = ? AND status = ?", project, PLANNING, con=con):
            raise ProposalError("Claude is planning something in this project already: one at a time")
        if _rows("id = ?", pid, con=con)[0].status not in (WAITING, PAUSED):
            raise ProposalError("there's nothing left to plan here")
        con.execute("UPDATE plannings SET status = ?, held_by = ?, paused_for = NULL, paused_text = NULL, until = NULL, updated_at = ? WHERE id = ?",
                    (PLANNING, alive.me(), activity.now(), pid))
    _transaction(go)
    return get(pid)


def pause(pid: str, why: str, text: str = "", until: str | None = None) -> bool:
    """False if it wasn't being planned any more."""
    with closing(queue.connect()) as con:
        done = con.execute("UPDATE plannings SET status = ?, paused_for = ?, paused_text = ?, until = ?, held_by = NULL, pauses = pauses + 1, updated_at = ? "
                    "WHERE id = ? AND status = ?", (PAUSED, why, text or None, until, activity.now(), pid, PLANNING))
        return done.rowcount == 1


def drop(pid: str) -> Planning:
    """★ Mohamed doesn't want it planned any more."""
    p = get(pid)
    if p.status not in (WAITING, PAUSED):
        raise ProposalError("stop it first" if p.status == PLANNING else "there's nothing left to plan here")
    _set(pid, DROPPED)
    return get(pid)


def finish(pid: str, made: str, unsettled: Iterable[str]) -> None:
    """The plan is with Mohamed. ``unsettled``: plain lines for the top of it."""
    with closing(queue.connect()) as con:
        con.execute("UPDATE plannings SET status = ?, made = ?, unsettled = ?, held_by = NULL, updated_at = ? WHERE id = ?",
                    (DONE, made, json.dumps(list(unsettled), ensure_ascii=False), activity.now(), pid))


def note(pid: str, **values: Any) -> None:
    """Facts about the conversation: Claude's session and model, what was unclear, and how long it took."""
    if extra := set(values) - {"claude", "model", "unclear", "unsettled", "seconds"}:
        raise ValueError(f"unknown: {extra}")
    values = {k: json.dumps(v, ensure_ascii=False) if k in ("unclear", "unsettled") else v for k, v in values.items()}
    with closing(queue.connect()) as con:
        con.execute(f"UPDATE plannings SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", (*values.values(), pid))


def next_round(pid: str) -> int:
    """★ The round that starts now, or a refusal: there's no fourth."""
    def go(con: Any) -> int:
        n = con.execute("SELECT rounds FROM plannings WHERE id = ?", (pid,)).fetchone()[0] + 1
        if n > ROUNDS:
            raise ProposalError(f"there have been {ROUNDS} rounds, and that's the most")
        con.execute("UPDATE plannings SET rounds = ? WHERE id = ?", (n, pid))
        return n
    return _transaction(go)


def of_plan(project: str, plan_ref: str) -> Planning | None:
    """The conversation ``<slug>-v<N>`` came of."""
    return next(iter(_rows("project = ? AND made = ?", project, plan_ref)[::-1]), None)


def made(project: str) -> list[str]:
    """Every plan a conversation ended in: ``<slug>-v<N>``."""
    return [p.made for p in _rows("project = ? AND made IS NOT NULL AND claude IS NOT NULL", project)]


def latest(project: str) -> Planning | None:
    return next(iter(_rows("project = ?", project)[::-1]), None)


def last_ended(project: str) -> Planning | None:
    """The conversation that ended last: paused, or with a plan."""
    current(project)  # one that died is paused first
    return max(_rows("project = ? AND (status = ? OR (status = ? AND made IS NOT NULL AND claude IS NOT NULL))", project, PAUSED, DONE), key=lambda p: p.updated_at, default=None)


def last_moved(project: str) -> str:
    """When anything last happened to a request here: asked, begun, paused, finished or dropped. "" if there's none."""
    with closing(queue.connect()) as con:
        return con.execute("SELECT MAX(updated_at) FROM plannings WHERE project = ?", (project,)).fetchone()[0] or ""


def briefed(project: str) -> Planning | None:
    """The latest request the orchestrator prepared a briefing for, and that he didn't drop."""
    return next(iter(_rows("project = ? AND status != ? AND id IN (SELECT planning FROM planning_files WHERE given = 1)", project, DROPPED)[::-1]), None)


def step(pid: str, who: str, kind: str, line: str, full: str = "") -> None:
    def go(con: Any) -> None:
        con.execute("INSERT INTO planning_steps SELECT ?, COALESCE(MAX(n), 0) + 1, ?, ?, ?, ?, ? FROM planning_steps WHERE planning = ?",
                    (pid, who, kind, line, full, activity.now(), pid))
    _transaction(go)


def steps(pid: str) -> list[Step]:
    with closing(queue.connect()) as con:
        return [Step(*r) for r in con.execute("SELECT n, who, kind, line, full, at FROM planning_steps WHERE planning = ? ORDER BY n", (pid,))]


# What Claude has ------------------------------------------------------------------------------------------------------------

def hold(pid: str, kind: str, target: str, sha256: str, reason: str, given: bool) -> bool:
    """Claude has this, at this version. True if it didn't before. ★ What the briefing gave stays "given", however often Claude reads it."""
    def go(con: Any) -> bool:
        new = con.execute("SELECT 1 FROM planning_files WHERE planning = ? AND kind = ? AND target = ?", (pid, kind, target)).fetchone() is None
        con.execute("INSERT INTO planning_files VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (planning, kind, target) DO UPDATE SET sha256 = excluded.sha256, "
                    "at = excluded.at", (pid, kind, target, reason, int(given), sha256, activity.now()))
        return new
    return _transaction(go)


def let_go(pid: str, kind: str, target: str) -> None:
    """It's gone from the project, so nobody has it."""
    with closing(queue.connect()) as con:
        con.execute("DELETE FROM planning_files WHERE planning = ? AND kind = ? AND target = ?", (pid, kind, target))


def held(pid: str) -> list[Held]:
    """What the briefing gave first, then what Claude read itself, each in the order it came."""
    with closing(queue.connect()) as con:
        return [Held(k, t, r, bool(g), s) for k, t, r, g, s in con.execute(
            "SELECT kind, target, reason, given, sha256 FROM planning_files WHERE planning = ? ORDER BY given DESC, at, target", (pid,))]


def asked(pid: str, text: str, choice: bool, answer: str | None, basis: str | None) -> Question:
    qid = f"q{len(questions(pid)) + 1}"
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO planning_questions VALUES (?, ?, ?, ?, ?, ?, ?)", (f"{pid}:{qid}", pid, text, int(choice), answer, basis, activity.now()))
    return Question(qid, text, choice, answer, basis)


def questions(pid: str) -> list[Question]:
    with closing(queue.connect()) as con:
        return [Question(i.rpartition(":")[2], t, bool(c), a, b) for i, t, c, a, b in con.execute(
            "SELECT id, text, choice, answer, basis FROM planning_questions WHERE planning = ? ORDER BY at, id", (pid,))]


def undecided(pid: str) -> list[Question]:
    """★ What Claude asked about a choice that nothing accepted settles: each has to be one of the plan's choices."""
    return [q for q in questions(pid) if q.choice and q.answer is None]


# What the orchestrator objects to (commit 24.0) -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Objection:
    """★ What it says is wrong with the plan. ``status``: dropped (its quote or its evidence isn't there), raised, answered (Claude answered
    instead of changing the plan), accepted (the orchestrator let it go), or his (they don't agree, so Mohamed has it)."""

    id: str
    about: str
    quote: str
    evidence: str
    detail: str
    plain: str
    status: str
    answer: str | None = None
    basis: str | None = None


DROPPED_IT, RAISED, ANSWERED, ACCEPTED, HIS = "dropped", "raised", "answered", "accepted", "his"


def objections(pid: str) -> list[Objection]:
    """Every one there was, in the order they came."""
    with closing(queue.connect()) as con:
        return [Objection(*r) for r in con.execute(
            "SELECT id, about, quote, evidence, detail, plain, status, answer, basis FROM planning_objections WHERE planning = ? "
            "ORDER BY CAST(substr(id, 2) AS INTEGER)", (pid,))]


def object_to(pid: str, status: str, about: str, quote: str, evidence: str, detail: str, plain: str) -> Objection:
    def go(con: Any) -> str:
        oid = f"o{con.execute('SELECT COUNT(*) FROM planning_objections WHERE planning = ?', (pid,)).fetchone()[0] + 1}"
        con.execute("INSERT INTO planning_objections VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
                    (pid, oid, about, quote, evidence, detail, plain, status, activity.now()))
        return oid
    return Objection(_transaction(go), about, quote, evidence, detail, plain, status)


def settle_objection(pid: str, oid: str, status: str, answer: str | None = None, basis: str | None = None) -> None:
    with closing(queue.connect()) as con:
        con.execute("UPDATE planning_objections SET status = ?, answer = COALESCE(?, answer), basis = COALESCE(?, basis) WHERE planning = ? AND id = ?",
                    (status, answer, basis, pid, oid))


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def same_objection(a: Objection, about: str, quote: str, evidence: str) -> bool:
    """★ The same point again, however it's put this time: about the same thing, and on the same words of the plan. One Claude answered is the same
    on the same evidence too, whatever words it picks now."""
    mine, theirs = _flat(quote), _flat(a.quote)
    return a.about == about and (mine in theirs or theirs in mine or (a.answer is not None and _flat(a.evidence) == _flat(evidence)))


def exact(words: str, quote: Any) -> bool:
    """``quote`` is something he wrote, whatever the spacing."""
    flat = lambda t: re.sub(r"\s+", " ", str(t)).strip().casefold()  # noqa: E731
    return bool(flat(quote)) and flat(quote) in flat(words)


__all__ = ["Held", "Planning", "Question", "ROUNDS", "Step", "ask", "asked", "begin", "came", "change", "current", "drop", "exact", "finish",
           "for_claude", "get", "held", "hold", "latest", "let_go", "made", "next_round", "note", "of_plan", "pause", "paused", "questions", "step", "steps",
           "undecided", "waiting"]
