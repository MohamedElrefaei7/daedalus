"""What was done to the project itself, and what he's asked about it (commit 25.0): the records.

★ An action is written down as ``moving``, with where main is and where it's going, before main moves. So after a crash it's either
finished or put back (``terminal.versions.recover``), and nothing is said to be done that isn't.
★ The two settings are his alone: nothing here takes one from a model, a note or a file.
"""

from __future__ import annotations

import json
from contextlib import closing
from dataclasses import dataclass
from typing import Any

from . import activity, queue

ADD, OUT, BACK, ASIDE, PICKUP, COPY, SEND, TIDY, KEEP, DROP = KINDS = ("add", "out", "back", "aside", "pickup", "copy", "send", "tidy", "keep", "drop")
SAFE = "safe"  # he said that something which looks like a key may go (commit 25e): on record like any action, and never something to press by itself
MOVES_MAIN = (ADD, OUT, BACK)
ASKED, STANDING = "asked", "standing"
# name -> what it can be, the start setting first. ★ Only ``set_setting`` changes one, and only his own press reaches it.
SETTINGS = {"finished": ("add", "ask"), "ways": ("handle", "ask"), "start": (), "start_kind": ("web", "terminal"), "pages": ("no", "yes")}


@dataclass(frozen=True)
class Action:
    id: str
    project: str
    kind: str
    keys: tuple[str, ...]
    titles: tuple[str, ...]
    who: str
    status: str
    before: str | None
    target: str | None
    detail: dict[str, Any]
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Asked:
    id: str
    project: str
    kind: str
    args: dict[str, Any]
    seen: str
    text: str
    status: str
    created_at: str
    updated_at: str


_COLS, _ASKS = tuple(Action.__dataclass_fields__), tuple(Asked.__dataclass_fields__)


def _action(row: tuple) -> Action:
    d = dict(zip(_COLS, row))
    return Action(**{**d, "keys": tuple(json.loads(d["keys"])), "titles": tuple(json.loads(d["titles"])), "detail": json.loads(d["detail"])})


def _do(sql: str, *args: Any) -> int:
    with closing(queue.connect()) as con:
        return con.execute(sql, args).rowcount


def _all(sql: str, *args: Any) -> list[tuple]:
    with closing(queue.connect()) as con:
        return con.execute(sql, args).fetchall()


# What was done --------------------------------------------------------------------------------------------------------------

def begin(project: str, kind: str, keys: tuple[str, ...], titles: tuple[str, ...], who: str, before: str | None = None,
          target: str | None = None, **detail: Any) -> Action:
    now, aid = activity.now(), queue.new_id()
    _do(f"INSERT INTO version_actions ({', '.join(_COLS)}) VALUES ({', '.join('?' * len(_COLS))})", aid, project, kind, json.dumps(keys),
        json.dumps(titles), who, "moving", before, target, json.dumps(detail, sort_keys=True), now, now)
    return action(aid)


def settle(aid: str, status: str, **detail: Any) -> Action:
    a = action(aid)
    _do("UPDATE version_actions SET status = ?, detail = ?, updated_at = ? WHERE id = ?", status,
        json.dumps({**a.detail, **detail}, sort_keys=True), activity.now(), aid)
    return action(aid)


def action(aid: str) -> Action:
    found = _all(f"SELECT {', '.join(_COLS)} FROM version_actions WHERE id = ?", aid)
    if not found:
        raise KeyError(f"nothing was done under {aid!r}")
    return _action(found[0])


def actions(project: str) -> list[Action]:
    """Oldest first."""
    return [_action(r) for r in _all(f"SELECT {', '.join(_COLS)} FROM version_actions WHERE project = ? ORDER BY id", project)]


def taken_out(project: str) -> dict[str, Action]:
    """What was in the project and isn't now, by an action that's on record: each thing, and what took it out."""
    out: dict[str, Action] = {}
    for a in actions(project):
        if a.status in ("done", "undone") and a.kind in MOVES_MAIN:
            for key in a.keys:
                if a.kind == ADD:
                    out.pop(key, None)
                else:
                    out[key] = a
    return out


def said_safe(project: str) -> set[str]:
    """The content, by git's own name for it, that he said holds no key that still works. ★ One changed letter, and he's asked again."""
    return {m for a in actions(project) if a.kind == SAFE and a.status == "done" for m in a.detail["marks"]}


# What he's asked before it happens --------------------------------------------------------------------------------------------------

def ask(project: str, kind: str, args: dict[str, Any], seen: str, text: str) -> Asked:
    now, aid = activity.now(), queue.new_id()
    _do("UPDATE version_asks SET status = 'dropped', updated_at = ? WHERE project = ? AND status = 'open'", now, project)  # one question at a time
    _do(f"INSERT INTO version_asks ({', '.join(_ASKS)}) VALUES ({', '.join('?' * len(_ASKS))})", aid, project, kind,
        json.dumps(args, sort_keys=True), seen, text, "open", now, now)
    return asked(aid)


def asked(aid: str) -> Asked:
    found = _all(f"SELECT {', '.join(_ASKS)} FROM version_asks WHERE id = ?", aid)
    if not found:
        raise KeyError(f"nothing was asked under {aid!r}")
    d = dict(zip(_ASKS, found[0]))
    return Asked(**{**d, "args": json.loads(d["args"])})


def open_ask(project: str) -> Asked | None:
    found = _all("SELECT id FROM version_asks WHERE project = ? AND status = 'open' ORDER BY id DESC LIMIT 1", project)
    return asked(found[0][0]) if found else None


def answer(aid: str, status: str) -> bool:
    """Whether this settled it: a question is answered once, however often it's pressed."""
    return _do("UPDATE version_asks SET status = ?, updated_at = ? WHERE id = ? AND status = 'open'", status, activity.now(), aid) == 1


# The conversation on the Versions page (commit 25a) -----------------------------------------------------------------------------------------

HIM, IT, ASKED_IT, ANSWERED = SPEAKERS = ("him", "it", "asked", "answered")
NOTE = "note"  # only that he was told of something: never shown


@dataclass(frozen=True)
class Said:
    id: str
    project: str
    who: str
    text: str
    action: str | None
    ask: str | None
    detail: dict[str, Any]
    at: str


def say(project: str, who: str, text: str, action: str | None = None, ask: str | None = None, **detail: Any) -> Said:
    if who not in (*SPEAKERS, NOTE):
        raise ValueError(f"who: one of {', '.join(SPEAKERS)}")
    row = (queue.new_id(), project, who, text, action, ask, json.dumps(detail, sort_keys=True), activity.now())
    _do("INSERT INTO version_says VALUES (?, ?, ?, ?, ?, ?, ?, ?)", *row)
    return Said(*row[:6], detail, row[7])


def said(project: str, last: int = 60) -> list[Said]:
    """The newest ``last`` of them, oldest first."""
    rows = _all("SELECT * FROM version_says WHERE project = ? AND who != ? ORDER BY id DESC LIMIT ?", project, NOTE, last)
    return [Said(*r[:6], json.loads(r[6]), r[7]) for r in reversed(rows)]


def told_about(project: str, mark: str) -> bool:
    """Whether he's been told of exactly this already, in this window or an earlier one."""
    return bool(_all("SELECT 1 FROM version_says WHERE project = ? AND json_extract(detail, '$.mark') = ? LIMIT 1", project, mark))


# Set aside, his own copies, and what wasn't added by itself -----------------------------------------------------------------------------

def aside(project: str) -> set[str]:
    return {k for (k,) in _all("SELECT key FROM version_aside WHERE project = ?", project)}


def set_aside(project: str, key: str, on: bool) -> None:
    if on:
        _do("INSERT OR IGNORE INTO version_aside VALUES (?, ?, ?)", project, key, activity.now())
    else:
        _do("DELETE FROM version_aside WHERE project = ? AND key = ?", project, key)


def copies(project: str) -> dict[str, str]:
    """slug -> what he calls it."""
    return dict(_all("SELECT slug, title FROM version_copies WHERE project = ? ORDER BY at", project))


def name_copy(project: str, slug: str, title: str) -> None:
    _do("INSERT OR REPLACE INTO version_copies VALUES (?, ?, ?, ?)", project, slug, title, activity.now())


def forget_copy(project: str, slug: str) -> None:
    _do("DELETE FROM version_copies WHERE project = ? AND slug = ?", project, slug)


def refused(project: str) -> dict[str, tuple[str, list[dict[str, Any]]]]:
    return {k: (seen, json.loads(why)) for k, seen, why in _all("SELECT key, seen, why FROM version_refused WHERE project = ?", project)}


def refuse(project: str, key: str, seen: str, why: list[dict[str, Any]]) -> None:
    _do("INSERT OR REPLACE INTO version_refused VALUES (?, ?, ?, ?, ?)", project, key, seen, json.dumps(why), activity.now())


def accept(project: str, key: str) -> None:
    _do("DELETE FROM version_refused WHERE project = ? AND key = ?", project, key)


# His settings ------------------------------------------------------------------------------------------------------------------------------

def setting(project: str, name: str) -> str:
    found = _all("SELECT value FROM version_settings WHERE project = ? AND name = ?", project, name)
    return found[0][0] if found else (SETTINGS[name][0] if SETTINGS[name] else "")


def set_setting(project: str, name: str, value: str) -> None:
    """★ His own press or command, and nothing else, ends here."""
    if name not in SETTINGS:
        raise ValueError(f"there's no setting {name!r}")
    if SETTINGS[name] and value not in SETTINGS[name]:
        raise ValueError(f"{name} is one of {', '.join(SETTINGS[name])}")
    _do("INSERT OR REPLACE INTO version_settings VALUES (?, ?, ?, ?)", project, name, value, activity.now())


def since() -> str:
    """When this was first here. ★ What was finished before it is never added by itself."""
    return _all("SELECT value FROM version_settings WHERE project = '*' AND name = 'since'")[0][0]
