"""What waits for Mohamed (commit 19): one list, kept in the queue database.

★ An item says only what it's about. Its facts are read from the records each time it's shown, never stored here, so the
orchestrator's ``summary`` can sit beside them and can never replace them. ★ Only Mohamed's own action settles an item:
the orchestrator can word it, put related questions into one, and order the list, and it has no way to remove one,
answer one, or hide a question that's in one.
"""

from __future__ import annotations

import json
import re
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Iterable

from . import activity, messages, plain, plans, queue
from .messages import OPEN, PASSED, WAITING, Message, MessageError

DECISION, PRACTICE, MERGE, CHECKIN, LINT, CAP, FAILED, PLANNING, PLANNED, UNANSWERED, SCRIPT = queue.ITEM_KINDS
MAX_SUMMARY = plain.LIMITS["why"]
MAX_OPTIONS = plans.MAX_OPTIONS
MAX_TITLE = 70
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
    options: tuple[str, ...]  # each one's name, which is what's saved word for word when he presses it
    position: int
    status: str
    claude_why: str | None
    suggestion: str | None
    suggested_at: str | None
    created_at: str
    updated_at: str
    title: str | None = None  # of the decision his answer becomes
    headline: str | None = None  # commit 23d: the question, or the problem itself
    suggested: dict[str, Any] | None = None  # {option, why, ref}: ★ never without something he can check
    choices: tuple[dict[str, Any], ...] = ()  # the options whole, as ``Words.options`` has them

    @property
    def open(self) -> bool:
        return self.status == "open"


_COLS = tuple(f for f in Item.__dataclass_fields__ if f != "choices")


def _rows(where: str, args: Iterable[Any] = (), con: Any = None) -> list[Item]:
    sql = f"SELECT {', '.join(_COLS)} FROM items WHERE {where}"
    if con is None:
        with closing(queue.connect()) as own:
            return _rows(where, args, own)
    found = [dict(zip(_COLS, r)) for r in con.execute(sql, tuple(args))]
    out = []
    for d in found:
        choices = tuple(o if isinstance(o, dict) else {"name": o, "good": "", "but": ""} for o in json.loads(d["options"]))  # a string: before 23d
        out.append(Item(**{**d, "options": tuple(o["name"] for o in choices), "choices": choices,
                           "suggested": json.loads(d["suggested"]) if d["suggested"] else None}))
    return out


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


_QUOTED = re.compile(r"`[^`]*`|\"[^\"]*\"|“[^”]*”|(?<!\w)'[^']*'(?!\w)")
_BLANK = re.compile(r"<[a-z][^<>]*\s[^<>]*>|<(?:message|text|value|name|number|code|wording|reason|path|x|n)>"
                    r"|\[(?:your|the|a|an|insert|some|message|text|value|name|number)\b[^\]]*\]|_{3,}|\b(?:TBD|TODO|XXX|FIXME)\b"
                    r"|\bto be (?:decided|determined|confirmed|agreed)\b|\bfill (?:this |it )?in\b", re.I)
_TO_HIM = re.compile(r"\b(?:you|your|yours|yourself|mohamed)\b|\b(?:give|tell|say|specify|state|write|name|describe|provide|supply|enter|pick|choose)\s+"
                     r"(?:it\s*(?:[).,;]|$)|me\b|us\b|(?:which|what|one|the (?:exact|wording|text|message|value|number|name)|a (?:different|custom|better))\b)"
                     r"|\b(?:something|anything|someone) else\b|^\W*(?:other|another (?:answer|way|option)|none of (?:these|the above)|custom|it depends|specify|decide|fill)\b"
                     r"|\b(?:custom|own|different) (?:wording|text|message|answer)\b", re.I)


def unfinished(option: str) -> str:
    """★ Why a suggested answer can't be saved word for word as his decision, or "" (commit 22b): it leaves a blank, tells him to
    write something, or asks. What's quoted (a message the code prints) may say anything but a blank."""
    bare = _QUOTED.sub(" ", option)
    if (m := _BLANK.search(option)) or (m := re.search(r"\.\.\.|…|(?<!\S)\[[a-z][a-z _-]*\](?!\w)", bare)):
        return f"it leaves a blank ({m.group(0)!r})"
    if "?" in bare:
        return "it asks a question"
    if m := _TO_HIM.search(bare):
        return f"it tells him to do something ({m.group(0).strip()!r})"
    return ""


def titled(title: Any) -> str:
    """The decision's name, as the orchestrator writes it."""
    text = " ".join(messages._text(title, "the title", 400).split()).rstrip(".")
    if len(text) > MAX_TITLE:
        raise MessageError(f"the title is {len(text)} characters; keep it under {MAX_TITLE}, so it can name a file")
    if why := unfinished(text):
        raise MessageError(f"the title names the decision, so it can't be {text!r}: {why}")
    if not re.search(r"[a-z0-9]", text, re.I):
        raise MessageError("the title needs words")
    return text


@dataclass(frozen=True)
class Words:
    """The orchestrator's plain words for one thing that waits for him (commit 23d), checked."""

    headline: str
    why: str
    options: tuple[dict[str, Any], ...] = ()  # {name, good, but, extra, same, work}: ★ extra and same are the server's
    suggested: dict[str, Any] | None = None


class NotPlain(MessageError):
    """★ Words he couldn't read. The writer is told exactly what's wrong; after ``plain.TRIES`` the item goes to him without them."""

    def __init__(self, message: str, problems: list[str]) -> None:
        super().__init__(message)
        self.problems = problems


def worded(headline: Any, why: Any, options: Any = None, suggested: Any = None, basis: Any = None, extra: Any = None) -> Words:
    """``basis``: (reference, why not) for what a suggestion rests on. ★ Without one that holds there's no suggestion. ``extra``: for what an
    option would take, (how much extra work that is, whether only the way of working changes, why it can't be told). ★ That's worked out from
    the plan, never taken from the writer."""
    options = options or []
    wrong = plain.decision_problems(headline, why, options, suggested)
    if isinstance(options, list) and len(options) > MAX_OPTIONS:
        wrong.append(f"options: at most {MAX_OPTIONS}")
    for o in options if isinstance(options, list) else ():
        if isinstance(o, dict) and isinstance(o.get("name"), str) and (bad := unfinished(o["name"])):
            wrong.append(f"options: {o['name']!r} is saved word for word as his decision, so it has to be a whole answer: {bad}. Rewrite it, or "
                         "leave it out: he has a field for his own answer")
    sizes: list[tuple[str | None, bool]] = []
    for n, o in enumerate(options if isinstance(options, list) else (), 1):
        size, same, no = extra(o.get("work")) if extra and isinstance(o, dict) else (None, False, "")
        sizes.append((size, same))
        if no:
            wrong.append(f"options[{n}].work: {no}")
        elif isinstance(o, dict) and plain.nothing(o.get("but")) and size != plain.NONE:
            wrong.append(f"options[{n}].but: {plain.NOT_NOTHING}")
    ref, no = basis(suggested["basis"]) if isinstance(suggested, dict) and "basis" in suggested and basis else ("", "")
    if no:
        wrong.append(f"suggested.basis: {no}")
    if wrong:
        raise NotPlain("Mohamed couldn't read this, so it isn't on his list yet. " + "; ".join(wrong), wrong)
    return Words(headline.strip(), why.strip(), tuple({**{k: o[k].strip() for k in ("name", "good", "but")}, "extra": size, "same": same,
                                                              "work": o.get("work")} for o, (size, same) in zip(options, sizes)),
                 {"option": suggested["option"], "why": suggested["why"].strip(), "ref": ref} if suggested else None)


def _put(con: Any, item: str, w: Words, title: str | None = None) -> None:
    con.execute("UPDATE items SET headline = ?, summary = ?, options = ?, suggested = ?, title = COALESCE(?, title), updated_at = ? WHERE id = ?",
                (w.headline, w.why, json.dumps(w.options), json.dumps(w.suggested) if w.suggested else None, title, activity.now(), item))


def escalate(project: str, questions: list[str], words: Words | None, item: str | None = None, title: str | None = None) -> Item:
    """The orchestrator puts questions to Mohamed as one item: new ones, ones he already has, or both. ★ Every question
    stays in its item's facts, whatever the words say. ``words`` None: he gets it with words made from the records. ``title``: what
    the decision will be called."""
    called = titled(title) if title is not None else None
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
        if words is not None:
            _put(con, into, words, called)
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


@dataclass(frozen=True)
class Talk:
    """One thing said about a decision that's still open (commit 25c)."""

    who: str  # him or it
    text: str
    his: str | None = None  # his own words that it asks him to confirm


def say(item: str, who: str, text: str, his: str | None = None) -> None:
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO item_talk VALUES (?, ?, ?, ?, ?, ?)", (queue.new_id(), item, who, text, his, activity.now()))


def talk(item: str) -> list[Talk]:
    with closing(queue.connect()) as con:
        return [Talk(*r) for r in con.execute("SELECT who, text, his FROM item_talk WHERE item = ? ORDER BY id", (item,))]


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

def add(project: str, kind: str, ref: str, plan_run: str | None = None, task: str | None = None, again: bool = False) -> Item:
    """★ One item per record, ever: adding it again gives the one there is, settled or not. ``again``: one that was settled waits again."""
    def go(con: Any) -> str:
        had = _rows("project = ? AND kind = ? AND ref = ?", (project, kind, ref), con)
        if had and again and not had[0].open:
            con.execute("UPDATE items SET status = 'open', updated_at = ? WHERE id = ?", (activity.now(), had[0].id))
        return had[0].id if had else _add(con, project, kind, plan_run, task, ref)
    return get(_transaction(go))


def unanswered(text: str, said: str) -> str:
    """The ``ref`` of a message of his that got no whole answer (commit 24.0): his words, and an id, so asking the same again can wait again."""
    return json.dumps({"id": queue.new_id(), "text": text, "said": said}, ensure_ascii=False)


def what_he_asked(item: str) -> tuple[str, str]:
    """(what was put to the orchestrator, what he typed)"""
    i = get(item)
    if i.kind != UNANSWERED or not i.open:
        raise MessageError(f"{item} isn't a message that waits for an answer")
    had = json.loads(i.ref or "{}")
    return had["text"], had["said"]


def clear(rows: Iterable[tuple[str, str, str]]) -> None:
    """★ "Got it" (commit 24a): ``(project, what, ref)`` leaves "Handled for you" for good. Nothing else is touched: the answer, the note
    and the feed keep their records."""
    at = activity.now()
    _transaction(lambda con: con.executemany("INSERT OR IGNORE INTO cleared VALUES (?, ?, ?, ?)", [(*r, at) for r in rows]))


def cleared(project: str, what: str) -> set[str]:
    with closing(queue.connect()) as con:
        return {r[0] for r in con.execute("SELECT ref FROM cleared WHERE project = ? AND what = ?", (project, what))}


def standing(project: str, kind: str, needed: bool) -> None:
    """An item for something that comes and goes (lint errors only he can fix; what the daily cap paused): one per
    project, open exactly while it's ``needed``."""
    had = _rows("project = ? AND kind = ?", (project, kind))
    if needed and not had:
        add(project, kind, kind)
    elif had and had[0].open != needed:
        with closing(queue.connect()) as con:
            con.execute("UPDATE items SET status = ?, headline = NULL, summary = NULL, created_at = ?, updated_at = ? WHERE id = ?",
                        ("open" if needed else "gone", activity.now(), activity.now(), had[0].id))


def of_plan(plan_run: str, kind: str) -> list[Item]:
    return _rows("plan_run = ? AND kind = ?", (plan_run, kind))


def drop_checkins() -> None:
    """A check-in that was open when its process ended: the task is stopped there, and asks again when it resumes."""
    with closing(queue.connect()) as con:
        con.execute("UPDATE items SET status = 'gone', updated_at = ? WHERE kind = 'checkin' AND status = 'open'",
                    (activity.now(),))


# Its words and its place: all the orchestrator can change ---------------------------------------------------------

def summarize(project: str, item: str, words: Words) -> Item:
    i = get(item)
    if i.project != project or not i.open:
        raise MessageError(f"{item} isn't waiting for Mohamed")
    if words.options and i.kind not in (DECISION, FAILED):
        raise MessageError("only a question or a plan that went wrong has options of yours; the others have their own buttons")
    _transaction(lambda con: _put(con, item, words))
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
