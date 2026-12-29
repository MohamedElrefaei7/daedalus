"""How every plan stands right now, from the records (commit 24.0).

★ The orchestrator told Mohamed that a version "hadn't been removed" half a minute after he discarded it, and that "nothing has been built
yet" while another version was finished: it only had what was said before. So each of its calls ends with this, read just before the call;
a reply that was being written while a plan moved is written again; and a message that says how a plan stands has the records' own line
under it. ★ None of it can catch every wrong sentence: a reply can still misread what it was given.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable

from daedalus.core import items, planruns, plans, versions
from daedalus.core.session import Session

from . import describe

log = logging.getLogger("daedalus.app")
MOST_BESIDE = 4  # lines under one message
MOST_MOVES = 12


@dataclass(frozen=True)
class Plan:
    slug: str
    version: int
    title: str
    status: str  # planpage.status_of's
    line: str  # the whole of it, for the model and for him
    newest: str  # when it was made

    @property
    def ref(self) -> str:
        return f"{self.slug}-v{self.version}"


@dataclass(frozen=True)
class Now:
    """★ ``plans`` None: they couldn't be read, and then nothing may be said about them."""

    plans: tuple[Plan, ...] | None
    moves: tuple[str, ...] = ()  # what was added, taken out and put back lately, the oldest first (commit 25e)

    @property
    def stamp(self) -> tuple[tuple[str, str], ...] | None:
        """What makes a reply out of date: a plan came, went, or moved on. How many of a running plan's parts are done isn't in it."""
        return None if self.plans is None else tuple((p.ref, p.status) for p in self.plans)

    @property
    def text(self) -> str:
        """For the model, after the conversation. "" with no plans at all: then nothing said earlier can be out of date."""
        if self.plans is None:
            return f"{describe.STANDING_HEAD}\n\n{describe.STANDING_UNKNOWN}"
        return f"{describe.STANDING_HEAD}\n\n" + "\n".join(f"- {p.ref}: {p.line}" for p in self.plans) + \
            ("\n\n" + describe.STANDING_MOVES + "\n" + "\n".join(f"- {m}" for m in self.moves) if self.moves else "") if self.plans else ""

    def beside(self, message: str) -> str:
        """★ The records' lines for the plans ``message`` speaks of, or ""."""
        found = spoken_of(self.plans or (), message)
        return describe.standing_beside([p.line for p in found]) if found else ""

    def instead(self, message: str) -> str:
        """What he's shown when a reply was out of date twice: no sentence of the model's."""
        if self.plans is None:
            return describe.STANDING_UNKNOWN_HIM
        found = spoken_of(self.plans, message) or tuple(p for p in self.plans if p.status not in _SETTLED) or self.plans[-1:]
        return describe.standing_instead([p.line for p in found[-MOST_BESIDE:]])


_SETTLED = (*describe.PLAN_FINISHED, "replaced")
_VERSIONS = re.compile(r"\bversions?\s+(\d+(?:(?:\s*,\s*|\s+and\s+|\s*&\s*|\s*,\s*and\s+)\d+)*)|\bv(\d+)\b", re.I)
_SPEAKS = re.compile(r"\b(?:plans?|versions?|built|building|merged?|merging|finished|unfinished|running|discard(?:ed)?|removed?|thrown away|approved?|"
                     r"approval|stopped|failed|branch(?:es)?)\b", re.I)


def read(session: Session) -> Now:
    """Every version of every plan, oldest plan first. ★ Only from the records, and never raising: what can't be read is said to be unknown."""
    from . import planpage

    try:
        waits, out = {i.plan_run for i in items.waiting(session.active) if i.plan_run and i.kind in (items.DECISION, items.CHECKIN)}, []
        for slug, chain in plans.every_version(session).items():
            for v in chain:
                out.append(_one(session, planpage, slug, v, waits))
    except Exception:  # noqa: BLE001 - ★ whatever went wrong, nothing is claimed about the plans
        log.warning("the plans couldn't be read for the orchestrator", exc_info=True)
        return Now(None)
    return Now(tuple(sorted(out, key=lambda p: (p.newest, p.ref))), _moves(session))


def _moves(session: Session) -> tuple[str, ...]:
    """★ That a plan's work is in the project says nothing of its having been taken out in between: he asks about that too."""
    done = [a for a in versions.actions(session.active) if a.status in ("done", "undone") and a.titles and a.kind in describe.DID]
    return tuple(describe.moved(a) for a in done[-MOST_MOVES:])


def _one(session: Session, planpage: object, slug: str, v: plans.Version, waits: set[str]) -> Plan:
    from . import plainplan

    run = planpage._run_of(session, v)
    status, why = planpage.status_of(session, v, run, waits, run is None and planpage._old_format(session, v))
    pv = planpage._view(session, v)
    title, parts = plainplan.title(pv), None
    if run is not None and status not in _SETTLED:
        rows = planruns.tasks(run.id)
        parts = (sum(t.finished for t in rows), len(rows))
    return Plan(slug, v.version, title, status, describe.standing_line(title, v.version, status, why, parts), v.id or "")


def reader(session: Callable[[], Session]) -> Callable[[], Now]:
    return lambda: read(session())


def spoken_of(all_plans: tuple[Plan, ...], message: str) -> tuple[Plan, ...]:
    """The plans a message speaks of: by reference, by title, by version number, or, when it only says "the plan" or what became of one,
    those that aren't settled."""
    low = message.casefold()
    numbers = {int(n) for m in _VERSIONS.finditer(message) for n in re.findall(r"\d+", m.group(0))}
    by_ref = {p.ref for p in all_plans if re.search(rf"(?<![\w-]){re.escape(p.ref.casefold())}(?![\w-])", low)}
    slugs = {p.slug for p in all_plans if len(p.title) > 3 and p.title.casefold() in low}
    found = set(by_ref)
    if numbers and all_plans:
        about = slugs or {r.rpartition("-v")[0] for r in by_ref} or {all_plans[-1].slug}
        found |= {p.ref for p in all_plans if p.slug in about and p.version in numbers}
    elif slugs:
        found |= {max((p for p in all_plans if p.slug == s), key=lambda p: p.version).ref for s in slugs if not any(r.rpartition("-v")[0] == s for r in by_ref)}
    if not found and _SPEAKS.search(message):
        found = {p.ref for p in all_plans if p.status not in _SETTLED}
    return tuple(p for p in all_plans if p.ref in found)[-MOST_BESIDE:]


__all__ = ["Now", "Plan", "read", "reader", "spoken_of"]
