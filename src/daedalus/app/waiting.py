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
from typing import Any

from daedalus.core import accept, freenotes, items, messages, notes, plain, planning, planruns, plans, queue, rework, roles, versions
from daedalus.core.errors import ProposalError
from daedalus.core.goals import GoalError
from daedalus.core.items import Item
from daedalus.core.messages import Message
from daedalus.core.registry import SHARED_NAME
from daedalus.core.session import Session

from . import compare, describe

KEPT_FRESH_S = 600  # how long one he just kept has a card of its own
_LINK = re.compile(r"\[\[([^\]|#]+)\]\]")


def held_up(session: Session, asked: list[Message]) -> list[str]:
    """The tasks that can't go on: the askers', and everything that waits for one of them."""
    by_run: dict[str, list[str]] = {}
    for m in asked:
        if m.task is not None and m.plan_run is not None:
            by_run.setdefault(m.plan_run, []).append(m.task)
    return sorted({t for run, tasks in by_run.items() for t in _held(session, run, tasks)}, key=lambda t: (len(t), t))


def _held(session: Session, plan_run: str, tasks: list[str]) -> set[str]:
    from . import orchestrator

    out = set(tasks)
    with contextlib.suppress(OSError, ValueError, planruns.RunError):
        after = {t.id: t.after for t in orchestrator.plan_view(session, planruns.get(plan_run)).tasks}
        while more := {t for t, waits in after.items() if t not in out and out & set(waits)}:
            out |= more
    return out


def _more(title: str, lines: Any) -> list[dict[str, Any]]:
    """One part of what's under "More detail": the records, in their own words. ★ Nothing there is checked for being plain."""
    lines = [ln for ln in lines if ln]
    return [{"title": describe.MORE[title], "lines": lines}] if lines else []


def _options(i: Item, do: str, args: Any) -> dict[str, Any]:
    """The orchestrator's options he can press, as ``compare.shown`` lays them out. ★ A name is saved word for word, so one that isn't plain is
    never shown as a button that says something else."""
    out, left = [], 0
    for n, o in enumerate(i.choices, 1):
        if not plain.ok(o["name"], "option") or items.unfinished(o["name"]):
            left += 1
            continue
        s = i.suggested if i.suggested and i.suggested["option"] == n and i.suggested.get("ref") and plain.ok(i.suggested["why"], "reason") else None
        end = i.kind == items.FAILED and plain.ends(o)  # ★ "leave it" never starts Claude, and what it takes is nothing
        press = ("leave", {"id": i.id}) if end else ("rework", {"id": i.id, "option": n}) if o.get("same") else (do, args(o["name"]))
        out.append(compare.option(o["name"], *(o[k] if plain.ok(o[k], k) else "" for k in ("good", "but")), plain.NONE if end else o.get("extra"),
                                  *((s["why"], _opens(s["ref"]), s["ref"]) if s else ()), do=press[0], args=press[1]))
    return {**compare.shown(out, left), "same": describe.SAME_RESULT if out and all(o["do"] == "rework" for o in out) else ""}


def _opens(ref: str) -> str:
    """The note a suggestion rests on, for the drawer; "" for a file, which it doesn't open."""
    m = _LINK.search(ref)
    return f"[[{m.group(1)}]]" if m else ""


def _heading(i: Item, asked: list[Message], names: dict[str, str]) -> tuple[str, bool]:
    """(the question itself, whether it was made from what was asked)"""
    otherwise = describe.decision_heading(list(dict.fromkeys(names.get(m.asker, m.asker) for m in asked)))
    return plain.said(i.headline, "question", instead=asked[0].text if asked else otherwise, otherwise=otherwise)


def _decision(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    asked = messages.in_item(i.id)
    who = list(dict.fromkeys(names.get(m.asker, m.asker) for m in asked))
    heading, made = _heading(i, asked, names)
    why, made_too = (i.summary.strip(), False) if plain.ok(i.summary, "why") else (describe.why_asked(who), True)
    # ★ What Claude says is its suggestion, labelled so. Only Mohamed's click makes it the answer.
    buttons = [_button("Use Claude's answer", "answer", id=i.id, text=i.suggestion)] if i.suggestion else \
        [] if i.claude_why else [_button("Ask Claude", "ask_claude", id=i.id)]
    return {"label": describe.YOUR_CALL, "heading": heading, "why": why, "made": made or made_too,
            "after": _after(session, i), **_options(i, "answer", lambda text: {"id": i.id, "text": text}), "field": describe.OWN_ANSWER, "wait": _waits(session, i.plan_run, [m.task for m in asked], names), "buttons": buttons, "claude": i.suggestion or "",
            "claude_note": describe.CLAUDE_ASKED if i.claude_why and not i.suggestion else "",
            "more": _more("asked", [describe.question_fact(names.get(m.asker, m.asker), m.task, m.text) for m in asked])  # ★ every one, whole
            + _more("touches", list(dict.fromkeys(a for m in asked for a in m.about)))
            + _more("alone", list(dict.fromkeys(m.passed_why for m in asked if m.passed_why)))
            + _more("records", [describe.held_up(h)] if (h := held_up(session, asked)) else [])}


def _waits(session: Session, plan_run: str | None, tasks: list[str | None], names: dict[str, str]) -> str:
    """★ Who can't go on until he answers, and whether anyone else does, from the tasks as they are now."""
    if plan_run is None or not any(tasks):
        return ""
    from . import orchestrator

    run, held = planruns.get(plan_run), _held(session, plan_run, [t for t in tasks if t])
    try:
        agents = {t.id: names.get(t.agent, t.agent.capitalize()) for t in orchestrator.plan_view(session, run).tasks}
    except (OSError, ValueError):
        agents = {}
    who = list(dict.fromkeys(agents[t] for t in agents if t in held))
    others = any(t.status == "running" and t.task_id not in held for t in planruns.tasks(run.id))
    return describe.who_waits(who, run.status == "running", others)


def after(session: Session, item: str) -> dict[str, Any]:
    i = items.get(item)
    if i.project != session.active or not i.open or i.kind != items.DECISION:
        raise messages.MessageError(f"{item} isn't waiting for an answer in {session.active}")
    return _after(session, i)


def _after(session: Session, i: Item) -> dict[str, Any]:
    """★ What happens once he answers (commit 22b): the work goes on, or exactly what's still needed for that, with a button for it.
    ``resume``: the plan, when this answer is all it was stopped for. ``open``: another item, or "plan" for the plan's page."""
    from daedalus.terminal import planrun

    out = {"text": "", "resume": "", "open": "", "button": ""}
    if i.plan_run is None:
        return out
    run, ref = planruns.get(i.plan_run), _plan_ref(i.plan_run)
    if run.status == "running":
        return {**out, "text": describe.GOES_ON}
    if run.closed or run.status in ("done", "failed"):
        return {**out, "text": describe.PLAN_ENDED, "open": "plan", "button": describe.OPEN_PLAN}
    others = [j for j in items.waiting(session.active) if j.plan_run == run.id and j.id != i.id and j.kind == items.DECISION]
    if others:
        return {**out, "text": describe.also_answer(len(others), _heading(others[0], messages.in_item(others[0].id), _names(session))[0]),
                "open": others[0].id, "button": describe.OPEN_OTHER}
    if capped(session) and (cap := next((j for j in items.waiting(session.active) if j.kind == items.CAP), None)) and not _room(session, run):
        return {**out, "text": describe.CAP_FIRST, "open": cap.id, "button": describe.OPEN_CAP}
    if why := planrun.refusal(session, ref, resume=True):
        return {**out, "text": describe.sentence(why), "open": "plan", "button": describe.OPEN_PLAN}
    held = [t.task_id for t in planruns.tasks(run.id) if t.status == "stopped" and t.stop_reason == "checkin"]
    return {**out, "resume": ref, "text": describe.CHECKIN_COMES_BACK if held else describe.GOES_ON_THEN}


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
    heading, made = plain.said(i.headline or title, "headline", instead=title, otherwise=describe.PRACTICE_HEADING)
    facts = describe.practice_facts(where, next(iter(fm.get("project_refs") or []), None), list(fm.get("applies_to") or []), body)
    return {"label": describe.KEEP, "heading": heading, "why": i.summary if plain.ok(i.summary, "why") else describe.KEEP_WHY, "made": made,
            "checks": [_check(True, t) for t in describe.KEEP_CHECKS], "more": _more("from", facts[:-1]) + _more("whole", facts[-1:]),
            "buttons": [_button("Keep it", "promote", id=p.id), _button("Not this one", "reject", plan=p.id, reason="Mohamed didn't want to keep it")]}


def _check(ok: bool, text: str) -> dict[str, Any]:
    return {"ok": ok, "text": text}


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


going_on: str | None = None  # the run at work in this process: between its record's end and the orchestrator's turn he isn't asked either
being_handled: set[str] = set()  # ★ the runs that got stuck and that the orchestrator is looking at this moment: he's asked once it's done, whatever it did
found_lint: dict[str, Any] = {}  # app.errors.Sorted by project: the last look, which the workspace keeps fresh


def _lint(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    """★ What only he may change, each with the fix lint suggests. No button: the fix is his, in Obsidian."""
    mine = found_lint[session.active].mohamed
    return {"label": describe.WENT_WRONG, "heading": describe.lint_plain_heading(len(mine)), "why": describe.LINT_WHY,
            "more": _more("records", [e.text for e in mine])}


def lint_found(session: Session, found: Any) -> None:
    """A new look at the lint errors: his item is there exactly while something only he can fix is wrong."""
    found_lint[session.active] = found
    items.standing(session.active, items.LINT, bool(found.mohamed))


def finished_checks(session: Session, run: planruns.PlanRun | None) -> list[dict[str, Any]]:
    """What was checked of a finished plan, and everything that isn't as it should be: shown beside it on the Versions page."""
    from daedalus.terminal import followed

    if run is None:
        return []
    return _merge_checks(session, run, followed.of_plan(session, run), planruns.lint_of(run.id), _may_pass(session, run))


def finished_facts(session: Session, run: planruns.PlanRun) -> list[str]:
    """★ The records of a finished plan whole, for its own page: what was decided and whether it was followed, what the tests and the check
    of the code style said, how a clash was settled, and what it left."""
    from daedalus.terminal import closing, followed, uptodate

    clash, unknown = closing.fits_main(session, run)
    fits = [describe.conflicts_with_main(clash)] if clash else [describe.fit_unknown(unknown)] if unknown else \
        [describe.MERGE_AGAIN] if closing.main_moved(session, run) else []
    if clash and (last := uptodate.failed(session, run)) is not None:
        fits.append(uptodate.why_failed(last))
    written = [w.rel_path for w in freenotes.in_plan(run.id) if not w.undone_at]
    answered = len(messages.without_mohamed(session.active, plan_run=run.id))
    settled = [] if clash else uptodate.facts(session, run)
    return fits + settled + describe.decision_facts(followed.of_plan(session, run)) + describe.last_lint_facts(planruns.lint_of(run.id)) + describe.merge_facts(
        planruns.tasks(run.id), run.stop_text, _stat(session.active_repo, run.branch, run.updated_at), list(dict.fromkeys(written)), answered, _may_pass(session, run))


def _merge_checks(session: Session, run: planruns.PlanRun, found: dict[str, Any], lint: Any, may: list[Any]) -> list[dict[str, Any]]:
    """★ In the open, on the card: only what was checked, and everything that isn't as it should be."""
    from . import planpage

    out = [_check(*c) for c in describe.tests_check(run.stop_text)]
    if n := planpage.tests_changed(session, run):
        out.append(_check(False, describe.changed_tests_check(n)))
    if total := len(found["rows"]) + len(found["left"]):
        out.append(_check(*describe.followed_check(*(sum(r["verdict"] == v for r in found["rows"]) for v in ("followed", "not followed")), total)))
    if (said := describe.lint_check(lint)) is not None:
        out.append(_check(*said))
    if may:
        out.append(_check(False, describe.not_failing_check(len(may))))
    return sorted(out, key=lambda c: c["ok"])  # what isn't as it should be comes first


def _failed(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    """A plan that stopped for good before it was finished (commit 23d)."""
    from . import orchestrator, plainplan

    run = planruns.get(i.ref)
    ref, tasks = f"{run.slug}-v{run.version}", planruns.tasks(run.id)
    try:
        by_id = {t.id: t for t in orchestrator.plan_view(session, run).tasks}
    except (OSError, ValueError):
        by_id = {}
    bad = next((t for t in tasks if t.status == "failed"), None)
    done = sum(t.finished for t in tasks)
    if bad is not None and bad.task_id in by_id:
        t = by_id[bad.task_id]
        why = describe.failed_why(names.get(t.agent, t.agent.capitalize()), bad.iterations, plainplan.adds(t)[0], done, len(tasks))
    else:
        why = describe.FAILED_SUITE if done == len(tasks) else describe.failed_some(done, len(tasks))
    heading, made = plain.said(i.headline, "question", instead=describe.failed_heading(plan_title(session, run)))
    cut, tries = _cut_tries(bad.run_id if bad is not None else None)
    return {"label": describe.WENT_WRONG, "heading": heading, "why": i.summary if plain.ok(i.summary, "why") else plain.made(why, "why", describe.failed_some(done, len(tasks))), "made": made,
            "checks": _versions_now(session, run), **_options(i, "change", lambda text: {"plan": ref, "text": text}),
            "buttons": [_button(describe.HAVE_CLAUDE["name"], "change", plan=ref, text=describe.FAILED_WORDS), _button(describe.LEAVE_PLAN, "leave", id=i.id)], "field": describe.OWN_ANSWER,
            "more": _more("records", [*(describe.failed_task(t) for t in tasks if t.status in ("failed", "stopped")), run.stop_text or ""])
            + _more("tries", [describe.cut_off_check(cut, tries)[1]] if cut else [])}


def _cut_tries(run_id: str | None) -> tuple[int, int]:
    """(how many of a step's tries were cut off, how many there were), from the run's own record."""
    from daedalus.terminal import loop

    with contextlib.suppress(OSError, ValueError, LookupError, GoalError):
        tries = loop.load_state(run_id)["iterations"] if run_id else []
        return sum(bool(i.get("cut_off")) for i in tries), len(tries)
    return 0, 0


def _versions_now(session: Session, run: planruns.PlanRun) -> list[dict[str, Any]]:
    """★ How the plan's other versions stand, beside words that may have been written without knowing (commit 24.0)."""
    from . import standing

    others = [p for p in standing.read(session).plans or () if p.slug == run.slug and p.version != run.version and p.status not in ("replaced", "rejected")]
    return [_check(p.status in ("merged", "ready"), p.line) for p in others]


def _unanswered(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    """A message of his that got no whole answer: the reply was cut off twice (commit 24.0)."""
    return {"label": describe.WENT_WRONG, "heading": describe.UNANSWERED_HEADING, "why": describe.UNANSWERED_WHY,
            "checks": [], "more": [{"title": describe.UNANSWERED_ASKED, "lines": [items.what_he_asked(i.id)[1]]}],
            "buttons": [_button(describe.ASK_AGAIN, "again", id=i.id), _button(describe.LEAVE_IT, "again", id=i.id, drop=True)]}


def _may_pass(session: Session, run: planruns.PlanRun) -> list[tuple[str, str]]:
    from daedalus.terminal import followed

    try:
        view, _fm = followed.plan_note(session, run)
    except (OSError, ValueError):  # the plan's note is gone; the run isn't
        return []
    return [x for t in view.tasks for x in t.may_pass]


def out_of_day(p: planning.Planning) -> bool:
    """★ Planning that today's money stopped: it's in the cap's own item, so he sees one message and not two (commit 26.0)."""
    from daedalus.terminal.ledger import DAY_FULL

    return p.status == planning.PAUSED and p.paused_for == "budget" and DAY_FULL in (p.paused_text or "")


def capped(session: Session) -> list[tuple[str, str, str]]:
    """What the daily cap stopped and hasn't gone on since: (what it is, the plan's ref or "", what he calls it)."""
    from daedalus.terminal import loop

    out = []
    for r in planruns.runs(session.active):
        held = [t for t in planruns.tasks(r.id) if t.status == "stopped" and t.stop_reason == "daily_cap"]
        if held and r.status == "stopped" and not r.closed:
            out.append((describe.cap_paused_plan(plan_title(session, r), [t.task_id for t in held]), f"{r.slug}-v{r.version}", plan_title(session, r)))
    for s in loop.all_runs(session.active):
        if s["stop_reason"] == loop.DAILY_CAP and s["status"] == "stopped" and not s.get("plan_run") and Path(s["wt_path"]).is_dir():
            out.append((describe.cap_paused_run(s["goal_slug"], s["agent"], s.get("goal") or ""), "", describe.CAP_SMALL))
    out += [(describe.CAP_PLANNING, "", describe.CAP_PLANNING) for p in planning.paused(session.active) if out_of_day(p)]
    return out


def _room_now(session: Session, cfg: Any = None) -> bool:
    from daedalus.terminal import planrun
    from daedalus.terminal.config import load_config

    return planrun.room_today(cfg or load_config().at(session.active_repo)) >= planrun.ROOM_TO_GO_ON


def _frees(session: Session, cfg: Any = None) -> list[tuple[str, bool]]:
    """Each plan the cap stopped, and whether there's room for it to go on now."""
    refs = [ref for _, ref, _ in capped(session) if ref]
    free = bool(refs) and _room_now(session, cfg)
    return [(ref, free) for ref in refs]


def _cap(session: Session, cfg: Any) -> dict[str, Any]:
    """The daily cap stopped a run (commit 22.0). ★ No button raises the cap, and no command does: it's his, in a file."""
    from daedalus.terminal import ledger
    from daedalus.terminal.config import load_config

    cfg = cfg or load_config().at(session.active_repo)
    cap, spent, paused = cfg.cap(), ledger.spent(since_utc=ledger.start_of_day(ledger.utc_now())), capped(session)
    room = _room_now(session, cfg)
    free = [_button(f"Resume {ref}", "resume", plan=ref) for _, ref, _ in paused if ref and room]
    free += [_button(describe.CAP_PLAN_AGAIN, "planning_again", id=p.id) for p in planning.paused(session.active) if room and out_of_day(p)]
    return {"label": describe.YOUR_CALL if free else describe.WENT_WRONG, "heading": describe.CAP_FREE if free else describe.CAP_HEADING, "why": describe.cap_why(spent, cap, bool(free), list(dict.fromkeys(name for _, _, name in paused))),
            "more": _more("records", describe.cap_facts(spent, cap, [what for what, *_ in paused], cfg.cap_file())), "buttons": free}


def _limits(cfg: Any, session: Session) -> tuple[int, int]:
    from daedalus.terminal.config import load_config

    cfg = cfg or load_config().at(session.active_repo)
    return cfg.plan_minutes, cfg.plan_turns


def _planning(session: Session, i: Item, cfg: Any) -> dict[str, Any]:
    """Planning is paused (commit 23e). ★ Only his press goes on with it."""
    p = planning.get(i.ref.partition(":")[0])
    heading, why = describe.planning_paused(p, _limits(cfg, session))
    return {"label": describe.WENT_WRONG if p.paused_for != "stopped" else describe.YOUR_CALL, "heading": heading, "why": why,
            "more": _more("asked_for", [p.words]) + _more("records", [p.paused_text or ""]),
            "buttons": [_button(describe.PLANNING_BUTTONS["again"], "planning_again", id=p.id), _button(describe.PLANNING_BUTTONS["drop"], "planning_drop", id=p.id)]}


def _planned(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    """A plan they wrote together waits for him."""
    from . import planpage, plainplan

    slug, v = plans.resolve(session, i.ref)
    p = planning.of_plan(session.active, i.ref)
    open_ = bool(p and p.not_settled)
    title = plainplan.title(planpage._view(session, v))
    return {"label": describe.YOUR_CALL, "heading": plain.made(describe.PLANNED_HEADING.format(title=title), "headline", "A plan is ready for you"),
            "why": describe.PLANNED_OPEN if open_ else describe.PLANNED_WHY, "open_plan": i.ref}


def scripts_wait(session: Session, run: planruns.PlanRun | None) -> list[str]:
    """★ The packages whose own program waits for his yes (commit 26a): in this plan's copy, or in his project."""
    from daedalus.sandbox import packages
    from daedalus.sandbox.errors import SandboxError

    copy = Path(run.worktree_path) if run is not None and Path(run.worktree_path).is_dir() else None
    try:
        return packages.unanswered(session.active, session.active_repo, copy)
    except (SandboxError, OSError):
        return []


def _script(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    name = i.ref.rsplit("@", 1)[0]
    return {"label": describe.YOUR_CALL, "heading": plain.made(describe.SCRIPT_HEADING.format(name=name), "headline", describe.SCRIPT_HEADING.format(name="something your project needs")),
            "why": describe.SCRIPT_WHY, "more": _more("records", [i.ref]),
            "buttons": [_button(describe.SCRIPT_YES, "script", id=i.id, say="yes"), _button(describe.SCRIPT_NO, "script", id=i.id, say="no")]}


def script_goes_on(session: Session, item: str) -> str:
    """The plan that goes on with this answer, when it's the last thing it was stopped for; else ""."""
    from daedalus.terminal import planrun

    if not items.exists(item):
        return ""
    i = items.get(item)
    if i.project != session.active or not i.open or i.kind != items.SCRIPT or i.plan_run is None:
        return ""
    run = planruns.get(i.plan_run)
    if run.status != "stopped" or run.stop_reason != "setup" or set(scripts_wait(session, run)) - {i.ref}:
        return ""
    ref = _plan_ref(run.id)
    return "" if planrun.refusal(session, ref, resume=True) else ref


VIEWS = {items.SCRIPT: _script, items.PLANNED: _planned, items.DECISION: _decision, items.PRACTICE: _practice, items.LINT: _lint, items.FAILED: _failed, items.UNANSWERED: _unanswered}


def _checkin(session: Session, i: Item, names: dict[str, str], prompts: dict[str, Any]) -> dict[str, Any]:
    """The loop's own question: its facts, exactly as it was asked, and its choices, answered by its id."""
    q = prompts[i.ref]
    own = plain.ok(i.headline, "question") and plain.ok(i.summary, "why")
    return {"label": describe.YOUR_CALL, "wait": _waits(session, i.plan_run, [i.task], names),
            "heading": i.headline if own else plain.made(q.heading, "question", describe.PRACTICE_HEADING),
            "why": i.summary if own else plain.made(describe.checkin_why(q.panel, list(q.facts)), "why", describe.CHECKIN_WHY), "made": not own,
            "more": _more("records", [*([f"From {i.task}"] if i.task else []), *q.facts]),
            "confirm": {"id": q.id, "panel": q.panel, "choices": list(q.choices)}}


def sync(session: Session) -> None:
    """★ The list follows the records, whatever any model did: a finished plan that isn't merged has its item, and an
    item whose record is settled goes."""
    items.standing(session.active, items.CAP, bool(capped(session)))
    for r in planruns.runs(session.active):
        if unfinished(session, r):
            items.add(session.active, items.FAILED, r.id, r.id, again=True)
    asks: dict[str, str | None] = {s: None for s in scripts_wait(session, None)}
    for r in planruns.runs(session.active):
        if r.status in ("running", "stopped") and not r.closed:
            asks |= {s: r.id for s in scripts_wait(session, r)}
    for ref, run_id in asks.items():
        items.add(session.active, items.SCRIPT, ref, run_id, again=True)
    asked = planning.waiting(session.active)
    stuck = {f"{p.id}:{p.pauses}" for p in asked if p.status == planning.PAUSED and not out_of_day(p)}
    for ref in stuck:  # each pause is an item of its own: one that was settled never comes back
        items.add(session.active, items.PLANNING, ref)
    ready = {ref for ref in planning.made(session.active) if _pending(session, ref)}
    for ref in ready:
        items.add(session.active, items.PLANNED, ref)
    for i in items.waiting(session.active):
        if i.kind in (items.PLANNING, items.PLANNED):
            if i.ref not in (stuck if i.kind == items.PLANNING else ready):
                items.settle(i.id)
        elif i.kind == items.MERGE:  # ★ from before commit 25a: finished work is version control's now, and is on the Versions page
            items.settle(i.id, "gone")
        elif i.kind == items.SCRIPT:
            if i.ref not in asks:
                items.settle(i.id)
        elif i.kind == items.FAILED:
            if not unfinished(session, planruns.get(i.ref)):
                items.settle(i.id)
        elif i.kind == items.PRACTICE:
            p = queue.get(i.ref)
            if p.status != "pending" and not (p.status == "applied" and (session.registry.shared / p.rel_path).exists()):
                items.settle(i.id)


def _pending(session: Session, ref: str) -> bool:
    try:
        return plans.resolve(session, ref)[1].status == "pending"
    except (ProposalError, OSError, ValueError):
        return False


def unfinished(session: Session, run: planruns.PlanRun) -> bool:
    """★ It ended without being done, and nothing came of that yet: there's no newer version, its work is still there, and he didn't leave it."""
    if run.status != "failed" or run.closed or not Path(run.worktree_path).is_dir() or f"plan:{run.id}" in versions.aside(session.active):
        return False
    return planruns.for_plan(session.active, run.plan_change_id).id == run.id \
        and not any(v.version > run.version for v in plans.versions(session, run.slug))


def sent_back(session: Session, i: Item) -> bool:
    """★ He asked Claude to change this item's plan. It isn't his turn until there's a new version, or the request is dropped."""
    return i.kind == items.FAILED and bool(i.plan_run) and bool(planning.waiting(session.active, _plan_ref(i.plan_run)))


def _plan_ref(plan_run: str | None) -> str:
    if plan_run is None:
        return ""
    run = planruns.get(plan_run)
    return f"{run.slug}-v{run.version}"


EMPTY = {"why": "", "made": False, "options": [], "others": "", "none": "", "same": "", "checks": [], "wait": "", "field": "", "buttons": [], "more": [], "after": {}}
# ★ Who asked, what was tried and the errors aren't on these (commit 25c): the plan's page and the activity history have them, whole. The other
# kinds keep "More detail", because what's under it is what he has to look at: the notes to fix, the lesson itself, how to raise the cap.
NO_MORE = (items.DECISION, items.FAILED, items.CHECKIN)


def view(session: Session, i: Item, names: dict[str, str], prompts: dict[str, Any], cfg: Any = None) -> dict[str, Any]:
    """★ What he reads first is plain, whoever wrote it: ``core.plain`` is asked again here. ``facts``: everything from the records, which
    is under "More detail" whole."""
    v = {**EMPTY, **(_checkin(session, i, names, prompts) if i.kind == items.CHECKIN else _cap(session, cfg) if i.kind == items.CAP else _planning(session, i, cfg) if i.kind == items.PLANNING else VIEWS[i.kind](session, i, names))}
    return {**v, "id": i.id, "kind": i.kind, "plan": v.pop("open_plan", "") or _plan_ref(i.plan_run), "plan_text": describe.OPEN_PLAN, "words": describe.ITEM_WORDS,
            "made": describe.FROM_RECORDS if v["made"] else "", "worded": bool(i.headline), "facts": [ln for m in v["more"] for ln in m["lines"]], "more": [] if i.kind in NO_MORE else v["more"], "talk": _talk(i)}


def _talk(i: Item) -> dict[str, Any]:
    """What he and the orchestrator said about it, and his own words that wait for his yes."""
    said = items.talk(i.id) if i.kind in (items.DECISION, items.FAILED) else []
    return {"said": [{"who": describe.TALK_NAMES[t.who], "his": t.who == "him", "text": t.text} for t in said], "mine": bool(said and said[-1].his)}


def not_yet(plan_run: str) -> bool:
    """★ It got stuck, and the orchestrator hasn't had its turn about it: it isn't his yet."""
    return plan_run in being_handled or plan_run == going_on


def _names(session: Session) -> dict[str, str]:
    return {r.slug: r.name for r in roles.load(session)}


def listed(session: Session, prompts: dict[str, Any] | None = None, cfg: Any = None, held: bool = False) -> list[dict[str, Any]]:
    """``prompts``: the check-ins open in this process, by id. ``cfg``: the settings it runs with (the daily cap). ``held``: a stuck plan the
    orchestrator is still looking at too, which only it is shown."""
    sync(session)
    names, prompts = _names(session), prompts or {}
    return [view(session, i, names, prompts, cfg) for i in items.waiting(session.active)
            if not sent_back(session, i) and not (i.kind == items.FAILED and not held and not_yet(i.ref)) and (i.kind != items.CHECKIN or i.ref in prompts) and (i.kind != items.LINT or session.active in found_lint)]


def _basis_ref(session: Session, basis: str, kind: str | None) -> str | None:
    """The note a basis link opens in the drawer."""
    m = _LINK.search(basis or "")
    return None if m is None else f"{'shared' if kind == 'practice' else session.active}:{m.group(1)}.md"


def kept(session: Session) -> dict[str, Any]:
    """What he kept that agents proposed, each with Take it back (commit 23.0). ``fresh``: just now, so it stays where the item was."""
    rows, seen = [], items.cleared(SHARED_NAME, "kept")
    for k in accept.kept(session):
        if k.ref in seen:
            continue
        path = session.registry.shared / k.ref.split(":", 1)[1]
        with contextlib.suppress(OSError):
            rows.append({"ref": k.ref, "title": k.title, "note": describe.KEPT_NOTE, "button": describe.TAKE_BACK, "open": describe.OPEN_IT,
                         "fresh": time.time() - path.stat().st_mtime < KEPT_FRESH_S})
    return {"rows": rows, "fresh": describe.KEPT_NOW, **describe.HANDLED}


def added(session: Session) -> dict[str, Any]:
    """What went into the project on his standing instruction (commit 25a), each with Take it out, until he has seen it."""
    from daedalus.core import versions

    seen = items.cleared(session.active, "added")
    rows = [{"id": a.id, "title": describe.added_row(a.titles), "note": describe.version_done(a), "button": describe.VC_BUTTONS["out"], "see": {"label": describe.VC_BUTTONS["see"], "args": {"keys": list(a.keys)}} if a.detail.get("page") else None}
            for a in reversed(versions.actions(session.active)) if a.kind == versions.ADD and a.who == versions.STANDING and a.status == "done" and a.id not in seen]
    return {"rows": rows, **describe.HANDLED}


def another_way(session: Session) -> dict[str, Any]:
    """What went on another way (commit 25c), until he has seen it. ★ That it's moving again is said once the next version's run is there."""
    seen, runs = items.cleared(session.active, "way"), rework.runs_of(session.active)
    return {"rows": [{"id": r.id, "title": describe.went_another_way(plan_title(session, planruns.get(r.from_run)), r.pieces, runs[(r.slug, r.now)].status if (r.slug, r.now) in runs else None, r.who == versions.ASKED),
                      "note": describe.WAY_NOTE} for r in reversed(rework.all_of(session.active)) if r.id not in seen]}


def got_it(session: Session, what: list[str]) -> int:
    """★ His "Got it" (commit 24a), on one row of "Handled for you" or on every one he was shown. Only what's there can be cleared, so a
    question, a failure or a merge never is, whatever the page sends. All of them, or none."""
    rows, there, went_in = [], {k.ref for k in accept.kept(session)}, {r["id"] for r in added(session)["rows"]}
    ways = {r["id"] for r in another_way(session)["rows"]}
    for w in dict.fromkeys(what):
        kind, _, ref = w.partition(":")
        if kind == "answer" and messages.exists(ref) and (m := messages.get(ref)).project == session.active and m.status == messages.ANSWERED \
                and m.answered_by != messages.MOHAMED:
            rows.append((session.active, kind, ref))
        elif (kind == "added" and ref in went_in) or (kind == "way" and ref in ways):
            rows.append((session.active, kind, ref))
        elif kind == "kept" and ref in there:
            rows.append((SHARED_NAME, kind, ref))
        elif kind != "kept":  # one he took back a moment ago is gone from the list already
            raise ValueError(describe.NOT_HANDLED)
    if not rows:
        raise ValueError(describe.NOT_HANDLED)
    items.clear(rows)
    return len(rows)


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
    from . import planpage, standing

    run = planruns.latest(session.active)
    found = items.brief_of(run.id) if run is not None else None
    if found is None or planpage.outdated(session, run, found[1]):
        return ""
    now = [p.line for p in standing.read(session).plans or () if p.ref == f"{run.slug}-v{run.version}"]
    return "\n\n".join([found[0], *([describe.standing_beside(now)] if now else [])])  # ★ the records' line under its words


def everything(session: Session, prompts: dict[str, Any] | None = None, cfg: Any = None) -> dict[str, Any]:
    return {"items": listed(session, prompts, cfg), "without_you": without_you(session), "brief": brief(session),
            "added": added(session), "kept": {**kept(session), "ways": another_way(session)["rows"], "switch": {**describe.WAYS, "now": versions.setting(session.active, "ways")}}}
