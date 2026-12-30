"""Changing what's in the project without ever rewriting its history (commit 25.0).

★ Every change is worked out beside the project, as a finished commit on top of ``main``: git puts the trees together in its own
store, no folder is touched and no branch moves. Then ``land`` moves the checkout forward to it in one step, which git calls a fast
forward. So there's no reset, rebase, amend or force here, and nothing else moves ``main``.
★ ``vault/`` is never part of it: notes stay as they are on ``main``, whatever is added, taken out or gone back to.
★ His unsaved edits: only the files a change touches can be in its way, and then nothing moves.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import worktree
from .vaultio import write_lock
from .worktree import TRAILER, VAULT, WorktreeError, _git, _out, _under_vault, checkout_head

BUSY = {"MERGE_HEAD": "a merge", "CHERRY_PICK_HEAD": "a cherry-pick", "REVERT_HEAD": "a revert", "rebase-merge": "a rebase",
        "rebase-apply": "a rebase", "BISECT_LOG": "a bisect"}


class Clash(WorktreeError):
    """The two change the same places."""

    def __init__(self, files: tuple[str, ...]) -> None:
        self.files = files
        super().__init__(f"both change {', '.join(files) or 'the same places'}")


class InTheWay(WorktreeError):
    """His own unsaved edits are in files the change touches. Nothing moved."""

    def __init__(self, files: tuple[str, ...], said: tuple[str, ...] = ()) -> None:
        self.files, self.said = files, said
        super().__init__(f"unsaved edits in {', '.join(files) or 'the project folder'} are in the way")


class Moved(WorktreeError):
    """main isn't where it was when this was worked out."""


class Busy(WorktreeError):
    """Something else is halfway through in his checkout."""


# Working a change out ---------------------------------------------------------------------------------------------------

def _entries(repo: Path, tree: str) -> dict[str, str]:
    """The top level of a tree: name -> the line git keeps for it."""
    return {e.partition("\t")[2]: e for e in _out(repo, "ls-tree", "-z", tree).split("\0") if e}


def code_of(repo: Path, commit: str) -> tuple[str, ...]:
    """What a commit holds apart from the notes. Two commits with the same are the same code."""
    return tuple(e for name, e in sorted(_entries(repo, commit).items()) if name.casefold() != VAULT)


def _with_notes_of(repo: Path, tree: str, main: str) -> str:
    """``tree`` with ``main``'s vault/ in it."""
    lines = [*code_of(repo, tree), *(e for name, e in _entries(repo, main).items() if name.casefold() == VAULT)]
    proc = worktree._feed(repo, "".join(f"{e}\0" for e in lines), "mktree", "-z")
    return proc.strip()


def _commit(repo: Path, tree: str, parents: list[str], subject: str, *trailers: str) -> str:
    args = [a for p in parents for a in ("-p", p)] + [a for text in (subject, "\n".join(trailers)) if text for a in ("-m", text)]
    return _out(repo, "commit-tree", tree, *args).strip()


def _together(repo: Path, main: str, other: str, base: str | None = None) -> str:
    """The tree of ``main`` with what ``other`` changed since ``base`` (or since they parted). Raises Clash."""
    proc = _git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", *([f"--merge-base={base}"] if base else []),
                main, other, check=False)
    if proc.returncode not in (0, 1):
        raise WorktreeError(f"git couldn't put them together: {proc.stderr.strip()[:300] or f'exit {proc.returncode}'}")
    tree, *files = proc.stdout.split("\0")
    if proc.returncode:
        raise Clash(tuple(dict.fromkeys(f for f in files if f)))
    return tree.strip()


def added(repo: Path, main: str, tip: str, subject: str, slug: str = "", notes_too: bool = False) -> str:
    """The commit that adds ``tip``'s work to ``main``. ``notes_too``: work from another computer of his can hold notes."""
    tree = _together(repo, main, tip)
    if not notes_too:
        tree = _with_notes_of(repo, tree, main)
    return _commit(repo, tree, [main, tip], subject, f"{TRAILER}: {slug}" if slug else "")


def parent(repo: Path, commit: str) -> str:
    """The commit ``main`` was at before ``commit``."""
    return _out(repo, "rev-parse", "--verify", f"{commit}^1").strip()


def undone(repo: Path, main: str, commits: list[str], subject: str) -> str:
    """★ One new commit that takes ``commits`` (steps of main, the newest first) out again. For something that was taken out, undoing
    that is what brings it back: git calls its branch merged already, so merging it again would bring nothing and report success."""
    at = main
    for c in commits:
        tree = _with_notes_of(repo, _together(repo, at, parent(repo, c), base=c), main)
        at = _commit(repo, tree, [main], subject)
    return at


def again(repo: Path, main: str, commits: list[str], subject: str) -> str:
    """One new commit that makes ``commits`` (steps of main, the oldest first) once more, on ``main`` as it is now."""
    at = main
    for c in commits:
        at = _commit(repo, _with_notes_of(repo, _together(repo, at, c, base=parent(repo, c)), main), [main], subject)
    return at


def as_it_was(repo: Path, main: str, old: str, subject: str) -> str:
    """A new commit on ``main`` with the code ``old`` had. The notes stay as they are now."""
    return _commit(repo, _with_notes_of(repo, old, main), [main], subject)


def files_between(repo: Path, a: str, b: str) -> dict[str, str]:
    """path -> A, M, D or T: what differs between two commits."""
    parts = _out(repo, "diff", "--name-status", "--no-renames", "-z", a, b).split("\0")
    return dict(zip(parts[1::2], parts[::2]))


def blob(repo: Path, commit: str, path: str) -> str | None:
    """What git keeps for one file in a commit (its mode and content's id), or None if it isn't there."""
    line = _out(repo, "ls-tree", commit, "--", path)
    return line.partition("\t")[0] or None


def text_at(repo: Path, commit: str, path: str) -> str:
    """One file of a commit as text; "" if it isn't there."""
    said = blob(repo, commit, path) if path else None
    return _out(repo, "cat-file", "blob", said.split()[2]) if said and said.split()[1] == "blob" else ""


def files_of(repo: Path, commit: str) -> dict[str, str]:
    """The same as ``blob`` for every file of a commit at once."""
    return {path: said for said, _, path in (e.partition("\t") for e in _out(repo, "ls-tree", "-r", "-z", commit).split("\0") if e)}


# Moving the project folder to it --------------------------------------------------------------------------------------------

def git_dir(repo: Path) -> Path:
    return Path(_out(repo, "rev-parse", "--absolute-git-dir").strip())


def busy(repo: Path) -> str:
    folder = git_dir(repo)
    return next((what for name, what in BUSY.items() if (folder / name).exists()), "")


def unsaved(repo: Path) -> list[str]:
    """Every path in his checkout that isn't as the last commit has it, new files too."""
    out, lines = [], iter(_out(repo, "status", "--porcelain", "-z", "--untracked-files=all").split("\0"))
    for line in filter(None, lines):
        out.append(line[3:])
        if "R" in line[:2] or "C" in line[:2]:
            out.append(next(lines, ""))
    return [p for p in out if p]


def in_the_way(repo: Path, before: str, target: str) -> tuple[str, ...]:
    """His unsaved files that going from ``before`` to ``target`` would write over. ★ An ignored file counts too: git would replace it
    and say nothing."""
    changes, mine = files_between(repo, before, target), set(unsaved(repo))
    found = {p for p in changes if p in mine or (changes[p] == "A" and os.path.lexists(repo / p))}
    for p in changes:  # a file of his where a folder has to go, or the other way round
        found |= {str(up) for up in Path(p).parents if str(up) in mine}
        found |= {m for m in mine if changes[p] != "D" and m.startswith(f"{p}/")}
    return tuple(sorted(found))


def check_can_land(repo: Path, before: str, target: str) -> None:
    if what := busy(repo):
        raise Busy(f"{what} is halfway through in {repo}; finish it there first")
    if files := in_the_way(repo, before, target):
        raise InTheWay(files)


def land(repo: Path, before: str, target: str) -> None:
    """Move the checkout from ``before`` to ``target``, which is built on it. ★ Forward only, and git itself refuses if that would write
    over anything that isn't saved."""
    with write_lock():
        if checkout_head(repo) != before:
            raise Moved("the project moved on while this was being checked")
        check_can_land(repo, before, target)
        proc = _git(repo, "merge", "-q", "--ff-only", "--no-autostash", "--no-overwrite-ignore", target, check=False)
        if checkout_head(repo) != target:
            left = put_back(repo, before, target)
            raise InTheWay(left) if left else WorktreeError(f"git couldn't move the project folder: {proc.stderr.strip()[:300]}")


@dataclass(frozen=True)
class _Side:
    here: bytes | None
    was: bytes | None
    new: bytes | None

    @property
    def ours(self) -> bool:
        """What's on the disk is one of the two versions, or part of the new one: a file that was being written."""
        return self.here in (self.was, self.new, None) or (self.new is not None and self.new.startswith(self.here or b""))


def _content(repo: Path, commit: str, path: str) -> bytes | None:
    if blob(repo, commit, path) is None:
        return None
    return worktree._bytes(repo, "cat-file", "blob", f"{commit}:{path}")


def _on_disk(path: Path) -> bytes | None:
    if path.is_symlink():
        return os.readlink(path).encode()
    return path.read_bytes() if path.is_file() else None


def put_back(repo: Path, before: str, target: str) -> tuple[str, ...]:
    """★ After a move that stopped halfway: the files it touched, as they were at ``before``. A file that's neither version is his, so
    it's left alone and named. Call it only when nothing else is moving the checkout."""
    if checkout_head(repo) != before:
        return ()
    his, ours = [], []
    mine = set(unsaved(repo))
    for p in files_between(repo, before, target):
        if p in mine:
            side = _Side(_on_disk(repo / p), _content(repo, before, p), _content(repo, target, p))
            (ours if side.ours else his).append((p, side))
    for p, side in ours:
        if side.was is None:
            _git(repo, "rm", "-q", "--cached", "--ignore-unmatch", "--", p)
            (repo / p).unlink(missing_ok=True)
        else:
            _git(repo, "restore", f"--source={before}", "--staged", "--worktree", "--", p)
    return tuple(p for p, _ in his)


def drop_stale_lock(repo: Path, since: float) -> bool:
    """The lock a killed git left on the checkout's index, if it's from after ``since``. Only at recovery, with the write lock held and the
    process that made it gone."""
    lock = git_dir(repo) / "index.lock"
    try:
        if lock.stat().st_mtime < since:
            return False
        lock.unlink()
        return True
    except FileNotFoundError:
        return False


# What main has been through ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Step:
    """One step of main: a commit made on it, or a merge into it."""

    sha: str
    parents: tuple[str, ...]
    at: int  # seconds
    who: str
    subject: str
    slug: str  # the copy it came from, when Daedalus wrote it down
    files: tuple[str, ...]  # what it changed on main

    @property
    def code(self) -> tuple[str, ...]:
        return tuple(f for f in self.files if not _under_vault(f))


def steps(repo: Path, since: str | None = None, until: str = "HEAD") -> list[Step]:
    """Every step of main, the newest first. ``since``: only those after it."""
    raw = _out(repo, "log", "--first-parent", "--diff-merges=first-parent", "--name-only", "--no-renames", "-z",
               f"--format=%x1e%H%x1f%P%x1f%ct%x1f%an%x1f%s%x1f%(trailers:key={TRAILER},valueonly,separator=%x2C)%x1f",
               f"{since}..{until}" if since else until, "--")
    out = []
    for record in raw.split("\x1e")[1:]:
        sha, parents, at, who, subject, slug, files = record.split("\x1f", 6)
        out.append(Step(sha, tuple(parents.split()), int(at), who, subject, slug.strip(), tuple(f for f in (x.strip("\n") for x in files.split("\0")) if f)))
    return out


__all__ = ["Busy", "Clash", "InTheWay", "Moved", "Step", "added", "again", "as_it_was", "blob", "busy", "check_can_land", "code_of", "files_between",
           "in_the_way", "land", "parent", "put_back", "steps", "undone", "unsaved"]
