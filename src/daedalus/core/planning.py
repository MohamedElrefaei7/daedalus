"""What Mohamed asked Claude to plan, or to change in a plan (commit 23d), kept until a plan comes of it.

★ A request is his own words. It approves nothing and runs nothing: what Claude makes of it is a plan like any other, which waits
for him."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from typing import Any

from . import activity, queue
from .errors import ProposalError

MAX_WORDS = 4_000
WAITING, DONE, DROPPED = queue.PLANNING_STATUSES


@dataclass(frozen=True)
class Planning:
    id: str
    project: str
    plan: str | None
    words: str
    status: str
    made: str | None
    created_at: str
    updated_at: str


_COLS = tuple(Planning.__dataclass_fields__)


def _rows(where: str, *args: Any) -> list[Planning]:
    with closing(queue.connect()) as con:
        return [Planning(*r) for r in con.execute(f"SELECT {', '.join(_COLS)} FROM plannings WHERE {where} ORDER BY id", args)]


def ask(project: str, words: str, plan: str | None = None) -> Planning:
    """★ One at a time for a plan: asking again adds to what he asked before, so nothing he said is lost."""
    text = str(words or "").strip()
    if not text:
        raise ProposalError("say what should change" if plan else "say what you want to build")
    if had := [p for p in waiting(project) if p.plan == plan]:
        text = f"{had[0].words}\n\n{text}"
    if len(text) > MAX_WORDS:
        raise ProposalError(f"that's {len(text):,} characters, and the most is {MAX_WORDS:,}")
    now = activity.now()
    with closing(queue.connect()) as con:
        if had:
            con.execute("UPDATE plannings SET words = ?, updated_at = ? WHERE id = ?", (text, now, had[0].id))
            pid = had[0].id
        else:
            pid = queue.new_id()
            con.execute("INSERT INTO plannings VALUES (?, ?, ?, ?, ?, NULL, ?, ?)", (pid, project, plan, text, WAITING, now, now))
    return get(pid)


def change(session: Any, plan_ref: str, words: str) -> Planning:
    """★ Mohamed wants another version (``<slug>-v<N>``, the latest). One that waits for him is rejected with his words, so it can't be
    approved by mistake; one that ran keeps its work until he throws it away."""
    from . import planruns, plans
    from .apply import reject

    slug, v = plans.resolve(session, plan_ref)
    ref, latest = f"{slug}-v{v.version}", plans.versions(session, slug)[-1]
    if latest.version != v.version:
        raise ProposalError(f"{ref} was replaced by v{latest.version}: ask for changes there")
    run = planruns.for_plan(session.active, v.id) if v.id and v.status == "applied" else None
    if run is not None and run.merged_sha:
        raise ProposalError(f"{ref} is in main already: ask for a new plan instead")
    if run is not None and run.status == "running":
        raise ProposalError(f"{ref} is running: stop it first")
    if v.status == "applying":
        raise ProposalError(f"{ref} is being approved right now")
    made = ask(session.active, words, ref)
    if v.status == "pending":
        reject(str(v.id), made.words)
    return made


def get(pid: str) -> Planning:
    if not (found := _rows("id = ?", pid)):
        raise ProposalError(f"there's no request {pid!r}")
    return found[0]


def waiting(project: str, plan: str | None = None) -> list[Planning]:
    """What still waits for Claude; with ``plan``, what he wants changed in that one."""
    return _rows("project = ? AND status = ?" + ("" if plan is None else " AND plan = ?"), project, WAITING, *([] if plan is None else [plan]))


def for_claude(session: Any) -> dict[str, Any]:
    """What he asked for, for Claude to find when it reads the project. {} if nothing."""
    asked = [{"change": p.plan, "in_his_words": p.words} if p.plan else {"new_plan": True, "in_his_words": p.words} for p in waiting(session.active)]
    return {"mohamed_asked_for": asked} if asked else {}


def came(project: str, slug: str, version: int) -> None:
    """A new version of ``slug`` is there: what he asked to change in an earlier one is settled."""
    for p in waiting(project):
        if p.plan and p.plan.rpartition("-v")[0] == slug and int(p.plan.rpartition("-v")[2]) < version:
            _set(p.id, DONE, f"{slug}-v{version}")


def _set(pid: str, status: str, made: str | None = None) -> None:
    with closing(queue.connect()) as con:
        con.execute("UPDATE plannings SET status = ?, made = ?, updated_at = ? WHERE id = ?", (status, made, activity.now(), pid))


__all__ = ["Planning", "ask", "came", "change", "for_claude", "get", "waiting"]
