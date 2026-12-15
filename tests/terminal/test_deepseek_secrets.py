"""Commit 16: rule 8 (the secrets deny list) holds for DeepSeek too.

Commit 13 built every daedalus-mcp session Claude-facing. The DeepSeek agent's reads go to a model just the same,
so its tool calls, its system prompt's practices block, and a /here note all see the session as a model does:
nothing on the deny list is read, listed, or sent.
"""

from __future__ import annotations

import json
from dataclasses import replace

from core_conftest import write_note, write_raw
from fakes import reply_chunks, usage
from test_agent import Recorder
from test_obsidian import FakeCli, make_repl, running, script  # noqa: F401  (cli fixture lives there)

from daedalus.terminal.agent import Agent, run_tool
from daedalus.terminal.prompts import practices_block, system_prompt


def call(name: str, args: dict, call_id: str = "c1") -> list[dict]:
    return reply_chunks(tool_calls=[{"name": name, "args": args, "id": call_id}], use=usage(completion=20))


def test_the_agent_never_reads_a_secret_file(gworld, fake, cfg) -> None:
    write_raw(gworld.alpha_repo, ".env", "DEEPSEEK_API_KEY=sk-live-123\n")
    write_raw(gworld.alpha_repo, "config/server.PEM", "-----BEGIN PRIVATE KEY-----\n")
    write_raw(gworld.alpha_repo, "src/app.py", "print('hi')\n")
    session = replace(gworld.session, worktree=None)  # the chat profile reads the checkout
    agent = Agent(session, fake.client(), cfg, "s1")
    assert not session.deny_secrets, "the front end's own session is unchanged"
    fake.responses += [call("read_code", {"rel_path": ".env"}), call("read_code", {"rel_path": "config/server.PEM"},
                                                                     "c2"),
                       call("list_files", {}, "c3"), reply_chunks("done")]
    rec = Recorder()
    agent.turn("read the env", rec)
    assert rec.tools[0].text.startswith("Refused by rule 8:") and "sk-live" not in rec.tools[0].text
    assert rec.tools[1].text.startswith("Refused by rule 8:")
    listed = rec.tools[2].text
    assert ".env" not in listed and "server.PEM" not in listed and "src/app.py" in listed
    assert all("sk-live" not in json.dumps(b) for b in fake.bodies()), "the secret reached DeepSeek"


def test_the_agent_never_reads_a_secret_note(gworld, fake, cfg) -> None:
    write_note(gworld.alpha, "concepts/api-secrets.md", "concept", "# where the keys live\n\nsk-live-123\n")
    outcome = run_tool(gworld.session, "read_note", json.dumps({"ref": "alpha:concepts/api-secrets.md"}))
    assert not outcome.ok and outcome.text.startswith("Refused by rule 8:")
    assert "so no model reads it" in outcome.text
    found = run_tool(gworld.session, "search", json.dumps({"query": "keys"}))
    assert "api-secrets" not in found.text


def test_a_secret_practice_stays_out_of_the_system_prompt(gworld, fake, cfg) -> None:
    write_note(gworld.shared, "practices/rotate-secrets.md", "practice", "# Rotate\n\nsk-live-123\n",
               applies_to=["ops"])
    agent = Agent(gworld.session, fake.client(), cfg, "s1")
    assert "sk-live" not in agent.system and "rotate-secrets" not in agent.system
    assert "red-test-first" in agent.system, "other practices are still there"
    assert "sk-live" in practices_block(gworld.session), "only a model-facing session leaves it out"
    agent.rebuild(gworld.session)
    assert "sk-live" not in agent.system
    assert system_prompt(agent.session) == agent.system


def test_here_refuses_a_secret_note(gworld, tmp_path, monkeypatch, fake) -> None:
    cli = FakeCli(tmp_path, monkeypatch)
    write_note(gworld.alpha, "concepts/api-secrets.md", "concept", "# keys\n\nsk-live-123\n")
    cli.reports(gworld.alpha, "concepts/api-secrets.md")
    fake.responses += [reply_chunks("ok")]
    repl, buf = make_repl(gworld, fake, running())
    repl.run(script("/here", "what does it say?"))
    assert "Refused by rule 8:" in buf.getvalue()
    assert repl.attached is None
    assert all("sk-live" not in json.dumps(b) for b in fake.bodies())
