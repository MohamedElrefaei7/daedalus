"""Agent worktrees: the only place an agent writes code, each on its own agent/<slug> branch.

Each worktree lives at ~/.cache/daedalus/worktrees/<project>/<slug>-<shortid>/,
not beside the repo, so ~/code stays clean. Its branch is agent/<slug>, and
slugs follow the registry's name rules.

  create(session, slug)       git worktree add -b agent/<slug> <path> HEAD, from your checkout
  list_worktrees(project)     slug, branch, path, commits ahead of HEAD, uncommitted changes
  diff(project, slug)         agent/<slug> against its merge base with HEAD
  commit(session, message)    everything in the worktree, onto agent/<slug>; never a vault/ path
  merge(project, slug)        your action only: git merge --no-ff agent/<slug> into your checkout
  drop(project, slug, force)  remove the worktree and the branch; unmerged or uncommitted work needs force

`git add -A` is safe in a worktree, unlike your checkout: only the edit tools
write there (sandboxed runs can't), and vault/ and .git are unwritable. commit
still checks after staging that no staged path is under vault/, and aborts if
one is. Records of what this module created live in
~/.local/state/daedalus/worktrees.json; list reports any worktree git knows
about that isn't recorded. Every change to your checkout's repo (create, merge,
drop) holds the vault write lock, since apply commits into the same repo.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from daedalus import places

from . import gitrefs, queue, samenote
from .registry import PROJECT_NAME, Registry
from .session import Session
from .vaultio import write_lock

WORKTREE_ROOT = places.at(".cache/daedalus/worktrees")
BRANCH_PREFIX = "agent/"
TRAILER = "Daedalus-Worktree"
VAULT = "vault"
MADE_AGAIN = re.compile(r"(?:^|/)(?:\.venv|venv|node_modules|__pycache__|\.(?:pytest|ruff|mypy)_cache|\.DS_Store|dist|build|[^/]*\.egg-info)(?:/|$)|\.pyc$")
GIT_TIMEOUT_S = 60.0
log = logging.getLogger("daedalus.worktree")


class WorktreeError(Exception):
    """A worktree operation was refused or failed; the message says why."""


class _NotKnown(Exception):
    """git couldn't say."""


class NothingToCommit(WorktreeError):
    """The worktree is as its last commit left it."""


class MergeConflict(WorktreeError):
    def __init__(self, slug: str, files: list[str]) -> None:
        self.slug, self.files = slug, files
        super().__init__(f"merging {BRANCH_PREFIX}{slug} conflicts in {', '.join(files) or 'unknown files'}; the merge "
                         "was aborted and your checkout is exactly as it was")


@dataclass(frozen=True)
class Record:
    project: str
    slug: str
    branch: str
    path: str
    base: str  # the checkout's HEAD when it was created


@dataclass(frozen=True)
class Created:
    record: Record
    warning: str | None  # set when the checkout had uncommitted changes the worktree won't see


@dataclass(frozen=True)
class Info:
    slug: str | None  # None for a worktree git knows but this module didn't create
    branch: str | None
    path: str
    ahead: int | None  # commits on the branch not in the checkout's HEAD
    dirty: bool | None  # uncommitted changes in the worktree
    state: str  # "ok", "missing" (recorded but gone), or "unrecorded" (git knows it, this module doesn't)


# git ----------------------------------------------------------------------------------------

def _git(repo: Path | str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
                          env=env)
    if check and proc.returncode != 0:
        detail = "\n".join(s for s in (proc.stderr.strip(), proc.stdout.strip()) if s)
        raise WorktreeError(f"git {args[0]} failed (exit {proc.returncode}): {detail}")
    return proc


def _out(repo: Path | str, *args: str) -> str:
    return _git(repo, *args).stdout


def _feed(repo: Path | str, given: str, *args: str) -> str:
    """As ``_out``, with something to read."""
    proc = subprocess.run(["git", "-C", str(repo), *args], input=given, capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if proc.returncode != 0:
        raise WorktreeError(f"git {args[0]} failed (exit {proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout


def _bytes(repo: Path | str, *args: str) -> bytes:
    """As ``_out``, for content that may not be text."""
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=GIT_TIMEOUT_S, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if proc.returncode != 0:
        raise WorktreeError(f"git {args[0]} failed (exit {proc.returncode}): {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout


def _branch_exists(repo: Path, branch: str) -> bool:
    try:
        return gitrefs.branch(repo, branch) is not None
    except gitrefs.NotPlain:
        pass
    return _git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).returncode == 0


def _commit_at(repo: Path, start: str) -> str:
    """The commit ``start`` names (HEAD, a branch or a commit), or "" if there's none."""
    try:
        sha = gitrefs.head(repo) if start == "HEAD" else gitrefs.branch(repo, start) if start.startswith(BRANCH_PREFIX) else None
        if sha:
            return sha
    except gitrefs.NotPlain:
        pass
    return _git(repo, "rev-parse", "--verify", "-q", f"{start}^{{commit}}", check=False).stdout.strip()


def _dirty(repo: Path | str) -> list[str]:
    return [line for line in _out(repo, "status", "--porcelain", "--untracked-files=all").splitlines() if line]


def _gone(path: Path | str) -> bool:
    """★ Whether there's nothing there. A folder that can't be looked at isn't gone: ``is_dir`` would say it is."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        pass
    return False


def _dirty_in(copy: str) -> list[str]:
    """What isn't committed in one of the agents' copies. One that somebody else removes meanwhile holds nothing (commit 24b); any
    other failure is still one."""
    if _gone(copy):
        return []
    try:
        return _dirty(copy)
    except WorktreeError:
        if _gone(copy):
            return []
        raise


def _edited(repo: Path) -> list[tuple[str, list[str]]]:
    """What isn't committed in your checkout: ``(path, what a note says now that it didn't)``. ★ A note that says the same, written another
    way, isn't in it (commit 24b, ``samenote``). Only one that's in your last commit, and that nobody staged, can be."""
    out = []
    lines = iter(_out(repo, "status", "--porcelain", "-z", "--untracked-files=all").split("\0"))
    for line in filter(None, lines):
        rel, said = line[3:], []
        if "R" in line[:2] or "C" in line[:2]:
            next(lines, None)  # what it was called before
        if line[:2] == " M" and _under_vault(rel) and rel.endswith(".md"):
            try:
                said = samenote.changes(_out(repo, "show", f"HEAD:{rel}"), repo / rel)
            except UnicodeDecodeError:
                said = [samenote.UNREADABLE]
            if not said:
                continue
        out.append((rel, said))
    return out


def _ahead(repo: Path, branch: str) -> int:
    return int(_out(repo, "rev-list", "--count", f"HEAD..{branch}").strip())


def _under_vault(rel: str) -> bool:
    return rel == VAULT or rel.startswith(VAULT + "/")


# Records ------------------------------------------------------------------------------------

def _records_file() -> Path:
    return queue.STATE_ROOT / "worktrees.json"


@contextmanager
def _records() -> Iterator[dict[str, dict[str, dict]]]:
    """Read-modify-write the records under an flock; written back atomically."""
    path = _records_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text()) if path.exists() else {}
        yield data
        tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, path)


def records(project: str) -> dict[str, Record]:
    path = _records_file()
    data = json.loads(path.read_text()) if path.exists() else {}
    return {slug: Record(**r) for slug, r in sorted(data.get(project, {}).items())}


def get(project: str, slug: str) -> Record:
    rec = records(project).get(slug)
    if rec is None:
        known = ", ".join(records(project)) or "none"
        raise WorktreeError(f"no worktree {slug!r} for {project} (worktrees: {known}); /wt new {slug} makes one")
    return rec


def _repo(registry: Registry, project: str) -> Path:
    if project not in registry.projects:
        raise WorktreeError(f"project {project!r} isn't registered")
    return registry.repos[project]


# create -------------------------------------------------------------------------------------

def check_slug(slug: str) -> str:
    if not isinstance(slug, str) or not PROJECT_NAME.fullmatch(slug):
        raise WorktreeError(f"slug {slug!r} must follow the project name rules: letters, digits, '-' and '_', "
                            "starting with a letter or digit")
    return slug


def create(session: Session, slug: str, start: str = "HEAD", folder: Path | None = None) -> Created:
    """A new worktree of the active project on agent/<slug>, starting from your checkout's HEAD, or, for a plan's
    task (commit 18c), from the plan's branch. ``folder``: where a copy of his own goes (commit 25.0)."""
    check_slug(slug)
    project, repo = session.active, session.active_repo
    branch = BRANCH_PREFIX + slug
    with write_lock():
        if slug in records(project):
            raise WorktreeError(f"{project} already has a worktree {slug!r} ({records(project)[slug].path})")
        if _branch_exists(repo, branch):
            raise WorktreeError(f"branch {branch} already exists in {repo}; pick another slug")
        head = _commit_at(repo, start)
        if not head:
            raise WorktreeError(f"{repo} has no commits yet, so there's nothing to start a worktree from"
                                if start == "HEAD" else f"there's no {start} in {repo} to start from")
        root = Path(os.path.realpath(WORKTREE_ROOT)) / project
        path = root / f"{slug}-{secrets.token_hex(3)}" if folder is None else Path(os.path.realpath(folder.parent)) / folder.name
        if os.path.lexists(path):
            raise WorktreeError(f"{path} already exists")
        warning = None
        if start == "HEAD" and _dirty(repo):
            warning = (f"{repo} has uncommitted changes. The worktree starts from HEAD ({head[:7]}) and won't see "
                       "them.")
        path.parent.mkdir(parents=True, exist_ok=True)
        _git(repo, "worktree", "add", "-q", "-b", branch, str(path), head)
        rec = Record(project, slug, branch, str(path), head)
        try:
            with _records() as data:
                data.setdefault(project, {})[slug] = asdict(rec)
        except BaseException:
            _git(repo, "worktree", "remove", "--force", str(path), check=False)
            _git(repo, "branch", "-D", branch, check=False)
            raise
    return Created(rec, warning)


# list ---------------------------------------------------------------------------------------

def _git_worktrees(repo: Path) -> list[dict[str, str]]:
    """`git worktree list --porcelain`, parsed: one dict per worktree (worktree, HEAD, branch, ...)."""
    out, cur = [], {}
    for line in _out(repo, "worktree", "list", "--porcelain").splitlines():
        if not line:
            if cur:
                out.append(cur)
            cur = {}
            continue
        key, _, value = line.partition(" ")
        cur[key] = value
    if cur:
        out.append(cur)
    return out


def list_worktrees(registry: Registry, project: str) -> list[Info]:
    repo = _repo(registry, project)
    recs = records(project)
    main = os.path.realpath(repo)
    known = {os.path.realpath(w["worktree"]): w for w in _git_worktrees(repo)}
    rows: list[Info] = []
    for slug, rec in recs.items():
        dirty = _dirty_in(rec.path)
        if os.path.realpath(rec.path) not in known or _gone(rec.path):
            rows.append(Info(slug, rec.branch, rec.path, None, None, "missing"))
            continue
        ahead = _ahead(repo, rec.branch) if _branch_exists(repo, rec.branch) else None
        rows.append(Info(slug, rec.branch, rec.path, ahead, bool(dirty), "ok"))
    recorded = {os.path.realpath(r.path) for r in recs.values()}
    for path, w in sorted(known.items()):
        if path == main or path in recorded:
            continue
        branch = w.get("branch", "").removeprefix("refs/heads/") or None
        rows.append(Info(None, branch, path, None, None, "unrecorded"))
    return rows


# diff, commit -------------------------------------------------------------------------------

def diff(registry: Registry, project: str, slug: str) -> str:
    """The unified diff of agent/<slug> against its merge base with your checkout's HEAD."""
    rec = get(project, slug)
    return _out(_repo(registry, project), "diff", "--no-color", "--no-ext-diff", f"HEAD...{rec.branch}")


def active_record(session: Session) -> Record:
    if session.worktree is None:
        raise WorktreeError("no worktree is active; /code <slug> enters one")
    for rec in records(session.active).values():
        if os.path.realpath(rec.path) == str(session.worktree):
            return rec
    raise WorktreeError(f"{session.worktree} isn't a worktree this module created for {session.active}")


def uncommitted(session: Session) -> list[str]:
    return _dirty(active_record(session).path)


def changes(project: str, slug: str) -> list[str]:
    """The worktree's uncommitted changes, as `git status --porcelain` lines; empty if clean or missing."""
    rec = get(project, slug)
    return _dirty_in(rec.path)


def commit(session: Session, message: str) -> str:
    """Commit everything in the active worktree onto agent/<slug>; returns the commit's sha."""
    rec = active_record(session)
    wt = rec.path
    message = (message or "").strip()
    if not message:
        raise WorktreeError("a commit needs a message")
    _git(wt, "add", "-A")
    staged = [p for p in _out(wt, "diff", "--cached", "--name-only", "-z", "--no-renames").split("\0") if p]
    bad = [p for p in staged if _under_vault(p)]
    if bad:
        _git(wt, "reset", "-q")  # unstage everything; the working tree is left as it was
        raise WorktreeError(f"refusing to commit: {', '.join(bad)} under {VAULT}/ were staged. The worktree's "
                            f"{VAULT}/ is off limits (rule 4); nothing was committed")
    if not staged:
        raise NothingToCommit(f"nothing to commit in {rec.branch}")
    _git(wt, "commit", "-q", "-m", message, "-m", f"{TRAILER}: {rec.slug}")
    return checkout_head(wt)


# A plan's tasks join its branch (commit 18c) ----------------------------------------------------
# ★ Nothing here ever touches your checkout or main: only merge(), below, does, and only you call it.

JOIN_PREFIX = "join-"


@dataclass(frozen=True)
class Trial:
    path: Path
    sha: str
    same_tree: bool  # the merged files are exactly the task's own: nothing else joined since it started


def head_of(repo: Path, branch: str) -> str:
    try:
        if (sha := gitrefs.branch(repo, branch)) is not None:
            return sha
    except gitrefs.NotPlain:
        pass
    return _out(repo, "rev-parse", "--verify", f"refs/heads/{branch}").strip()


def checkout_head(repo: Path | str) -> str:
    """The commit your checkout, or a worktree, is at."""
    try:
        if (sha := gitrefs.head(repo)) is not None:
            return sha
    except gitrefs.NotPlain:
        pass
    return _out(repo, "rev-parse", "--verify", "HEAD").strip()


def contains(repo: Path, branch_head: str, sha: str) -> bool:
    if gitrefs.SHA.fullmatch(branch_head) and gitrefs.SHA.fullmatch(sha):
        try:
            return branch_head == sha or _is_ancestor(repo, branch_head, sha)
        except _NotKnown:
            return False
    return _git(repo, "merge-base", "--is-ancestor", sha, branch_head, check=False).returncode == 0


@lru_cache(maxsize=1024)
def _is_ancestor(repo: Path, branch_head: str, sha: str) -> bool:
    """Of two commits, so the answer never changes. An error isn't an answer, and is never kept."""
    proc = _git(repo, "merge-base", "--is-ancestor", sha, branch_head, check=False)
    if proc.returncode not in (0, 1):
        raise _NotKnown
    return proc.returncode == 0


@lru_cache(maxsize=256)
def conflicts(repo: Path, main: str, mine: str) -> tuple[str, ...]:
    """★ The files that would conflict if the commit ``mine`` were merged into ``main`` (commit 22a). git works it out from the two
    commits alone: no copy is made, no branch moves and no model is asked, so it's looked at again whenever either one moves."""
    proc = _git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", main, mine, check=False)
    if proc.returncode not in (0, 1):
        raise WorktreeError(f"git couldn't try the merge: {proc.stderr.strip()[:300] or f'exit {proc.returncode}'}")
    return tuple(dict.fromkeys(p for p in proc.stdout.split("\0")[1:] if p)) if proc.returncode else ()


@contextmanager
def trial_merge(repo: Path, project: str, head: str, task: str, slug: str, prefix: str = JOIN_PREFIX) -> Iterator[Trial]:
    """``task`` merged onto ``head`` in a temporary copy, gone afterwards. No branch moves. A conflict raises
    MergeConflict."""
    root = Path(os.path.realpath(WORKTREE_ROOT)) / project
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"{prefix}{secrets.token_hex(4)}"
    try:
        with write_lock():
            _git(repo, "worktree", "add", "-q", "--detach", str(tmp), head)
            proc = _git(tmp, "merge", "--no-ff", "--no-edit", "-m", f"join: {BRANCH_PREFIX}{slug}", "-m",
                        f"{TRAILER}: {slug}", task, check=False)
        if proc.returncode != 0:
            files = [p for p in _out(tmp, "diff", "--name-only", "--diff-filter=U").splitlines() if p]
            if files:
                raise MergeConflict(slug, files)
            raise WorktreeError(f"merging {BRANCH_PREFIX}{slug} failed: {proc.stderr.strip() or proc.stdout.strip()}")
        sha = checkout_head(tmp)
        joined, own = _out(repo, "rev-parse", f"{sha}^{{tree}}", f"{task}^{{tree}}").split()
        yield Trial(tmp, sha, joined == own)
    finally:
        _remove_temporary(repo, tmp)


@contextmanager
def at_commit(repo: Path, project: str, sha: str, prefix: str) -> Iterator[Path]:
    """A temporary copy with exactly ``sha`` in it, gone afterwards. No branch moves."""
    root = Path(os.path.realpath(WORKTREE_ROOT)) / project
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"{prefix}{secrets.token_hex(4)}"
    try:
        with write_lock():
            _git(repo, "worktree", "add", "-q", "--detach", str(tmp), sha)
        yield tmp
    finally:
        _remove_temporary(repo, tmp)


def _remove_temporary(repo: Path, tmp: Path) -> None:
    with write_lock():
        gone = _git(repo, "worktree", "remove", "--force", str(tmp), check=False).returncode == 0
        shutil.rmtree(tmp, ignore_errors=True)
        if not gone:  # git still lists it
            _git(repo, "worktree", "prune", check=False)
        if not _gone(tmp):
            log.error("the temporary copy %s couldn't be removed; the next start tries again", tmp)


def sweep_temporary(repo: Path, project: str, prefixes: tuple[str, ...]) -> None:
    """Remove temporary copies a killed run left. Only while holding the project's run (one at a time)."""
    root = Path(os.path.realpath(WORKTREE_ROOT)) / project
    for path in sorted(root.iterdir()) if root.is_dir() else ():
        if path.name.startswith(prefixes) and path.is_dir():
            _remove_temporary(repo, path)


def advance(plan_wt: Path | str, before: str, sha: str) -> bool:
    """Move the branch checked out in ``plan_wt`` from ``before`` to ``sha``, its files with it. False, and nothing
    moves, if it isn't at ``before`` any more."""
    with write_lock():
        if checkout_head(plan_wt) != before:
            return False
        _git(plan_wt, "merge", "-q", "--ff-only", sha)
        return True


def catch_up(task_wt: Path | str, slug: str, head: str) -> None:
    """Merge the plan branch's ``head`` into a task's branch, so its agent works on what the others did."""
    with write_lock():
        proc = _git(task_wt, "merge", "--no-edit", "-m", f"catch up: {BRANCH_PREFIX}{slug} with its plan", head,
                    check=False)
        if proc.returncode != 0:
            files = [p for p in _out(task_wt, "diff", "--name-only", "--diff-filter=U").splitlines() if p]
            _git(task_wt, "merge", "--abort", check=False)
            raise MergeConflict(slug, files)


def create_conflicted(session: Session, slug: str, head: str, main: str) -> tuple[Record, tuple[str, ...]]:
    """★ A new worktree on ``head`` with ``main`` merged in, and the files that conflict committed as git left them, markers and
    all, so an agent can settle them (commit 22c). Neither ``head``'s branch nor main moves."""
    with write_lock():
        rec = create(session, slug, start=head).record
        try:
            proc = _git(rec.path, "merge", "--no-ff", "--no-commit", main, check=False)
            files = tuple(dict.fromkeys(ln.split("\t", 1)[1] for ln in _out(rec.path, "ls-files", "-u", "-z").split("\0") if ln))
            if not files:
                raise WorktreeError(f"merging main into {rec.branch} didn't conflict: {proc.stderr.strip()[:300]}")
            if any(_under_vault(f) for f in files):
                raise WorktreeError(f"{', '.join(files)} conflict, and agents never write {VAULT}/ in a worktree")
            _git(rec.path, "add", "-A")
            _git(rec.path, "commit", "-q", "--no-verify", "-m", f"to settle: {rec.branch}", "-m", f"{TRAILER}: {slug}")
        except BaseException:
            drop(session.registry, session.active, slug, force=True)
            raise
    return rec, files


def join_sides(repo: Path, settled: str, mine: str, main: str, slug: str) -> str:
    """★ One merge commit of ``mine`` and ``main`` with ``settled``'s files. No branch moves."""
    return _out(repo, "commit-tree", f"{settled}^{{tree}}", "-p", mine, "-p", main, "-m", f"up to date: {BRANCH_PREFIX}{slug} with main",
                "-m", f"{TRAILER}: {slug}").strip()


# merge, drop --------------------------------------------------------------------------------

def code_commits(repo: Path, old: str, new: str) -> int:
    """How many commits ``new`` has that ``old`` doesn't and that change code. ★ One that only touches vault/ isn't code."""
    return int(_out(repo, "rev-list", "--count", "--full-history", f"{old}..{new}", "--", ".",
                    f":(exclude,icase){VAULT}").strip())


def merge_base(repo: Path, a: str, b: str) -> str:
    return _out(repo, "merge-base", a, b).strip()


def code_changed_at(repo: Path) -> int | None:
    """When main's code last changed, in seconds. ★ Only code, as in ``code_commits``: each step of main itself, so a merge counts
    from when it was merged and not from when its work was written."""
    return _code_changed_at(str(repo), checkout_head(repo))


@lru_cache(maxsize=64)
def _code_changed_at(repo: str, head: str) -> int | None:
    out = _out(repo, "log", "-1", "--first-parent", "--format=%ct", head, "--", ".", f":(exclude,icase){VAULT}").strip()
    return int(out) if out else None


def unmerged(repo: Path, rec: Record) -> tuple[int, int]:
    """What a copy holds that your checkout's HEAD doesn't: ``(commits, uncommitted files)``."""
    return (_ahead(repo, rec.branch) if _branch_exists(repo, rec.branch) else 0,
            len(_dirty_in(rec.path)))


def check_merge(registry: Registry, project: str, slug: str) -> tuple[Path, Record]:
    """What has to hold before agent/<slug> can merge: a clean checkout, something to merge, and none of it in vault/."""
    rec = get(project, slug)
    repo = _repo(registry, project)
    if dirty := _edited(repo):
        said = " ".join(f"{rel} was edited: {'; '.join(what)}." for rel, what in dirty if what)
        raise WorktreeError(f"{repo} has uncommitted changes ({len(dirty)} paths, e.g. {dirty[0][0]}); commit "
                            f"or stash them first, so a merge can't mix with them.{f' {said} Your edit is still there.' if said else ''}")
    if _ahead(repo, rec.branch) == 0:
        raise WorktreeError(f"{rec.branch} has no commits that aren't already in HEAD")
    touched = [p for p in _out(repo, "diff", "--name-only", "-z", "--no-renames", f"HEAD...{rec.branch}").split("\0") if p]
    if any(_under_vault(p) for p in touched):
        raise WorktreeError(f"{rec.branch} changes {VAULT}/ paths, which agents never write; not merged")
    return repo, rec


def merge(registry: Registry, project: str, slug: str, since: str | None = None, head: str | None = None) -> str:
    """Your action: merge agent/<slug> into your checkout with --no-ff; returns the merge commit's sha.

    Refused as ``check_merge`` says. A conflict aborts the merge, leaving the checkout exactly as it was, and names the
    conflicting files. ★ ``since`` and ``head``: the commits of main and of the branch that were tested together. If
    either has moved on, nothing merges (a commit that only touches vault/ doesn't count as main moving).
    """
    with write_lock():
        repo, rec = check_merge(registry, project, slug)
        if (since is not None and code_commits(repo, since, "HEAD")) or (head is not None and head_of(repo, rec.branch) != head):
            raise WorktreeError("main changed while this was being tested, so nothing was merged. Merge it again to test it "
                                "with main as it is now")
        before, was = checkout_head(repo), _dirty(repo)
        proc = _git(repo, "merge", "--no-ff", "--no-edit", "-m", f"merge: {rec.branch}", "-m", f"{TRAILER}: {slug}",
                    rec.branch, check=False)
        if proc.returncode != 0:
            files = [p for p in _out(repo, "diff", "--name-only", "--diff-filter=U").splitlines() if p]
            _git(repo, "merge", "--abort", check=False)
            if checkout_head(repo) != before or _dirty(repo) != was:
                raise WorktreeError(f"merging {rec.branch} failed and the abort didn't restore {repo}; check "
                                    f"`git status` there.\n{proc.stderr.strip()}")
            if files:
                raise MergeConflict(slug, files)
            raise WorktreeError(f"merging {rec.branch} failed; your checkout is as it was.\n{proc.stderr.strip()}")
        return checkout_head(repo)


def take_up(session: Session, rec: Record) -> Record:
    """A copy whose folder was put away (``drop`` with ``keep``), in its folder again."""
    with write_lock():
        if rec.slug in records(rec.project) or not _branch_exists(session.active_repo, rec.branch) or os.path.lexists(rec.path):
            raise WorktreeError(f"{rec.slug} can't be put back in {rec.path}")
        Path(rec.path).parent.mkdir(parents=True, exist_ok=True)
        _git(session.active_repo, "worktree", "add", "-q", rec.path, rec.branch)
        with _records() as data:
            data.setdefault(rec.project, {})[rec.slug] = asdict(rec)
    return rec


def only_there(copy: str) -> list[str]:
    """What git ignores in a copy, so nothing of it is ever saved, without what a program makes again by itself."""
    lines = _out(copy, "status", "--porcelain", "--ignored", "-z").split("\0")
    return [f for ln in lines if ln.startswith("!! ") and not MADE_AGAIN.search(f := ln[3:])]


def drop(registry: Registry, project: str, slug: str, force: bool = False, keep: bool = False) -> Record | None:
    """Remove the worktree and delete agent/<slug>. Unmerged commits or uncommitted changes need ``force``. ★ None: it was gone already,
    and whoever removed it has said so (commit 24b). Anything else that goes wrong is raised, and its record stays. ``keep``: only the folder
    goes, with everything in it saved on the branch already (commit 25e)."""
    repo = _repo(registry, project)
    with write_lock():
        if (rec := records(project).get(slug)) is None:
            return None
        exists = not _gone(rec.path)
        if not force:
            if _branch_exists(repo, rec.branch) and _ahead(repo, rec.branch):
                n = _ahead(repo, rec.branch)
                raise WorktreeError(f"{rec.branch} has {n} commit(s) not merged into HEAD; /wt merge {slug} first, "
                                    f"or /wt drop {slug} --force to throw them away")
            if exists and _dirty_in(rec.path):
                raise WorktreeError(f"the {slug} worktree has uncommitted changes; commit them (/code {slug}, then "
                                    f"/code off) or /wt drop {slug} --force to throw them away")
        if exists:
            proc = _git(repo, "worktree", "remove", *(["--force"] if force else []), rec.path, check=False)
            if not _gone(rec.path):  # ★ it's still there, so it isn't done, whatever git's exit says
                raise WorktreeError(f"{rec.path} couldn't be removed: {proc.stderr.strip() or 'it is still there'}")
            exists = proc.returncode == 0
        if not exists:
            _git(repo, "worktree", "prune")
        if not keep and _branch_exists(repo, rec.branch):
            _git(repo, "branch", "-D", rec.branch)
        with _records() as data:
            data.get(project, {}).pop(slug, None)
            if not data.get(project):
                data.pop(project, None)
    return rec
