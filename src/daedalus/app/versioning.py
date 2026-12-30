"""When a version action is carried out and when he's asked first (commit 25.0), for every front end, and what he's told.

★ It acts at once when he asked for it, one thing fits, and it can be undone. ★ It asks once before sending, going back, tidying up, moving
his edits, removing a copy, letting something go that looks like a key, and anything about more than one thing. A yes is tied to what he was shown (``versions.seen``) and counts once.
★ Everything said here is made from the records after the server did it; nothing says "done" before that.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from daedalus.core import versions, worktree
from daedalus.core.session import Session
from daedalus.core.versions import ADD, ASIDE, BACK, COPY, DROP, KEEP, OUT, PICKUP, SAFE, SEND, TIDY, Action, Asked
from daedalus.terminal import closing, fixes, sending, trying
from daedalus.terminal import versions as acts
from daedalus.terminal.versions import Refused, VersionError

from . import describe

TRY, STOP, UNDO, START = "try", "stop", "undo", "start"
SAFE_ADD, PAGES = "safe_add", "pages"  # questions of its own: whether what looks like a key may go in, and whether a copy he tries may open a page
MANY = (ADD, OUT, ASIDE, PICKUP)  # ★ about more than one thing, each of these is asked first (commit 25e)
KINDS = (*versions.KINDS, TRY, STOP, UNDO, START)


@dataclass(frozen=True)
class Outcome:
    """What came of it: ``did`` (what happened, from the records), ``ask`` (a question, nothing happened), ``no`` (why nothing did) or ``try``."""

    what: str
    text: str
    action: Action | None = None
    asked: Asked | None = None
    trying: trying.Trying | None = None
    detail: str = ""  # the technical side, for the records
    choices: tuple[dict[str, Any], ...] = ()  # buttons that would do it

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
        if e.why == "keys" and e.marks:  # ★ only he can say that it's no key, or that the old one doesn't work any more
            return _ask(session, *((SAFE, {"marks": e.marks}) if kind == SEND else (SAFE_ADD, {"marks": e.marks, "kind": kind, "keys": keys, "ref": ref})),
                        acts.seen(session, *keys, exact=True), str(e))
        return Outcome("no", str(e), detail=e.detail)


def _do(session: Session, kind: str, keys: tuple[str, ...], title: str, ref: str, given: str | None, runner: Any, stop: Callable[[str], None]) -> Outcome:
    if kind not in KINDS:
        raise VersionError(describe.VERSION_CANT)
    acts._still(session, given, *keys)
    if kind in (*MANY, TRY, STOP, DROP, START) and not keys:
        raise VersionError(describe.VERSION_NOT_THERE)
    if kind == DROP:
        found = [acts.find(session, k) for k in keys]
        if any(w.kind != "copy" for w in found):
            raise VersionError(describe.VERSION_CANT)
        return _ask(session, DROP, {"keys": keys}, acts.seen(session, *keys), describe.version_ask_drop([w.title for w in found], acts.not_kept(session, keys)))
    if kind in MANY and len(keys) > 1:
        names = [acts.find(session, k).title for k in keys]
        return _ask(session, kind, {"keys": keys}, acts.seen(session, *keys), describe.version_ask_many(kind, names))
    if kind == ADD:
        return _did(_after(session, acts.add(session, keys[0], runner=runner, given=given)))
    if kind == OUT:
        return _did(acts.take_out(session, keys, runner=runner, given=given))
    if kind == ASIDE:
        return _did(_set_aside(session, keys[0], stop))
    if kind == PICKUP:
        return _did(acts.pick_up(session, keys[0], given=given))
    if kind == COPY:
        return _did(acts.separate_copy(session, describe.copy_named(title or describe.YOUR_COPY, versions.copies(session.active).values())))
    if kind == START:  # ★ his press, on one of the ways the project itself has now, and never another line
        if title not in trying.offers(session, keys[0]):
            raise VersionError(describe.VERSION_MOVED_ON)
        versions.set_setting(session.active, "start", title)
        versions.set_setting(session.active, "start_kind", "web")
    if kind == TRY and not versions.setting(session.active, "start") and (ways := trying.offers(session, keys[0])):
        return Outcome("no", describe.try_how(ways), choices=tuple({"label": describe.start_with(w), "do": START, "args": {"keys": [keys[0]], "title": w}} for w in ways))
    if kind in (TRY, START):
        got = trying.start(session, keys[0])
        if got.wants_page:
            return _ask(session, PAGES, {"keys": keys[:1]}, acts.seen(session, keys[0]), describe.try_ask_pages(got.title))
        return Outcome("try", got.said, trying=got, detail=got.detail)
    if kind == STOP:
        ended = [k for k in keys if trying.stop(session.active, k)]
        return Outcome("did", describe.TRY_STOPPED) if ended else Outcome("no", describe.TRY_NOT_RUNNING)  # ★ never "closed" about nothing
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
        sending.refuse_keys(session, at)
        return _ask(session, SEND, {}, acts.seen(session, exact=True), describe.version_ask_send(at.who, at.theirs, bool(at.there)))
    raise VersionError(describe.VERSION_CANT)


def _set_aside(session: Session, key: str, stop: Callable[[str], None]) -> Action:
    w = acts.find(session, key)
    if w.run is not None and w.run.status == "running":
        stop(w.run.id)
    return acts.set_aside(session, key)


def settle(session: Session, aid: str, yes: bool, *, runner: Any = None, stop: Callable[[str], None] = lambda _run: None) -> Outcome:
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
        if a.kind == DROP:
            for k in args["keys"]:
                trying.stop(session.active, k)
            return _did(acts.drop_copies(session, args["keys"], given=a.seen))
        if a.kind in (SAFE, SAFE_ADD):  # ★ his word on exactly the content he was told of; what he'd asked for goes on from there
            given = args.get("keys", ())
            acts._still(session, a.seen, *given, exact=True)
            acts.say_safe(session, args["marks"])
            return do(session, SEND, runner=runner) if a.kind == SAFE else do(session, args["kind"], keys=tuple(given), ref=args["ref"], runner=runner)
        if a.kind == PAGES:
            versions.set_setting(session.active, "pages", "yes")
            return do(session, TRY, keys=tuple(args["keys"]))
        if a.kind == ADD:
            return _all(session, args["keys"], a.seen, lambda k: _after(session, acts.add(session, k, runner=runner)))
        if a.kind == ASIDE:
            return _all(session, args["keys"], a.seen, lambda k: _set_aside(session, k, stop))
        if a.kind == PICKUP:
            return _all(session, args["keys"], a.seen, lambda k: acts.pick_up(session, k))
    except VersionError as e:
        if str(e) == describe.VERSION_MOVED_ON:
            versions._do("UPDATE version_asks SET status = 'stale' WHERE id = ?", aid)
        return Outcome("no", str(e), detail=e.detail)
    return Outcome("no", describe.VERSION_CANT)


def _all(session: Session, keys: list[str], given: str, one: Callable[[str], Action]) -> Outcome:
    """One at a time; what's added is each checked on what the one before left. The first that doesn't work ends it, and he's told how far it got."""
    acts._still(session, given, *keys)
    done: list[Action] = []
    for k in keys:
        try:
            done.append(one(k))
        except VersionError as e:
            if e.why == "keys" and e.marks:
                asked = _ask(session, SAFE_ADD, {"marks": e.marks, "kind": ADD, "keys": [k], "ref": ""}, acts.seen(session, k, exact=True), str(e))
                return Outcome("did" if done else "ask", " ".join([*(describe.version_done(a) for a in done), str(e)]), done[-1] if done else None, asked.asked, detail=e.detail)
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
