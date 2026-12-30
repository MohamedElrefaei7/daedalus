"""Plans: Claude writes a plan to Mohamed's spec; it waits in the queue until he approves it.

A plan is a typed ``plan`` note, ``plans/<slug>-v<N>.md`` in the active
project's vault. Its frontmatter carries the base keys plus:

  title      (commit 16c) one line, at most 80 characters: what the plan is called in the panels and the H1
  summary    (commit 16c) 1 to 400 characters, plain language about what changes for Mohamed, not how; the
             note's first paragraph
  spec       a wikilink that resolves, unambiguously, to a note in the active vault
  decisions  a list of {category, choice, basis}: category one of PLAN_CATEGORIES;
             basis "new", or a wikilink gate.check_basis returns OK for
  tasks      a non-empty list of {id, summary, files, red_test, done_when,
             max_iterations, budget_usd, protected?}; an entry of red_test is a test that has to fail first, or
             {test, expect: pass, reason} for one that passes from the start (commit 23.0)

and its body is free markdown under ``## Context and non-obvious decisions``.

★ validate_plan returns EVERY error at once, each naming its field (and its
task id where there is one), so one round trip tells Claude all it must fix.

★ No unapproved plan touches the vault. submit and revise validate in full,
then write only to the queue (authorized as Op.WRITE_PLAN into plans/). The
server sets type, status (proposed), created, source, and supersedes; Claude
supplies only spec, decisions, tasks, and the link keys.

Versions: submit makes v1. revise makes v<N+1>, carrying
``supersedes: "[[<slug>-v<N>]]"``, and marks v<N> superseded in the queue in
the same transaction if it's still pending. Nothing is deleted: every version
stays readable, and plan_status shows the chain.

Approving a plan (approve_plan, Mohamed's action) re-validates it and writes the
plan note and one decision note per new decision in ONE commit, or nothing.
apply.apply refuses plan proposals, so the generic path can never skip writing
the decisions. Running an approved plan is daedalus.terminal.planrun (/run).
"""

from __future__ import annotations

import datetime as dt
import os
import posixpath
import re
import shlex
from dataclasses import dataclass, replace
from typing import Any

import yaml

from . import activity, beginning, checks, context, gate, idea, needs, notes, plain, planning, planruns, queue, roles, schema, sources, tools
from .apply import repo_for
from .errors import DraftInvalid, ProposalError
from .policy import Authorized, Op, PolicyError, authorize, check_argv
from .registry import PROJECT_NAME, SHARED_NAME
from .schema import PLAN_CATEGORIES, SCHEMA
from .session import Area, Session, SessionError, normalize_protected
from .vaultio import git

FOLDER = "plans"
BODY_HEADING = "## Context and non-obvious decisions"
TASK_ID = re.compile(r"t\d+")
PLAN_FILE = re.compile(r"plans/(?P<slug>[A-Za-z0-9][A-Za-z0-9_-]*)-v(?P<n>[1-9]\d*)\.md")
VERSIONED = re.compile(r"(?P<slug>.+)-v(?P<n>[1-9]\d*)")
MAX_SLUG = 64
MAX_ITERATIONS = 10

TASK_REQUIRED = ("id", "agent", "after", "goal", "summary", "files", "red_test", "done_when", "max_iterations",
                 "budget_usd")
# Commit 18b: who does it, what it waits for, and what done means: green makes the red test pass, red writes it.
ROLE_KEYS = ("agent", "after", "goal")
GOALS = ("green", "red")
TASK_OPTIONAL = ("protected", "red_test_note", "adds", "source")
DECISION_KEYS = ("category", "choice", "basis")
DECISION_OPTIONAL = ("consequences",)  # commit 12b: what follows from the choice; written into the note
DECISION_SERVER_KEYS = ("note",)  # approval links each new decision to the note it wrote
# What Claude may put in a plan's frontmatter; the server sets the rest.
CLAUDE_KEYS = ("title", "summary", "spec", "decisions", "tasks", "choices", "leaves_alone", "not_included", "unseen", "ideas", "packages", "checks", "related", "shared_refs", "project_refs")
# Commit 23d: what Mohamed reads. Each is checked by core.plain when Claude hands it in and again when it's shown; a plan without them
# (from before 23d, or after two tries) gets words made from the records.
PLAIN_KEYS = ("choices", "leaves_alone", "not_included", "unseen", "ideas")
# Commit 26c: ``unseen`` is what Claude settled that nobody would notice, and ``ideas`` what he didn't ask for: shown last, and never built.
# Commit 16c: what a plan is called and what it changes for Mohamed. Required of every new version; a plan from
# before 16c gets a derived title and summary for display (``view``), and its note is never rewritten.
HEAD_KEYS = ("title", "summary")
MAX_TITLE = 80
MAX_SUMMARY = 400
SERVER_KEYS = ("type", "status", "created", "source", "supersedes", "context_used", "refused_reads", "asked")
# Commit 23e: a plan made from what Mohamed typed has his own words in it (``asked``, a list: what he wanted, then each change he asked for),
# written by the server, to the letter. Such a plan needs no spec note, and a suggestion may rest on "asked".
ASKED = "asked"


class PlanError(ProposalError):
    """A plan reference names nothing, or a revision targets the wrong version."""


class PlanInvalid(DraftInvalid):
    """The plan failed validation; ``errors`` holds every error at once. Nothing was queued."""


# Validation ----------------------------------------------------------------------------------

def default_cap(session: Session) -> float:
    """The daily cap, as every call is checked against it (the project's daedalus.toml, else the config file)."""
    from daedalus.terminal.config import load_config  # front-end config; read only when no cap is passed

    return load_config().at(session.active_repo).cap()


def _plan_auth(session: Session, rel_path: str = "plans/plan.md") -> Authorized:
    """Where a plan is validated as if it lived: the active vault's plans/ (for the schema and link rule)."""
    return Authorized(session.active_vault / rel_path, Area.ACTIVE_VAULT, session.active, rel_path)


def _one_line(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and "\n" not in value and "\r" not in value


def _spec_errors(session: Session, spec: Any) -> list[str]:
    if not isinstance(spec, str) or not spec.strip():
        return ["spec: must be a wikilink to the note holding the specification, e.g. \"[[mathx-cli-spec]]\""]
    spec = spec.strip()
    if not (spec.startswith("[[") and spec.endswith("]]")):
        return [f"spec: {spec!r} must be a wikilink, e.g. \"[[mathx-cli-spec]]\""]
    try:
        match = tools.resolve_ref(session, spec)
    except tools.AmbiguousRefError as e:
        names = ", ".join(f"{m.vault}:{m.rel_path}" for m in e.matches)
        forms = " or ".join(f"[[{m.rel_path[:-3]}]]" for m in e.matches)
        return [f"spec: {spec} is ambiguous: it matches {names}. Link it by path, e.g. {forms}"]
    except tools.RefError as e:
        return [f"spec: {spec} doesn't name a note ({e}); write the spec note in {session.active}'s vault first"]
    if match.vault != session.active:
        return [f"spec: {spec} is {match.vault}:{match.rel_path}, but the spec must be a note in the active "
                f"project's vault ({session.active})"]
    if not os.path.isfile(session.vault_root(match.vault) / match.rel_path):
        return [f"spec: {spec} resolves to {match.vault}:{match.rel_path}, which doesn't exist"]
    return []


def _decision_errors(session: Session, decisions: Any) -> list[str]:
    if not isinstance(decisions, list):
        return []  # notes.validate already said it must be a list
    errors: list[str] = []
    for i, d in enumerate(decisions, 1):
        where = f"decisions[{i}]"
        if not isinstance(d, dict):
            errors.append(f"{where}: must be a mapping {{category, choice, basis}}, not {type(d).__name__}")
            continue
        for key in sorted(set(d) - set(DECISION_KEYS) - set(DECISION_OPTIONAL), key=str):
            if key in DECISION_SERVER_KEYS:
                errors.append(f"{where}.{key}: set by the server when Mohamed approves the plan, never by you; "
                              "leave it out")
            else:
                errors.append(f"{where}.{key}: unknown key; a decision has category, choice, and basis, and "
                              "optionally consequences")
        if "consequences" in d and (not isinstance(d["consequences"], str) or not d["consequences"].strip()):
            errors.append(f"{where}.consequences: must be non-empty text saying what follows from the choice, or "
                          "left out")
        category, choice, basis = d.get("category"), d.get("choice"), d.get("basis")
        cat_ok = category in PLAN_CATEGORIES
        if not cat_ok:
            errors.append(f"{where}.category: {category!r} isn't a design category; use one of "
                          f"{', '.join(PLAN_CATEGORIES)}")
        choice_ok = _one_line(choice)
        if not choice_ok:
            errors.append(f"{where}.choice: must be one line saying what is decided")
        if not isinstance(basis, str) or not basis.strip():
            errors.append(f"{where}.basis: must be \"new\" or a wikilink to accepted precedent")
            continue
        # The basis is judged on its own, so a bad category doesn't hide a bad basis.
        verdict = gate.check_basis(session, category if cat_ok else PLAN_CATEGORIES[0],
                                   choice if choice_ok else "(choice)", basis)
        if isinstance(verdict, gate.REFUSED):
            errors.append(f"{where}.basis: {verdict.reason}")
    return errors


def _file_errors(session: Session, where: str, files: Any) -> list[str]:
    if not isinstance(files, list) or not files:
        what = f"a string ({files!r})" if isinstance(files, str) else repr(files)
        return [f"{where}.files: must be a non-empty list of repo-relative paths, not {what}"]
    repo = os.path.realpath(session.active_repo)
    vault = os.path.realpath(session.active_vault)
    vault_rel = os.path.relpath(vault, repo).replace(os.sep, "/").casefold()
    errors: list[str] = []
    for f in files:
        if not isinstance(f, str) or not f.strip():
            errors.append(f"{where}.files: {f!r} must be a non-empty path")
            continue
        if os.path.isabs(f) or f.startswith("~"):
            errors.append(f"{where}.files: {f!r} must be relative to the repo root")
            continue
        norm = posixpath.normpath(f.strip())
        parts = norm.split("/")
        if norm == "." or parts[0] == "..":
            errors.append(f"{where}.files: {f!r} escapes the repo")
            continue
        if any(p.casefold() == ".git" for p in parts):
            errors.append(f"{where}.files: {f!r} is under .git, which no task may touch")
            continue
        if norm.casefold() == vault_rel or norm.casefold().startswith(vault_rel + "/"):
            errors.append(f"{where}.files: {f!r} is under {vault_rel}/: tasks change code, and vault notes go "
                          "through the queue")
            continue
        real = os.path.realpath(os.path.join(repo, norm))  # a symlink can escape where the text doesn't
        if real != repo and not real.startswith(repo + os.sep):
            errors.append(f"{where}.files: {f!r} escapes the repo (it resolves to {real})")
        elif real == vault or real.startswith(vault + os.sep):
            errors.append(f"{where}.files: {f!r} resolves into the vault ({real})")
        elif any(p.casefold() == ".git" for p in real[len(repo):].split(os.sep)):
            errors.append(f"{where}.files: {f!r} resolves under .git")
    return errors


class _Commands:
    """daedalus.toml from the checkout, loaded once per validation."""

    def __init__(self, session: Session, wanted: needs.Needs = needs.Needs()) -> None:
        self.session = session
        self.wanted = wanted  # what the plan itself brings (commit 26a)
        self._loaded = False
        self.config = None
        self.error: str | None = None

    def get(self):
        if not self._loaded:
            from daedalus.sandbox.runner import settings  # the same reader the runner uses
            from daedalus.sandbox.errors import SandboxConfigError

            self._loaded = True
            try:
                self.config = settings(replace(self.session, worktree=None))  # your checkout, never a worktree
            except SandboxConfigError as e:
                first = str(e).split("\n\n", 1)[0].rstrip(":")
                self.error = first + (' with a [sandbox] table, e.g. allow = ["pytest"]' if first != str(e) else "")
            self.config = needs.with_plan(self.config, self.wanted)
        return self.config


def _done_when_errors(where: str, done_when: Any, commands: _Commands) -> list[str]:
    if not isinstance(done_when, str) or not done_when.strip():
        return [f"{where}.done_when: must be the command that shows the task is done, e.g. \"pytest -q\""]
    try:
        argv = shlex.split(done_when)
    except ValueError as e:
        return [f"{where}.done_when: {done_when!r} can't be parsed ({e})"]
    if not argv:
        return [f"{where}.done_when: {done_when!r} has no command"]
    config = commands.get()
    if config is None:
        return [f"{where}.done_when: {done_when!r} can't be authorized: {commands.error}"]
    try:
        check_argv(argv, config)
    except PolicyError as e:
        return [f"{where}.done_when: {done_when!r} can't run sandboxed: rule {e.rule}: {e.reason}"]
    return []


def _task_errors(session: Session, tasks: Any, cap: float, wanted: needs.Needs = needs.Needs()) -> list[str]:
    if not isinstance(tasks, list):
        return []  # notes.validate already said it must be a list
    if not tasks:
        return ["tasks: must list at least one task"]
    errors: list[str] = []
    seen: dict[str, int] = {}
    commands = _Commands(session, wanted)
    order = _Order(tasks)
    team = {r.slug: r for r in roles.load(session)}
    for i, t in enumerate(tasks, 1):
        if not isinstance(t, dict):
            errors.append(f"tasks[#{i}]: must be a mapping with {', '.join(TASK_REQUIRED)}, not {type(t).__name__}")
            continue
        tid = t.get("id")
        id_ok = isinstance(tid, str) and TASK_ID.fullmatch(tid) is not None
        where = f"tasks[{tid}]" if id_ok else f"tasks[#{i}]"
        if not id_ok:
            errors.append(f"{where}.id: {tid!r} must be t followed by digits, e.g. \"t1\"")
        elif tid in seen:
            errors.append(f"{where}.id: duplicate task id {tid!r} (task #{seen[tid]} and task #{i}); ids must be "
                          "unique within the plan")
        else:
            seen[tid] = i
        for key in sorted(set(t) - set(TASK_REQUIRED) - set(TASK_OPTIONAL), key=str):
            errors.append(f"{where}.{key}: unknown key; a task has {', '.join(TASK_REQUIRED)}, and optionally "
                          "protected and red_test_note")
        for key in TASK_REQUIRED:
            if key not in t:
                errors.append(f"{where}.{key}: missing")
        if "summary" in t and not _one_line(t["summary"]):
            errors.append(f"{where}.summary: must be one line")
        waited = order.files_before(tid)  # what the tasks this one waits for create
        errors += _agent_errors(session, where, t, team, commands)
        if "after" in t:
            errors += order.errors(where, t)
        if "goal" in t and t["goal"] not in GOALS:
            errors.append(f"{where}.goal: {t['goal']!r} must be green (make the red test pass) or red (write a test "
                          "that fails)")
        if "files" in t:
            errors += _file_errors(session, where, t["files"])
        if "red_test" in t:
            errors += _red_test_errors(session, where, t["red_test"], _norm_files(t.get("files")) | waited)
            errors += _check_errors(where, t, commands)
        if t.get("goal") == "red":
            errors += _red_goal_errors(where, t, tasks, order)
        if "red_test_note" in t and (not isinstance(t["red_test_note"], str) or not t["red_test_note"].strip()):
            errors.append(f"{where}.red_test_note: must be non-empty text, or left out")
        if "done_when" in t:
            errors += _done_when_errors(where, t["done_when"], commands)
        if "max_iterations" in t:
            n = t["max_iterations"]
            if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_ITERATIONS:
                errors.append(f"{where}.max_iterations: {n!r} must be a whole number from 1 to {MAX_ITERATIONS}")
        if "budget_usd" in t:
            b = t["budget_usd"]
            if isinstance(b, bool) or not isinstance(b, (int, float)) or not b > 0:
                errors.append(f"{where}.budget_usd: {b!r} must be a number of dollars greater than 0")
            elif b > cap:
                errors.append(f"{where}.budget_usd: {b!r} is above the daily cap (${cap:.2f}); a task can't "
                              "budget more than one day may spend")
        if "protected" in t:
            errors += _protected_errors(session, where, t["protected"], waited)
        if "source" in t and not (isinstance(t["source"], list) and all(isinstance(x, str) and x.strip() for x in t["source"])):
            errors.append(f"{where}.source: {sources.HOW}")
        errors += _suite_errors(where, t, tasks, order)
    return errors + order.shared_file_errors()


class _Order:
    """What waits for what: each task's ``after``, followed through other tasks. A cycle can't loop it."""

    def __init__(self, tasks: list[Any]) -> None:
        named = [t["id"] for t in tasks if isinstance(t, dict) and isinstance(t.get("id"), str)]
        self.twice = {i for i in named if named.count(i) > 1}  # its own error; what waits for what can't be told
        self.tasks = {t["id"]: t for t in tasks if isinstance(t, dict) and isinstance(t.get("id"), str)}
        self.after = {tid: [a for a in t["after"] if isinstance(a, str) and a in self.tasks]
                      if isinstance(t.get("after"), list) else [] for tid, t in self.tasks.items()}

    def before(self, tid: Any) -> set[str]:
        """Every task ``tid`` waits for, directly or through another."""
        seen: set[str] = set()
        todo = list(self.after.get(tid, []) if isinstance(tid, str) else [])
        while todo:
            a = todo.pop()
            if a not in seen:
                seen.add(a)
                todo += self.after[a]
        return seen

    def files_before(self, tid: Any) -> set[str]:
        return {f for a in self.before(tid) for f in _norm_files(self.tasks[a].get("files"))}

    def errors(self, where: str, t: dict[str, Any]) -> list[str]:
        after, tid = t["after"], t.get("id")
        if not isinstance(after, list) or not all(isinstance(a, str) for a in after):
            return [f"{where}.after: must be a list of the task ids this one waits for, e.g. [\"t1\"], or [] if it "
                    "can start at once"]
        errors = [f"{where}.after: {a!r} isn't a task in this plan" for a in after if a not in self.tasks]
        if isinstance(tid, str) and tid not in self.twice and tid in self.before(tid):
            errors.append(f"{where}.after: {tid} waits for itself"
                          + ("" if tid in after else f", through {', '.join(sorted(self.before(tid) - {tid}))}")
                          + ", so it could never start")
        return errors

    def shared_file_errors(self) -> list[str]:
        """★ Two tasks that could run at the same time never write the same file."""
        errors, ids = [], list(self.tasks)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if a in self.before(b) or b in self.before(a):
                    continue
                both = sorted(f for f in _norm_files(self.tasks[a].get("files"))
                              if _overlaps(f, _norm_files(self.tasks[b].get("files"))))
                if both:
                    errors.append(f"tasks[{b}].files: {', '.join(both)} is also in {a}'s files, and the two could run "
                                  f"at the same time; make one wait for the other (after), or split the file's work")
        return errors


def _overlaps(path: str, others: set[str]) -> bool:
    """``path`` is one of ``others``, or a folder holding one, or inside one."""
    return any(path == o or path.startswith(o + "/") or o.startswith(path + "/") for o in others)


def _should_own(team: dict[str, roles.Role], slug: str, path: str) -> str:
    """Whose ``owns`` should take in a file nobody owns: for a test, the agent that already writes tests; else the task's own."""
    if roles.is_test_file(path):
        return next((r.slug for r in team.values() if r.active and any("test" in p.casefold() for p in r.owns)), slug)
    return slug


def _agent_errors(session: Session, where: str, t: dict[str, Any], team: dict[str, roles.Role],
                  commands: _Commands) -> list[str]:
    """The role exists and can take work, owns every file (or it's a green task's own red test), and may run
    done_when's program. What another check already refuses isn't said twice."""
    if "agent" not in t:
        return []
    slug = t["agent"]
    if (why := roles.why_not(session, slug)) is not None:
        return [f"{where}.agent: {why}"]
    role, errors = team[slug], []
    own_red = {r.split("::", 1)[0].strip().casefold() for r in named_tests(t)} if t.get("goal") == "green" else set()
    unread = t.get("goal") == "green" and "red_test" not in t or bool(
        _red_test_errors(session, where, t.get("red_test"), _norm_files(t.get("files"))))
    for f in t.get("files") if isinstance(t.get("files"), list) else []:
        if _file_errors(session, where, [f]) or (unread and roles.is_test_file(str(f))):
            continue  # said already; or a test file that may be this task's red test, once red_test can be read
        norm = posixpath.normpath(f.strip())
        folder = f.strip().endswith("/") or os.path.isdir(session.active_repo / norm)
        # A folder is owned only if anything below it is, however deep.
        if not role.may_write(f"{norm}/_/_/_/_" if folder else norm) and norm.casefold() not in own_red:
            can = [r.slug for r in team.values() if r.active and r.may_write(f"{norm}/_/_/_/_" if folder else norm)]
            what = f"give the task to {' or '.join(can)}, or split it" if can else (
                f"no agent owns it. The one to change is {(who := _should_own(team, slug, norm))}: Mohamed can add the file to its owns "
                f"in agents/{who}.md, which he can open from “Check this project” in Daedalus's project menu")
            errors.append(f"{where}.files: {f!r} isn't {slug}'s to write ({slug} owns {', '.join(role.owns)}); {what}")
    try:
        program = shlex.split(t["done_when"])[0] if isinstance(t.get("done_when"), str) else None
    except (ValueError, IndexError):
        program = None  # done_when's own check says what's wrong
    allowed = commands.get()
    if program in commands.wanted.programs or allowed is not None and program in {c.argv[0] for c in allowed.more if c.kind == checks.TEST}:
        return errors  # the plan brings it, or it's one of the project's test checks, which everyone may run
    if program in role.missing:
        errors.append(f"{where}.done_when: {program} is allowed for {slug} but isn't installed in {session.active}, so this "
                      "check could never run. Mohamed can add it to the project's dependencies; or use another command")
    elif allowed is not None and program in allowed.allow and program not in role.can_run:
        errors.append(f"{where}.done_when: {slug} can't run {program} (it can run {', '.join(role.can_run) or 'nothing'})")
    return errors


def _red_files(t: dict[str, Any]) -> set[str]:
    """The test files a red task writes, case-folded."""
    return _norm_files([r.split("::", 1)[0] for r in named_tests(t)]) | {f for f in _norm_files(t.get("files")) if roles.is_test_file(f)}


def _closes(t: dict[str, Any], red: dict[str, Any], order: _Order) -> bool:
    """``t`` is a green task that waits for the red one and can't change what it wrote."""
    protected = _norm_files(t.get("protected"))
    return t.get("goal") == "green" and red["id"] in order.before(t.get("id")) \
        and all(f in protected or any(f.startswith(p + "/") for p in protected) for f in _red_files(red))


def _red_goal_errors(where: str, t: dict[str, Any], tasks: list[Any], order: _Order) -> list[str]:
    errors = []
    listed = _norm_files(t.get("files"))
    if extra := sorted(f for f in listed if not roles.is_test_file(f)):
        errors.append(f"{where}.files: a red task writes only tests, and {', '.join(extra)} isn't a test file "
                      "(test_*.py, *_test.py, conftest.py, *.test.js or *.spec.ts and the like)")
    if unlisted := sorted(_red_files(t) - listed):
        errors.append(f"{where}.files: must list {', '.join(unlisted)}, which this task writes its red test in")
    if isinstance(t.get("red_test"), list) and t["red_test"] and not must_fail(t) and may_pass(t):
        errors.append(f"{where}.red_test: a red task writes a test that fails, and every one here is marked expect: pass; make it a "
                      "green task")
    if isinstance(t.get("id"), str) and not any(_closes(o, t, order) for o in tasks if isinstance(o, dict)):
        errors.append(f"{where}.goal: nothing makes this red test pass: a green task must wait for it (after) and list "
                      f"{', '.join(sorted(_red_files(t))) or 'its test files'} in protected")
    return errors


def _suite_errors(where: str, t: dict[str, Any], tasks: list[Any], order: _Order) -> list[str]:
    """A green task whose done_when would also run another task's red test, before the task that makes it pass, could
    never finish: which tests are there when it starts depends on what else has finished."""
    from . import goals

    if t.get("goal") != "green" or not isinstance(t.get("id"), str) or not isinstance(t.get("done_when"), str):
        return []
    try:
        argv = shlex.split(t["done_when"])
    except ValueError:
        return []
    if argv[:1] != ["pytest"] and not goals.named_paths(argv):
        return []
    named = {posixpath.normpath(argv[i].split("::", 1)[0]).casefold() for i in goals.named_paths(argv)}
    mine = {t["id"], *order.before(t["id"])}
    errors = []
    for red in tasks:
        if not isinstance(red, dict) or red.get("goal") != "red" or not isinstance(red.get("id"), str):
            continue
        if t["id"] in order.before(red["id"]) or (named and "." not in named
                                                  and not any(_overlaps(f, named) for f in _red_files(red))):
            continue
        if not any(isinstance(o, dict) and o.get("id") in mine and _closes(o, red, order) for o in tasks):
            errors.append(f"{where}.done_when: {t['done_when']!r} also runs {red['id']}'s red test, which fails until "
                          "another task makes it pass; name this task's own tests, e.g. pytest -q tests/test_x.py")
    return errors


RED_TEST_EXAMPLE = '["tests/test_x.py::test_name"]'
PASS_EXAMPLE = "{test: tests/test_x.py::test_name, expect: pass, reason: why it passes before the change}"
EXPECT_KEYS = {"test", "expect", "reason"}


def must_fail(t: dict[str, Any]) -> list[str]:
    """A task's red tests: the ones that have to fail before the change. ★ That's every one, unless the plan says otherwise."""
    return [r for r in t.get("red_test") or [] if isinstance(r, str)] if isinstance(t.get("red_test"), list) else []


def may_pass(t: dict[str, Any]) -> list[tuple[str, str]]:
    """The tests the plan says pass from the start, each with its reason (commit 23.0). Nothing shows that they can fail, and both
    the plan and the merge say so."""
    return [(str(r["test"]).strip(), str(r.get("reason") or "").strip()) for r in t.get("red_test") or []
            if isinstance(r, dict) and isinstance(r.get("test"), str)] if isinstance(t.get("red_test"), list) else []


def named_tests(t: dict[str, Any]) -> list[str]:
    return [*must_fail(t), *(ref for ref, _ in may_pass(t))]


def _check_errors(where: str, t: dict[str, Any], commands: _Commands) -> list[str]:
    """★ A task's red tests are run together, by one check that says which tests ran (commit 26a). Without one, nobody could see them fail first."""
    refs = [r for r in named_tests(t) if r.split("::", 1)[0].endswith(".py") or roles.is_test_file(r.split("::", 1)[0])]
    config = commands.get()
    if config is None or not refs:
        return []
    web = [r for r in refs if checks.is_web_test(r.split("::", 1)[0])]
    if web and len(web) < len(refs):
        return [f"{where}.red_test: a task's red tests are run together, so the Python ones and the page's go in tasks of their own"]
    if checks.running(refs, config.tests) is None and (web or not config.has_python):
        return [f"{where}.red_test: no check of this project runs {', '.join(refs)}. The project's test checks: "
                f"{', '.join(f'{c.name} (`{chr(32).join(c.argv)}`, on {chr(44).join(c.covers)})' for c in config.tests) or 'none yet'}. Bring one with the plan: "
                "packages and checks in its frontmatter, or pytest in packages for Python"]
    return []


def _red_test_errors(session: Session, where: str, raw: Any, creators: set[str]) -> list[str]:
    """★ red_test is a non-empty list of `path.py` or `path.py::node` (commit 12c): nothing parses paths out of
    prose any more, so `[tool.pytest.ini_options]` in a sentence can never become a file."""
    if isinstance(raw, str):
        return [f"{where}.red_test: is text, and it must now be a list of the red tests, each path.py or "
                f"path.py::test_name, e.g. {RED_TEST_EXAMPLE}; put any explanation in red_test_note"]
    if not isinstance(raw, list) or not raw:
        return [f"{where}.red_test: must be a non-empty list of the red tests, each path.py or path.py::test_name, "
                f"e.g. {RED_TEST_EXAMPLE}"]
    repo = os.path.realpath(session.active_repo)
    errors: list[str] = []
    named: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            if set(item) != EXPECT_KEYS or item["expect"] != "pass" or not isinstance(item["test"], str) \
                    or not isinstance(item["reason"], str) or not _one_line(item["reason"]):
                errors.append(f"{where}.red_test: {item!r} must be a test that fails first (path.py::test_name), or one that passes from "
                              f"the start, with a one-line reason: {PASS_EXAMPLE}")
                continue
            item = item["test"]
        if isinstance(item, str) and item.strip() in named:
            errors.append(f"{where}.red_test: {item!r} is there twice")
            continue
        named.append(item.strip() if isinstance(item, str) else "")
        if not isinstance(item, str) or not item.strip() or "\n" in item:
            errors.append(f"{where}.red_test: {item!r} must be one path.py or path.py::test_name")
            continue
        path, sep, node = item.strip().partition("::")
        norm = posixpath.normpath(path)
        parts = norm.split("/")
        if sep and not node.strip():
            errors.append(f"{where}.red_test: {item!r} has '::' but no test name after it")
        elif os.path.isabs(path) or path.startswith("~"):
            errors.append(f"{where}.red_test: {item!r} must be relative to the repo root")
        elif not path.endswith(".py") and not checks.is_web_test(path):
            errors.append(f"{where}.red_test: {item!r} must name a .py test file (path.py or path.py::test_name), or a page's, "
                          "*.test.js or *.spec.ts and the like (path::name, or path::group > name)")
        elif norm != path or parts[0] == ".." or ".." in parts:
            errors.append(f"{where}.red_test: {item!r} must be a plain repo-relative path, with no '..' or './'")
        elif any(p.casefold() == ".git" for p in parts):
            errors.append(f"{where}.red_test: {item!r} is under .git")
        else:
            real = os.path.realpath(os.path.join(repo, norm))
            if real != repo and not real.startswith(repo + os.sep):
                errors.append(f"{where}.red_test: {item!r} escapes the repo (it resolves to {real})")
            elif not os.path.lexists(os.path.join(repo, norm)) and norm.casefold() not in creators:
                errors.append(f"{where}.red_test: {path!r} doesn't exist, and neither this task nor one it waits for "
                              "(after) lists it in files")
    return errors


def _norm_files(files: Any) -> set[str]:
    if not isinstance(files, list):
        return set()
    return {posixpath.normpath(f.strip()).casefold() for f in files if isinstance(f, str) and f.strip()}


def _created_earlier(path: str, earlier_files: set[str]) -> bool:
    """A protected path a task this one waits for creates: the file itself, or (for a folder) a file inside it."""
    norm = posixpath.normpath(path.rstrip("/")).casefold()
    return norm in earlier_files or any(f.startswith(norm + "/") for f in earlier_files)


def _protected_errors(session: Session, where: str, raw: Any, earlier_files: set[str] = frozenset()) -> list[str]:
    if not isinstance(raw, list):
        what = f"a string ({raw!r})" if isinstance(raw, str) else type(raw).__name__
        return [f"{where}.protected: must be a list of repo-relative paths, not {what}"]
    try:
        protected = normalize_protected(raw)
    except SessionError as e:
        return [f"{where}.protected: {e}"]
    return [f"{where}.protected: {p!r} doesn't exist in {session.active_repo} and no task this one waits "
            "for (after) lists it in files; a protected path must name a file or folder that's already there, or one "
            "such a task creates (add each path as its own list item)"
            for p in protected
            if not os.path.lexists(session.active_repo / p.rstrip("/")) and not _created_earlier(p, earlier_files)]


def _head_errors(fm: dict[str, Any]) -> list[str]:
    errors = []
    title, summary = fm.get("title"), fm.get("summary")
    if title is None:
        errors.append(f"title: missing; one line of at most {MAX_TITLE} characters, what the plan is called, e.g. "
                      "\"Add a div command\"")
    elif not isinstance(title, str) or not title.strip():
        errors.append("title: must be a non-empty string")
    elif "\n" in title.strip() or "\r" in title:
        errors.append("title: must be one line")
    elif len(title.strip()) > MAX_TITLE:
        errors.append(f"title: {len(title.strip())} characters; at most {MAX_TITLE}")
    if summary is None:
        errors.append(f"summary: missing; 1 to {MAX_SUMMARY} characters in plain language about what changes for "
                      "Mohamed, not how, e.g. \"You can divide two numbers from the CLI; dividing by zero says so.\"")
    elif not isinstance(summary, str) or not summary.strip():
        errors.append("summary: must be a non-empty string")
    elif len(summary.strip()) > MAX_SUMMARY:
        errors.append(f"summary: {len(summary.strip())} characters; at most {MAX_SUMMARY}")
    return errors


def head_ok(fm: dict[str, Any]) -> bool:
    return not _head_errors(fm)


def derived_title(slug: str) -> str:
    """``ruff-line-length`` → ``Ruff line length``: the title shown for a plan from before 16c."""
    words = re.sub(r"[-_]+", " ", str(slug)).strip()
    return (words[:1].upper() + words[1:]) if words else str(slug)


def derived_summary(body: str) -> str:
    """The first paragraph of ``## Context and non-obvious decisions``, as one line: the summary shown for a plan
    from before 16c."""
    lines = str(body or "").splitlines()
    at = next((i for i, line in enumerate(lines) if line.strip() == BODY_HEADING), None)
    para: list[str] = []
    for line in lines[at + 1:] if at is not None else []:
        if not line.strip() or line.startswith("#"):
            if para:
                break
            continue
        para.append(line.strip())
    return " ".join(para)


def with_head(title: str, summary: str, body: str) -> str:
    """The body with ``# <title>`` as its H1 and the summary as its first paragraph, whatever H1 and leading
    paragraph it had before the Context section (approval writes this; submit queues it already so)."""
    lines = str(body or "").strip().splitlines()
    at = next((i for i, line in enumerate(lines) if line.strip() == BODY_HEADING), len(lines))
    rest = "\n".join(lines[at:]).strip()
    return f"# {' '.join(title.split())}\n\n{summary.strip()}\n\n{rest}".rstrip()


def _body_errors(body: str) -> list[str]:
    lines = body.splitlines()
    at = next((i for i, line in enumerate(lines) if line.strip() == BODY_HEADING), None)
    if at is None:
        return [f"body: needs a '{BODY_HEADING}' section"]
    rest = "\n".join(line for line in lines[at + 1:]).strip()
    if not rest:
        return [f"body: '{BODY_HEADING}' is empty; say what Mohamed needs to know to approve the plan"]
    return []


def validate_plan(session: Session, text: str, *, daily_cap: float | None = None,
                  rel_path: str = "plans/plan.md") -> list[str]:
    """Every way ``text`` fails as a plan, all at once; [] if it's valid. Each error names its field."""
    raw, body = notes.split_frontmatter(text)
    if raw is None:
        return ["frontmatter: no '---'-delimited frontmatter block at the top of the plan"]
    fm, error = notes.load_frontmatter(raw)
    if error:
        return [f"frontmatter: {error}"]
    cap = default_cap(session) if daily_cap is None else daily_cap
    errors = notes.validate(fm, "plan", FOLDER)
    errors += _head_errors(fm)
    if "spec" in fm:
        errors += _spec_errors(session, fm["spec"])
    if ASKED in fm and not asked_of(fm):
        errors.append(f"{ASKED}: must be a list of what Mohamed wrote")
    errors += _decision_errors(session, fm.get("decisions"))
    wanted = needs.of(fm)
    if "packages" in fm or "checks" in fm:
        errors += needs.problems(fm, _Commands(session).get())
    errors += _task_errors(session, fm.get("tasks"), cap, wanted)
    if "supersedes" in fm:
        s = fm["supersedes"]
        if not (isinstance(s, str) and s.startswith("[[") and s.endswith("]]") and VERSIONED.fullmatch(s[2:-2])):
            errors.append(f"supersedes: {s!r} must be a wikilink to the previous version, e.g. \"[[my-plan-v1]]\"")
    errors += _body_errors(body)
    errors += [f"unseen: must be a list of lines, at most {MAX_UNSEEN} characters each"] if "unseen" in fm and not _lines_ok(fm["unseen"]) else []
    errors += sources.slipped_in(fm, body)
    # A plan made from his own words may have nothing to link to: a new project has no notes yet (commit 23e).
    errors += [f"links: {e}" for e in tools.link_errors(session, _plan_auth(session, rel_path), text) if not (asked_of(fm) and e.startswith("no links: "))]
    return errors


MAX_UNSEEN = 200


def _lines_ok(value: Any) -> bool:
    return isinstance(value, list) and all(_one_line(x) and len(x) <= MAX_UNSEEN for x in value)


# Versions ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Version:
    slug: str
    version: int
    rel_path: str
    id: str | None  # the queue proposal; None for a plan note written straight into plans/
    status: str  # the queue status, or the note's own status for a plan in the vault
    reason: str | None  # why it was rejected (or superseded)
    supersedes: str | None
    updated_at: str | None


def _fm_of(text: str) -> dict[str, Any]:
    raw, _ = notes.split_frontmatter(text)
    if raw is None:
        return {}
    fm, _ = notes.load_frontmatter(raw)
    return fm


def _parse_rel(rel_path: str) -> tuple[str, int] | None:
    m = PLAN_FILE.fullmatch(rel_path)
    return (m["slug"], int(m["n"])) if m else None


def is_plan(p: queue.Proposal, session: Session) -> bool:
    return p.vault == session.active and _parse_rel(p.rel_path) is not None


def versions(session: Session, slug: str) -> list[Version]:
    """Every version of ``slug`` in the active project, oldest first: from the queue, and any in plans/."""
    return every_version(session, slug).get(slug, [])


def every_version(session: Session, only: str | None = None) -> dict[str, list[Version]]:
    """Every plan in the active project, by slug, each with its versions, oldest first."""
    found: dict[str, dict[int, Version]] = {}
    for p in queue.select(vault=session.active):
        parsed = _parse_rel(p.rel_path)
        if parsed is None or (only is not None and parsed[0] != only):
            continue
        slug, n = parsed
        out = found.setdefault(slug, {})
        if n in out:  # versions are numbered past every record, so this is only a hand-made duplicate
            continue
        sup = _fm_of(p.content).get("supersedes")
        out[n] = Version(slug, n, p.rel_path, p.id, p.status, p.status_reason,
                         sup if isinstance(sup, str) else None, p.updated_at)
    folder = session.active_vault / FOLDER
    if folder.is_dir():
        for path in sorted(folder.glob("*.md")):
            parsed = _parse_rel(f"{FOLDER}/{path.name}")
            if parsed is None or (only is not None and parsed[0] != only) or parsed[1] in found.setdefault(parsed[0], {}):
                continue
            slug, out = parsed[0], found[parsed[0]]
            fm = _fm_of(path.read_text("utf-8", errors="replace"))
            sup = fm.get("supersedes")
            out[parsed[1]] = Version(slug, parsed[1], f"{FOLDER}/{path.name}", None,
                                     str(fm.get("status", "unknown")), None,
                                     sup if isinstance(sup, str) else None, None)
    return {s: [out[n] for n in sorted(out)] for s, out in sorted(found.items())}


def resolve(session: Session, plan_ref: str) -> tuple[str, Version]:
    """(slug, version) for a proposal id, a slug (its latest version), ``<slug>-v<N>``, or ``plans/<slug>-v<N>.md``."""
    if not isinstance(plan_ref, str) or not plan_ref.strip():
        raise PlanError("plan_ref must name a plan: its proposal id, its slug, or <slug>-v<N>")
    ref = plan_ref.strip()
    if ref.startswith("[[") and ref.endswith("]]"):
        ref = ref[2:-2]
    if ref.startswith(f"{session.active}:"):
        ref = ref.split(":", 1)[1]
    try:
        p = queue.get(ref)
    except queue.UnknownProposal:
        p = None
    if p is not None:
        parsed = _parse_rel(p.rel_path)
        if parsed is None or p.vault != session.active:
            raise PlanError(f"proposal {ref} is {p.vault}:{p.rel_path}, not a plan in {session.active}")
        slug, n = parsed
    else:
        name = ref.removeprefix(f"{FOLDER}/").removesuffix(".md")
        m = VERSIONED.fullmatch(name)
        slug, n = (m["slug"], int(m["n"])) if m else (name, None)
    chain = versions(session, slug)
    if not chain:
        raise PlanError(f"no plan {slug!r} in {session.active}; list_plans shows the plans there")
    if n is None:
        return slug, chain[-1]
    found = next((v for v in chain if v.version == n), None)
    if found is None:
        raise PlanError(f"plan {slug!r} has no v{n} (it has {', '.join(f'v{v.version}' for v in chain)})")
    return slug, found


# Submitting and revising ---------------------------------------------------------------------

@dataclass(frozen=True)
class Submitted:
    proposal: queue.Proposal
    slug: str
    version: int
    superseded: str | None = None  # the previous version's id, if it was marked superseded
    templated: tuple[str, ...] = ()  # what Mohamed reads made from the task list instead, and why (commit 23d)


def asked_of(fm: dict[str, Any]) -> list[str]:
    """What Mohamed wrote, to the letter, or []."""
    said = fm.get(ASKED)
    return said if isinstance(said, list) and all(isinstance(s, str) and s.strip() for s in said) else []


def _rests(fm: dict[str, Any]) -> str:
    """What a suggestion may rest on besides precedent and files: the spec note, or his own words."""
    return str(fm.get("spec") or "") or (ASKED if asked_of(fm) else "")


def _slug_errors(slug: Any) -> list[str]:
    if not isinstance(slug, str) or not PROJECT_NAME.fullmatch(slug) or len(slug) > MAX_SLUG:
        return [f"slug: {slug!r} must be letters, digits, '-' or '_', starting with a letter or digit, at most "
                f"{MAX_SLUG} characters"]
    if VERSIONED.fullmatch(slug):
        return [f"slug: {slug!r} mustn't end in -v<N>; the server adds the version"]
    return []


def _frontmatter_errors(frontmatter: Any) -> list[str]:
    if not isinstance(frontmatter, dict):
        return [f"frontmatter: must be a mapping of keys to values, not {type(frontmatter).__name__}"]
    errors = []
    for key in frontmatter:
        if key in SERVER_KEYS:
            errors.append(f"frontmatter.{key}: set by the server, never by you; leave it out")
        elif key not in CLAUDE_KEYS:
            errors.append(f"frontmatter.{key}: unknown key; a plan's frontmatter takes {', '.join(CLAUDE_KEYS)}")
    return errors


def build(session: Session, slug: str, version: int, frontmatter: dict[str, Any], body: str, source: str,
          supersedes: str | None = None, today: dt.date | None = None,
          context_used: list[dict[str, Any]] | None = None,
          refused_reads: list[dict[str, Any]] | None = None, asked: list[str] | None = None) -> str:
    """The plan note's text: the server's keys around Claude's, then the body under its heading."""
    given = {k: v for k, v in frontmatter.items() if k in CLAUDE_KEYS}
    related = given.get("related", [])
    spec = given.get("spec")
    if isinstance(related, list) and isinstance(spec, str) and not _spec_errors(session, spec) \
            and spec.strip() not in related:
        related = [spec.strip(), *related]  # the plan links its spec, so it shows in the spec's backlinks
    fm: dict[str, Any] = {
        "type": "plan",
        "status": "proposed",
        "created": (today or dt.date.today()).isoformat(),
        "related": related,
        "shared_refs": given.get("shared_refs", []),
        "project_refs": given.get("project_refs", []),
        "source": source,
    }
    if supersedes is not None:
        fm["supersedes"] = supersedes
    if asked:  # ★ set by the server from what he typed, never by Claude
        fm[ASKED] = list(asked)
    for key in (*HEAD_KEYS, *SCHEMA["extra"]["plan"], *PLAIN_KEYS, "packages", "checks"):
        if key in given:
            fm[key] = given[key].strip() if key in HEAD_KEYS and isinstance(given[key], str) else given[key]
    if context_used is not None:  # ★ set by the server from its read log, never by Claude
        fm["context_used"] = context_used
    if refused_reads:  # ★ server-set too: reads refused in the window, kept apart from what was read
        fm["refused_reads"] = refused_reads
    text = body.strip() if isinstance(body, str) else ""
    if not any(line.strip() == BODY_HEADING for line in text.splitlines()):
        text = f"{BODY_HEADING}\n\n{text}".rstrip()
    dumped = yaml.safe_dump(fm, sort_keys=False, default_flow_style=None, allow_unicode=True, width=1000)
    if head_ok(fm):  # commit 16c: the title is the H1 and the summary the first paragraph
        return f"---\n{dumped}---\n\n{with_head(fm['title'], fm['summary'], text)}\n"
    return f"---\n{dumped}---\n\n# {slug} v{version}\n\n{text}\n"


def _queue_plan(session: Session, slug: str, version: int, text: str, source: str, summary: str,
                supersede: str | None) -> queue.Proposal:
    rel = f"{FOLDER}/{slug}-v{version}.md"
    auth = authorize(session.active_vault / rel, Op.WRITE_PLAN, session)  # rule 5: plans/ only
    repo_for(session.registry, session.active)
    if not auth.path.parent.is_dir():
        raise ProposalError(f"{session.active}:{FOLDER}/ doesn't exist")
    if os.path.lexists(auth.path):
        raise ProposalError(f"{session.active}:{rel} already exists")
    tools._check_size(text)
    return queue.insert(vault=session.active, rel_path=auth.rel, kind="create", content=text, source=source,
                        summary=tools._check_summary(summary), supersede=supersede)


def read_before_plan_errors(session: Session, tasks: Any, read: set[str]) -> list[str]:
    """★ A plan can't change a file nobody read (commit 13): every task's files entry that exists on main (the
    checkout's HEAD) must have been read in the read window. A directory read covers its files; a file a task
    creates (absent from HEAD) is exempt."""
    from .context import covered

    if not isinstance(tasks, list):
        return []
    try:
        head = {p for p in git(session.active_repo, "ls-tree", "-r", "-z", "--name-only", "HEAD").split("\0") if p}
    except Exception:  # noqa: BLE001 - a repo with no commit yet: nothing exists on main
        head = set()
    errors = []
    for i, t in enumerate(tasks, 1):
        if not isinstance(t, dict) or not isinstance(t.get("files"), list):
            continue
        tid = t.get("id")
        where = f"tasks[{tid}]" if isinstance(tid, str) and TASK_ID.fullmatch(tid) else f"tasks[#{i}]"
        for j, f in enumerate(t["files"]):
            if not isinstance(f, str) or not f.strip():
                continue
            rel = posixpath.normpath(f.strip())
            under = sorted(p for p in head if p.startswith(rel.rstrip("/") + "/"))
            if rel in head:
                if not covered(rel, read):
                    errors.append(f"{where}.files[{j}]: {rel} exists and hasn't been read in this session — read it "
                                  "before planning")
            elif under:
                unread = [p for p in under if not covered(p, read)]
                if unread:
                    more = f" and {len(unread) - 5} more" if len(unread) > 5 else ""
                    errors.append(f"{where}.files[{j}]: {rel}/ exists, and {len(unread)} of its files haven't been read "
                                  f"in this session ({', '.join(unread[:5])}{more}) — read them before planning")
    return errors


def _plain_errors(session: Session, slug: Any, fm: dict[str, Any], rests: str, asked: list[str]) -> tuple[list[str], tuple[str, ...]]:
    """★ (what sends it back, what was taken as it is): what Mohamed couldn't read (commit 23d). Claude is told; the second time the plan is taken as it is, and what fails is
    worded from the task list when it's shown (``app.plainplan``), so a plan always reaches him."""
    found = plain.plan_problems(fm, lambda basis: basis_of(session, basis, rests)[1], beginning.nothing_yet(context.tracked(session.active_repo)))
    found += [f"tasks[{tid}].source: {'; '.join(why)}" for tid, why in sources.problems(session, fm, asked).items()]
    waits = {p.id for p in idea.points(session.active, idea.WAITS) if p.kind != idea.LATER}
    found += [f"choices[{n}].settles: {c['settles']!r} isn't something his idea leaves open; the briefing has their ids" for n, c in enumerate(_listed(fm.get("choices")), 1)
              if isinstance(c, dict) and c.get("settles") is not None and str(c["settles"]) not in waits]
    if found and plain.failed(f"plan {session.active}:{slug}", len(found)) < plain.TRIES:
        return found, ()
    return [], tuple(found)


def basis_of(session: Session, basis: Any, spec: Any = None) -> tuple[str, str]:
    """★ (what a suggestion rests on, why it can't): the reference of a note, or ``file:<path>``. Only something Mohamed can
    check: an accepted decision or shared practice, what he asked for (the plan's spec), or a file of the project."""
    text = str(basis or "").strip()
    if text.startswith("file:"):
        try:
            return f"file:{tools.read_code(session, text[5:].strip()).path}", ""
        except (tools.ReadError, ProposalError, PolicyError, OSError, ValueError, tools.RefError) as e:
            return "", f"{text[5:].strip()!r} can't be read: {e}"
    if isinstance(spec, str) and spec.strip() and text == spec.strip() and not _spec_errors(session, spec):
        return f"{session.active}:{tools.resolve_ref(session, text).rel_path}", ""
    if text == ASKED == spec:
        return f"{ASKED}:", ""
    verdict = gate.check_basis(session, "interface", "a suggestion", text if text.startswith("[[") else "nothing")
    if isinstance(verdict, gate.OK):
        return verdict.ref, ""
    return "", "it has to be a \"[[wikilink]]\" to a decision or shared practice he accepted, " + ("\"asked\" when his own words say it" if spec == ASKED else "the plan's spec") + ", or \"file:<path>\"; leave suggested out if there's none"


@dataclass(frozen=True)
class _Checked:
    slug: str
    version: int
    text: str
    supersede: str | None
    templated: tuple[str, ...]


def _checked_new(session: Session, source: str, slug: str, frontmatter: Any, body: Any, daily_cap: float | None, context_used: Any,
                 read_paths: set[str] | None, refused_reads: Any, plain_words: bool, asked: list[str] | None) -> _Checked:
    tools._check_source(source)
    errors = _slug_errors(slug) + _frontmatter_errors(frontmatter)
    if not _slug_errors(slug):
        existing = versions(session, slug)
        if existing:
            latest = existing[-1]
            errors.append(f"slug: plan {slug!r} already exists (v{latest.version} is {latest.status}); change it "
                          "with revise_plan, or pick another slug")
    taken = _check(session, slug if isinstance(slug, str) else "plan", 1, frontmatter, body, source, None, errors, daily_cap, context_used,
                   read_paths, refused_reads, plain_words, asked)
    return _Checked(slug, 1, taken[0], None, taken[1])


def _checked_next(session: Session, source: str, plan_ref: str, frontmatter: Any, body: Any, daily_cap: float | None, context_used: Any,
                  read_paths: set[str] | None, refused_reads: Any, plain_words: bool, asked: list[str] | None) -> _Checked:
    tools._check_source(source)
    slug, named = resolve(session, plan_ref)
    latest = versions(session, slug)[-1]
    if named.version != latest.version:
        raise PlanError(f"{slug} v{named.version} isn't the latest version; revise v{latest.version} "
                        f"({latest.status}) instead")
    if latest.status == "applying":
        raise PlanError(f"{slug} v{latest.version} is being applied right now; try again")
    if asked is None:  # ★ a plan made from his own words keeps them, whoever writes the next version
        asked = asked_of(_fm_of(_text_of(session, latest))) or None
    text, taken = _check(session, slug, latest.version + 1, frontmatter, body, source, f"[[{slug}-v{latest.version}]]", _frontmatter_errors(frontmatter),
                         daily_cap, context_used, read_paths, refused_reads, plain_words, asked)
    return _Checked(slug, latest.version + 1, text, latest.id if latest.id is not None and latest.status == "pending" else None, taken)


def _text_of(session: Session, v: Version) -> str:
    return queue.get(v.id).content if v.id else (session.active_vault / v.rel_path).read_text("utf-8", errors="replace")


def _check(session: Session, slug: str, n: int, frontmatter: Any, body: Any, source: str, supersedes: str | None, errors: list[str],
           daily_cap: float | None, context_used: Any, read_paths: set[str] | None, refused_reads: Any, plain_words: bool,
           asked: list[str] | None) -> tuple[str, tuple[str, ...]]:
    """(the plan's text, what he reads made from the task list instead), or PlanInvalid with every error at once."""
    if not isinstance(body, str):
        errors.append("body: must be markdown text")
    fm = frontmatter if isinstance(frontmatter, dict) else {}
    text = build(session, slug, n, fm, body if isinstance(body, str) else "", source, supersedes=supersedes,
                 context_used=context_used, refused_reads=refused_reads, asked=asked)
    errors += validate_plan(session, text, daily_cap=daily_cap)
    if read_paths is not None:
        errors += read_before_plan_errors(session, fm.get("tasks"), read_paths)
    again, taken = _plain_errors(session, slug, fm, _rests({**fm, ASKED: asked or []}), asked or []) if plain_words else ([], ())
    errors += again
    if taken and not errors and (his := sources.ask_him(session, fm, asked or [])) is not fm:  # ★ what has no source is his to choose, and never just there
        text = build(session, slug, n, his, body, source, supersedes=supersedes, context_used=context_used, refused_reads=refused_reads, asked=asked)
        errors += validate_plan(session, text, daily_cap=daily_cap)
    if errors:
        raise PlanInvalid(f"{session.active}:{FOLDER}/{slug}-v{n}.md", errors)
    return text, taken


def check(session: Session, slug: str, frontmatter: Any, body: Any, daily_cap: float | None = None, *, plan_ref: str | None = None,
          read_paths: set[str] | None = None, asked: list[str] | None = None) -> str:
    """★ The plan's text as it would be queued, after every check a submitted plan gets, and nothing is queued (commit 23e). ``plan_ref``: the
    plan it's the next version of. Raises PlanInvalid like ``submit``."""
    if plan_ref:
        return _checked_next(session, "claude", plan_ref, frontmatter, body, daily_cap, None, read_paths, None, True, asked).text
    return _checked_new(session, "claude", slug, frontmatter, body, daily_cap, None, read_paths, None, True, asked).text


def check_version(session: Session, plan_ref: str, frontmatter: Any, body: Any) -> str:
    """What the next version of a plan would be, after every check, when only the way of working changes (commit 25c). Nothing is queued."""
    return _checked_next(session, "deepseek", plan_ref, frontmatter, body, None, None, None, None, False, None).text


@activity.recorded("submit_plan", lambda s, source, slug, *a, **k: ("plan", slug))
def submit(session: Session, source: str, slug: str, frontmatter: Any, body: Any,
           daily_cap: float | None = None, *, context_used: list[dict[str, Any]] | None = None,
           read_paths: set[str] | None = None,
           refused_reads: list[dict[str, Any]] | None = None, plain_words: bool = False, asked: list[str] | None = None) -> Submitted:
    """Validate a new plan in full and queue it as plans/<slug>-v1.md. Raises PlanInvalid with every error, queuing
    nothing. daedalus-mcp passes ``context_used``, ``read_paths`` and ``refused_reads`` from its read log: the first
    and last are written into the plan, the second is what the read-before-plan rule checks against. ``asked``: his own words."""
    return _queued(session, source, _checked_new(session, source, slug, frontmatter, body, daily_cap, context_used, read_paths, refused_reads,
                                                 plain_words, asked))


@activity.recorded("revise_plan", lambda s, source, plan_ref, *a, **k: ("plan", plan_ref))
def revise(session: Session, source: str, plan_ref: str, frontmatter: Any, body: Any,
           daily_cap: float | None = None, *, context_used: list[dict[str, Any]] | None = None,
           read_paths: set[str] | None = None,
           refused_reads: list[dict[str, Any]] | None = None, plain_words: bool = False, asked: list[str] | None = None) -> Submitted:
    """Queue plans/<slug>-v<N+1>.md superseding v<N>, the latest; v<N> is marked superseded if still pending."""
    return _queued(session, source, _checked_next(session, source, plan_ref, frontmatter, body, daily_cap, context_used, read_paths, refused_reads,
                                                  plain_words, asked))


def _queued(session: Session, source: str, c: _Checked) -> Submitted:
    p = _queue_plan(session, c.slug, c.version, c.text, source, f"plan: {c.slug} v{c.version}", c.supersede)
    plain.settled(f"plan {session.active}:{c.slug}", templated=len(c.templated))
    if c.version > 1:
        planning.came(session.active, c.slug, c.version)  # what he asked to change is in it
    return Submitted(proposal=p, slug=c.slug, version=c.version, superseded=c.supersede, templated=c.templated)


# Reading plans -------------------------------------------------------------------------------

@dataclass(frozen=True)
class DecisionView:
    category: str
    choice: str
    basis: str
    consequences: str | None = None
    note: str = ""  # the decision note approval wrote for a new one

    @property
    def is_new(self) -> bool:
        return self.basis.strip() == "new"


@dataclass(frozen=True)
class TaskView:
    id: str
    summary: str
    files: tuple[str, ...]
    red_test: tuple[str, ...]
    done_when: str
    max_iterations: Any
    budget_usd: Any
    protected: tuple[str, ...]
    red_test_note: str | None = None
    agent: str = ""  # these three are empty for a plan from before commit 18b
    after: tuple[str, ...] = ()
    goal: str = ""
    may_pass: tuple[tuple[str, str], ...] = ()  # the tests that pass from the start, with the plan's reason
    adds: str = ""  # commit 23d: what there will be, in plain words, as Claude wrote it; app.plainplan checks it before it's shown
    source: tuple[str, ...] = ()  # commit 26c: where that comes from, as core.sources reads it


@dataclass(frozen=True)
class PlanView:
    slug: str
    version: int
    spec: str
    supersedes: str | None
    decisions: tuple[DecisionView, ...]
    tasks: tuple[TaskView, ...]
    body: str  # everything after the title heading
    context_used: tuple[dict[str, Any], ...] = ()  # set by the server: what Claude read in its window
    refused_reads: tuple[dict[str, Any], ...] = ()  # set by the server: reads refused in that window
    title: str = ""  # commit 16c: the plan's title, or one derived from the slug for a plan from before 16c
    summary: str = ""  # its summary, or the first paragraph of Context for a plan from before 16c
    derived: bool = False  # the title and summary were derived: the plan has none of its own
    choices: tuple[dict[str, Any], ...] = ()  # these three as Claude wrote them (commit 23d)
    leaves_alone: str = ""
    not_included: tuple[str, ...] = ()
    asked: tuple[str, ...] = ()  # what Mohamed wrote, to the letter (commit 23e)
    needs: needs.Needs = needs.Needs()  # the packages and checks it brings (commit 26a)
    unseen: tuple[str, ...] = ()  # these two as Claude wrote them (commit 26c)
    ideas: tuple[str, ...] = ()

    @property
    def rests(self) -> str:
        return self.spec or (ASKED if self.asked else "")


def _strs(value: Any) -> tuple[str, ...]:
    return tuple(str(v) for v in value) if isinstance(value, list) else ((str(value),) if value else ())


def view(text: str, rel_path: str) -> PlanView:
    """A lenient reading of a plan's text, for display; validation is validate_plan's job."""
    raw, body = notes.split_frontmatter(text)
    fm = notes.load_frontmatter(raw)[0] if raw is not None else {}
    slug, n = _parse_rel(rel_path) or (rel_path, 0)
    decisions = tuple(DecisionView(str(d.get("category", "")), str(d.get("choice", "")), str(d.get("basis", "")),
                                   d["consequences"].strip() if isinstance(d.get("consequences"), str) else None,
                                   str(d.get("note") or ""))
                      for d in fm.get("decisions") or [] if isinstance(d, dict))
    tasks = tuple(TaskView(str(t.get("id", "?")), str(t.get("summary", "")), _strs(t.get("files")),
                           tuple(must_fail(t)) if isinstance(t.get("red_test"), list) else _strs(t.get("red_test")),
                           str(t.get("done_when", "")), t.get("max_iterations"),
                           t.get("budget_usd"), _strs(t.get("protected")),
                           t["red_test_note"] if isinstance(t.get("red_test_note"), str) else None,
                           str(t.get("agent", "")), _strs(t.get("after")), str(t.get("goal", "")), tuple(may_pass(t)), str(t.get("adds") or ""),
                           _strs(t.get("source")))
                  for t in fm.get("tasks") or [] if isinstance(t, dict))
    lines = body.strip().splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    sup = fm.get("supersedes")
    used = tuple(u for u in fm.get("context_used") or [] if isinstance(u, dict))
    refused = tuple(u for u in fm.get("refused_reads") or [] if isinstance(u, dict))
    rest = "\n".join(lines).strip()
    if head_ok(fm):
        title, summary, derived = " ".join(fm["title"].split()), fm["summary"].strip(), False
    else:  # ★ a plan from before 16c (or a broken one): derived for display, the note left as it is
        title, summary, derived = derived_title(slug), derived_summary(rest), True
    return PlanView(slug, n, str(fm.get("spec", "")), sup if isinstance(sup, str) else None, decisions, tasks,
                    rest, used, refused, title, summary, derived, tuple(c for c in _listed(fm.get("choices")) if isinstance(c, dict)),
                    str(fm.get("leaves_alone") or ""), tuple(str(x) for x in _listed(fm.get("not_included"))), tuple(asked_of(fm)), needs.of(fm),
                    tuple(str(x) for x in _listed(fm.get("unseen"))), tuple(str(x) for x in _listed(fm.get("ideas"))))


def _listed(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _version_dict(v: Version) -> dict[str, Any]:
    return {"version": v.version, "id": v.id, "rel_path": v.rel_path, "status": v.status, "reason": v.reason,
            "supersedes": v.supersedes, "updated_at": v.updated_at}


@activity.recorded("plan_status", lambda s, plan_ref: ("plan", plan_ref))
def status(session: Session, plan_ref: str) -> dict[str, Any]:
    """The named version's status, its rejection reason if any, and the whole version chain."""
    slug, v = resolve(session, plan_ref)
    chain = versions(session, slug)
    latest = chain[-1]
    return {
        "slug": slug, "version": v.version, "id": v.id, "rel_path": v.rel_path, "status": v.status,
        "rejection_reason": v.reason if v.status == "rejected" else None,
        "latest_version": latest.version, "latest_status": latest.status,
        "chain": [_version_dict(c) for c in chain],
        "run": planruns.summary_for(session.active, v.id) if v.status == "applied" else None,
        "allowed_commands": context.allowed_commands(session), "agents": roles.summary(session),
        **({"mohamed_asked_to_change": asked[0].words} if (asked := planning.waiting(session.active, f"{slug}-v{v.version}")) else {}),
        **context.questions_waiting(session),
    }


def summary_of(p: queue.Proposal) -> dict[str, Any]:
    pv = view(p.content, p.rel_path)
    return {
        "id": p.id, "slug": pv.slug, "version": pv.version, "rel_path": p.rel_path, "status": p.status,
        "source": p.source, "spec": pv.spec, "tasks": len(pv.tasks),
        "decisions": [{"category": d.category, "choice": d.choice, "basis": d.basis,
                       "marked": "NEW" if d.is_new else "cited"} for d in pv.decisions],
    }


@activity.recorded("list_plans", lambda s: ("folder", f"{s.active}:plans/"))
def list_plans(session: Session) -> dict[str, Any]:
    """Pending and approved plans in the active project, plus rejected ones not yet revised."""
    pending, rejected = [], []
    latest_by_slug: dict[str, int] = {}
    records = [p for p in queue.select(vault=session.active) if _parse_rel(p.rel_path) is not None]
    for p in records:
        slug, n = _parse_rel(p.rel_path)
        latest_by_slug[slug] = max(latest_by_slug.get(slug, 0), n)
    for p in records:
        slug, n = _parse_rel(p.rel_path)
        if p.status == "pending":
            entry = summary_of(p)
            entry["chain"] = [_version_dict(v) for v in versions(session, slug)]
            pending.append(entry)
        elif p.status == "rejected" and n == latest_by_slug[slug]:
            rejected.append({**summary_of(p), "rejection_reason": p.status_reason})
    approved = []
    applied = {p.rel_path: p.id for p in records if p.status == "applied"}
    for e in tools.list_notes(session, folder=FOLDER, type="plan", status="accepted"):
        if e.vault != session.active:
            continue
        parsed = _parse_rel(e.rel_path)
        pid = applied.get(e.rel_path)
        approved.append({"rel_path": e.rel_path, "slug": parsed[0] if parsed else e.rel_path,
                         "version": parsed[1] if parsed else None, "id": pid,
                         "run": planruns.summary_for(session.active, pid)})
    return {"project": session.active, "pending": pending, "approved": approved, "rejected": rejected, **planning.for_claude(session)}


# Approving (commit 12) -----------------------------------------------------------------------

DECISION_STEM_MAX = 48
DECISION_TITLE_MAX = 90


@dataclass(frozen=True)
class NewDecision:
    index: int  # 1-based, as validate_plan numbers decisions
    category: str
    choice: str
    stem: str
    rel_path: str
    text: str


@dataclass(frozen=True)
class Prepared:
    """Everything approval will write, worked out (and checked) before anything is written."""

    proposal: queue.Proposal
    slug: str
    version: int
    view: PlanView
    plan_text: str  # the accepted plan note
    decisions: tuple[NewDecision, ...]


@dataclass(frozen=True)
class Approved:
    proposal: queue.Proposal
    slug: str
    version: int
    plan_ref: str
    decision_refs: tuple[str, ...]
    commit_sha: str


STEM_STOP_WORDS = frozenset("a an and as at by for in into is it of on or the to when with".split())


def decision_stem(category: str, choice: str) -> str:
    """``<category>-<slugified choice>``: cut at a word, at most 48 characters, with trailing stop words dropped
    (so a stem never ends in -as or -it). The collision suffix comes after this."""
    words: list[str] = []
    size = len(category)
    for word in re.findall(r"[a-z0-9]+", choice.lower()):
        if size + 1 + len(word) > DECISION_STEM_MAX:
            break
        words.append(word)
        size += 1 + len(word)
    while words and words[-1] in STEM_STOP_WORDS:
        words.pop()
    return "-".join([category.replace("_", "-"), *words])[:DECISION_STEM_MAX].rstrip("-")


def _stem_taken(session: Session, stem: str) -> bool:
    """True if a bare [[stem]] would already resolve to something the link resolver can see."""
    try:
        tools.resolve_ref(session, stem)
    except tools.AmbiguousRefError:
        return True
    except tools.RefError:
        return os.path.lexists(session.active_vault / "decisions" / f"{stem}.md")
    return True


def _free_stem(session: Session, base: str, used: set[str]) -> str:
    stem, n = base, 2
    while stem in used or _stem_taken(session, stem):
        suffix = f"-{n}"
        stem, n = base[:DECISION_STEM_MAX - len(suffix)].rstrip("-") + suffix, n + 1
    return stem


def _decision_template(session: Session) -> str:
    """The vault's own decision template (the one hand-written decisions start from), else the package's."""
    from .lifecycle import TEMPLATES

    for path in (session.active_vault / "templates" / "decision.md",
                 TEMPLATES / "project-vault" / "templates" / "decision.md"):
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise ProposalError("no decision template: neither the vault's templates/decision.md nor the package's exists")


def _fill_section(body: str, heading: str, text: str) -> str:
    """Put ``text`` right under ``## heading`` (added at the end if the template has no such section)."""
    m = re.search(rf"^## {re.escape(heading)}[ \t]*\n", body, re.M)
    if not m:
        return body.rstrip("\n") + f"\n\n## {heading}\n\n{text}\n"
    return body[: m.end()] + f"\n{text}\n" + body[m.end():]


@dataclass(frozen=True)
class Option:
    name: str
    good: str
    but: str
    changes_tasks: bool


@dataclass(frozen=True)
class Choice:
    """One choice of a plan as Mohamed sees it (commit 23d). ★ The first option is what the plan's tasks build."""

    decision: int  # the number of the new decision it settles
    question: str
    options: tuple[Option, ...]
    suggested: tuple[str, str] | None  # why the first one, and what that rests on; None without a basis that holds
    made: bool  # some of it was worded here, from the plan's decision
    settles: str = ""  # what his idea left open and this decides (commit 26c)


ONE_WAY = "The plan already decides this. Is it right?"
MAX_OPTIONS = 6  # he sees the three that differ most (app.compare)


def choices_of(session: Session, pv: PlanView) -> tuple[Choice, ...]:
    """★ One for every new decision in the plan, whatever Claude wrote or left out: nothing new is ever approved unseen. The page
    shows exactly these, and approval takes his picks by their numbers."""
    given = {c.get("decision"): c for c in reversed(pv.choices) if isinstance(c.get("decision"), int)}
    out = []
    for n, d in enumerate(pv.decisions, 1):
        if not d.is_new:
            continue
        c = given.get(n)
        raw = [o for o in _listed(c.get("options")) if isinstance(o, dict)] if c else []
        shaped = len(raw) > 1 and all(isinstance(o.get("changes_tasks"), bool) for o in raw) and not raw[0]["changes_tasks"]
        bad = plain.decision_problems(c.get("question"), "x", [{k: o.get(k) for k in ("name", "good", "but")} for o in raw]) if shaped and len(raw) <= MAX_OPTIONS else ["none"]
        if bad:  # ★ a choice is shown as it was written, or not at all: an option he reads one way can't be saved another way
            out.append(Choice(n, ONE_WAY, (Option(plain.made(d.choice, "option", "As the plan has it"),
                                                  plain.made(d.consequences, "good", "It's what the plan is built on."), "", False),), None, True, str((c or {}).get("settles") or "")))
            continue
        s = c.get("suggested")
        ref = basis_of(session, s.get("basis"), pv.rests)[0] if isinstance(s, dict) and plain.ok(s.get("why"), "reason") else ""
        out.append(Choice(n, c["question"].strip(), tuple(Option(o["name"].strip(), o["good"].strip(), o["but"].strip(), o["changes_tasks"]) for o in raw),
                          (s["why"].strip(), ref) if ref else None, False, str(c.get("settles") or "")))
    return tuple(out)


def picked(session: Session, pv: PlanView, picks: list[int] | None) -> list[tuple[Choice, Option]]:
    """★ His pick for each choice, or a refusal: every one is answered, by a number that's there. ★ None: he picked nothing, and nothing is picked
    for him (commit 26c)."""
    all_ = choices_of(session, pv)
    if not picks and all_:
        raise NotChosen(all_)
    picks = [] if picks is None else picks
    if len(picks) != len(all_):
        raise PlanError(f"the plan has {len(all_)} choice(s) for you, and {len(picks)} came: look at it again")
    if wrong := [n for n, (c, p) in enumerate(zip(all_, picks), 1) if isinstance(p, bool) or p not in range(1, len(c.options) + 1)]:
        raise PlanError(f"choice {wrong[0]} has no such option: look at the plan again")
    return [(c, c.options[p - 1]) for c, p in zip(all_, picks)]


class NotChosen(PlanError):
    """The plan has choices, and he hasn't made them."""

    def __init__(self, choices: tuple[Choice, ...]) -> None:
        self.questions = tuple(c.question for c in choices)
        said = "; ".join(f"{n}. {c.question} ({' / '.join(f'{m}: {o.name}' for m, o in enumerate(c.options, 1))})" for n, c in enumerate(choices, 1))
        super().__init__(f"you have to choose first, and nothing is chosen for you: {said}")


def _settled(session: Session, chosen: list[tuple[Choice, Option]], stems: dict[int, str]) -> None:
    """What his idea left open is decided now, by the note his pick wrote."""
    for c, _ in chosen:
        if c.settles and c.decision in stems:
            idea.settle(c.settles, f"[[decisions/{stems[c.decision]}]]")


def _with_picks(text: str, chosen: list[tuple[Choice, Option]]) -> str:
    """The plan with his picks in it: the decision is what he chose, and every task says so."""
    other = [(c, o) for c, o in chosen if o is not c.options[0]]
    if not other:
        return text
    raw, body = notes.split_frontmatter(text)
    fm, _ = notes.load_frontmatter(raw)
    for c, o in other:
        fm["decisions"][c.decision - 1].update(choice=o.name, consequences=_what_follows(c, o))
        for t in fm["tasks"]:
            t["summary"] = f"{str(t['summary']).rstrip('. ')}. Mohamed chose, for “{c.question}”: {o.name}"
    return f"---\n{yaml.safe_dump(fm, sort_keys=False, default_flow_style=None, allow_unicode=True, width=1000)}---\n{body}"


def _what_follows(c: Choice, o: Option) -> str:
    return f"{o.good} But: {o.but[:1].lower()}{o.but[1:]}" if o.but else o.good


def choose_otherwise(session: Session, change_id: str, picks: list[int], today: dt.date | None = None) -> tuple[queue.Proposal, tuple[str, ...]]:
    """★ He picked something that changes the tasks: his picks are saved as his decisions, in one commit, and this version can't run.
    It goes back to Claude, whose next one builds on them. (The rejected plan, the decisions' references.)"""
    from .apply import Change, apply_changes, reject
    from .vaultio import write_lock

    day = (today or dt.date.today()).isoformat()
    with write_lock():
        rec = queue.get(change_id)
        slug, n = _refuse_unless_approvable(session, rec)
        pv = view(rec.content, rec.rel_path)
        chosen, spec = picked(session, pv, picks), str(_fm_of(rec.content).get("spec", "")).strip()
        if not any(o.changes_tasks for _, o in chosen):
            raise PlanError("none of those picks changes the tasks, so the plan can be approved with them")
        used: set[str] = set()
        stems: dict[int, str] = {}
        changes, refs, said = [], [], []
        for c, o in chosen:
            d = pv.decisions[c.decision - 1]
            asked = o is not c.options[0]
            choice, then = (o.name, _what_follows(c, o)) if asked else (d.choice, d.consequences)
            stem = _free_stem(session, decision_stem(d.category, choice), used)
            used.add(stem)
            stems[c.decision] = stem
            text = decision_text(session, d.category, choice, None, spec, "human", day, then, (c.question, o.name) if len(c.options) > 1 else None)
            changes.append(Change(authorize(session.active_vault / f"decisions/{stem}.md", Op.USER_ACTION, session).path, text, None))
            refs.append(f"{session.active}:decisions/{stem}.md")
            said.append(f"{c.question} {choice.rstrip('.')} ([[{stem}]])")
        apply_changes(repo_for(session.registry, session.active), changes, f"Mohamed chose otherwise in {slug}-v{n}",
                      message=[f"Mohamed chose otherwise in {slug}-v{n}"])
        _settled(session, chosen, stems)
        why = "Mohamed picked something these tasks don't build. His choices are decisions now: " + "; ".join(said)
        done = reject(change_id, why)
        planning.ask(session.active, why, f"{slug}-v{n}", typed=False)
    return done, tuple(refs)


def decision_text(session: Session, category: str, choice: str, plan_stem: str | None, spec: str, source: str,
                  today: str, consequences: str | None = None, asked: tuple[str, str] | None = None) -> str:
    """A decision note from the vault's decision template, as if written by hand: accepted, and new in the plan. ``plan_stem`` None:
    he decided it before any version of the plan was approved, so there's no plan note to link. ★ ``asked``: the question he was asked and
    the option he picked, which are the note's title and its first line (commit 24a)."""
    from .accept import set_frontmatter
    from .titles import answer_line

    template = _decision_template(session)
    title = choice if len(choice) <= DECISION_TITLE_MAX else choice[: DECISION_TITLE_MAX - 1].rstrip() + "…"
    text = set_frontmatter(template, {"type": "decision", "status": "accepted", "created": today,
                                      "related": [*([f"[[{plan_stem}]]"] if plan_stem else []), *([spec] if spec else [])], "source": source,
                                      "category": category})
    raw, body = notes.split_frontmatter(text)
    head = text[: len(text) - len(body)]
    body = body.replace("{{title}}", f"{asked[0]}\n\n{answer_line(asked[1])}" if asked else title, 1).replace("{{date}}", today)
    where = f"New in [[{plan_stem}]], approved on {today}." if plan_stem else f"Chosen by Mohamed on {today}, while a plan waited for him."
    body = _fill_section(body, "Context", " ".join(filter(None, [where, f"Asked: {asked[0]}" if asked else "", f"Category: `{category}`.", f"Spec: {spec}." if spec else ""])))
    body = _fill_section(body, "Decision", choice)
    body = _fill_section(body, "Consequences", consequences or (f"Not stated in [[{plan_stem}]]." if plan_stem else "Not stated."))  # never blank
    return head + body


def context_links(session: Session, context_used: Any) -> dict[str, list[str]]:
    """The notes a plan was built from (its context_used), as links for its link keys: the active vault's in
    related, the shared vault's in shared_refs, a pulled project's in project_refs. Each is path-qualified, so it's
    never ambiguous; root files (CONTEXT.md, AGENTS.md) aren't link targets, and code paths are never links."""
    out: dict[str, list[str]] = {"related": [], "shared_refs": [], "project_refs": []}
    if not isinstance(context_used, list):
        return out
    for item in context_used:
        note = item.get("note") if isinstance(item, dict) else None
        if not isinstance(note, str) or ":" not in note:
            continue
        vault, _, rel = note.partition(":")
        if rel in schema.ROOT_FILES or not rel.casefold().endswith(".md"):
            continue
        key = "related" if vault == session.active else ("shared_refs" if vault == SHARED_NAME else "project_refs")
        link = f"[[{rel[:-3]}]]"
        if link not in out[key]:
            out[key].append(link)
    return out


def _accepted_plan_text(session: Session, text: str, notes_by_index: dict[int, str]) -> str:
    """The plan note as approval writes it: status accepted, each new decision linked to its note, and the notes
    in its context_used linked, so the graph shows what the plan was built from."""
    raw, body = notes.split_frontmatter(text)
    fm, _ = notes.load_frontmatter(raw)
    fm["status"] = "accepted"
    for i, stem in notes_by_index.items():
        fm["decisions"][i - 1]["note"] = f"[[{stem}]]"
    related = list(fm.get("related") or [])
    fm["related"] = related + [f"[[{stem}]]" for stem in notes_by_index.values() if f"[[{stem}]]" not in related]
    spec_target = str(fm.get("spec", "")).strip().removeprefix("[[").removesuffix("]]")
    for key, links in context_links(session, fm.get("context_used")).items():
        have = list(fm.get(key) or [])
        for link in links:
            # The spec is already in related by name: don't link it twice.
            if link not in have and not (key == "related" and link[2:-2].rsplit("/", 1)[-1] == spec_target):
                have.append(link)
        fm[key] = have
    dumped = yaml.safe_dump(fm, sort_keys=False, default_flow_style=None, allow_unicode=True, width=1000)
    body = with_head(fm["title"], fm["summary"], body)  # ★ commit 16c: the H1 and first paragraph, from the plan
    return f"---\n{dumped}---\n\n{body}\n"


def _refuse_unless_approvable(session: Session, rec: queue.Proposal) -> tuple[str, int]:
    parsed = _parse_rel(rec.rel_path)
    if rec.vault != session.active or parsed is None or rec.kind != "create":
        raise PlanError(f"proposal {rec.id} is {rec.kind} {rec.vault}:{rec.rel_path}, not a plan in "
                        f"{session.active}'s plans/")
    slug, n = parsed
    if rec.status != "pending":
        why = {"superseded": "a later version replaced it; approve the latest",
               "rejected": f"it was rejected ({rec.status_reason}); Claude revises it with revise_plan",
               "applied": "it's already approved"}.get(rec.status, "only a pending plan can be approved")
        raise queue.NotPending(f"plan {slug} v{n} ({rec.id}) is {rec.status}, not pending: {why}")
    latest = versions(session, slug)[-1]
    if latest.version != n:
        raise PlanError(f"plan {slug} v{n} isn't the latest version (v{latest.version} is {latest.status}); only "
                        "the latest version can be approved")
    return slug, n


def prepare_approval(session: Session, change_id: str, *, daily_cap: float | None = None,
                     today: dt.date | None = None, picks: list[int] | None = None) -> Prepared:
    """Check the plan can be approved now and work out every note approval writes. Writes nothing. ``picks``: his choices, by
    number. ★ One that changes the tasks can't be approved: ``choose_otherwise`` sends the plan back."""
    rec = queue.get(change_id)
    slug, n = _refuse_unless_approvable(session, rec)
    chosen = picked(session, view(rec.content, rec.rel_path), picks)
    if any(o.changes_tasks for _, o in chosen):
        raise PlanError("what you picked changes the tasks, so this version can't run: it goes back to Claude")
    text = _with_picks(rec.content, chosen)
    # Re-validate against the state now: precedent may have been un-accepted, the spec moved, or the allow list
    # changed since the plan was submitted.
    errors = validate_plan(session, text, daily_cap=daily_cap, rel_path=rec.rel_path)
    if errors:
        raise PlanInvalid(f"{rec.vault}:{rec.rel_path} no longer validates, so it stays pending", errors)
    pv = view(text, rec.rel_path)
    fm = _fm_of(text)
    plan_stem = f"{slug}-v{n}"
    day = (today or dt.date.today()).isoformat()
    used = {plan_stem}
    new: list[NewDecision] = []
    asked = {c.decision: (c.question, o.name) for c, o in chosen if len(c.options) > 1}
    for i, d in enumerate(pv.decisions, 1):
        if not d.is_new:
            continue
        stem = _free_stem(session, decision_stem(d.category, d.choice), used)
        used.add(stem)
        rel = f"decisions/{stem}.md"
        note = decision_text(session, d.category, d.choice, plan_stem, str(fm.get("spec") or "").strip(), rec.source, day, d.consequences,
                             asked.get(i))
        new.append(NewDecision(i, d.category, d.choice, stem, rel, note))
    plan_text = _accepted_plan_text(session, text, {d.index: d.stem for d in new})
    for rel, written in [(rec.rel_path, plan_text), *((d.rel_path, d.text) for d in new)]:
        auth = Authorized(session.active_vault / rel, Area.ACTIVE_VAULT, session.active, rel)
        errs = notes.draft_errors(written, auth)
        if errs:
            raise DraftInvalid(f"{session.active}:{rel}", errs)
    return Prepared(rec, slug, n, pv, plan_text, tuple(new))


def approve_plan(session: Session, change_id: str, *, daily_cap: float | None = None,
                 today: dt.date | None = None, picks: list[int] | None = None, by: str = "") -> Approved:
    """Write the plan note and one decision note per new decision, as one commit. Mohamed's action only, and since commit 25c what his
    standing setting lets through (``core.rework``, the one caller that gives ``by``: how it came to be approved, in the commit's words).

    Refused (nothing written, the plan stays as it was) unless the row is a pending plan and the latest version
    of its slug, and it still validates. Every target must still be absent at write time; any failure rolls every
    path back. The plan proposal goes applying → applied with the commit sha, or failed with the reason.
    """
    from .apply import Change, apply_changes
    from .vaultio import head_or_none, write_lock

    with write_lock():  # held from the checks to the commit, so nothing changes in between
        prep = prepare_approval(session, change_id, daily_cap=daily_cap, today=today, picks=picks)
        rec = prep.proposal
        repo = repo_for(session.registry, session.active)
        plan_path = authorize(session.active_vault / rec.rel_path, Op.WRITE_PLAN, session).path
        changes = [Change(plan_path, prep.plan_text, None)]
        for d in prep.decisions:
            changes.append(Change(authorize(session.active_vault / d.rel_path, Op.USER_ACTION, session).path,
                                  d.text, None))
        if not queue.transition(rec.id, "pending", "applying", target_path=str(plan_path), repo_path=str(repo),
                                base_head=head_or_none(repo)):
            raise queue.NotPending(f"plan {rec.id} is no longer pending")
        try:
            called = f"approve plan {prep.slug}-v{prep.version}" if not by else f"plan {prep.slug}-v{prep.version} goes on another way, {by}"
            sha = apply_changes(repo, changes, called, message=[f"agent({rec.source}): {called}"],
                                change_id=rec.id)
        except queue.StaleProposal as e:  # checked before any write: nothing was written, so it stays pending
            queue.transition(rec.id, "applying", "pending")
            raise e
        except BaseException as e:
            queue.transition(rec.id, "applying", "failed", reason=f"approval failed, nothing was written: {e}")
            raise
        queue.transition(rec.id, "applying", "applied", commit_sha=sha)
        _settled(session, picked(session, view(rec.content, rec.rel_path), picks), {d.index: d.stem for d in prep.decisions})
    return Approved(queue.get(rec.id), prep.slug, prep.version, f"{session.active}:{rec.rel_path}",
                    tuple(f"{session.active}:{d.rel_path}" for d in prep.decisions), sha)
