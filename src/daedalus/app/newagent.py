"""Adding an agent from the page (commit 23c): what the form offers, and what would surprise Mohamed before he adds it.

★ ``check`` runs as he fills the form in and again when he presses Add it, and an answer he hasn't seen stops the second one:
two agents that write the same files is something he decides, not something he finds out. ``roles.create`` writes the note."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from typing import Any, Iterable

from daedalus.core import context, goals, roles
from daedalus.core.policy import path_matches
from daedalus.core.session import Session
from daedalus.sandbox.config import load_config, max_agents
from daedalus.sandbox.errors import SandboxConfigError

from . import describe

NAME_MAX, GOOD_AT_MAX, FOLDERS_MAX, SHOWN = 40, 120, 40, 200
_WILD = re.compile(r"[*?]")


@dataclass(frozen=True)
class Asked:
    slug: str
    name: str
    good_at: str
    owns: tuple[str, ...]
    can_run: tuple[str, ...]


def slug_of(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def pattern(folder: str) -> str:
    """What ``owns`` says for a folder he picked or typed: everything below it. A pattern of his own stays as it is, and so does a
    file's name."""
    folder = " ".join(folder.split())
    if _WILD.search(folder):
        return folder
    folder = folder.rstrip("/")
    return folder if posixpath.splitext(folder)[1] and not folder.startswith(".") else f"{folder}/**"


def _files(session: Session) -> list[str]:
    return [f for f in context.tracked(session.active_repo) if not f.startswith("vault/")]


def _workers(session: Session) -> list[roles.Role]:
    return [r for r in roles.load(session) if r.slug != roles.ORCHESTRATOR]


def _overlap(mine: str, theirs: str, files: list[str]) -> bool:
    """Whether one file could be both agents' to write: one there is now, or one either could make."""
    if any(path_matches(f, (mine,)) and path_matches(f, (theirs,)) for f in files):
        return True
    start = lambda p: _WILD.split(p)[0]  # noqa: E731 - as far as it names one place
    return any(path_matches(f"{start(a)}a-new-file" if start(a).endswith("/") or not start(a) else start(a), (b,))
               for a, b in ((mine, theirs), (theirs, mine)))


def commands(session: Session) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(what the project lets agents run, which of those are ticked at first: its tests and its linter)."""
    try:
        cfg = load_config(session.active_repo)
    except SandboxConfigError:
        return (), ()
    return cfg.allow, tuple(c for c in cfg.allow if c in (goals.SUITE_ARGV[0], *(k.argv[0] for k in cfg.checks)))


def form(session: Session) -> dict[str, Any]:
    """The project's folders that have code in them, who may change each already, and its commands."""
    files, team = _files(session), _workers(session)
    folders = sorted({"/".join(f.split("/")[:n]) for f in files for n in range(1, f.count("/") + 1)})
    allow, ticked = commands(session)
    return {"words": describe.NEW_AGENT, "folders": [
        {"path": d, "who": describe.also_changes([r.name for r in team if any(_overlap(f"{d}/**", o, files) for o in r.owns)])}
        for d in folders[:SHOWN]], "more": describe.more_folders(len(folders) - SHOWN) if len(folders) > SHOWN else "",
        "commands": [{"name": c, "ticked": c in ticked} for c in allow], "no_commands": "" if allow else describe.NO_COMMANDS_HERE}


def _line(value: Any, most: int) -> str:
    text = value.strip() if isinstance(value, str) else ""
    return "" if len(text) > most or any(ord(c) < 32 for c in text) else text


def check(session: Session, name: Any, good_at: Any, folders: Any, runs: Any) -> tuple[Asked, list[str], list[str]]:
    """(what the note would say, what stops it, what would surprise him), in plain words."""
    owns = tuple(dict.fromkeys(pattern(f) for f in _list(folders)))[:FOLDERS_MAX]
    asked = Asked(slug_of(_line(name, NAME_MAX)), _line(name, NAME_MAX), _line(good_at, GOOD_AT_MAX), owns, tuple(dict.fromkeys(_list(runs))))
    allow, _ticked = commands(session)
    team, files = _workers(session), _files(session)
    wrong = []
    if not asked.name or not asked.slug:
        wrong.append(describe.NEW_AGENT_NAME)
    elif not roles.SLUG.fullmatch(asked.slug) or asked.slug in roles.RESERVED:
        wrong.append(describe.agent_name_taken(asked.name, used=False))
    elif asked.slug in {r.slug for r in roles.load(session)} or asked.name.casefold() in {r.name.casefold() for r in team}:
        wrong.append(describe.agent_name_taken(asked.name, used=True))
    if not asked.good_at:
        wrong.append(describe.NEW_AGENT_GOOD_AT)
    if not owns:
        wrong.append(describe.NEW_AGENT_FOLDER)
    wrong += [describe.sentence(p) for p in roles.owns_problems(owns)]
    if extra := [c for c in asked.can_run if c not in allow]:
        wrong.append(describe.sentence(f"daedalus.toml doesn't let agents run {', '.join(extra)}"))
    surprises = []
    if owns and not wrong:
        for p in owns:
            if who := [r.name for r in team if any(_overlap(p, o, files) for o in r.owns)]:
                surprises.append(describe.same_folder(who, p))
            if not any(path_matches(f, (p,)) for f in files):
                surprises.append(describe.new_folder(p))
        if not asked.can_run:
            surprises.append(describe.CANT_RUN)
        most = max_agents(session.active_repo)
        if len(team) + 1 > most:
            surprises.append(describe.more_than_run(len(team) + 1, most))
    return asked, wrong, surprises


def _list(value: Any) -> list[str]:
    return [v.strip() for v in value if isinstance(v, str) and v.strip() and len(v) <= 200] if isinstance(value, (list, tuple)) else []


def unseen(surprises: Iterable[str], seen: Any) -> list[str]:
    """What he'd be surprised by and hasn't been shown."""
    shown = set(_list_of_any(seen))
    return [s for s in surprises if s not in shown]


def _list_of_any(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


__all__ = ["Asked", "check", "form", "slug_of", "unseen"]
