"""Lint in the REPL and the browser (commit 15): /lint through the registry, and the Lint tab's read."""

from __future__ import annotations

from core_conftest import tree_hash, write_note
from web_helpers import TOKEN, client, idle_after_job, make_server, spy_registry, tab, text_of

BEARER = {"authorization": f"Bearer {TOKEN}"}


def test_lint_runs_through_the_registry_and_writes_nothing(gworld, fake) -> None:
    write_note(gworld.alpha, "concepts/extra.md", "concept", "# Extra\n\nSee [[nowhere]].\n", related=["[[storage-engine]]"])
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    before = (tree_hash(gworld.alpha_repo), tree_hash(gworld.registry.shared))
    with client(srv) as c, tab(c) as (ws, _):
        ws.send_json({"v": 1, "type": "command", "line": "/lint"})
        out = text_of(idle_after_job(ws))
        r = c.get("/api/lint", headers=BEARER)
        assert c.get("/api/lint").status_code == 401
    assert calls == [("/lint", "")]
    assert "alpha:concepts/extra.md" in out and "[[nowhere]] in the body resolves to no note in its scope" in out
    assert "lint only reads: nothing was written" in out
    found = r.json()["findings"]
    (f,) = [x for x in found if x["path"] == "concepts/extra.md"]
    assert f["ref"] == "alpha:concepts/extra.md" and f["obsidian"].startswith("obsidian://open?path=%2F")
    assert (tree_hash(gworld.alpha_repo), tree_hash(gworld.registry.shared)) == before


def test_lint_in_the_repl(gworld, fake) -> None:
    import io
    import json

    from rich.console import Console

    from daedalus.core.state import load_session
    from daedalus.terminal.config import Config
    from daedalus.terminal.repl import Repl

    write_note(gworld.alpha, "concepts/extra.md", "concept", "# Extra\n\nSee [[nowhere]].\n", related=["[[storage-engine]]"])
    state = gworld.root / "state.json"
    state.write_text(json.dumps({"active": "alpha", "pulled": []}))
    buf = io.StringIO()
    r = Repl(load_session(gworld.registry_path, state), Config(), fake.client(),
             Console(file=buf, width=200, force_terminal=False, color_system=None),
             registry_path=gworld.registry_path, state_path=state)
    r.command("/lint")
    r.command("/lint nope")
    out = buf.getvalue()
    assert "link-dangling  [[nowhere]] in the body resolves to no note in its scope" in out
    assert "error: no project 'nope' in the registry" in out
