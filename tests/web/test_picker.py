"""The Context tab's prompt bar (commit 16b): "What should Claude see?" DeepSeek looks with read tools only, proposes
changes with reasons, and the server applies them through the command layer, with Undo and the soft cap."""

from __future__ import annotations

from core_conftest import write_raw
from fakes import reply_chunks
from test_panels import code_world
from web_helpers import TOKEN, action, client, make_server, tab, until

from daedalus.app import picker
from daedalus.core import context
from daedalus.core.session import Session
from daedalus.terminal import agent, ledger

BEARER = {"authorization": f"Bearer {TOKEN}"}


def ch(op, entry, reason):
    return {"op": op, "entry": entry, "reason": reason}


def propose(*changes, cid="p0"):
    return {"name": "propose_context", "args": {"changes": list(changes)}, "id": cid}


def pick_turn(fake, *calls_per_reply, reply="Done: the CLI and its spec."):
    """DeepSeek's replies for one request: each item a list of tool calls; the last ends with ``reply`` if no pick."""
    for n, calls in enumerate(calls_per_reply):
        last = n == len(calls_per_reply) - 1
        fake.responses.append(reply_chunks(reply if last else "", tool_calls=calls or None))


def ask(ws, text, rid="r1"):
    ws.send_json({"v": 1, "type": "picker_ask", "id": rid, "text": text})
    seen: list[dict] = []
    done = until(ws, lambda m: m["type"] == "picker_done" and m["id"] == rid, timeout=20, seen=seen)
    until(ws, lambda m: m["type"] == "status" and m["busy"] is False, timeout=20, seen=seen)  # the job is over
    return done, seen


def picks(c):
    return c.get("/api/picks", headers=BEARER).json()


def seeded(w):
    """A set with an entry, a saved name and a reason, so Undo has something exact to restore."""
    s = Session(w.registry, "alpha", ("beta",))
    context.add(s, ["src/top.py", "src/scratch2/util/"])
    context.save("alpha", "base")
    pk = context.propose_pick(s, "seed", "", [{"op": "add", "kind": "code", "path": "src/scratch2/__init__.py",
                                              "reason": "the package's init"}])
    context.apply_pick(s, pk.id)
    return context.snapshot("alpha")


def test_a_pick_applies_at_once_with_its_reasons_and_undo_restores_the_exact_set(gworld, fake) -> None:
    """Break 3 target: Undo puts back the set exactly: entries in their order, the saved-set name, every reason."""
    code_world(gworld)
    before = seeded(gworld)
    assert before["name"] == "base" and len(before["reasons"]) == 1
    pick_turn(fake, [{"name": "where_is", "args": {"query": "mathx"}, "id": "w"}],
              [propose(ch("add", "src/scratch2/mathx.py", "the CLI's code"),
                       ch("add", "mathx-cli-spec", "what the CLI must do"),
                       ch("remove", "src/top.py", "unrelated to the CLI"))])
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        done, seen = ask(ws, "Claude is planning the mathx CLI")
        view = c.get("/api/context", headers=BEARER).json()
        r = picks(c)
        assert done["ok"] and done["pick"] == r["picks"][0]["id"] and done["text"] == "Done: the CLI and its spec."
        pk = r["picks"][0]
        assert pk["status"] == "applied" and pk["request"] == "Claude is planning the mathx CLI"
        assert [(x["op"], x["path"]) for x in pk["changes"]] == [
            ("add", "src/scratch2/mathx.py"), ("add", "alpha:concepts/mathx-cli-spec.md"), ("remove", "src/top.py")]
        why = {e["path"]: e["reason"] for e in view["entries"]}
        assert why["src/scratch2/mathx.py"] == "the CLI's code" and why["src/scratch2/__init__.py"] == "the package's init"
        assert "src/top.py" not in why and why["src/scratch2/util/"] is None
        undone = action(ws, "context_undo", {"id": pk["id"]})
        assert undone["ok"], undone["html"]
    assert context.snapshot("alpha") == before, "Undo restores the exact previous set"
    assert context.get_pick(pk["id"]).status == "undone"
    assert not [m for m in seen if m["type"] in ("token", "message_done", "tool_call", "card")], "nothing in the chat"
    assert [m["label"] for m in seen if m["type"] == "picker_progress"] == ["→ where_is", "→ propose_context"]


def test_undo_refuses_when_the_set_changed_after_the_pick(gworld, fake) -> None:
    code_world(gworld)
    s = Session(gworld.registry, "alpha", ("beta",))
    pk = context.propose_pick(s, "q", "", [{"op": "add", "kind": "code", "path": "src/top.py", "reason": "r"}])
    context.apply_pick(s, pk.id)
    context.add(s, ["src/scratch2/mathx.py"])
    try:
        context.undo_pick(s, pk.id)
        raise AssertionError("undo went through")
    except context.ContextError as e:
        assert "changed after pick" in str(e)
    assert [e.path for e in context.active("alpha").entries] == ["src/scratch2/mathx.py", "src/top.py"]


def test_the_picker_cant_add_a_secrets_file(gworld, fake) -> None:
    """Break 1 target: a secrets-list file comes back to DeepSeek as an error and is never in the set."""
    code_world(gworld)
    pick_turn(fake, [propose(ch("add", "config/.env", "the settings"), ch("add", "config/settings.py", "settings"))],
              [propose(ch("add", "config/settings.py", "the settings"), cid="p1")])
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        done, seen = ask(ws, "Claude needs the config")
    first = [m for m in seen if m["type"] == "picker_progress"][0]
    assert first["label"] == "→ propose_context" and not first["ok"] and "Nothing was proposed" in first["detail"]
    told = fake.bodies()[1]["messages"][-1]["content"]
    assert "changes[0] (config/.env): " in told and "secrets deny list" in told
    assert "changes[1]" not in told, "only the bad entry is an error"
    assert [e.path for e in context.active("alpha").entries] == ["config/settings.py"]
    assert all(c["path"] != "config/.env" for pk in context.picks("alpha") for c in pk.changes)


def test_past_the_soft_cap_a_pick_waits_for_apply_anyway(gworld, fake) -> None:
    """Break 2 target: over the soft cap, nothing changes until Mohamed's Apply anyway."""
    code_world(gworld)
    (gworld.alpha_repo / "daedalus.toml").write_text("[context]\ncontext_soft_cap = 40\n")
    pick_turn(fake, [propose(ch("add", "src/scratch2/", "the whole package"))])
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        done, _ = ask(ws, "Claude needs the package")
        pk = picks(c)["picks"][0]
        assert done["ok"] and pk["status"] == "over_cap" and pk["tokens_after"] > picks(c)["soft_cap_tokens"]
        assert context.active("alpha").entries == ()
        applied = action(ws, "context_pick", {"id": pk["id"], "anyway": True})
    assert applied["ok"] and [e.path for e in context.active("alpha").entries] == ["src/scratch2/"]
    assert context.get_pick(pk["id"]).status == "applied"


def test_search_code_never_returns_a_secrets_file(gworld, fake) -> None:
    """Break 5 target: search_code, list_files and read_head honour the secrets deny list."""
    code_world(gworld)
    write_raw(gworld.alpha_repo, "config/app.pem", "TOKEN=hunter2\n")
    from core_conftest import git_commit_all

    git_commit_all(gworld.alpha_repo)
    s = Session(gworld.registry, "alpha", ("beta",))
    hits = picker.search_code(s, "TOKEN")["hits"]
    assert hits == [], hits
    assert picker.search_code(s, "TOP|DEBUG", regex=True)["hits"] == ["config/settings.py:1: DEBUG = False",
                                                                       "src/top.py:1: TOP = 1"]
    files = picker.list_files(s, "config/*")["files"]
    assert files == ["config/settings.py"]
    p = picker.Picker(type("A", (), {"session": s})(), "x")
    refused = p.run("read_head", '{"path": "config/.env"}')
    assert not refused.ok and "rule 8" in refused.text
    head = p.run("read_head", '{"path": "src/scratch2/mathx.py"}')
    assert head.ok and head.result["head"].startswith("def add")


def test_the_picker_has_only_read_tools_and_is_metered(gworld, fake) -> None:
    code_world(gworld)
    p = picker.Picker(None, "x")  # type: ignore[arg-type]
    assert list(p.names()) == ["where_is", "search_notes", "code_links", "list_files", "search_code", "read_head",
                               "propose_context"]
    assert agent.TOOLSETS["picker"] == []
    pick_turn(fake, [], reply="Nothing to change: the set already covers it.")
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        done, seen = ask(ws, "anything?")
    assert done == {"v": 1, "type": "picker_done", "id": "r1", "ok": True,
                    "text": "Nothing to change: the set already covers it.", "pick": None}
    (body,) = fake.bodies()
    assert [t["function"]["name"] for t in body["tools"]] == list(p.names())
    assert body["messages"][0]["content"].startswith("You pick what Claude should see.")
    assert ledger.totals(session_id=srv.app.session_id).calls == 1, "metered like any chat"
    assert any(m["type"] == "meter" for m in seen)
    assert srv.app.agent.history == [], "the picker's turn isn't in the chat's conversation"
