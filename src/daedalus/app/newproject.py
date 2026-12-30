"""Starting a project from the page (commit 26b): what the form says before anything is made. ``core.beginning`` makes it, and checks it all again."""

from __future__ import annotations

import os
import shlex
from pathlib import Path
from typing import Any

from daedalus.core import beginning, notes
from daedalus.core.lifecycle import TEMPLATES, LifecycleError

from . import describe


def short(path: Path) -> str:
    home = os.path.realpath(os.path.expanduser("~"))
    return f"~{str(path)[len(home):]}" if str(path).startswith(home + os.sep) else str(path)


def _team(more: tuple[str, ...]) -> list[str]:
    files = [*(TEMPLATES / "project-vault" / "agents").glob("*.md"), *(TEMPLATES / "more-agents" / f"{m}.md" for m in more)]
    said = [(f.stem != "orchestrator", notes.load_frontmatter(notes.split_frontmatter(f.read_text("utf-8"))[0] or "")[0]["name"]) for f in files]
    return [name for _, name in sorted(said)]


def check(name: Any, place: Any, frontend: bool, idea: bool, registry_path=None) -> dict[str, Any]:
    """{the name it gets, the folder that goes with it, what will be made, why not}."""
    name, place = (v if isinstance(v, str) else "" for v in (name, place))
    slug = beginning.name_of(name)
    out = {"name": slug, "place": beginning.place_for(slug) if slug else "", "makes": [], "wrong": ""}
    try:
        asked = beginning.look(name, place, registry_path)
    except beginning.CantBegin as e:
        return {**out, "wrong": describe.cant_begin(e.why, **e.about)}
    except LifecycleError as e:
        return {**out, "wrong": describe.sentence(e)}
    return {**out, "makes": describe.begins(short(asked.place), _team(beginning.MORE_AGENTS if frontend else ()), idea, [short(p) for p in asked.parents])}


def line(name: str, place: str, idea: str, frontend: bool) -> str:
    """``/new``, with his idea after the first line, to the letter."""
    more = [w for m in (beginning.MORE_AGENTS if frontend else ()) for w in ("--with", m)]
    return "/new " + shlex.join([name, "--at", place, *more]) + ("\n" + idea if idea else "")


__all__ = ["check", "line", "short"]
