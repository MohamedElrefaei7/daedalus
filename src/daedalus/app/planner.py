"""A plan the orchestrator and Claude write together (commit 23e).

Mohamed's words → the orchestrator's briefing → Claude, started for this one conversation → at most three rounds → a plan that waits for
him. ★ The server runs it: it starts and stops Claude, does every check code can do, counts the rounds, and writes down each step. Neither of
the two can end up anywhere else: Claude has six tools (``connection``), and the orchestrator has one thing to hand in at a time (``briefing``).

★ Nothing here goes on by itself. When Claude's usage or today's cap is out, when it took too long, or when anything looks wrong, planning
pauses with the reason, and only his Try again goes on: with the same Claude session where there is one."""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
import uuid
from typing import TYPE_CHECKING, Any, Callable

from daedalus import toolset
from daedalus.core import activity, idea, planning, plans, queue, tools
from daedalus.core.errors import ProposalError
from daedalus.core.session import Session
from daedalus.terminal import claude
from daedalus.terminal.claude import ClaudeStopped

from . import briefing, describe, looking, reading, ready
from .connection import Connection

if TYPE_CHECKING:
    from .state import App

log = logging.getLogger("daedalus.planning")

MOST_QUESTIONS = 10  # to the orchestrator, in one conversation
SEARCH_HITS = 60
WRAP_UP_S = 20.0  # for Claude to finish its last sentence once the plan is in
GATE_S = 10.0


class Talk:
    """What Claude's tools do, for one conversation. ``session`` reads as Claude does: the secrets list is off limits."""

    def __init__(self, app: "App", session: Session, p: planning.Planning, stopped: Callable[[], bool], changed: Callable[[], None]) -> None:
        self.app, self.session, self.p, self.stopped, self.changed = app, looking._claude(session), p, lambda: self.over or stopped(), changed
        self.started = threading.Event()  # ★ set once the start-up message was checked: nothing is answered before
        self.over = False
        self.plan: str | None = None  # the plan's reference, once it's with Mohamed
        self.plan_at = 0.0
        self.lock = threading.Lock()  # one call at a time
        self.seen: briefing.Seen | None = None  # the plan as the orchestrator last looked at it; a new conversation starts with a whole look
        self.left_open = p.not_settled  # plain lines, from the last look at a plan

    def step(self, who: str, kind: str, line: str, full: str = "") -> None:
        planning.step(self.p.id, who, kind, line, full)
        self.changed()

    def open_for_calls(self) -> None:
        if not self.started.wait(GATE_S) or self.stopped() or self.plan is not None:
            raise ToolOver

    # Reading -----------------------------------------------------------------------------------------------------------

    def _keep(self, kind: str, target: str, sha: str | None, reason: str) -> None:
        if sha is not None and planning.hold(self.p.id, kind, target, sha, reason, given=False):
            self.step("claude", "read", reading.line(self.session, kind, target), f"{target}: {reason}")
        self._light()

    def _light(self) -> None:
        light(self.session, self.p.id)

    @staticmethod
    def _why(reason: Any) -> str:
        text = " ".join(reason.split())[:300] if isinstance(reason, str) else ""
        if not text:
            raise ValueError("reason says in one line what you need this for: Mohamed sees it")
        return text

    def read_file(self, path: str, reason: str, start_line: int = 1) -> dict[str, Any]:
        why = self._why(reason)
        rel = tools._repo_target(self.session, path, "path").rel
        sha = briefing.sha_now(self.session, "code", rel)  # ★ before it's read: a change in between shows as one, never the other way round
        out = toolset.read_code(self.session, rel, start_line)
        self._keep("code", out["path"] if "path" in out else rel, sha, why)
        return out

    def read_note(self, ref: str, reason: str) -> dict[str, Any]:
        why = self._why(reason)
        match = tools.resolve_ref(self.session, ref)
        target = f"{match.vault}:{match.rel_path}"
        sha = briefing.sha_now(self.session, "note", target)
        out = toolset.read_note(self.session, target)
        self._keep("note", target, sha, why)
        return out

    def search(self, query: str) -> dict[str, Any]:
        code = looking.search_code(self.session, query)
        return {"notes": toolset.search(self.session, query, 15)["hits"], "code": code["hits"][:SEARCH_HITS],
                **({"more": "narrow it: there are more lines like these"} if code["truncated"] or len(code["hits"]) > SEARCH_HITS else {})}

    def list_decisions(self) -> dict[str, Any]:
        return {"decisions": briefing.decisions(self.session), "note": "Accepted by Mohamed. Name one as a decision's basis when it settles it."}

    # Asking ------------------------------------------------------------------------------------------------------------

    def ask_orchestrator(self, question: str, about: str) -> dict[str, Any]:
        """★ What nothing settles comes back as a choice for Mohamed, with the id the plan has to name."""
        text = str(question or "").strip()[:2_000]
        if not text:
            raise ValueError("question is empty")
        with self.lock:
            if len(planning.questions(self.p.id)) >= MOST_QUESTIONS:
                raise ValueError(f"you've asked {MOST_QUESTIONS} questions, and that's the most: make what's still open a choice in the plan")
            self.step("claude", "asked", describe.claude_asked(text, about == "choice"), text)
            with activity.action(self.session, "ask", "agent", "orchestrator", through=True) as span:
                span.say("tool", f"✓\n{text}")  # its window has what it asked, and what came back
                got = briefing.answer(self.app, self.session, self.p, text, about == "choice", self.stopped)
                span.say("tool", f"✓\n{describe.answered_claude(got.text, bool(got.basis), about == 'choice')}")
            q = planning.asked(self.p.id, text, about == "choice", got.text if got.basis else None, got.basis or None)
        if got.basis:
            self.step("orchestrator", "answered", describe.orchestrator_answered(got.text), f"{got.text}\n\n{got.basis}")
            return {"question": q.id, "answer": got.text, "basis": got.basis}
        self.step("orchestrator", "his" if q.choice else "unknown", describe.FOR_HIM if q.choice else describe.DOESNT_KNOW, got.text)
        if q.choice:
            return {"question": q.id, "settled": False, "note": got.text or "Nothing accepted settles it.",
                    "do": "It's Mohamed's to choose. Put it in the plan as a decision with basis \"new\" and a choice for him, and name this question in submit_plan's questions."}
        return {"question": q.id, "settled": False, "note": got.text or "The orchestrator doesn't know.",
                "do": "Look for it yourself. If it turns out to be something to choose, make it a choice in the plan."}

    # Handing in --------------------------------------------------------------------------------------------------------

    def _moved(self) -> list[dict[str, str]]:
        """★ What Claude has that isn't what's there now."""
        out = []
        for h in planning.held(self.p.id):
            now = briefing.sha_now(self.session, h.kind, h.target)
            if now == h.sha256:
                continue
            if now is None:
                planning.let_go(self.p.id, h.kind, h.target)
            out.append({"file": h.target, "now": "it's gone" if now is None else f"it changed: read it again with {'read_note' if h.kind == 'note' else 'read_file'}"})
        return out

    def _choices_missing(self, frontmatter: Any, named: list[dict[str, Any]]) -> list[str]:
        """★ Every choice nothing settled is one Mohamed gets to make, whatever Claude thinks of it now."""
        decisions = frontmatter.get("decisions") if isinstance(frontmatter, dict) else None
        decisions = decisions if isinstance(decisions, list) else []
        by_question = {str(x.get("question")): x.get("decision") for x in named if isinstance(x, dict)}
        out = []
        for q in planning.undecided(self.p.id):
            n = by_question.get(q.id)
            d = decisions[n - 1] if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(decisions) else None
            if not isinstance(d, dict):
                out.append(f"questions: {q.id} ({q.text[:200]}) was left to Mohamed, so one of the plan's decisions has to put it to him: name it, "
                           f"{{question: {q.id}, decision: <its number>}}")
            elif d.get("basis") != "new" and not str(d.get("basis", "")).startswith("[["):
                out.append(f"questions: decision {n} is for {q.id}, which nothing settled, so its basis is \"new\"")
        return out

    def _asked(self) -> list[str]:
        """His words, to the letter: what he wanted first, then every change he asked for."""
        if not self.p.plan:
            return [self.p.words]
        slug, v = plans.resolve(self.session, self.p.plan)
        before = plans.asked_of(plans._fm_of(plans._text_of(self.session, plans.versions(self.session, slug)[-1])))
        return [*before, *([self.p.words] if self.p.typed else [])]

    def submit_plan(self, slug: str, frontmatter: dict[str, Any], body: str, questions: list[dict[str, Any]], answers: list[dict[str, Any]] = ()) -> dict[str, Any]:  # type: ignore[assignment]
        with self.lock:
            return self._submit(slug, frontmatter, body, questions, list(answers))

    def _submit(self, slug: str, frontmatter: dict[str, Any], body: str, questions: list[dict[str, Any]], answers: list[dict[str, Any]]) -> dict[str, Any]:
        self.open_for_calls()
        if moved := self._moved():
            self.step("claude", "again", describe.LOOKS_AGAIN, "\n".join(f"{m['file']}: {m['now']}" for m in moved))
            return {"status": "look_again", "changed": moved, "message": "The project changed while you planned. Nothing was taken. Read these again, see whether your plan "
                                                                          "still fits, and hand it in again."}
        s, pid, held = self.session, self.p.id, planning.held(self.p.id)
        read = {h.target for h in held if h.kind == "code"}
        cap, asked = self.app.cfg.at(s.active_repo).cap(), self._asked()
        try:
            given, wrong = briefing.answers(s, self.p, asked, answers)
            missing = [*self._choices_missing(frontmatter, questions), *wrong]
            try:
                text = plans.check(s, slug, frontmatter, body, cap, plan_ref=self.p.plan, read_paths=read, asked=asked)
            except plans.PlanInvalid as e:
                raise plans.PlanInvalid(e.target, [*missing, *e.errors]) from None
            if missing:
                raise plans.PlanInvalid("the plan", missing)
        except plans.PlanInvalid as e:
            return {"status": "invalid", "errors": e.errors, "message": f"Nothing was taken. Fix every error listed (there are {len(e.errors)}) and hand the whole plan in again."}
        for oid, answer, basis in given:
            planning.settle_objection(pid, oid, planning.ANSWERED, answer, basis)
        if (n := planning.get(pid).rounds) < planning.ROUNDS:
            view = plans.view(text, "plans/plan-v1.md")
            self.step("claude", "plan", describe.claude_wrote(view.title, n + 1), "\n".join([text, *(f"{oid}: {answer} ({basis})" for oid, answer, basis in given)]))
            with activity.action(s, "show_plan", "agent", "orchestrator", through=True) as span:
                now = briefing.seen(s, self.p, asked, text)  # ★ before the look: what changes while it looks is new to the next one
                found = briefing.review(self.app, s, self.p, asked, text, self.stopped, self.seen)
                self.seen = now if found is not None else self.seen
                # ★ A round is used only by an objection that holds. One that quotes words the plan doesn't have costs nothing, and neither does
                # one about what an earlier look had seen: that's for him, or goes along with another.
                n = planning.next_round(pid) if found is not None and found.sends_back else n
                back = found is not None and found.sends_back and n < planning.ROUNDS
                span.say("tool", f"✓\n{describe.went_back([x.plain for x in found.raised]) if back else describe.looked(None if found is None else found.open)}")
            if found is not None and found.dropped:
                self.step("orchestrator", "dropped", describe.objections_dropped(found.dropped),
                          "\n".join(f"- “{o.quote}”: {o.detail} ({o.evidence})" for o in planning.objections(pid) if o.status == planning.DROPPED_IT))
            if back:
                self.step("orchestrator", "back", describe.went_back([x.plain for x in found.raised]), "\n".join(f"- {x.id}: “{x.quote}”: {x.detail} ({x.evidence})" for x in found.raised))
                return {"status": "sent_back", "round": n, "of": planning.ROUNDS,
                        "problems": [{"objection": x.id, "about": x.about, "quote": x.quote, "detail": x.detail, "evidence": x.evidence} for x in found.raised],
                        "message": "The orchestrator sent it back. Look up each point's evidence. Put right what's right, answer what's wrong in answers, and hand the whole plan in again."}
            his = [o for o in planning.objections(pid) if o.status == planning.HIS]
            self.left_open = [*([describe.NOBODY_LOOKED] if found is None else []), *(describe.not_agreed(x.plain, x.answer) for x in his), *(x.plain for x in (found.raised if found else ()))]
            planning.note(pid, unsettled=self.left_open)
            self.step("orchestrator", "looked", describe.looked(None if found is None else found.open), "\n".join(f"- “{x.quote}”: {x.detail}" for x in (found.open if found else ())))
        return self._to_him(slug, frontmatter, body, cap, asked, held, read)

    def _to_him(self, slug: str, frontmatter: dict[str, Any], body: str, cap: float, asked: list[str], held: list[planning.Held], read: set[str]) -> dict[str, Any]:
        used = [{("note" if h.kind == "note" else "path"): h.target, "in_set": h.given, "reason": h.reason} for h in held]
        if self.stopped():
            raise KeyboardInterrupt
        more = {"context_used": used, "read_paths": read, "plain_words": True, "asked": asked}
        try:
            done = plans.revise(self.session, "claude", self.p.plan, frontmatter, body, cap, **more) if self.p.plan else \
                plans.submit(self.session, "claude", slug, frontmatter, body, cap, **more)
        except plans.PlanInvalid as e:  # something moved while it was looked at
            return {"status": "invalid", "errors": e.errors, "message": "Nothing was taken. Fix every error listed and hand the whole plan in again."}
        self.plan, self.plan_at = f"{done.slug}-v{done.version}", time.monotonic()
        planning.finish(self.p.id, self.plan, self.left_open)
        self.step("orchestrator", "ready", describe.PLAN_IS_READY)
        return {"status": "with_mohamed", "plan": self.plan, "message": "The plan is with Mohamed. You're done: stop here."}


class ToolOver(ValueError):
    def __init__(self) -> None:
        super().__init__("this conversation is over: stop here")


def light(session: Session, pid: str, on: bool = True) -> None:
    """The graph lights what Claude is working from, like anyone's."""
    with activity.acting("claude", session):
        activity.hold(f"planning-{pid}", session.active, [h.target for h in planning.held(pid)] if on else [])


class Planner:
    """``app.planner``, where the front end can show it. One conversation at a time in a project."""

    def __init__(self, app: "App", changed: Callable[[], None] = lambda: None) -> None:
        self.app, self.changed = app, changed
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.now: str | None = None  # the request being planned here
        self.halt = threading.Event()
        self.closing = False

    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    # His buttons ---------------------------------------------------------------------------------------------------------

    def new(self, words: str, typed: bool = True) -> planning.Planning:
        """★ A second press while one is planned starts nothing and leaves nothing behind."""
        with self.lock:
            self._free()
            p = planning.ask(self.app.session.active, words, typed=typed)
            try:
                return self._start(p.id)
            except ProposalError:
                planning.drop(p.id)
                raise

    def start(self, pid: str) -> planning.Planning:
        """What he asked for, or Try again."""
        with self.lock:
            self._free()
            if planning.get(pid).project != self.app.session.active:
                raise ProposalError("that request is another project's")
            return self._start(pid)

    def _free(self) -> None:
        if self.closing:
            raise ProposalError("Daedalus is closing")
        if self.busy() or planning.current(self.app.session.active) is not None:
            raise ProposalError(describe.ALREADY_PLANNING)

    def _start(self, pid: str) -> planning.Planning:
        p = planning.begin(pid)
        self.halt.clear()
        self.now = pid
        self.thread = threading.Thread(target=self._work, args=(p, self.app.session), name="daedalus-planner", daemon=True)
        self.thread.start()
        self.changed()
        return p

    def stop(self) -> None:
        if not self.busy():
            raise ProposalError("nothing is being planned here")
        self.halt.set()

    def close(self, timeout: float = 15.0) -> None:
        """★ Daedalus closes: Claude ends with it."""
        self.closing = True
        self.halt.set()
        if self.thread is not None:
            self.thread.join(timeout)

    # The conversation ----------------------------------------------------------------------------------------------------

    def _work(self, p: planning.Planning, session: Session) -> None:
        began, why = time.monotonic(), None
        talk = Talk(self.app, session, p, self.halt.is_set, self.changed)
        try:
            self._converse(talk, p, session)
        except KeyboardInterrupt:
            why = ("closed" if self.closing else "stopped", "", None)
        except ClaudeStopped as e:
            why = (e.why, e.text, e.until)
            if e.why in ready.OF_CLAUDE:
                ready.heard(e.why)
        except briefing.Couldnt as e:
            why = (e.why, str(e), None)
        except Exception as e:  # noqa: BLE001 - ★ whatever it is, he's told, and nothing goes on by itself
            log.exception("planning failed")
            why = ("ended", f"{type(e).__name__}: {e}", None)
        finally:
            talk.over = True
            held = talk.lock.acquire(timeout=10)  # ★ a plan being handed in right now is with him, or it isn't; never both
            try:
                planning.note(p.id, seconds=planning.get(p.id).seconds + time.monotonic() - began)
                light(session, p.id, on=False)
                if talk.plan is None and planning.pause(p.id, *(why or ("ended", "", None))):
                    planning.step(p.id, "claude", "paused", describe.planning_paused(planning.get(p.id), self._limits())[0], why[1] if why else "")
            finally:
                if held:
                    talk.lock.release()
                self.now = None
                self.changed()

    def _limits(self) -> tuple[int, int]:
        return self.app.cfg.plan_minutes, self.app.cfg.plan_turns

    def _converse(self, talk: Talk, p: planning.Planning, session: Session) -> None:
        program = claude.program()
        claude.signed_in(program)  # ★ before anything is spent
        ready.heard()
        before = briefing.old_plan(session, p)
        old = p.claude or self._carried_over(p)
        if old:
            try:
                return self._talk(program, talk, p, old, True, self._go_on(talk, p, before))
            except _NoSuchSession:
                log.info("Claude's session is gone; planning starts a new one")
        for h in planning.held(p.id):  # ★ a new Claude has none of it
            planning.let_go(p.id, h.kind, h.target)
        got = briefing.prepare(self.app, talk.session, p, before, talk.stopped)
        made = briefing.compose(talk.session, p, got, before, tuple(planning.questions(p.id)))
        for need, sha in made.given:
            planning.hold(p.id, need.kind, need.target, sha, need.reason, given=True)
        planning.note(p.id, unclear=list(got.unclear))
        talk.step("orchestrator", "chose", describe.chose(sum(n.kind == "code" for n, _ in made.given), sum(n.kind == "note" for n, _ in made.given)),
                  "\n".join([*(f"{n.target}: {n.reason}" for n, _ in made.given), *(ln[2:] for ln in made.left_out)]))
        light(session, p.id)
        self._talk(program, talk, p, str(uuid.uuid4()), False, made.text)

    def _carried_over(self, p: planning.Planning) -> str | None:
        """★ A change goes on in the conversation the plan came of, with what Claude has from it."""
        if not p.plan or (was := planning.of_plan(p.project, p.plan)) is None or not was.claude:
            return None
        for h in planning.held(was.id):
            planning.hold(p.id, h.kind, h.target, h.sha256, h.reason, h.given)
        return was.claude

    def _go_on(self, talk: Talk, p: planning.Planning, before: str) -> str:
        """What Claude hears when a conversation goes on."""
        moved, mark = talk._moved(), secrets.token_hex(6)
        note = briefing.idea_note(talk.session)
        his = ""  # ★ an earlier conversation may have started before he wrote his idea down
        if note not in {h.target for h in planning.held(p.id)} and (his := idea.told(talk.session, ids=True)):
            planning.hold(p.id, "note", note, briefing.sha_now(talk.session, "note", note) or "", "It's what he wants the project to be", given=True)
            his = f"\n\n{his}"
        changed = ("\n\nThese changed since you had them, so read them again before you hand anything in:\n" + "\n".join(f"- {m['file']}: {m['now']}" for m in moved)) if moved else ""
        if p.claude or not p.plan:
            return ("You were stopped before the plan was with Mohamed. Go on where you were: what he wants hasn't changed, and the same rules hold. When you're "
                    f"ready, hand the whole plan in with submit_plan.{changed}{his}\n")
        return (f"Mohamed wants something different in {p.plan}, the plan from this conversation. {briefing.whose(p)}, between the two marks:\n\n<<<{mark}\n{p.words}\n"
                f"{mark}>>>\n\nThe plan as it was last:\n\n{before}\n\nWrite its next version, whole, and hand it in with submit_plan. The same rules hold.{changed}{his}\n")

    def _talk(self, program: str, talk: Talk, p: planning.Planning, session: str, resume: bool, text: str) -> None:
        minutes, turns = self._limits()
        until = time.monotonic() + minutes * 60
        root = queue.STATE_ROOT / "claude"
        empty = root / f"{p.id}-empty"  # ★ its own folder, with nothing in it: no settings, hooks or CLAUDE.md of the project
        shutil.rmtree(empty, ignore_errors=True)
        empty.mkdir(parents=True)
        config, prompt = root / f"{p.id}.json", root / f"{p.id}.md"
        line, child = Connection(talk), None
        try:
            line.write_config(config)
            prompt.write_text(briefing.INSTRUCTIONS, "utf-8")
            if talk.stopped():
                raise KeyboardInterrupt
            child = claude.Child(claude.command(program, session, config, prompt, turns, resume), empty, session, text)
            self._listen(child, talk, p, session, resume, until, turns)
        finally:
            if child is not None:
                child.stop()
            line.close()
            for f in (config, prompt):
                f.unlink(missing_ok=True)
            shutil.rmtree(empty, ignore_errors=True)

    def _listen(self, child: claude.Child, talk: Talk, p: planning.Planning, session: str, resume: bool, until: float, turns: int) -> None:
        seen, last = set(), None
        first = min(until, time.monotonic() + claude.START_S)
        done = lambda: talk.plan is not None and time.monotonic() - talk.plan_at > WRAP_UP_S  # noqa: E731
        try:
            for said in child.events(lambda: talk.stopped() or done(), lambda: until if talk.started.is_set() else first):
                if claude.is_start(said):
                    begun = claude.check_start(said)
                    planning.note(p.id, claude=begun.session or session, model=begun.model)
                    talk.step("claude", "started", describe.CLAUDE_GOES_ON if resume else describe.CLAUDE_STARTED, f"{begun.model}, Claude Code {begun.version}")
                    talk.started.set()
                    continue
                claude.limit(said)
                if said.get("type") == "result":
                    last = said
                elif said.get("type") == "assistant" and isinstance(said.get("message"), dict):
                    if not talk.started.is_set():  # ★ nothing it says counts before it was checked
                        raise ClaudeStopped("tools", "it began without saying which tools it had")
                    seen.add(said["message"].get("id"))
                    if len(seen) > turns:
                        raise ClaudeStopped("turns")
        except (KeyboardInterrupt, ClaudeStopped) as e:
            if talk.plan is not None:  # ★ the plan is with him: how Claude ended after that changes nothing
                return
            if isinstance(e, ClaudeStopped) and e.why == "time" and not talk.started.is_set():
                raise ClaudeStopped("ended", "it never said it had started") from None
            raise
        if talk.plan is not None:
            return
        if resume and not talk.started.is_set() and "No conversation found" in f"{child.errors} {(last or {}).get('result')} {(last or {}).get('errors')}":
            raise _NoSuchSession
        if last is not None:
            claude.result(last)
        raise ClaudeStopped("ended", str((last or {}).get("result") or child.errors or "")[:1_000])


class _NoSuchSession(Exception):
    pass


__all__ = ["Planner", "Talk", "light"]
