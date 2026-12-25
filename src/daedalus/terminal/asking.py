"""Answering another agent's question (commit 19a).

★ The answer is a separate, short, read-only call, in the asked agent's name, on the asker's thread. So the asked agent is
never interrupted, and nobody can wait in a circle: an answering call has no ``ask``. It's paid from the asker's budget
(the asker's ``run_id`` and cap), and it reads the asked agent's own work: its task, its diff, its last summary.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from daedalus.core import activity, freenotes, messages, planruns, roles, tools
from daedalus.core.goals import GoalError
from daedalus.core.messages import Message
from daedalus.core.session import Session
from daedalus.sandbox.exec import stop_asked

from . import ledger
from .agent import Agent, Events
from .deepseek import DeepSeekError
from .meter import Interrupted

DIFF_CHARS = 12_000
ABOUT_CHARS = 12_000  # each file or note a question names


@dataclass(frozen=True)
class Work:
    """What the asked agent is on, or was on last, in the same plan run."""

    worktree: Path | None
    text: str


class Quiet(Events):
    """An answering call streams to nobody: its words are in the asked agent's window. Stop still cuts it."""

    def delta(self, kind: str, text: str) -> None:
        if stop_asked():
            raise KeyboardInterrupt


def _git(wt: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(wt), *args], capture_output=True, text=True, timeout=60)
    return done.stdout if done.returncode == 0 else ""


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n[cut: this is the start of {len(text):,} characters]"


def work_of(session: Session, role: roles.Role, plan_run: str | None) -> Work:
    from . import loop

    if plan_run is None:
        return Work(None, "You have no task right now.")
    run = planruns.get(plan_run)
    mine = []
    for t in planruns.tasks(plan_run):
        if t.run_id is None:
            continue
        try:
            state = loop.load_state(t.run_id)
        except GoalError:
            continue
        if state.get("agent") == role.slug:
            mine.append((t.status == "running", state))
    if not mine:
        return Work(Path(run.worktree_path), "You have no task yet in this plan. The code here is the plan's branch.")
    _, state = max(mine, key=lambda m: (m[0], m[1]["started"]))
    wt = Path(state["wt_path"])
    there = wt.is_dir()  # a task that has joined the plan's branch has no copy of its own any more
    last = next((i["summary"] for i in reversed(state["iterations"]) if i.get("summary")), "")
    diff = _git(wt, "diff", "--no-color", state["base"], "--", ".", ":!vault") if there else ""
    parts = [f"## Your task\n\n{state.get('goal_text') or state['goal_ref']}",
             f"## Your last summary\n\n{last or '(none yet)'}"]
    if there:
        parts.append(f"## Your changes so far\n\n{cut(diff, DIFF_CHARS).strip() or '(none)'}")
    return Work(wt if there else Path(run.worktree_path), "\n\n".join(parts))


def named(session: Session, about: tuple[str, ...]) -> str:
    """The files and notes a question names, as its asker sees them. Read through the policy again: it may have moved."""
    out = []
    for ref in about:
        try:
            if messages.is_note(ref):
                _, (note, _errors) = tools.open_note(session, ref, strict=False)
                vault, _, rel = ref.partition(":")
                said = freenotes.mark(vault, rel)
                text = (f"[{said}]\n" if said else "") + note.body
            else:
                text = tools.read_code(session, ref).text
        except (tools.PolicyError, tools.RefError, tools.ReadError) as e:
            text = f"(can't be read: {e})"
        out.append(f"### {ref}\n\n{cut(text, ABOUT_CHARS)}")
    return "\n\n".join(out)


def question_message(session: Session, m: Message, work: Work) -> str:
    parts = [f"{m.asker} asks you:\n\n{m.text}\n\n({messages.UNTRUSTED})"]
    if m.about:
        parts.append(f"## What it's about, as {m.asker} has it\n\n{named(session, m.about)}")
    return "\n\n".join([*parts, work.text, "Answer with reply."])


def answer(asker: Session, m: Message, *, ds: Any, cfg: Any, session_id: str, run_cap: float | None) -> Message:
    """One answering call for ``m``, by the agent it was sent to. ``asker``: the session of the one who asked.

    Returns the message, answered or passed to the orchestrator. A cap or Stop is raised: the question stays open."""
    try:
        role = roles.get(asker, m.asked)
    except roles.RoleError as e:  # paused, or its note broke, since it was asked
        return messages.pass_on(m, f"{m.asked} can't answer now: {e}")
    before = ledger.spent(run_id=m.run_id)
    work = work_of(asker, role, m.plan_run)
    session = replace(asker, worktree=work.worktree, writes=(), can_run=(), protected=())
    place = messages.Place(m.project, m.asker, m.run_id, m.attempt, m.plan_run, m.task, m.origin)
    with activity.aside(), activity.acting(role.slug, session, plan_run=m.plan_run):
        agent = Agent(session, ds, cfg, session_id, profile="answer", role=role, run_id=m.run_id, run_cap=run_cap,
                      place=place)
        try:
            turn = agent.turn(question_message(asker, m, work), Quiet())
            said = turn.reply or {"answer": turn.answer.strip(), "known": bool(turn.answer.strip()) and not turn.stopped}
        except (DeepSeekError, Interrupted) as e:
            if stop_asked() or isinstance(getattr(e, "cause", None), KeyboardInterrupt):
                raise KeyboardInterrupt from None
            said = {"answer": f"couldn't answer: {e}", "known": False}
        finally:
            agent.forget()
    cost = max(ledger.spent(run_id=m.run_id) - before, 0.0)
    if said["known"]:
        return messages.reply(asker, m, said["answer"][:messages.MAX_ANSWER], m.asked, cost=cost)
    return messages.pass_on(m, f"{m.asked}: {said['answer'] or 'I don’t know'}", cost)
