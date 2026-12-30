"""A project from nothing (commit 26b): a name, a place, and Mohamed's idea.

★ It never touches a folder that has anything in it, hidden files included. Everything is made in a folder of its own beside the place he
chose, and moved there in one step, which the file system refuses if something has turned up there meanwhile. The project is registered last,
so one that failed is never in the menu. If a step fails, only what was made here is taken away.

Nothing is chosen for him: no framework, no example code, no package. Those come from plans he approves.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from . import lifecycle, notes, registry as registry_mod, schema
from .lifecycle import GITIGNORE, INIT_MESSAGE, TEMPLATES, VAULT_DIR, LifecycleError
from .registry import SHARED_NAME, RegistryError, load_registry
from .vaultio import CommitFailed, commit_paths, git, write_lock

HOME_FOR_CODE = "~/code"
NAME_MAX, IDEA_MAX = 60, 200_000
MORE_AGENTS = ("frontend",)
SETTINGS = "daedalus.toml"


class CantBegin(LifecycleError):
    """``why`` is one of ``app.describe``'s reasons, with what it's about in ``about``."""

    def __init__(self, why: str, /, **about: str) -> None:
        super().__init__(f"{why}: {', '.join(about.values())}" if about else why)
        self.why, self.about = why, about


@dataclass(frozen=True)
class Asked:
    name: str  # as the menu and the folder say it
    place: Path
    parents: tuple[Path, ...]  # folders on the way there that don't exist yet, the outermost first


@dataclass(frozen=True)
class Begun:
    name: str
    place: Path
    vault: Path
    sha: str


def nothing_yet(files: Iterable[str]) -> bool:
    """★ Whether a project has only what was made here: then nothing is missing, and there's nothing to read, test or leave alone."""
    return not {f for f in files if not f.startswith(f"{VAULT_DIR}/")} - {SETTINGS, GITIGNORE}


def name_of(typed: str) -> str:
    """★ One plain folder name out of whatever he typed: never a path, an option or a hidden file. "" when nothing is left."""
    plain = unicodedata.normalize("NFKD", typed if isinstance(typed, str) else "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_]+", "-", plain).strip("-_")


def place_for(name: str) -> str:
    return f"{HOME_FOR_CODE}/{name}"


def look(name: str, place: str = "", registry_path=None) -> Asked:
    """What would be made and where, or ``CantBegin``. It changes nothing."""
    slug = name_of(name)
    if not slug or slug.casefold() == SHARED_NAME:
        raise CantBegin("name")
    if len(slug) > NAME_MAX:
        raise CantBegin("name_long")
    try:
        known = load_registry(registry_path).projects
    except RegistryError as e:
        raise LifecycleError(str(e)) from None
    if had := next((n for n in known if n.casefold() == slug.casefold()), None):
        raise CantBegin("taken", name=had)
    typed = place.strip() if isinstance(place, str) else ""
    raw = os.path.expanduser(typed or place_for(slug))
    if any(ord(c) < 32 for c in raw) or not os.path.isabs(raw) or ".." in Path(raw).parts:
        raise CantBegin("place", place=typed)
    at = Path(raw)
    if at.is_symlink() or os.path.lexists(at) and not at.is_dir():
        raise CantBegin("not_a_folder", place=str(at))
    at = Path(os.path.realpath(at.parent)) / at.name
    try:
        if at.is_dir() and (inside := sorted(os.listdir(at))):  # ★ a hidden file is something too
            raise CantBegin("something_there", place=str(at), what=inside[0])
        there = next(p for p in (at, *at.parents) if p.is_dir())
        if repo := next((p for p in (there, *there.parents) if os.path.lexists(p / ".git")), None):
            raise CantBegin("inside", place=str(repo))
    except PermissionError:
        raise CantBegin("cant_write", place=str(at)) from None
    if any(os.path.lexists(p) and not p.is_dir() for p in at.parents):
        raise CantBegin("not_a_folder", place=str(next(p for p in at.parents if os.path.lexists(p) and not p.is_dir())))
    beside = there.parent if there == at else there
    if not os.access(beside, os.W_OK | os.X_OK):
        raise CantBegin("cant_write", place=str(beside))
    return Asked(slug, at, tuple(reversed([p for p in at.parents if not p.exists()])))


def _settings(vault: Path) -> str:
    """The first daedalus.toml: what the starting agents' notes say they may run, once a plan has brought it."""
    may: dict[str, None] = {"pytest": None}
    for note in sorted((vault / "agents").glob("*.md")):
        may |= dict.fromkeys(notes.load_frontmatter(notes.split_frontmatter(note.read_text("utf-8"))[0] or "")[0].get("can_run") or [])
    allow = ", ".join(f'"{p}"' for p in may)
    return f"# What agents may run here, always in the sandbox (docs/spec/sandbox.md).\n[sandbox]\nallow = [{allow}]\n"


def _fill(at: Path, idea: str, more: tuple[str, ...], templates: Path) -> str:
    """Everything a new project has, committed as its one first version. ``at`` is a folder made here."""
    git(at, "init", "-q", "-b", "main")
    vault = at / VAULT_DIR
    for agent in more:
        (vault / "agents").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(templates / "more-agents" / f"{agent}.md", vault / "agents" / f"{agent}.md")
    lifecycle.copy_template(vault, templates)
    lifecycle.write_obsidian_types(vault)
    if idea.strip():
        (vault / schema.IDEA).write_bytes(idea.encode("utf-8"))  # ★ to the letter: nothing before it, nothing after it
    (at / SETTINGS).write_text(_settings(vault), encoding="utf-8")
    (at / GITIGNORE).write_text("".join(f"{line}\n" for line in lifecycle.CACHE_IGNORES), encoding="utf-8")
    files = [VAULT_DIR, SETTINGS, GITIGNORE]
    return commit_paths(at, files, [INIT_MESSAGE], add=files)


def who_commits(beside: Path) -> None:
    try:
        git(beside, "var", "GIT_COMMITTER_IDENT")
        git(beside, "var", "GIT_AUTHOR_IDENT")
    except CommitFailed:
        raise CantBegin("identity") from None


def begin(name: str, place: str = "", idea: str = "", more: tuple[str, ...] = (), registry_path=None, state_path=None,
          templates: Path = TEMPLATES) -> Begun:
    """★ Mohamed's alone. All of it, or nothing."""
    if unknown := [m for m in more if m not in MORE_AGENTS]:
        raise LifecycleError(f"there's no starting agent called {unknown[0]!r}")
    if len(idea) > IDEA_MAX:
        raise CantBegin("idea_long")
    with write_lock():
        asked = look(name, place, registry_path)
        made: list[Path] = []
        making = asked.place.parent / f".{asked.name}.daedalus-{secrets.token_hex(6)}"
        there = asked.place.is_dir()
        moved = False
        try:
            for p in asked.parents:
                p.mkdir()
                made.append(p)
            who_commits(asked.place.parent)
            making.mkdir()
            sha = _fill(making, idea, tuple(more), templates)
            ours = {p.relative_to(making) for p in making.rglob("*")}
            try:
                os.rename(making, asked.place)  # ★ one step, and refused if anything is there by now
            except OSError:
                raise CantBegin("something_there", place=str(asked.place), what="") from None
            moved = True
            registry_mod.register_project(asked.name, asked.place / VAULT_DIR, registry_path)
        except BaseException as e:
            if moved:
                _take_away(asked.place, ours, keep=there)
            shutil.rmtree(making, ignore_errors=True)
            for p in reversed(made):
                try:
                    p.rmdir()
                except OSError:
                    break  # something else is in it by now
            if isinstance(e, (LifecycleError, KeyboardInterrupt)) or not isinstance(e, Exception):
                raise
            raise CantBegin("failed", why=str(e)) from e
    return Begun(asked.name, asked.place, asked.place / VAULT_DIR, sha)


def _take_away(at: Path, ours: set[Path], keep: bool) -> None:
    """★ What was made here and nothing else: a file that isn't ours stays, and so does the folder it's in."""
    for rel in sorted(ours, key=lambda p: len(p.parts), reverse=True):
        path = at / rel
        try:
            path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        except OSError:
            pass  # a folder with something of his in it
    if not keep:
        try:
            at.rmdir()
        except OSError:
            pass


__all__ = ["Asked", "Begun", "CantBegin", "IDEA_MAX", "MORE_AGENTS", "begin", "look", "name_of", "nothing_yet", "place_for", "who_commits"]
