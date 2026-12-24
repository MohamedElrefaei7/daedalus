"""What the orchestrator's window shows above the chat (commit 19b): the list that waits for Mohamed, the answers given
without him, and the orchestrator's summary of the plan. Read-only.

★ Each item's facts are written here, from the records, every time it's shown. The orchestrator's ``summary`` is a separate
field beside them, labelled as its words, and nothing it writes reaches the facts.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from daedalus.core import items, messages, planruns, roles
from daedalus.core.items import Item
from daedalus.core.messages import Message
from daedalus.core.session import Session

from . import describe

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
    return list(out)


def _decision(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    asked = messages.in_item(i.id)
    facts = [describe.question_fact(names.get(m.asker, m.asker), m.task, m.text) for m in asked]  # ★ every one, whole
    facts += [f"About {', '.join(m.about)}" for m in asked if m.about]
    facts += list(dict.fromkeys(m.passed_why for m in asked if m.passed_why))
    if held := held_up(session, asked):
        facts.append(describe.held_up(held))
    who = list(dict.fromkeys(names.get(m.asker, m.asker) for m in asked))
    return {"heading": describe.decision_heading(who), "facts": facts, "options": list(i.options), "field": True,
            "buttons": []}


VIEWS = {items.DECISION: _decision}


def view(session: Session, i: Item, names: dict[str, str]) -> dict[str, Any]:
    late = _age(i.created_at) > SUMMARY_S
    return {"id": i.id, "kind": i.kind, "label": describe.KIND_LABELS[i.kind], "summary": i.summary or "",
            "summary_note": "" if i.summary else describe.SUMMARY_NONE if late else describe.SUMMARY_WRITING,
            **VIEWS[i.kind](session, i, names)}


def _names(session: Session) -> dict[str, str]:
    return {r.slug: r.name for r in roles.load(session)}


def listed(session: Session) -> list[dict[str, Any]]:
    names = _names(session)
    return [view(session, i, names) for i in items.waiting(session.active)]


def _basis_ref(session: Session, basis: str, kind: str | None) -> str | None:
    """The note a basis link opens in the drawer."""
    m = _LINK.search(basis or "")
    return None if m is None else f"{'shared' if kind == 'practice' else session.active}:{m.group(1)}.md"


def without_you(session: Session) -> list[dict[str, Any]]:
    """★ Every answer given without Mohamed: the question, the answer, and what it rests on."""
    names = _names(session)
    return [{"id": m.id, "label": describe.BASIS_LABELS[m.basis_kind],
             "question": describe.question_fact(names.get(m.asker, m.asker), m.task, m.text),
             "answer": f"{names.get(m.answered_by, m.answered_by)}: {m.answer}",
             "basis": describe.basis_line(m.basis, names.get(m.answered_by, m.answered_by)),
             "ref": _basis_ref(session, m.basis, m.basis_kind), "corrected": describe.corrected(m.corrected),
             "corrected_ref": _basis_ref(session, m.corrected, "decision") if m.corrected else None}
            for m in messages.without_mohamed(session.active)]


def brief(session: Session) -> str:
    run = planruns.latest(session.active)
    return items.brief(run.id) if run is not None else ""


def everything(session: Session) -> dict[str, Any]:
    return {"items": listed(session), "without_you": without_you(session), "brief": brief(session)}
