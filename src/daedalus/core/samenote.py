"""Whether a note still says what it said when it was committed (commit 24b).

Obsidian writes a note's properties its own way as soon as one is touched: lists one item to a line, other quotes, a date without any. That's no
edit, so it doesn't hold up a merge. ★ Everything the note says is compared: every property, every task and its files and checks, and
the text. ★ A note that can't be read counts as changed. This only looks: his file is never put back or tidied.
"""

from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path
from typing import Any

import yaml

from . import notes

UNREADABLE = "it can't be read, so nobody knows whether it still says the same"
SHOWN = 60  # characters of a value that's quoted back to him
# What a property is, for him. One that isn't here goes by its own name.
_KEYS = {"status": "its status", "spec": "the note it was written from", "decisions": "what it decides", "choices": "the choices it gave you",
         "asked": "what you asked for", "related": "the notes it links", "shared_refs": "the shared notes it links", "project_refs": "the other projects' notes it links",
         "supersedes": "which version it replaces", "context_used": "what Claude read for it", "not_included": "what it leaves out",
         "leaves_alone": "what it leaves alone", "packages": "what it installs", "checks": "how it's tested", "unseen": "what it settled that nobody would notice", "ideas": "what it suggests besides", "created": "its date", "source": "who wrote it", "category": "what kind of decision it is"}
_TASK = {"agent": "who does it", "summary": "what it does", "adds": "what it adds", "source": "where that comes from", "after": "what it waits for", "red_test": "its tests",
         "red_test_note": "the note on its tests", "done_when": "how it's checked", "max_iterations": "how many tries it has",
         "budget_usd": "what it may spend", "protected": "the files it must leave alone", "goal": "its kind"}


class _Strict(yaml.SafeLoader):
    """A property written twice says two things, so the note can't be read."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        keys = [k.value for k, _ in node.value]
        if len(set(keys)) != len(keys):
            raise yaml.constructor.ConstructorError(None, None, "a property is there twice", node.start_mark)
        return super().construct_mapping(node, deep)


def _meant(value: Any) -> Any:
    """A value without how it's written. ★ true and 1 stay two things."""
    if isinstance(value, dict):
        return {str(k): _meant(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_meant(v) for v in value]
    if isinstance(value, bool) or value is None:
        return ("is", value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return float(value) if isinstance(value, (int, float)) else value


def _read(text: str) -> tuple[dict[str, Any], str]:
    """What the note says: its properties and its text. ValueError if that can't be told."""
    text = text.removeprefix("﻿").replace("\r\n", "\n")
    raw, body = notes.split_frontmatter(text)
    if raw is None and text.startswith("---"):
        raise ValueError("its properties never end")
    try:
        fm = yaml.load(raw, _Strict) if raw else {}  # noqa: S506 - a SafeLoader
    except (yaml.YAMLError, ValueError, TypeError, RecursionError) as e:
        raise ValueError(str(e)) from None
    if not isinstance(fm, dict):
        raise ValueError("its properties aren't a list of names and values")
    lines = "\n".join(ln.rstrip() for ln in body.split("\n")).strip("\n")
    return _meant(fm), re.sub(r"\n{3,}", "\n\n", lines)


def _short(value: Any) -> str | None:
    if isinstance(value, tuple):
        value = {True: "yes", False: "no", None: "nothing"}[value[1]]
    if isinstance(value, float):
        value = f"{value:g}"
    return value if isinstance(value, str) and "\n" not in value and len(value) <= SHOWN else None


def _different(what: str, was: Any, now: Any) -> str:
    old, new = _short(was), _short(now)
    if was is None:
        return f"{what} was added" + (f": “{new}”" if new else "")
    if now is None:
        return f"{what} was taken out"
    return f"{what} is “{new}” now, not “{old}”" if old is not None and new is not None else f"{what} is different"


def _tasks(was: Any, now: Any) -> list[str]:
    if not all(isinstance(x, list) and all(isinstance(t, dict) and isinstance(t.get("id"), str) for t in x) for x in (was, now)):
        return ["its parts are different"]
    old, new = {t["id"]: t for t in was}, {t["id"]: t for t in now}
    out = [f"part {i} was taken out" for i in old if i not in new] + [f"part {i} was added" for i in new if i not in old]
    for i in (i for i in old if i in new):
        for key in dict.fromkeys([*old[i], *new[i]]):
            a, b = old[i].get(key), new[i].get(key)
            if a == b:
                continue
            if key == "files" and all(isinstance(x, list) and all(isinstance(f, str) for f in x) for x in (a, b)):
                more, less = [f for f in b if f not in a], [f for f in a if f not in b]
                out.append(f"part {i} may change other files" + (f": {', '.join(more)} is new" if more else "") + (f"{';' if more else ':'} {', '.join(less)} is gone" if less else ""))
            else:
                out.append(f"in part {i}, " + _different(_TASK.get(key, f"its “{key}”"), a, b))
    return out or ["its parts are in another order"]


def changes(was: str, path: Path) -> list[str]:
    """What the note at ``path`` says that ``was`` doesn't, in plain words; [] if it says the same."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            now = f.read().decode("utf-8")
        (old, before), (new, after) = _read(was), _read(now)
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return [UNREADABLE]
    out = []
    for key in dict.fromkeys([*old, *new]):
        a, b = old.get(key), new.get(key)
        if a != b:
            out += _tasks(a, b) if key == "tasks" else [_different(_KEYS.get(key, f"its “{key}”"), a, b)]
    return out + (["its text is different"] if before != after else [])


__all__ = ["UNREADABLE", "changes"]
