"""Commit 24b: a note Obsidian wrote its own way says the same, and a real edit never passes for that. The pair in from_obsidian/ is real."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from conftest import git, git_commit_all, head

from daedalus.core import samenote, worktree
from daedalus.core.session import Session
from daedalus.core.worktree import WorktreeError

REAL = Path(__file__).parent / "from_obsidian"
SPEC = 'spec: "[[mathx-cli-spec]]"\n'  # ★ not Obsidian's: somebody added this property there, and that's why it wrote the rest again


def pair(v: str = "v1") -> tuple[str, str]:
    return tuple((REAL / f"calc-command-{v}.{w}.md").read_text() for w in ("before", "after"))  # type: ignore[return-value]


@pytest.fixture
def said(tmp_path):
    p = tmp_path / "note.md"

    def go(was: str, now: str | bytes) -> list[str]:
        p.write_bytes(now if isinstance(now, bytes) else now.encode())
        return samenote.changes(was, p)
    return go


@pytest.mark.parametrize("v", ["v1", "v2"])
def test_what_obsidian_writes_its_own_way_says_the_same(said, v) -> None:
    was, now = pair(v)
    assert was != now and now.count(SPEC) == 1
    assert said(was, now.replace(SPEC, "")) == [], "Obsidian's way of writing it counts as an edit"
    assert said(was, now) == ["the note it was written from was added: “[[mathx-cli-spec]]”"], "what was really added there isn't said, or more is"


def _turned(t: str) -> str:
    """Its properties in another order."""
    raw, body = re.match(r"---\n(.*?)\n---\n(.*)", t, re.S).groups()
    blocks = re.split(r"\n(?=[a-z_]+:)", raw)
    return "---\n" + "\n".join(blocks[::-1]) + "\n---\n" + body


@pytest.mark.parametrize("change", [lambda t: t.replace("\n", "\r\n"), lambda t: "﻿" + t, lambda t: t.rstrip("\n"), lambda t: t + "\n\n",
                                    lambda t: t.replace("status: accepted", "status: 'accepted'"), _turned],
                         ids=["line endings", "a mark at its start", "no last line end", "more of them", "quotes", "another order"])
def test_how_its_written_isnt_what_it_says(said, change) -> None:
    was, _ = pair()
    assert change(was) != was and said(was, change(was)) == []


EDITS = {
    "a file of a task": ("files: [tests/test_cli_calc.py]", "files: [tests/test_cli.py]", "part t1 may change other files: tests/test_cli.py is new; tests/test_cli_calc.py is gone"),
    "one more file": ("files: [src/scratch2/cli_calc.py]", "files: [src/scratch2/cli_calc.py, src/scratch2/mathx.py]", "part t2 may change other files: src/scratch2/mathx.py is new"),
    "its check": ("done_when: pytest -q\n", "done_when: 'true'\n", "in part t2, how it's checked is “true” now, not “pytest -q”"),
    "who does it": ("agent: cli", "agent: backend", "in part t2, who does it is “backend” now, not “cli”"),
    "its tries": ("max_iterations: 3", "max_iterations: 9", "in part t1, how many tries it has is “9” now, not “3”"),
    "a yes that's a one": ("in_set: true, reason: Only", "in_set: 1, reason: Only", "what Claude read for it is different"),
    "its status": ("status: accepted", "status: draft", "its status is “draft” now, not “accepted”"),
    "who wrote it": ("source: claude", "source: human", "who wrote it is “human” now, not “claude”"),
    "its date": ("created: '2026-12-27'", "created: '2026-12-28'", "its date is “2026-12-28” now, not “2026-12-27”"),
    "a new property": ("project_refs: []", "project_refs: []\napproved_by: someone", "its “approved_by” was added: “someone”"),
}


@pytest.mark.parametrize("name", EDITS)
def test_a_real_edit_is_an_edit_and_is_said_plainly(said, name) -> None:
    """Break 2 and 3 targets. Each edit is made in Obsidian's own writing of it too, so the layout can't hide it."""
    was, _ = pair()
    old, new, what = EDITS[name]
    assert was.count(old) >= 1, old
    edited = was.replace(old, new, 1)
    assert said(was, edited) == [what]


@pytest.mark.parametrize("old, new, what", [
    ("      - tests/test_cli_calc.py\n    red_test:", "      - tests/test_cli.py\n    red_test:", "part t1 may change other files: tests/test_cli.py is new; tests/test_cli_calc.py is gone"),
    ("status: accepted", "status: draft", "its status is “draft” now, not “accepted”")])
def test_an_edit_among_obsidians_changes_is_still_seen(said, old, new, what) -> None:
    was, now = pair()
    now = now.replace(SPEC, "")
    assert now.count(old) == 1 and said(was, now.replace(old, new)) == [what]


def test_its_text_and_its_parts(said) -> None:
    was, _ = pair()
    assert said(was, was + "\nOne more thing.\n") == ["its text is different"]
    assert said(was, was.replace("- id: t2", "- id: t3").replace("after: [t1]", "after: [t1]")) == ["part t2 was taken out", "part t3 was added"]


@pytest.mark.parametrize("now", [b"---\ntitle: [\n---\n# x\n", b"\xff\xfe\x00", b"---\nstatus: accepted\nstatus: draft\n---\n# x\n", b"---\nstatus: accepted\n", b"---\n- a\n---\n"],
                         ids=["broken properties", "not text", "a property twice", "no end", "a list"])
def test_a_note_that_cant_be_read_counts_as_changed(said, now) -> None:
    """Break 4 target."""
    assert said("---\nstatus: accepted\n---\n# x\n", now) == [samenote.UNREADABLE]


def test_one_he_may_not_open_or_that_is_a_link_counts_as_changed(tmp_path) -> None:
    p, link = tmp_path / "a.md", tmp_path / "b.md"
    p.write_text("# x\n")
    link.symlink_to(p)
    assert samenote.changes("# x\n", p) == []
    assert samenote.changes("# x\n", link) == samenote.changes("# x\n", tmp_path / "none.md") == [samenote.UNREADABLE]
    p.chmod(0)
    if os.geteuid():
        assert samenote.changes("# x\n", p) == [samenote.UNREADABLE]


# The merge itself ---------------------------------------------------------------------------------------------------------------

@pytest.fixture
def ready(gworld, tmp_path, monkeypatch):
    """A plan note that's committed, and an agent's branch to merge."""
    monkeypatch.setattr(worktree, "WORKTREE_ROOT", tmp_path / "worktrees")
    note = gworld.alpha / "plans/calc-command-v1.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text(pair()[0])
    git_commit_all(gworld.alpha_repo, "a plan")
    rec = worktree.create(gworld.session, "calc").record
    (Path(rec.path) / "calc.py").write_text("X = 1\n")
    worktree.commit(Session(gworld.registry, "alpha", worktree=Path(rec.path)), "calc")
    return gworld, note


def test_opening_a_plan_in_obsidian_doesnt_hold_up_its_merge(ready) -> None:
    """Break 1 target."""
    w, note = ready
    now = pair()[1].replace(SPEC, "")
    note.write_text(now)
    try:
        worktree.merge(w.registry, "alpha", "calc")
    except WorktreeError as e:
        pytest.fail(f"Obsidian's way of writing it blocked the merge: {e}")
    assert (w.alpha_repo / "calc.py").is_file() and note.read_text() == now, "his file was put back"
    assert git(w.alpha_repo, "status", "--porcelain").split() == ["M", "vault/plans/calc-command-v1.md"]


@pytest.mark.parametrize("how", ["files", "spec", "unreadable", "staged", "other"])
def test_an_edit_still_blocks_it_and_he_is_told_what_changed(ready, how) -> None:
    w, note = ready
    was, now = pair()
    text = {"files": was.replace("files: [tests/test_cli_calc.py]", "files: [tests/x.py]"), "spec": now, "unreadable": "---\na: [\n---\n"}.get(how, now.replace(SPEC, ""))
    note.write_text(text)
    if how == "staged":
        git(w.alpha_repo, "add", "vault")
    if how == "other":
        (w.alpha_repo / "his.py").write_text("1\n")
    before = head(w.alpha_repo)
    with pytest.raises(WorktreeError, match="has uncommitted changes") as e:
        worktree.merge(w.registry, "alpha", "calc")
    said = {"files": "part t1 may change other files", "spec": "the note it was written from was added", "unreadable": samenote.UNREADABLE}.get(how)
    assert said is None or (said in str(e.value) and "Your edit is still there" in str(e.value))
    assert how != "other" or "his.py" in str(e.value)
    assert head(w.alpha_repo) == before and note.read_text() == text, "his edit was touched"


def test_a_merge_that_is_taken_back_keeps_obsidians_version(ready) -> None:
    w, note = ready
    (w.alpha_repo / "calc.py").write_text("X = 2\n")
    git_commit_all(w.alpha_repo, "mine")
    now = pair()[1].replace(SPEC, "")
    note.write_text(now)
    with pytest.raises(worktree.MergeConflict):
        worktree.merge(w.registry, "alpha", "calc")
    assert note.read_text() == now and (w.alpha_repo / "calc.py").read_text() == "X = 2\n"
