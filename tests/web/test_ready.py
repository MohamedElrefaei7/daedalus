"""What the computer itself still lacks: DeepSeek's key, and Claude signed in. The page opens without them and says so."""

from __future__ import annotations

import json

import pytest
from fakes import TEST_KEY
from web_helpers import TOKEN, client, make_server, tab

from daedalus.app import briefing, describe, ready

from daedalus.terminal import claude
from daedalus.terminal.deepseek import DeepSeek, NoKey
from daedalus.web import server as srv_mod


ASK = ready.ask_claude  # the real one, as it was before every test's own put another there


def keyless(server, fake, find=lambda: None):
    server.app.ds = DeepSeek(None, transport=fake.transport, find=find)
    return server


def lacks(server) -> list[dict]:
    return [b for b in server.agents_now()["strip"]["blocks"] if b["go"]["to"] == "setup"]


def test_what_is_missing_comes_first_on_the_strip_and_in_the_list(gworld, fake, monkeypatch) -> None:
    server = make_server(gworld, fake)
    before = server.agents_now()
    assert not lacks(server)
    keyless(server, fake)
    monkeypatch.setattr(ready, "_claude", "missing")
    now = server.agents_now()
    assert [b["name"] for b in now["strip"]["blocks"][:2]] == [describe.PLANNING_PAUSED["no_key"][0], describe.PLANNING_PAUSED["missing"][0]]
    assert not now["strip"]["quiet"] and now["strip"]["count"] == before["strip"]["count"] + 2, "★ it isn't “Nothing needs you”"
    with client(server) as c:
        rows = c.get("/api/checkup", headers={"authorization": f"Bearer {TOKEN}"}).json()["rows"]
    assert [r["key"] for r in rows[:2]] == ["key", "claude"] and "daedalus.secrets set deepseek" in rows[0]["how"] and "Install it" in rows[1]["how"]


def test_without_a_key_nothing_is_sent_and_one_he_adds_is_used_at_once(fake) -> None:
    """★ Refused before anything leaves, and no restart once it's there."""
    ring: list[str] = []
    ds = DeepSeek(None, transport=fake.transport, find=lambda: ring[0] if ring else None)
    for call in (ds.balance, lambda: ds.open_stream(model="m", messages=[], tools=None, max_tokens=1, reasoning_effort="low")):
        with pytest.raises(NoKey, match="daedalus.secrets set deepseek"):
            call()
    assert fake.requests == [] and not ds.has_key
    ring.append(TEST_KEY)
    assert ds.look_for_key() and ds.has_key and ds.client is not None
    ds.close()


def test_check_again_looks_for_both(gworld, fake, monkeypatch) -> None:
    ring: list[str] = []
    server = keyless(make_server(gworld, fake), fake, lambda: ring[0] if ring else None)
    monkeypatch.setattr(ready, "ask_claude", lambda: "signed_out")
    with client(server) as c, tab(c):
        ready.look(server.app.ds)
        assert len(lacks(server)) == 2
        ring.append(TEST_KEY)
        monkeypatch.setattr(ready, "ask_claude", lambda: "")
        from daedalus.app import commands

        commands.dispatch(server.app, "/checkup", server.registry)
        assert not lacks(server)


def test_what_claude_says_of_itself_is_asked_here_and_kept_as_a_reason(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(claude, "PROGRAM", str(tmp_path / "claude"))
    (tmp_path / "claude").write_text("#!/bin/sh\necho '{\"loggedIn\": false}'\n")
    (tmp_path / "claude").chmod(0o755)
    assert ASK() == "signed_out"
    (tmp_path / "claude").write_text('#!/bin/sh\necho \'{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "firstParty"}\'\n')
    assert ASK() == ""


@pytest.mark.parametrize("why", ready.OF_CLAUDE)
def test_every_reason_has_words(why) -> None:
    assert why in describe.PLANNING_PAUSED and "no_key" in describe.PLANNING_PAUSED


def test_planning_without_a_key_says_its_the_key(gworld, fake) -> None:
    """★ Not "couldn't be reached": he'd look for the fault in the wrong place."""
    server = keyless(make_server(gworld, fake), fake)
    job = type("Job", (), {"done": False, "name": "x", "specs": lambda self: [], "reads": ()})()
    with pytest.raises(briefing.Couldnt) as e:
        briefing.turn(server.app, server.app.session, "p1", job, "hello", 5, lambda: False)
    assert e.value.why == "no_key" and fake.requests == []


def test_the_page_opens_without_a_key(gworld, fake, memory_keyring, state_root) -> None:
    """★ It used to stop before there was anything to see."""
    (gworld.root / "state.json").write_text(json.dumps({"active": "alpha"}))
    printed, served = [], []
    code = srv_mod.main(["--no-browser", "--registry", str(gworld.registry_path), "--state", str(gworld.root / "state.json"), "--config", str(gworld.root / "none.toml")],
                        transport=fake.transport, out=printed.append, serve=lambda asgi, sock, server: served.append([b["id"] for b in lacks(server)]))
    assert code == 0 and served == [["setup:key"]] and any("daedalus.secrets set deepseek" in ln for ln in printed) and any("#t=" in ln for ln in printed)
