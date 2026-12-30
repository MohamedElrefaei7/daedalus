"""What's still open in his idea (commit 26c), and what the page shows of it.

When he saves it, or a decision of his changes, the orchestrator goes through it once and lists what it leaves open, each with the line it comes from,
and which of its lines he decided otherwise about since. ★ The server looks up every line and every decision before it keeps one. ★ It's a quiet list:
nothing here asks him anything. A question becomes a choice only in a plan that needs it, and he can answer any of them whenever he likes."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable

from daedalus.core import accept, gate, idea, plain, planruns, rework, versions
from daedalus.core.schema import PRODUCT
from daedalus.core.session import Session
from daedalus.terminal import followed

from . import briefing, describe
from .briefing import Couldnt, Job, Wrong
from .looking import _S, _obj

if TYPE_CHECKING:
    from .state import App

log = logging.getLogger("daedalus.ideas")

LOOK_S = 240.0
QUIET_S = 15.0  # he's still writing in Obsidian
MOST_OPEN = 40

LIST_OPEN = {"name": "list_open", "description": (
    "What his idea leaves open, once. open is a list of {question, line}: something that has to be settled before it can be built and that he hasn't settled, in the order "
    "of his text. That's what he says he isn't sure of (\"I think 20 trips is enough, but…\"), what he calls a placeholder or a work in progress, what he gives only as an "
    "example, and any number, amount, name, wording, rule, price or look that somebody using it would notice and that the idea needs but doesn't say (\"some more seconds\": how "
    f"many?). question: one short question to him in everyday words, at most {plain.LIMITS['question']} characters, about one thing. line: his exact words it comes from, copied letter for letter, as few as say it. "
    "★ Leave out what he settled, even in passing; what one of his decisions settles; and how anything is built, which isn't his to answer. Suggest nothing and answer nothing. "
    "later is a list of {line, decision}: his exact words that a decision of his has changed since, and that decision as '[[its name]]'; [] if none has. Every line and "
    "decision is looked up, and you're told what isn't there."),
    "parameters": _obj({"open": {"type": "array", "items": _obj({"question": _S, "line": _S}, ("question", "line"))},
                        "later": {"type": "array", "items": _obj({"line": _S, "decision": _S}, ("line", "decision"))}}, ("open", "later"))}
ASK = ("## What's still open in his idea?\n\nHis whole idea is in your instructions, under \"His idea\". Go through it line by line and hand in what it leaves open, with list_open. "
       "You don't need to look at the project for it.\n\n## What's decided already\n\n")


def decided_mark(session: Session) -> str:
    """Which decisions there are, and what they say."""
    said = repr(sorted((name, title, text) for name, (_fm, title, text) in followed._accepted(session).items()))
    return hashlib.sha256(said.encode()).hexdigest()


def checked(session: Session, text: str, args: dict[str, Any], tries: list[int]) -> tuple[list[tuple[str, str]], list[tuple[str, str, str]]]:
    """★ Every line is in the idea and every decision is accepted. It's told once what isn't; after that, what doesn't hold is left out."""
    open_, later, wrong_ = [], [], []
    for n, x in enumerate(args["open"] if isinstance(args["open"], list) else [], 1):
        x = x if isinstance(x, dict) else {}
        said, line = " ".join(str(x.get("question") or "").split()), str(x.get("line") or "")
        no = [] if idea.is_in(line, text) and len(line) <= idea.MAX_LINE else ["line isn't in his idea: copy his exact words, as few as say it"]
        no += [f"question: {'; '.join(p)}"] if (p := plain.problems(said, "question")) else []
        if no:
            wrong_.append(f"open[{n}]: {'; '.join(no)}")
        else:
            open_.append((said, idea.bare(line)))
    for n, x in enumerate(args["later"] if isinstance(args["later"], list) else [], 1):
        x = x if isinstance(x, dict) else {}
        line, name = str(x.get("line") or ""), str(x.get("decision") or "").strip()
        v = gate.check_basis(session, PRODUCT, "what he decided since", name if name.startswith("[[") else f"[[{name}]]")
        if not idea.is_in(line, text) or not isinstance(v, gate.OK) or not v.ref.startswith(f"{session.active}:decisions/"):
            wrong_.append(f"later[{n}]: " + ("line isn't in his idea" if not idea.is_in(line, text) else f"{name} isn't an accepted decision of this project"))
            continue
        ref = v.ref.partition(":")[2][:-3]
        _fm, title, said = followed._accepted(session)[followed._stem(ref)]
        later.append((idea.bare(line), describe.one_line(said or title, idea.MAX_SAID), f"[[{ref}]]"))
    if len(open_) > MOST_OPEN:
        wrong_.append(f"open has {len(open_)}; the {MOST_OPEN} that matter most are enough")
    if wrong_ and not tries:
        tries.append(1)
        raise Wrong("Nothing was taken. Put these right, or leave them out, and call list_open again:\n- " + "\n- ".join(wrong_))
    return open_[:MOST_OPEN], later


def look(app: "App", session: Session, stopped: Callable[[], bool]) -> None:
    """★ One look at the idea as it is now. Whatever goes wrong is kept and said, and it isn't tried again by itself."""
    idea.keep(session)
    now, mark = idea.read(session), decided_mark(session)
    if now is None:
        return
    idea.looking(session.active, now.sha, mark)
    why = ""
    try:
        job, tries = Job(session, LIST_OPEN, lambda args: checked(session, now.text, args, tries)), []
        if briefing.turn(app, session, "", job, ASK + briefing.decided(session), LOOK_S, stopped, run_id=f"idea-{session.active}-{datetime.now():%Y%m%d}"):
            idea.found(session, now.text, *job.result)
        else:
            why = "nothing"
    except Couldnt as e:
        why = e.why
        log.info("his idea wasn't gone through: %s", e)
    idea.looking(session.active, now.sha, mark, idea.FAILED if why else idea.DONE, why)


class Ideas:
    """``app.ideas``: it goes through his idea in the background, once for each text and each set of decisions."""

    def __init__(self, app: "App", changed: Callable[[], None] = lambda: None) -> None:
        self.app, self.changed = app, changed
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.halt = threading.Event()
        self.seen: Any = None  # what was there at the last nudge that had nothing to do

    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def nudge(self, again: bool = False) -> bool:
        """★ Whether it started: his idea, or a decision of his, isn't what was looked at last. ``again``: he pressed Try again."""
        session = self.app.session
        glance = _glance(session)
        if self.halt.is_set() or self.busy() or (glance == self.seen and not again):
            return False
        with self.lock:
            try:
                now = idea.read(session)
                if now is not None and not again and time.time() - (session.active_vault / idea.IDEA).stat().st_mtime < QUIET_S and not _saved(session, now):
                    return False  # it isn't seen yet: the next nudge looks again
                last, mark = idea.look(session.active), decided_mark(session) if now else ""
            except (idea.IdeaError, OSError):
                now = None
            if now is None or (not again and last is not None and last.status != idea.LOOKING and (last.idea, last.decided) == (now.sha, mark)):
                self.seen = glance
                return False
            self.thread = threading.Thread(target=self._work, args=(replace(session, worktree=None, writes=(), can_run=()),), name="daedalus-idea", daemon=True)
            self.thread.start()
        self.changed()
        return True

    def _work(self, session: Session) -> None:
        try:
            look(self.app, _his(session), self.halt.is_set)
        except KeyboardInterrupt:
            pass  # Daedalus is closing: the next start looks again
        except Exception:  # noqa: BLE001 - ★ he's told, and nothing goes on by itself
            log.exception("his idea couldn't be gone through")
            if (was := idea.look(session.active)) is not None:
                idea.looking(session.active, was.idea, was.decided, idea.FAILED, "error")
        finally:
            self.changed()

    def close(self, timeout: float = 5.0) -> None:
        self.halt.set()
        if self.thread is not None:
            self.thread.join(timeout)


def _his(session: Session) -> Session:
    """★ ``idea.keep`` puts what he wrote in Obsidian into the history, to the letter: that's his write, so it isn't a working agent's session."""
    return replace(session, writes=None, can_run=None)


def _saved(session: Session, now: idea.Idea) -> bool:
    return idea._kept(session) == now.text.encode("utf-8")


def _glance(session: Session) -> tuple[Any, ...]:
    """Cheap: whether anything a look depends on may have changed."""
    out: list[Any] = [session.active]
    for p in (session.active_vault / idea.IDEA, *sorted((session.active_vault / "decisions").glob("*.md"))):
        try:
            st = p.stat()
            out.append((p.name, st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    return tuple(out)


def mark(session: Session) -> str:
    """What the page shows of it, for the watcher: it's sent again when this changes."""
    last = idea.look(session.active)
    return repr((_glance(session)[1:2] if (session.active_vault / idea.IDEA).exists() else (), last, idea.points(session.active)))


# What the page shows ------------------------------------------------------------------------------------------------------

def shown_open(session: Session) -> list[idea.Point]:
    """Questions of the idea first, in its own order, then the placeholders that are in the project or on their way."""
    now = idea.read(session)
    text = idea.flat(now.text).casefold() if now else ""
    rows = [p for p in idea.points(session.active, idea.WAITS) if p.kind == idea.OPEN]
    return sorted(rows, key=lambda p: text.find(idea.flat(p.line).casefold())) + placeholders(session)


def placeholders(session: Session) -> list[idea.Point]:
    """What stands in for something of his now. ★ Not what was taken out with its work: it's here again when that's put back."""
    out = {k.partition(":")[2] for k in versions.taken_out(session.active)}
    runs, before = {r.id: r for r in planruns.runs(session.active)}, rework.carried(session.active)
    gone = out | {i for i in before if i in runs and any(runs[o].slug == runs[i].slug and runs[o].version > runs[i].version for o in out if o in runs)}
    return [p for p in idea.points(session.active, idea.WAITS) if p.kind == idea.PLACEHOLDER and p.plan_run not in gone]


def view(session: Session) -> dict[str, Any]:
    """The first card on the Plans page. ★ His text is the text itself; everything else stands beside it."""
    words = describe.IDEA_WORDS
    try:
        now = idea.read(session)
    except idea.IdeaError:
        return {"words": words, "text": "", "sha": "", "wrong": describe.IDEA_REFUSED["unreadable"], "beside": [], "open": [], "heading": "", "state": "", "again": False, "earlier": [], "most": idea.MOST}
    last, busy = idea.look(session.active), ""
    if now is not None:
        stale = last is None or last.idea != now.sha
        busy = describe.IDEA_LOOKING if last is None or stale or last.status == idea.LOOKING else describe.idea_failed(last.why) if last.status == idea.FAILED else ""
    beside = [{"line": p.line, "says": describe.decided_since(p.said) if p.kind == idea.LATER else describe.settled_since(p.said), "ref": p.decision or ""}
              for p in idea.points(session.active) if p.kind == idea.LATER or p.kind == idea.OPEN and p.status == idea.SETTLED]
    left = shown_open(session)
    return {"words": words, "text": now.text if now else "", "sha": now.sha if now else "", "wrong": "", "beside": beside if now else [], "most": idea.MOST,
            "open": [{"id": p.id, "question": describe.stands_in(p.said, p.stands or "") if p.kind == idea.PLACEHOLDER else p.said, "line": p.line} for p in left],
            "heading": describe.still_open(len(left)) if left else describe.NOTHING_OPEN if now and not busy else "", "state": busy,
            "again": now is not None and last is not None and last.status == idea.FAILED and last.idea == now.sha,
            "earlier": [{"commit": b.commit, "when": describe.day_of(b.at)} for b in idea.before(session)]}


def answer(session: Session, pid: str, words: str) -> tuple[idea.Point, accept.Decided]:
    """★ His words become an accepted decision, whole, and the point is settled by it."""
    p = idea.point(session, pid)
    if p.status != idea.WAITS or p.kind == idea.LATER:
        raise idea.IdeaError("settled")
    done = accept.answer_idea(session, p, words)
    idea.settle(p.id, f"[[{done.decision_ref.partition(':')[2][:-3]}]]")
    return p, done


__all__ = ["Ideas", "answer", "checked", "decided_mark", "look", "mark", "placeholders", "shown_open", "view"]
