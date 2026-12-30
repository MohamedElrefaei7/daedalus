"""The strip above the graph (commit 25d): how each plan is going, and whether anything needs him.

★ It's made from the records, without a model, and from the same list his decisions are shown from, so the two can't disagree. A block carries
the name of what it leads to, never its place in a list. ★ "Nothing needs you" is said only when nothing waits for him anywhere and nothing runs:
what waits for him and belongs to no plan gets a block of its own.
"""

from __future__ import annotations

import contextlib
from collections.abc import Container, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from daedalus.core import items, planning, planruns, plans, rework, versions
from daedalus.core.session import Session
from daedalus.terminal import versions as acts
from daedalus.terminal.versions import IN, READY

from . import describe, plainplan, planpage, versioncontrol, waiting

MOST = 5  # blocks beside "Handled for you" and "2 more". ★ What needs him is always there, however many that is (commit 26.0)
STAYS = timedelta(days=1)  # how long a plan is here once it's added
NEARLY = 0.75  # of its parts, at least
DECISION, PLAN, VERSION, PLANS, SETUP = "decision", "plan", "version", "plans", "setup"  # where a press leads; `ref` says to which one


def _block(name: str, says: str, to: str, ref: str = "", *, done: int | None = None, parts: int = 0, tone: str = "", needs: bool = False, runs: bool = False, at: str = "") -> dict[str, Any]:
    return {"id": f"{to}:{ref}" if ref else to, "name": name, "says": says, "tone": tone or ("warn" if needs else ""), "done": done, "parts": parts, "go": {"to": to, "ref": ref},
            "needs": needs, "runs": runs, "at": at}


def far(done: int, parts: int) -> str:
    """How far it is, in a word or two. ★ "Nearly done" is at least three quarters of its parts, by the records."""
    return describe.STRIP["checks" if done == parts else "nearly" if done >= NEARLY * parts else "going" if done else "started"]


def _since(at: str, now: datetime) -> timedelta:
    return now - datetime.fromisoformat(at.replace("Z", "+00:00"))


def _added_at(project: str, w: acts.Work) -> str:
    return next((a.created_at for a in reversed(versions.actions(project)) if a.kind == versions.ADD and a.status == "done" and w.key in a.keys), w.run.updated_at)


def _never_ran(session: Session, slug: str, v: plans.Version, name: str) -> dict[str, Any] | None:
    """A plan nobody started: he hasn't read it, or it can't start, or it's about to."""
    ref, says = planpage.ref_of(slug, v.version), describe.STRIP
    if v.status in ("pending", "applying"):
        return _block(name, says["read"], PLAN, ref, needs=True)
    if v.status not in ("applied", "accepted"):
        return None
    if rework.waiting_to_start(session) == ref and not planpage.setup_of(session, v)[1]:
        return _block(name, says["another_way"], PLAN, ref, runs=True)
    if planpage._old_format(session, v):
        return _block(name, says["old"], PLAN, ref, needs=True)
    return _block(name, says["setup" if planpage.setup_of(session, v)[1] else "not_started"], PLAN, ref, needs=True)


def _ran(session: Session, w: acts.Work, name: str, his: list[dict[str, Any]], needs: dict[str, Any], cap: str, now: datetime) -> dict[str, Any] | None:
    run, says = w.run, describe.STRIP
    rows = planruns.tasks(run.id)
    parts, done = len(rows), sum(t.finished for t in rows)
    bar = {"done": done, "parts": parts}
    if w.state == IN:
        added = _added_at(session.active, w)
        return _block(name, says["in"], VERSION, w.key, done=parts, parts=parts, tone="good", at=added) if _since(added, now) < STAYS else None
    if his:  # ★ a question of its own comes before anything else that's said of it
        now_ = says["finished"] if w.state == READY else far(done, parts) if run.status == "running" else ""
        return _block(name, f"{now_}. {describe.strip_questions(len(his))}" if now_ else says["stuck"], DECISION, his[0]["id"], **bar, needs=True)
    if w.state == READY:
        if (need := needs.get(w.key)) is not None:
            return _block(name, says["finished_stuck" if need["why"] else "ready"], VERSION, w.key, **bar, needs=True)
        return _block(name, says["final"], VERSION, w.key, **bar, runs=True)
    if run.status == "running":
        return _block(name, far(done, parts), PLAN, f"{run.slug}-v{run.version}", **bar, runs=True)
    if run.status == "failed" and waiting.not_yet(run.id):  # the orchestrator is looking for another way, and he's asked if there's none
        return _block(name, says["being_handled"], PLAN, f"{run.slug}-v{run.version}", **bar, runs=True)
    if w.state != acts.BUILDING:  # set aside, taken out, or replaced by a newer version
        return None
    if run.stop_reason == "daily_cap" and cap:
        return _block(name, says["cap"], DECISION, cap, **bar, needs=True)
    return _block(name, says.get(f"stopped_{run.stop_reason}", says["paused"]), PLAN, f"{run.slug}-v{run.version}", **bar, needs=True)


def read(session: Session, waits: list[dict[str, Any]], *, asked: tuple[str, ...] = (), settling: Container[str] = (), works: list[acts.Work] | None = None,
         needs: list[dict[str, Any]] | None = None, now: datetime | None = None,
         missing: Iterable[dict[str, str]] = ()) -> dict[str, Any]:
    """``waits``: his decisions as they're shown (``waiting.listed``), in their order. ``asked``: the ids of the questions and cards open on his page.
    ``missing``: what this computer still needs (``ready.missing``). ★ It comes first: nothing else can go on without it."""
    project, now = session.active, now or datetime.now(UTC)
    works = acts.works(session) if works is None else works
    needs = versioncontrol.needs(session, settling, works, shown=False) if needs is None else needs
    by_key, of_run = {n["key"]: n for n in needs}, {w.run.id: w for w in works if w.run is not None}
    gone_on, told, blocks = {r.from_run for r in rework.all_of(project)}, set(), []
    counted = len(asked) + len(waits)  # ★ everything that needs him, each thing once, wherever a press on it leads (commit 26.0)
    cap = next((i["id"] for i in waits if i["kind"] == items.CAP), "")
    paused = {i.ref.partition(":")[0]: i.id for i in items.waiting(project) if i.kind == items.PLANNING}
    paused |= {p.id: cap for p in planning.paused(project) if cap and waiting.out_of_day(p)}  # it's in the cap's own item
    for slug, v, run in planpage.current(session):
        if run is not None and run.id in gone_on:
            continue
        ref, name = planpage.ref_of(slug, v.version), plainplan.title(planpage._view(session, v))
        his = [i for i in waits if i["plan"] == ref and i["kind"] in (items.DECISION, items.CHECKIN, items.FAILED)]
        change = planning.waiting(project, ref) if run is None or (run.status != "running" and not run.closed) else []
        if change and v.status != "superseded":
            p, writes = change[0], change[0].status == planning.PLANNING
            b = _block(name, describe.STRIP["change_paused"], DECISION, paused[p.id], needs=True) if p.id in paused else \
                _block(name, describe.STRIP["changing" if writes else "to_claude"], PLAN, ref, runs=writes)
        elif run is None:
            b = _never_ran(session, slug, v, name)
            if b is not None and b["needs"]:  # its item in his list, and the block, are one thing
                told |= (planned := {i["id"] for i in waits if i["kind"] == items.PLANNED and i["plan"] == ref})
                counted -= len(planned)
        else:
            b = _ran(session, of_run[run.id], name, his, by_key, cap, now) if run.id in of_run else None
        if b is not None:
            blocks.append(b)
            counted += b["needs"] and b["go"]["to"] != DECISION and not (b["go"]["to"] == VERSION and b["go"]["ref"] in by_key)
            told |= {b["go"]["ref"]} | ({i["id"] for i in his} if b["go"]["to"] == DECISION else set())
    if (p := planning.current(project)) is not None and not p.plan:
        blocks.append(_block(describe.STRIP["new_plan"], describe.STRIP["writing"], PLANS, runs=True))
    left = [i["id"] for i in waits if i["id"] not in told]
    if rest := [*asked, *left]:  # ★ whatever waits for him and is on no block yet
        blocks.append(_block(describe.STRIP["others"], describe.strip_waits(len(rest)), DECISION, rest[0], needs=True))
    for n in needs:
        if n["key"] not in told:  # a fix, or a copy
            blocks.append(_block(n["title"], describe.STRIP["finished_stuck" if n["why"] else "ready"], VERSION, n["key"], needs=True))
    counted += len(needs)
    if versions.open_ask(project) is not None:
        counted += 1
        blocks.append(_block(describe.VC_NAMES["name"], describe.strip_questions(1), VERSION, needs=True))
    order = {i["id"]: n for n, i in enumerate(waits)}
    # ★ What needs him first, in the order of his decisions; then what's at work; then what's in the project, the newest first.
    blocks.sort(key=lambda b: b["at"] if not b["needs"] and not b["runs"] else "", reverse=True)
    blocks.sort(key=lambda b: (not b["needs"], not b["runs"], order.get(b["go"]["ref"], len(order))))
    blocks[:0] = lacks = [_block(m["name"], describe.STRIP["missing"], SETUP, m["what"], needs=True) for m in missing]
    counted += len(lacks)
    quiet = not any(b["needs"] or b["runs"] for b in blocks)
    shown = max(MOST, sum(b["needs"] for b in blocks))  # ★ only what needs nothing from him is ever folded
    more = len(blocks) - shown
    return {"blocks": [{k: b[k] for k in ("id", "name", "says", "tone", "done", "parts", "go", "needs")} for b in blocks[:shown]],
            "more": describe.strip_more(more) if more > 0 else "", "count": counted,
            "quiet": describe.STRIP["nothing"] if quiet else "", "words": describe.STRIP_WORDS}


__all__ = ["DECISION", "MOST", "PLAN", "PLANS", "SETUP", "VERSION", "far", "read"]
