"""Two or three options side by side (commit 25c): the same for a decision and for a choice in a plan.

★ How much extra work an option is comes from the plan and what's left of its money (``extra``), never from who wrote the option. The one that's
suggested has a basis that was checked, or none is suggested."""

from __future__ import annotations

import re
from typing import Any

from daedalus.core import messages, plain, planruns, plans, rework
from daedalus.core.planruns import PlanRun
from daedalus.core.session import Session

from . import describe

SHOWN = 3


def option(name: str, good: str, but: str, extra: str | None, why: str = "", ref: str = "", rests: str = "", **more: Any) -> dict[str, Any]:
    """``rests``: what a suggestion was checked against. ★ It's always there to look at: the note opens (``ref``), and anything else is named."""
    return {"name": name, "good": good or describe.GET_UNKNOWN, "but": but or describe.GIVE_UP_UNKNOWN, "extra": describe.EXTRA_WORK[extra], "why": why, "ref": ref,
            "basis": describe.rests_on(rests) if why and not ref else "", **more}


def _apart(a: dict[str, Any], b: dict[str, Any]) -> float:
    one, two = ({w for w in re.findall(r"[a-z0-9]{3,}", f"{o['name']} {o['good']} {o['but']}".casefold())} for o in (a, b))
    return 1 - len(one & two) / max(1, len(one | two)) + (0.5 if a["extra"] != b["extra"] else 0)


def shown(options: list[dict[str, Any]], left: int = 0) -> dict[str, Any]:
    """★ At most three, the suggested one first: with more, the three that differ most, and it's said that there are others. ``left``: how many
    couldn't be shown at all."""
    first = next((o for o in options if o["why"]), None)
    keep = [first or options[0]] if options else []
    rest = [o for o in options if o not in keep]
    while rest and len(keep) < SHOWN:
        best = max(rest, key=lambda o: min(_apart(o, k) for k in keep)) if len(options) > SHOWN else rest[0]
        keep.append(best)
        rest.remove(best)
    if first is None:
        keep.sort(key=options.index)
    return {"options": keep, "others": describe.other_options(len(rest) + left) if rest or left else "", "none": describe.NO_FAVOURITE if first is None and len(keep) > 1 else ""}


def left_of(session: Session, run: PlanRun) -> float:
    """What's left of the money he approved for a plan."""
    from .orchestrator import plan_view

    budget = sum(float(t.budget_usd) for t in plan_view(session, run).tasks if isinstance(t.budget_usd, (int, float)) and not isinstance(t.budget_usd, bool))
    return budget - sum(rework.spent_on(t) for t in planruns.tasks(run.id))


def extra(session: Session, m: messages.Message | None, work: Any) -> tuple[str | None, bool, str]:
    """★ (how much extra work an option is, whether only the way of working changes, why that can't be told). ``work``: what would have to be
    done for it beyond the tasks there are, as its writer listed it."""
    from .orchestrator import plan_view

    if not isinstance(work, list) or not all(isinstance(w, dict) and isinstance(w.get("files"), list) and set(w) <= {"files", "budget_usd"} for w in work):
        return None, False, "say what would have to be done for it beyond the tasks there are: [] for nothing, else a list of {files, budget_usd}"
    if not work:
        return plain.NONE, False, ""
    run = planruns.get(m.plan_run) if m is not None and m.plan_run else None
    if run is None or run.status not in ("running", "stopped", "pending"):
        return plain.BIG, False, ""
    try:
        task = next(t for t in plan_view(session, run).tasks if t.id == m.task)
    except (OSError, ValueError, StopIteration):
        return plain.BIG, False, ""
    may = plans._norm_files(list(task.files))  # the only files the agent that asked can change
    money = sum(float(b) if isinstance(b := w.get("budget_usd"), (int, float)) and not isinstance(b, bool) and b > 0 else float("inf") for w in work)
    fits = all(plans._norm_files(w["files"]) <= may for w in work) and money <= left_of(session, run)
    return plain.SMALL if fits else plain.BIG, False, ""


def another_way(session: Session, run: PlanRun, work: Any) -> tuple[str | None, bool, str]:
    """The same for a plan that got stuck: another way of doing the part that's stuck, or a new plan."""
    if work == plain.END:  # nothing more is done for it: it's set aside when he takes it
        return plain.NONE, False, ""
    if work in (None, [], {}):
        return plain.BIG, False, ""
    if not isinstance(work, dict) or set(work) != {"task", "pieces"}:
        return None, False, "{task, pieces}, as in rework, \"end\" when nothing more would be done for the plan, or leave it out when Claude would have to change the plan"
    if not rework.only_way(session, run, work):
        return plain.BIG, False, ""
    return plain.NONE if len(work["pieces"]) == 1 else plain.SMALL, True, ""


__all__ = ["another_way", "extra", "left_of", "option", "shown"]
