"""Context sets (commit 13): entries and their checks, the store, read_context, read windows, the budget,
where_is, code: links, the secrets deny list (rule 8), and the plan rules that rest on the read log."""

from __future__ import annotations

import dataclasses
from contextlib import closing

import pytest
from conftest import git_commit_all, write_note, write_raw
from test_plans import BODY, CAP, good, plan_world

from daedalus.core import context, plans, queue, tools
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


def names(entries):
    return [(e.kind, e.path) for e in entries]


# B1: entries, checked when added -----------------------------------------------------------------------

def test_a_note_by_stem_or_path_and_code_by_file_or_folder(cw) -> None:
    ch = context.add(cw.plain, ["cli-spec", "concepts/cli-spec", "src/app", "tests/test_main.py",
                                "shared:practices/red-test-first.md"])
    assert len(ch.added) == 4, "the same note twice in one call is added once"
    assert names(ch.active.entries) == [("note", "alpha:concepts/cli-spec.md"),
                                        ("note", "shared:practices/red-test-first.md"),
                                        ("code", "src/app/"), ("code", "tests/test_main.py")], "notes, then code"
    assert [e.path for e in context.add(cw.plain, ["alpha:concepts/cli-spec.md"]).already] == \
        ["alpha:concepts/cli-spec.md"]
    assert ch.skipped == [{"path": "src/app/.env.local",
                           "why": "'.env.local' matches the secrets deny list (.env.*)"}], "listed, not added"


def test_ambiguous_missing_and_off_limits_entries_are_refused_and_nothing_is_added(cw) -> None:
    write_note(cw.alpha, "decisions/cli-spec.md", "decision", "# Another cli-spec\n")
    with pytest.raises(ContextError) as e:
        context.add(cw.plain, ["tests/test_main.py", "cli-spec", "nope.py", "vault/concepts/cli-spec.md",
                               ".git/config", "../beta/vault/AGENTS.md"])
    text = str(e.value)
    assert "nothing was added" in text and "is ambiguous" in text
    assert "'nope.py' matches no note in scope and no file in alpha's checkout" in text
    assert "under the checkout's vault/: vault notes go in as notes (e.g. concepts/cli-spec)" in text
    assert "refused by rule 4" in text and "escapes the checkout with '..'" in text
    assert context.active("alpha").entries == (), "all or nothing"


def test_context_add_refuses_secrets(cw) -> None:
    """Break 7 target: `/context add .env` is refused (the deny list, rule 8)."""
    for raw in (".env", "config/.env.local", "keys/server.pem", "KEYS/SERVER.PEM"):
        with pytest.raises(ContextError, match="secrets deny list"):
            context.add(cw.plain, [raw])
    write_note(cw.alpha, "concepts/api-secrets.md", "concept", "# where the secrets live\n")
    with pytest.raises(ContextError, match="no note|secrets deny list"):
        context.add(cw.plain, ["api-secrets"])
    with pytest.raises(ContextError, match="secrets deny list"):
        context.add(cw.plain, ["alpha:concepts/api-secrets.md"])
    assert context.active("alpha").entries == ()


def test_with_code_adds_a_notes_code_paths_and_lists_the_rest(cw) -> None:
    ch = context.add(cw.plain, ["cli-spec"], with_code=True)
    assert names(ch.active.entries) == [("note", "alpha:concepts/cli-spec.md"), ("code", "src/app/main.py")]
    assert [s["path"] for s in ch.skipped] == ["src/later.py"] and "doesn't exist" in ch.skipped[0]["why"]


def test_remove_clear_save_use_list(cw) -> None:
    context.add(cw.plain, ["cli-spec", "tests/test_main.py"])
    st, replaced = context.save("alpha", "cli")
    assert (st.name, replaced) == ("cli", False)
    ch = context.remove(cw.plain, ["cli-spec", "not-there"])
    assert names(ch.removed) == [("note", "alpha:concepts/cli-spec.md")] and ch.missing == ["not-there"]
    assert names(context.active("alpha").entries) == [("code", "tests/test_main.py")]
    context.clear("alpha")
    assert context.active("alpha").entries == ()
    assert names(context.use("alpha", "cli").entries) == [("note", "alpha:concepts/cli-spec.md"),
                                                          ("code", "tests/test_main.py")]
    assert [n for n, _, _ in context.saved("alpha")] == ["cli"] and context.saved("beta") == []
    with pytest.raises(ContextError, match="no saved set 'nah'"):
        context.use("alpha", "nah")
    with pytest.raises(ContextError, match="set name"):
        context.save("alpha", "../x")
    assert context.active("beta").entries == (), "one active set per project"


def test_sizes_count_characters_and_approximate_tokens(cw) -> None:
    context.add(cw.plain, ["src/app", "tests/test_main.py"])
    sizes, skipped = context.sizes(cw.plain, context.active("alpha").entries)
    by = {s.entry.path: s for s in sizes}
    app = sum(len((cw.alpha_repo / p).read_text()) for p in ("src/app/CONTEXT.md", "src/app/main.py", "src/app/util.py"))
    assert (by["src/app/"].chars, by["src/app/"].files) == (app, 3)
    assert context.tokens(4000) == 1000 and [s["path"] for s in skipped] == ["src/app/.env.local"]


# C1: read_context ------------------------------------------------------------------------------------

def test_read_context_returns_the_set_in_order_with_headers_and_opens_a_window(cw) -> None:
    context.add(cw.plain, ["tests/test_main.py", "src/app", "cli-spec"])
    reader = context.Reader()
    before = reader.window("alpha")
    out = context.read_context(cw.plain, reader)
    assert out["window"] != before and reader.window("alpha") == out["window"], "a new window"
    assert [e["path"] for e in out["entries"]] == ["alpha:concepts/cli-spec.md", "src/app/CONTEXT.md",
                                                   "src/app/main.py", "src/app/util.py", "tests/test_main.py"]
    text = out["contents"]
    assert text.index("===== note alpha:concepts/cli-spec.md") < text.index("===== code src/app/main.py")
    assert "hunter2" not in text and out["skipped"][0]["path"] == "src/app/.env.local"
    m = out["manifest"]
    assert {"from": "alpha:concepts/cli-spec.md", "link": "[[usgs-fetcher]]",
            "note": "alpha:components/usgs-fetcher.md"} in m["links"]
    assert {"from": "alpha:concepts/cli-spec.md", "code": "src/later.py", "exists": False} in m["code_links"]
    assert not any(c["code"] == "src/app/main.py" for c in m["code_links"]), "in the set via src/app/"
    assert m["context_files"] == ["alpha:CONTEXT.md", "src/app/CONTEXT.md"]
    logged = context.reads("alpha", out["window"])
    assert [r.target for r in logged] == ["alpha:concepts/cli-spec.md", "src/app/", "tests/test_main.py"], \
        "a directory returned whole is one read of the directory"
    assert all(r.in_set and r.tool == "read_context" for r in logged)


def test_read_context_never_cuts_silently(cw) -> None:
    """Break 8 target: over the cap, a file is omitted whole and listed by name, never cut."""
    write_raw(cw.alpha_repo, "big/a.txt", "a" * 60_000)
    write_raw(cw.alpha_repo, "big/b.txt", "b" * 60_000)
    write_raw(cw.alpha_repo, "big/c.txt", "c" * 100)
    git_commit_all(cw.alpha_repo)
    context.add(cw.plain, ["big"])
    out = context.read_context(cw.plain, context.Reader())
    assert out["total_chars"] <= context.HARD_CAP
    assert [o["path"] for o in out["omitted"]] == ["big/b.txt"] and out["omitted"][0]["chars"] == 60_000
    assert "a" * 60_000 in out["contents"] and "c" * 100 in out["contents"] and "bbb" not in out["contents"]
    assert [e["path"] for e in out["entries"]] == ["big/a.txt", "big/c.txt"]
    assert "omitted whole, never cut" in out["omitted_note"]
    assert [r.target for r in context.reads("alpha", out["window"])] == ["big/a.txt", "big/c.txt"], \
        "omitted isn't read, so the folder isn't logged as read whole"


def test_an_empty_set_still_opens_a_window_and_says_how_to_fill_it(cw) -> None:
    out = context.read_context(cw.plain, context.Reader())
    assert out["entries"] == [] and "/context add" in out["note"] and "Mohamed" in out["note"]


# C3: the boundary, the log, windows, the budget --------------------------------------------------------

def test_an_outside_read_needs_a_reason(cw) -> None:
    """Break 1 target."""
    context.add(cw.plain, ["tests/test_main.py"])
    r = context.Reader()
    assert r.check(cw.plain, "code", "tests/test_main.py", None) is True
    for reason in (None, "", "   "):
        with pytest.raises(ContextError, match="an outside read needs a reason"):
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
    assert r.record(cw.plain, "code", "inside.py", "read_code", True, None, 500) is None, "in-set reads never count"
    warning = r.record(cw.plain, "code", "b.py", "read_code", False, "two", 70)
    assert warning.startswith("Exploration budget passed: 130 characters read outside alpha's context set")
    assert "Read most: b.py (70 chars), a.py (60 chars)" in warning and "Ask Mohamed in chat" in warning
    assert r.record(cw.plain, "code", "a.py", "read_code", False, "again", 5).startswith("Exploration budget passed")


def test_context_used_merges_each_target_and_its_reasons(cw) -> None:
    r = context.Reader()
    r.record(cw.plain, "code", "src/x.py", "read_code", False, "first", 10)
    r.record(cw.plain, "code", "src/x.py", "read_code", False, "second", 10)
    r.record(cw.plain, "note", "alpha:concepts/cli-spec.md", "read_context", True, None, 5)
    assert r.used(cw.plain) == [{"note": "alpha:concepts/cli-spec.md", "in_set": True},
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
        plans.submit(pcw.plain, "claude", "mathx", good(), BODY, session_cap_usd=CAP, context_used=[],
                     read_paths={"tests/test_mathx.py"})
    assert e.value.errors == ["tasks[t1].files[0]: src/mathx.py exists and hasn't been read in this session — read it "
                              "before planning"], "t2's files don't exist on main: they're the task's to create"
    ok = plans.submit(pcw.plain, "claude", "mathx", good(), BODY, session_cap_usd=CAP, context_used=[],
                      read_paths={"src/mathx.py", "tests/test_mathx.py"})
    assert ok.version == 1


def test_a_directory_entry_counts_for_its_files(pcw) -> None:
    """Break 11 target: a task changes a file under an in-set directory, read by read_context."""
    context.add(pcw.plain, ["src", "tests"])
    reader = context.Reader()
    context.read_context(pcw.plain, reader)
    ok = plans.submit(pcw.plain, "claude", "mathx", good(), BODY, session_cap_usd=CAP, context_used=reader.used(pcw.plain),
                      read_paths=reader.read_paths(pcw.plain))
    assert ok.version == 1


def test_a_directory_in_files_needs_its_existing_files_read(pcw) -> None:
    fm = good()
    fm["tasks"][0]["files"] = ["src", "tests/test_mathx.py"]
    with pytest.raises(plans.PlanInvalid) as e:
        plans.submit(pcw.plain, "claude", "mathx", fm, BODY, session_cap_usd=CAP, read_paths={"tests/test_mathx.py"})
    assert "tasks[t1].files[0]: src/ exists, and 1 of its files haven't been read in this session (src/mathx.py)" \
        in e.value.errors[0]


def test_context_used_from_claude_is_refused(pcw) -> None:
    """Break 4 target: context_used is a server-set key."""
    fm = {**good(), "context_used": [{"path": "src/mathx.py", "in_set": True}]}
    with pytest.raises(plans.PlanInvalid) as e:
        plans.submit(pcw.plain, "claude", "mathx", fm, BODY, session_cap_usd=CAP)
    assert "frontmatter.context_used: set by the server, never by you; leave it out" in e.value.errors


def test_approval_links_the_notes_the_plan_was_built_from(pcw) -> None:
    used = [{"note": "alpha:concepts/mathx-cli-spec.md", "in_set": True},
            {"note": "alpha:decisions/cache.md", "in_set": False, "reason": "precedent"},
            {"note": "alpha:CONTEXT.md", "in_set": False, "reason": "orientation"},
            {"note": "shared:practices/red-test-first.md", "in_set": False, "reason": "how tests go"},
            {"path": "src/mathx.py", "in_set": False, "reason": "the task changes it"}]
    p = plans.submit(pcw.plain, "claude", "mathx", good(), BODY, session_cap_usd=CAP, context_used=used,
                     read_paths={"src/mathx.py", "tests/test_mathx.py"}).proposal
    assert plans._fm_of(queue.get(p.id).content)["context_used"] == used
    done = plans.approve_plan(pcw.plain, p.id, session_cap_usd=CAP)
    fm = plans._fm_of((pcw.alpha / "plans" / "mathx-v1.md").read_text())
    assert "[[decisions/cache]]" in fm["related"] and "[[concepts/mathx-cli-spec]]" not in fm["related"], \
        "the spec is linked once, by its own link"
    assert "[[CONTEXT]]" not in str(fm["related"]) and "[[practices/red-test-first]]" in fm["shared_refs"]
    assert not any("mathx.py" in link for link in fm["related"]), "code paths are never links"
    assert fm["context_used"] == used and done.commit_sha


def test_core_submit_without_a_read_log_has_no_read_rule(pcw) -> None:
    """Only daedalus-mcp has a read log; it always passes it (tests/mcp/test_context_mcp.py)."""
    assert plans.submit(pcw.plain, "claude", "mathx", good(), BODY, session_cap_usd=CAP).version == 1
    assert "context_used" not in plans._fm_of(queue.select()[-1].content)


# Commit 13 follow-ups: A1, the allowed commands; A2, refused reads are logged -----------------------------

def test_the_manifest_and_plan_status_list_exactly_the_daedalus_toml_commands(pcw) -> None:
    write_raw(pcw.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest", "ruff", "mypy"]\n')
    out = context.read_context(pcw.plain, context.Reader())
    assert out["manifest"]["allowed_commands"]["programs"] == ["pytest", "ruff", "mypy"]
    assert "sandbox refuses" in out["manifest"]["allowed_commands"]["note"]
    p = plans.submit(pcw.plain, "claude", "mathx", good(), BODY, session_cap_usd=CAP).proposal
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
                   ("read_code", "code", "src/app/main.py", "an outside read needs a reason", None),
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
        plans.submit(claude, "claude", "mathx", good(), BODY, session_cap_usd=CAP,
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
    p = plans.submit(claude, "claude", "mathx", good(), BODY, session_cap_usd=CAP, **toolset._reads(claude, r))
    fm = plans._fm_of(p.proposal.content)
    assert [u["path"] for u in fm["context_used"]] == ["src/mathx.py", "tests/test_mathx.py"]
    assert fm["refused_reads"] == [{"path": ".env", "tool": "read_code", "reason": "config",
                                    "refusal": fm["refused_reads"][0]["refusal"]}]
    assert fm["refused_reads"][0]["refusal"].startswith("Refused by rule 8")
    with pytest.raises(plans.PlanInvalid, match="refused_reads: set by the server"):
        plans.submit(claude, "claude", "other", {**good(), "refused_reads": []}, BODY, session_cap_usd=CAP)
