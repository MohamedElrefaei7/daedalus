"""What a saved decision is called (commit 24a): the question Mohamed answered, whole, with his answer as the first line.

★ Only the words at the top of a note are written here. Its file keeps its name, so every link to it still works, and its
``## Decision`` section, which is what agents follow, is never touched.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from . import notes
from .policy import Op, authorize
from .session import Session

WHOLE = 160  # a question with what came before it is a title up to here; a longer text is only the sentence that asks
_WHERE = r"^\W*(?:in )?(?:the )?plan\s+\S+(?:\s+v\d+)?\W*(?:(?:in )?task\s+t\d+)?"
_ASIDE = re.compile(rf"({_WHERE})\W*(?:open\s+question\s*)?\([^()]*\)", re.I)
WHERE_FROM = re.compile(r"^\W*(?:(?:in )?(?:the )?plan\s+\S+(?:\s+v\d+)?\W*)?(?:(?:in )?task\s+t\d+\W*)?(?:open\s+question\W*)?", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[\"“'`(]?[A-Z0-9])")
_ASKED = re.compile(r"\bAsked: (.+?) Category: `", re.S)  # a choice in a plan (plans.decision_text)
_ASKED_IN = re.compile(r"\n\s*\nAsked in \[\[[^\]]+\]\]\.\s*\Z")  # an agent's question (accept.decision_note)
_PLAN = re.compile(r"New in \[\[(?:plans/)?([^\]|#]+-v\d+)\]\]")


def question_of(text: str) -> str:
    """★ The question, whole: without where it was asked, on one line, and never cut."""
    said = " ".join(text.split())
    bare = _ASIDE.sub(r"\1", said)
    bare = bare[WHERE_FROM.match(bare).end():] or said  # type: ignore[union-attr]
    if "?" in bare:
        sentences = _SENTENCE.split(bare)
        upto = next(i for i, s in enumerate(sentences) if "?" in s)
        whole = " ".join(sentences[:upto + 1])
        bare = whole if len(whole) <= WHOLE else sentences[upto]
    elif len(bare) > WHOLE:
        bare = _SENTENCE.split(bare)[0]
    if not re.search(r"\w", bare):
        return "A question an agent asked"
    return bare[:1].upper() + bare[1:]


def answer_line(answer: str) -> str:
    """His answer as a note's first line. One of several lines is there by its first; the whole of it is under Decision."""
    first = next((ln for ln in answer.splitlines() if ln.strip()), "")
    return re.sub(r"^(#{1,6}\s)", r"\\\1", " ".join(first.split()))


@dataclass(frozen=True)
class Better:
    rel_path: str
    was: str
    now: str
    text: str  # the note with it
    sha: str  # of the note as it is


def _section(body: str, name: str) -> str:
    m = re.search(rf"^## {name}[ \t]*\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    return m.group(1).strip() if m else ""


def _on_record(session: Session, body: str) -> tuple[str, str] | None:
    """``(the question, his answer)`` for a decision whose note has the question, or None."""
    context, decided = _section(body, "Context"), _section(body, "Decision")
    if not decided:
        return None
    if m := _ASKED.search(context):
        asked = " ".join(m.group(1).split())
        return asked, _picked(session, context, asked, decided) or answer_line(decided)
    if m := _ASKED_IN.search("\n\n" + context):
        first = re.split(r"\n\s*\n", ("\n\n" + context)[:m.start()].strip())[0]
        if first and not first.startswith("Category: `"):
            return question_of(first), answer_line(decided)
    return None


def _picked(session: Session, context: str, question: str, decided: str) -> str:
    """The option he picked, in the words he saw, from the plan it was a choice in."""
    from . import plans

    if (m := _PLAN.search(context)) is None:
        return ""
    rel = f"plans/{m.group(1)}.md"
    try:
        path = authorize(session.active_vault / rel, Op.READ, session).path
        choices = plans.view(path.read_text("utf-8"), rel).choices
    except (OSError, ValueError):
        return ""
    for c in choices:
        names = [str(o.get("name") or "") for o in c.get("options") or () if isinstance(o, dict)] if isinstance(c, dict) else []
        if names and " ".join(str(c.get("question") or "").split()) == question:
            return next((n for n in names if n.rstrip(".") == decided.rstrip(".")), names[0])  # ★ the first is what the plan built
    return ""


def better(session: Session) -> list[Better]:
    """Every decision of the project that isn't called by the question he answered yet, and has it on record. Writes nothing."""
    out = []
    for p in sorted((session.active_vault / "decisions").glob("*.md")):
        rel = f"decisions/{p.name}"
        data = authorize(session.active_vault / rel, Op.READ, session).path.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        raw, body = notes.split_frontmatter(text)
        fm = notes.load_frontmatter(raw)[0] if raw is not None else None
        if not isinstance(fm, dict) or fm.get("type") != "decision" or fm.get("status") != "accepted":
            continue
        h1 = re.search(r"^# (.*)$", body, re.M)
        found = _on_record(session, body)
        if h1 is None or found is None or h1.group(1).strip() == found[0]:
            continue
        after = body[h1.end():]
        own = after[:m.start()] if (m := re.search(r"^## ", after, re.M)) else after  # his own words there stay, and stay first
        if own.strip() == found[1]:
            continue  # it's called by its question already
        new = f"{body[:h1.start()]}# {found[0]}" + ("" if own.strip() else f"\n\n{found[1]}") + after
        out.append(Better(rel, h1.group(1).strip(), found[0], text[:len(text) - len(body)] + new, hashlib.sha256(data).hexdigest()))
    return out


def save(session: Session, found: list[Better]) -> str:
    """★ Mohamed's: the titles he was shown, in one commit. No file is renamed. Returns the commit."""
    from .apply import Change, apply_changes, repo_for

    changes = [Change(authorize(session.active_vault / b.rel_path, Op.USER_ACTION, session).path, b.text, b.sha) for b in found]
    return apply_changes(repo_for(session.registry, session.active), changes, summary=f"clearer titles for {plain_count(len(found))}")


def plain_count(n: int) -> str:
    return "1 decision" if n == 1 else f"{n} decisions"


__all__ = ["Better", "answer_line", "better", "question_of", "save"]
