"""The app's state for one front end (commit 14a): the session, the conversation, coder mode, what /end carries, and
the chat turn. The REPL and the browser each hold one; the slash commands (``commands.py``) act on it.

Everything a person sees goes through ``self.ui`` (``frontend.Frontend``): nothing here reads stdin or prints.
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import logging
import secrets as _stdlib_secrets
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Container

from daedalus.core import activity, items, messages, plain, planruns, plans, queue, rework, roles, worktree
from daedalus.core.apply import apply, diff, is_plan_proposal, reject
from daedalus.core.policy import PolicyError
from daedalus.core.session import Session
from daedalus.core.state import set_active
from daedalus.sandbox import runner as sandbox_runner
from daedalus.sandbox import venv as venvs
from daedalus.core.errors import ProposalError
from daedalus.sandbox.errors import SandboxError
from daedalus.sandbox.exec import spawn, stop_asked
from daedalus.terminal import loop as goal_loop
from daedalus.terminal import asking, closing, fixes, linting, obsidian, planrun, prompts, sending, trying, uptodate, versions
from daedalus.terminal.agent import Agent
from daedalus.terminal.config import Config
from daedalus.terminal.deepseek import DeepSeek, DeepSeekError
from daedalus.terminal.ledger import CapExceeded
from daedalus.terminal.meter import Interrupted

from . import describe, frontend, ready, standing, versioning, waiting
from .frontend import Cancelled, Frontend, Markdown, Plain, Say, Table

log = logging.getLogger("daedalus.terminal")

ANSWER_POLL_S = 0.2
EVENT_NOTES = 20  # the newest of them that his next message carries
COMMIT_SYSTEM = ("You write git commit messages. Reply with exactly one line: imperative mood, at most 72 "
                 "characters, no quotes, no trailing period.")


# A front end for this thread only (commit 19b): a free act's output is captured while the others' still shows.
_ui_here: contextvars.ContextVar[Any] = contextvars.ContextVar("daedalus_ui_here", default=None)


def switch_message(name: str, sources: list[str]) -> str:
    """What /vault says (commit 16e): every file the new system prompt was built from, as it was built."""
    listed = ", ".join(sources[:-1]) + (f" and {sources[-1]}" if len(sources) > 1 else "".join(sources))
    return f"Switched to {name}. Fresh conversation: history cleared, system prompt rebuilt from {listed}."


class App:
    """One front end's session: who's active, the DeepSeek conversation, coder mode, and what /end must review."""

    def __init__(self, session: Session, cfg: Config, ds: DeepSeek, ui: Frontend | None = None,
                 session_id: str | None = None, registry_path=None, state_path=None,
                 bridge: obsidian.Bridge | None = None) -> None:
        self.session = session
        self.cfg = cfg
        self.ds = ds
        self.ui: Frontend = ui if ui is not None else self  # type: ignore[assignment]  (the REPL is its own)
        self.session_id = session_id or _stdlib_secrets.token_hex(8)
        self.registry_path = registry_path
        self.state_path = state_path
        # The browser's chat (commit 16a) runs act through an actor (web.server's cards): its agents use the ui
        # profile. The REPL has none and keeps the chat profile and its slash commands.
        self.actor = None
        self.agent = Agent(session, ds, self.cfg, self.session_id)
        self.bridge = bridge or obsidian.Bridge()
        # /here's note, waiting for your next message. Never the system prompt: that would break the stable
        # prefix DeepSeek caches. One at a time: a second /here replaces it.
        self.attached: obsidian.Here | None = None
        self.coding: worktree.Record | None = None  # set in coder mode (/code <slug>)
        # What coder mode did this session, for /end: each stint's summary, and its proposals.
        self.coded: list[str] = []
        self.carried_proposals: list[str] = []
        self.runner = None  # the goal loop's check runner; None is the real sandbox (tests inject a fake)
        self.plan_runner: planrun.PlanRunner | None = None  # the one running now
        self.fixing = ""  # the agent whose Fix is running now
        self.live_run: str | None = None  # the plan run this front end is running now (its page's Stop, and its orchestrator's budget)
        # Action cards settled since DeepSeek's last turn (commit 16a): what Mohamed's click did, or that he
        # cancelled, or that one expired or went stale. DeepSeek gets them at the top of its next message.
        self.card_results: list[str] = []
        # The orchestrator between his messages (commit 19b): its event turns, and one line about each for the chat.
        self.said: deque[tuple[str, bool]] = deque(maxlen=5)  # his latest messages, and whether every word is his typing (commit 23f)
        self.planner: Any = None  # app.planner.Planner, where the front end can start Claude and show it (commit 23e)
        self.ideas: Any = None  # app.ideas.Ideas, which lists what his idea leaves open (commit 26c)
        self.version_control: Any = None  # app.versioncontrol.VersionControl, where the front end has the Versions page (commit 25a)
        self.orchestrator: Any = None  # app.orchestrator.Orchestrator, where the front end shows several agents
        self.moves: Callable[[str], None] | None = None  # opens another project beside this one, where the front end can (web.house)
        self.event_notes: list[str] = []
        self.running_changed: Callable[[], None] = lambda: None  # a plan started or ended running here
        self.work_waits: Callable[[], None] = lambda: None  # there may be work that can go on by itself (commit 25c)
        self.goes_on: list[str] = []  # the plans his answers let go on, in his order

    def his_words(self, messages: int) -> tuple[str, bool]:
        """★ His last ``messages`` messages to the orchestrator, to the letter, and whether he typed all of it."""
        if not 1 <= messages <= self.said.maxlen:
            raise ValueError(f"messages: 1 to {self.said.maxlen}")
        if not self.said:
            raise ValueError("there's nothing new he asked for: a request of his is planned once")
        last = list(self.said)[-messages:]
        return "\n\n".join(t for t, _ in last), all(typed for _, typed in last)

    @property
    def cfg(self) -> Config:
        """The settings, in the active project: its daedalus.toml may set the daily cap (commit 22.0)."""
        return self._cfg.at(self.session.active_repo)

    @cfg.setter
    def cfg(self, cfg: Config) -> None:
        self._cfg = cfg

    @property
    def ui(self) -> Frontend:
        return _ui_here.get() or self._ui

    @ui.setter
    def ui(self, ui: Frontend) -> None:
        self._ui = ui

    @property
    def agent(self) -> Agent:
        return self._agent

    @agent.setter
    def agent(self, agent: Agent) -> None:
        old, self._agent = getattr(self, "_agent", None), agent
        if old is not None and old is not agent:
            old.forget()

    def showing_on(self, ui: Any):
        """What this thread shows goes to ``ui``, and nobody else's does."""
        return activity._set(_ui_here, ui)

    def chat_agent(self, meter=None) -> Agent:
        """A fresh chat conversation: the ui profile when there's an actor, else the chat profile."""
        return Agent(self.session, self.ds, self.cfg, self.session_id, meter=meter or self.agent.meter,
                     profile="ui" if self.actor is not None else "chat", actor=self.actor, now=standing.reader(lambda: self.session))

    def use_actor(self, actor) -> None:
        """Give this front end's chat act (the browser, at startup): a fresh conversation in the ui profile."""
        self.actor = actor
        if self.coding is None:
            self.agent = self.chat_agent()

    def prompt(self) -> str:
        if self.coding is not None:
            return f"[coding {self.session.active} · {self.coding.branch}] › "
        return "› "

    # Showing things -------------------------------------------------------------------------

    def say(self, text: str, style: str = "", soft_wrap: bool = False) -> None:
        self.ui.emit(Say(text, style, soft_wrap))

    def plain(self, text: str) -> None:
        self.ui.emit(Plain(text))

    def markdown(self, text: str) -> None:
        self.ui.emit(Markdown(text))

    def table(self, title: str, columns: tuple[str, ...], rows: list[tuple[tuple[str, ...], str]]) -> None:
        self.ui.emit(Table(title, columns, tuple(rows)))

    def say_path(self, prefix: str, path: str, style: str = "") -> None:
        """A line naming a file: never wrapped or cut, so the name can be copied whole at any width."""
        self.say(prefix + path, style, soft_wrap=True)

    def ask_line(self, prompt: str, choices: tuple[str, ...] = frontend.FREE_TEXT, panel: str = "") -> str:
        """The person's answer, as typed (EOFError if nobody can answer). ``panel`` names the view a front end may
        show the question in (commit 14c)."""
        return self.ui.confirm(prompt, choices, panel)

    def progress(self, kind: str, data: dict) -> None:
        self.ui.emit(frontend.Progress(kind, data))

    # The chat -------------------------------------------------------------------------------

    def ask(self, text: str, attach: bool = True, said: str | None = None) -> None:
        """One user message to the DeepSeek agent, with its tools; the same caps and reservations everywhere.
        ``said`` is what Mohamed typed, when ``text`` has more around it (a reference), for the activity feed."""
        if attach:  # ★ his: what a command asks for him isn't
            self.said.append((text, said is None or said == text))
        said = text if said is None else said
        asked = text
        sent = self.attached if attach else None
        if sent is not None:
            text = f"{obsidian.attachment(sent)}\n\n{text}"
        notes = self.event_notes[-EVENT_NOTES:]
        noted = len(self.event_notes)
        if notes:
            text = ("[What you did on your own since your last turn here, from the server's records]\n"
                    + "\n".join(f"- {n}" for n in notes) + f"\n\n{text}")
        results = list(self.card_results)
        if results:
            text = ("[Action cards settled since your last turn, by Mohamed's click or by expiring]\n"
                    + "\n".join(f"- {r}" for r in results) + f"\n\n{text}")
        view = self.ui.stream()
        self.agent.wording = self._wording(said) if self.agent.profile == "ui" else None
        try:
            if self.agent.place is not None:  # coder mode: the agent may ask the others (commit 19a)
                text = self._next_try(text)
            with activity.saying(said):
                turn = self.agent.turn(text, view)
            while turn.question is not None and (got := self._agents_answer(turn.question["id"])) is not None:
                turn = self.agent.turn(goal_loop.answer_text(got), view)
            if turn.cut_off and self.coding is None:  # ★ nothing it had written is used, so what he asked waits for him (commit 24.0)
                items.add(self.session.active, items.UNANSWERED, items.unanswered(asked, said))
            if sent is not None and self.attached is sent:
                self.attached = None  # delivered; a failed turn keeps it for the retry
            del self.card_results[:len(results)]  # delivered, the same way
            del self.event_notes[:noted]
        except CapExceeded as e:
            view.end()
            self.say(str(e), "bold red")
        except DeepSeekError as e:
            view.end()
            self.say(str(e), "bold red")
        except Interrupted as e:
            view.end()
            self.say(f"~ {e}", "yellow")
        except (KeyboardInterrupt, Cancelled):
            view.end()
            self.say("stopped.", "yellow")
        finally:
            view.end()

    def _wording(self, said: str):
        """★ In their conversation the orchestrator uses the same words as in his decisions (commit 25d), unless he uses a technical one himself or
        asks for the technical version."""
        with contextlib.suppress(OSError, ValueError):
            names = [w.title for w in versions.works(self.session)]
            return None if plain.wants_technical(said, names) else (lambda text: [*plain.spoken(text, names), *plain.inside(text)],
                                                                          lambda text: plain.without_inside(plain.swapped(text, names)))
        return None

    def ask_again(self, item: str) -> None:
        """★ His click: what he asked, put to the orchestrator once more, as a message of his like any other."""
        text, said = items.what_he_asked(item)
        items.settle(item)
        lane = self.orchestrator.lane if self.orchestrator is not None else None
        if lane is None:
            return self.ask(text, said=said)
        lane.expect()
        with lane.turn(mohamed=True):
            self.ask(text, said=said)

    def _next_try(self, text: str) -> str:
        """In coder mode each of Mohamed's messages starts a try: its own questions, and the last one's late answer."""
        place = self.agent.place = dataclasses.replace(self.agent.place, attempt=self.agent.place.attempt + 1)
        late = [m for m in messages.asked_in_try(place.run_id, place.attempt - 1) if m.answered_by == messages.MOHAMED]
        return "\n\n".join([*map(goal_loop.answer_text, late), text])

    def _agents_answer(self, mid: str) -> messages.Message | None:
        """An answer from the agent a question was sent to. None: it's Mohamed's, and he's here to answer it."""
        m = messages.get(mid)
        if m.asked != messages.ORCHESTRATOR:
            with activity.acting(m.asker, self.session), activity.action(self.session, "waiting", "agent", m.asked):
                m = asking.answer(self.session, m, ds=self.ds, cfg=self.cfg, session_id=self.session_id, run_cap=None)
        if m.answer is None:
            items.hand_over(m)
            self.say(f"? {m.asker} asks: {m.text}\n  /answer {m.id} <your answer> makes it a decision; it hears it with "
                     "your next message.", "magenta")
            return None
        return m

    # Switching projects and coder mode ---------------------------------------------------------

    def switch(self, name: str) -> None:
        if name == self.session.active:
            self.plain(f"{name} is already the active project.")
            return
        if self.moves is not None:  # ★ the browser: that project has a room of its own, and this one stays as it is (commit 26.0)
            self.moves(name)
            return
        if self.coding is not None:
            self.leave_coding()
        self.session = set_active(name, self.registry_path, self.state_path)
        # A fresh conversation: history about the old project mustn't carry into this one. Same session id,
        # so the session spend cap carries over: it belongs to this front end, not to a project.
        self.agent = self.chat_agent(self.agent.meter)
        self.attached = None  # a fresh conversation starts with nothing attached
        self.say(switch_message(name, prompts.sources(self.session, self.agent.profile)), "bold")

    def commit_message(self, changes: list[str]) -> str:
        """An agent-written one-line message for the worktree's changes; the edit log's paths if that fails."""
        edits = self.agent.edit_log.edits
        fallback = "agent: " + (", ".join(f"{e.op} {e.rel_path}" for e in edits[-4:]) or "update worktree")
        asks = [m["content"] for m in self.agent.history if m.get("role") == "user"][:3]
        runs = [f"{' '.join(r['argv'] or [])} → exit {r['exit_code']}" for r in self.agent.runs[-3:]]
        user = ("What the user asked:\n" + "\n".join(f"- {a[:300]}" for a in asks) +
                "\n\nChanged paths (git status --porcelain):\n" + "\n".join(changes[:40]) +
                "\n\nEdits:\n" + "\n".join(f"- {e.op} {e.rel_path}" for e in edits[-40:]) +
                ("\n\nLast runs:\n" + "\n".join(runs) if runs else ""))
        try:
            line = self.agent.one_shot(COMMIT_SYSTEM, user).splitlines()
        except (CapExceeded, DeepSeekError, Interrupted, KeyboardInterrupt, Cancelled):
            return fallback[:72]
        message = (line[0] if line else "").strip().strip("\"'`").rstrip(".")
        return message[:72] or fallback[:72]

    def leave_coding(self) -> str:
        """Offer to commit the worktree's changes, then go back to the chat profile with a fresh conversation.

        Returns a summary of the coding session, for /end's log entry.
        """
        rec, coder = self.coding, self.agent
        assert rec is not None
        changes = worktree.uncommitted(self.session)
        committed = None
        if changes:
            self.plain(f"The {rec.slug} worktree has {len(changes)} uncommitted change(s):")
            for line in changes[:20]:
                self.say(f"  {line}", "dim")
            try:
                yes = self.ask_line(f"commit them to {rec.branch}? [Y/n] ", frontend.YES_NO).strip().lower() in (
                    "", "y", "yes")
            except (EOFError, KeyboardInterrupt):
                yes = False
            if yes:
                default = self.commit_message(changes)
                try:
                    message = self.ask_line(f"message [{default}]: ").strip() or default
                except (EOFError, KeyboardInterrupt):  # declined: commit nothing (Enter takes the default)
                    message, yes = None, False
                if message is not None:
                    sha = worktree.commit(self.session, message)
                    committed = (sha, message)
                    self.say(f"committed {sha[:7]} on {rec.branch}: {message}", "green")
            if not yes:
                self.plain(f"Left them uncommitted in the worktree; /code {rec.slug} picks them up again.")
        self.session = dataclasses.replace(self.session, worktree=None, writes=None, can_run=None)
        self.agent = self.chat_agent(coder.meter)
        self.coding = None
        self.carried_proposals += coder.proposals
        runs = "; ".join(f"{' '.join(r['argv'] or [])} → exit {r['exit_code']}" for r in coder.runs) or "none"
        edits = ", ".join(f"{e.op} {e.rel_path}" for e in coder.edit_log.edits) or "none"
        outcome = (f"committed {committed[0][:7]} \"{committed[1]}\"" if committed else
                   "uncommitted changes left in the worktree" if changes else "nothing to commit")
        summary = (f"Coder mode on {rec.branch} ({rec.path}): edits: {edits}. Runs: {runs}. Then: {outcome}. "
                   "Merging is the user's action (/wt merge).")
        self.coded.append(summary)
        return summary

    # Startup, reviews, plans ----------------------------------------------------------------

    def reconcile_plan_runs(self) -> None:
        """At startup: close every plan run whose branch is already merged into your checkout."""
        try:
            for a in versions.recover(self.session):  # ★ before anything else looks at main
                log.info("startup: the project, %s: %s (%s)", a.kind, a.status, a.detail.get("why", ""))
        except Exception:  # noqa: BLE001 - it's tried again at the next start
            log.exception("startup: an action that was cut off couldn't be settled")
        if self.version_control is not None:  # the net can be slow, so it's asked beside everything else
            self.version_control.check_sent()
        else:
            try:
                for a in sending.reconcile(self.session):
                    self.plain(describe.sent_later(a))
            except Exception:  # noqa: BLE001 - it's asked again at the next start, and before the next send
                log.exception("startup: whether something was sent couldn't be found out")
        try:
            closed = planrun.reconcile_merged(self.session)
        except Exception as e:  # never block startup on it; /run and /runs reconcile again
            log.warning("plan run reconciliation failed: %s", e)
            return
        for run, sha in closed:
            self.say(f"closed plan run {run.id} ({run.slug} v{run.version}): its branch {run.branch} "
                     f"was merged at {sha[:7]}", "dim")
        try:
            closing.sweep(self.session)
            removed, kept = closing.tidy(self.session, None, self._coding_in())
            self.say_tidied(removed, kept)
            for c in removed:
                log.info("startup: removed the leftover copy %s (%s), all of it in main", c.slug, c.plan or "no plan")
            for c in kept:
                log.info("startup: kept %s (%s): %d commits, %d files not in main", c.slug, c.plan or "no plan", c.commits, c.files)
        except Exception as e:  # noqa: BLE001 - they can still be dropped by hand
            log.warning("leftover copies weren't cleaned up: %s", e)

    def plans_waiting(self) -> None:
        """/end never approves plans: approving one makes its new decisions binding, so it's /approve's job."""
        waiting = plans.list_plans(self.session)["pending"]
        if waiting:
            self.say("plans waiting — use /approve <id>:", "bold yellow")
            for e in waiting:
                self.say(f"  {e['id']}  {e['slug']} v{e['version']}")

    def review(self, ids: list[str], after_approve: Callable[[Any], None] | None = None) -> None:
        """Walk proposals one at a time: approve, reject with a reason, or skip (leave pending)."""
        waiting = [i for i in dict.fromkeys(ids) if queue.get(i).status == "pending"
                   and not is_plan_proposal(queue.get(i))]  # plans are approved only with /approve
        if not waiting:
            self.plain("No proposals to review.")
            return
        for n, change_id in enumerate(waiting, 1):
            p = queue.get(change_id)
            self.say(f"\n[{n}/{len(waiting)}] {p.id}  {p.kind}  {p.vault}:{p.rel_path}  ({p.source}) {p.summary}",
                     "bold")
            self.say(diff(p.id))
            while True:
                try:
                    choice = self.ask_line("[a]pprove, [r]eject, or [s]kip? ",
                                           frontend.APPROVE_REJECT_SKIP).strip().lower()
                except (EOFError, KeyboardInterrupt):
                    self.plain("Left the rest pending.")
                    return
                try:
                    if choice in ("a", "approve"):
                        done = apply(self.session, p.id)
                        self.plain(f"applied {done.id} in commit {done.commit_sha[:7]}")
                        if after_approve is not None:
                            after_approve(done)
                    elif choice in ("r", "reject"):
                        reason = ""
                        try:
                            while not reason:
                                reason = self.ask_line("reason: ").strip()
                        except (EOFError, KeyboardInterrupt):  # declined: nothing rejected
                            self.plain(f"not rejected; {p.id} and the rest stay pending.")
                            return
                        self.plain(f"rejected {reject(p.id, reason).id}: {reason}")
                    elif choice in ("s", "skip", ""):
                        self.plain(f"skipped {p.id}; it stays pending (/pending lists it).")
                    else:
                        continue
                except (PolicyError, queue.ProposalError) as e:
                    self.say(f"error: {e}", "red")
                break

    def check_setup(self, session: Session | None = None) -> None:
        """What a plan needs from the project, before one is approved, after a project is added, and when he asks
        (commit 22e). Its environment is built now if it never was, so what's missing is said before anything is decided."""
        from daedalus.terminal import checkup

        for m in ready.missing(self.ds):
            self.say(describe.setup_line("problem", m["name"], m["how"]), "yellow", soft_wrap=True)
        found = checkup.look(session or self.session, self.runner, lambda text: self.say(text, "dim"))
        styles = {checkup.PROBLEM: "yellow", checkup.UNKNOWN: "yellow", checkup.OK: "dim"}
        for i in found.items:
            how = describe.setup("owns_typed", agent=i.agent, owns=" ".join(i.better)) if i.better else i.how  # there's no field here
            self.say(describe.setup_line(i.state, i.text, how), styles.get(i.state, ""), soft_wrap=True)

    def planning_wanted(self, asked: str) -> None:
        """He asked Claude for something (``planning.ask``). Where this front end can start Claude, it does (commit 23e); otherwise, or when it's
        busy with something else, his request waits, and Claude's app finds it."""
        if self.planner is None:
            self.say(describe.CHANGING)
            return
        try:
            self.planner.start(asked)
            self.say(describe.PLANNING_STARTED)
        except ProposalError as e:
            self.say(f"{describe.sentence(e)} {describe.CHANGING_WAITS}")

    def run_plan(self, plan_ref: str) -> None:
        if self.coding is not None:
            raise ValueError("leave coder mode (/code off) before running a plan")
        runner = planrun.PlanRunner(self.session, self.ds, self.cfg, self.session_id, LoopView(self),
                                    meter=self.agent.meter, runner=self.runner, orchestrator=self.orchestrator)
        self.plan_runner = runner
        self.running_changed()
        try:
            done = runner.run(plan_ref)
        finally:
            self.live_run = self.plan_runner = None
            self.running_changed()
            self.carried_proposals += runner.proposals
        self.coded.append(f"Plan run {done.id} ({done.slug} v{done.version}, {done.branch}): {done.status}"
                          + (f" ({done.stop_reason})" if done.stop_reason else "") + ".")
        self.add_finished()

    def run_fix(self, who: str) -> None:
        """/fix <agent>: its own lint errors, as they are now."""
        from . import errors

        if self.coding is not None:
            raise ValueError("leave coder mode (/code off) before starting a fix")
        found = errors.look(self.session, self.runner or sandbox_runner.run)
        lo = goal_loop.Loop(self.session, self.ds, self.cfg, self.session_id, LoopView(self), meter=self.agent.meter, runner=self.runner)
        if self.orchestrator is not None:
            lo.orchestrate = lambda m: self.orchestrator.settle(m, stop_asked)
        try:
            self.fixing = who  # its card says so
            done = fixes.run(lo, self.session, who, found.of(who), found.not_checked(who))
        finally:
            self.fixing = ""
            self.carried_proposals += lo.proposals
        self.say(describe.fix_said(done["status"], done["done"], done.get("stop_reason"),
                                   fixes.mergeable(self.session, done)), "bold")
        self.add_finished()

    def run_update(self, ref: str) -> None:
        """/update <plan>: an agent settles its conflicts with main (commit 22c)."""
        if self.coding is not None:
            raise ValueError("leave coder mode (/code off) before bringing a plan up to date")
        lo = goal_loop.Loop(self.session, self.ds, self.cfg, self.session_id, LoopView(self), meter=self.agent.meter, runner=self.runner)
        if self.orchestrator is not None:
            lo.orchestrate = lambda m: self.orchestrator.settle(m, stop_asked)
        try:
            done = uptodate.run(lo, self.session, ref)
        finally:
            self.carried_proposals += lo.proposals
        if done.get("landed") and self.orchestrator is not None:
            self.orchestrator.wake(describe.EVENT_UPDATED, done["for_run"], short=describe.HEARD_UPDATED)
        self.say(describe.update_said(done["status"], bool(done.get("landed")), "" if done["done"] else uptodate.why_failed(done)), "bold")
        self.add_finished()

    def go_on(self, ref: str) -> None:
        """A plan his answer was all it was stopped for. Where work runs beside him it starts by itself; in the terminal he's told how."""
        if self.orchestrator is None:
            self.say(f"/run {ref} goes on with it.", "dim")
            return
        if ref not in self.goes_on:
            self.goes_on.append(ref)
        self.work_waits()

    def next_to_run(self, tried: Container[str] = ()) -> str:
        """The next plan that goes on by itself, or "". ★ Only one he let go on: by an answer, or by his standing setting. ``tried``: those that
        were started already; one that couldn't start waits on its page, with Run."""
        if self.goes_on:
            return self.goes_on.pop(0)
        ref = rework.waiting_to_start(self.session)
        return "" if ref in tried else ref

    def rework(self, run: planruns.PlanRun, task: str, pieces: list[Any], who: str) -> rework.Rework:
        """A stuck plan goes on another way (commit 25c)."""
        made = rework.carry_out(self.session, run, task, pieces, who)
        if who == rework.STANDING:
            self.say(describe.way_told(waiting.plan_title(self.session, run), task, made.pieces), "dim")
        self.work_waits()
        return made

    def another_way(self, item: str, option: int) -> None:
        """★ He chose it himself, on the item: exactly the option he was shown."""
        i = items.get(item)
        if i.project != self.session.active or not i.open or i.kind != items.FAILED or not 1 <= option <= len(i.choices) or not i.choices[option - 1].get("same"):
            raise ValueError(describe.NOT_OPEN)
        self.rework(planruns.get(i.ref), **i.choices[option - 1]["work"], who=rework.ASKED)

    def others_working(self) -> bool:
        """Whether a plan's task is running now, beside any that waits for an answer (commit 18c)."""
        runner = self.plan_runner
        return runner is not None and runner.schedule is not None and runner.schedule.working()

    def merge_worktree(self, project: str, slug: str) -> None:
        """/wt merge: an unfinished plan run merges only on an explicit y, after showing what isn't finished. ★ A task's
        own copy never merges here: its work reaches main only with its plan."""
        if (own := planruns.for_task_worktree(project, slug)) is not None:
            raise worktree.WorktreeError(f"{slug} is {own[1]}'s own copy; a finished task joins agent/{own[0].wt_slug} by "
                                         f"itself, and /wt merge {own[0].wt_slug} merges the plan")
        run = planruns.for_worktree(project, slug)
        if run is not None and not run.closed and run.status != "done":
            summary = planrun.merge_summary(run)
            for line in summary:
                self.say(line, soft_wrap=True)
            self.progress("merge", {"slug": slug, "run_id": run.id, "status": run.status, "lines": summary})
            try:
                answer = self.ask_line("Merge an unfinished plan run? [y/N] ", frontend.YES_NO, "merge").strip().lower()
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer != "y":
                self.plain(f"not merged; agent/{slug} and the run are as they were.")
                return
        fix = fixes.state_of(project, slug) if run is None else None
        if fix is not None:
            if not fixes.mergeable(self.session, fix):
                raise worktree.WorktreeError(f"{slug} isn't a finished fix; /wt diff {slug} shows what's in it")
            sha = closing.merge(self.session, fixes.as_merge(fix), self.runner)
            self.plain(f"merged agent/{slug} into {self.session.active_repo} as {sha[:7]} (--no-ff)")
            worktree.drop(self.session.registry, project, slug)  # all of it is in main now
            return
        if run is None:
            sha = worktree.merge(self.session.registry, project, slug)
        else:
            sha = closing.merge(self.session, run, self.runner)
            if self.orchestrator is not None:
                self.orchestrator.wake(describe.event_merged(sha, True), run.id, short=describe.heard_added(True))
        self.plain(f"merged agent/{slug} into {self.session.active_repo} as {sha[:7]} (--no-ff)")
        if run is None:
            self.say(f"  /wt drop {slug} removes the worktree and its branch.", "dim")
            return
        self.say(f"  {run.slug}-v{run.version} is finished. For further work, ask Claude to revise it.", "dim")
        self.say_tidied(*closing.tidy(self.session, run, self._coding_in()))

    def version(self, kind: str, **what: Any) -> versioning.Outcome:
        """One action on the project itself (commit 25.0), and what came of it, said. ★ Only his own press or words get here."""
        got = versioning.do(self.session, kind, runner=self.runner, stop=self.stop_plan, **what)
        return self._versioned(got)

    def version_answer(self, ask: str, yes: bool) -> versioning.Outcome:
        return self._versioned(versioning.settle(self.session, ask, yes, runner=self.runner, stop=self.stop_plan))

    def _versioned(self, got: versioning.Outcome) -> versioning.Outcome:
        self.plain(got.text)
        if got.trying is not None and (where := got.trying.link or got.trying.line):
            self.plain(f"  {where}")
        if got.asked is not None:
            self.say(f"  /version yes {got.asked.id}, or /version no {got.asked.id}", "dim")
        if got.undo is not None:
            self.say(f"  /version undo {got.undo} takes that back.", "dim")
        if self.version_control is not None:  # done elsewhere: the conversation on the Versions page knows of it too
            self.version_control.note(got)
        if got.action is not None:
            self.version_landed([got.action])
        return got

    def version_landed(self, done: list[Any]) -> None:
        """The orchestrator hears about a plan that went in, as it did when he merged one."""
        for a in done:
            if a.kind == "add" and self.orchestrator is not None:
                for key in a.keys:
                    if key.startswith("plan:"):
                        self.orchestrator.wake(describe.event_merged(a.target, a.who == versions.ASKED), key[5:], short=describe.heard_added(a.who == versions.ASKED))

    def add_finished(self) -> list[Any]:
        """★ His standing setting (commit 25.0): finished work that passed everything goes in, and he's told. Called when a plan or fix ends."""
        vc = self.version_control
        done = versioning.finish(self.session, self.runner, vc.order() if vc is not None else ())
        for r in done:
            self.plain(describe.version_done(r) if hasattr(r, "kind") else describe.version_waits(r.work.title, r.why))
        self.version_landed([r for r in done if hasattr(r, "kind")])
        if vc is not None:
            vc.finished(done)
        return done

    def stop_plan(self, run: str) -> None:
        """Setting a running plan aside. This front end runs one thing at a time, so nothing else is running here."""
        raise versions.VersionError(describe.version_still_built(planruns.get(run).slug))

    def drop_worktree(self, project: str, slug: str, force: bool) -> None:
        """/wt drop. ★ For a plan it discards the whole of its work: its branch and every copy its tasks left."""
        run = planruns.for_worktree(project, slug)
        if run is None:
            r = worktree.drop(self.session.registry, project, slug, force=force)
            self.plain(f"dropped {r.path} and {r.branch}" if r is not None else describe.no_copy(slug))
            return
        gone = closing.discard(self.session, run, force)
        self.plain(describe.discarded_line(f"{run.slug}-v{run.version}", [c.branch for c in gone]))

    def _coding_in(self) -> str | None:
        return self.coding.slug if self.coding is not None else None

    def say_tidied(self, removed: list[closing.Copy], kept: list[closing.Copy]) -> None:
        if removed:
            self.say(describe.copies_removed([c.slug for c in removed]), "dim")
        if kept:  # ★ reported, never deleted
            self.say(describe.COPIES_KEPT, "yellow")
            for c in kept:
                self.say(f"  {describe.copy_line(c)}", "yellow")

    def enter_coding(self, rec: worktree.Record, role: roles.Role | None = None) -> None:
        role = role or roles.get(self.session, roles.DEFAULT)
        self.session = dataclasses.replace(self.session, worktree=Path(rec.path), writes=role.owns,
                                           can_run=role.can_run)
        self.agent = Agent(self.session, self.ds, self.cfg, self.session_id, meter=self.agent.meter, profile="coder",
                           role=role, place=messages.Place(self.session.active, role.slug,
                                                           f"code-{rec.slug}-{self.session_id}", 0,
                                                           origin=f"[[agents/{role.slug}]]"),
                           lint=lambda: linting.said(linting.check(
                               self.session, Path(rec.path), rec.base, self.runner or sandbox_runner.run, files=role.owns,
                               run_id=f"code-{rec.slug}-{self.session_id}").as_dict()))
        self.attached = None
        self.coding = rec


class LoopView:
    """The coding loop's face, for any front end: its messages, the agent's stream, and check-ins."""

    def __init__(self, app: App) -> None:
        self.app = app
        self.events = app.ui.stream()

    @property
    def parallel(self) -> bool:
        return self.app.ui.parallel

    def for_task(self, agent: str, task: str, waiting: Any, job: Any) -> "TaskView":
        return TaskView(self.app, agent, task, lambda: waiting(job))

    def say(self, text: str, style: str | None = None) -> None:
        self.events.end()
        self.app.say(text, style or "")

    def run_started(self, run_id: str) -> None:
        self.app.live_run = run_id

    def progress(self, kind: str, data: dict) -> None:
        """The facts behind a question that's about to be asked (the REPL says them as text)."""
        self.events.end()
        self.app.progress(kind, data)

    def satisfied(self, info: goal_loop.Satisfied) -> tuple[str, str | None]:
        app = self.app
        self.events.end()
        self.say(f"\n── check-in ── {info.task}'s new test already passes at {info.sha12}: the behaviour is there, or the "
                "test proves nothing." if info.red else
                f"\n── check-in ── {info.task} says the goal already holds at {info.sha12}: {info.evidence} "
                "The red test passes there.", "bold magenta")
        self.say(info.diff_stat, "dim")
        self.progress("satisfied", {"task": info.task, "sha12": info.sha12, "evidence": info.evidence,
                                   "iteration": info.iteration, "diff_stat": info.diff_stat, "red": info.red,
                                   "guards": [{"name": g["name"], "held": bool(g["held"]), "detail": g["detail"]}
                                              for g in info.guards]})
        while True:
            choice = (app.ask_line("[a]ccept as satisfied, [r]edirect, or [s]top? ", frontend.ACCEPT_REDIRECT_STOP,
                                   "satisfied") if info.red else
                      app.ask_line("[a]ccept as satisfied / [s]top? ", frontend.ACCEPT_STOP, "satisfied")).strip().lower()
            if choice in ("a", "accept"):
                return "accept", None
            if choice in ("s", "stop"):
                return "stop", None
            if info.red and choice in ("r", "redirect"):
                return "redirect", self.guidance()

    def checkin(self, info: goal_loop.CheckIn) -> tuple[str, str | None]:
        app = self.app
        self.events.end()
        why = goal_loop.checkin_why(info)  # 12b's words; the browser's panel shows the same
        total = f"; ${info.total_spent:.4f} in total across {info.batches} batches" if info.batches > 1 else ""
        self.say(f"\n── check-in ({why}) ── iteration {info.iteration} of {info.max_iterations} · spent "
                f"${info.spent:.4f} of ${info.budget:.2f}{' this batch' if total else ''}{total}", "bold magenta")
        self.say(f"last: {info.last_summary}")  # the agent's text: never rich markup (it ate [tool.ruff])
        self.say(info.diff_stat, "dim")
        if info.config_diff:
            self.say(info.config_diff.rstrip(), "yellow")
        if info.lockfile_note:
            self.say(info.lockfile_note, "yellow")
        if info.tests_modified:
            self.say(f"existing tests modified: {', '.join(info.tests_modified)}", "bold yellow")
            self.say(info.tests_diff.rstrip(), "yellow")
        self.progress("checkin", {
            "kind": "config" if info.config_changed else "scheduled", "why": why, "iteration": info.iteration,
            "max_iterations": info.max_iterations, "spent": info.spent, "budget": info.budget,
            "total_spent": info.total_spent, "batches": info.batches, "last_summary": info.last_summary,
            "diff_stat": info.diff_stat, "config_changed": list(info.config_changed),
            "net_config_diff": info.net_config_diff, "note": info.lockfile_note or "",
            "tests_modified": list(info.tests_modified), "tests_diff": info.tests_diff})
        while True:
            choice = app.ask_line("[c]ontinue, [r]edirect, or [s]top? ",
                                  frontend.CONTINUE_REDIRECT_STOP, "checkin").strip().lower()
            if choice in ("c", "continue", ""):
                return "continue", None
            if choice in ("s", "stop"):
                return "stop", None
            if choice in ("r", "redirect"):
                return "redirect", self.guidance()

    def guidance(self) -> str:
        text = ""
        while not text:
            text = self.app.ask_line("guidance for the next iteration: ", frontend.FREE_TEXT, "guidance").strip()
        return text


class TaskView(LoopView):
    """One task's loop among several (commit 18c): its lines say whose they are, its tokens stay out of the chat, and
    while it waits for Mohamed the others go on."""

    def __init__(self, app: App, agent: str, task: str, waiting: Any) -> None:
        self.app, self.agent, self.task, self.waiting = app, agent, task, waiting
        self.events = app.ui.stream(task)

    def say(self, text: str, style: str | None = None) -> None:
        super().say(f"{self.agent} · {self.task}: {text.strip()}", style)

    def progress(self, kind: str, data: dict) -> None:
        super().progress(kind, {**data, "task": self.task, "agent": self.agent})

    def _wake(self, text: str) -> None:
        if self.app.orchestrator is not None:
            self.app.orchestrator.wake(text, self.app.live_run, short=describe.HEARD_WAITS)

    def satisfied(self, info: goal_loop.Satisfied) -> tuple[str, str | None]:
        self._wake(f"{self.task} ({self.agent}) says there's nothing to change, and waits for Mohamed at a check-in")
        with self.waiting():
            return super().satisfied(info)

    def checkin(self, info: goal_loop.CheckIn) -> tuple[str, str | None]:
        self._wake(f"{self.task} ({self.agent}) waits for Mohamed at a check-in: {goal_loop.checkin_why(info)}")
        with self.waiting():
            return super().checkin(info)

    def question(self, m: messages.Message) -> bool:
        """An agent's question waits in Mohamed's list while the others go on (commit 19b). False: this front end is
        stopping, so it stays there and its task is resumable."""
        with self.waiting():
            self.events.end()
            self.progress("question", {"question": m.text, "about": list(m.about), "why": m.passed_why, "id": m.id})
            with self.app.ui.held(m.asker):
                while messages.get(m.id).status == messages.WAITING:
                    if self.app.ui.stopping():
                        return False
                    time.sleep(ANSWER_POLL_S)
        return True


__all__ = ["App", "LoopView", "COMMIT_SYSTEM", "Say", "Plain", "Markdown", "Table"]
