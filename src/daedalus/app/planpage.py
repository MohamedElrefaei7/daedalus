"""The Plans page (commit 20a): every plan in the project as a card, and one plan on its own page. Read-only.

★ Status, tasks, tries and costs always come from the records (the queue, the runs, the ledger, git). The orchestrator's
summary of a plan sits beside them as its words, with when it was written, and nothing here reads it to decide anything.
★ Only the active project's plans: every lookup goes through ``plans`` with the session.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from daedalus.core import freenotes, goals, items, links, messages, planning, planruns, plans, queue, roles, versions, worktree
from daedalus.core.plans import Version
from daedalus.core.planruns import PlanRun
from daedalus.core.session import Session
from daedalus.sandbox.config import max_agents

from . import describe, ideas, panels, plainplan, reading, waiting



def _text(session: Session, v: Version) -> str:
    """An approved plan reads from its note, any other from its proposal. A note that's gone falls back to the proposal."""
    if v.id is None or v.status == "applied":
        text = panels._note_content(session, v.rel_path)
        if text or v.id is None:
            return text
    return queue.get(v.id).content


def _view(session: Session, v: Version) -> plans.PlanView:
    return plans.view(_text(session, v), v.rel_path)


def find(session: Session, plan_ref: str) -> tuple[str, Version]:
    """★ Only the active project's own plans, by ``<slug>-v<N>``."""
    slug, _, n = plan_ref.rpartition("-v")
    for v in plans.versions(session, slug) if slug else ():
        if str(v.version) == n:
            return slug, v
    raise panels.PanelError(describe.NO_SUCH_PLAN.format(ref=plan_ref))


def ref_of(slug: str, version: int) -> str:
    return f"{slug}-v{version}"


def _run_of(session: Session, v: Version) -> PlanRun | None:
    return planruns.for_plan(session.active, v.id) if v.id and v.status == "applied" else None


def run_of(session: Session, plan_ref: str) -> PlanRun | None:
    return _run_of(session, find(session, plan_ref)[1])


def has_work(session: Session, run: PlanRun) -> bool:
    """The plan's branch is still there."""
    return run.wt_slug in worktree.records(session.active)


def setup_of(session: Session, v: Version) -> tuple[Any, list[Any]]:
    """(the project's checkup as far as it's known, what in it this plan can't run without)."""
    from daedalus.terminal import checkup

    found = checkup.known(session)
    return found, found.blocking(checkup.red_files(plans._fm_of(_text(session, v)).get("tasks") or []))


def status_of(session: Session, v: Version, run: PlanRun | None, waits: set[str], old_format: bool = False) -> tuple[str, str]:
    """★ Where a plan really is, from the records alone: ``(status, why)``. ``waits``: the runs an agent's question or a
    check-in holds up. ★ "Ready to merge" is said only when it would merge into main as main is now (``closing.fits_main``)."""
    from daedalus.terminal import closing

    if not (run is not None and (run.closed or run.status == "running")) and v.status != "superseded" \
            and (asked := planning.waiting(session.active, ref_of(v.slug, v.version))):
        return "changing", {planning.PLANNING: describe.CHANGING_NOW, planning.PAUSED: describe.CHANGING_PAUSED}.get(asked[0].status, describe.CHANGING)
    if v.status in ("pending", "applying"):
        return "pending", describe.PLAN_WHY["pending"]
    if v.status == "rejected":
        return "rejected", describe.rejected_line(v.reason)
    if v.status == "superseded":
        return "replaced", ""
    if v.status not in ("applied", "accepted"):
        return "revise", describe.PLAN_WHY["broken"]
    if run is None:
        if old_format:
            return "revise", describe.PLAN_WHY["old_format"]
        # ★ What the project lacks is never the plan's fault, so it has its own status (commit 22e)
        stuck = setup_of(session, v)[1]
        return ("setup", stuck[0].text) if stuck else ("needs_you", describe.PLAN_WHY["not_run"])
    if run.closed:  # ★ it was added; whether it's still in is the version actions' to say (commit 25e)
        out = versions.taken_out(session.active).get(f"plan:{run.id}")
        return ("merged", describe.merged_line(run.merged_sha)) if out is None else ("out", describe.out_since(out.updated_at, out.kind == versions.BACK))
    if run.status == "running":
        return ("needs_you", describe.PLAN_WHY["question"]) if run.id in waits else ("progress", "")
    if f"plan:{run.id}" in versions.aside(session.active) and has_work(session, run):
        return "aside", describe.PLAN_WHY["aside"]
    if not has_work(session, run):
        return "discarded", describe.PLAN_WHY["discarded"]
    if run.status == "done":
        files, unknown = closing.fits_main(session, run)
        if files:
            return "conflict", describe.conflicts_with_main(files)
        if unknown:  # ★ never "ready" about something nobody could check
            return "unchecked", describe.fit_unknown(unknown)
        return "ready", describe.PLAN_WHY["ready"] + (f". {describe.MERGE_AGAIN}" if closing.main_moved(session, run) else "")
    if run.status == "stopped" and run.stop_reason in queue.RESUMABLE:
        if run.id in waits or run.stop_reason == "question":
            return "needs_you", describe.PLAN_WHY["question" if run.id in waits else "answered"]
        if run.stop_reason == "setup":
            return "setup", describe.one_line(run.stop_text or "", 300)
        why = describe.run_status_phrase({"status": "stopped", "stop_reason": run.stop_reason})
        return "needs_you", why[:1].upper() + why[1:]
    if run.status == "pending":
        return "needs_you", describe.PLAN_WHY["not_run"]
    why = describe.run_status_phrase({"status": "failed", "stop_reason": run.stop_reason})
    return "revise", why[:1].upper() + why[1:]


def _waits(session: Session, prompts: Any) -> set[str]:
    return {i.plan_run for i in items.waiting(session.active)
            if i.plan_run and (i.kind == items.DECISION or (i.kind == items.CHECKIN and i.ref in prompts))}


def _tasks(pv: plans.PlanView, run: PlanRun | None) -> list[tuple[plans.TaskView, planruns.PlanTask | None]]:
    rows = {t.task_id: t for t in planruns.tasks(run.id)} if run is not None else {}
    return [(t, rows.get(t.id)) for t in pv.tasks]


def _asking(session: Session, run: PlanRun | None, prompts: Any) -> set[str]:
    """The tasks whose agent waits for his answer."""
    if run is None:
        return set()
    return {str(t) for i in items.waiting(session.active) if i.plan_run == run.id and (i.kind == items.DECISION or (i.kind == items.CHECKIN and i.ref in prompts))
            for t in [i.task, *(m.task for m in messages.in_item(i.id))] if t}


def tests_changed(session: Session, run: PlanRun) -> int:
    """How many test files that were there before the plan it changed."""
    if (wanted := change_range(session, run)) is None:
        return 0
    try:
        out = _git(session.active_repo, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=MD", wanted)
    except subprocess.CalledProcessError:
        return 0
    return sum(roles.is_test_file(f) for f in out.split("\0") if f)


def _follows(session: Session, pv: plans.PlanView, run: PlanRun | None, fm: dict[str, Any]) -> list[dict[str, Any]]:
    """The decisions of his that hold for this plan: those it cites, those made with it, and every other one it's checked against."""
    from daedalus.terminal import followed

    asked = {c.get("decision"): c for c in pv.choices if isinstance(c.get("decision"), int)}
    out = [{"text": plainplan.decided(d.choice, asked.get(n)) if d.note else d.choice, "ref": d.note if d.note else d.basis}
           for n, d in enumerate(pv.decisions, 1) if d.note or not d.is_new]
    there = {followed._stem(ln.target) for d in out for ln in links.scan(d["ref"])}
    return out + [{"text": a.text, "ref": f"[[{a.ref}]]"} for a in followed.applying(session, pv, run, None, fm)
                  if a.ref and followed._stem(a.ref) not in there]


def _old_format(session: Session, v: Version) -> bool:
    return goals.before_roles(plans._fm_of(_text(session, v)).get("tasks") or [])


def _stands(session: Session, pv: plans.PlanView, run: PlanRun | None, status: str) -> dict[str, Any]:
    """Where it stands: the orchestrator's summary with when it was written, or one made here from the records, and
    labelled so. ★ An old summary isn't shown: the records are, and the note says why."""
    facts = describe.stands_from_records(status, [(t.id, row) for t, row in _tasks(pv, run)])
    if run is None or (found := items.brief_of(run.id)) is None:
        return {"text": facts, "note": describe.STANDS_MADE, "stale": False, "made": True}
    text, at = found
    old = outdated(session, run, at)
    return {"text": facts if old else text, "note": describe.brief_note(when(at), old), "stale": bool(old), "made": bool(old)}


def outdated(session: Session, run: PlanRun | None, at: str) -> str:
    """★ What happened since a summary was written that makes it old (commit 23.0), or "": the plan's own merge, a "Bring up to
    date" that landed, a finished try, or, while it isn't merged, a change to main's code. ``run`` None: only main."""
    from daedalus.terminal import uptodate

    written = _time(at)
    if run is not None:
        if run.closed and written < _time(run.updated_at):
            return describe.OLD_MERGED
        if any(s.get("landed") and written < _time(s["updated"]) for s in uptodate.states(run)):
            return describe.OLD_UPDATED
        if (last := last_try_at(run)) is not None and written < last:
            return describe.OLD_TRY
        if run.closed:
            return ""
    try:
        moved = worktree.code_changed_at(session.active_repo)
    except (worktree.WorktreeError, subprocess.SubprocessError, OSError):
        return ""
    return describe.OLD_MAIN if moved is not None and written < datetime.fromtimestamp(moved).astimezone() else ""


def _time(at: str) -> datetime:
    return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone()


def when(at: str) -> str:
    """A time as Mohamed reads it, on his own clock."""
    t = _time(at)
    return f"{t:%b} {t.day}, {t:%H:%M}" + ("" if t.year == datetime.now().year else f", {t.year}")


def _tries(t: planruns.PlanTask) -> list[dict[str, Any]]:
    from daedalus.terminal import loop

    if t.run_id is None:
        return []
    try:
        return loop.load_state(t.run_id)["iterations"]
    except goals.GoalError:  # its state file is gone; the queue still has the counts
        return []


def last_try_at(run: PlanRun) -> datetime | None:
    """When the last try to finish did."""
    found = []
    for t in planruns.tasks(run.id):
        found += [i["at"] for i in _tries(t) if i.get("at")]
        if t.ended_at and t.iterations:
            found.append(t.ended_at)
    return max(map(_time, found), default=None)


# The page of plans ------------------------------------------------------------------------------------------------

def current(session: Session) -> Iterator[tuple[str, Version, PlanRun | None]]:
    """Every plan at its latest version; an earlier one is there too only while its own work is, so nothing Mohamed could still add disappears
    behind a revision."""
    for slug, chain in plans.every_version(session).items():
        for v in chain:
            run = _run_of(session, v)
            if v is chain[-1] or (run is not None and not run.closed and has_work(session, run)):
                yield slug, v, run


def cards(session: Session, prompts: Any = (), live_run: str | None = None, limits: tuple[int, int] = (0, 0)) -> dict[str, Any]:
    """Every plan, by status and newest first."""
    from daedalus.terminal import closing, planrun

    planrun.reconcile_merged(session)
    waits, by_status = _waits(session, prompts), {s: [] for s in describe.PLAN_STATUSES}
    names, at_once = {r.slug: r.name for r in roles.load(session)}, max_agents(session.active_repo)
    for slug, v, run in current(session):
        pv = _view(session, v)
        status, why = status_of(session, v, run, waits, run is None and _old_format(session, v))
        label, tone = describe.PLAN_STATUSES.get(status, ("", ""))
        rows = _tasks(pv, run)
        asking = _asking(session, run, prompts)
        made = [g for g in plainplan.groups(rows, names, at_once, run, asking)]
        by_status.setdefault(status, []).append({
            "ref": ref_of(slug, v.version), "title": plainplan.title(pv), "summary": plainplan.summary(pv)[0], "status": status, "label": label,
            "tone": tone, "now": plainplan.now(status, why, rows, names, run, plainplan.went_on(session, pv)), "groups": made, "finished": status in describe.PLAN_FINISHED, "here": run is not None and run.id == live_run,
            "newest": queue.get(v.id).created_at if v.id else str(plans._fm_of(_text(session, v)).get("created", ""))})
    out = [c for s in by_status for c in sorted(by_status[s], key=lambda c: (c["newest"], c["ref"]), reverse=True)]
    done = sum(c["finished"] for c in out)
    left = [describe.leftover_line(c) for c in closing.leftovers(session)]  # ★ named here, never deleted for him
    return {"project": session.active, "idea": ideas.view(session), "talk": talk(session, limits), "talk_words": describe.TALK_WORDS, "cards": out, "leftovers": [describe.COPIES_KEPT, *left] if left else [], "words": {**describe.PLANS_WORDS, "finished": f"Finished ({done})" if done else ""}}


# The conversation (commit 23f) ---------------------------------------------------------------------------------------

def talk(session: Session, limits: tuple[int, int]) -> dict[str, Any] | None:
    """The planning that goes on now, or else the last one while it's paused or its plan still waits for him. ★ From the records, so a reload
    changes nothing."""
    if (p := planning.current(session.active) or planning.last_ended(session.active)) is None:
        return None
    steps, title, why, now = planning.steps(p.id), describe.PLANNING_TITLE, "", ""
    if p.status == planning.DONE:
        try:
            v = find(session, p.made)[1]
        except panels.PanelError:
            return None
        if v.status != "pending":
            return None
        title = describe.PLANNED_TITLE.format(title=plainplan.title(_view(session, v)))
    elif p.status == planning.PAUSED:
        title, why = describe.planning_paused(p, limits)
    else:
        now = describe.PLANNING_NOW.get(steps[-1].kind if steps else "", describe.CLAUDE_AT_WORK)
        if p.plan:
            title = describe.PLANNING_CHANGE.format(title=_title_of(session, p.plan))
    names = {"claude": describe.CLAUDE[0], **{r.slug: r.name for r in roles.load(session)}}
    return {"id": p.id, "state": p.status, "title": title, "words": p.words, "why": why, "now": now, "plan": p.made or "" if p.status == planning.DONE else "",
            "steps": [{"who": names.get(s.who, s.who), "line": line, "full": full if full != line else ""} for s, line, full in reading.shown(steps)],
            "buttons": planning_actions(p) if p.status in planning.OPEN else []}


def _title_of(session: Session, plan_ref: str) -> str:
    try:
        return plainplan.title(_view(session, find(session, plan_ref)[1]))
    except panels.PanelError:
        return plan_ref


# One plan ---------------------------------------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, timeout=60).stdout


def change_range(session: Session, run: PlanRun | None) -> str | None:
    """What git compares to show the plan's changes: its branch against main, or, once merged, what the merge brought."""
    from daedalus.terminal import planrun

    if run is None:
        return None
    repo = session.active_repo
    try:
        if not run.closed:
            worktree.head_of(repo, run.branch)
            return f"HEAD...{run.branch}"
        parents = _git(repo, "rev-list", "--parents", "-n1", str(run.merged_sha)).split()[1:]
        if len(parents) == 2:
            return f"{parents[0]}...{parents[1]}"
        bases = [t.base for t in planruns.tasks(run.id) if t.base]  # merged by hand, with no merge commit
        heads = planrun._merged_heads(session, run)
        return f"{bases[0]}...{heads[-1]}" if bases and heads else None
    except (worktree.WorktreeError, subprocess.CalledProcessError):
        return None


def changed_files(session: Session, run: PlanRun | None) -> list[dict[str, Any]]:
    wanted = change_range(session, run)
    if wanted is None:
        return []
    try:
        out = _git(session.active_repo, "diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", wanted)
    except subprocess.CalledProcessError:
        return []
    rows = [r.split("\t", 2) for r in out.split("\0") if r]
    return [{"path": path, "text": describe.file_change(path, add, gone)} for add, gone, path in rows]


def file_diff(session: Session, plan_ref: str, path: str) -> dict[str, Any]:
    """One changed file's diff. ★ Only a file the plan really changed: the path is looked up, never opened."""
    _, v = find(session, plan_ref)
    run = _run_of(session, v)
    if path not in {f["path"] for f in changed_files(session, run)}:
        raise panels.PanelError(f"{plan_ref} didn't change {path}")
    text = _git(session.active_repo, "diff", "--no-color", "--no-ext-diff", "--no-renames", str(change_range(session, run)), "--", path)
    got = panels.diff_files(text)
    return {"path": path, "lines": [ln for f in got["files"] for ln in f["lines"] if ln["kind"] != "meta"],
            "cut": describe.DIFF_CUT if got["cut"] else ""}


def _log_of(session: Session, row: planruns.PlanTask, i: dict[str, Any]) -> str:
    """The note that try's log is in, if it's there."""
    from daedalus.terminal import loop

    rel = f"logs/{loop.load_state(row.run_id)['goal_slug']}-{i['nn']:02d}.md"
    return f"[[{rel.removesuffix('.md')}]]" if (session.active_vault / rel).is_file() else ""


def _joined(i: dict[str, Any]) -> list[dict[str, Any]]:
    """A try that passed its own checks can still be sent back, when its work didn't fit with the others'."""
    return [{"name": "joined", "held": False, "detail": i["join_failed"]}] if i.get("join_failed") else \
        [{"name": "decisions", "held": False, "detail": i["not_followed"]}] if i.get("not_followed") else []


def _task(session: Session, t: plans.TaskView, row: planruns.PlanTask | None, run: PlanRun | None,
          names: dict[str, str]) -> dict[str, Any]:
    from daedalus.terminal import ledger

    cost = ledger.spent(run_id=row.run_id) if row is not None and row.run_id else 0.0
    tries = _tries(row) if row is not None else []
    status, reason = (row.status, row.stop_reason) if row is not None else (None, None)
    state, tone = describe.task_state(status, reason)
    shown = [{"n": i["n"], "text": describe.try_sentence(i), "guards": describe.guard_checklist([*(i.get("guards") or []), *_joined(i)]),
              # ★ a link only opens that agent's window there
              "window": {"agent": t.agent, "part": f"{run.id}:{t.id}:{i['n']}", "text": describe.open_window(names[t.agent])}
              if t.agent in names else None, "log": _log_of(session, row, i)} for i in tries]
    return {"id": t.id, "title": f"{t.id}: {describe.one_line(t.summary, 200)}", "state": state, "tone": tone,
            "facts": describe.task_line(names.get(t.agent, t.agent.capitalize()), row.iterations if row else 0, t.max_iterations,
                                        cost, t.budget_usd, t.after),
            "note": describe.one_line(row.text, 600) if row is not None and row.text and row.stop_reason != "question" else "", "tries": shown,
            "plan": [describe.task_sentence({"summary": t.summary, "goal": t.goal, "done_when": t.done_when}),
                     *describe.task_facts({"files": t.files, "red_test": t.red_test, "may_pass": t.may_pass, "red_test_note": t.red_test_note,
                                           "max_iterations": t.max_iterations, "budget_usd": t.budget_usd, "protected": t.protected})]}


def _decisions(session: Session, pv: plans.PlanView, run: PlanRun | None, names: dict[str, str],
               fm: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The plan's own decisions, what Mohamed answered while it ran, and the earlier decisions it has to follow, each with the
    note it's in and (commit 22a) what the orchestrator made of it once the work was finished. ★ The last are here before it runs."""
    from daedalus.terminal import followed

    out = _own_decisions(session, pv, run, names)
    said = followed.of_plan(session, run) if run is not None else {"rows": [], "left": [], "later": []}
    judged = {r["ref"]: r for r in said["rows"] if r["ref"]}
    shown = {followed._stem(ln.target) for d in out for ln in links.scan(str(d["ref"] or ""))}
    out += [{"text": describe.earlier_decision(a.text), "ref": f"[[{a.ref}]]"} for a in followed.applying(session, pv, run, None, fm)
            if a.ref and followed._stem(a.ref) not in shown]
    for d in out:
        r = next((judged[k] for ln in links.scan(str(d["ref"] or "")) if (k := f"decisions/{followed._stem(ln.target)}") in judged), None)
        waits = any(f"decisions/{followed._stem(ln.target)}" in said["later"] for ln in links.scan(str(d["ref"] or "")))
        d["verdict"] = describe.verdict_short(r) if r else describe.VERDICT_LATER if waits else ""
    return out


def _own_decisions(session: Session, pv: plans.PlanView, run: PlanRun | None, names: dict[str, str]) -> list[dict[str, Any]]:
    out = [{"text": describe.decision_sentence({"choice": d.choice, "basis": d.basis, "consequences": d.consequences}),
            "ref": (d.note if d.is_new else d.basis) or None} for d in pv.decisions]
    if run is None:
        return out
    seen: dict[str, dict[str, Any]] = {}
    for m in messages.of_plan(session.active, run.id, 1_000):
        if m.status == messages.ANSWERED and m.answered_by == messages.MOHAMED:
            row = seen.setdefault(m.item or m.id, {"who": [], "ask": m.text, "answer": m.answer, "ref": m.basis})
            row["who"] = list(dict.fromkeys([*row["who"], names.get(m.asker, m.asker)]))
    return out + [{"text": describe.your_answer(r["who"], r["ask"], str(r["answer"])), "ref": r["ref"]}
                  for r in seen.values()]


def _saved(run: PlanRun | None) -> list[dict[str, str]]:
    return [] if run is None else [
        {"question": "\n".join(m.text for m in messages.in_item(i.id)), "answer": i.suggestion or describe.CLAUDE_NOT_YET,
         "suggested": bool(i.suggestion)} for i in items.saved_in_plan(run.id)]


def _versions(session: Session, slug: str, here: int, waits: set[str]) -> list[dict[str, Any]]:
    """The other versions, newest first, and what each changed from the one before it."""
    chain = plans.versions(session, slug)
    if len(chain) < 2:
        return []
    out = []
    for v in reversed(chain):
        status, why = status_of(session, v, run := _run_of(session, v), waits, run is None and _old_format(session, v))
        out.append({"ref": ref_of(slug, v.version), "here": v.version == here, "changes": panels.version_changes(session, slug, v.version),
                    "diff": panels.version_diff(session, slug, v.version) or [],
                    "text": describe.version_line(v.version, v.version == here, status, why)})
    return out


def _run_action(session: Session, ref: str, run: PlanRun | None, waits: set[str], cost: Any, stuck: bool) -> dict[str, Any]:
    """Run or Resume, and why not when it can't be. ★ The same rules the server checks again (``planrun.refusal``)."""
    from daedalus.terminal import planrun

    resume = run is not None
    why = planrun.refusal(session, ref, resume=resume)
    if any(r.status == "running" for r in planruns.runs(session.active)):
        why = describe.RUN_ONE_AT_A_TIME
    elif why is None and resume and run.id in waits:
        stopped = {t.task_id for t in planruns.tasks(run.id) if t.status == "stopped"}
        asking = {m.task for m in messages.of_plan(session.active, run.id, 1_000) if m.status == messages.WAITING}
        why = describe.ANSWER_FIRST if stopped and stopped <= asking else None
    if why is None and stuck:
        why = describe.setup("first")
    return {"name": "resume" if resume else "run", "label": describe.PLAN_ACTIONS["resume" if resume else "run"], "args": {"plan": ref},
            "blocked": describe.sentence(describe.on_page(why)) if why else "", "note": cost(ref) if cost is not None and not why else ""}


def planning_actions(p: planning.Planning) -> list[dict[str, Any]]:
    """What he can do about a request: stop it, or start it (again) and leave it."""
    names = {planning.PLANNING: ("stop",), planning.PAUSED: ("again", "drop")}.get(p.status, ("start", "drop"))
    return [{"label": describe.PLANNING_BUTTONS[n], "name": "planning_again" if n == "start" else f"planning_{n}", "args": {"id": p.id}} for n in names]


def changeable(session: Session, v: Version, run: PlanRun | None, status: str) -> bool:
    return plans.versions(session, v.slug)[-1].version == v.version and v.status in ("pending", "applied", "accepted", "rejected", "failed") \
        and status not in ("progress", "merged", "out") and not (run is not None and run.status == "running")


def _actions(session: Session, v: Version, ref: str, run: PlanRun | None, status: str, waits: set[str], pv: plans.PlanView,
             live_run: str | None, cost: Any) -> dict[str, Any]:
    """What Mohamed can do about this plan now. ★ Each is checked again by the server when he clicks."""
    from daedalus.terminal import checkup, closing, uptodate

    out: dict[str, Any] = {"words": describe.PLAN_ACTIONS, "note": ""}
    if status == "changing":
        out["planning"] = planning_actions(planning.waiting(session.active, ref)[0])
    if status == "pending" and v.status == "pending":
        out["approve"] = out["drop"] = {"id": v.id}
    if changeable(session, v, run, status):  # ★ his words, and Claude's next version waits for him like this one
        out["change"] = {"plan": ref}
    if run is not None and run.status == "running":
        out["stop"] = run.id == live_run
        out["note"] = "" if out["stop"] else describe.RUN_ELSEWHERE
        return out
    if v.status == "applied" and (run is None or (run.status == "stopped" and run.stop_reason in queue.RESUMABLE and not run.closed)):
        out["run"] = _run_action(session, ref, run, waits, cost, bool(setup_of(session, v)[1]))
    elif status == "conflict":
        can, said = uptodate.offer(session, run)
        out["note"] = "" if can else f"{said} {describe.REVISE_HINT}".strip()
        if can:
            out["update"] = {"plan": ref, "label": describe.UPDATE, "note": said}
    elif status == "revise":
        out["note"] = describe.REVISE_HINT
    if status in ("ready", "unchecked"):
        out["merge"] = {"slug": run.wt_slug, "label": describe.merge_button(plainplan.title(pv)), "note": describe.MERGE_AGAIN if closing.main_moved(session, run) else ""}
    if "approve" in out or "run" in out:  # ★ the same list for both, the project's own
        found, stuck = setup_of(session, v)
        out["setup"] = {**checkup.view(found), "stuck": bool(stuck)}
    if run is not None and (mine := closing.copies(session, run)):
        lost = [describe.copy_line(c) for c in mine if c.unsaved]
        out["discard"] = {"plan": ref, "type": ref if lost else "", "note": describe.discard_note(lost, ref)}
    return out


def detail(session: Session, plan_ref: str, prompts: Any = (), live_run: str | None = None, cost: Any = None) -> dict[str, Any]:
    from daedalus.terminal import planrun

    planrun.reconcile_merged(session)
    slug, v = find(session, plan_ref)
    pv, run, waits = _view(session, v), _run_of(session, v), _waits(session, prompts)
    names = {r.slug: r.name for r in roles.load(session)}
    status, why = status_of(session, v, run, waits, run is None and _old_format(session, v))
    label, tone = describe.PLAN_STATUSES.get(status, (describe.PLAN_REPLACED, "dim"))
    old = panels.plan_detail(session, v.id or v.rel_path)
    files, fm = changed_files(session, run), plans._fm_of(_text(session, v))
    wrote = [w for w in (freenotes.in_plan(run.id) if run is not None else []) if not w.undone_at]
    latest = plans.versions(session, slug)[-1].version
    wrote_it = planning.of_plan(session.active, ref_of(slug, v.version))
    return {
        "project": session.active, "ref": ref_of(slug, v.version), "id": v.id, "title": plainplan.title(pv), "summary": pv.summary,
        "status": status, "label": label, "tone": tone, "why": why, "words": describe.PLAN_WORDS,
        "problem": describe.one_line(run.stop_text, 1_200) if status == "revise" and run is not None and run.stop_text else "",
        "output": run.final_output or "" if status == "revise" and run is not None else "",
        "plain": plainplan.view(session, pv, _tasks(pv, run), run, status, why, names, _follows(session, pv, run, fm), _asking(session, run, prompts),
                                choose=v.status == "pending"),
        "unsettled": {**describe.UNSETTLED, "lines": wrote_it.not_settled} if wrote_it is not None and wrote_it.not_settled else None,
        "by": describe.planned_by(wrote_it.model, wrote_it.rounds) if wrote_it is not None else "",
        "asked_for": {"heading": describe.YOUR_WORDS, "words": list(pv.asked)} if pv.asked else None,
        "plain_words": describe.PLAIN_WORDS, "actions": _actions(session, v, ref_of(slug, v.version), run, status, waits, pv, live_run, cost),
        "newer": {"ref": ref_of(slug, latest), "text": describe.newer_version(latest)} if latest > v.version else None,
        "stands": _stands(session, pv, run, status),
        "checked": {"heading": describe.CHECKED_HEADING, "lines": waiting.finished_facts(session, run)} if run is not None and run.status == "done" and not run.closed else None,
        "tasks": [_task(session, t, row, run, names) for t, row in _tasks(pv, run)],
        "decisions": _decisions(session, pv, run, names, fm),
        "without_you": waiting.without_you(session, run.id) if run is not None else [],
        "saved": _saved(run),
        "notes": [{"text": f"{names.get(w.role, w.role)}: {describe.written(w)}", "ref": f"{w.project}:{w.rel_path}"} for w in wrote],
        "files": files, "files_note": "" if files else describe.no_changes(run is not None, change_range(session, run) is not None),
        "spec": pv.spec, "source": _text(session, v), "reads": old["reads_text"], "versions": _versions(session, slug, v.version, waits),
    }


def whole(session: Session, plan_ref: str) -> dict[str, Any]:
    """The plan as it was written, for the drawer."""
    slug, v = find(session, plan_ref)
    return {"ref": ref_of(slug, v.version), "body": _view(session, v).body,
            "path": str(session.active_vault / v.rel_path) if (session.active_vault / v.rel_path).is_file() else None}
