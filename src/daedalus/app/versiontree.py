"""The project's history as a tree (commit 25b): every step of ``main`` as a point, every plan, fix and copy as a line. Read-only.

★ It's made from git's own history and the records, read now: ``terminal.versions`` says what each step was, so a step nobody knows is a
point of its own and none is left out. ``state`` is where a thing really is, and the page writes it out beside the line.
★ "It works together with everything" is said only of the very code that a whole run of the tests passed on (``together``).
"""

from __future__ import annotations

import contextlib
from collections.abc import Container
from pathlib import Path
from typing import Any

from daedalus.core import history, items, messages, plain, planruns, versions, worktree
from daedalus.core.versions import ADD, ASIDE, BACK, DROP, OUT, PICKUP
from daedalus.core.worktree import WorktreeError
from daedalus.terminal import trying
from daedalus.terminal import versions as acts
from daedalus.terminal.versions import BUILDING, IN, NOTES, OWN, READY, SET_ASIDE, START, STUCK, TAKEN_OUT, YOURS, Point, Work

from . import describe, versioncontrol, versioning, waiting
from .orchestrator import plan_view

CHECKS = "checks"  # its parts are done, and it's tried together with everything else
WAITS_FOR_HIM = ("question", "checkin", "setup", "needs_revision")  # a run that stopped for one of these doesn't go on by itself
TONES = {STUCK: "warn", READY: "good", YOURS: "good"}


class _Now:
    """The project as it is at this moment, read once for a whole page."""

    def __init__(self, session: Any, settling: Container[str] = (), waits: list[dict[str, Any]] | None = None) -> None:
        self.session, self.repo = session, session.active_repo
        p = acts._Project.read(session)
        self.works, self.points = acts.works(session, p), acts.points(session, p)
        self.needs = {n["key"]: n for n in (versioncontrol.needs(session, settling, self.works) if waits is None else waits)}
        self.at = {s: n for n, q in enumerate(self.points) for s in q.steps}


def state(now: _Now, w: Work) -> str:
    """Where it is, for him. ★ From the run's own record and what's waiting for him, never from what was said about it."""
    if w.state == READY:
        need = now.needs.get(w.key)
        if need is None:
            return STUCK if _asks(now.session, w) else CHECKS
        return STUCK if need["why"] else READY
    if w.state == BUILDING and w.run is not None:
        if w.run.status == "stopped" and w.run.stop_reason in WAITS_FOR_HIM:
            return STUCK
        rows = planruns.tasks(w.run.id)
        return CHECKS if w.run.status == "running" and rows and all(t.finished for t in rows) else BUILDING
    return w.state


def _asks(session: Any, w: Work) -> bool:
    """Whether a question about it is open, which he answers in Decisions."""
    return w.run is not None and (bool(_question(session, w)) or any(m.plan_run == w.run.id for m in messages.unsettled(session.active)))


def _question(session: Any, w: Work) -> str:
    """The first of his decisions about it, by its id, or ""."""
    return next((i.id for i in items.waiting(session.active) if w.run is not None and i.plan_run == w.run.id and i.kind in acts.ASKS), "")


def _from(now: _Now, w: Work, to: int | None) -> int:
    """The point it left from: where its first part started, or where its branch and main parted."""
    bases = [t.base for t in planruns.tasks(w.run.id) if t.base] if w.run is not None else []
    if found := [now.at[b] for b in bases if b in now.at]:
        at = min(found)
    else:
        at = None
        if w.tip:
            with contextlib.suppress(WorktreeError):
                against = history.parent(now.repo, w.steps[0]) if w.steps else worktree.checkout_head(now.repo)
                at = now.at.get(worktree.merge_base(now.repo, against, w.tip))
        if at is None:
            at = len(now.points) - 1 if to is None else to - 1
    return max(0, at if to is None else min(at, to - 1))


def _parts(session: Any, w: Work) -> list[str]:
    """Each finished part, in plain words; "" for one that has none."""
    if w.run is None:
        return []
    adds: dict[str, str] = {}
    with contextlib.suppress(OSError, ValueError):
        adds = {t.id: t.adds for t in plan_view(session, w.run).tasks}
    out = []
    for t in planruns.tasks(w.run.id):
        if t.finished:
            said = describe.one_line(adds.get(t.task_id, ""), 90)
            out.append(said if not plain.technical(said) else "")
    return out


def tree(session: Any, settling: Container[str] = (), waits: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    now = _Now(session, settling, waits)
    works = []
    for w in now.works:
        to = now.at.get(w.steps[-1]) if w.steps else None
        s = state(now, w)
        works.append({"key": w.key, "title": w.title, "state": s, "said": describe.TREE_STATE[s], "tone": TONES.get(s, ""), "from": _from(now, w, to), "to": to,
                      "parts": [t or describe.part_named(n) for n, t in enumerate(_parts(session, w), 1)]})
    return {"works": works, "points": [{"key": q.key, "what": q.what, "title": q.title, "day": describe.day(q.at)} for q in now.points]}


# What a line or a point is, when he presses it ------------------------------------------------------------------------------------------

def together(session: Any, w: Work) -> bool:
    """★ Whether a whole run of the tests passed on exactly this together with the code in the project today."""
    repo = session.active_repo
    code = history.code_of(repo, worktree.checkout_head(repo))
    if w.state == IN:
        last = [a for a in versions.actions(session.active) if a.status in ("done", "undone") and a.target and a.detail.get("checked")]
        with contextlib.suppress(WorktreeError):
            return any(history.code_of(repo, a.target) == code for a in reversed(last))
        return False
    if w.run is None or w.run.status != "done" or not w.tip:
        return False
    with contextlib.suppress(WorktreeError):  # its last check ran on all of it, and the project has no newer code than it was built on
        return history.code_of(repo, worktree.merge_base(repo, worktree.checkout_head(repo), w.tip)) == code
    return False


def item(session: Any, key: str, settling: Container[str] = ()) -> dict[str, Any] | None:
    """One line or point: what it is, where it stands, what was checked, and what he can do. None if it isn't there any more."""
    now = _Now(session, settling)
    if (w := next((w for w in now.works if w.key == key), None)) is not None:
        return _line(now, w)
    if (q := next((q for q in now.points if q.key == key), None)) is not None:
        return _point(now, q)
    return None


def _about(session: Any, w: Work) -> str:
    if w.run is not None:
        with contextlib.suppress(OSError, ValueError):
            said = describe.one_line(plan_view(session, w.run).summary, 200)
            if said and not plain.technical(said, (w.title,)):
                return said
    return describe.TREE_ABOUT.get(w.kind, "")


def _button(label: str, do: str, **args: Any) -> dict[str, Any]:
    return {"label": label, "do": do, "args": args}


def _line(now: _Now, w: Work) -> dict[str, Any]:
    s, words = state(now, w), describe.VC_BUTTONS
    need, one = now.needs.get(w.key), {"keys": [w.key], "given": acts.seen(now.session, w.key)}
    notes, buttons = [], []
    if need is not None:
        notes, buttons = [need["text"]], list(need["buttons"])
    elif s in (STUCK, CHECKS, BUILDING):
        if s == STUCK and w.run is not None:
            asks = _asks(now.session, w)
            notes = [describe.STUCK_WHY["failed" if w.run.status == "failed" else "question" if asks else w.run.stop_reason if w.run.stop_reason in describe.STUCK_WHY else "failed"]]
            if asks:
                buttons.append(_button(words["see_question"], "open", where="decisions", ref=_question(now.session, w)))
        elif s == BUILDING and w.run is not None and w.run.status == "stopped":
            notes = [describe.STUCK_WHY.get(w.run.stop_reason or "", describe.STUCK_WHY["interrupted"])]
        if w.tip:
            buttons.append(_button(words["try_so_far"], versioning.TRY, keys=[w.key]))
        buttons.append(_button(words["aside"], ASIDE, **one))
    elif s == IN:
        buttons = [_button(words["try_in"], versioning.TRY, keys=[w.key]), _button(words["out"], OUT, **one)]
    elif s == TAKEN_OUT:
        buttons = [_button(words["add_back"], ADD, **one)]
    elif s == SET_ASIDE:
        buttons = [_button(words["pickup"], PICKUP, **one)]
    elif s == YOURS:
        buttons = [_button(words["try_so_far"], versioning.TRY, keys=[w.key]), _button(words["add"], ADD, **one)]
    if w.kind == "copy" and w.slug:  # ★ finished or not, it's his to remove (commit 25e)
        buttons.append(_button(words["remove"], DROP, **one))
    if w.key in trying.live(now.session.active):
        buttons.append(_button(words["stop"], versioning.STOP, keys=[w.key]))
    if w.run is not None:
        buttons.append(_button(words["plan"], "open", where="plan", ref=f"{w.run.slug}-v{w.run.version}"))
    checks = [] if w.run is None or w.run.status != "done" else list(need["checks"] if need is not None else waiting.finished_checks(now.session, w.run))
    if together(now.session, w):
        checks.insert(0, {"ok": True, "text": describe.WORKS_TOGETHER})
    folder = {}
    if w.kind == "copy" and (rec := worktree.records(now.session.active).get(w.slug)) is not None:
        folder = {"line": str(Path(rec.path))}
    return {"key": w.key, "title": w.title, "said": describe.TREE_STATE[s], "tone": TONES.get(s, ""), "about": _about(now.session, w), "notes": notes, "checks": checks,
            "parts": [t for t in _parts(now.session, w) if t], "buttons": buttons, **folder}


def _point(now: _Now, q: Point) -> dict[str, Any]:
    words, last = describe.VC_BUTTONS, now.points[-1].key == q.key
    given = acts.seen(now.session)
    buttons = [_button(words["as_it_was"], versioning.TRY, keys=[f"step:{q.steps[0]}"])]
    if q.what == OWN and "@" not in q.key:
        buttons.append(_button(words["out"], OUT, keys=[q.key], given=acts.seen(now.session, q.key)))
    if q.what in (acts.WENT_OUT, acts.WENT_BACK) and q.key.startswith("did:"):
        a = versions.action(q.key[4:].partition("@")[0])
        if acts.can_undo(a):
            buttons.append(_button(words["undo"], versioning.UNDO, ref=a.id))
    if not last and q.what != NOTES:
        buttons.append(_button(words["go_back"], BACK, ref=q.steps[0], given=given))
    about = [describe.POINT_IS_NOW if last else describe.POINT_THEN]
    if q.what in (OWN, NOTES) and len(q.steps) > 1:
        about.insert(0, describe.point_made_of(len(q.steps)))
    return {"key": q.key, "title": q.title, "said": describe.day(q.at), "tone": "", "about": " ".join(about), "notes": [], "checks": [], "parts": [], "buttons": buttons,
            "start": q.what == START}


__all__ = ["item", "state", "together", "tree"]
