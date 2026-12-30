"""One command layer (commit 14a, Part B): the REPL and the browser dispatch through the same registry, and nothing
in the command layer reads stdin or prints."""

from __future__ import annotations

import io
import re
import time
from pathlib import Path

from rich.console import Console
from web_helpers import client, command, idle_after_job, make_server, tab

from daedalus.app import commands
from daedalus.core.state import load_session
from daedalus.terminal import repl as repl_mod
from daedalus.terminal.config import Config

APP = Path(commands.__file__).parent


def test_nothing_in_the_command_layer_reads_stdin_or_prints() -> None:
    found = []
    for path in sorted(APP.glob("*.py")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            code = line.split("#", 1)[0]
            if re.search(r"\binput\(|\bprint\(|sys\.stdin|sys\.stdout", code):
                found.append(f"{path.name}:{n}: {line.strip()}")
    assert not found, "\n".join(found)
    assert {p.name for p in APP.glob("*.py")} >= {"commands.py", "state.py", "frontend.py"}


def make_repl(w, fake):
    state = w.root / "state.json"
    state.write_text('{"active": "alpha", "pulled": ["beta"]}')
    buf = io.StringIO()
    r = repl_mod.Repl(load_session(w.registry_path, state), Config(), fake.client(),
                      Console(file=buf, width=200, force_terminal=False, color_system=None),
                      registry_path=w.registry_path, state_path=state)
    return r, buf


def test_both_front_ends_accept_exactly_the_registry(gworld, fake, monkeypatch) -> None:
    """Break 7 target: a command that exists in only one front end fails this."""
    r, _ = make_repl(gworld, fake)
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (_ws, hello):
        web = hello["commands"]
    assert r.commands() == commands.names() == tuple(web) == repl_mod.COMMANDS
    assert srv.registry is commands.REGISTRY and r.registry is commands.REGISTRY

    reached: dict[str, set[str]] = {"repl": set(), "web": set()}
    for name in commands.names():
        def record(app, args, name=name):
            reached["repl" if app is r else "web"].add(args.name)
        monkeypatch.setitem(commands.REGISTRY, name, commands.Command(name, record))
    for name in commands.names():
        r.command(f"{name} probe")
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        for name in commands.names():
            command(ws, f"{name} probe")
            if name != "/vault":  # it waits for nothing that runs (commit 26.0), so the page isn't busy
                idle_after_job(ws)
        deadline = time.monotonic() + 10
        while "/vault" not in reached["web"] and time.monotonic() < deadline:
            time.sleep(0.02)
    assert reached["repl"] == reached["web"] == set(commands.names()), "every command reaches the one registry"


def test_the_repl_completes_the_registry_and_the_page_completes_nothing(gworld, fake) -> None:
    r, _ = make_repl(gworld, fake)
    from prompt_toolkit.document import Document

    got = [c.text for c in repl_mod._completer(r).get_completions(Document("/co"), None)]
    assert got == [n for n in commands.names() if n.startswith("/co")] == ["/correct", "/code", "/cost"]
    static = APP.parent / "web" / "static"
    js = (static / "workspace.js").read_text()
    # Commit 16a: the page completes nothing (Mohamed talks, DeepSeek acts); a / line is still dispatched.
    assert "complete.js" not in js and not (static / "complete.js").exists() and "m.commands" not in js
