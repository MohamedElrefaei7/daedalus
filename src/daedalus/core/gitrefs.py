"""Which commit a branch or a checkout is at, read from git's own files instead of starting git.

`git rev-parse` was a quarter of all the programs a plan run started, each to read one line. git keeps that line in
`<repo>/.git/HEAD` and `refs/heads/<branch>`, or in `packed-refs`, and replaces each file whole, so a reader sees the old
commit or the new one and never half of one. A linked worktree's `.git` is a file that names its own folder, whose
`commondir` names the one the branches are in.

★ Anything that isn't exactly that is git's to answer: a folder inside a repo, GIT_DIR, reftables, a ref to a ref, an odd
name, a file that can't be read. `NotPlain` says so, and the caller asks git, as it always did. This only reads.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*(?:[./][A-Za-z0-9_-]+)*")
MOVES_GIT = ("GIT_DIR", "GIT_COMMON_DIR", "GIT_NAMESPACE")


class NotPlain(Exception):
    """git itself has to be asked."""


def _dirs(repo: Path | str) -> tuple[str, str]:
    """(the folder with this checkout's HEAD, the folder with the branches)."""
    if any(k in os.environ for k in MOVES_GIT):
        raise NotPlain
    top = os.path.join(repo, ".git")
    try:
        with open(top, encoding="utf-8") as f:
            said = f.read()
        if not said.startswith("gitdir: "):
            raise NotPlain
        own = os.path.join(repo, said[8:].rstrip("\n"))
        with open(os.path.join(own, "commondir"), encoding="utf-8") as f:
            common = os.path.join(own, f.read().rstrip("\n"))
    except IsADirectoryError:
        own = common = top
    except (OSError, UnicodeDecodeError):
        raise NotPlain from None
    if not os.path.isdir(os.path.join(common, "refs")) or os.path.lexists(os.path.join(common, "reftable")):
        raise NotPlain
    return own, common


@lru_cache(maxsize=64)
def _packed(path: str, _stamp: tuple[int, int, int]) -> dict[str, str]:
    with open(path, encoding="utf-8") as f:
        rows = [ln.split(" ", 1) for ln in f.read().splitlines() if ln and ln[0] not in "#^"]
    return {row[1]: row[0] for row in rows if len(row) == 2}


def _ref(common: str, ref: str) -> str | None:
    """The commit ``ref`` is at, or None if there's no such ref."""
    try:
        with open(os.path.join(common, ref), encoding="utf-8") as f:
            sha = f.read().strip()
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):  # after the loose file, never before: git packs first, then removes it
        path = os.path.join(common, "packed-refs")
        try:
            st = os.stat(path)
            sha = _packed(path, (st.st_mtime_ns, st.st_size, st.st_ino)).get(ref)
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError):
            raise NotPlain from None
        if sha is None:
            return None
    except (OSError, UnicodeDecodeError):
        raise NotPlain from None
    if not SHA.fullmatch(sha):
        raise NotPlain
    return sha


def branch(repo: Path | str, name: str) -> str | None:
    """The commit the branch ``name`` is at, or None if there's no such branch."""
    if not BRANCH.fullmatch(name) or name.endswith(".lock") or ".lock/" in name:
        raise NotPlain
    return _ref(_dirs(repo)[1], f"refs/heads/{name}")


def head(repo: Path | str) -> str | None:
    """The commit the checkout at ``repo`` is at, or None if it has none yet."""
    own, common = _dirs(repo)
    try:
        with open(os.path.join(own, "HEAD"), encoding="utf-8") as f:
            said = f.read().strip()
    except (OSError, UnicodeDecodeError):
        raise NotPlain from None
    if SHA.fullmatch(said):
        return said
    if not said.startswith("ref: refs/heads/"):
        raise NotPlain
    name = said[len("ref: refs/heads/"):]
    if not BRANCH.fullmatch(name):
        raise NotPlain
    return _ref(common, f"refs/heads/{name}")
