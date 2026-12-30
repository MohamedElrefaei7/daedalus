"""Where each line of "What it adds" comes from (commit 26c): his idea, his request, or a decision of his, as a short exact quote.

★ Something a person would notice that has no source is a choice for him, never a part of the plan that's just there. Claude is told first; the second
time, the server makes the choice itself (``ask_him``), and the plan can't be approved until he has made it.

★ The quote check proves that the words exist. It can't prove that they support the line. The orchestrator is asked to object when they don't, and he
can read each quote under "More detail"."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import freenotes, gate, idea, plain, tools
from .schema import PRODUCT
from .session import Session

UNSEEN = "unseen"
HOW = ("a list of where it comes from: 'idea: <his exact words from his idea>', 'asked: <his exact words from what he asked for>', '[[an accepted decision or shared "
       "practice]]: <its exact words>', 'choice: <n>' for decision n of this plan when it's new, so he picks it, or 'unseen' when nobody who uses the project would notice it")
_NOTE = re.compile(r"(?P<note>\[\[[^\]]+\]\])\s*:?\s*(?P<quote>.*)", re.S)
_WORD = re.compile(r"[a-z0-9]{3,}")
_SMALL = frozenset("the and for with that this from into when they them their there then than each every are can has have its it's his her you your one two new "
                   "page project show shows add adds".split())


@dataclass(frozen=True)
class Source:
    kind: str  # idea, asked, decision, spec, choice, unseen
    quote: str
    ref: str = ""  # the note; or the number of the plan's decision


def read(value: Any) -> Source | None:
    """One entry, as it's written. None: it's none of these."""
    text = str(value or "").strip()
    if text.casefold() == UNSEEN:
        return Source(UNSEEN, "")
    if m := _NOTE.fullmatch(text):
        return Source("decision", idea.bare(m["quote"]), m["note"])
    kind, colon, rest = text.partition(":")
    kind = kind.strip().casefold()
    if colon and kind in ("idea", "asked", "spec"):
        return Source(kind, idea.bare(rest))
    if colon and kind == "choice" and rest.strip().isdigit():
        return Source("choice", "", rest.strip())
    return None


def listed(t: dict[str, Any]) -> list[Any]:
    value = t.get("source")
    return value if isinstance(value, list) else []


def _note_text(session: Session, ref: str) -> str:
    match = tools.resolve_ref(session, ref)
    return (session.vault_root(match.vault) / match.rel_path).read_text("utf-8", errors="replace")


def wrong(session: Session, s: Source | None, fm: dict[str, Any], asked: list[str], beside_choice: bool = False) -> str:
    """★ Why an entry can't be where something comes from, or "". ``beside_choice``: what his idea leaves open there is put to him in this plan, so
    the rest of that line may be used."""
    if s is None:
        return f"has to be {HOW}"
    if s.kind == UNSEEN:
        return ""
    if s.kind == "choice":
        decisions = fm.get("decisions") if isinstance(fm.get("decisions"), list) else []
        n = int(s.ref)
        ok = 1 <= n <= len(decisions) and isinstance(decisions[n - 1], dict) and decisions[n - 1].get("basis") == "new"
        return "" if ok else f"choice {n}: it has to be the number of a decision of this plan whose basis is \"new\""
    if len(s.quote) > idea.MOST_QUOTE:
        return f"quote only the words that say it: {idea.MOST_QUOTE} characters at most"
    if s.kind == "idea":
        why = idea.wrong(session, s.quote)
        return "" if why.startswith("that's still open") and beside_choice else why
    if s.kind == "asked":
        return "" if any(idea.is_in(s.quote, w) for w in asked) else "those aren't his words: copy them exactly from what he asked for, two words or more"
    ref = s.ref
    if s.kind == "spec":
        ref = str(fm.get("spec") or "")
        if not ref:
            return "the plan has no spec"
    else:
        verdict = gate.check_basis(session, "interface", "what a plan adds", ref)
        if not isinstance(verdict, gate.OK):
            return f"{ref} isn't a decision or practice he accepted"
    try:
        match = tools.resolve_ref(session, ref)
        if s.kind == "spec" and freenotes.mark(match.vault, match.rel_path):
            return f"{ref} was written by an agent and he hasn't checked it, so nothing can come from it"
        there = _note_text(session, ref)
    except (tools.RefError, tools.AmbiguousRefError, OSError, KeyError):
        return f"{ref} can't be read"
    return "" if idea.is_in(s.quote, there) else f"those words aren't in {ref}: copy them exactly, two words or more"


def problems(session: Session, fm: dict[str, Any], asked: list[str]) -> dict[str, list[str]]:
    """★ {task: what's wrong with where it comes from}, for every task that builds something. A task that only writes tests adds nothing for him."""
    out: dict[str, list[str]] = {}
    for t in fm.get("tasks") or [] if isinstance(fm.get("tasks"), list) else []:
        if not isinstance(t, dict) or t.get("goal") == "red":
            continue
        given = [read(x) for x in listed(t)]
        ask = any(s is not None and s.kind == "choice" and not wrong(session, s, fm, asked) for s in given)
        found = [w for s in given if (w := wrong(session, s, fm, asked, ask))]
        if found or not given:
            out[str(t.get("id"))] = found or [f"nothing says where it comes from: {HOW}"]
    return out


def ask_him(session: Session, fm: dict[str, Any], asked: list[str]) -> dict[str, Any]:
    """★ The plan with each line that has no source as a choice of his: keep it, or leave it out. Nothing is guessed about where it comes from."""
    bad = problems(session, fm, asked)
    if not bad:
        return fm
    decisions, choices, tasks = list(fm.get("decisions") or []), [c for c in fm.get("choices") or []] if isinstance(fm.get("choices"), list) else [], []
    for t in fm["tasks"]:
        if not isinstance(t, dict) or str(t.get("id")) not in bad:
            tasks.append(t)
            continue
        what = plain.said(t.get("adds"), "adds", instead=t.get("summary"), otherwise="A part of the plan")[0].rstrip(".")
        decisions.append({"category": PRODUCT, "choice": f"Keep it: {what}", "basis": "new"})
        asks = f"You didn't ask for this: {what}. Keep it?"
        choices.append({"decision": len(decisions), "question": asks if plain.ok(asks, "question") else "Keep a part you didn't ask for?", "options": [
            {"name": "Keep it", "good": what, "but": "It wasn't your idea.", "changes_tasks": False},
            {"name": "Leave it out", "good": "You get only what you asked for.", "but": "The plan has to change first.", "changes_tasks": True}]})
        good = [x for x in listed(t) if (s := read(x)) is not None and s.kind != UNSEEN and not wrong(session, s, fm, asked)]
        tasks.append({**t, "source": [*good, f"choice: {len(decisions)}"]})
    return {**fm, "decisions": decisions, "choices": choices, "tasks": tasks}


# Ideas he didn't ask for ---------------------------------------------------------------------------------------------

def _words(text: Any) -> set[str]:
    return {w.rstrip("s") for w in _WORD.findall(str(text or "").casefold())} - _SMALL


def slipped_in(fm: dict[str, Any], body: str = "") -> list[str]:
    """★ An idea he didn't ask for is never a part of the work: not in a task, nor in what its agent reads beside it."""
    out = []
    tasks = [t for t in fm.get("tasks") or [] if isinstance(t, dict)] if isinstance(fm.get("tasks"), list) else []
    for n, x in enumerate(fm.get("ideas") or [] if isinstance(fm.get("ideas"), list) else [], 1):
        mine = _words(x)
        if not mine:
            continue
        for t in tasks:
            said = " ".join(str(t.get(k) or "") for k in ("summary", "adds", "red_test_note"))
            if idea.flat(x).casefold().rstrip(".") in idea.flat(said).casefold() or len(mine) > 1 and len(mine & _words(said)) >= 0.75 * len(mine):
                out.append(f"ideas[{n}]: {t.get('id')} builds it already. It's something he didn't ask for, so take it out of the task, or make it a choice of his and not an idea")
        if idea.flat(x).casefold().rstrip(".") in idea.flat(body).casefold():
            out.append(f"ideas[{n}]: the body says it too, and agents read the body. Leave it out there")
    return out


# For the agent that does the work -------------------------------------------------------------------------------------

def for_agent(fm: dict[str, Any], t: dict[str, Any]) -> list[str]:
    """The parts of his words its task needs, quoted."""
    said = {"idea": "from his idea", "asked": "from what he asked for", "spec": "from the plan's spec"}
    return [f"- {said.get(s.kind, f'from {s.ref}')}: “{s.quote}”" for x in listed(t) if (s := read(x)) is not None and s.quote]


__all__ = ["HOW", "Source", "UNSEEN", "ask_him", "for_agent", "listed", "problems", "read", "slipped_in", "wrong"]
