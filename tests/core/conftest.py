"""Fixtures for daedalus.core.

Vault fixtures are copies of the real templates/project-vault/ and
templates/shared-vault/, plus notes, so fixtures can never drift from the
templates. `world` uses bare .git/ folders (fast; nothing commits); `gworld`
makes real git repos with a test user, for tests that write and commit.
"""

from __future__ import annotations

import atexit
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import yaml
from _pytest.tmpdir import tmppath_result_key

from daedalus.core import activity, index, lifecycle, queue
from daedalus.core.lifecycle import obsidian_types_json
from daedalus.core.registry import Registry, load_registry
from daedalus.core.schema import SCHEMA
from daedalus.core.session import Session
from daedalus.app import ready
from daedalus.terminal import claude

# ★ No test process ever starts with the real state folder: a module-wide fixture runs before `state_root` does, and
# the search benchmark's wrote its warm-up searches into Mohamed's own activity feed until commit 18.
REAL_STATE = queue.STATE_ROOT
queue.STATE_ROOT = Path(tempfile.mkdtemp(prefix="daedalus-tests-"))
atexit.register(shutil.rmtree, queue.STATE_ROOT, ignore_errors=True)

# The daily cap follows the machine's own midnight (commit 22.0), so the tests' machine is in UTC wherever they run.
os.environ["TZ"] = "UTC"
time.tzset()

REPO = Path(__file__).resolve().parents[2]
TEMPLATES = REPO / "templates"

DROP = object()  # pass as a frontmatter override to remove that key

DEFAULTS: dict[str, Any] = {
    "status": "accepted",
    "created": "2026-11-25",
    "related": [],
    "shared_refs": [],
    "project_refs": [],
    "source": "human",
    "code": [],
    "done_when": "the thing works",
    "max_iterations": 5,
    "budget_usd": 0.5,
    "checkin_every": 2,
    "protected": [],
    "options": [],
    "answered": False,
    "name": "An agent",
    "specialty": "one thing",
    "owns": ["src/**"],
    "can_run": [],
    "spec": "",
    "decisions": [],
    "tasks": [],
    "applies_to": [],
}

# Every helper a test module may import with `from conftest import ...`. pytest binds the name conftest to
# whichever folder's conftest it imported last, and under xdist that order changes from run to run, so every
# conftest re-exports exactly this list (`export_helpers`), never a hand-kept subset.
HELPERS = ("DROP", "TEMPLATES", "REPO", "frontmatter", "note_text", "draft_text", "write_note", "write_raw", "spawn",
           "git", "git_init", "git_commit_all", "make_project", "make_shared", "write_registry", "tree_hash",
           "vault_digest", "head", "build_world", "open_world", "World", "clone_tree", "own", "golden", "staged", "give",
           "approve_first")


def approve_first(session, change_id: str, **kw):
    """Approve a plan the way Mohamed does: a pick for each of its choices, here the first of each."""
    from daedalus.core import plans, queue

    rec = queue.get(change_id)
    return plans.approve_plan(session, change_id, **{"daily_cap": 1.0, "picks": [1] * len(plans.choices_of(session, plans.view(rec.content, rec.rel_path))), **kw})


def export_helpers(namespace: dict) -> None:
    """Put every name in HELPERS into another conftest's globals."""
    for name in HELPERS:
        namespace[name] = globals()[name]


@pytest.fixture(scope="session", autouse=True)
def _index_cache(tmp_path_factory: pytest.TempPathFactory):
    """Point the search-index cache at a temp dir, so tests never write ~/.cache."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(index, "CACHE_ROOT", tmp_path_factory.mktemp("cache"))
        yield


@pytest.fixture(scope="session", autouse=True)
def _hermetic_git(tmp_path_factory: pytest.TempPathFactory):
    """Ignore the user's global and system git config (hooks paths, signing, ...).

    Every repo and worktree is made from an empty template folder, so none gets git's
    sample hooks and `description`: about 16 files per repo that no test needs, and
    tens of thousands across a run to create, copy and delete.
    Child processes inherit this through os.environ.

    ``GIT_SPEED`` changes no result: no flush to disk for a repo that's deleted a second later, no `git maintenance` started
    after every commit, and a cloned file isn't read again only because its inode is new (its time and size still count).
    """
    template = tmp_path_factory.mktemp("git-template")
    base = tmp_path_factory.getbasetemp()
    config = template.parent / "gitconfig"
    config.write_text(GIT_SPEED)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_RUN, "root", base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base)
        mp.setenv("GIT_CONFIG_GLOBAL", str(config))
        mp.setenv("GIT_CONFIG_NOSYSTEM", "1")
        mp.setenv("GIT_TEMPLATE_DIR", str(template))
        mp.setattr(subprocess.Popen, "__init__", _spawned_git(subprocess.Popen.__init__))
        yield


GIT_SPEED = """\
[core]
\tfsync = none
\tcheckStat = minimal
\ttrustctime = false
[gc]
\tauto = 0
[maintenance]
\tauto = false
"""


class _RUN:
    root = Path()  # this run's temp folder, the same one for every worker


_GIT: dict[str, str | None] = {}


def _spawned_git(init):
    """Start ``git`` with posix_spawn instead of fork: the suite's biggest cost (commit 17.0 follow-up).

    A run starts about 8,500 git processes. Forking a test worker (hundreds of MB mapped) costs ~8 ms of
    kernel time each; posix_spawn costs ~1 ms. Python 3.13 uses posix_spawn only for a program given by
    path, with ``close_fds=False`` and no ``cwd``. So for git alone this resolves the path, turns
    ``cwd=X`` into ``git -C X`` (git documents them as the same), and drops ``close_fds``: Python opens
    every descriptor non-inheritable (PEP 446), so nothing extra reaches the child. Anything else, and
    any git call this can't rewrite exactly, starts as before.
    """

    def wrapped(self, args, *rest, **kw):
        if (not rest and isinstance(args, list) and args and args[0] == "git" and not kw.get("shell")
                and kw.get("executable") is None and kw.get("preexec_fn") is None
                and not kw.get("start_new_session") and not kw.get("pass_fds")):
            path_env = (kw.get("env") or os.environ).get("PATH", "")
            if path_env not in _GIT:
                _GIT[path_env] = shutil.which("git", path=path_env)
            exe, cwd = _GIT[path_env], kw.get("cwd")
            if exe and (cwd is None or os.path.isdir(cwd)):
                args = [exe, *(["-C", os.fspath(cwd)] if cwd is not None else []), *args[1:]]
                kw = {**kw, "cwd": None, "close_fds": False}
        return init(self, args, *rest, **kw)

    return wrapped


def _new_state(root: Path) -> None:
    """The queue and the ledger as a first start makes them, instead of making them again for every test."""
    from daedalus.terminal import ledger

    root.mkdir()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(queue, "STATE_ROOT", root)
        for connect in (queue.connect, ledger.connect):
            connect().close()


def unknown_events() -> list[str]:
    with activity._reading() as con:
        return [] if con is None else [r[0] for r in con.execute(
            "SELECT kind || ': ' || label FROM events WHERE agent = ? AND phase = 'start'", (activity.UNKNOWN,))]


SWEEP = """
import os, shutil, sys, time
trash, run = sys.argv[1], int(sys.argv[2])
while True:
    left = os.listdir(trash)
    for name in left:
        shutil.rmtree(os.path.join(trash, name), ignore_errors=True)
    if not left:
        try:
            os.kill(run, 0)
        except ProcessLookupError:
            os.rmdir(trash)
            break
        time.sleep(0.05)
"""


def throw_away(path: Path) -> None:
    """Delete a passed test's folder, in the run's one sweeper process instead of here. ★ APFS deletes about 300 files a world,
    one at a time: 20 ms for one worker, and 75 ms each when eight do it at once, with every clone waiting for them. The sweeper
    starts with the first folder, works beside the tests, and ends once the run has and nothing is left."""
    trash = _RUN.root.with_name(f"{_RUN.root.name}-done")
    if not trash.is_dir():
        with open(_RUN.root / "sweeper.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not trash.is_dir():
                trash.mkdir()
                run = os.getppid() if os.environ.get("PYTEST_XDIST_WORKER") else os.getpid()
                subprocess.Popen([sys.executable, "-I", "-c", SWEEP, str(trash), str(run)], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with contextlib.suppress(FileNotFoundError):
        os.rename(path, trash / secrets.token_hex(8))


@pytest.fixture
def tmp_path(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """pytest's own, but a passed test's folder goes to the sweeper. A failed test's stays, as pytest would keep it."""
    path = tmp_path_factory.mktemp(re.sub(r"\W", "_", request.node.name)[:30])
    yield path
    if request.node.stash.get(tmppath_result_key, {}).get("call", True):
        throw_away(path)


@pytest.fixture(autouse=True)
def state_root(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, _hermetic_git) -> Iterator[Path]:
    """A fresh queue (and write lock) per test, so tests never touch ~/.local/state. ★ A test of how the queue or the ledger is
    made, by a first start or from an older version, is marked ``new_state`` and gets an empty folder."""
    root = tmp_path_factory.mktemp("state") / "s"
    if request.node.get_closest_marker("new_state"):
        root.mkdir()
    else:
        clone_tree(golden("state", _new_state), root)
    monkeypatch.setattr(queue, "STATE_ROOT", root)
    monkeypatch.setattr(claude, "PROGRAM", str(root / "no-claude-in-tests"))  # ★ commit 23e: no test may start the real one
    monkeypatch.setattr(ready, "_claude", None)
    monkeypatch.setattr(ready, "ask_claude", lambda: "")  # Claude is there and signed in, but for the tests about when it isn't
    # SQLite sets up and tears down its shared files with the first and the last connection to a database, and the code opens
    # one for every look. As in the app, where the server, the REPL and Claude's server share it, somebody has it open.
    held = [sqlite3.connect(p, check_same_thread=False) for p in root.glob("*.sqlite")]
    for con in held:
        con.execute("SELECT 1 FROM sqlite_master").fetchone()
    yield root
    for con in held:
        con.close()
    # ★ Commit 17a: through a front end, somebody is always acting. Core tests call the core directly, so no one is.
    lost = unknown_events() if request.node.path.parent.name in ("web", "mcp") else []
    activity.close()
    assert not lost, f"actions ran with no agent set: {lost}"
    throw_away(root.parent)


def frontmatter(note_type: str, **overrides: Any) -> dict[str, Any]:
    keys = SCHEMA["base"] + SCHEMA["extra"].get(note_type, [])
    fm = {k: (note_type if k == "type" else DEFAULTS[k]) for k in keys}
    for k, v in overrides.items():
        if v is DROP:
            fm.pop(k, None)
        else:
            fm[k] = v
    return fm


def note_text(note_type: str | None = None, body: str = "", **fm: Any) -> str:
    """A note's full text; with ``note_type`` it gets valid frontmatter for that type."""
    if note_type is None:
        return body
    dumped = yaml.safe_dump(frontmatter(note_type, **fm), sort_keys=False, default_flow_style=None)
    return f"---\n{dumped}---\n\n{body}"


def draft_text(note_type: str, body: str = "", **fm: Any) -> str:
    """A model's draft of a new note: valid frontmatter without ``created``, which the server sets (commit 16f)."""
    return note_text(note_type, body, **{**fm, "created": DROP})


def write_note(vault: Path, rel: str, note_type: str | None = None, body: str = "", **fm: Any) -> Path:
    """Write a note; with ``note_type`` it gets valid frontmatter for that type."""
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(note_text(note_type, body, **fm), encoding="utf-8")
    return path


def spawn(target, args_list: list[tuple], results_timeout: float = 120.0) -> list:
    """Run ``target(*args, results)`` in one spawned process per args tuple; return what they put."""
    import multiprocessing as mp

    ctx = mp.get_context("spawn")
    results = ctx.Queue()
    procs = [ctx.Process(target=target, args=(*args, results)) for args in args_list]
    for proc in procs:
        proc.start()
    out = [results.get(timeout=results_timeout) for _ in procs]
    for proc in procs:
        proc.join(timeout=30)
        assert proc.exitcode == 0, f"worker exited with {proc.exitcode}"
    return out


def write_raw(vault: Path, rel: str, text: str) -> Path:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        path.write_text(text, encoding="utf-8")
        return path
    # ★ Whole or not at all: a server that's watching must never see a note that's still empty.
    fd, tmp = tempfile.mkstemp(prefix=".write-", dir=vault.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, path.stat().st_mode & 0o7777 if path.exists() else 0o644)
    os.replace(tmp, path)
    return path


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def git_init(repo: Path) -> None:
    git(repo, "init", "-q", "-b", "main")
    with open(repo / ".git" / "config", "a") as f:
        f.write("[user]\n\tname = Daedalus Test\n\temail = test@daedalus.invalid\n[commit]\n\tgpgsign = false\n")


def git_commit_all(repo: Path, message: str = "fixture") -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def own(w: Any, slug: str, owns: list[str]) -> None:
    """Mohamed changes which files a role owns, in its note."""
    note = w.alpha / "agents" / f"{slug}.md"
    text, n = re.subn(r"^owns: .*$", f"owns: {json.dumps(owns)}", note.read_text(), flags=re.M)
    assert n == 1
    if text != note.read_text():
        note.write_text(text)
        git(w.alpha_repo, "commit", "-q", "-m", f"{slug} owns {owns}", "--", "vault/agents")


def make_project(root: Path, name: str, real_git: bool = False) -> Path:
    """A repo whose vault/ is a copy of the project template; returns the vault."""
    repo = root / name
    repo.mkdir(parents=True)
    if real_git:
        git_init(repo)
    else:
        (repo / ".git").mkdir()
        (repo / ".git" / "config").write_text("[core]\n")
    vault = repo / "vault"
    lifecycle.copy_template(vault)
    return vault


def make_shared(root: Path, real_git: bool = False) -> Path:
    shared = root / "shared"
    shutil.copytree(TEMPLATES / "shared-vault", shared)
    if real_git:
        git_init(shared)
    else:
        (shared / ".git").mkdir()
    return shared


def write_registry(path: Path, shared: Path | str, projects: dict[str, Path | str]) -> Path:
    lines = [f'shared = "{shared}"', "", "[projects]"]
    lines += [f'{name} = "{p}"' for name, p in projects.items()]
    path.write_text("\n".join(lines) + "\n")
    return path


def tree_hash(root: Path) -> str:
    """Hash every path, file type, and file content under ``root``."""
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(dirnames + filenames):
            p = Path(dirpath, name)
            h.update(str(p.relative_to(root)).encode())
            if p.is_symlink():
                h.update(b"L" + os.readlink(p).encode())
            elif p.is_file():
                h.update(b"F" + p.read_bytes())
    return h.hexdigest()


@dataclass
class World:
    root: Path
    shared: Path
    alpha: Path  # active project's vault
    alpha_repo: Path
    beta: Path  # pulled project's vault
    gamma: Path  # registered but not pulled
    worktree: Path
    registry_path: Path
    registry: Registry
    session: Session
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def vaults(self) -> dict[str, Path]:
        return {"shared": self.shared, "alpha": self.alpha, "beta": self.beta, "gamma": self.gamma}

    @property
    def repos(self) -> dict[str, Path]:
        return {"shared": self.shared, "alpha": self.alpha_repo, "beta": self.beta.parent, "gamma": self.gamma.parent}

    def snapshot(self) -> dict[str, Any]:
        """Every vault's digest, the checkout's and the worktree's, every repo's HEAD, and every queue status."""
        from concurrent.futures import ThreadPoolExecutor

        trees = {**self.vaults, "checkout": self.alpha_repo}
        with ThreadPoolExecutor(len(trees)) as pool:  # each digest mostly waits on its own `git ls-files`
            digests = dict(zip(trees, pool.map(vault_digest, trees.values())))
        return {
            "digests": {**digests, "worktree": tree_hash(self.worktree)},
            "heads": {name: head(r) for name, r in self.repos.items()},
            "queue": queue.statuses(),
        }


_LISTED: dict[str, bytes] = {}


def _listed(vault: Path) -> bytes:
    """`git ls-files` of what's tracked or could be. What it says depends on the names there are, git's index and the ignore
    files, and nothing else, so for a tree where all of those are the same as in one before, git isn't asked again."""
    repo = vault if (vault / ".git").is_dir() else vault.parent
    if not (repo / ".git").is_dir():
        key = None
    else:
        h = hashlib.sha256(str(vault.relative_to(repo)).encode())
        for at in (".git/index", ".git/info/exclude", ".git/config"):
            h.update(at.encode() + ((repo / at).read_bytes() if (repo / at).is_file() else b"-"))
        for dirpath, dirnames, filenames in os.walk(repo):
            if dirpath == str(repo):
                dirnames.remove(".git")
            dirnames.sort()
            h.update(b"\0D" + os.fsencode(os.path.relpath(dirpath, repo)))
            for name in sorted(filenames) + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
                h.update(b"\0" + os.fsencode(name))
                if name == ".gitignore":
                    h.update(Path(dirpath, name).read_bytes())
        key = h.hexdigest()
    if key is None or key not in _LISTED:
        out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             cwd=vault, check=True, capture_output=True).stdout
        if key is None:
            return out
        _LISTED[key] = out
    return _LISTED[key]


def vault_digest(vault: Path) -> str:
    """Hash every file in ``vault`` except .git/ and git-ignored files (needs a real repo)."""
    out = _listed(vault)
    h = hashlib.sha256()
    for rel in sorted({p for p in out.split(b"\0") if p}):
        path = vault / os.fsdecode(rel)
        h.update(rel + b"\0")
        if path.is_symlink():
            h.update(b"L" + os.fsencode(os.readlink(path)))
        elif path.is_file():
            h.update(b"F" + path.read_bytes())
        else:
            h.update(b"MISSING")
    return h.hexdigest()


def head(repo: Path) -> str:
    """``git rev-parse HEAD``, read from the repo's files where that's plain (a third of a test world's git calls).

    A branch's sha is in ``.git/<ref>`` or, after ``git gc``, in ``packed-refs``; anything else (a worktree's
    ``.git`` file, an unborn branch, a symbolic ref) asks git itself.
    """
    gitdir = repo / ".git"
    try:
        top = (gitdir / "HEAD").read_text().strip()
        if not top.startswith("ref: "):
            if len(top) == 40:
                return top
        else:
            ref = top[5:]
            loose = gitdir / ref
            if loose.is_file():
                sha = loose.read_text().strip()
                if len(sha) == 40:
                    return sha
            elif (gitdir / "packed-refs").is_file():
                for line in (gitdir / "packed-refs").read_text().splitlines():
                    sha, _, name = line.partition(" ")
                    if name == ref and len(sha) == 40:
                        return sha
    except (NotADirectoryError, FileNotFoundError):
        pass
    return git(repo, "rev-parse", "HEAD").strip()


def _clonefile():
    """macOS's clonefile(2), or None: one call clones a whole folder tree copy-on-write on APFS."""
    import ctypes

    try:
        fn = ctypes.CDLL(None, use_errno=True).clonefile
    except (AttributeError, OSError):
        return None
    fn.argtypes, fn.restype = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32], ctypes.c_int
    return fn


_CLONEFILE = _clonefile()


def clone_tree(src: Path, dst: Path) -> None:
    """Copy the tree at ``src`` to ``dst`` (which mustn't exist) as cheaply as the filesystem allows.

    On APFS a clone is copy-on-write: what a test writes never reaches ``src``. A world clones in
    ~1-2 ms; copytree takes 20-50 ms, nearly all of it kernel time that 8 workers contend for.
    """
    if _CLONEFILE is not None and _CLONEFILE(os.fsencode(src), os.fsencode(dst), 0) == 0:
        return
    shutil.copytree(src, dst, symlinks=True)


def golden(name: str, build: Any) -> Path:
    """A world every test starts from, built once in a run and shared by every worker; a test only ever gets a clone.

    ``build(root)`` fills an empty folder. ★ Nothing in it may depend on where it is, since each test's clone is elsewhere.
    The first worker that needs it builds it, and the others wait for that.
    """
    done = _RUN.root / f"golden-{name}"
    if not done.is_dir():
        with open(_RUN.root / f"golden-{name}.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not done.is_dir():
                making = Path(tempfile.mkdtemp(prefix=f"making-{name}-", dir=_RUN.root)) / "w"
                build(making)
                for repo in (p.parent for p in making.glob("*/.git") if (p / "objects").is_dir()):
                    git(repo, "gc", "-q", "--prune=now")  # one pack instead of a file per object: far fewer files to clone
                os.rename(making, done)
    return done


def staged(root: Path, name: str, change: Any) -> World:
    """The git world after ``change(world)``, at ``root``: for a fixture many tests start from. It's done once in a run, and
    cloned (``golden``), so ``change`` may only write files and commit: nothing it does outside the world is there."""
    def build(at: Path) -> None:
        clone_tree(golden("git", _git_world), at)
        change(open_world(at))

    clone_tree(golden(name, build), root)
    return open_world(root)


def _plain_world(at: Path) -> None:
    at.mkdir()
    build_world(at, real_git=False)


def _git_world(at: Path) -> None:
    at.mkdir()
    build_world(at, real_git=True)


@pytest.fixture(scope="session")
def _golden_world(_hermetic_git) -> Path:
    return golden("plain", _plain_world)


@pytest.fixture
def world(tmp_path: Path, _golden_world: Path) -> World:
    """Every vault and the worktree, with bare .git/ folders, laid out in ``tmp_path`` itself.

    Built once per session and cloned per test, entry by entry, so ``tmp_path`` stays the world's root.
    """
    for entry in sorted(_golden_world.iterdir()):
        clone_tree(entry, tmp_path / entry.name)
    return open_world(tmp_path)


@pytest.fixture(scope="session")
def _golden_git_world(_hermetic_git) -> Path:
    return golden("git", _git_world)


@pytest.fixture
def gworld(tmp_path: Path, _golden_git_world: Path) -> World:
    """Like ``world``, but every repo is a real git repo with one commit holding everything.

    Built once in a run and copied per test: a copied repo is a full repo,
    and cloning is far faster than four git inits and commits.
    """
    root = tmp_path / "w"
    clone_tree(_golden_git_world, root)
    return open_world(root)


def build_world(tmp_path: Path, real_git: bool) -> World:
    root = Path(os.path.realpath(tmp_path))
    shared = make_shared(root, real_git)
    alpha = make_project(root, "alpha", real_git)
    beta = make_project(root, "beta", real_git)
    gamma = make_project(root, "gamma", real_git)
    # A vault that Obsidian has opened, as every live vault will be.
    write_raw(alpha, ".obsidian/app.json", "{}\n")
    for v in (alpha, shared):
        write_raw(v, ".obsidian/types.json", obsidian_types_json().decode())

    worktree = root / "alpha-wt"
    write_raw(worktree, "src/main.py", "print('hi')\n")
    write_raw(worktree, "vault/inbox/copy.md", "a vault copy in the worktree\n")
    (worktree / ".git").write_text("gitdir: ../alpha/.git/worktrees/alpha-wt\n")

    write_note(shared, "practices/red-test-first.md", "practice", "# Red test first\n", applies_to=["testing"])
    write_note(
        alpha, "decisions/storage-engine.md", "decision", "# Storage engine\n\nSee [[usgs-fetcher]].\n",
        related=["[[usgs-fetcher]]"], shared_refs=["[[red-test-first]]"],
    )
    write_note(alpha, "components/usgs-fetcher.md", "component", "# USGS fetcher\n", code=["src/fetch.py"])
    write_raw(alpha, "logs/2026-11-25-run-1.md", "# Run 1\n")
    write_note(beta, "concepts/quake-magnitude.md", "concept", "# Quake magnitude\n")
    write_note(gamma, "concepts/secret.md", "concept", "# Not pulled\n")
    if real_git:
        for repo in (shared, alpha.parent, beta.parent, gamma.parent):
            git_commit_all(repo)

    return open_world(root)


def open_world(root: Path) -> World:
    """Register the vaults laid out under ``root`` and open the standard session."""
    root = Path(os.path.realpath(root))
    shared, alpha, beta, gamma = root / "shared", root / "alpha" / "vault", root / "beta" / "vault", root / "gamma" / "vault"
    worktree = root / "alpha-wt"
    registry_path = write_registry(root / "vaults.toml", shared, {"alpha": alpha, "beta": beta, "gamma": gamma})
    registry = load_registry(registry_path)
    session = Session(registry, active="alpha", pulled=("beta",), worktree=worktree)
    return World(root, shared, alpha, alpha.parent, beta, gamma, worktree, registry_path, registry, session)


def pytest_terminal_summary(terminalreporter) -> None:
    """The benchmark's lines, from each test's ``record_property("bench", …)``: under xdist they reach the
    controller only on the reports."""
    lines = [value for reports in terminalreporter.stats.values() for r in reports
             if getattr(r, "when", None) == "call" for key, value in getattr(r, "user_properties", ()) if key == "bench"]
    if lines:
        terminalreporter.write_sep("-", "daedalus.core benchmark")
        for line in lines:
            terminalreporter.write_line(line)


def give(project: str, **files: str):
    """The orchestrator's briefing (commit 23f): ``give("alpha", **{"src/x.py": "why"})``. A name with a colon is a note's."""
    from daedalus.core import planning

    p = planning.ask(project, "Something he wants built.")
    for target, why in files.items():
        planning.hold(p.id, "note" if ":" in target else "code", target, "0" * 64, why, True)
    return planning.get(p.id)
