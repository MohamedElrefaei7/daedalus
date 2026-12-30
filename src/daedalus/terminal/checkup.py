"""The checkup (commit 22e): what a plan will need from a project, and whether it's there.

It's shown after ``/new``, from the project menu, and on a plan's page beside Approve and Run, always as the same list.
★ A problem with the setup is never a plan's fault: ``/run`` refuses before it makes anything, and one that turns up while
a plan runs stops it with ``setup``, which can be resumed. Neither says "needs revision".

    git        a commit to start from
    vault      git keeps vault/
    lock       a uv.lock that's committed, and current for pyproject.toml
    commands   daedalus.toml allows pytest, and pytest is installed
    tests      pytest can collect the tests, in a copy of the last commit, sandboxed
    testpaths  not vault/, and folders that exist
    lint       the linter daedalus.toml names is installed
    roles      agents that can work, and files for them to own
    start      how he starts it, to try something before it's in (his alone to set)

★ Looking is free: ``known`` runs nothing but git, and only after something it read has changed. What takes longer (is the
lock current, do the tests collect) is asked by ``look``, kept for as long as the code, the lock and the settings are the
same, and "not checked" until then.
"""

from __future__ import annotations

import configparser
import hashlib
import json
import os
import posixpath
import re
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterable

from daedalus.app import describe
from daedalus.core import beginning, checks, goals, lifecycle, plans, roles, versions
from daedalus.core.errors import CommitFailed, ProposalError
from daedalus.core.policy import PolicyError
from daedalus.core.session import Session
from daedalus.core.vaultio import commit_path, git, has_changes, head_or_none, is_tracked, write_lock
from daedalus.sandbox import exec as sandbox_exec, packages, runner as sandbox_runner, venv as venvs
from daedalus.sandbox.config import FILENAME, load_config
from daedalus.sandbox.errors import SandboxConfigError, SandboxError

from . import linting

OK, NOTE, PROBLEM, UNKNOWN = "ok", "note", "problem", "unknown"
LOCK, TOML = "lock", "commands"  # what /setup can do
CHECK_S = 120
BROUGHT = ("lock", "commands", "lint", "tests", "testpaths")  # what a plan that brings its own packages and checks puts right itself (commit 26a)
# Files that aren't a program's: a folder with only these isn't one an agent writes code in.
_NOT_CODE = (".md", ".rst", ".txt", ".toml", ".yaml", ".yml", ".json", ".lock", ".cfg", ".ini", ".csv", ".png", ".jpg", ".svg", ".pdf",
             ".html", ".css")


class SetupError(ProposalError):
    """A Do it that can't be done, and why."""


@dataclass(frozen=True)
class Item:
    key: str
    state: str
    text: str
    how: str = ""  # what to do about it
    do: str = ""  # what /setup does about it, if it can
    files: tuple[str, ...] = ()  # the test files it's about
    agent: str = ""  # a role whose owns could change
    owns: tuple[str, ...] = ()
    better: tuple[str, ...] = ()  # what they could be instead


@dataclass(frozen=True)
class Found:
    items: tuple[Item, ...]

    def blocking(self, red_files: Iterable[str] = ()) -> list[Item]:
        """What a plan can't run without. ★ Not a test that can't be collected yet when that's the test the plan makes pass."""
        red = {posixpath.normpath(f) for f in red_files}
        return [i for i in self.items if i.state == PROBLEM and not (i.files and set(i.files) <= red)]

    def to_look_at(self) -> int:
        return sum(i.state == PROBLEM or bool(i.better) for i in self.items)


_kept: dict[tuple[str, str], tuple[tuple, tuple[Item, ...], str, bool]] = {}  # (project, repo) -> (what was read, the quick items, the code, whether there's nothing yet)
_asked: dict[tuple[str, str], tuple[str, dict[str, Item]]] = {}  # (project, repo) -> (the code, what took longer)


# What was read ------------------------------------------------------------------------------------------------

def _stamp(session: Session) -> tuple:
    """Changes whenever anything the quick items read may have. No program is started."""
    repo = session.active_repo
    dot = repo / ".git"
    if dot.is_file():  # a linked worktree
        dot = (repo / dot.read_text("utf-8").removeprefix("gitdir:").strip()).resolve()
    paths = [dot / "HEAD", dot / "index", dot / "logs/HEAD", dot / "info/exclude",
             *(repo / f for f in (".gitignore", "uv.lock", "pyproject.toml", FILENAME, "package.json", packages.LOCK, *_PYTEST_FILES)),
             *sorted((session.active_vault / roles.FOLDER).glob("*.md"))]
    try:
        paths.append(venvs.venv_path(session.active, repo) / venvs.READY)
    except SandboxError:
        pass
    out = []
    for p in paths:
        try:
            s = p.stat()
            out.append((str(p), s.st_mtime_ns, s.st_size, s.st_ino))
        except OSError:
            out.append((str(p), None))
    return tuple(out)


def _code_key(session: Session) -> str:
    """The code on HEAD without vault/, the lock, the settings and the environment: what the slower answers depend on."""
    repo, h = session.active_repo, hashlib.sha256()
    if head_or_none(repo):
        h.update("".join(ln for ln in git(repo, "ls-tree", "HEAD").splitlines(True) if not ln.rstrip().endswith("\tvault")).encode())
    for name in ("uv.lock", "pyproject.toml", FILENAME, "package.json", packages.LOCK):
        path = repo / name
        h.update(b"\0" + (path.read_bytes() if path.is_file() else b"-"))
    return h.hexdigest()


# The quick items ------------------------------------------------------------------------------------------------

def _ignored(repo: Path, paths: list[str]) -> bool:
    try:
        return bool(git(repo, "check-ignore", "--no-index", "--", *paths).strip())
    except CommitFailed:  # exit 1: none is
        return False


def _git_items(repo: Path) -> list[Item]:
    say = describe.setup
    out = [Item("git", OK, say("git_ok")) if head_or_none(repo) else Item("git", PROBLEM, say("git_none"), say("git_none_how"))]
    out.append(Item("vault", PROBLEM, say("vault_ignored"), say("vault_ignored_how"))
               if _ignored(repo, ["vault/AGENTS.md", "vault/plans/x.md"]) else Item("vault", OK, say("vault_ok")))
    return out


def _lock_item(repo: Path) -> Item:
    say = describe.setup
    if not sandbox_runner.has_python(repo):  # ★ nothing in Python yet, so nothing of it is missing
        loose = [p.parent for p in (repo / "package.json", *sorted(repo.glob("*/package.json"))) if p.is_file() and p.parent.name not in ("vault", "node_modules")
                 and not (p.parent / packages.LOCK).is_file()]
        return Item("lock", PROBLEM, say("page_unlocked"), say("page_unlocked_how")) if loose else Item("lock", OK, say("page_locked")) if packages.folders("", repo, None) else Item("lock", NOTE, say("lock_later"))
    if not (repo / "pyproject.toml").is_file():
        return Item("lock", PROBLEM, say("no_pyproject"), say("no_pyproject_how"))
    if _ignored(repo, ["uv.lock"]):
        return Item("lock", PROBLEM, say("lock_ignored"), say("lock_ignored_how"))
    if not (repo / "uv.lock").is_file():
        return Item("lock", PROBLEM, say("no_lock"), say("no_lock_how"), LOCK)
    if head_or_none(repo) is None or not is_tracked(repo, "uv.lock") or has_changes(repo, "uv.lock"):
        return Item("lock", PROBLEM, say("lock_uncommitted"), say("lock_uncommitted_how"), LOCK)
    return Item("lock", UNKNOWN, say("lock_unknown"))


def _command_items(session: Session) -> list[Item]:
    say, repo = describe.setup, session.active_repo
    try:
        config = sandbox_runner.settings(session)
    except SandboxConfigError as e:
        if (repo / FILENAME).exists():
            return [Item("commands", PROBLEM, describe.one_line(str(e).replace(f"{repo}/", ""), 300), say("toml_bad_how"))]
        return [Item("commands", PROBLEM, say("no_toml"), say("no_toml_how"), TOML)]
    web = [c for c in config.tests if c.reads == checks.JUNIT]
    if not config.has_python and not web:
        return [Item("commands", NOTE, say("commands_later"))]  # ★ neither a problem nor passed
    if config.has_python and not web and "pytest" not in config.allow:
        return [Item("commands", PROBLEM, say("no_pytest"), say("no_pytest_how"))]
    if (web or any(c.argv[0] == "eslint" for c in config.linters)) and packages.find("node") is None:
        return [Item("commands", PROBLEM, say("no_node"), say("no_node_how"))]
    gone = sandbox_runner.not_installed(session, config.allow)
    if config.has_python and "pytest" in gone:
        return [Item("commands", PROBLEM, say("pytest_missing"), say("pytest_missing_how"))]
    out = [Item("commands", OK, say("commands_ok", programs=", ".join(p for p in config.allow if p not in gone)))]
    if not config.linters:
        out.append(Item("lint", NOTE, say("no_lint"), say("no_lint_how")))
    elif bad := next((c.argv[0] for c in config.linters if c.argv[0] in gone), None):
        out.append(Item("lint", PROBLEM, say("lint_missing", program=bad), say("lint_missing_how", program=bad)))
    else:
        out.append(Item("lint", OK, say("lint_ok", command=" and ".join(" ".join(c.argv) for c in config.linters))))
    return out


_PYTEST_FILES = ("pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg")


def testpaths(repo: Path) -> tuple[str, ...]:
    """The project's testpaths, from the first file pytest would take its settings from."""
    for name in ("pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"):
        path = repo / name
        if not path.is_file():
            continue
        try:
            text = path.read_text("utf-8")
            if name == "pyproject.toml":
                tool = tomllib.loads(text).get("tool", {}).get("pytest", {})
                table = tool.get("ini_options", tool) if isinstance(tool, dict) else {}
                if not table:
                    continue
                value = table.get("testpaths", [])
            else:
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                parser.read_string(text)
                section = "tool:pytest" if name == "setup.cfg" else "pytest"
                if not parser.has_section(section):
                    if name.endswith("pytest.ini"):
                        return ()
                    continue
                value = parser.get(section, "testpaths", fallback="")
        except (OSError, ValueError, configparser.Error, AttributeError):
            continue
        return tuple(value.split()) if isinstance(value, str) else tuple(str(v) for v in value) if isinstance(value, list) else ()
    return ()


def _testpaths_item(repo: Path) -> Item:
    say, named = describe.setup, testpaths(repo)
    if not named:
        return Item("testpaths", OK, say("testpaths_unset"))
    if any(posixpath.normpath(p).split("/")[0].casefold() in ("vault", "*", "**") for p in named):
        return Item("testpaths", PROBLEM, say("testpaths_vault"), say("testpaths_vault_how"))
    if gone := [p for p in named if not any(repo.glob(p.strip("/") or "."))]:
        return Item("testpaths", NOTE, say("testpaths_gone", paths=", ".join(gone)), say("testpaths_gone_how"))
    return Item("testpaths", OK, say("testpaths_ok", paths=", ".join(named)))


# Roles ------------------------------------------------------------------------------------------------------------

def writes_tests(owns: Iterable[str]) -> bool:
    """★ Told by what the patterns name, never by the role's name."""
    return any(part.startswith("test") for p in owns for part in p.casefold().split("/"))


def _folders(files: Iterable[str], tests: bool) -> tuple[str, ...]:
    """Patterns for the folders that hold the tests, or the rest of the code."""
    out = set()
    for f in files:
        parts = f.split("/")
        at = next((i for i, part in enumerate(parts[:-1]) if part.casefold() in ("test", "tests")), None)
        if parts[0].startswith(".") or (at is not None or roles.is_test_file(f)) != tests or (not tests and f.endswith(_NOT_CODE)):
            continue
        if tests and at is None:
            out.add(f"{parts[0]}/**/test_*.py" if len(parts) > 1 else "test_*.py")
        elif tests:
            out.add("/".join(parts[:at + 1]) + "/**")
        elif len(parts) > 1:
            out.add(f"{parts[0]}/**")
        elif f.endswith(".py"):
            out.add("*.py")
    return tuple(sorted(out))


def _role_items(session: Session, files: list[str]) -> list[Item]:
    say, out = describe.setup, []
    team = roles.load(session)
    if not any(r.active and r.slug != roles.ORCHESTRATOR for r in team):
        out.append(Item("roles", PROBLEM, say("no_agents"), say("no_agents_how")))
    for r in team:
        if r.problems:
            state = PROBLEM if r.slug == roles.ORCHESTRATOR else NOTE
            out.append(Item("roles", state, say("role_broken", name=r.name, why="; ".join(r.problems)), say("role_broken_how"), agent=r.slug))
        elif r.slug != roles.ORCHESTRATOR and not r.paused:
            owns = ", ".join(r.owns)
            if beginning.nothing_yet(files):
                out.append(Item("roles", NOTE, say("role_first", name=r.name, owns=owns), agent=r.slug, owns=r.owns))
            elif any(r.may_write(f) for f in files):
                out.append(Item("roles", OK, say("role_ok", name=r.name, owns=owns), agent=r.slug, owns=r.owns))
            else:
                better = _folders(files, writes_tests(r.owns))
                out.append(Item("roles", NOTE, say("role_nowhere", name=r.name, owns=owns), say("role_better" if better else "role_later"),
                                agent=r.slug, owns=r.owns, better=better))
        if r.missing and not r.problems:
            out.append(Item("roles", NOTE, say("role_missing", name=r.name, programs=", ".join(r.missing)), say("role_missing_how")))
    return out


def _quick(session: Session) -> tuple[tuple[Item, ...], str, bool]:
    """The items that need nothing but git, the code they're about, and whether there's any yet."""
    key, stamp = (session.active, str(session.active_repo)), _stamp(session)
    if key in _kept and _kept[key][0] == stamp:
        return _kept[key][1:]
    repo = session.active_repo
    files = [f for f in git(repo, "ls-files", "-z").split("\0") if f and not f.startswith("vault/")]
    commands = _command_items(session)
    untested = commands[0].state == NOTE  # nothing says what to test with, because there's nothing to test
    found = (*_git_items(repo), _lock_item(repo), *commands,
             Item("tests", NOTE, describe.setup("tests_later")) if untested else Item("tests", UNKNOWN, describe.setup("tests_unknown")),
             *((_testpaths_item(repo),) if sandbox_runner.has_python(repo) else ()), *_role_items(session, files))
    code, nothing = _code_key(session), beginning.nothing_yet(files)
    _kept[key] = (_stamp(session), found, code, nothing)  # git may have refreshed its index
    return found, code, nothing


# What takes longer --------------------------------------------------------------------------------------------------

def _uv(argv: list[str], repo: Path) -> Any:
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")}
    return sandbox_exec.spawn(argv, cwd=repo, env=env, timeout_s=CHECK_S, limits=None)


def _lock_now(repo: Path) -> Item:
    say = describe.setup
    try:
        done = _uv(["uv", "lock", "--check"], repo)
    except OSError as e:
        return Item("lock", PROBLEM, say("no_uv", why=str(e)), say("no_uv_how"))
    if done.exit_code == 0 and not done.timed_out:
        return Item("lock", OK, say("lock_ok"))
    if "needs to be updated" in done.stderr_tail:
        return Item("lock", PROBLEM, say("lock_old"), say("lock_old_how"), LOCK)
    why = "it took too long" if done.timed_out else describe.one_line(done.stderr_tail.strip() or f"exit {done.exit_code}", 300)
    return Item("lock", UNKNOWN, say("lock_failed", why=why))


def _tests_now(session: Session, runner: Callable[..., Any]) -> Item:
    """★ In a copy of the last commit, which is what a plan starts from, not the checkout with its uncommitted changes."""
    say = describe.setup
    try:
        with linting.at_commit(session, "HEAD") as copy:
            at = replace(session, worktree=copy, can_run=None)
            found = [runner(at, goals.collect_argv(["pytest"] if argv[0] == "pytest" else argv), copy) for argv in goals.suites(at)]
    except (SandboxError, PolicyError) as e:
        return Item("tests", PROBLEM, say("tests_cant_run", why=describe.one_line(str(e), 400)), say("tests_cant_run_how"))
    if not found:
        return Item("tests", NOTE, say("tests_later"))
    there = [r for r in found if r.exit_code != 5] or found[:1]
    done = next((r for r in there if r.exit_code or r.timed_out), there[0])
    got = goals.parse_collect("\n".join(r.stdout_tail for r in there) if done.exit_code == 0 else done.stdout_tail)
    if done.timed_out:
        return Item("tests", PROBLEM, say("tests_slow"), say("tests_slow_how"))
    if done.exit_code == 5 or done.exit_code == 0 and not got.node_ids:
        return Item("tests", NOTE, say("tests_none"))
    if done.exit_code == 0:
        return Item("tests", OK, say("tests_ok", n=len(got.node_ids)))
    named = tuple(f for f in got.errors if "/" in f or f.endswith(".py"))
    if named:
        return Item("tests", PROBLEM, say("tests_broken", files=", ".join(named[:5])), describe.collect_why(done.stdout_tail), files=named)
    return Item("tests", PROBLEM, say("tests_failed", why=describe.one_line((done.stderr_tail.strip() or done.stdout_tail.strip())[-300:], 300)),
                say("tests_failed_how"))


def red_files(tasks: Iterable[Any]) -> list[str]:
    """The test files a plan's tasks name as their red tests: one of these may fail to import until the plan is done."""
    return [r.split("::", 1)[0].strip() for t in tasks if isinstance(t, dict) for r in plans.named_tests(t)]


# The list -------------------------------------------------------------------------------------------------------------

def _start_item(session: Session, nothing: bool) -> Item:
    """Not kept with the others: it's his own setting, in no file they watch."""
    say, line = describe.setup, versions.setting(session.active, "start")
    if not line:
        return Item("start", NOTE, say("start_later")) if nothing else Item("start", NOTE, say("start_none"), say("start_none_how"))
    try:
        opens = "terminal" == versions.setting(session.active, "start_kind") or versions.setting(session.active, "pages") == "yes" or load_config(session.active_repo).allow_localhost
    except SandboxConfigError:  # the commands' own line says what's wrong with it
        opens = True
    return Item("start", OK, say("start_ok", line=line)) if opens else Item("start", NOTE, say("start_no_page", line=line), say("start_no_page_how"))


def known(session: Session) -> Found:
    """The list as far as it's known without running anything but git."""
    items, code, nothing = _quick(session)
    asked = _asked.get((session.active, str(session.active_repo)))
    slow = asked[1] if asked and asked[0] == code else {}
    return Found((*(slow.get(i.key, i) if i.state == UNKNOWN else i for i in items), _start_item(session, nothing)))


def look(session: Session, runner: Callable[..., Any] | None = None, say: Callable[[str], None] | None = None) -> Found:
    """The whole list, asking what isn't known yet. ★ It changes nothing in the project."""
    now = known(session)
    if not any(i.state == UNKNOWN for i in now.items):
        return now
    repo, slow = session.active_repo, {}
    waiting = {i.key for i in now.items if i.state == UNKNOWN}
    if LOCK in waiting:
        slow[LOCK] = _lock_now(repo)
    locked = slow.get(LOCK) or next(i for i in now.items if i.key == LOCK)
    if locked.state != PROBLEM and "tests" in waiting:
        python = sandbox_runner.has_python(repo)
        try:
            if python and not (venvs.venv_path(session.active, repo) / venvs.READY).is_file() and say is not None:
                say(describe.setup("building", project=session.active))
            if python:
                venvs.ensure_venv(session.active, repo, sandbox_exec.spawn)
        except SandboxError as e:
            slow["tests"] = Item("tests", PROBLEM, describe.setup("no_env", why=describe.one_line(str(e), 400)), describe.setup("no_env_how"))
        else:
            after = {i.key: i for i in _quick(session)[0]}  # what's installed is known now
            if after["commands"].state == OK:
                slow["tests"] = _tests_now(session, runner or sandbox_runner.run)
    _asked[(session.active, str(repo))] = (_quick(session)[1], slow)
    return known(session)


# Do it --------------------------------------------------------------------------------------------------------------------

def do(session: Session, what: str) -> str:
    """★ Mohamed's click: one file, made or brought up to date and committed by itself, or everything put back as it was."""
    if what not in (LOCK, TOML):
        raise SetupError(f"setup can do {LOCK} or {TOML}, not {what!r}")
    repo, rel = session.active_repo, "uv.lock" if what == LOCK else FILENAME
    item = next((i for i in _quick(session)[0] if i.key == ("lock" if what == LOCK else "commands")), None)
    if what == TOML and (item is None or item.do != TOML):
        raise SetupError(f"{FILENAME} is already there. Change it yourself, since it says what agents may run.")
    if what == LOCK and item is not None and item.state == PROBLEM and not item.do:
        raise SetupError(f"{item.text} {item.how}")
    if what == LOCK and has_changes(repo, "pyproject.toml"):
        raise SetupError(describe.setup("commit_pyproject"))
    if head_or_none(repo) is None:
        raise SetupError(describe.setup("git_none"))
    with write_lock():
        path, index = repo / rel, lifecycle.git_path(repo, "index")
        if os.path.islink(path):
            raise SetupError(f"{rel} is a link, so it was left alone")
        before, staged = lifecycle.file_now(path), lifecycle.file_now(index)
        try:
            if what == LOCK:
                done = _uv(["uv", "lock"], repo)
                if done.exit_code != 0 or done.timed_out:
                    raise SetupError(describe.setup("lock_failed_do", why=describe.one_line(done.stderr_tail.strip(), 600)))
            else:
                path.write_text(toml_for(session), "utf-8")
                load_config(repo)
            if not has_changes(repo, rel):
                return describe.setup("already", file=rel)
            commit_path(repo, rel, [f"setup: {'lock the dependencies' if what == LOCK else 'say what agents may run'}"], add=True)
        except BaseException as e:
            lifecycle.put_file(path, before)
            lifecycle.put_file(index, staged)
            if isinstance(e, SetupError) or not isinstance(e, Exception):
                raise
            raise SetupError(f"{rel} couldn't be committed, so it's as it was: {e}") from None
    return describe.setup("did", file=rel)


def toml_for(session: Session) -> str:
    """A first daedalus.toml: pytest and what the agents' notes say they may run (a note with a program that isn't allowed
    can't take work), and ruff as the linter if the project has it."""
    allow = dict.fromkeys(("pytest", *(c for r in roles.load(session) for c in (*r.can_run, *r.missing) if re.fullmatch(r"[\w.-]+", c))))
    try:
        has = {p.get("name") for p in tomllib.loads((session.active_repo / "uv.lock").read_text("utf-8")).get("package", [])}
    except (OSError, ValueError, AttributeError):
        has = set()
    return ("[sandbox]\n" + f"allow = {json.dumps(list(allow))}\ntimeout_s = 300\nallow_localhost = false\n"
            + ('lint = "ruff check"\n' if "ruff" in has and "ruff" in allow else ""))


def view(found: Found, first: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """The list for the page, in the server's words. ``first``: what the computer itself lacks (``app.ready``)."""
    return {"heading": describe.setup("heading"), "again": describe.setup("again"), "owns_label": describe.setup("owns_label"),
            "save": describe.setup("save"), "open": describe.setup("open"), "claude": describe.setup("claude"), "stuck": bool(found.blocking()), "rows": [*first, *(
                {"key": i.key, "agent": i.agent, "state": i.state, "mark": describe.SETUP_MARKS[i.state], "text": i.text, "how": i.how, "do": i.do,
                 "do_label": describe.setup(f"do_{i.do}") if i.do else "", "note": f"{roles.FOLDER}/{i.agent}.md" if i.agent else "",
                 "owns": " ".join(i.better or i.owns) if i.agent and i.owns else "", "better": bool(i.better)} for i in found.items)]}


__all__ = ["Found", "Item", "SetupError", "do", "known", "look", "testpaths", "view", "writes_tests"]
