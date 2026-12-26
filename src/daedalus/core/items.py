"""What waits for Mohamed (commit 19): one list, kept in the queue database.

★ An item says only what it's about. Its facts are read from the records each time it's shown, never stored here, so the
orchestrator's ``summary`` can sit beside them and can never replace them. ★ Only Mohamed's own action settles an item:
the orchestrator can word it, put related questions into one, and order the list, and it has no way to remove one,
answer one, or hide a question that's in one.
"""

from __future__ import annotations

import json
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Iterable

from . import activity, messages, queue
from .messages import OPEN, PASSED, WAITING, Message, MessageError

DECISION, PRACTICE, MERGE, CHECKIN, LINT, CAP = queue.ITEM_KINDS
MAX_SUMMARY = 400
MAX_OPTIONS = 4
MAX_BRIEF = 1_200


@dataclass(frozen=True)
class Item:
    id: str
    project: str
    kind: str
    plan_run: str | None
    task: str | None
    ref: str | None
    summary: str | None
    options: tuple[str, ...]
    position: int
    status: str
    claude_why: str | None
    suggestion: str | None
    suggested_at: str | None
    created_at: str
    updated_at: str

    @property
    def open(self) -> bool:
        return self.status == "open"


_COLS = tuple(Item.__dataclass_fields__)


def _rows(where: str, args: Iterable[Any] = (), con: Any = None) -> list[Item]:
    sql = f"SELECT {', '.join(_COLS)} FROM items WHERE {where}"
    if con is None:
        with closing(queue.connect()) as own:
            return _rows(where, args, own)
    found = [dict(zip(_COLS, r)) for r in con.execute(sql, tuple(args))]
    return [Item(**{**d, "options": tuple(json.loads(d["options"]))}) for d in found]


def get(item: str) -> Item:
    found = _rows("id = ?", (item,))
    if not found:
        raise MessageError(f"there's nothing waiting called {item!r}")
    return found[0]


def exists(item: str) -> bool:
    return bool(_rows("id = ?", (item,)))


def waiting(project: str) -> list[Item]:
    """Everything that waits for him, in the list's order."""
    return _rows("project = ? AND status = 'open' ORDER BY position, id", (project,))


def _add(con: Any, project: str, kind: str, plan_run: str | None, task: str | None, ref: str | None = None) -> str:
    now, iid = activity.now(), queue.new_id()
    last = con.execute("SELECT COALESCE(MAX(position), 0) FROM items WHERE project = ? AND status = 'open'",
                       (project,)).fetchone()[0]
    con.execute("INSERT INTO items (id, project, kind, plan_run, task, ref, options, position, status, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, '[]', ?, 'open', ?, ?)",
                (iid, project, kind, plan_run, task, ref, last + 1, now, now))
    return iid


def _transaction(fn: Any) -> Any:
    with closing(queue.connect()) as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            out = fn(con)
            con.execute("COMMIT")
            return out
        except BaseException:
            con.execute("ROLLBACK")
            raise


# A decision: one or more agents' questions -------------------------------------------------------------------

def hand_over(m: Message, why: str | None = None) -> Message:
    """★ A question becomes Mohamed's, with its item, in one transaction and with no model's help."""
    def go(con: Any) -> None:
        if con.execute("SELECT status FROM messages WHERE id = ?", (m.id,)).fetchone()[0] not in (OPEN, PASSED):
            return  # already his, or answered just now
        iid = _add(con, m.project, DECISION, m.plan_run, m.task)
        con.execute("UPDATE messages SET status = ?, item = ?, passed_why = COALESCE(?, passed_why), updated_at = ? "
                    "WHERE id = ?", (WAITING, iid, why[:messages.MAX_TEXT] if why else None, activity.now(), m.id))
    _transaction(go)
    return messages.get(m.id)


def _worded(summary: Any, options: Any) -> tuple[str, list[str]]:
    text = messages._text(summary, "the summary", MAX_SUMMARY)
    if not isinstance(options or [], list) or not all(isinstance(o, str) and o.strip() for o in options or []):
        raise MessageError("options is a list of answers he could give")
    if len(options or []) > MAX_OPTIONS:
        raise MessageError(f"at most {MAX_OPTIONS} options")
    return text, [messages._text(o, "an option", 200) for o in options or []]


def escalate(project: str, questions: list[str], summary: str, options: list[str] | None = None,
             item: str | None = None) -> Item:
    """The orchestrator puts questions to Mohamed as one item: new ones, ones he already has, or both. ★ Every question
    stays in its item's facts, whatever the summary says."""
    text, opts = _worded(summary, options)
    if not isinstance(questions, list) or not questions:
        raise MessageError("questions names at least one question's id")

    def go(con: Any) -> str:
        found = []
        for q in dict.fromkeys(questions):
            m = next(iter(messages._rows("id = ? AND project = ?", (q, project), con)), None)
            if m is None:
                raise MessageError(f"there's no question {q!r}")
            if m.status not in (OPEN, PASSED, WAITING) or (m.status == OPEN and m.asked != messages.ORCHESTRATOR):
                raise MessageError(f"question {q} isn't yours to pass on (it's {m.status})")
            found.append(m)
        into = item or next((m.item for m in found if m.item), None)
        if into is None:
            into = _add(con, project, DECISION, found[0].plan_run, found[0].task)
        elif not _rows("id = ? AND project = ? AND kind = 'decision' AND status = 'open'", (into, project), con):
            raise MessageError(f"{into} isn't a decision that's waiting")
        for m in found:
            con.execute("UPDATE messages SET status = ?, item = ?, updated_at = ? WHERE id = ?",
                        (WAITING, into, activity.now(), m.id))
        con.execute("UPDATE items SET summary = ?, options = ?, updated_at = ? WHERE id = ?",
                    (text, json.dumps(opts), activity.now(), into))
        # An item whose every question moved into this one. ★ The questions are all still here.
        con.execute("UPDATE items SET status = 'gone' WHERE project = ? AND status = 'open' AND kind = 'decision' AND "
                    "NOT EXISTS (SELECT 1 FROM messages WHERE item = items.id)", (project,))
        return into
    return get(_transaction(go))


def settle(item: str, status: str = "done") -> None:
    with closing(queue.connect()) as con:
        con.execute("UPDATE items SET status = ?, updated_at = ? WHERE id = ? AND status = 'open'",
                    (status, activity.now(), item))


def save_for_claude(item: str, why: str) -> Item:
    """The question is kept for Claude, who can suggest an answer. It still waits for Mohamed."""
    text = messages._text(why, "why")
    if get(item).kind != DECISION or not get(item).open:
        raise MessageError(f"{item} isn't a decision that's waiting")
    with closing(queue.connect()) as con:
        con.execute("UPDATE items SET claude_why = ?, updated_at = ? WHERE id = ?", (text, activity.now(), item))
    return get(item)


def ask_claude(item: str) -> Item:
    """Mohamed's own Ask Claude."""
    return save_for_claude(item, "Mohamed would like your suggestion.")


def for_claude(project: str) -> list[Item]:
    """What's saved for Claude and still waits for Mohamed."""
    return [i for i in waiting(project) if i.kind == DECISION and i.claude_why]


def saved_in_plan(plan_run: str) -> list[Item]:
    """What was saved for Claude in a plan, settled since or not."""
    return _rows("plan_run = ? AND claude_why IS NOT NULL ORDER BY id", (plan_run,))


def unanswered_by_claude(project: str) -> int:
    return sum(i.suggestion is None for i in for_claude(project))


def suggest(project: str, item: str, text: str) -> Item:
    """★ Claude's answer is only a suggestion on the item: it settles nothing, writes no decision, and frees no agent."""
    text = messages._text(text, "the suggestion")
    if item not in {i.id for i in for_claude(project)}:
        raise MessageError(f"no question {item!r} is waiting for you in {project}; open_questions lists them")
    now = activity.now()
    with closing(queue.connect()) as con:
        con.execute("UPDATE items SET suggestion = ?, suggested_at = ?, updated_at = ? WHERE id = ?", (text, now, now, item))
    return get(item)


# The other three kinds: each stands for one record, its ``ref`` -------------------------------------------------

def add(project: str, kind: str, ref: str, plan_run: str | None = None, task: str | None = None) -> Item:
    """★ One item per record, ever: adding it again gives the one there is, settled or not."""
    def go(con: Any) -> str:
        had = _rows("project = ? AND kind = ? AND ref = ?", (project, kind, ref), con)
        return had[0].id if had else _add(con, project, kind, plan_run, task, ref)
    return get(_transaction(go))


def standing(project: str, kind: str, needed: bool) -> None:
    """An item for something that comes and goes (lint errors only he can fix; what the daily cap paused): one per
    project, open exactly while it's ``needed``."""
    had = _rows("project = ? AND kind = ?", (project, kind))
    if needed and not had:
        add(project, kind, kind)
    elif had and had[0].open != needed:
        with closing(queue.connect()) as con:
            con.execute("UPDATE items SET status = ?, summary = NULL, created_at = ?, updated_at = ? WHERE id = ?",
                        ("open" if needed else "gone", activity.now(), activity.now(), had[0].id))


def of_plan(plan_run: str, kind: str) -> list[Item]:
    return _rows("plan_run = ? AND kind = ?", (plan_run, kind))


def drop_checkins() -> None:
    """A check-in that was open when its process ended: the task is stopped there, and asks again when it resumes."""
    with closing(queue.connect()) as con:
        con.execute("UPDATE items SET status = 'gone', updated_at = ? WHERE kind = 'checkin' AND status = 'open'",
                    (activity.now(),))


# Its words and its place: all the orchestrator can change ---------------------------------------------------------

def summarize(project: str, item: str, summary: str) -> Item:
    text = messages._text(summary, "the summary", MAX_SUMMARY)
    if get(item).project != project or not get(item).open:
        raise MessageError(f"{item} isn't waiting for Mohamed")
    with closing(queue.connect()) as con:
        con.execute("UPDATE items SET summary = ?, updated_at = ? WHERE id = ?", (text, activity.now(), item))
    return get(item)


def order(project: str, first: list[str]) -> list[Item]:
    """The named items first, in that order; ★ every other one stays, after them."""
    now = [i.id for i in waiting(project)]
    if not isinstance(first, list) or not first or set(map(str, first)) - set(now):
        raise MessageError(f"items lists what's waiting, by id: {', '.join(now) or 'nothing is'}")
    first = list(dict.fromkeys(first))

    def go(con: Any) -> None:
        for n, i in enumerate([*first, *(i for i in now if i not in first)]):
            con.execute("UPDATE items SET position = ? WHERE id = ?", (n, i))
    _transaction(go)
    return waiting(project)


# The orchestrator's current summary of a plan ------------------------------------------------------------------

def set_brief(plan_run: str, text: str) -> None:
    text = messages._text(text, "the brief", MAX_BRIEF)
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO briefs VALUES (?, ?, ?) ON CONFLICT (plan_run) DO UPDATE SET text = excluded.text, "
                    "updated_at = excluded.updated_at", (plan_run, text, activity.now()))


def brief(plan_run: str | None) -> str:
    return (brief_of(plan_run) or ("",))[0]


def brief_of(plan_run: str | None) -> tuple[str, str] | None:
    """``(the summary, when it was written)``, or None."""
    with closing(queue.connect()) as con:
        return con.execute("SELECT text, updated_at FROM briefs WHERE plan_run = ?", (plan_run,)).fetchone()
