"""A plan in plain words (commit 23d): what Mohamed reads before anything else on its page and its card.

★ Who does what, in which order, and how far it is come from the tasks and the records; only the wording is Claude's, and
``core.plain`` checks each piece again here. What fails, or was never written, is worded from the task list and labelled so."""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any

from daedalus.core import idea, plain, planruns, plans, rework, sources
from daedalus.core.planruns import PlanRun, PlanTask
from daedalus.core.session import Session
from daedalus.sandbox.config import max_agents

from . import compare, describe

Rows = list[tuple[plans.TaskView, "PlanTask | None"]]
MOST_PAST = 10  # of the project's finished plans, for the time


def summary(pv: plans.PlanView) -> tuple[str, bool]:
    return plain.said("" if pv.derived else pv.summary, "summary", instead=pv.summary or pv.title, otherwise="It has no plain summary")


def title(pv: plans.PlanView) -> str:
    return plain.said(pv.title, "headline", otherwise="A plan")[0]


def adds(t: plans.TaskView) -> tuple[str, bool]:
    return plain.said(t.adds, "adds", instead=t.summary, otherwise="A part of the plan")


def decided(choice: str, asked: dict[str, Any] | None) -> str:
    """What he picked, in the words he picked it in: the question and the answer. The first option when the plan's own choice stood."""
    options = [o for o in (asked or {}).get("options") or [] if isinstance(o, dict)]
    if not options or not plain.ok(asked["question"], "headline"):
        return choice
    name = next((o["name"] for o in options if o.get("name") == choice), options[0].get("name"))
    return f"{asked['question'].strip()} {name}" if plain.ok(name, "option") else choice


def levels(tasks: list[plans.TaskView]) -> list[list[str]]:
    """★ The tasks' ids in the order they can run: none of a level waits for another of it, directly or through others."""
    after = {t.id: [a for a in t.after] for t in tasks}
    depth: dict[str, int] = {}
    left = list(after)
    while left:
        ready = [t for t in left if all(a in depth or a not in after for a in after[t])]
        for t in ready or left:  # a circle can't be approved; one in an old note is all one level
            depth[t] = 1 + max((depth[a] for a in after[t] if a in depth), default=-1)
        left = [t for t in left if t not in depth]
    return [[t for t in after if depth[t] == n] for n in sorted(set(depth.values()))]


def _row(t: plans.TaskView, row: PlanTask | None, names: dict[str, str], started: bool, waits: bool) -> dict[str, str]:
    state, tone = describe.part_state(row.status if row else None, row.stop_reason if row else None, row.iterations if row else 0, waits) if started else ("", "")
    return {"id": t.id, "what": adds(t)[0], "who": names.get(t.agent, t.agent.capitalize()), "state": state, "tone": tone}


def groups(rows: Rows, names: dict[str, str], at_once: int, run: PlanRun | None, asking: set[str]) -> list[dict[str, Any]]:
    """What it adds, and who does it. ★ The order is the tasks' own, whatever anyone wrote."""
    by_id = {t.id: (t, r) for t, r in rows}
    same: dict[str, list[str]] = {}  # the parts that were split into pieces (commit 25c) all add the one thing
    for t, _ in rows:
        same.setdefault(adds(t)[0], []).append(t.id)

    def show(ids: list[str]) -> list[dict[str, str]]:
        out = [_row(*by_id[i], names, run is not None, i in asking) for i in ids]
        return [{**r, "what": describe.piece(r["what"], all_.index(r["id"]) + 1, len(all_))} if len(all_ := same[r["what"]]) > 1 else r for r in out]
    if run is not None and run.status != "running":
        done = [t.id for t, r in rows if r is not None and r.finished]
        bad = [t.id for t, r in rows if r is not None and r.status in ("failed", "stopped")]
        rest = [t.id for t, _ in rows if t.id not in done + bad]
        still = {"state": "", "tone": ""}  # the group's name says it already
        return [{"name": name, "rows": [{**r, **still} for r in show(ids)] if ids is rest else show(ids)} for name, ids in zip(describe.GROUPS_AFTER, (done, bad, rest)) if ids]
    found = levels([t for t, _ in rows])
    # ★ "At the same time" is only as many as may work at once, and an agent does one part at a time.
    room = lambda ids: min(at_once, len({by_id[i][0].agent for i in ids}))  # noqa: E731
    return [{"name": describe.group_name(n, len(found), len(ids), room(ids)), "rows": show(ids)} for n, ids in enumerate(found)]


def _time(at: str) -> datetime:
    return datetime.fromisoformat(at.replace("Z", "+00:00"))


def _minutes(tasks: list[PlanTask]) -> float:
    """How long somebody was at work on it: tasks that ran side by side count once, and the time between them not at all."""
    spans = sorted((_time(t.started_at), _time(t.ended_at)) for t in tasks if t.started_at and t.ended_at)
    total, until = 0.0, None
    for a, b in spans:
        a = max(a, until) if until else a
        if b > a:
            total, until = total + (b - a).total_seconds(), b
    return total / 60


def _past(session: Session, but: str | None = None) -> list[float]:
    """The project's own finished plans: minutes for each step they had. One that was stopped and went on isn't there: it holds his time too."""
    out = []
    for r in planruns.runs(session.active):
        if r.status != "done" or r.id == but:
            continue
        tasks = planruns.tasks(r.id)
        if any(len(t.batches or []) > 1 for t in tasks) or not (spent := _minutes(tasks)):
            continue
        try:
            path = session.active_vault / f"plans/{r.slug}-v{r.version}.md"
            steps = len(levels(list(plans.view(path.read_text("utf-8"), f"plans/{path.name}").tasks)))
        except (OSError, ValueError):
            continue
        out.append(spent / max(1, steps))
    return out[:MOST_PAST]


def cost(session: Session, rows: Rows, run: PlanRun | None) -> str:
    """★ The time only from this project's own past plans, and the money from the budget and the ledger."""
    from daedalus.terminal import ledger

    budget = sum(float(t.budget_usd) for t, _ in rows if isinstance(t.budget_usd, (int, float)) and not isinstance(t.budget_usd, bool))
    if run is not None:
        spent = sum(ledger.spent(run_id=r.run_id) for _, r in rows if r is not None and r.run_id) + ledger.spent(run_id=f"orchestrator-{run.id}")
        return describe.plan_spent(_minutes([r for _, r in rows if r is not None]), spent, budget, run.status in ("done",) or run.closed)
    past = _past(session)
    return describe.plan_costs(median(past) * len(levels([t for t, _ in rows])) if past else None, len(past), budget)


def now(status: str, why: str, rows: Rows, names: dict[str, str], run: PlanRun | None, another_way: bool = False) -> str:
    """Where it is, in one or two sentences, from the records alone. ``another_way``: this version only changes how the work is done, so ★ it
    never says that he approved it."""
    if run is None:
        if another_way and status == "needs_you":
            return describe.ANOTHER_WAY_NOT_RUN
        return describe.APPROVED_NOT_RUN if status == "needs_you" else "" if status == "pending" else plain.made(why, "why", "") if why else ""
    done = sum(r is not None and r.finished for _, r in rows)
    busy = [(names.get(t.agent, t.agent.capitalize()), adds(t)[0]) for t, r in rows if r is not None and r.status == "running"]
    return describe.plan_now(status, done, len(rows), busy, plain.made(why, "summary", "") if why else "", run)


def went_on(session: Session, pv: plans.PlanView) -> bool:
    """Whether this version only changes how the work is done, and he didn't choose that himself."""
    made = rework.made(session.active, pv.slug, pv.version)
    return made is not None and made.who == rework.STANDING


def view(session: Session, pv: plans.PlanView, rows: Rows, run: PlanRun | None, status: str, why: str, names: dict[str, str],
         follows: list[dict[str, Any]], asking: set[str], *, choose: bool) -> dict[str, Any]:
    """Everything above "More detail". ``follows``: the decisions of his it has to do what they say. ``choose``: he can still pick."""
    one, own = summary(pv)
    choices = plans.choices_of(session, pv) if choose else ()
    left = pv.leaves_alone if plain.ok(pv.leaves_alone, "line") else ""
    out = [x for x in pv.not_included if plain.ok(x, "line")]
    made = own or any(adds(t)[1] for t, _ in rows) or any(c.made for c in choices)
    return {
        "title": title(pv), "one": one, "now": now(status, why, rows, names, run, went_on(session, pv)), "made": describe.FROM_TASKS if made else "",
        "adds": describe.WHO_ADDS if run is None else describe.HOW_FAR, "groups": groups(rows, names, max_agents(session.active_repo), run, asking),
        "choices": [{"question": c.question, "picked": 0,  # ★ nothing is selected in advance (commit 26c)
                     **compare.shown([
            {**compare.option(o.name, o.good, o.but, plain.BIG if o.changes_tasks else plain.NONE, *((c.suggested[0], note_ref(c.suggested[1]), c.suggested[1]) if n == 1 and c.suggested else ()), n=n, back=o.changes_tasks),
             **({"extra": describe.CHANGES_TASKS} if o.changes_tasks else {})}
            for n, o in enumerate(c.options, 1)])} for c in choices],
        "follows": [{"text": plain.made(f["text"], "line", "One of your decisions"), "ref": f["ref"]} for f in follows],
        "brings": [{"text": plain.made(p.what, "line", "Something the work needs"), "name": p.name} for p in pv.needs.packages],
        "leaves": left, "not": out, "cost": cost(session, rows, run),
        "from": came_from(session, pv, rows), "unseen": [describe.one_line(x, plans.MAX_UNSEEN) for x in pv.unseen], "ideas": ideas(pv)}


def came_from(session: Session, pv: plans.PlanView, rows: Rows) -> list[dict[str, Any]]:
    """★ Where each line of what it adds comes from: the quote, looked up again now. [] for a plan from before commit 26c."""
    if not any(t.source for t, _ in rows):
        return []
    fm = {"spec": pv.spec, "decisions": [{"basis": d.basis} for d in pv.decisions]}
    out = []
    for t, _ in rows:
        if t.goal == "red":
            continue
        lines = []
        for s in map(sources.read, t.source):
            if s is None:
                continue
            gone = bool(s.quote) and (not idea.stands(session, s.quote) if s.kind == "idea" else bool(sources.wrong(session, s, fm, list(pv.asked))))
            chosen = pv.decisions[int(s.ref) - 1] if s.kind == "choice" and 0 < int(s.ref) <= len(pv.decisions) else None
            lines.append({"name": "One of your decisions" if s.kind == "decision" else describe.SOURCES[s.kind], "quote": s.quote, "ref": s.ref if s.kind == "decision" else chosen.note if chosen else "",
                          "gone": describe.SOURCE_GONE if gone else ""})
        out.append({"text": adds(t)[0], "lines": lines, "none": "" if lines else describe.NO_SOURCE})
    return out


def ideas(pv: plans.PlanView) -> dict[str, Any] | None:
    """What somebody would suggest and he didn't ask for: one closed line, last."""
    said = [x for x in pv.ideas if plain.ok(x, "line")]
    return {"title": describe.not_asked_for(len(said)), "lines": said} if said else None


def note_ref(ref: str) -> str:
    """What the drawer can open: a note, never a code file."""
    return "" if ref.startswith(("file:", "asked:")) else ref


__all__ = ["adds", "came_from", "groups", "ideas", "levels", "note_ref", "summary", "title", "view"]
