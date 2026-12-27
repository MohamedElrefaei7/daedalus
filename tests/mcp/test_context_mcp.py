"""What Claude reads through daedalus-mcp (commit 13; the orchestrator's briefing since 23f): read_context and where_is, the soft boundary on read_note and
read_code, the server's read log, the budget warning, the server-set context_used, and the read-before-plan rule."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))

from conftest import git_commit_all, give, write_note, write_raw  # noqa: E402
from mcp_helpers import WHY, run, write_state  # noqa: E402
from test_plans import BODY, plan_world, plainly  # noqa: E402

from daedalus.core import context, planning, plans, queue  # noqa: E402


def setup(w):
    plan_world(w)
    write_raw(w.alpha_repo, "src/fetch.py", "def fetch():\n    return 'quakes'\n")
    write_raw(w.alpha_repo, "config/.env.local", "KEY=2\n")
    git_commit_all(w.alpha_repo)
    give("alpha", **{"alpha:concepts/mathx-cli-spec.md": "What the command does.", "tests/test_mathx.py": "Its checks."})
    return w


def test_read_context_is_the_briefing_and_a_read_in_it_needs_no_reason(mcp, mworld) -> None:
    setup(mworld)

    async def go():
        async with mcp:
            ctx = await mcp.ok("read_context")
            spec = await mcp.ok("read_note", {"ref": "mathx-cli-spec"})
            test = await mcp.ok("read_code", {"rel_path": "tests/test_mathx.py"})
            where = await mcp.ok("where_is", {"query": "fetch"})
            return ctx, spec, test, where

    ctx, spec, test, where = run(go())
    assert [e["path"] for e in ctx["entries"]] == ["alpha:concepts/mathx-cli-spec.md", "tests/test_mathx.py"]
    assert [e["reason"] for e in ctx["entries"]] == ["What the command does.", "Its checks."]
    assert "Something he wants built." in ctx["briefing"] and "# mathx CLI spec" in ctx["briefing"], "his own words, and the files"
    assert "warning" not in spec and "def test_add" in test["text"]
    assert any(c["path"] == "src/fetch.py" for c in where["candidates"])
    reads = context.reads("alpha", ctx["window"])
    assert [(r.tool, r.target, r.in_set) for r in reads] == [
        ("read_context", "alpha:concepts/mathx-cli-spec.md", True), ("read_context", "tests/test_mathx.py", True),
        ("read_note", "alpha:concepts/mathx-cli-spec.md", True), ("read_code", "tests/test_mathx.py", True)]


def test_without_a_briefing_it_says_so_and_with_a_plan_already_it_names_it(mcp, mworld) -> None:
    plan_world(mworld)

    async def go():
        async with mcp:
            none = await mcp.ok("read_context")
            p = give("alpha", **{"src/mathx.py": "It's what changes."})
            planning.begin(p.id)
            planning.finish(p.id, "mathx-v1", [])
            return none, await mcp.ok("read_context")

    none, had = run(go())
    assert none["entries"] == [] and "briefing" not in none and "in Daedalus" in none["note"]
    assert "mathx-v1" in had["note"] and [e["path"] for e in had["entries"]] == ["src/mathx.py"]


def test_an_outside_read_needs_a_reason_over_mcp(mcp, mworld) -> None:
    setup(mworld)

    async def go():
        async with mcp:
            await mcp.ok("read_context")
            refused = await mcp.refused("read_code", {"rel_path": "src/mathx.py"})
            blank = await mcp.refused("read_note", {"ref": "storage-engine", "reason": "  "})
            ok = await mcp.ok("read_code", {"rel_path": "src/mathx.py", "reason": "the task changes it"})
            return refused, blank, ok

    refused, blank, ok = run(go())
    assert refused.startswith("this read needs a reason: src/mathx.py isn't in the briefing for alpha")
    assert "Nothing was read" in refused and "this read needs a reason" in blank
    assert "def add" in ok["text"]
    w = context.latest_window("alpha")
    outside = [(r.target, r.reason) for r in context.reads("alpha", w.id) if not r.in_set]
    assert outside == [("src/mathx.py", "the task changes it")], "a refused read is never logged"


def test_the_budget_warning_comes_first_in_the_result(mcp, mworld) -> None:
    setup(mworld)
    write_raw(mworld.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest"]\n\n[context]\nexploration_budget = 10\n')

    async def go():
        async with mcp:
            return await mcp.ok("read_code", {"rel_path": "src/fetch.py", "reason": "where quakes come from"})

    out = run(go())
    assert next(iter(out)) == "warning" and out["warning"].startswith("Exploration budget passed")
    assert "src/fetch.py" in out["warning"] and "def fetch" in out["text"], "it warns; it doesn't block"


def test_the_secrets_deny_list_applies_to_claudes_reads(mcp, mworld) -> None:
    """Break 7 target, over MCP: rule 8 refuses before the boundary, reason or not."""
    setup(mworld)

    async def go():
        async with mcp:
            r = await mcp.refused("read_code", {"rel_path": "config/.env.local", **WHY})
            files = await mcp.ok("list_files")
            return r, files

    r, files = run(go())
    assert r.startswith("Refused by rule 8: '.env.local' matches the secrets deny list (.env.*)")
    assert "config/.env.local" not in files["files"]


def test_context_used_is_set_by_the_server(mcp, mworld) -> None:
    """Break 2 target : the plan lists what the log says Claude read, with its reasons."""
    setup(mworld)

    async def go():
        async with mcp:
            await mcp.ok("read_context")
            await mcp.ok("read_code", {"rel_path": "src/mathx.py", "reason": "t1 changes it"})
            await mcp.ok("read_note", {"ref": "storage-engine", "reason": "the precedent the plan cites"})
            refused = await mcp.ok("submit_plan", {"slug": "mathx", "body": BODY,
                                                   "frontmatter": {**plainly(), "context_used": []}})
            ok = await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": plainly(), "body": BODY})
            return refused, ok

    refused, ok = run(go())
    assert "frontmatter.context_used: set by the server, never by you; leave it out" in refused["errors"]
    used = plans._fm_of(queue.get(ok["id"]).content)["context_used"]
    assert used == [{"note": "alpha:concepts/mathx-cli-spec.md", "in_set": True, "reason": "What the command does."},
                    {"note": "alpha:decisions/storage-engine.md", "in_set": False,
                     "reason": "the precedent the plan cites"},
                    {"path": "src/mathx.py", "in_set": False, "reason": "t1 changes it"},
                    {"path": "tests/test_mathx.py", "in_set": True, "reason": "Its checks."}]


def test_plans_must_read_what_they_change_over_mcp(mcp, mworld) -> None:
    """Refused with the read-before-plan error; Claude reads the file and resubmits (Part H's other pass)."""
    setup(mworld)

    async def go():
        async with mcp:
            await mcp.ok("read_context")
            first = await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": plainly(), "body": BODY})
            await mcp.ok("read_code", {"rel_path": "src/mathx.py", "reason": "the plan's t1 changes it"})
            second = await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": plainly(), "body": BODY})
            return first, second

    first, second = run(go())
    assert first["status"] == "invalid" and first["errors"] == [
        "tasks[t1].files[0]: src/mathx.py exists and hasn't been read in this session — read it before planning"]
    assert second["status"] == "pending"


def test_read_context_starts_a_new_window(mcp, mworld) -> None:
    setup(mworld)

    async def go():
        async with mcp:
            await mcp.ok("read_code", {"rel_path": "src/mathx.py", "reason": "before the window"})
            await mcp.ok("read_context")
            return await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": plainly(), "body": BODY})

    out = run(go())
    assert out["status"] == "invalid" and "src/mathx.py exists and hasn't been read" in out["errors"][0]


def test_windows_are_per_project_over_mcp(mcp, mworld) -> None:
    """A read in alpha doesn't count for a plan in gamma, even in the same server process."""
    setup(mworld)
    write_raw(mworld.gamma.parent, "daedalus.toml", '[sandbox]\nallow = ["pytest"]\n')
    write_raw(mworld.gamma.parent, "src/mathx.py", "def add(a, b):\n    return a + b\n")
    write_raw(mworld.gamma.parent, "tests/test_mathx.py", "def test_add():\n    pass\n")
    write_note(mworld.gamma, "concepts/mathx-cli-spec.md", "concept", "# gamma's spec\n", related=["[[secret]]"])
    git_commit_all(mworld.gamma.parent)
    fm = {**plainly(), "decisions": [], "choices": []}

    async def go():
        async with mcp:
            await mcp.ok("read_code", {"rel_path": "src/mathx.py", "reason": "alpha's copy"})
            await mcp.ok("read_code", {"rel_path": "tests/test_mathx.py", "reason": "alpha's copy"})
            write_state(mworld.state_path, "gamma")
            return await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": fm, "body": BODY})

    out = run(go())
    assert out["status"] == "invalid", out
    assert any("src/mathx.py exists and hasn't been read" in e for e in out["errors"]), out["errors"]


def test_refused_reads_are_logged_over_mcp_and_the_plan_keeps_them_apart(mcp, mworld) -> None:
    setup(mworld)

    async def go():
        async with mcp:
            ctx = await mcp.ok("read_context")
            await mcp.refused("read_code", {"rel_path": "config/.env.local", "reason": "the key"})
            await mcp.refused("read_code", {"rel_path": "src/mathx.py"})
            await mcp.ok("read_code", {"rel_path": "src/mathx.py", "reason": "t1 changes it"})
            ok = await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": plainly(), "body": BODY})
            return ctx, ok

    ctx, ok = run(go())
    assert ctx["manifest"]["allowed_commands"]["programs"] == ["pytest", "ruff"]
    refused = context.reads("alpha", ctx["window"], refused=True)
    assert [(r.target, r.chars, r.reason) for r in refused] == [("config/.env.local", 0, "the key"),
                                                                 ("src/mathx.py", 0, None)]
    fm = plans._fm_of(queue.get(ok["id"]).content)
    assert [u.get("path") for u in fm["refused_reads"]] == ["config/.env.local", "src/mathx.py"]
    assert {"path": "src/mathx.py", "in_set": False, "reason": "t1 changes it"} in fm["context_used"]
