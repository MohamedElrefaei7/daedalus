"""What Claude reads in its own app (commit 13): the boundary round the orchestrator's briefing, read windows, the budget, where_is,
code: links, the secrets deny list (rule 8), and the plan rules that rest on the read log."""

from __future__ import annotations

import dataclasses
from contextlib import closing

import pytest
from conftest import approve_first, git_commit_all, give, write_note, write_raw
from test_plans import BODY, CAP, good, plan_world

from daedalus.core import context, planning, plans, queue, tools
from daedalus.core.context import ContextError
from daedalus.core.errors import DraftInvalid
from daedalus.core.policy import Op, PolicyError, authorize
from daedalus.core.session import Session


def plain(w, active="alpha", pulled=("beta",)) -> Session:
    return Session(w.registry, active=active, pulled=pulled)


@pytest.fixture
def cw(gworld):
    """alpha with committed code (a folder with a secret in it), a spec note with code: links, and CONTEXT.md files."""
    repo = gworld.alpha_repo
    write_raw(repo, "src/app/main.py", "def main():\n    return 1\n")
    write_raw(repo, "src/app/util.py", "X = 2\n")
    write_raw(repo, "src/app/.env.local", "TOKEN=hunter2\n")
    write_raw(repo, "src/app/CONTEXT.md", "# app\n\nThe CLI lives in `src/app/main.py`; parsing is in util.\n")
    write_raw(repo, "tests/test_main.py", "def test_main():\n    pass\n")
    write_raw(repo, ".env", "KEY=1\n")
    write_raw(repo, "config/.env.local", "KEY=2\n")
    write_raw(repo, "keys/server.pem", "-----BEGIN-----\n")
    write_note(gworld.alpha, "concepts/cli-spec.md", "concept", "# CLI spec\n\nSee [[storage-engine]].\n",
               related=["[[usgs-fetcher]]"], code=["src/app/main.py", "src/later.py"])
    git_commit_all(repo)
    gworld.plain = plain(gworld)
    return gworld


# Naming a note ------------------------------------------------------------------------------------------

def test_a_note_is_named_by_stem_or_path_and_one_match_only(cw) -> None:
    for raw in ("cli-spec", "concepts/cli-spec", "alpha:concepts/cli-spec.md"):
        assert context.note_of(cw.plain, raw) == "alpha:concepts/cli-spec.md"
    assert context.note_of(cw.plain, "shared:practices/red-test-first.md") == "shared:practices/red-test-first.md"
    write_note(cw.alpha, "decisions/cli-spec.md", "decision", "# Another cli-spec\n")
    with pytest.raises(ContextError, match="ambiguous"):
        context.note_of(cw.plain, "cli-spec")
    for raw in ("nope", "../beta/vault/AGENTS.md", ".obsidian/app.json", " "):
        with pytest.raises(ContextError):
            context.note_of(cw.plain, raw)


def test_a_secrets_note_cant_be_named(cw) -> None:
    write_note(cw.alpha, "concepts/api-secrets.md", "concept", "# where the secrets live\n")
    for raw in ("api-secrets", "alpha:concepts/api-secrets.md"):
        with pytest.raises(ContextError):
            context.note_of(cw.plain, raw)


def test_the_sets_he_once_chose_are_kept_and_never_read(cw) -> None:
    """What he chose by hand before commit 23f stays in the queue database, and gives Claude nothing."""
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO context_active VALUES ('alpha', '[{\"kind\": \"code\", \"path\": \"src/app/main.py\"}]', NULL, '2026-12-01T00:00:00+00:00')")
    assert context.given("alpha") == {}
    with pytest.raises(ContextError, match="this read needs a reason"):
        context.Reader().check(cw.plain, "code", "src/app/main.py", None)
    with closing(queue.connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM context_active").fetchone() == (1,)


def test_the_latest_briefing_counts_and_one_he_dropped_doesnt(cw) -> None:
    first = give("alpha", **{"src/app/main.py": "the command"})
    second = give("alpha", **{"src/app/util.py": "its helpers"})
    planning.ask("alpha", "Another thing, not prepared yet.")
    assert context.given("alpha") == {("code", "src/app/util.py"): "its helpers"} and context.given("beta") == {}
    planning.drop(second.id)
    assert context.given("alpha") == {("code", "src/app/main.py"): "the command"}, first


# C3: the boundary, the log, windows, the budget --------------------------------------------------------

def test_a_read_the_briefing_didnt_give_needs_a_reason(cw) -> None:
    """Break 1 target."""
    give("alpha", **{"tests/test_main.py": "the checks"})
    r = context.Reader()
    assert r.check(cw.plain, "code", "tests/test_main.py", None) is True
    for reason in (None, "", "   "):
        with pytest.raises(ContextError, match="this read needs a reason"):
            r.check(cw.plain, "code", "src/app/main.py", reason)
    assert r.check(cw.plain, "code", "src/app/main.py", "the spec links it") is False


def test_windows_are_per_project(cw) -> None:
    """Break 6 target: reads in another project's window never count."""
    r = context.Reader()
    beta = dataclasses.replace(cw.plain, active="beta", pulled=())
    r.record(beta, "code", "src/app/main.py", "read_code", False, "beta reads it", 10)
    assert r.window("alpha") != r.window("beta")
    assert r.used(cw.plain) == [] and r.read_paths(cw.plain) == set()
    assert r.used(beta) == [{"path": "src/app/main.py", "in_set": False, "reason": "beta reads it"}]
    assert context.read_code_paths("alpha", r.window("beta")) == set(), "the project is checked, not only the window"


def test_past_the_budget_outside_reads_warn_first(cw) -> None:
    """Break 3 target."""
    write_raw(cw.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest"]\n\n[context]\nexploration_budget = 100\n')
    r = context.Reader()
    assert r.record(cw.plain, "code", "a.py", "read_code", False, "one", 60) is None
    assert r.record(cw.plain, "code", "inside.py", "read_code", True, None, 500) is None, "what the briefing gave never counts"
    warning = r.record(cw.plain, "code", "b.py", "read_code", False, "two", 70)
    assert warning.startswith("Exploration budget passed: 130 characters read that the briefing for alpha didn't give")
    assert "Read most: b.py (70 chars), a.py (60 chars)" in warning and "Tell Mohamed in chat" in warning
    assert r.record(cw.plain, "code", "a.py", "read_code", False, "again", 5).startswith("Exploration budget passed")


def test_context_used_merges_each_target_and_its_reasons(cw) -> None:
    r = context.Reader()
    r.record(cw.plain, "code", "src/x.py", "read_code", False, "first", 10)
    r.record(cw.plain, "code", "src/x.py", "read_code", False, "second", 10)
    r.record(cw.plain, "note", "alpha:concepts/cli-spec.md", "read_context", True, "the spec", 5)
    assert r.used(cw.plain) == [{"note": "alpha:concepts/cli-spec.md", "in_set": True, "reason": "the spec"},
                                {"path": "src/x.py", "in_set": False, "reason": "first; second"}]


def test_a_status_no_reference_table_holds_cant_be_logged(cw) -> None:
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        context.log_read("alpha", context.Reader().window("alpha"), "binary", "x", "read_code", False, "r", 1)


# where_is ----------------------------------------------------------------------------------------------

def test_where_is_ranks_candidates_with_reasons(cw) -> None:
    out = context.where_is(cw.plain, "cli main")
    by = {c["path"]: c for c in out["candidates"]}
    top = out["candidates"][0]
    assert top["path"] == "src/app/main.py", out["candidates"]
    reasons = " | ".join(top["reasons"])
    assert "code: link in alpha:concepts/cli-spec.md, whose name matches" in reasons
    assert "mentioned in src/app/CONTEXT.md line 3" in reasons and "the path matches 'main'" in reasons
    assert "src/app/.env.local" not in by and "contents" not in out and len(out["candidates"]) <= 30


def test_where_is_in_reverse_lists_the_notes_that_point_at_a_path(cw) -> None:
    out = context.where_is(cw.plain, "src/app/main.py")
    assert out["mode"] == "reverse"
    assert [(n["note"], n["code"]) for n in out["notes"]] == [("alpha:concepts/cli-spec.md", "src/app/main.py")]


# D: code: links ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("path, why", [
    (".git/config", "under .git"), ("vault/x.md", "under vault/"), ("/etc/hosts", "relative"),
    ("../beta/x.py", "'..'"), ("config/.env.local", "secrets deny list"), ("src/.GIT/hooks", "under .git"),
])
def test_code_links_are_validated(cw, path, why) -> None:
    """Break 9 target: refused when proposed, and again when applied."""
    draft = ("---\ntype: concept\nstatus: draft\ncreated: '2026-11-28'\nrelated: ['[[usgs-fetcher]]']\nshared_refs: []\n"
             f"project_refs: []\nsource: claude\ncode: ['{path}']\n---\n# x\n")
    with pytest.raises(DraftInvalid) as e:
        tools.propose_note(cw.plain, "alpha", "inbox/x.md", draft, "claude", "x")
    assert why in str(e.value)
    errors, _ = tools.code_link_problems(cw.plain, "alpha", draft)
    assert errors and why in errors[0]


def test_a_code_link_that_doesnt_exist_yet_is_a_warning_and_apply_rechecks(cw, monkeypatch) -> None:
    draft = ("---\ntype: concept\nstatus: draft\ncreated: '2026-11-28'\nrelated: ['[[usgs-fetcher]]']\nshared_refs: []\n"
             "project_refs: []\nsource: claude\ncode: [src/later.py, src/app/main.py]\n---\n# x\n")
    p = tools.propose_note(cw.plain, "alpha", "inbox/x.md", draft, "claude", "x")
    assert tools.code_link_problems(cw.plain, "alpha", draft) == (
        [], ["code[0]: 'src/later.py' doesn't exist in alpha's checkout yet"])
    from daedalus.core.apply import apply

    monkeypatch.setattr(tools, "code_link_problems", lambda *a: (["code[0]: injected"], []))
    with pytest.raises(DraftInvalid, match="injected"):
        apply(cw.plain, p.id)
    assert queue.get(p.id).status == "pending", "refused before anything changed"


# Rule 8: the deny list applies to every Claude-facing read ------------------------------------------------

def test_read_tools_refuse_secrets(cw) -> None:
    """Break 7 target: a read tool on config/.env.local."""
    claude = dataclasses.replace(cw.plain, deny_secrets=True)
    with pytest.raises(PolicyError) as e:
        tools.read_code(claude, "config/.env.local")
    assert e.value.rule == 8 and "secrets deny list (.env.*)" in e.value.reason
    with pytest.raises(PolicyError):
        authorize(cw.alpha_repo / "Config" / "ID_RSA.pub", Op.READ, claude)
    assert "config/.env.local" not in tools.list_files(claude).files and ".env" not in tools.list_files(claude).files
    assert tools.read_code(cw.plain, "config/.env.local").text == "KEY=2\n", "rule 8 is Claude-facing only"
    write_note(cw.alpha, "concepts/api-secrets.md", "concept", "# feldspar\n")
    assert not any(n.rel_path == "concepts/api-secrets.md" for n in tools.list_notes(claude))
    assert not tools.search(claude, "feldspar") and tools.search(cw.plain, "feldspar")


# C4: the plan rules -----------------------------------------------------------------------------------

@pytest.fixture
def pcw(gworld):
    w = plan_world(gworld)
    git_commit_all(w.alpha_repo)  # src/mathx.py and tests/test_mathx.py exist on main
    w.plain = plain(w)
    return w


def test_plans_must_read_what_they_change(pcw) -> None:
    """Break 5 target: a task changes a file that exists on main and wasn't read in the window."""
    with pytest.raises(plans.PlanInvalid) as e:
        plans.submit(pcw.plain, "claude", "mathx", good(), BODY, daily_cap=CAP, context_used=[],
                     read_paths={"tests/test_mathx.py"})
    assert e.value.errors == ["tasks[t1].files[0]: src/mathx.py exists and hasn't been read in this session — read it "
                              "before planning"], "t2's files don't exist on main: they're the task's to create"
    ok = plans.submit(pcw.plain, "claude", "mathx", good(), BODY, daily_cap=CAP, context_used=[],
                      read_paths={"src/mathx.py", "tests/test_mathx.py"})
    assert ok.version == 1


def test_a_folder_read_whole_counts_for_its_files(pcw) -> None:
    """Break 11 target: an older plan's log has whole folders in it."""
    reader = context.Reader()
    for folder in ("src/", "tests/"):
        reader.record(pcw.plain, "code", folder, "read_context", True, None, 10)
    ok = plans.submit(pcw.plain, "claude", "mathx", good(), BODY, daily_cap=CAP, context_used=reader.used(pcw.plain),
                      read_paths=reader.read_paths(pcw.plain))
    assert ok.version == 1


def test_a_directory_in_files_needs_its_existing_files_read(pcw) -> None:
    fm = good()
    fm["tasks"][0]["files"] = ["src", "tests/test_mathx.py"]
    with pytest.raises(plans.PlanInvalid) as e:
        plans.submit(pcw.plain, "claude", "mathx", fm, BODY, daily_cap=CAP, read_paths={"tests/test_mathx.py"})
    assert "tasks[t1].files[0]: src/ exists, and 1 of its files haven't been read in this session (src/mathx.py)" \
        in e.value.errors[0]


def test_context_used_from_claude_is_refused(pcw) -> None:
    """Break 4 target: context_used is a server-set key."""
    fm = {**good(), "context_used": [{"path": "src/mathx.py", "in_set": True}]}
    with pytest.raises(plans.PlanInvalid) as e:
        plans.submit(pcw.plain, "claude", "mathx", fm, BODY, daily_cap=CAP)
    assert "frontmatter.context_used: set by the server, never by you; leave it out" in e.value.errors


def test_approval_links_the_notes_the_plan_was_built_from(pcw) -> None:
    used = [{"note": "alpha:concepts/mathx-cli-spec.md", "in_set": True},
            {"note": "alpha:decisions/cache.md", "in_set": False, "reason": "precedent"},
            {"note": "alpha:CONTEXT.md", "in_set": False, "reason": "orientation"},
            {"note": "shared:practices/red-test-first.md", "in_set": False, "reason": "how tests go"},
            {"path": "src/mathx.py", "in_set": False, "reason": "the task changes it"}]
    p = plans.submit(pcw.plain, "claude", "mathx", good(), BODY, daily_cap=CAP, context_used=used,
                     read_paths={"src/mathx.py", "tests/test_mathx.py"}).proposal
    assert plans._fm_of(queue.get(p.id).content)["context_used"] == used
    done = approve_first(pcw.plain, p.id, daily_cap=CAP)
    fm = plans._fm_of((pcw.alpha / "plans" / "mathx-v1.md").read_text())
    assert "[[decisions/cache]]" in fm["related"] and "[[concepts/mathx-cli-spec]]" not in fm["related"], \
        "the spec is linked once, by its own link"
    assert "[[CONTEXT]]" not in str(fm["related"]) and "[[practices/red-test-first]]" in fm["shared_refs"]
    assert not any("mathx.py" in link for link in fm["related"]), "code paths are never links"
    assert fm["context_used"] == used and done.commit_sha


def test_core_submit_without_a_read_log_has_no_read_rule(pcw) -> None:
    """Only daedalus-mcp has a read log; it always passes it (tests/mcp/test_context_mcp.py)."""
    assert plans.submit(pcw.plain, "claude", "mathx", good(), BODY, daily_cap=CAP).version == 1
    assert "context_used" not in plans._fm_of(queue.select()[-1].content)


# Commit 13 follow-ups: A1, the allowed commands; A2, refused reads are logged -----------------------------

def test_the_manifest_points_past_what_claude_had(cw) -> None:
    m = context.manifest(cw.plain, {("note", "alpha:concepts/cli-spec.md"), ("code", "src/app/main.py")})
    assert {"from": "alpha:concepts/cli-spec.md", "link": "[[usgs-fetcher]]", "note": "alpha:components/usgs-fetcher.md"} in m["links"]
    assert m["code_links"] == [{"from": "alpha:concepts/cli-spec.md", "code": "src/later.py", "exists": False}], "it had the other"
    assert m["context_files"] == ["alpha:CONTEXT.md", "src/app/CONTEXT.md"]


def test_the_manifest_and_plan_status_list_exactly_the_daedalus_toml_commands(pcw) -> None:
    write_raw(pcw.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest", "ruff", "mypy"]\n')
    out = context.manifest(pcw.plain, set())
    assert out["allowed_commands"]["programs"] == ["pytest", "ruff", "mypy"]
    assert "sandbox refuses" in out["allowed_commands"]["note"]
    p = plans.submit(pcw.plain, "claude", "mathx", good(), BODY, daily_cap=CAP).proposal
    assert plans.status(pcw.plain, p.id)["allowed_commands"]["programs"] == ["pytest", "ruff", "mypy"]
    (pcw.alpha_repo / "daedalus.toml").unlink()
    none = context.allowed_commands(pcw.plain)
    assert none["programs"] == [] and "doesn't exist" in none["problem"]


def claude_reads(w):
    """daedalus-mcp's read tools, as the server calls them: Claude's session (rule 8 on) and one Reader."""
    from daedalus import toolset

    return dataclasses.replace(w.plain, deny_secrets=True), context.Reader(), toolset


def test_a_refused_secrets_read_is_logged(cw) -> None:
    """A2 bite target (skip the logging)."""
    claude, r, toolset = claude_reads(cw)
    with pytest.raises(PolicyError):
        toolset.read_code(claude, "config/.env.local", reason="I want the key", reader=r)
    with pytest.raises(ContextError):
        toolset.read_code(claude, "src/app/main.py", reader=r)  # no reason
    with pytest.raises(PolicyError):
        toolset.read_note(claude, "alpha:.obsidian/app.json", reason="settings", reader=r)
    got = [(x.tool, x.kind, x.target, x.refusal.split(":")[0], x.reason)
           for x in context.reads("alpha", r.window("alpha"), refused=True)]
    assert got == [("read_code", "code", "config/.env.local", "Refused by rule 8", "I want the key"),
                   ("read_code", "code", "src/app/main.py", "this read needs a reason", None),
                   ("read_note", "note", "alpha:.obsidian/app.json", "Refused by rule 4", "settings")]
    first = r.refused(claude)[0]
    assert {k: v for k, v in first.items() if k != "refusal"} == {"path": "config/.env.local", "tool": "read_code",
                                                                  "reason": "I want the key"}
    assert first["refusal"].startswith("Refused by rule 8: '.env.local' matches the secrets deny list (.env.*)"), \
        "the refusal is logged exactly as Claude got it"


def test_refused_reads_record_no_size(cw) -> None:
    """A2 bite target (store the content length): a refusal records no content and no size."""
    import sqlite3

    claude, r, toolset = claude_reads(cw)
    for path in ("config/.env.local", "keys/server.pem"):
        with pytest.raises(PolicyError):
            toolset.read_code(claude, path, reason="r", reader=r)
    with pytest.raises(ContextError):
        toolset.read_code(claude, "src/app/main.py", reader=r)
    with closing(sqlite3.connect(queue.queue_path())) as con:
        rows = con.execute("SELECT chars, refusal FROM context_reads WHERE refused = 1").fetchall()
    assert [c for c, _ in rows] == [0, 0, 0], "a refused read has no size"
    assert not any("KEY=2" in why or "BEGIN" in why or "return 1" in why for _, why in rows), "and no content"


def test_refused_reads_never_count_toward_the_budget_context_used_or_the_plan_rule(pcw) -> None:
    write_raw(pcw.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest"]\n\n[context]\nexploration_budget = 1\n')
    write_raw(pcw.alpha_repo, ".env", "K=1\n")
    claude, r, toolset = claude_reads(pcw)
    with pytest.raises(ContextError):
        toolset.read_code(claude, "src/mathx.py", reader=r)
    with pytest.raises(PolicyError):
        toolset.read_code(claude, ".env", reason="r", reader=r)
    assert r.used(claude) == [] and r.read_paths(claude) == set()
    assert context.outside_totals("alpha", r.window("alpha")) == []
    assert context.budget_warning(claude, r.window("alpha")) is None
    with pytest.raises(plans.PlanInvalid, match="src/mathx.py exists and hasn't been read"):
        plans.submit(claude, "claude", "mathx", good(), BODY, daily_cap=CAP,
                     **toolset._reads(claude, r))
    out = toolset.read_code(claude, "tests/test_mathx.py", reason="the red test", reader=r)
    assert next(iter(out)) == "warning", "the first read that happened is the one past the budget"


def test_a_plan_records_the_refused_reads_apart_from_context_used(pcw) -> None:
    claude, r, toolset = claude_reads(pcw)
    write_raw(pcw.alpha_repo, ".env", "K=1\n")
    with pytest.raises(PolicyError):
        toolset.read_code(claude, ".env", reason="config", reader=r)
    for path in ("src/mathx.py", "tests/test_mathx.py"):
        toolset.read_code(claude, path, reason="t1 changes it", reader=r)
    p = plans.submit(claude, "claude", "mathx", good(), BODY, daily_cap=CAP, **toolset._reads(claude, r))
    fm = plans._fm_of(p.proposal.content)
    assert [u["path"] for u in fm["context_used"]] == ["src/mathx.py", "tests/test_mathx.py"]
    assert fm["refused_reads"] == [{"path": ".env", "tool": "read_code", "reason": "config",
                                    "refusal": fm["refused_reads"][0]["refusal"]}]
    assert fm["refused_reads"][0]["refusal"].startswith("Refused by rule 8")
    with pytest.raises(plans.PlanInvalid, match="refused_reads: set by the server"):
        plans.submit(claude, "claude", "other", {**good(), "refused_reads": []}, BODY, daily_cap=CAP)
