"""What can be done to the project itself (commit 25.0): add, take out, go back, set aside, a separate copy, send, tidy up.

★ The version control agent never writes or runs a git command. It picks one of these, and this does the work. ★ ``main`` moves in one
place, ``_land``: forward only, to a commit that was put together beside the project (``core.history``) and whose tests passed there.
★ An action is on record before main moves, so after a crash ``recover`` either finishes it or puts everything back.
★ Nothing is ever lost: taking out and going back add a commit, and what was taken out is still there to be added again.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import logging
import posixpath
import re
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from daedalus import places
from daedalus.app import describe
from daedalus.core import checks, history, idea, items, messages, planruns, rework, versions, weblinks, worktree
from daedalus.core.planruns import PlanRun
from daedalus.core.session import Session
from daedalus.core.vaultio import write_lock
from daedalus.core.versions import ADD, ASIDE, ASKED, BACK, COPY, DROP, KEEP, OUT, PICKUP, SAFE, STANDING, TIDY, Action
from daedalus.core.worktree import WorktreeError
from daedalus.sandbox import adding
from daedalus.sandbox.exec import stop_asked
from daedalus.sandbox.runner import run as sandbox_run, settings

from . import closing, fixes, followed, suite, uptodate
from .planrun import FINAL_OUTPUT_CHARS

log = logging.getLogger("daedalus.versions")
COPY_PREFIX = "copy-"
PATIENCE_S = 900.0
patient: contextvars.ContextVar[bool] = contextvars.ContextVar("patient", default=False)
TOGETHER = 3  # how often taking something out is tried again with what needs it
_FAILED = re.compile(r"^(?:FAILED|ERROR) ([^\s:]+)", re.M)
NO_TESTS = 5  # pytest's exit code when it found none

BUILDING, READY, STUCK, SET_ASIDE, IN, TAKEN_OUT, YOURS = "building", "ready", "stuck", "aside", "in", "out", "yours"


class VersionError(WorktreeError):
    """Why nothing happened, in words he can read. ``detail`` is the technical side of it, for the records."""

    def __init__(self, text: str, detail: str = "", files: tuple[str, ...] = (), needs: tuple[str, ...] = (), why: str = "", marks: tuple[str, ...] = ()) -> None:
        super().__init__(text)
        self.detail, self.files, self.needs, self.why, self.marks = detail, files, needs, why, marks


@dataclass(frozen=True)
class Work:
    """One thing that can be in the project or not: a plan's work, an agent's fix, or a copy of his."""

    key: str
    title: str
    slug: str
    branch: str
    tip: str  # its newest commit; "" when it's gone
    state: str
    steps: tuple[str, ...] = ()  # what it is on main, oldest first
    out_by: str = ""  # the action that took it out
    run: PlanRun | None = None
    held: bool = False  # finished before adding by itself was here: it waits for his word

    @property
    def kind(self) -> str:
        return self.key.partition(":")[0]


# What there is ------------------------------------------------------------------------------------------------------------------

def _older(at: str | None) -> bool:
    """★ Whether something was finished before 25.0 was here. Without a time it counts as older: then he's asked."""
    try:
        return at is None or datetime.fromisoformat(at) < datetime.fromisoformat(versions.since())
    except (TypeError, ValueError):
        return True


@dataclass
class _Project:
    """The records and main's own history, read once."""

    session: Session
    steps: list[history.Step] = field(default_factory=list)
    done: list[Action] = field(default_factory=list)

    @classmethod
    def read(cls, session: Session) -> "_Project":
        return cls(session, history.steps(session.active_repo), [a for a in versions.actions(session.active) if a.status in ("done", "undone")])

    def now(self, key: str) -> tuple[tuple[str, ...] | None, str]:
        """``(what it is on main, the action that took it out)`` as the actions say; (None, "") if none was about it."""
        got: tuple[str, ...] | None = None
        out = ""
        for a in self.done:
            if key not in a.keys:
                continue
            if a.kind == ADD:  # brought back together with others: its own steps are still what it is
                got, out = got if a.detail.get("together") else tuple(a.detail["steps"]), ""
            elif a.kind in (OUT, BACK):
                got, out = got if got is not None else tuple(a.detail.get("was", {}).get(key, ())), a.id
        return got, out

    def step_with(self, sha: str) -> tuple[str, ...]:
        """The steps of main that brought ``sha``'s work, when no action of ours says so: a merge, by hand too."""
        return (sha,) if any(s.sha == sha for s in self.steps) else ()


def _brought(repo: Path, run: PlanRun, p: _Project) -> tuple[str, ...]:
    """What a merged plan is on main. ★ Merged by hand without a merge commit, it's every commit it made there."""
    step = next((s for s in p.steps if s.sha == run.merged_sha), None)
    if step is None:
        return ()
    if len(step.parents) > 1:
        return (step.sha,)
    started = [t.base for t in planruns.tasks(run.id) if t.base]
    base = min(started, key=lambda b: len(p.steps) - next((i for i, s in enumerate(p.steps) if s.sha == b), 0), default=None)
    at = [s.sha for s in p.steps]
    return tuple(reversed(at[at.index(step.sha):at.index(base)])) if base in at else (step.sha,)


def works(session: Session, p: _Project | None = None) -> list[Work]:
    """Every plan that was started, every fix and copy that's still there, and what became of each. ★ From the records and git alone."""
    from daedalus.app.waiting import plan_title

    p, repo = p or _Project.read(session), session.active_repo
    aside, copies, records = versions.aside(session.active), versions.copies(session.active), worktree.records(session.active)
    out: list[Work] = []
    gone_on = rework.carried(session.active)  # ★ its work is the next version's now, so it isn't a line of its own
    for run in planruns.runs(session.active):
        if run.id in gone_on:
            continue
        key, tip = f"plan:{run.id}", _tip(repo, run.branch)
        steps, out_by = p.now(key)
        if steps is None and run.closed:
            steps = _brought(repo, run, p)
        if not steps and not tip:
            continue  # thrown away
        state = (TAKEN_OUT if out_by else IN if steps else SET_ASIDE if key in aside else READY if run.status == "done" else
                 STUCK if run.status == "failed" else BUILDING)
        out.append(Work(key, plan_title(session, run), run.wt_slug, run.branch, tip, state, steps or (), out_by, run,
                        state == READY and _older(run.ended_at)))
    for s in fixes.all_open(session.active):
        key = f"fix:{s['run_id']}"
        if not fixes.mergeable(session, s):
            continue
        out.append(Work(key, describe.fix_named(s["agent"]), s["wt_slug"], s["branch"], _tip(repo, s["branch"]), SET_ASIDE if key in aside else READY,
                        held=_older(max((b["started"] for b in s.get("batches") or [s]), default=None))))
    known = {w.key for w in out}
    for a in p.done:  # a fix or a copy whose folder is gone, but that is, or was, in the project
        for key, title in zip(a.keys, a.titles):
            if key in known or key.startswith(("plan:", "github:")) or (key.startswith("copy:") and key[5:] in records):
                continue
            steps, out_by = p.now(key)
            if steps:
                known.add(key)
                out.append(Work(key, title, "", "", "", TAKEN_OUT if out_by else IN, steps, out_by))
    for slug, title in copies.items():
        if (rec := records.get(slug)) is None:
            continue
        key = f"copy:{slug}"
        steps, out_by = p.now(key)
        more = sum(worktree.unmerged(repo, rec))
        out.append(Work(key, title, slug, rec.branch, _tip(repo, rec.branch), YOURS if more or not steps else TAKEN_OUT if out_by else IN, steps or (), out_by))
    return out


def _tip(repo: Path, branch: str) -> str:
    try:
        return worktree.head_of(repo, branch)
    except WorktreeError:
        return ""


def find(session: Session, key: str) -> Work:
    found = next((w for w in works(session) if w.key == key), None)
    if found is None and key.startswith("step:"):
        found = _step_work(session, key)
    if found is None:
        raise VersionError(describe.VERSION_NOT_THERE, key)
    return found


def _step_work(session: Session, key: str) -> Work | None:
    """A point on main that no record of ours is about: his own commits, ``step:<newest>`` or ``step:<newest>..<oldest>``."""
    at = _Project.read(session).steps
    shas = [s.sha for s in at]
    newest, _, oldest = key[5:].partition("..")
    if newest not in shas or (oldest or newest) not in shas:
        return None
    mine = at[shas.index(newest):shas.index(oldest or newest) + 1]
    return Work(key, describe.own_changes(mine[0].at), "", "", newest, IN, tuple(s.sha for s in reversed(mine) if s.code))


# main, point by point -------------------------------------------------------------------------------------------------------------------

OWN, NOTES, WORK, WENT_OUT, WENT_BACK, START = "own", "notes", "work", "out", "back", "start"


@dataclass(frozen=True)
class Point:
    """One thing that happened to the project. ★ Together they cover every step of main, whoever made it."""

    key: str
    what: str
    title: str
    at: int  # seconds, of its newest step
    steps: tuple[str, ...]  # the newest first
    works: tuple[str, ...] = ()  # what it was about


def points(session: Session, p: _Project | None = None) -> list[Point]:
    """Oldest first. What a record of ours is about is one point; the rest is one point per day in a row, his own changes or only notes."""
    p = p or _Project.read(session)
    made: dict[str, Point] = {}
    for w in works(session, p):
        if w.steps:
            made.update(dict.fromkeys(w.steps, Point(w.key, WORK, w.title, 0, (), (w.key,))))
    for a in p.done:
        if a.kind not in versions.MOVES_MAIN or not a.detail.get("steps"):
            continue
        said = {ADD: (WORK, describe.names(a.titles)), OUT: (WENT_OUT, describe.took_out(a.titles)), BACK: (WENT_BACK, describe.point_back(a.detail.get("to_title", "")))}[a.kind]
        if a.kind == ADD and (a.detail.get("undoes") or a.detail.get("together")):
            said = (WORK, describe.put_back(a.titles) if a.titles else describe.WENT_BACK_UNDONE)
        made.update(dict.fromkeys(a.detail["steps"], Point(f"did:{a.id}", *said, 0, (), a.keys)))
    out: list[list[Any]] = []  # [the point, its steps], oldest first
    for s in reversed(p.steps):
        mine = made.get(s.sha)
        if mine is None and not s.parents:
            mine = Point("start", START, describe.PROJECT_STARTED, 0, ())
        if mine is None:
            what = OWN if s.code else NOTES
            mine = Point(f"{what}:{describe.day(s.at)}", what, "", 0, ())
        if out and out[-1][0].key == mine.key:
            out[-1][1].append(s)
        else:
            out.append([mine, [s]])
    done, used = [], set()
    for point, steps in out:
        shas, at = tuple(s.sha for s in reversed(steps)), steps[-1].at
        key, title = point.key, point.title
        if point.what in (OWN, NOTES):
            key = f"step:{shas[0]}" + (f"..{shas[-1]}" if len(shas) > 1 else "")
            title = describe.own_changes(at) if point.what == OWN else describe.notes_saved(at)
        elif key in used:  # its steps aren't next to each other: each part is a point of its own
            key = f"{key}@{shas[0][:12]}"
        used.add(key)
        done.append(replace(point, key=key, title=title, at=at, steps=shas))
    return done


def changed_files(session: Session, w: Work) -> set[str]:
    """What a finished thing would change in the project, notes left out."""
    repo = session.active_repo
    return {f for f in history.files_between(repo, worktree.merge_base(repo, worktree.checkout_head(repo), w.tip), w.tip) if not worktree._under_vault(f)}


def last_changed(session: Session, files: Iterable[str]) -> list[str]:
    """What it was that changed these files last, by the names he knows, newest first."""
    left, out = set(files), []
    for p in reversed(points(session)):
        if not left:
            break
        if p.what == NOTES:
            continue
        for sha in p.steps:
            if mine := left & set(history.files_between(session.active_repo, f"{sha}~1", sha) if p.what != START else left):
                left -= mine
                out.append(p.title)
    return list(dict.fromkeys(out))


def seen(session: Session, *keys: str, exact: bool = False) -> str:
    """★ The state he's shown something in. A press or a yes carries it, and is carried out only while it's still the same: the code on
    main (``exact``: every commit, notes too), what each thing's newest commit is, and where each one stands."""
    repo = session.active_repo
    main = worktree.checkout_head(repo)
    found = {w.key: w for w in works(session)}
    said = [main if exact else history.code_of(repo, main), [[k, found[k].tip, found[k].state, found[k].out_by] if k in found else k for k in keys]]
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]


def _still(session: Session, given: str | None, *keys: str, exact: bool = False) -> None:
    if given is not None and seen(session, *keys, exact=exact) != given:
        raise VersionError(describe.VERSION_MOVED_ON)


# Checking, and moving main ----------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Checked:
    tests: bool  # whether the whole suite was run on this very code (or had been)
    said: str  # for the record
    checks: tuple[Any, ...] = ()  # the project's own, as they were there
    seen: frozenset[str] = frozenset()  # the files a person sees something of


def _check(session: Session, commit: str, runner: Any, again: bool = False) -> Checked:
    """The whole suite on ``commit``, in a copy that's gone afterwards. Raises VersionError with the files whose tests fail."""
    try:
        with worktree.at_commit(session.active_repo, session.active, commit, closing.MERGE_PREFIX) as path:
            seen = frozenset(weblinks.of_a_page(path, history.files_of(session.active_repo, commit)))
            if not fixes.has_tests(replace(session, worktree=path)):
                return Checked(False, "the project has no tests it may run", seen=seen)
            own = settings(session, path).checks
            full = suite.whole(replace(session, worktree=path), path, runner or sandbox_run, again=again)
    except WorktreeError:
        raise
    except (OSError, RuntimeError, ValueError) as e:  # no sandbox, no environment: nothing was learned
        raise VersionError(describe.VERSION_CANT_CHECK, str(e)) from None
    r = full.result
    if r.timed_out:
        raise VersionError(describe.VERSION_CHECK_LATE, "the whole suite ran out of time", why="late")
    if r.exit_code == NO_TESTS:
        return Checked(False, "there are no tests", seen=seen)
    if r.exit_code:
        output = r.stdout_tail + (f"\n{r.stderr_tail}" if r.stderr_tail.strip() else "")
        raise VersionError(describe.VERSION_CHECK_FAILED, output[-4_000:], tuple(dict.fromkeys(_FAILED.findall(r.stdout_tail))), why="tests")
    return Checked(True, "the whole suite passed" + (f" ({describe.SAME_CODE})" if full.same_as else ""), own, seen)


def _been_here(session: Session, commit: str, steps: Iterable[str]) -> bool:
    """★ Whether ``commit`` holds exactly the code the project had before one of these steps. Then it was checked when it was that."""
    repo = session.active_repo
    code = history.code_of(repo, commit)
    return any(history.code_of(repo, history.parent(repo, s)) == code for s in steps)


def _land(session: Session, kind: str, keys: tuple[str, ...], titles: tuple[str, ...], who: str, make: Callable[[str], str], tested: str,
          main: str, checked: Checked, **detail: Any) -> Action:
    """★ The one place main moves. ``make(main)`` puts the change together again if only notes were saved meanwhile, and what it makes has
    to be the very code that was tested. ``main`` and ``tested``: what the tests ran on."""
    repo = session.active_repo
    with write_lock():
        now = worktree.checkout_head(repo)
        target = tested
        if detail.get("branch") and _tip(repo, detail["branch"]) != detail["tip"]:
            raise VersionError(describe.VERSION_MOVED_ON, f"{detail['branch']} moved while this was being checked")
        if now != main:
            if not worktree.contains(repo, now, main) or worktree.code_commits(repo, main, now):
                raise VersionError(describe.VERSION_MOVED_ON, f"main went from {main[:7]} to {now[:7]} while this was being checked")
            target = make(now)
            if history.code_of(repo, target) != history.code_of(repo, tested):
                raise VersionError(describe.VERSION_MOVED_ON, "what would be added isn't what was tested any more")
        _clear(session, now, target)
        a = versions.begin(session.active, kind, keys, titles, who, now, target, checked=checked.tests, said=checked.said, **detail)
        try:
            history.land(repo, now, target)
        except BaseException as e:
            if worktree.checkout_head(repo) != target:
                versions.settle(a.id, "failed", why=str(e)[:500])
                raise _plain(e) if isinstance(e, WorktreeError) else e
        return _settled(session, versions.action(a.id))


def _settled(session: Session, a: Action) -> Action:
    """What follows once main is there. ★ It can be done again: a crash before its last line is made good at the next start."""
    repo = session.active_repo
    made = list(reversed([s.sha for s in history.steps(repo, a.before, a.target)]))
    for key in a.keys:
        if a.kind == ADD and key.startswith("plan:"):
            run = planruns.get(key[5:])
            if not run.closed:
                planruns.close(run.id, a.target)
        if a.kind == ADD:
            versions.accept(session.active, key)
            versions.set_aside(session.active, key, False)
    if undoes := a.detail.get("undoes"):
        versions.settle(undoes, "undone")
    return versions.settle(a.id, "done", steps=made)


def _clear(session: Session, main: str, target: str) -> None:
    """★ Nothing of his is in the way. Then main can move, and not before."""
    try:
        history.check_can_land(session.active_repo, main, target)
    except WorktreeError as e:
        raise _plain(e) from None


def _plain(e: WorktreeError) -> VersionError:
    if isinstance(e, VersionError):
        return e
    if isinstance(e, history.InTheWay):
        return VersionError(describe.version_in_the_way(e.files, e.said), str(e), e.files, why="edits")
    if isinstance(e, history.Clash):
        return VersionError(describe.VERSION_CLASH, str(e), e.files, why="clash")
    if isinstance(e, history.Busy):
        return VersionError(describe.VERSION_BUSY, str(e))
    return VersionError(describe.VERSION_FAILED, str(e))


def _one(fn: Callable[[], Any]) -> Any:
    """One change to the project at a time, on this whole machine. What he asked for waits its turn (``patient``)."""
    with contextlib.ExitStack() as held:
        until = time.monotonic() + (PATIENCE_S if patient.get() else 0)
        while not (lock := closing._one_merge()).__enter__():
            lock.__exit__(None, None, None)
            if time.monotonic() > until or (stop_asked() if patient.get() else False):
                raise VersionError(describe.VERSION_ONE_AT_A_TIME)
            time.sleep(0.2)
        held.push(lock)
        try:
            return fn()
        except VersionError:
            raise
        except WorktreeError as e:
            raise _plain(e) from None


def _settings_edited(session: Session) -> tuple[str, ...]:
    """★ His unsaved edits to what decides how the tests run. With one, a check wouldn't be of what's in the project."""
    return tuple(f for f in history.unsaved(session.active_repo) if f in ("uv.lock", "daedalus.toml"))


def _note_edited(session: Session, w: Work) -> tuple[str, ...]:
    """What he changed in the plan's own note and didn't save as a version (24b). Obsidian's own way of writing it doesn't count."""
    if w.run is None:
        return ()
    rel = f"vault/plans/{w.run.slug}-v{w.run.version}.md"
    return tuple(t for path, said in worktree._edited(session.active_repo) if path == rel for t in said or ("it isn't saved",))


# Add -----------------------------------------------------------------------------------------------------------------------------------

def add(session: Session, key: str, *, runner: Any = None, who: str = ASKED, given: str | None = None, detail: dict[str, Any] | None = None,
        unfinished: bool = False) -> Action:
    """Put something in the project. ★ What was taken out comes back by undoing that, and then whatever is newer on its branch.
    ``unfinished``: he was shown what isn't done, and said yes."""
    def go() -> Action:
        _still(session, given, key)
        w = find(session, key)
        if w.state == IN:
            raise VersionError(describe.version_in_already(w.title))
        if w.run is not None and w.state != TAKEN_OUT and (w.run.status == "running" or (w.run.status != "done" and not unfinished)):
            raise VersionError(describe.version_still_built(w.title))
        if files := _settings_edited(session):
            raise VersionError(describe.version_in_the_way(files, ()), "", files, why="edits")
        if said := _note_edited(session, w):
            rel = f"vault/plans/{w.run.slug}-v{w.run.version}.md"
            raise VersionError(describe.version_in_the_way((rel,), said), "", (rel,), why="edits")
        left = _save_copy(session, w) if w.kind == "copy" and w.slug else ()
        return _add(session, find(session, key), runner, who, {**(detail or {}), **({"left_out": list(left)} if left else {})})
    return _one(go)


def _add(session: Session, w: Work, runner: Any, who: str, detail: dict[str, Any]) -> Action:
    repo, main = session.active_repo, worktree.checkout_head(session.active_repo)
    if w.tip and any(worktree._under_vault(f) for f in history.files_between(repo, worktree.merge_base(repo, main, w.tip), w.tip)):
        raise VersionError(describe.VERSION_FAILED, f"{w.branch} changes vault/, which agents never write")
    back = _coming_back(session, w)
    if not back and (not w.tip or worktree.contains(repo, main, w.tip)):
        raise VersionError(describe.version_nothing_new(w.title))

    def make(at: str) -> str:
        for commits, subject in back:
            at = history.undone(repo, at, commits, subject) if subject.startswith("undo") else history.again(repo, at, commits, subject)
        if w.tip and not worktree.contains(repo, at, w.tip):
            at = history.added(repo, at, w.tip, f"merge: {w.branch}", w.slug)
        return at

    target = make(main)
    _clear(session, main, target)
    if found := _keys_in(session, target, main):  # ★ before it's in: what was in once stays in the history
        raise VersionError(describe.add_keys(w.title, [(f.path, f.what) for f in found]), "; ".join(f"{f.path}: {f.what}" for f in found),
                           tuple(dict.fromkeys(f.path for f in found)), why="keys", marks=tuple(f.mark for f in found))
    if back and not _is_back(repo, main, target, w):
        raise VersionError(describe.version_not_back(w.title), "what was taken out isn't all there again")
    settled = w.run is not None and w.tip != "" and uptodate.landed(w.run, w.tip) is not None
    try:
        checked = _check(session, target, runner, again=settled)  # ★ always: the very same code that passed before isn't run twice (``suite``)
    except VersionError as e:
        if e.why == "tests" and not back:
            _broken(session, w, e)
        raise
    return _land(session, ADD, (w.key,), (w.title,), who, make, target, main, checked, tip=w.tip, branch=w.branch, **_beside(repo, main, target, checked), **_stand_ins(session, w, target), **detail)


def _beside(repo: Path, main: str, target: str, checked: Checked) -> dict[str, Any]:
    """★ What passing the checks doesn't say (commit 26a): which changed files none of them looks at, and whether what people see changed."""
    now = history.files_of(repo, target)
    files = [f for f, how in history.files_between(repo, main, target).items() if f in now and how != "D" and not worktree._under_vault(f)]
    out: dict[str, Any] = {}
    if checked.tests and (left := checks.unchecked((f for f in files if posixpath.basename(f) not in adding.OURS), checked.checks)):
        out["unchecked"] = left
    if checked.seen & set(files):
        out["page"] = True
    return out


def _stand_ins(session: Session, w: Work, target: str) -> dict[str, Any]:
    """★ What agents said stands in for something he hasn't decided (commit 26c), and still does in the very code that goes in. One that
    was replaced meanwhile is no placeholder any more."""
    if w.run is None:
        return {}
    said = []
    before = rework.carried(session.active)  # ★ the parts that were finished before it went on another way are in it too
    runs = [r.id for r in planruns.runs(session.active) if r.id == w.run.id or r.slug == w.run.slug and r.id in before]
    for p in idea.placeholders(session.active, runs):
        if p.stands and p.stands in history.text_at(session.active_repo, target, p.place or ""):
            said.append(p.said)
        else:
            idea.replaced(p.id)
    return {"placeholders": list(dict.fromkeys(said))} if said else {}


def _broken(session: Session, w: Work, e: VersionError) -> None:
    """★ Its own tests passed alone, and fail with what's on main now: a plan needs revision, and says which tests; a fix says so too."""
    what: Any = w.run
    if w.kind == "fix":
        state = next((s for s in fixes.all_open(session.active) if f"fix:{s['run_id']}" == w.key), None)
        what = fixes.as_merge(state) if state is not None else None
    if what is not None:
        failed = list(dict.fromkeys(re.findall(r"^(?:FAILED|ERROR) (\S+)", e.detail, re.M)))
        closing.needs_revision(what, describe.merge_breaks(failed, 1), e.detail[-FINAL_OUTPUT_CHARS:])


def _keys_in(session: Session, new: str, old: str) -> list[Any]:
    """What looks like a key in what ``new`` has that ``old`` hasn't, without what he said is safe."""
    from . import sending

    return sending.keys_in(session.active_repo, new, old, versions.said_safe(session.active))


def _coming_back(session: Session, w: Work) -> list[tuple[list[str], str]]:
    """How something that was taken out is brought back: undo that, if it was the only thing it took out, or make its own steps again."""
    if not w.out_by:
        return []
    a = versions.action(w.out_by)
    if a.kind == OUT and a.keys == (w.key,):
        return [(list(reversed(a.detail["steps"])), f"undo: take out {w.title}")]
    return [(list(w.steps), f"again: {w.title}")]


def _is_back(repo: Path, main: str, target: str, w: Work) -> bool:
    """★ Every file the thing had changed is as it had left it, unless somebody changed it since: then it isn't as it is without it.
    A plain merge would bring nothing and say it worked."""
    want: dict[str, tuple[str | None, str | None]] = {}
    has = lru_cache(maxsize=None)(lambda commit: history.files_of(repo, commit))  # ★ each commit is read once: with a call per file, 1,000 files took 40 s
    for s in w.steps:
        before = history.parent(repo, s)
        for f in history.files_between(repo, before, s):
            if not worktree._under_vault(f):
                want[f] = (want[f][0] if f in want else has(before).get(f), has(s).get(f))
    newer = set(history.files_between(repo, w.steps[-1], w.tip)) if w.tip and not worktree.contains(repo, w.steps[-1], w.tip) else set()
    for f, (without, its) in want.items():
        now = has(target).get(f)
        if now == its or its == without:
            continue
        if f not in newer and has(main).get(f) == without:
            return False
        if now == without:
            return False
    return True


def _save_copy(session: Session, w: Work) -> tuple[str, ...]:
    """His edits in a copy of his, saved in it because he asked for it to be added. ★ Notes stay out: they're in the project folder."""
    rec = worktree.get(session.active, w.slug)
    if not worktree._dirty_in(rec.path):
        return ()
    worktree._git(rec.path, "add", "-A", "--", ".", ":(exclude,icase)vault")
    if worktree._out(rec.path, "diff", "--cached", "--name-only"):
        worktree._git(rec.path, "commit", "-q", "-m", f"his changes in {w.title}", "-m", f"{worktree.TRAILER}: {w.slug}")
    return tuple(line[3:] for line in worktree._dirty_in(rec.path))


# Take out, and go back --------------------------------------------------------------------------------------------------------------------

def take_out(session: Session, keys: Iterable[str], *, runner: Any = None, who: str = ASKED, given: str | None = None, undoes: str = "") -> Action:
    """★ Tried on the side first. If anything else needs it, nothing changes, and the VersionError names what would have to come out too."""
    keys = tuple(dict.fromkeys(keys))

    def go() -> Action:
        _still(session, given, *keys)
        p, repo = _Project.read(session), session.active_repo
        all_ = {w.key: w for w in works(session, p)}
        chosen = [all_[k] if k in all_ else find(session, k) for k in keys]
        for w in chosen:
            if w.state != IN and not (w.state == YOURS and w.steps and not w.out_by):
                raise VersionError(describe.version_not_in(w.title))
        main, order = worktree.checkout_head(repo), [s.sha for s in p.steps]
        subject = f"take out: {', '.join(w.title for w in chosen)}"[:200]

        def make(at: str, these: list[Work] = chosen) -> str:
            steps = sorted((s for w in these for s in w.steps), key=order.index)  # the newest first
            return history.undone(repo, at, steps, subject)

        extra: list[Work] = []
        for _ in range(TOGETHER):
            try:
                target = make(main, [*chosen, *extra])
                if not extra:
                    _clear(session, main, target)
                old = _been_here(session, target, [s for w in [*chosen, *extra] for s in w.steps])
                checked = Checked(True, "the project had exactly this code before") if old else _check(session, target, runner)
                break
            except (history.Clash, VersionError) as e:
                if not isinstance(e, history.Clash) and e.why != "tests":
                    raise
                more = _needing(p, [*chosen, *extra], all_, e.files)
                if not more:
                    raise VersionError(describe.version_out_breaks([w.title for w in chosen], [w.title for w in extra]), str(e)) from None
                extra += more
        else:
            raise VersionError(describe.version_out_breaks([w.title for w in chosen], [w.title for w in extra]))
        if extra:
            raise VersionError(describe.version_needed_by([w.title for w in chosen], [w.title for w in extra]), needs=tuple(w.key for w in extra), why="needed")
        return _land(session, OUT, keys, tuple(w.title for w in chosen), who, make, target, main, checked,
                     was={w.key: list(w.steps) for w in chosen}, **({"undoes": undoes} if undoes else {}))
    return _one(go)


def _needing(p: _Project, out: list[Work], all_: dict[str, Work], files: tuple[str, ...]) -> list[Work]:
    """What was added later and is in the way of taking these out: whoever changed the files it's about; otherwise whoever changed the
    same files as they did; otherwise the newest thing after them."""
    order, by = [s.sha for s in p.steps], {s.sha: s for s in p.steps}
    first = max(order.index(s) for w in out for s in w.steps)
    have = {w.key for w in out}
    later = [w for w in all_.values() if w.key not in have and w.steps and not w.out_by and min(order.index(s) for s in w.steps) < first]
    known = {s for w in all_.values() for s in w.steps} | {s for a in p.done for s in a.detail.get("steps", ())}
    later += [Work(f"step:{s.sha}", describe.own_changes(s.at), "", "", s.sha, IN, (s.sha,)) for s in p.steps[:first]
              if s.code and s.sha not in known and f"step:{s.sha}" not in have]
    changed = {w.key: {f for s in w.steps for f in by[s].code} for w in [*later, *out]}
    theirs = set().union(*(changed[w.key] for w in out))
    for about in (set(files), theirs):
        if hit := [w for w in later if changed[w.key] & about]:
            return hit
    return sorted(later, key=lambda w: order.index(w.steps[-1]))[:1]


def go_back(session: Session, sha: str, title: str, *, who: str = ASKED, given: str | None = None) -> Action:
    """The code as it was right after ``sha``, a step of main, as a new commit. The notes stay. ★ Nothing after it is lost."""
    def go() -> Action:
        _still(session, given, exact=True)
        p, repo = _Project.read(session), session.active_repo
        order = [s.sha for s in p.steps]
        if sha not in order:
            raise VersionError(describe.VERSION_NOT_THERE, sha)
        main, at = worktree.checkout_head(repo), order.index(sha)

        def make(now: str) -> str:
            return history.as_it_was(repo, now, sha, f"go back: {title}"[:200])
        if history.code_of(repo, main) == history.code_of(repo, sha):
            raise VersionError(describe.VERSION_IS_THERE)
        gone = [w for w in works(session, p) if w.steps and not w.out_by and min(order.index(s) for s in w.steps) < at]
        target = make(main)
        _clear(session, main, target)
        return _land(session, BACK, tuple(w.key for w in gone), tuple(w.title for w in gone), who, make, target, main,
                     Checked(True, "the project had exactly this code before"), to=sha, to_title=title, was={w.key: list(w.steps) for w in gone})
    return _one(go)


# Set aside, separate copies, his edits, tidying up ------------------------------------------------------------------------------------------

def _done(session: Session, kind: str, keys: tuple[str, ...], titles: tuple[str, ...], who: str = ASKED, **detail: Any) -> Action:
    return versions.settle(versions.begin(session.active, kind, keys, titles, who, **detail).id, "done")


def set_aside(session: Session, key: str, *, given: str | None = None, undoes: str = "") -> Action:
    """Its branch stays as it is, and it's neither built on nor added until he picks it up. The caller stops one that's running first."""
    _still(session, given, key)
    w = find(session, key)
    if w.state in (IN, TAKEN_OUT, YOURS):
        raise VersionError(describe.version_cant_set_aside(w.title))
    if w.run is not None and w.run.status == "running":
        raise VersionError(describe.version_still_built(w.title))
    versions.set_aside(session.active, key, True)
    if undoes:
        versions.settle(undoes, "undone")
    return _done(session, ASIDE, (key,), (w.title,))


def pick_up(session: Session, key: str, *, given: str | None = None, undoes: str = "") -> Action:
    _still(session, given, key)
    w = find(session, key)
    if w.state != SET_ASIDE:
        raise VersionError(describe.version_not_aside(w.title))
    versions.set_aside(session.active, key, False)
    if undoes:
        versions.settle(undoes, "undone")
    return _done(session, PICKUP, (key,), (w.title,), goes_on=w.run is not None and w.run.status != "done")


def copies_root(session: Session) -> Path:
    """★ Somewhere he can find it: these are his to work in, unlike the agents' own."""
    return COPIES_ROOT / session.active


COPIES_ROOT = places.at("daedalus/copies")


def separate_copy(session: Session, title: str, start: str = "HEAD") -> Action:
    """A folder of his own, on a branch of its own, with the project as it is now (or as something else is)."""
    name = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30] or "mine"
    taken = {*worktree.records(session.active), *versions.copies(session.active)}
    n = 1
    while (slug := f"{COPY_PREFIX}{name}{f'-{n}' if n > 1 else ''}") in taken or _tip(session.active_repo, f"{worktree.BRANCH_PREFIX}{slug}"):
        n += 1
    rec = worktree.create(session, slug, start, folder=copies_root(session) / slug.removeprefix(COPY_PREFIX)).record
    versions.name_copy(session.active, slug, title)
    return _done(session, COPY, (f"copy:{slug}",), (title,), path=rec.path, slug=slug)


def copy_changed(session: Session, w: Work) -> bool:
    """Whether he did anything in this copy of his: saved, or only in its folder."""
    rec = worktree.records(session.active).get(w.slug) if w.kind == "copy" and w.slug else None
    return rec is not None and bool(sum(worktree.unmerged(session.active_repo, rec)) or worktree._dirty_in(rec.path))


def keep_edits(session: Session, files: Iterable[str], title: str, given: str | None = None) -> Action:
    """★ Only when he says yes: his unsaved edits to these files, saved in a separate copy, and then the files as the project has them.
    Each one is read back from the copy before the original is touched, and one he changed meanwhile stays."""
    repo, files = session.active_repo, tuple(files)
    with write_lock():
        if given is not None and edits_seen(session, files) != given:
            raise VersionError(describe.VERSION_MOVED_ON)
        made = separate_copy(session, title)
        there = Path(made.detail["path"])
        content = {f: history._on_disk(repo / f) for f in files}
        for f, data in content.items():
            if data is None:
                (there / f).unlink(missing_ok=True)
            else:
                (there / f).parent.mkdir(parents=True, exist_ok=True)
                (there / f).unlink(missing_ok=True)
                if (repo / f).is_symlink():
                    (there / f).symlink_to(data.decode())
                else:
                    (there / f).write_bytes(data)
                    (there / f).chmod((repo / f).stat().st_mode & 0o7777)
        worktree._git(there, "add", "-A", "-f", "--", *files)
        worktree._git(there, "commit", "-q", "--allow-empty", "-m", f"his edits, kept: {title}", "-m", f"{worktree.TRAILER}: {made.detail['slug']}")
        kept, main = worktree.checkout_head(there), worktree.checkout_head(repo)
        for f, data in content.items():
            if history._content(repo, kept, f) != data or history._on_disk(repo / f) != data:
                raise VersionError(describe.VERSION_MOVED_ON, f"{f} changed while it was being kept")
        for f in files:
            if history.blob(repo, main, f) is None:
                worktree._git(repo, "rm", "-q", "--cached", "--ignore-unmatch", "--", f)
                (repo / f).unlink(missing_ok=True)
            else:
                worktree._git(repo, "restore", f"--source={main}", "--staged", "--worktree", "--", f)
    return _done(session, KEEP, made.keys, made.titles, files=list(files), path=str(there))


def edits_seen(session: Session, files: Iterable[str]) -> str:
    data = [[f, hashlib.sha256(history._on_disk(session.active_repo / f) or b"-").hexdigest()] for f in sorted(files)]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()[:16]


def finished_copies(session: Session, busy: str | None = None) -> list[Work]:
    """The folders tidying up would remove. ★ Only what's fully in the project, with nothing unsaved in it."""
    repo, records, out = session.active_repo, worktree.records(session.active), []
    found = {w.slug: w for w in works(session) if w.slug}
    for slug, rec in records.items():
        w = found.get(slug)
        if slug == busy or (w is not None and w.state in (SET_ASIDE, BUILDING, READY, STUCK)) or any(worktree.unmerged(repo, rec)):
            continue
        if w is None or (w.kind == "copy" and not w.steps):  # nothing was ever done in it, or nobody of ours made it: it's his to remove
            continue
        out.append(w)
    return out


def tidy_up(session: Session, keys: Iterable[str], given: str | None = None) -> Action:
    keys = tuple(keys)
    _still(session, given, *keys)
    found = {w.key: w for w in finished_copies(session)}
    if missing := [k for k in keys if k not in found]:
        raise VersionError(describe.VERSION_MOVED_ON, f"{missing} isn't finished any more")
    a = versions.begin(session.active, TIDY, keys, tuple(found[k].title for k in keys), ASKED)
    removed = []
    for k in keys:
        if worktree.drop(session.registry, session.active, found[k].slug) is not None:
            removed.append(k)
    return versions.settle(a.id, "done", removed=len(removed))


def drop_copies(session: Session, keys: Iterable[str], given: str | None = None) -> Action:
    """★ He said yes to it: copies of his go, finished or not (commit 25e). What he did in one is saved on its branch first, notes and new files
    too, so undoing it brings the folder back as it was. Only what git ignores goes with the folder, and he was told of that."""
    keys = tuple(keys)
    _still(session, given, *keys)
    found = [find(session, k) for k in keys]
    records = worktree.records(session.active)
    if any(w.kind != "copy" or w.slug not in records for w in found):
        raise VersionError(describe.VERSION_NOT_THERE)
    a = versions.begin(session.active, DROP, keys, tuple(w.title for w in found), ASKED, copies=[{"slug": w.slug, "title": w.title, "path": records[w.slug].path,
                                                                                               "branch": records[w.slug].branch, "base": records[w.slug].base} for w in found])
    for w in found:
        path = records[w.slug].path
        if worktree._dirty_in(path):
            worktree._git(path, "add", "-A")
            worktree._git(path, "commit", "-q", "-m", f"his changes in {w.title}, kept", "-m", f"{worktree.TRAILER}: {w.slug}")
        worktree.drop(session.registry, session.active, w.slug, force=True, keep=True)
        versions.forget_copy(session.active, w.slug)
    return versions.settle(a.id, "done")


def not_kept(session: Session, keys: Iterable[str]) -> list[str]:
    """What would go for good with these copies' folders."""
    records = worktree.records(session.active)
    return sorted({f for k in keys if (rec := records.get(k.partition(":")[2])) is not None and not worktree._gone(rec.path) for f in worktree.only_there(rec.path)})


def _bring_copies_back(session: Session, a: Action) -> Action:
    for c in a.detail["copies"]:
        worktree.take_up(session, worktree.Record(session.active, c["slug"], c["branch"], c["path"], c["base"]))
        versions.name_copy(session.active, c["slug"], c["title"])
    versions.settle(a.id, "undone")
    return _done(session, COPY, a.keys, a.titles, path=a.detail["copies"][0]["path"], slug=a.detail["copies"][0]["slug"], again=True)


def say_safe(session: Session, marks: Iterable[str]) -> Action:
    """★ His own yes: what looked like a key there isn't one, or doesn't work any more."""
    return _done(session, SAFE, (), (), marks=list(marks))


# Undo -------------------------------------------------------------------------------------------------------------------------------------

def can_undo(a: Action) -> bool:
    return a.status == "done" and a.kind in (ADD, OUT, BACK, ASIDE, PICKUP, DROP)


def undo(session: Session, aid: str, *, runner: Any = None) -> Action:
    """★ Exactly this one, once. A second press finds it undone and does nothing else."""
    a = versions.action(aid)
    if a.project != session.active or not can_undo(a):
        raise VersionError(describe.VERSION_UNDONE_ALREADY if a.status == "undone" else describe.VERSION_CANT_UNDO)
    if a.kind == DROP:
        return _bring_copies_back(session, a)
    if a.kind == ADD:
        return take_out(session, a.keys, runner=runner, undoes=aid)
    if a.kind == OUT and len(a.keys) == 1:
        return add(session, a.keys[0], runner=runner, detail={"undoes": aid})
    if a.kind in (OUT, BACK):
        return _undo_step(session, a, runner)
    return pick_up(session, a.keys[0], undoes=aid) if a.kind == ASIDE else set_aside(session, a.keys[0], undoes=aid)


def _undo_step(session: Session, a: Action, runner: Any) -> Action:
    """What one action took out together, back together."""
    def go() -> Action:
        repo, main = session.active_repo, worktree.checkout_head(session.active_repo)
        made = list(reversed(a.detail["steps"]))

        def make(at: str) -> str:
            return history.undone(repo, at, made, f"undo: {a.kind}")
        target = make(main)
        _clear(session, main, target)
        checked = Checked(True, "the project had exactly this code before") if _been_here(session, target, made) else _check(session, target, runner)
        return _land(session, ADD, a.keys, a.titles, ASKED, make, target, main, checked, undoes=a.id, together=True)
    return _one(go)


# After a crash ---------------------------------------------------------------------------------------------------------------------------------

def recover(session: Session) -> list[Action]:
    """★ At startup: what a killed Daedalus left halfway is finished, or put back. Main is at one of the two commits that were written down."""
    repo, out = session.active_repo, []
    with closing._one_merge() as only:
        if not only:
            return []  # another window is at it, alive
        with write_lock():
            for a in versions.actions(session.active):
                if a.status != "moving" or a.kind == versions.SEND:  # ★ whether that arrived, only GitHub can say (``sending.reconcile``)
                    continue
                if a.kind not in versions.MOVES_MAIN:
                    out.append(versions.settle(a.id, "failed", why="Daedalus stopped halfway"))
                    continue
                head = worktree.checkout_head(repo)
                if worktree.contains(repo, head, a.target):
                    out.append(_settled(session, a))
                    continue
                history.drop_stale_lock(repo, datetime.fromisoformat(a.created_at).timestamp())
                left = history.put_back(repo, a.before, a.target)
                out.append(versions.settle(a.id, "failed", why="Daedalus stopped halfway, and it was put back", left=list(left)))
    return out


# Finished work is added, and he's told (B4) --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Refused:
    """Finished work that wasn't added by itself, and every reason why."""

    work: Work
    why: list[dict[str, Any]]


ASKS = (items.DECISION, items.CHECKIN, items.FAILED, items.UNANSWERED)


def judged(session: Session, w: Work) -> tuple[list[dict[str, Any]], list[str]]:
    """``(why it isn't added without asking, the decisions nobody could tell about)``, before the tests. ★ All of it from the records."""
    why: list[dict[str, Any]] = []
    unsure: list[str] = []
    repo = session.active_repo
    if w.run is not None:
        try:
            view, _fm = followed.plan_note(session, w.run)
            allowed = {f for t in view.tasks for f in (*t.files, *(r.partition("::")[0] for r in t.red_test))}
        except (OSError, ValueError):
            return [{"why": "unread"}], []
        main = worktree.checkout_head(repo)
        changed = set(history.files_between(repo, worktree.merge_base(repo, main, w.tip), w.tip))
        if outside := sorted(f for f in changed - allowed if not adding.brought(session, f, w.tip, main)):
            why.append({"why": "outside", "files": outside})
        found = followed.of_plan(session, w.run)
        if against := [r["text"] for r in found["rows"] if r["verdict"] == followed.NOT_FOLLOWED]:
            why.append({"why": "not_followed", "decisions": against})
        unsure = [r["text"] for r in found["rows"] if r["verdict"] == followed.CANT_TELL] + list(found["left"])
        asked = [i for i in items.waiting(session.active) if i.plan_run == w.run.id and i.kind in ASKS]
        asked += [m for m in messages.unsettled(session.active) if m.plan_run == w.run.id]
        if asked:
            why.append({"why": "question"})
    if said := _note_edited(session, w):
        why.append({"why": "edited", "said": list(said)})
    try:
        if files := worktree.conflicts(repo, worktree.checkout_head(repo), w.tip):
            why.append({"why": "clash", "files": list(files)})
    except (WorktreeError, subprocess.SubprocessError) as e:
        why.append({"why": "unread", "detail": str(e)[:300]})
    return why, unsure


def add_finished(session: Session, runner: Any = None, order: Iterable[str] = ()) -> list[Action | Refused]:
    """★ Finished work goes in without a click only when all of it holds, one thing at a time, each tested on what the one before left.
    ``versions.setting`` is his switch. What was finished before this was here, or was set aside or taken out, waits for his word."""
    if versions.setting(session.active, "finished") != "add":
        return []
    out: list[Action | Refused] = []
    ready, first = [w.key for w in works(session) if w.state == READY and not w.held], list(order)
    for key in sorted(ready, key=lambda k: first.index(k) if k in first else len(first)):
        w = find(session, key)
        if w.state != READY:
            continue
        at = seen(session, key)
        then, was = versions.refused(session.active).get(key, ("", []))
        why, unsure = judged(session, w)
        if not why and then == at and any(y["why"] in ("tests", "late") for y in was):
            continue  # the same code still fails the same tests
        if not why:
            try:
                out.append(add(session, key, runner=runner, who=STANDING, given=at, detail={"unsure": unsure} if unsure else {}))
                continue
            except VersionError as e:
                if str(e) in (describe.VERSION_ONE_AT_A_TIME, describe.VERSION_MOVED_ON):
                    continue  # it's looked at again
                why = [{"why": e.why if e.why in describe.WAITS_WHY else "failed", "files": list(e.files), "said": [str(e)], "detail": e.detail[-2_000:]}]
        versions.refuse(session.active, key, at, why)
        if then != at or [y["why"] for y in was] != [y["why"] for y in why]:  # ★ the same thing isn't said twice
            out.append(Refused(w, why))
    return out


__all__ = ["Refused", "VersionError", "Work", "add", "add_finished", "drop_copies", "find", "go_back", "keep_edits", "pick_up", "recover", "seen", "separate_copy",
           "set_aside", "take_out", "tidy_up", "undo", "works"]
