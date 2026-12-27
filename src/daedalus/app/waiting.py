"""What the orchestrator's window shows above the chat (commit 19b): the list that waits for Mohamed, the answers given
without him, and the orchestrator's summary of the plan. Read-only.

★ Each item's facts are written here, from the records, every time it's shown. The orchestrator's ``summary`` is a separate
field beside them, labelled as its words, and nothing it writes reaches the facts.
"""

from __future__ import annotations

import contextlib
import re
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

from daedalus.core import accept, freenotes, items, messages, notes, planruns, queue, roles
from daedalus.core.items import Item
from daedalus.core.messages import Message
from daedalus.core.session import Session

from . import describe

KEPT_FRESH_S = 600  # how long one he just kept has a card of its own
SUMMARY_S = 60  # an item with no summary by then says so
_LINK = re.compile(r"\[\[([^\]|#]+)\]\]")


def _age(at: str) -> float:
    return (datetime.now(timezone.utc) - datetime.fromisoformat(at.replace("Z", "+00:00"))).total_seconds()


def held_up(session: Session, asked: list[Message]) -> list[str]:
    """The tasks that can't go on: the askers', and everything that waits for one of them."""
    from . import orchestrator

    out: dict[str, None] = {}
    for m in asked:
        if m.task is None or m.plan_run is None:
            continue
        out[m.task] = None
        try:
            tasks = orchestrator.plan_view(session, planruns.get(m.plan_run)).tasks
        except (OSError, planruns.RunError):
            continue
        grew = True
        while grew:
            more = [t.id for t in tasks if t.id not in out and any(a in out for a in t.after)]
            out |= dict.fromkeys(more)
            grew = bool(more)
    return sorted(out, key=lambda t: (len(t), t))


def _decision(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    asked = messages.in_item(i.id)
    facts = [describe.question_fact(names.get(m.asker, m.asker), m.task, m.text) for m in asked]  # ★ every one, whole
    facts += [f"About {', '.join(m.about)}" for m in asked if m.about]
    facts += list(dict.fromkeys(m.passed_why for m in asked if m.passed_why))
    if held := held_up(session, asked):
        facts.append(describe.held_up(held))
    who = list(dict.fromkeys(names.get(m.asker, m.asker) for m in asked))
    # ★ What Claude says is its suggestion, labelled so. Only Mohamed's click makes it the answer.
    buttons = [_button("Use Claude's answer", "answer", id=i.id, text=i.suggestion)] if i.suggestion else \
        [] if i.claude_why else [_button("Ask Claude", "ask_claude", id=i.id)]
    return {"heading": i.title or (describe.question_title([m.text for m in asked]) if asked else describe.decision_heading(who)),
            "saved_as": describe.saved_as(i.title or accept.title_from(asked[0].text)) if asked else "", "after": _after(session, i),
            "source": describe.asked_by(who), "whole": len(asked), "facts": facts, "options": list(i.options), "field": True,
            "buttons": buttons, "claude": i.suggestion or "",
            "claude_note": describe.CLAUDE_ASKED if i.claude_why and not i.suggestion else ""}


def after(session: Session, item: str) -> dict[str, Any]:
    i = items.get(item)
    if i.project != session.active or not i.open or i.kind != items.DECISION:
        raise messages.MessageError(f"{item} isn't waiting for an answer in {session.active}")
    return _after(session, i)


def _after(session: Session, i: Item) -> dict[str, Any]:
    """★ What happens once he answers (commit 22b): the work goes on, or exactly what's still needed for that, with a button for it.
    ``resume``: the plan, when this answer is all it was stopped for. ``open``: another item, or "plan" for the plan's page."""
    from daedalus.terminal import planrun

    out = {"text": "", "resume": "", "both": "", "only": "", "open": "", "button": ""}
    if i.plan_run is None:
        return out
    run, ref = planruns.get(i.plan_run), _plan_ref(i.plan_run)
    if run.status == "running":
        return {**out, "text": describe.GOES_ON}
    if run.closed or run.status in ("done", "failed"):
        return {**out, "text": describe.PLAN_ENDED, "open": "plan", "button": describe.OPEN_PLAN}
    others = [j for j in items.waiting(session.active) if j.plan_run == run.id and j.id != i.id and j.kind == items.DECISION]
    if others:
        asked = [m.text for m in messages.in_item(others[0].id)]
        return {**out, "text": describe.also_answer(len(others), others[0].title or (describe.question_title(asked) if asked else "")),
                "open": others[0].id, "button": describe.OPEN_OTHER}
    if capped(session) and (cap := next((j for j in items.waiting(session.active) if j.kind == items.CAP), None)) and not _room(session, run):
        return {**out, "text": describe.CAP_FIRST, "open": cap.id, "button": describe.OPEN_CAP}
    if why := planrun.refusal(session, ref, resume=True):
        return {**out, "text": describe.sentence(why), "open": "plan", "button": describe.OPEN_PLAN}
    held = [t.task_id for t in planruns.tasks(run.id) if t.status == "stopped" and t.stop_reason == "checkin"]
    return {**out, "resume": ref, "both": describe.ANSWER_RESUME, "only": describe.ANSWER_ONLY,
            "text": describe.checkin_comes_back(held) if held else ""}


def _room(session: Session, run: planruns.PlanRun) -> bool:
    return not any(ref == f"{run.slug}-v{run.version}" and not free for ref, free in _frees(session))


def _button(label: str, name: str, **args: Any) -> dict[str, Any]:
    return {"label": label, "name": name, "args": args}


def _practice(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    p = queue.get(i.ref)
    raw, body = notes.split_frontmatter(p.content)
    fm = notes.load_frontmatter(raw or "")[0]
    run = planruns.get(i.plan_run) if i.plan_run else None
    where = f"the plan {run.slug}-v{run.version}, {i.task}" if run is not None else "a goal"
    title = next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), describe.PRACTICE_HEADING)
    return {"heading": title, "source": f"From {where}", "options": [], "field": False,
            "facts": describe.practice_facts(where, next(iter(fm.get("project_refs") or []), None),
                                             list(fm.get("applies_to") or []), body),
            "buttons": [_button("Keep it", "promote", id=p.id),
                        _button("Don't keep it", "reject", plan=p.id, reason="Mohamed didn't want to keep it")]}


@lru_cache(maxsize=64)
def _stat(repo: Path, branch: str, _updated: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), "diff", "--stat", f"HEAD...{branch}"], capture_output=True, text=True)
    return done.stdout.rstrip() if done.returncode == 0 else f"can't be read: {done.stderr.strip()[:200]}"


def plan_title(session: Session, run: planruns.PlanRun) -> str:
    from . import orchestrator

    try:
        return orchestrator.plan_view(session, run).title
    except (OSError, ValueError):
        return f"{run.slug}-v{run.version}"  # its note is gone; the run isn't


def _fix(session: Session, state: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """An agent's finished fix (commit 21a)."""
    from daedalus.terminal import closing, fixes

    clash, unknown = closing.fits_main(session, fixes.as_merge(state))
    again = [describe.fix_conflicts(clash)] if clash else [describe.fit_unknown(unknown)] if unknown else \
        [describe.MERGE_AGAIN] if closing.main_moved(session, fixes.as_merge(state)) else []
    code = [g for g in state["given"] if not g["vault"]]
    who = names.get(state["agent"], state["agent"])
    return {"heading": describe.fix_title(who, len(code), bool(clash)), "source": state["wt_slug"], "options": [],
            "field": False, "facts": again + fixes.facts(session, state),
            "buttons": [] if clash else [_button(describe.merge_button(f"{who}'s fix"), "wt_merge", slug=state["wt_slug"])]}


found_lint: dict[str, Any] = {}  # app.errors.Sorted by project: the last look, which the workspace keeps fresh


def _lint(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    """★ What only he may change, each with the fix lint suggests. No button: the fix is his, in Obsidian."""
    mine = found_lint[session.active].mohamed
    return {"heading": describe.lint_item_heading(len(mine)), "source": describe.LINT_ITEM_SOURCE, "options": [], "field": False,
            "facts": [e.text for e in mine], "buttons": []}


def lint_found(session: Session, found: Any) -> None:
    """A new look at the lint errors: his item is there exactly while something only he can fix is wrong."""
    found_lint[session.active] = found
    items.standing(session.active, items.LINT, bool(found.mohamed))


def _merge(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    from daedalus.terminal import fixes

    if (state := fixes.of_item(i.ref)) is not None:
        return _fix(session, state, names)
    run = planruns.get(i.ref)
    written = [w.rel_path for w in freenotes.in_plan(run.id) if not w.undone_at]
    answered = len(messages.without_mohamed(session.active, plan_run=run.id))
    from daedalus.terminal import closing, followed, uptodate

    clash, unknown = closing.fits_main(session, run)
    again = [describe.conflicts_with_main(clash)] if clash else [describe.fit_unknown(unknown)] if unknown else \
        [describe.MERGE_AGAIN] if closing.main_moved(session, run) else []
    title, ref = plan_title(session, run), f"{run.slug}-v{run.version}"
    can, said = uptodate.offer(session, run) if clash else (False, "")
    again += [said] if said else []
    again += [describe.REVISE_HINT] if clash and not can else []
    settled = [] if clash else uptodate.facts(session, run)
    decided = describe.decision_facts(followed.of_plan(session, run))
    got = planruns.lint_of(run.id)
    linted, bad = describe.last_lint_facts(got), got is not None and bool(got.left or got.problem)
    decided = linted + decided if bad else decided
    return {"whole": len(again) + len(settled[:1]) + len(decided),  # ★ what was decided, and lint errors, are never behind "Show all"
            "heading": describe.conflict_title(title) if clash else describe.merge_title(title), "source": f"Plan {run.slug}-v{run.version}", "options": [], "field": False,
            "facts": again + settled[:1] + decided + settled[1:] + ([] if bad else linted) + describe.merge_facts(planruns.tasks(run.id), run.stop_text,
                                          _stat(session.active_repo, run.branch, run.updated_at),
                                          list(dict.fromkeys(written)), answered, _may_pass(session, run)),
            "buttons": ([_button(describe.UPDATE, "update", plan=ref)] if can else []) if clash else [_button(describe.merge_button(run.slug), "wt_merge", slug=run.wt_slug)]}


def _may_pass(session: Session, run: planruns.PlanRun) -> list[tuple[str, str]]:
    from daedalus.terminal import followed

    try:
        view, _fm = followed.plan_note(session, run)
    except (OSError, ValueError):  # the plan's note is gone; the run isn't
        return []
    return [x for t in view.tasks for x in t.may_pass]


def capped(session: Session) -> list[tuple[str, str]]:
    """What the daily cap stopped and hasn't gone on since: (what it is, the plan's ref or "")."""
    from daedalus.terminal import loop

    out = []
    for r in planruns.runs(session.active):
        held = [t for t in planruns.tasks(r.id) if t.status == "stopped" and t.stop_reason == "daily_cap"]
        if held and r.status == "stopped" and not r.closed:
            out.append((describe.cap_paused_plan(plan_title(session, r), [t.task_id for t in held]), f"{r.slug}-v{r.version}"))
    for s in loop.all_runs(session.active):
        if s["stop_reason"] == loop.DAILY_CAP and s["status"] == "stopped" and not s.get("plan_run") and Path(s["wt_path"]).is_dir():
            out.append((describe.cap_paused_run(s["goal_slug"], s["agent"], s.get("goal") or ""), ""))
    return out


def _frees(session: Session, cfg: Any = None) -> list[tuple[str, bool]]:
    """Each plan the cap stopped, and whether there's room for it to go on now."""
    from daedalus.terminal import planrun
    from daedalus.terminal.config import load_config

    free = planrun.room_today(cfg or load_config().at(session.active_repo)) >= planrun.ROOM_TO_GO_ON
    return [(ref, free) for _, ref in capped(session) if ref]


def _cap(session: Session, cfg: Any) -> dict[str, Any]:
    """The daily cap stopped a run (commit 22.0). ★ No button raises the cap, and no command does: it's his, in a file."""
    from daedalus.terminal import ledger
    from daedalus.terminal.config import load_config

    cfg = cfg or load_config().at(session.active_repo)
    cap, spent, paused = cfg.cap(), ledger.spent(since_utc=ledger.start_of_day(ledger.utc_now())), capped(session)
    free = [_button(f"Resume {ref}", "resume", plan=ref) for ref, room in _frees(session, cfg) if room]
    return {"heading": describe.CAP_FREE if free else describe.CAP_HEADING, "source": "", "options": [], "field": False,
            "facts": describe.cap_facts(spent, cap, [what for what, *_ in paused], cfg.cap_file()),
            "buttons": free}


VIEWS = {items.DECISION: _decision, items.PRACTICE: _practice, items.MERGE: _merge, items.LINT: _lint}


def _checkin(i: Item, prompts: dict[str, Any]) -> dict[str, Any]:
    """The loop's own question, exactly as it was asked: its facts, and its choices, answered by its id."""
    q = prompts[i.ref]
    return {"heading": q.heading, "source": f"From {i.task}" if i.task else "", "facts": list(q.facts), "options": [], "field": False, "buttons": [],
            "confirm": {"id": q.id, "panel": q.panel, "choices": list(q.choices)}}


def sync(session: Session) -> None:
    """★ The list follows the records, whatever any model did: a finished plan that isn't merged has its item, and an
    item whose record is settled goes."""
    for r in planruns.runs(session.active):
        if mergeable(r):
            items.add(session.active, items.MERGE, r.id, r.id)
    from daedalus.terminal import fixes

    for state in fixes.all_open(session.active):
        if fixes.mergeable(session, state):
            items.add(session.active, items.MERGE, state["run_id"])
    items.standing(session.active, items.CAP, bool(capped(session)))
    for i in items.waiting(session.active):
        if i.kind == items.MERGE and (state := fixes.of_item(i.ref)) is not None:
            if not fixes.mergeable(session, state):
                items.settle(i.id)
        elif i.kind == items.MERGE:
            # ★ The run as it is now: another thread may have added this item since the runs above were read, and an item
            # that was settled never comes back.
            if not mergeable(r := planruns.get(i.ref)):
                items.settle(i.id, "done" if r.closed else "gone")
        elif i.kind == items.PRACTICE:
            p = queue.get(i.ref)
            if p.status != "pending" and not (p.status == "applied" and (session.registry.shared / p.rel_path).exists()):
                items.settle(i.id)


def mergeable(run: planruns.PlanRun) -> bool:
    """★ Done, and never before."""
    return run.status == "done" and not run.closed and Path(run.worktree_path).is_dir()


def _plan_ref(plan_run: str | None) -> str:
    if plan_run is None:
        return ""
    run = planruns.get(plan_run)
    return f"{run.slug}-v{run.version}"


def view(session: Session, i: Item, names: dict[str, str], prompts: dict[str, Any], cfg: Any = None) -> dict[str, Any]:
    late = _age(i.created_at) > SUMMARY_S
    v = _checkin(i, prompts) if i.kind == items.CHECKIN else _cap(session, cfg) if i.kind == items.CAP else VIEWS[i.kind](session, i, names)
    short, more = describe.short_facts(v["facts"], v.pop("whole", 0))
    old = _summary_old(session, i)
    return {"saved_as": "", "after": {}, "id": i.id, "kind": i.kind, "plan": _plan_ref(i.plan_run), "plan_text": describe.OPEN_PLAN, "label": describe.KIND_LABELS[i.kind], "summary": "" if old else i.summary or "",
            "summary_note": describe.summary_old(old) if old else "" if i.summary or i.kind in (items.LINT, items.CAP) else describe.SUMMARY_NONE if late else describe.SUMMARY_WRITING,
            **v, "short": short, "more": more}


def _summary_old(session: Session, i: Item) -> str:
    """★ A merge item's summary from before main, or the plan's branch, changed isn't shown: the facts are (commit 23.0)."""
    from . import planpage

    if i.kind != items.MERGE or not i.summary:
        return ""
    return planpage.outdated(session, planruns.get(i.plan_run) if i.plan_run else None, i.updated_at)


def _names(session: Session) -> dict[str, str]:
    return {r.slug: r.name for r in roles.load(session)}


def listed(session: Session, prompts: dict[str, Any] | None = None, cfg: Any = None) -> list[dict[str, Any]]:
    """``prompts``: the check-ins open in this process, by id. ``cfg``: the settings it runs with (the daily cap)."""
    sync(session)
    names, prompts = _names(session), prompts or {}
    return [view(session, i, names, prompts, cfg) for i in items.waiting(session.active)
            if (i.kind != items.CHECKIN or i.ref in prompts) and (i.kind != items.LINT or session.active in found_lint)]


def _basis_ref(session: Session, basis: str, kind: str | None) -> str | None:
    """The note a basis link opens in the drawer."""
    m = _LINK.search(basis or "")
    return None if m is None else f"{'shared' if kind == 'practice' else session.active}:{m.group(1)}.md"


def kept(session: Session) -> dict[str, Any]:
    """What he kept that agents proposed, each with Take it back (commit 23.0). ``fresh``: just now, so it stays where the item was."""
    rows = []
    for k in accept.kept(session):
        path = session.registry.shared / k.ref.split(":", 1)[1]
        with contextlib.suppress(OSError):
            rows.append({"ref": k.ref, "title": k.title, "note": describe.KEPT_NOTE, "button": describe.TAKE_BACK, "open": describe.OPEN_IT,
                         "fresh": time.time() - path.stat().st_mtime < KEPT_FRESH_S})
    return {"rows": rows, "small": describe.KEPT_SKIM, "fresh": describe.KEPT_NOW, "heading": describe.kept_heading(sum(not r["fresh"] for r in rows))}


def without_you(session: Session, plan_run: str | None = None) -> list[dict[str, Any]]:
    """★ Every answer given without Mohamed: the question, the answer, and what it rests on."""
    names = _names(session)
    return [{"id": m.id, "label": describe.BASIS_LABELS[m.basis_kind],
             "question": describe.question_fact(names.get(m.asker, m.asker), m.task, m.text),
             "answer": f"{names.get(m.answered_by, m.answered_by)}: {m.answer}",
             "basis": describe.basis_line(m.basis, names.get(m.answered_by, m.answered_by)),
             "ref": _basis_ref(session, m.basis, m.basis_kind), "corrected": describe.corrected(m.corrected),
             "corrected_ref": _basis_ref(session, m.corrected, "decision") if m.corrected else None}
            for m in messages.without_mohamed(session.active, plan_run=plan_run)]


def brief(session: Session) -> str:
    """The orchestrator's summary of the latest plan, for its window. ★ Not an old one: the window has the facts."""
    from . import planpage

    run = planruns.latest(session.active)
    found = items.brief_of(run.id) if run is not None else None
    return "" if found is None or planpage.outdated(session, run, found[1]) else found[0]


def everything(session: Session, prompts: dict[str, Any] | None = None, cfg: Any = None) -> dict[str, Any]:
    return {"items": listed(session, prompts, cfg), "without_you": without_you(session), "brief": brief(session),
            "kept": kept(session)}
