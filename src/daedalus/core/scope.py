"""Rule 5's edit scope (commit 16f): what a proposal may change in a note that already exists.

Before cards, nothing stood between a proposal and the vault but the queue, so agents could propose only
into inbox/, questions/ and CONTEXT.md. Now every proposal is a card only Mohamed's click completes, so a
proposal may also edit an existing note in decisions/, concepts/ and components/, within the limits here.
★ Precedent stays locked: an edit to a decision may fill in its context, consequences and links, never its
title, its ``## Decision`` section or its frontmatter. What a decision decided changes only through a new
decision that supersedes it, through the gate.

The policy (policy.py) says where a proposal may go: an edit-only folder needs the note to exist. This
module says what the edit may change. tools._propose checks it when the proposal is made, and apply.apply
checks it again against the file on disk when it's applied, so a queue row changed in between is refused.

    folder                          may change                            never
    decisions/                      body sections other than ## Decision; the H1; the ## Decision section;
                                    the link fields                       every other frontmatter key
    concepts/ components/ questions/ any body text; the link fields       every other frontmatter key
"""

from __future__ import annotations

import re
from typing import Any

from . import notes

# The folders whose existing notes a proposal may edit within scope (questions/ also takes new notes).
EDIT_FOLDERS = ("decisions", "concepts", "components", "questions")
# The frontmatter keys an edit may change: the links. Every other key (type, status, category, source,
# created, ...) is part of the note's record and stays as it is.
LINK_FIELDS = ("related", "shared_refs", "project_refs", "code")
# Sections no edit may touch, by folder. "A section" runs from its "## " heading to the next "## " heading.
LOCKED_SECTIONS = {"decisions": ("Decision",)}
# Folders whose H1 is locked: a decision's title is what plans and other notes cite.
LOCKED_TITLE = ("decisions",)

SUPERSEDE = "To change what was decided, propose a new decision that supersedes this one."

_FENCE = re.compile(r"^\s{0,3}(```|~~~)")
_MISSING = object()


def folder_of(rel: str) -> str | None:
    """The edit-scope folder ``rel`` is a note in, or None."""
    head, _, rest = rel.partition("/")
    return head if rest and head in EDIT_FOLDERS else None


def _headings(body: str) -> tuple[list[str], dict[str, list[str]]]:
    """(H1 lines, {section name: [section text, ...]}) for a note body. Headings inside code fences don't count."""
    h1: list[str] = []
    found: list[tuple[str, list[str]]] = []
    fenced = False
    for line in body.splitlines(keepends=True):
        text = line.rstrip("\r\n")
        if _FENCE.match(text):
            fenced = not fenced
        elif not fenced and text.startswith("## "):
            found.append((text[3:].strip(), [line]))
            continue
        elif not fenced and text.startswith("# "):
            h1.append(text)
        if found:
            found[-1][1].append(line)
    sections: dict[str, list[str]] = {}
    for name, lines in found:
        sections.setdefault(name, []).append(_trimmed("".join(lines)))
    return h1, sections


def _trimmed(section: str) -> str:
    """A section's text without the blank lines at its end: adding a section after it isn't changing it."""
    lines = section.splitlines(keepends=True)
    while lines and not lines[-1].strip():
        lines.pop()
    return "".join(lines).rstrip("\r\n")


def _frontmatter(text: str) -> dict[str, Any] | None:
    raw, _ = notes.split_frontmatter(text)
    if raw is None:
        return None
    fm, error = notes.load_frontmatter(raw)
    return None if error else fm


def changed_keys(base: str, content: str) -> list[str]:
    """Frontmatter keys outside LINK_FIELDS whose value differs, or that were added or removed."""
    old, new = _frontmatter(base), _frontmatter(content)
    if old is None or new is None:
        return [] if old is new else ["the frontmatter block"]
    return [k for k in sorted(set(old) | set(new), key=str)
            if k not in LINK_FIELDS and old.get(k, _MISSING) != new.get(k, _MISSING)]


def refusal(rel: str, base: str, content: str) -> str | None:
    """Why an edit from ``base`` to ``content`` of the note at ``rel`` is out of scope, or None if it's in.

    Notes outside EDIT_FOLDERS (inbox/, CONTEXT.md, ...) have no content scope: the policy decides them.
    """
    folder = folder_of(rel)
    if folder is None:
        return None
    out: list[str] = [f"its frontmatter key '{k}'" if k != "the frontmatter block" else k
                      for k in changed_keys(base, content)]
    _, old_body = notes.split_frontmatter(base)
    _, new_body = notes.split_frontmatter(content)
    old_h1, old_sections = _headings(old_body)
    new_h1, new_sections = _headings(new_body)
    if folder in LOCKED_TITLE and old_h1 != new_h1:
        out.insert(0, "its title (the H1)")
    locked = [name for name in LOCKED_SECTIONS.get(folder, ())
              if old_sections.get(name, []) != new_sections.get(name, [])]
    out[:0] = [f"its ## {name} section" for name in locked]
    if not out:
        return None
    links = ", ".join(LINK_FIELDS)
    if folder == "decisions":
        allowed = f"its body sections other than ## Decision, and its links ({links})"
    else:
        allowed = f"its body and its links ({links})"
    reason = f"an edit to a note in {folder}/ may change {allowed}; this one changes {_and(out)}."
    if locked or (folder == "decisions" and any(k in ("status", "category") for k in changed_keys(base, content))):
        reason += " " + SUPERSEDE
    return reason


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def section_changes(base: str, content: str) -> str:
    """What an in-scope edit does, in a few words, for the card's heading: "fill in Consequences",
    "rewrite Context and fill in Consequences", "change its links". Written from the diff, never by DeepSeek."""
    _, old_body = notes.split_frontmatter(base)
    _, new_body = notes.split_frontmatter(content)
    _, old = _headings(old_body)
    _, new = _headings(new_body)
    filled: list[str] = []
    rewritten: list[str] = []
    for name, texts in new.items():
        before = old.get(name)
        if before == texts:
            continue
        empty = before is None or all(not t.partition("\n")[2].strip() for t in before)
        (filled if empty else rewritten).append(name)
    dropped = [name for name in old if name not in new]
    parts = []
    if rewritten:
        parts.append("rewrite " + _and(rewritten))
    if filled:
        parts.append("fill in " + _and(filled))
    if dropped:
        parts.append("remove " + _and(dropped))
    old_fm, new_fm = _frontmatter(base) or {}, _frontmatter(content) or {}
    if any(old_fm.get(k) != new_fm.get(k) for k in LINK_FIELDS):
        parts.append("change its links")
    if not parts:
        parts.append("edit its text")
    return _and(parts)


def title(text: str) -> str:
    """A note's H1, without the '# '; "" if it has none."""
    _, body = notes.split_frontmatter(text)
    h1, _ = _headings(body)
    return h1[0][2:].strip() if h1 else ""
