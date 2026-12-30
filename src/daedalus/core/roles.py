"""Roles (commit 18b): each agent is a note in the project vault's ``agents/``, and only Mohamed writes one.

    status     active or paused
    name       what it's called on the page
    specialty  one line, what it's for
    owns       the files it may write: patterns relative to the checkout (``src/**``, ``docs/*.md``, ``README.md``)
    can_run    the programs it may run, each on daedalus.toml's list, and installed (commit 21: one that isn't is left out)

and in the body, ``## How this agent works`` goes into its prompt. ★ At most HOW_MAX characters: a longer one makes the
note invalid, and nothing is ever cut.

★ A role is data. Nothing in daedalus lists the roles there are; it reads the folder, every time, so a new note is a
new agent without a restart. An invalid note is still a role, with its ``problems``: it does no work, and the page says
what's wrong. The one name daedalus knows is ``orchestrator``, the agent Mohamed talks to, which must exist and owns
nothing.
"""

from __future__ import annotations

import os
import posixpath
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable

from . import checks, notes
from .errors import ProposalError
from .policy import Op, authorize, path_matches
from .session import Session

FOLDER = "agents"
ORCHESTRATOR = "orchestrator"
VERSION_CONTROL = "version-control"  # commit 25a: built in, and only on the Versions page: ``load`` never lists it
DEFAULT = "backend"  # who takes a /goal or /code that names nobody
HOW, HANDOFFS = "How this agent works", "Hand-offs"
HOW_MAX = 4_000
SLUG = re.compile(r"[a-z][a-z0-9-]{0,31}")
# Names the feed gives to those who aren't roles: Claude, the picker, and the coder from before roles.
RESERVED = ("claude", "coder", "mohamed", "picker", "unknown", VERSION_CONTROL)


class RoleError(ProposalError):
    """No such role, or one that can't take work."""


@dataclass(frozen=True)
class Role:
    slug: str
    name: str
    specialty: str
    owns: tuple[str, ...]
    can_run: tuple[str, ...]
    paused: bool
    how: str
    problems: tuple[str, ...] = ()  # why it can't work, in words for Mohamed
    missing: tuple[str, ...] = ()  # listed in can_run, and not installed in the project, so ★ never in ``can_run``

    @property
    def active(self) -> bool:
        return not self.paused and not self.problems

    def may_write(self, path: str) -> bool:
        return path_matches(path, self.owns)


def is_test_file(path: str) -> bool:
    return checks.is_test_file(path)


# Reading ---------------------------------------------------------------------------------------------

def section(body: str, heading: str) -> str | None:
    """The text under ``## heading``, up to the next ``## ``; None if there's no such section."""
    m = re.search(rf"^## {re.escape(heading)}[ \t]*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m.group(1).strip() if m else None


def _strings(value: Any) -> tuple[str, ...]:
    return tuple(v.strip() for v in value if isinstance(v, str) and v.strip()) if isinstance(value, list) else ()


def _matches_nothing(pattern: str) -> str:
    """Why no file an agent may write could ever match ``pattern`` (commit 23.0), or "". "README.md, docs/**" was one pattern, and
    the agent owned nothing."""
    if pattern != pattern.strip() or re.search(r"[,;\n]", pattern):
        return "it reads as several in one; give each its own entry, e.g. [\"README.md\", \"docs/**\"]"
    if re.search(r"[{}\[\]]", pattern):
        return "only *, ** and ? mean something here; write each one out"
    parts = pattern.removesuffix("/").split("/")
    if "" in parts or "." in parts:
        return f"write it as {posixpath.normpath(pattern)}"
    low = [p.casefold() for p in parts]
    if low[0] == "vault" or {".git", ".obsidian"} & set(low):
        return "no agent writes code there"
    return ""


def owns_problems(owns: Iterable[str]) -> list[str]:
    out = []
    for p in owns:
        if p.startswith(("/", "~", "!")) or "\\" in p or ".." in p.split("/") or posixpath.normpath(p) == ".":
            out.append(f"owns has {p!r}, which must be a path or pattern inside the project, e.g. src/**")
        elif why := _matches_nothing(p):
            out.append(f"owns has {p!r}, which can't match any file the project could hold: {why}")
    return out


def role_problems(slug: str, fm: dict[str, Any], body: str, allow: Iterable[str] | None) -> list[str]:
    """What only a role can get wrong; ``notes.validate`` covers the rest. ``allow``: daedalus.toml's programs, or None
    if the project has no daedalus.toml, and so can't run anything yet."""
    out = []
    if not SLUG.fullmatch(slug):
        out.append(f"the file name {slug!r} must be lower-case letters, digits and dashes, starting with a letter")
    elif slug in RESERVED and slug != VERSION_CONTROL:
        out.append(f"{slug!r} is a name daedalus uses itself; rename the file")
    for key, what in (("name", "what it's called"), ("specialty", "what it's for, in one line")):
        value = fm.get(key)
        if key in fm and (not isinstance(value, str) or not value.strip() or "\n" in value.strip()):
            out.append(f"{key} is empty: say {what}" if not value else f"{key} must be one line of text")
    owns, can_run = _strings(fm.get("owns")), _strings(fm.get("can_run"))
    if slug == ORCHESTRATOR:
        if owns:
            out.append("the orchestrator owns no files: it hands work out and does none itself")
        if fm.get("status") == "paused":
            out.append("the orchestrator can't be paused: it's the agent you talk to")
    elif slug == VERSION_CONTROL:
        if owns:
            out.append("version control owns no files: it writes no code")
        if fm.get("status") == "paused":
            out.append("version control can't be paused: it looks after what's in the project")
    elif not owns and isinstance(fm.get("owns"), list):
        out.append("owns is empty: list the files it may write, e.g. src/**")
    out += owns_problems(owns)
    if allow is not None and (extra := [c for c in can_run if c not in set(allow)]):
        out.append(f"can_run has {', '.join(extra)}, which daedalus.toml doesn't allow")
    how = section(body, HOW)
    if not how:
        out.append(f"the section “## {HOW}” is {'missing' if how is None else 'empty'}")
    elif len(how) > HOW_MAX:
        out.append(f"“{HOW}” is {len(how):,} characters, and the limit is {HOW_MAX:,}; shorten it, since nothing is cut")
    return out


def _settings(repo: Path):
    from daedalus.sandbox.config import FILENAME, ProjectConfig, load_config
    from daedalus.sandbox.errors import SandboxConfigError

    if not (repo / FILENAME).exists():
        return None
    try:
        return load_config(repo)
    except SandboxConfigError:
        return ProjectConfig(())


def allowed_programs(repo: Path) -> tuple[str, ...] | None:
    config = _settings(repo)
    return None if config is None else config.allow


def _parse(slug: str, text: str, allow: tuple[str, ...] | None) -> Role:
    raw, body = notes.split_frontmatter(text)
    fm, error = notes.load_frontmatter(raw) if raw is not None else ({}, "the note has no properties")
    problems = [error] if error else notes.validate(fm, "agent", FOLDER) + role_problems(slug, fm, body, allow)
    text_of = lambda key: " ".join(fm[key].split()) if isinstance(fm.get(key), str) else ""  # noqa: E731
    return Role(slug, text_of("name") or slug.replace("-", " ").capitalize(), text_of("specialty"),
                _strings(fm.get("owns")), _strings(fm.get("can_run")), fm.get("status") == "paused",
                section(body, HOW) or "", tuple(problems))


def load_from(vault: Path, repo: Path) -> list[Role]:
    """★ Every role there is, from the notes as they are now: the orchestrator first, then by file name."""
    config = _settings(repo)
    folder, found, allow = vault / FOLDER, {}, None if config is None else config.allow
    for path in sorted(folder.glob("*.md")) if folder.is_dir() and not folder.is_symlink() else []:
        try:
            if path.is_symlink():
                raise OSError("it's a symlink")
            found[path.stem] = _parse(path.stem, path.read_text("utf-8"), allow)
        except (OSError, UnicodeDecodeError) as e:
            found[path.stem] = Role(path.stem, path.stem, "", (), (), False, "", (f"the note can't be read: {e}",))
    found.pop(VERSION_CONTROL, None)
    # ★ A test check of the project's own (commit 26a) runs on everyone's work, so everyone may run it. He allowed it with the plan that brought it.
    if theirs := tuple(c.argv[0] for c in config.more if c.kind == checks.TEST) if config is not None else ():
        found = {k: replace(r, can_run=tuple(dict.fromkeys((*r.can_run, *theirs)))) if k != ORCHESTRATOR else r for k, r in found.items()}
    first = found.pop(ORCHESTRATOR, None) or Role(ORCHESTRATOR, "Orchestrator", "", (), (), False, "", (
        f"{FOLDER}/{ORCHESTRATOR}.md is missing",))
    return [first, *found.values()]


def version_control(session: Session) -> Role:
    """★ Always there: a vault without its note, or with a broken one, gets it as it comes with Daedalus."""
    from .lifecycle import TEMPLATES

    rel, ours = f"{FOLDER}/{VERSION_CONTROL}.md", TEMPLATES / "project-vault"
    for vault in (session.active_vault, ours):
        path = vault / rel
        try:
            role = _parse(VERSION_CONTROL, path.read_text("utf-8").replace("{{date}}", "2026-01-01"), None) if not path.is_symlink() else None
        except (OSError, UnicodeDecodeError):
            continue
        if role is not None and (not role.problems or vault == ours):
            return role
    raise RoleError(f"{ours / rel} is missing")


def load(session: Session) -> list[Role]:
    """The project's roles. ★ ``can_run`` has only what's installed: an agent isn't told of a command that isn't there."""
    from daedalus.sandbox import approved, runner

    found = load_from(session.active_vault, approved.place(session.active, session.active_repo, session.worktree, "daedalus.toml"))
    gone = set(runner.not_installed(session, {c for r in found for c in r.can_run}))
    return [replace(r, can_run=tuple(c for c in r.can_run if c not in gone), missing=tuple(c for c in r.can_run if c in gone))
            for r in found] if gone else found


def missing(session: Session) -> list[str]:
    """What the roles may run and the project doesn't have, in words for Mohamed: one line a program."""
    names: dict[str, list[str]] = {}
    for r in load(session):
        for c in r.missing:
            names.setdefault(c, []).append(r.slug)
    return [f"{c} is allowed for {' and '.join(who)} but isn't installed in {session.active}" for c, who in names.items()]


def workers(session: Session) -> dict[str, Role]:
    """The roles that can take a task, by file name."""
    return {r.slug: r for r in load(session) if r.active and r.slug != ORCHESTRATOR}


def why_not(session: Session, slug: Any) -> str | None:
    """Why ``slug`` can't take work, or None if it can. The words suit Claude and Mohamed alike."""
    found = {r.slug: r for r in load(session)}
    can = ", ".join(s for s, r in found.items() if r.active and s != ORCHESTRATOR) or "none yet"
    if slug == ORCHESTRATOR:
        return f"the orchestrator hands work out and does none itself; the agents that can: {can}"
    role = found.get(slug) if isinstance(slug, str) else None
    if role is None:
        return f"there's no agent {slug!r}; the agents that can take work: {can}"
    if role.problems:
        return f"{slug}'s note is invalid ({'; '.join(role.problems)}), so it can't take work; those that can: {can}"
    return f"{slug} is paused; the agents that can take work: {can}" if role.paused else None


def get(session: Session, slug: str) -> Role:
    if (why := why_not(session, slug)) is not None:
        raise RoleError(why)
    return workers(session)[slug]


def summary(session: Session) -> list[dict[str, Any]]:
    """The roles a plan can give tasks to, for Claude."""
    return [{"agent": r.slug, "name": r.name, "specialty": r.specialty, "owns": list(r.owns),
             "can_run": list(r.can_run)} for r in workers(session).values()]


def create(session: Session, slug: str, name: str, specialty: str, owns: Iterable[str], can_run: Iterable[str] = ()) -> str:
    """★ Mohamed's action: ``agents/<slug>.md`` from the vault's template, with exactly what he entered (commit 23c), committed. Its
    vault path. How it works is the template's until he changes it in Obsidian. ★ One that couldn't work isn't written: an agent
    with no files to write is refused."""
    import json
    from datetime import date

    from .apply import Change, apply_changes, repo_for
    from .lifecycle import TEMPLATES
    from .vaultio import write_lock

    if not SLUG.fullmatch(slug) or slug in RESERVED:
        raise RoleError(f"{slug!r} can't be an agent's file name: lower-case letters, digits and dashes, starting with a "
                        f"letter, and not one of {', '.join(RESERVED)}")
    rel = f"{FOLDER}/{slug}.md"
    own, ours = session.active_vault / "templates" / "agent.md", TEMPLATES / "project-vault" / "templates" / "agent.md"
    text = (own if own.is_file() else ours).read_text("utf-8")
    if not section(text, HOW):  # a vault from before 23c: its template leaves this for him to write
        text = text.replace(f"## {HOW}\n", f"## {HOW}\n\n{section(ours.read_text('utf-8'), HOW)}\n", 1)
    raw = notes.split_frontmatter(text)[0] or ""
    filled = raw
    for key, value in (("name", " ".join(name.split())), ("specialty", " ".join(specialty.split())), ("owns", list(owns)), ("can_run", list(can_run))):
        filled, n = re.subn(rf"(?m)^{key}:.*$", lambda _m: f"{key}: {json.dumps(value, ensure_ascii=False)}", filled, count=1)  # noqa: B023
        if n != 1:
            raise RoleError(f"the vault's templates/agent.md has no {key}: line to fill in")
    text = text.replace(raw, filled, 1).replace("{{date}}", date.today().isoformat()).replace("{{title}}", " ".join(name.split()))
    if bad := _parse(slug, text, allowed_programs(session.active_repo)).problems:
        raise RoleError("; ".join(bad))
    with write_lock():
        target = authorize(session.active_vault / rel, Op.CREATE_ROLE, session)
        os.makedirs(target.path.parent, exist_ok=True)
        apply_changes(repo_for(session.registry, session.active), [Change(target.path, text, None)],
                      f"add the agent {slug}", message=[f"agent: add {slug}"])
    return rel


_OWNS = re.compile(r"^owns:[^\n]*\n(?:[ \t]+[^\n]*\n|-[^\n]*\n)*", re.M)


def set_owns(session: Session, slug: str, owns: Iterable[str]) -> Role:
    """★ Mohamed's action (commit 22e): which files an agent may write. Only ``owns`` changes, in one commit; every other
    byte of the note stays."""
    import hashlib
    import json

    from .apply import Change, apply_changes, repo_for
    from .vaultio import has_changes, write_lock

    owns, rel = tuple(dict.fromkeys(p.strip() for p in owns if p.strip())), f"{FOLDER}/{slug}.md"
    if slug == ORCHESTRATOR or not SLUG.fullmatch(slug):
        raise RoleError(f"{slug!r} isn't an agent that owns files")
    with write_lock():
        target = authorize(session.active_vault / rel, Op.SET_OWNS, session)
        repo = repo_for(session.registry, session.active)
        if has_changes(repo, os.path.relpath(target.path, os.path.realpath(repo))):
            raise RoleError(f"{rel} has changes that aren't committed, so it was left alone. Commit them, then try again.")
        old = target.path.read_bytes()
        raw, _ = notes.split_frontmatter(text := old.decode("utf-8"))
        found = list(_OWNS.finditer((raw or "") + "\n"))
        if len(found) != 1:
            raise RoleError(f"{rel} has no single owns line to change; change it in Obsidian")
        at = text.index(raw) + found[0].start()
        size = len(found[0].group()) - 1  # the line end stays
        new = f"{text[:at]}owns: {json.dumps(list(owns), ensure_ascii=False)}{text[at + size:]}"
        was, now = (notes.load_frontmatter(notes.split_frontmatter(t)[0] or "")[0] for t in (text, new))
        if {k: v for k, v in was.items() if k != "owns"} != {k: v for k, v in now.items() if k != "owns"}:
            raise RoleError(f"{rel} can't be changed without touching something else; change it in Obsidian")
        role = _parse(slug, new, allowed_programs(session.active_repo))
        if bad := [p for p in role.problems if p.startswith("owns")]:
            raise RoleError("; ".join(bad))
        if new != text:
            apply_changes(repo, [Change(target.path, new, hashlib.sha256(old).hexdigest())], f"{slug} owns {', '.join(owns)}",
                          message=[f"agent: {slug} owns {', '.join(owns)}"])
    return role


__all__ = ["DEFAULT", "FOLDER", "ORCHESTRATOR", "VERSION_CONTROL", "Role", "RoleError", "create", "get", "is_test_file", "load", "version_control",
           "load_from", "missing", "owns_problems", "set_owns", "summary", "why_not", "workers"]
