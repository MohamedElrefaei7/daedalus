"""The panels (commit 14b): the context tree and set, Claude's reads, and the watcher that brings in what other
processes change. ★ Every panel action is a slash command through the one registry: a spy on the registry sees each
one, and the change happens only through it."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from core_conftest import git_commit_all, write_note, write_raw
from fakes import reply_chunks
from web_helpers import (TOKEN, action, client, idle_after_job, make_server, spy_registry, tab, text_of, until)

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
sys.path.insert(0, str(Path(__file__).parents[1] / "terminal"))

from daedalus.app import panels  # noqa: E402
from daedalus.core import context  # noqa: E402
from daedalus.core.session import Session  # noqa: E402

BEARER = {"authorization": f"Bearer {TOKEN}"}


def code_world(w):
    """alpha's checkout with a package to check and uncheck, a secret, an untracked file and an ignored one."""
    repo = w.alpha_repo
    write_raw(repo, "src/scratch2/__init__.py", "")
    write_raw(repo, "src/scratch2/mathx.py", "def add(a, b):\n    return a + b\n")
    write_raw(repo, "src/scratch2/util/a.py", "A = 1\n")
    write_raw(repo, "src/scratch2/util/b.py", "B = 2\n")
    write_raw(repo, "src/top.py", "TOP = 1\n")
    write_raw(repo, "config/.env", "TOKEN=hunter2\n")
    write_raw(repo, "config/settings.py", "DEBUG = False\n")
    write_raw(repo, ".gitignore", "*.log\n")
    write_note(w.alpha, "concepts/mathx-cli-spec.md", "concept", "# mathx CLI spec\n", related=["[[usgs-fetcher]]"],
               code=["src/scratch2/mathx.py"])
    git_commit_all(repo)
    write_raw(repo, "src/scratch2/new.py", "NEW = 1\n")  # untracked, not ignored
    write_raw(repo, "debug.log", "noise\n")  # ignored
    return w


def by_path(listing: dict) -> dict[str, dict]:
    return {c["path"]: c for c in listing["children"]}


# B1: the tree ---------------------------------------------------------------------------------------------

def test_the_tree_lists_the_vault_the_checkout_and_the_shared_vault(gworld, fake) -> None:
    code_world(gworld)
    srv = make_server(gworld, fake)
    with client(srv) as c:
        top = by_path(c.get("/api/tree?root=code", headers=BEARER).json())
        pkg = by_path(c.get("/api/tree?root=code&dir=src/scratch2", headers=BEARER).json())
        vault = by_path(c.get("/api/tree?root=vault&dir=concepts", headers=BEARER).json())
        shared = by_path(c.get("/api/tree?root=shared&dir=practices", headers=BEARER).json())
        assert c.get("/api/tree?root=code").status_code == 401, "the tree needs the token"
    assert "src/" in top and "config/" in top and "debug.log" not in top, "ignored files aren't listed"
    assert not {p.rstrip("/") for p in top} & {"vault", ".git", ".obsidian"}, f"never .git, .obsidian or vault/: {sorted(top)}"
    assert pkg["src/scratch2/mathx.py"]["tracked"] and not pkg["src/scratch2/new.py"]["tracked"]
    assert pkg["src/scratch2/util/"]["kind"] == "dir" and pkg["src/scratch2/util/"]["files"] == 2
    mathx = pkg["src/scratch2/mathx.py"]
    assert mathx["tokens"] == round(mathx["chars"] / 4) and mathx["checkable"]
    spec = vault["alpha:concepts/mathx-cli-spec.md"]
    assert spec["kind"] == "note" and spec["code"] == [{"path": "src/scratch2/mathx.py", "exists": True}]
    practice = shared["shared:practices/red-test-first.md"]
    assert not practice["checkable"] and "always in scope" in practice["why"], "the shared vault is read-only"


def test_secrets_are_visible_but_cant_be_checked(gworld, fake) -> None:
    """Break 2 target: the tree shows .env greyed with the reason; the server refuses it anyway."""
    code_world(gworld)
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        listing = by_path(c.get("/api/tree?root=code&dir=config", headers=BEARER).json())
        env = listing["config/.env"]
        assert env["checkable"] is False and "secrets deny list" in env["why"]
        assert listing["config/settings.py"]["checkable"] is True
        done = action(ws, "context_add", {"paths": ["config/.env"]})
    assert done["ok"] is False and "refused by rule 8" in text_of([{"type": "notice", "html": done["html"]}])
    assert context.active("alpha").entries == ()


# Every action through the registry ------------------------------------------------------------------------

def test_each_panel_action_runs_its_command_through_the_registry(gworld, fake) -> None:
    """Break 1 target: the spy sees every action as its slash command; nothing changes without it."""
    code_world(gworld)
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        steps = [
            ("context_add", {"paths": ["src/scratch2/", "concepts/mathx-cli-spec"]},
             ("/context", "add src/scratch2/ concepts/mathx-cli-spec")),
            ("context_add", {"paths": ["alpha:concepts/mathx-cli-spec.md"], "with_code": True},
             ("/context", "add alpha:concepts/mathx-cli-spec.md --with-code")),
            ("context_save", {"name": "cli"}, ("/context", "save cli")),
            ("context_rm", {"paths": ["src/scratch2/__init__.py"]}, ("/context", "rm src/scratch2/__init__.py")),
            ("context_use", {"name": "cli"}, ("/context", "use cli")),
            ("context_clear", {}, ("/context", "clear")),
        ]
        for n, (name, args, expected) in enumerate(steps):
            before = len(calls)
            done = action(ws, name, args, aid=f"a{n}")
            assert done["ok"], (name, done["html"])
            assert calls[before:] == [expected], (name, calls[before:])
            if name == "context_save":
                assert [s for s, _, _ in context.saved("alpha")] == ["cli"]
            if name == "context_rm":
                paths = [e.path for e in context.active("alpha").entries]
                assert "src/scratch2/" not in paths and "src/scratch2/mathx.py" in paths
            if name == "context_use":
                assert "src/scratch2/" in [e.path for e in context.active("alpha").entries]
        assert context.active("alpha").entries == ()
        # A hand-made action that isn't one of the panel's runs nothing.
        bad = action(ws, "apply", {"id": "x"}, aid="b1")
        assert bad["ok"] is False and "no panel action 'apply'" in text_of([{"type": "notice", "html": bad["html"]}])
        flag = action(ws, "context_add", {"paths": ["--with-code"]}, aid="b2")
        assert flag["ok"] is False
        assert calls[-1] == ("/context", "clear"), "refused actions reached no command"
        # Commit 16b: the picker's change is applied by the command layer, and so is its Undo.
        fake.responses.append(reply_chunks("The spec.", tool_calls=[{"name": "propose_context", "args": {"changes": [
            {"op": "add", "entry": "mathx-cli-spec", "reason": "what the CLI must do"}]}}]))
        before = len(calls)
        ws.send_json({"v": 1, "type": "picker_ask", "id": "k1", "text": "the CLI spec"})
        done = until(ws, lambda m: m["type"] == "picker_done", timeout=20)
        until(ws, lambda m: m["type"] == "status" and m["busy"] is False, timeout=20)
        assert calls[before:] == [("/context", f"pick {done['pick']}")]
        assert [e.path for e in context.active("alpha").entries] == ["alpha:concepts/mathx-cli-spec.md"]
        undo = action(ws, "context_undo", {"id": done["pick"]}, aid="u1")
        assert undo["ok"] and calls[before + 1:] == [("/context", f"undo {done['pick']}")]
        assert context.active("alpha").entries == ()
        bad = action(ws, "context_pick", {"id": done["pick"], "anyway": "yes"}, aid="u2")
        assert bad["ok"] is False and len(calls) == before + 2


# B2: unchecking inside a checked folder ---------------------------------------------------------------------

def test_unchecking_one_file_of_a_checked_folder_keeps_every_sibling(gworld, fake) -> None:
    """Break 11 target (the server side): one command, and the set stands for exactly the old files minus it."""
    code_world(gworld)
    s = gworld.session
    context.add(s, ["src/scratch2/", "src/top.py"])
    before = context.covered_files(s, context.active("alpha").entries)
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        done = action(ws, "context_rm", {"paths": ["src/scratch2/__init__.py"]})
    assert done["ok"], done["html"]
    entries = sorted(e.path for e in context.active("alpha").entries)
    assert entries == ["src/scratch2/mathx.py", "src/scratch2/util/", "src/top.py"]
    after = context.covered_files(s, context.active("alpha").entries)
    assert after == before - {"src/scratch2/__init__.py"}
    # Two levels down: each level is expanded, and only the one file leaves.
    context.clear("alpha")
    context.add(s, ["src/"])
    before = context.covered_files(s, context.active("alpha").entries)
    changed = context.remove(s, ["src/scratch2/util/a.py"])
    assert sorted(e.path for e in changed.active.entries) == [
        "src/scratch2/__init__.py", "src/scratch2/mathx.py", "src/scratch2/util/b.py", "src/top.py"]
    assert context.covered_files(s, changed.active.entries) == before - {"src/scratch2/util/a.py"}
    assert changed.expanded == ["src/scratch2/util/a.py"]
    # A folder inside a checked folder.
    context.clear("alpha")
    context.add(s, ["src/"])
    changed = context.remove(s, ["src/scratch2/"])
    assert [e.path for e in changed.active.entries] == ["src/top.py"]


def test_the_set_and_its_footer(gworld, fake) -> None:
    code_world(gworld)
    (gworld.alpha_repo / "daedalus.toml").write_text("[context]\ncontext_soft_cap = 40\n")
    context.add(gworld.session, ["src/scratch2/mathx.py", "concepts/mathx-cli-spec"])
    context.save("alpha", "cli")
    srv = make_server(gworld, fake)
    with client(srv) as c:
        view = c.get("/api/context", headers=BEARER).json()
    assert [e["path"] for e in view["entries"]] == ["alpha:concepts/mathx-cli-spec.md", "src/scratch2/mathx.py"]
    assert view["total_tokens"] == round(view["total_chars"] / 4) and view["soft_cap"] == 40 and view["over"]
    assert view["name"] == "cli" and view["saved"] == [{"name": "cli", "entries": 2, "updated": view["saved"][0]["updated"],
                                                         "active": True}]


# B3: the Reads tab ------------------------------------------------------------------------------------------

def claude_read(w, reads):
    reader = context.Reader()
    s = Session(w.registry, "alpha", ("beta",))
    for kind, target, inside, reason, chars in reads:
        reader.record(s, kind, target, "read_note" if kind == "note" else "read_code", inside, reason, chars)
    return reader


def test_the_reads_tab_shows_the_log_groups_and_adopts(gworld, fake) -> None:
    code_world(gworld)
    context.add(gworld.session, ["src/top.py"])
    reader = claude_read(gworld, [("code", "src/top.py", True, None, 8),
                                  ("code", "src/scratch2/mathx.py", False, "the spec's code: link", 30)])
    context.log_refused("alpha", reader.window("alpha"), "code", "config/.env", "read_code", False,
                        "want the token", "refused by rule 8: secrets")
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        r = c.get("/api/reads", headers=BEARER).json()
        assert [x["target"] for x in r["refused"]] == ["config/.env"] and r["refused"][0]["reason"] == "want the token"
        (outside,) = r["outside"]
        assert outside["target"] == "src/scratch2/mathx.py" and outside["reasons"] == ["the spec's code: link"]
        assert outside["in_set_now"] is False and [g["target"] for g in r["inside"]] == ["src/top.py"]
        done = action(ws, "context_add", {"paths": ["src/scratch2/mathx.py"]})  # the Adopt button
        assert done["ok"]
        assert c.get("/api/reads", headers=BEARER).json()["outside"][0]["in_set_now"] is True


# B4: changes from other processes ---------------------------------------------------------------------------

def test_reads_from_other_processes_reach_the_panel(gworld, fake) -> None:
    """Break 10 target: daedalus-mcp writes context_reads from another process; the watcher notices."""
    code_world(gworld)
    srv = make_server(gworld, fake, watch_interval=0.05)
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.3)  # the watcher's first look
        claude_read(gworld, [("code", "src/top.py", False, "looking around", 8)])  # its own connection
        changed = until(ws, "reads_changed", timeout=5)
        assert changed["project"] == "alpha"
        context.add(gworld.session, ["src/top.py"])  # what the REPL would do
        assert until(ws, "context_changed", timeout=5)["project"] == "alpha"


def test_plans_from_claude_reach_the_panel(gworld, fake) -> None:
    from test_plans import BODY, good, plan_world

    from daedalus.core import plans

    plan_world(gworld)
    srv = make_server(gworld, fake, watch_interval=0.05)
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.3)
        v1 = plans.submit(gworld.session, "claude", "mathx", good(), BODY, session_cap_usd=1.0).proposal
        m = until(ws, "plans_changed", timeout=5)
        assert m["pending"] == [v1.id]


def test_a_command_from_the_chat_updates_the_panel_at_once(gworld, fake) -> None:
    code_world(gworld)
    srv = make_server(gworld, fake, watch_interval=3600)  # no watcher: the job's own check sends it
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.2)
        ws.send_json({"v": 1, "type": "command", "line": "/context add src/top.py"})
        seen: list = []
        idle_after_job(ws, seen)
        assert any(m["type"] == "context_changed" for m in seen) or until(ws, "context_changed", timeout=5)


def test_panel_reads_never_change_anything(gworld, fake) -> None:
    code_world(gworld)
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    before = gworld.snapshot()
    with client(srv) as c:
        for path in ("/api/tree?root=code", "/api/tree?root=vault", "/api/context", "/api/reads", "/api/plan_cards"):
            assert c.get(path, headers=BEARER).status_code == 200, path
        assert c.get("/api/tree?root=code&dir=../../etc", headers=BEARER).status_code == 404
        assert c.get("/api/tree?root=nope", headers=BEARER).status_code == 404
    after = gworld.snapshot()
    assert calls == [] and after["digests"] == before["digests"] and after["heads"] == before["heads"]
    assert panels.ROOTS == ("vault", "code", "shared")
