"""Commit 16f: rule 5's edit scope. Every proposal is a card only Mohamed can click, so DeepSeek and Claude may
propose edits to notes that already exist; precedent stays locked. Checked when proposed and again at apply."""

from __future__ import annotations

import datetime as dt

import pytest
from conftest import draft_text, git, head, note_text, write_note, write_raw

from daedalus import toolset
from daedalus.core import queue, scope
from daedalus.core.apply import apply
from daedalus.core.policy import PolicyError
from daedalus.core.queue import DraftInvalid
from daedalus.core.tools import CREATED_BY_SERVER, propose_edit, propose_note

BODY = ("# CLI parses each operand as int\n\n## Context\n\nThe CLI takes two operands.\n\n"
        "## Decision\n\nParse each operand as int when it's a valid int, else float.\n\n## Consequences\n")
DECISION = "decisions/cli-parsing.md"
FILLED = BODY + "\n- Whole numbers print as ints.\n"


def decision(w) -> str:
    """An accepted decision with an empty Consequences section, committed. Returns its text."""
    write_note(w.alpha, DECISION, "decision", BODY, status="accepted", source="claude", created="2026-11-27",
               related=["[[storage-engine]]"], category="interface")
    write_note(w.alpha, "concepts/operands.md", "concept", "# Operands\n\nTwo numbers.\n",
               related=["[[storage-engine]]"])
    git(w.alpha_repo, "add", "-A")
    git(w.alpha_repo, "commit", "-q", "-m", "a decision and a concept")
    return (w.alpha / DECISION).read_text()


def pending() -> list[str]:
    return [p.id for p in queue.select(status="pending")]


def test_existing_notes_can_be_edited_within_scope(gworld) -> None:
    """Break 8 target: a concept's body, a component's links, and a decision's Consequences, each through one
    proposal and one apply."""
    base = decision(gworld)
    concept = (gworld.alpha / "concepts/operands.md").read_text()
    component = (gworld.alpha / "components/usgs-fetcher.md").read_text()
    edits = [
        ("concepts/operands.md", concept.replace("Two numbers.", "Two numbers, int or float.")),
        ("components/usgs-fetcher.md", component.replace("related: []", "related:\n- '[[operands]]'")),
        (DECISION, base + "\n- Whole numbers print as ints.\n"),
    ]
    for rel, new in edits:
        p = propose_edit(gworld.session, "alpha", rel, new, "deepseek", f"edit {rel}")
        assert apply(gworld.session, p.id).status == "applied"
        assert (gworld.alpha / rel).read_text() == new
    assert git(gworld.alpha_repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("when", ["proposed", "applied"])
def test_what_was_decided_cant_be_edited(gworld, when) -> None:
    """Break 1 target, at both checks; break 5's at apply: a queue row changed after it was proposed."""
    base = decision(gworld)
    changed = base.replace("else float.", "else refuse it.")
    if when == "proposed":
        with pytest.raises(PolicyError) as e:
            propose_edit(gworld.session, "alpha", DECISION, changed, "deepseek", "parse ints only")
        assert pending() == [], "nothing queued"
    else:
        p = propose_edit(gworld.session, "alpha", DECISION, base + "\n- In scope.\n", "deepseek", "fill in")
        with queue.connect() as con:  # tampered with between the proposal and the click
            con.execute("UPDATE proposals SET content = ? WHERE id = ?", (changed, p.id))
        before = head(gworld.alpha_repo)
        with pytest.raises(PolicyError) as e:
            apply(gworld.session, p.id)
        assert head(gworld.alpha_repo) == before and (gworld.alpha / DECISION).read_text() == base
        assert queue.get(p.id).status == "pending", "refused, and left for Mohamed to reject"
    assert e.value.rule == 5, "what was decided can't be edited"
    assert "its ## Decision section" in e.value.reason and scope.SUPERSEDE in e.value.reason
    assert "its body sections other than ## Decision" in e.value.reason, "the refusal says what's allowed"


LOCKED = {
    "H1": lambda t: t.replace("# CLI parses each operand as int", "# CLI parses operands"),
    "status": lambda t: t.replace("status: accepted", "status: superseded"),
    "category": lambda t: t.replace("category: interface", "category: schema"),
    "type": lambda t: t.replace("type: decision", "type: concept"),
    "source": lambda t: t.replace("source: claude", "source: deepseek"),
    "created": lambda t: t.replace("created: '2026-11-27'", "created: '2026-12-01'"),
}


@pytest.mark.parametrize("key", list(LOCKED))
def test_a_decisions_record_cant_be_edited(gworld, key) -> None:
    """Break 2 target, one row per key: the title and the record's frontmatter stay as they are, even with an
    in-scope change alongside."""
    base = decision(gworld)
    changed = LOCKED[key](base + "\n- In scope.\n")
    assert changed != base + "\n- In scope.\n", f"the {key} row changes something"
    with pytest.raises(PolicyError) as e:
        propose_edit(gworld.session, "alpha", DECISION, changed, "deepseek", f"change its {key}")
    assert e.value.rule == 5
    assert ("its title (the H1)" if key == "H1" else f"its frontmatter key '{key}'") in e.value.reason
    assert pending() == []


def test_a_concepts_status_cant_be_edited(gworld) -> None:
    decision(gworld)
    base = (gworld.alpha / "concepts/operands.md").read_text()
    with pytest.raises(PolicyError) as e:
        propose_edit(gworld.session, "alpha", "concepts/operands.md", base.replace("status: accepted", "status: draft"),
                     "deepseek", "accept it")
    assert e.value.rule == 5 and "its body and its links" in e.value.reason


# An addition that passes every other check (a typed note needs a link), so only the policy can refuse it.
MORE = "\nMore, after [[storage-engine]].\n"


def test_plans_and_logs_take_no_proposals(gworld) -> None:
    """Break 3 target: approved plans are immutable, and logs are create-only."""
    write_raw(gworld.alpha, "plans/p.md", note_text("plan", "# P\n", spec="[[storage-engine]]", decisions=[],
                                                    tasks=[]))
    git(gworld.alpha_repo, "add", "-A")
    git(gworld.alpha_repo, "commit", "-q", "-m", "a plan")
    for rel in ("plans/p.md", "logs/2026-11-25-run-1.md"):
        text = (gworld.alpha / rel).read_text()
        with pytest.raises(PolicyError) as e:
            propose_edit(gworld.session, "alpha", rel, text + MORE, "deepseek", f"edit {rel}")
        assert e.value.rule == 5, rel
    for rel in ("plans/new.md", "logs/new.md"):
        with pytest.raises(PolicyError) as e:
            propose_note(gworld.session, "alpha", rel, "# New\n", "deepseek", f"new {rel}")
        assert e.value.rule == 5, rel
    assert pending() == []


def test_the_shared_vault_takes_proposals_only_in_its_inbox(gworld) -> None:
    """Break 4 target: unchanged rule, through the new code path: an edit to an existing practice is refused."""
    rel = "practices/red-test-first.md"
    text = (gworld.shared / rel).read_text()
    with pytest.raises(PolicyError) as e:
        propose_edit(gworld.session, "shared", rel, text + MORE, "deepseek", "improve the practice")
    assert e.value.rule == 2
    with pytest.raises(PolicyError) as e:
        propose_note(gworld.session, "shared", "practices/new.md", "# New\n", "deepseek", "a new practice")
    assert e.value.rule == 2
    assert pending() == []


def test_no_proposal_creates_a_note_in_an_edit_only_folder(gworld) -> None:
    for rel in ("decisions/new.md", "concepts/new.md", "components/new.md"):
        with pytest.raises(PolicyError) as e:
            propose_note(gworld.session, "alpha", rel, draft_text("concept", "# New\n"), "deepseek", "new")
        assert e.value.rule == 5 and "draft a new note in inbox/" in e.value.reason


def test_a_new_notes_created_is_the_servers(gworld) -> None:
    """Break 7 target: a model-supplied created is refused; left out, the server sets today's."""
    s = gworld.session
    link = {"related": ["[[storage-engine]]"], "source": "deepseek"}
    lesson = {"applies_to": ["git"], "related": ["[[red-test-first]]"], "source": "deepseek"}
    with pytest.raises(DraftInvalid) as e:
        toolset.propose_note(s, "deepseek", "inbox/old.md", note_text("concept", "# Old\n", created="2026-11-28",
                                                                      **link), "backdated")
    assert CREATED_BY_SERVER in e.value.errors
    out = toolset.propose_note(s, "deepseek", "inbox/new.md", draft_text("concept", "# New\n", **link), "new")
    today = dt.date.today().isoformat()
    assert queue.get(out["id"]).content.count(today) == 1, "today's date, set by the server"
    with pytest.raises(DraftInvalid) as e:
        toolset.propose_lesson(s, "deepseek", "old.md", note_text("lesson", "# L\n", **lesson), "a lesson")
    assert CREATED_BY_SERVER in e.value.errors
    made = toolset.propose_lesson(s, "deepseek", "hooks.md", draft_text("lesson", "# L\n", **lesson), "a lesson")
    assert today in queue.get(made["id"]).content
    assert set(pending()) == {out["id"], made["id"]}


def test_an_edit_never_changes_created_anywhere(gworld) -> None:
    """created is part of "Never" on an edited note, in inbox/ too (decisions/ is the table's row)."""
    p = toolset.propose_note(gworld.session, "deepseek", "inbox/n.md",
                             draft_text("concept", "# N\n", source="deepseek", related=["[[storage-engine]]"]), "n")
    apply(gworld.session, p["id"])
    text = (gworld.alpha / "inbox/n.md").read_text()
    today = dt.date.today().isoformat()
    with pytest.raises(DraftInvalid) as e:
        propose_edit(gworld.session, "alpha", "inbox/n.md", text.replace(today, "2026-11-28"), "deepseek", "backdate")
    assert any("key 'created' changes" in m for m in e.value.errors)
