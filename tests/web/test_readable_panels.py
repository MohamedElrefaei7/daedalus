"""Readable panels (commit 16c): plans as titled cards, every sentence from app/describe.py, plans from before 16c
shown with a derived title and summary, and untrusted titles kept as text."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from core_conftest import git_commit_all, write_raw
from web_helpers import TOKEN, client, make_server

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))

from test_plan_titles import OLD_PLAN  # noqa: E402
from test_plans import BODY, good, plan_world  # noqa: E402

from daedalus.app import describe  # noqa: E402
from daedalus.core import plans, queue  # noqa: E402

BEARER = {"authorization": f"Bearer {TOKEN}"}
SRC = Path(__file__).parents[2] / "src" / "daedalus"


def test_plans_from_before_16c_get_derived_titles_and_the_panel_still_works(gworld, fake) -> None:
    """Break 5 target: an approved plan note and a pending plan with no title or summary."""
    plan_world(gworld)
    write_raw(gworld.alpha, "plans/ruff-line-length-v1.md", OLD_PLAN)
    git_commit_all(gworld.alpha_repo)
    p = plans.submit(gworld.session, "claude", "mathx", good(), BODY, session_cap_usd=1.0).proposal
    old = re.sub(r"^(title|summary): .*\n", "", p.content, flags=re.M)
    with queue.connect() as con:
        con.execute("UPDATE proposals SET content = ? WHERE id = ?", (old, p.id))
    srv = make_server(gworld, fake)
    with client(srv) as c:
        listed = c.get("/api/plans", headers=BEARER)
        assert listed.status_code == 200, listed.text
        listed = listed.json()
        (pending,) = listed["pending"]
        (approved,) = listed["approved"]
        assert (pending["title"], pending["derived"]) == ("Mathx", True)
        assert pending["card"]["pills"] == ["pending", "2 tasks · 1 new decision", "derived"]
        assert approved["card"] == {"title": "Ruff line length",
                                    "summary": "Ruff's line length goes to 120 so the long test names stop wrapping.",
                                    "pills": ["approved", "0 tasks", "derived"]}
        for pid in (p.id, "plans/ruff-line-length-v1.md"):
            d = c.get(f"/api/plan?id={pid}", headers=BEARER)
            assert d.status_code == 200, d.text
            assert d.json()["derived"] is True
    assert (gworld.alpha / "plans" / "ruff-line-length-v1.md").read_text() == OLD_PLAN


EVIL = '<img src=x onerror="alert(1)">'


def test_a_title_is_text_everywhere(gworld, fake) -> None:
    """Break 2 target (the server's half; fold.test.mjs holds the page's): a title with markup in it."""
    plan_world(gworld)
    p = plans.submit(gworld.session, "claude", "mathx", {**good(), "title": EVIL, "summary": f"{EVIL} too"}, BODY,
                     session_cap_usd=1.0).proposal
    srv = make_server(gworld, fake)
    with client(srv) as c:
        row = c.get("/api/plans", headers=BEARER).json()["pending"][0]
        d = c.get(f"/api/plan?id={p.id}", headers=BEARER).json()
    assert row["card"]["title"] == EVIL and d["title"] == EVIL, "the raw string: the page sets it with textContent"
    assert "<img" not in d["body_html"] and "&lt;img" in d["body_html"], d["body_html"]
    fold = (SRC / "web" / "static" / "fold.js").read_text()
    assert "innerHTML" not in fold.replace("Nothing in this module sets innerHTML", "")


def guard_names_in_the_code() -> set[str]:
    found = set()
    for f in SRC.rglob("*.py"):
        found |= set(re.findall(r'Guard\("([a-z_]+)"', f.read_text()))
        found |= set(re.findall(r'Guard\(name, ', f.read_text())) and {"collected", "skipped", "xfailed"}
    return found


def test_every_guard_result_gets_the_right_mark() -> None:
    """Break 3 target: table-driven over every guard the code can produce, held and failed, and one it can't."""
    names = guard_names_in_the_code()
    assert names <= set(describe.GUARDS), f"guards with no sentence: {names - set(describe.GUARDS)}"
    for name in [*describe.GUARDS, "made_up_guard"]:
        for held in (True, False):
            item = describe.guard_item({"name": name, "held": held, "detail": "d"})
            assert item["mark"] == ("✓" if held else "✗"), (name, held, item)
            assert item["held"] is held
            if name in describe.GUARDS:
                assert item["text"] == describe.GUARDS[name][0 if held else 1]
        assert describe.GUARDS.get(name, ("a", "b"))[0] != describe.GUARDS.get(name, ("a", "b"))[1]
    assert describe.guard_item({"name": "exit", "held": None, "detail": ""})["mark"] == "✗", "not judged isn't ✓"
    assert describe.guard_item({"name": "protected", "held": True, "detail": ""})["text"] == \
        "Your protected files weren't touched."
    assert describe.GUARDS["node_ids"][0] == "No existing tests were removed."
    assert describe.GUARDS["counterfactual"][0] == "The new test fails without the change."


def test_the_sentences() -> None:
    assert describe.plan_counts(2, 1) == "2 tasks · 1 new decision"
    assert describe.decision_sentence({"choice": "the CLI parses each operand as an int", "basis": "new",
                                       "consequences": "Non-numbers fail with a clear error"}) == \
        "New decision: the CLI parses each operand as an int, so non-numbers fail with a clear error"
    assert describe.task_sentence({"summary": "Add a `div` subcommand", "done_when": "uv run pytest tests/test_cli.py"}) \
        == "Add a `div` subcommand. Done when: the tests in `tests/test_cli.py` pass"
    assert describe.read_window_heading("Add div command", 4, 0, 2) == \
        "While planning “Add div command”, Claude read 4 files outside your set"
    run = {"status": "done", "tasks": [{"iterations": 1, "cost_usd": 0.002}]}
    assert describe.run_line("Add div command", run) == "Add div command: done in 1 iteration, $0.002"
    assert describe.worktree_line({"slug": "plan-ruff-line-length-v1", "ahead": 0, "dirty": False, "state": "ok",
                                   "run": None}) == "plan-ruff-line-length-v1: merged, safe to remove"
    assert describe.worktree_line({"slug": "plan-x-v1", "ahead": 3, "dirty": False, "state": "ok",
                                   "run": {"status": "stopped", "stop_reason": "checkin"}}) == \
        "plan-x-v1: 3 commits not merged; its run is stopped at a check-in"
    assert describe.lint_group_line("components/storage-layer.md", [{"check": "link-dangling"},
                                                                     {"check": "code-dangling"}]) == \
        "storage-layer.md: 1 broken link, 1 code path that doesn't exist yet"
    from daedalus.core import lint

    checks = set(re.findall(r'_f\("([a-z-]+)"', (SRC / "core" / "lint.py").read_text()))
    assert checks and checks <= set(describe.LINT_NOUNS), checks - set(describe.LINT_NOUNS)
    assert lint  # the module the checks come from


def test_the_page_builds_no_sentences_for_the_panels() -> None:
    """The client renders strings: the Plans, Reads, Runs, Worktrees and Lint views take their words from the
    server, so none of the old client-built phrases is left."""
    panels = (SRC / "web" / "static" / "panels.js").read_text()
    runview = (SRC / "web" / "static" / "runview.js").read_text()
    for phrase in ("Outside the set:", "In the set:", " NEW`", "Decisions (", "Tasks (", "rejected: ${",
                   "iterations · ${money", "ahead` : null", "revise the plan to go further"):
        assert phrase not in panels + runview + (SRC / "web" / "static" / "runs.js").read_text(), phrase
