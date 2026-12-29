"""When a version action is carried out and when he's asked first (commit 25.0), for every front end, and what he's told.

★ It acts at once when he asked for it, one thing fits, and it can be undone. ★ It asks once before sending, going back, tidying up, moving
his edits, and anything about more than one thing. A yes is tied to what he was shown (``versions.seen``) and counts once.
★ Everything said here is made from the records after the server did it; nothing says "done" before that.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from daedalus.core import versions, worktree
from daedalus.core.session import Session
from daedalus.core.versions import ADD, ASIDE, BACK, COPY, KEEP, OUT, PICKUP, SEND, TIDY, Action, Asked
from daedalus.terminal import closing, fixes, sending, trying
from daedalus.terminal import versions as acts
from daedalus.terminal.versions import Refused, VersionError

from . import describe

TRY, STOP, UNDO = "try", "stop", "undo"
KINDS = (*versions.KINDS, TRY, STOP, UNDO)


@dataclass(frozen=True)
class Outcome:
    """What came of it: ``did`` (what happened, from the records), ``ask`` (a question, nothing happened), ``no`` (why nothing did) or ``try``."""

    what: str
    text: str
    action: Action | None = None
    asked: Asked | None = None
    trying: trying.Trying | None = None
    detail: str = ""  # the technical side, for the records

    @property
    def undo(self) -> str | None:
        return self.action.id if self.action is not None and acts.can_undo(self.action) else None


def _did(a: Action) -> Outcome:
    return Outcome("did", describe.version_done(a), a)


def _ask(session: Session, kind: str, args: dict[str, Any], seen: str, text: str) -> Outcome:
    return Outcome("ask", text, asked=versions.ask(session.active, kind, args, seen, text))


def do(session: Session, kind: str, *, keys: tuple[str, ...] = (), title: str = "", ref: str = "", given: str | None = None, runner: Any = None,
       stop: Callable[[str], None] = lambda _run: None) -> Outcome:
    """What he pressed or said. ``given``: what he was shown it in. ``ref``: the commit to go back to, or the action to undo. ``stop``: ends a
    plan that's running, and returns when it has."""
    try:
        return _do(session, kind, tuple(dict.fromkeys(keys)), title, ref, given, runner, stop)
    except VersionError as e:
        if e.why == "needed":
            both = (*keys, *e.needs)
            return _ask(session, OUT, {"keys": both}, acts.seen(session, *both), describe.version_ask_needed(str(e)))
        if e.why == "edits" and kind in (ADD, OUT, BACK, SEND) and not any(worktree._under_vault(f) for f in e.files):
            return _ask(session, KEEP, {"files": e.files}, acts.edits_seen(session, e.files), describe.version_ask_keep(str(e)))
        return Outcome("no", str(e), detail=e.detail)


def _do(session: Session, kind: str, keys: tuple[str, ...], title: str, ref: str, given: str | None, runner: Any, stop: Callable[[str], None]) -> Outcome:
    if kind not in KINDS:
        raise VersionError(describe.VERSION_CANT)
    acts._still(session, given, *keys)
    if kind in (ADD, OUT, ASIDE, PICKUP, TRY, STOP) and not keys:
        raise VersionError(describe.VERSION_NOT_THERE)
    if kind in (ADD, OUT) and len(keys) > 1:
        names = [acts.find(session, k).title for k in keys]
        return _ask(session, kind, {"keys": keys}, acts.seen(session, *keys), describe.version_ask_many(kind, names))
    if kind == ADD:
        return _did(_after(session, acts.add(session, keys[0], runner=runner, given=given)))
    if kind == OUT:
        return _did(acts.take_out(session, keys, runner=runner, given=given))
    if kind == ASIDE:
        w = acts.find(session, keys[0])
        if w.run is not None and w.run.status == "running":
            stop(w.run.id)
        return _did(acts.set_aside(session, keys[0]))
    if kind == PICKUP:
        return _did(acts.pick_up(session, keys[0], given=given))
    if kind == COPY:
        return _did(acts.separate_copy(session, title or describe.YOUR_COPY))
    if kind == TRY:
        got = trying.start(session, keys[0])
        return Outcome("try", got.said, trying=got, detail=got.detail)
    if kind == STOP:
        return Outcome("did" if trying.stop(keys[0]) else "no", describe.TRY_STOPPED)
    if kind == UNDO:
        return _did(acts.undo(session, ref, runner=runner))
    if kind == BACK:
        return _ask(session, BACK, {"ref": ref, "title": title}, acts.seen(session, exact=True), describe.version_ask_back(title))
    if kind == TIDY:
        found = acts.finished_copies(session)
        if not found:
            raise VersionError(describe.VERSION_NOTHING_TO_TIDY)
        mine = tuple(w.key for w in found)
        return _ask(session, TIDY, {"keys": mine}, acts.seen(session, *mine), describe.version_ask_tidy([w.title for w in found]))
    if kind == SEND:
        at = sending.look(session)
        if not at.mine and not at.theirs:
            raise VersionError(describe.SEND_NOTHING)
        if found := sending.keys_in(session.active_repo, at.main, at.there):
            raise VersionError(describe.send_keys(found), "; ".join(f"{p}: {w}" for p, w in found), why="keys")
        return _ask(session, SEND, {}, acts.seen(session, exact=True), describe.version_ask_send(at.who, at.theirs, bool(at.there)))
    raise VersionError(describe.VERSION_CANT)


def settle(session: Session, aid: str, yes: bool, *, runner: Any = None) -> Outcome:
    """His yes or no to one question. ★ Once, and only while everything is as he was shown it; otherwise it looks again and says so."""
    try:
        a = versions.asked(aid)
    except KeyError:
        return Outcome("no", describe.VERSION_NOT_THERE)
    if a.project != session.active or a.status != "open":
        return Outcome("no", describe.VERSION_ANSWERED)
    if not yes:
        versions.answer(aid, "dropped")
        return Outcome("no", describe.VERSION_LEFT)
    if not versions.answer(aid, "done"):
        return Outcome("no", describe.VERSION_ANSWERED)
    args = a.args
    try:
        if a.kind == OUT:
            return _did(acts.take_out(session, args["keys"], runner=runner, given=a.seen))
        if a.kind == BACK:
            return _did(acts.go_back(session, args["ref"], args["title"], given=a.seen))
        if a.kind == TIDY:
            return _did(acts.tidy_up(session, args["keys"], given=a.seen))
        if a.kind == KEEP:
            return _did(acts.keep_edits(session, args["files"], describe.YOUR_EDITS, given=a.seen))
        if a.kind == SEND:
            return _did(sending.send(session, runner=runner, given=a.seen))
        if a.kind == ADD:
            return _add_all(session, args["keys"], a.seen, runner)
    except VersionError as e:
        if str(e) == describe.VERSION_MOVED_ON:
            versions._do("UPDATE version_asks SET status = 'stale' WHERE id = ?", aid)
        return Outcome("no", str(e), detail=e.detail)
    return Outcome("no", describe.VERSION_CANT)


def _add_all(session: Session, keys: list[str], given: str, runner: Any) -> Outcome:
    """One at a time, each checked on what the one before left. The first that doesn't go in ends it, and he's told how far it got."""
    acts._still(session, given, *keys)
    done: list[Action] = []
    for k in keys:
        try:
            done.append(_after(session, acts.add(session, k, runner=runner)))
        except VersionError as e:
            return Outcome("did" if done else "no", " ".join([*(describe.version_done(a) for a in done), str(e)]), done[-1] if done else None, detail=e.detail)
    return Outcome("did", " ".join(describe.version_done(a) for a in done), done[-1])


def _after(session: Session, a: Action) -> Action:
    """The agents' own folders that nobody needs once it's in. ★ Only what's fully in the project."""
    for key in a.keys:
        if key.startswith("plan:"):
            closing.tidy(session, acts.find(session, key).run)
        elif key.startswith("fix:"):
            slug = next((s["wt_slug"] for s in fixes.all_open(session.active) if f"fix:{s['run_id']}" == key), None)
            if slug is not None:
                worktree.drop(session.registry, session.active, slug)
    return a


def finish(session: Session, runner: Any = None, order: Iterable[str] = ()) -> list[Action | Refused]:
    """What his setting adds by itself (B4), with the folders nobody needs any more gone."""
    return [_after(session, r) if isinstance(r, Action) else r for r in acts.add_finished(session, runner, order)]


__all__ = ["KINDS", "Outcome", "do", "finish", "settle"]
