"""What a planning step says Claude read (commit 24a): the file's own description, or else its folder. No model call.

A note is described by its title. A code file is described by what it says about itself at its top: its docstring, its first comment, a page's
heading, or a ``description`` in the project's settings. ★ It's only used if it's plain words; otherwise the step names the folder.
"""

from __future__ import annotations

import ast
import re
from pathlib import PurePosixPath
from typing import Any

from daedalus.core import context, notes, plain
from daedalus.core.policy import PolicyError
from daedalus.core.session import Session

from . import describe

HEAD = 4_000  # characters of a file its description may be in
_COMMENT = re.compile(r"\A(?:#![^\n]*\n)?\s*(?:/\*+|//+|#+|<!--|--)[ \t]*([^\n]+?)[ \t]*(?:\*/|-->)?[ \t]*(?:\n|\Z)")
_SETTING = re.compile(r"""^\s*"?description"?\s*[=:]\s*"([^"\n]+)\"""", re.M)


def _first_sentence(text: str) -> str:
    line = " ".join(re.split(r"\n\s*\n", text.strip())[0].split())
    return re.split(r"(?<=[.!?])\s+(?=[A-Z])", line)[0].rstrip(".")


def about(name: str, text: str) -> str:
    """What a code file says it is, or ""."""
    if name.endswith(".py"):
        try:
            return _first_sentence(ast.get_docstring(ast.parse(text)) or "")
        except (SyntaxError, ValueError, RecursionError):
            return ""
    text = text[:HEAD]
    if name.endswith((".toml", ".json")):
        return _first_sentence(m.group(1)) if (m := _SETTING.search(text)) else ""
    return _first_sentence(m.group(1)) if (m := _COMMENT.match(text)) else ""


def _title(text: str) -> str:
    return next((ln[2:].strip() for ln in notes.split_frontmatter(text)[1].splitlines() if ln.startswith("# ")), "")


def line(session: Session, kind: str, target: str) -> str:
    """One file Claude read, through the same checks as its own read."""
    try:
        said = _title(context.note_text(session, target)) if kind == "note" else about(target.rsplit("/", 1)[-1], context.code_text(session, target))
    except (PolicyError, OSError, ValueError, LookupError):
        said = ""
    whole = " " in said and plain.ok(said, "adds")  # one word is only its name again
    return describe.read_one(kind, _folder(target), said if whole else "", _is_test(target))


def _folder(target: str) -> str:
    """The folder it's in, as he'd say it: a note's own kind of folder, a code file's nearest one. "" at the top."""
    parts = PurePosixPath(target.partition(":")[2] or target).parts[:-1]
    return (parts[0] if ":" in target else parts[-1]) if parts else ""


def _is_test(target: str) -> bool:
    parts = PurePosixPath(target).parts
    return ":" not in target and (bool({"test", "tests", "__tests__"} & set(parts[:-1])) or parts[-1].startswith("test_"))


def shown(steps: list[Any]) -> list[tuple[Any, str, str]]:
    """``(step, its line, all of it)`` for the panel. Reads that follow each other and are told apart only by a number are one line."""
    out: list[tuple[Any, str, str]] = []
    group: list[Any] = []

    def close() -> None:
        if group:
            targets = [s.full.split(": ", 1)[0] for s in group]
            said = group[0].line if len(group) == 1 and group[0].line != describe.READ_BEFORE_24 else \
                describe.read_many(len(group), "note" if ":" in targets[0] else "code", _folder(targets[0]), _is_test(targets[0]))
            out.append((group[0], said, "\n".join(s.full for s in group)))
            group.clear()

    def alike(s: Any) -> tuple[Any, ...] | None:
        """What it can share a line with. None: it has a description of its own, so it keeps its own line."""
        if s.kind != "read":
            return None
        target = s.full.split(": ", 1)[0]
        kind = "note" if ":" in target else "code"
        if kind == "code" and s.line not in (describe.READ_BEFORE_24, describe.read_one(kind, _folder(target), "", _is_test(target))):
            return None
        return s.who, kind, _folder(target), _is_test(target)

    for s in steps:
        if (same := alike(s)) is None:
            close()
            out.append((s, s.line, s.full))
        else:
            if group and alike(group[0]) != same:
                close()
            group.append(s)
    close()
    return out


__all__ = ["about", "line", "shown"]
