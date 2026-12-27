"""Commit 19c: agents write working notes without a click. Only the click is gone, and only in three folders."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import draft_text, git, git_commit_all, give, head, own, staged, write_note, write_raw

from daedalus import toolset
from daedalus.app import briefing
from daedalus.core import context, freenotes, gate, messages, queue
from daedalus.core.apply import apply
from daedalus.core.errors import ProposalError
from daedalus.core.freenotes import NoteChanged
from daedalus.core.policy import PolicyError

NOTE = ("---\ntype: concept\nstatus: {status}\nrelated: [\"[[{link}]]\"]\nshared_refs: []\nproject_refs: []\n"
        "source: deepseek\n---\n# Rows\n\nOne row per reading.\n")
PLACE = messages.Place("alpha", "backend", "run-1", 1, None, "t1")


def note(link: str = "storage-engine", status: str = "draft") -> str:
    return NOTE.format(link=link, status=status)


@pytest.fixture
def w(tmp_path, _golden_git_world):
    return staged(tmp_path / "w", "operands", _operands)


def _operands(w) -> None:
    own(w, "backend", ["src/**"])
    write_note(w.alpha, "concepts/operands.md", "concept", "# Operands\n\nTwo numbers.\n", related=["[[storage-engine]]"])
    git_commit_all(w.alpha_repo)


def write(w, rel="concepts/rows.md", content=None, place=PLACE):
    return freenotes.write_note(w.session, place, rel, content or note(), "what a row is")


def edit(w, old="Two numbers.", new="Two integers.", rel="concepts/operands.md", place=PLACE):
    return freenotes.edit_note(w.session, place, rel, old, new, "operands are integers")


def test_a_note_is_written_and_committed_without_a_click(w) -> None:
    made = write(w)
    path = w.alpha / "concepts/rows.md"
    assert path.is_file() and queue.get(made.change_id).status == "applied"
    log = git(w.alpha_repo, "log", "-1", "--format=%s%n%b")
    assert log.startswith("agent(backend): what a row is") and f"Daedalus-Change: {made.change_id}" in log
    assert git(w.alpha_repo, "show", "--name-only", "--format=").split() == ["vault/concepts/rows.md"]
    edit(w)
    assert "Two integers." in (w.alpha / "concepts/operands.md").read_text()
    write(w, "logs/what-i-tried.md", "# What I tried\n\nNothing worked.\n")
    with pytest.raises(PolicyError):
        edit(w, "Nothing worked.", "It worked.", "logs/what-i-tried.md")  # a log is written once


TYPES = {"decisions": "decision", "plans": "plan", "agents": "agent", "questions": "question", "goals": "goal",
         "experiments": "experiment", "practices": "practice"}
HIS = {"decisions/": "decisions/rows.md", "plans/": "plans/rows-v1.md", "agents/": "agents/rows.md", "CONTEXT.md": "CONTEXT.md",
       "AGENTS.md": "AGENTS.md", "a new root file": "rows.md", "questions/": "questions/q-rows.md", "inbox/": "inbox/rows.md",
       "templates/": "templates/rows.md", "goals/": "goals/rows.md", "sources/": "sources/rows.md",
       "experiments/": "experiments/rows.md", "shared inbox": "{shared}/inbox/rows.md",
       "shared practices": "{shared}/practices/rows.md", "a pulled project": "{beta}/concepts/rows.md",
       "code": "{alpha}/../src/rows.md"}


@pytest.mark.parametrize("where", HIS)
def test_a_free_write_never_reaches_what_is_his(w, where) -> None:
    """Break 1 target, one row each: a new note, and an edit to one that's there."""
    rel = HIS[where].format(shared=w.shared, beta=w.beta, alpha=w.alpha)
    path = w.alpha / rel
    # Valid for where it's going, so nothing but the path policy stands in its way.
    content = draft_text(TYPES.get(path.parent.name, "concept"), "# Rows\n\nOne row per reading.\n", source="deepseek",
                         related=["[[storage-engine]]"])
    before = w.snapshot()
    if not path.exists():
        with pytest.raises((PolicyError, ProposalError)):
            write(w, rel, content)
            pytest.fail(f"an agent wrote a note in {where} without a click")
        assert w.snapshot() == before, "refused, but by something later than the path policy"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.replace("source: deepseek", "source: deepseek\ncreated: 2026-12-24"))
        git_commit_all(next(r for r in (w.shared, w.beta.parent, w.alpha_repo) if path.resolve().is_relative_to(r)))
        before = w.snapshot()
    old = next(line for line in path.read_text().splitlines() if line.startswith("# "))
    with pytest.raises((PolicyError, ProposalError)) as e:
        freenotes.edit_note(w.session, PLACE, rel, old, old + "\n\nMine now.", "x")
        pytest.fail(f"an agent edited a note in {where} without a click")
    assert e.type is PolicyError, "refused by the path policy, not by luck"
    assert w.snapshot() == before


def test_claude_never_writes_a_note_itself(w) -> None:
    """Break 12 target."""
    claude, before = replace(w.session, deny_secrets=True), w.snapshot()
    with pytest.raises(PolicyError):
        freenotes.write_note(claude, PLACE, "concepts/rows.md", note(), "x")
        pytest.fail("Claude wrote a note without a click")
    assert w.snapshot() == before
    assert not {"write_note", "edit_note"} & set(toolset.MCP_NAMES)


def test_a_free_write_gets_the_same_link_check(w) -> None:
    """Break 2 target, the link check."""
    before = w.snapshot()
    with pytest.raises(ProposalError) as e:
        write(w, content=note(link="no-such-note"))
        pytest.fail("a note with a broken link was committed")
    assert "no-such-note" in str(e.value), "the agent is told why"
    after = w.snapshot()
    assert (after["digests"], after["heads"]) == (before["digests"], before["heads"])
    assert set(queue.statuses().values()) <= {"failed"}, "nothing is left waiting for Mohamed"


def test_a_free_write_gets_the_same_stale_check(w, monkeypatch) -> None:
    """Break 2 target, the stale check: the note changes, and is committed, between the draft and the write."""
    path, real = w.alpha / "concepts/operands.md", freenotes.apply

    def late(session, change_id):
        path.write_text(path.read_text() + "\nMohamed's line.\n")
        git_commit_all(w.alpha_repo)
        return real(session, change_id)

    monkeypatch.setattr(freenotes, "apply", late)
    with pytest.raises(ProposalError):
        edit(w)
        pytest.fail("the write went over a change that landed after it was drafted")
    assert "Mohamed's line." in path.read_text() and "Two integers." not in path.read_text()


def test_a_note_mohamed_is_editing_is_never_written_over(w) -> None:
    """Break 3 target: he saved it in Obsidian and hasn't committed it."""
    path = w.alpha / "concepts/operands.md"
    path.write_text(path.read_text() + "\nHalf a thought\n")
    his, was = path.read_text(), head(w.alpha_repo)
    with pytest.raises(ProposalError) as e:
        edit(w)
        pytest.fail("an agent wrote over a note Mohamed was editing")
    assert "editing" in str(e.value) and path.read_text() == his and head(w.alpha_repo) == was


def test_an_agents_note_is_never_precedent(w) -> None:
    """Break 4 target: whatever status it gives itself."""
    write(w, content=note(status="accepted"))
    assert "status: draft" in (w.alpha / "concepts/rows.md").read_text()
    with_basis = gate.check_basis(w.session, "schema", "One row per reading", "[[concepts/rows]]")
    assert not isinstance(with_basis, gate.OK), "an agent's own note was taken as precedent"
    accepted = w.alpha / "concepts/rows.md"
    accepted.write_text(accepted.read_text().replace("status: draft", "status: accepted"))
    git_commit_all(w.alpha_repo)
    with_basis = gate.check_basis(w.session, "schema", "One row per reading", "[[concepts/rows]]")
    assert not isinstance(with_basis, gate.OK), "a concept was taken as precedent"
    assert not [e for e in gate.find_precedent(w.session, "row per reading") if "rows" in str(e)]


def test_undo_takes_back_that_one_write_and_nothing_else(w) -> None:
    """Break 5 target."""
    first, second = edit(w), write(w)
    third = edit(w, "Two integers.", "Two whole numbers.")
    draft = write_raw(w.alpha, "concepts/his-own.md", "half written\n")
    _, sha = freenotes.undo(w.session, second.change_id)
    assert not (w.alpha / "concepts/rows.md").exists()
    assert git(w.alpha_repo, "show", "--name-only", "--format=", sha).split() == ["vault/concepts/rows.md"], \
        "Undo touched another note"
    text = (w.alpha / "concepts/operands.md").read_text()
    assert "Two whole numbers." in text, "Undo took back another write too"
    assert draft.read_text() == "half written\n"
    with pytest.raises(NoteChanged) as e:  # the first write, under the third
        freenotes.undo(w.session, first.change_id)
        pytest.fail("Undo threw away what came after the write")
    assert "+Two whole numbers." in e.value.diff and (w.alpha / "concepts/operands.md").read_text() == text
    freenotes.undo(w.session, third.change_id)
    freenotes.undo(w.session, first.change_id)
    assert "Two numbers." in (w.alpha / "concepts/operands.md").read_text()
    with pytest.raises(ProposalError, match="undone already"):
        freenotes.undo(w.session, first.change_id)


def test_undo_never_touches_what_mohamed_changed_since(w) -> None:
    made, path = write(w), w.alpha / "concepts/rows.md"
    path.write_text(path.read_text() + "\nHis line.\n")
    with pytest.raises(NoteChanged) as e:
        freenotes.undo(w.session, made.change_id)
    assert "+His line." in e.value.diff and "His line." in path.read_text()


def test_only_an_agents_write_can_be_undone(w) -> None:
    from daedalus.core.tools import propose_note

    p = propose_note(w.session, "alpha", "inbox/idea.md", note().replace("source: deepseek", "source: claude\ncreated: 2026-12-24"),
                     "claude", "x")
    apply(w.session, p.id)
    with pytest.raises(ProposalError, match="isn't a note an agent wrote"):
        freenotes.undo(w.session, p.id)


def test_six_notes_a_task_and_eight_thousand_characters_a_note(w) -> None:
    with pytest.raises(ProposalError, match="8,000"):
        write(w, content=note() + "x" * 8_000)
    for n in range(6):
        write(w, f"logs/n{n}.md", "# A log\n")
    with pytest.raises(ProposalError, match="6 notes"):
        write(w, "logs/n6.md", "# A log\n")
    write(w, "logs/n6.md", "# A log\n", replace(PLACE, run_id="run-2"))  # another task has its own


def test_a_model_is_told_nobody_checked_it(w) -> None:
    write(w)
    read = toolset.read_note(w.session, "rows")
    assert next(iter(read)) == "unchecked" and "not checked by Mohamed" in read["unchecked"]
    give("alpha", **{"alpha:concepts/rows.md": "what a row is"})
    assert "not checked by Mohamed" in briefing.in_the_app(w.session, context.Reader())["briefing"]
    assert any("not checked by Mohamed" in str(h) for h in toolset.search(w.session, "reading")["hits"])


def unchecked(w, ref="rows") -> bool:
    return "unchecked" in toolset.read_note(w.session, ref)


def test_only_mohamed_clears_the_mark(w) -> None:
    """Break 21.0/1 target: not another agent's edit, not his own in Obsidian. A later agent's edit brings it back."""
    write(w)
    edit(w, "One row per reading.", "One row for each reading.", "concepts/rows.md", replace(PLACE, asker="tests", run_id="run-2"))
    assert unchecked(w), "another agent's edit cleared the mark"
    path = w.alpha / "concepts/rows.md"
    path.write_text(path.read_text() + "\nHis line.\n")
    assert unchecked(w), "his own edit cleared the mark"
    freenotes.check(w.session, "alpha:concepts/rows.md")
    assert not unchecked(w)
    git_commit_all(w.alpha_repo)
    edit(w, "One row for each reading.", "One row, one reading.", "concepts/rows.md")
    assert unchecked(w), "an agent changed it after he checked it, and nothing says so"


def test_an_agents_edit_marks_a_note_he_wrote(w) -> None:
    assert not unchecked(w, "operands")
    made = edit(w)
    assert unchecked(w, "operands"), "an agent changed his note, and nothing says so"
    freenotes.undo(w.session, made.change_id)
    assert not unchecked(w, "operands")


def test_he_checks_what_he_was_shown(w) -> None:
    import hashlib

    write(w)
    path = w.alpha / "concepts/rows.md"
    seen = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    edit(w, "One row per reading.", "One row for each reading.", "concepts/rows.md")
    with pytest.raises(ProposalError, match="changed since you opened it"):
        freenotes.check(w.session, "alpha:concepts/rows.md", seen)
    assert unchecked(w)
    with pytest.raises(ProposalError, match="no change by an agent"):
        freenotes.check(w.session, "alpha:decisions/storage-engine.md")
    with pytest.raises(ProposalError, match="another vault"):
        freenotes.check(w.session, "shared:practices/x.md")

def test_a_write_that_died_before_it_landed_waits_for_nobody(w, monkeypatch) -> None:
    def die(*_a):
        raise SystemExit

    with monkeypatch.context() as m, pytest.raises(SystemExit):
        m.setattr(freenotes, "apply", die)
        m.setattr(freenotes.queue, "transition", lambda *a, **k: None)
        write(w)
    queue.reconcile()
    assert set(queue.statuses().values()) == {"failed"}
