"""Plans get a title and a summary (commit 16c): required of every new plan, written as the note's H1 and first
paragraph on approval; plans from before 16c get a derived title and summary for display, their notes untouched."""

from __future__ import annotations

import re

import pytest
from conftest import write_raw
from test_plan_approval import approve, submit
from test_plans import BODY, CAP, good, plan_world, submit_errors

from daedalus.core import notes, plans, queue
from daedalus.core.plans import PlanInvalid


@pytest.fixture
def pw(gworld):
    return plan_world(gworld)


def without(*keys):
    fm = good()
    for k in keys:
        del fm[k]
    return fm


def test_a_plan_needs_a_title_and_a_summary(pw) -> None:
    errors = submit_errors(pw, without("title", "summary"))
    assert [e.split(":")[0] for e in errors] == ["title", "summary"]
    assert "e.g. \"Add a div command\"" in errors[0] and "what changes for Mohamed" in errors[1]
    for title, bad in (("x" * 81, "81 characters; at most 80"), ("Two\nlines", "must be one line"), ("  ", "non-empty"),
                       (7, "non-empty string")):
        (e,) = submit_errors(pw, {**good(), "title": title})
        assert e.startswith("title: ") and bad in e, e
    (e,) = submit_errors(pw, {**good(), "summary": "y" * 401})
    assert e == "summary: 401 characters; at most 400"
    assert plans.submit(pw.session, "claude", "mathx", {**good(), "title": "t" * 80, "summary": "s" * 400}, BODY,
                        session_cap_usd=CAP).proposal


def test_a_plan_without_a_title_or_summary_is_never_approved(pw) -> None:
    """Break 1 target: a pending plan from before 16c (no title, no summary) stays pending; approval says why."""
    p = submit(pw)
    old = p.content.replace(f"title: {good()['title']}\n", "").replace(f"summary: {good()['summary']}\n", "")
    assert not re.search(r"^(title|summary):", old, re.M)
    with queue.connect() as con:
        con.execute("UPDATE proposals SET content = ? WHERE id = ?", (old, p.id))
    with pytest.raises(PlanInvalid) as exc:
        approve(pw, p.id)
    assert [e.split(":")[0] for e in exc.value.errors] == ["title", "summary"]
    assert queue.get(p.id).status == "pending" and not (pw.alpha / "plans" / "mathx-v1.md").exists()


def test_approval_writes_the_title_as_h1_and_the_summary_first(pw) -> None:
    p = submit(pw)
    assert p.content.split("---\n", 2)[2].startswith(f"\n# {good()['title']}\n\n{good()['summary']}\n\n## Context")
    approve(pw, p.id)
    text = (pw.alpha / "plans" / "mathx-v1.md").read_text()
    raw, body = notes.split_frontmatter(text)
    assert body.lstrip("\n").splitlines()[:3] == [f"# {good()['title']}", "", good()["summary"]]
    fm = notes.load_frontmatter(raw)[0]
    assert (fm["title"], fm["summary"]) == (good()["title"], good()["summary"])
    v = plans.view(text, "plans/mathx-v1.md")
    assert (v.title, v.summary, v.derived) == (good()["title"], good()["summary"], False)


OLD_PLAN = """---
type: plan
status: accepted
created: '2026-11-27'
related: ["[[mathx-cli-spec]]"]
shared_refs: []
project_refs: []
source: claude
spec: "[[mathx-cli-spec]]"
decisions: []
tasks: []
---

# ruff-line-length v1

## Context and non-obvious decisions

Ruff's line length goes to 120 so the long
test names stop wrapping.

Second paragraph, never the summary.
"""


def test_a_plan_from_before_16c_gets_a_derived_title_and_summary(pw) -> None:
    write_raw(pw.alpha, "plans/ruff-line-length-v1.md", OLD_PLAN)
    v = plans.view(OLD_PLAN, "plans/ruff-line-length-v1.md")
    assert (v.title, v.summary, v.derived) == (
        "Ruff line length", "Ruff's line length goes to 120 so the long test names stop wrapping.", True)
    assert plans.derived_summary("no heading at all") == ""
    assert (pw.alpha / "plans" / "ruff-line-length-v1.md").read_text() == OLD_PLAN, "never rewritten"
