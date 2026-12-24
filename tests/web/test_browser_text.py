"""What DeepSeek reads in the browser, and what the chat shows (commit 16e).

* No text the browser chat sends DeepSeek mentions the terminal or the REPL, or names a slash command: not its
  system prompt as assembled for a real project (the vault templates, the playbook), its tools, their results, the
  card results it gets next turn, or the framing around Mohamed's messages. Commit 12's text test (tests/mcp/
  test_client_text.py) covers the fixed texts; this one follows a whole conversation.
* The switch message names every file the system prompt was built from.
* A tool call reads as a sentence with its mark; bad news isn't failure.
* A chat message's reference is the server's id, the same after a reload or a take-over.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from fakes import reply_chunks
from test_cards import act_call, ask, of
from test_loop import proj  # noqa: F401  (a fixture)
from web_helpers import client, command, idle_after_job, make_server, say, tab, text_of, until

from daedalus.app import acts
from daedalus.terminal import prompts

sys.path.insert(0, str(Path(__file__).parents[1] / "mcp"))
from test_client_text import COMMAND_RE  # noqa: E402

TERMINAL_RE = re.compile(r"\bterminal\b|\bREPL\b", re.I)
SAID = []  # what Mohamed typed in the scenario: his words, not Daedalus's


def call(name: str, args: dict, cid: str) -> dict:
    return {"name": name, "args": args, "id": cid}


def everything_deepseek_got(fake) -> list[str]:
    """Every text in every request: the system prompt, each tool's description and parameters, every tool result,
    and every user message with Mohamed's own words taken out (the framing around them stays)."""
    texts: list[str] = []
    for body in fake.bodies():
        for tool in body.get("tools") or []:
            fn = tool["function"]
            texts.append(fn["description"])
            texts += [json.dumps(p) for p in fn["parameters"].get("properties", {}).values()]
        for m in body["messages"]:
            content = m.get("content") or ""
            if m["role"] == "user":
                for words in SAID:
                    content = content.replace(words, "")
            if m["role"] != "assistant":
                texts.append(content)
    return texts


def conversation(proj, fake) -> list[str]:  # noqa: F811
    """One browser conversation that reaches every kind of text: reads and refusals, a draft and its card, every
    free act, a card cancelled (its result comes back next turn), ask_user, and a highlight-to-ask message."""
    from test_cards import card_world

    world = card_world(proj)
    SAID.clear()
    srv = make_server(proj, fake)

    def turn(ws, words, *calls, then="ok"):
        SAID.append(words)
        seen = ask(fake, ws, words, *calls, then=then)
        assert of(seen, "error") == [], (words, of(seen, "error"))
        return seen

    with client(srv) as c, tab(c) as (ws, _):
        turn(ws, "look around", call("get_scope", {}, "a"), call("list_notes", {}, "b"),
             call("read_note", {"ref": "spec"}, "c"), call("read_note", {"ref": "nowhere"}, "c2"),
             call("search", {"query": "cli"}, "d"), call("backlinks", {"ref": "spec"}, "e"),
             call("list_files", {}, "f"), call("read_code", {"rel_path": "src/mathx.py"}, "g"),
             call("find_precedent", {"topic": "zebra unicorn"}, "h"), call("find_precedent", {"topic": "cli"}, "i"),
             call("propose_edit", {"rel_path": "decisions/nope.md", "content": "x", "summary": "x"}, "j"))
        seen = turn(ws, "draft it", call("propose_note", {"rel_path": "inbox/idea-x.md",
                                                          "content": "# Idea\n\nTiny.\n", "summary": "idea"}, "k"),
                    then=None)  # the draft's card ends the turn
        (card,) = of(seen, "card")
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "cancel", "reason": "not now"})
        until(ws, "card_done", timeout=20)
        free = [n for n, a in acts.ACTS.items() if a.tier == "free" and n not in (
            "switch_project", "pull_project", "drop_project", "open_note", "attach_open_note", "context_use",
            "context_save", "context_add", "context_rm", "context_clear", "show_proposal", "wt_diff")]
        for i, name in enumerate(free):
            turn(ws, f"please {name}", act_call(name, {}, cid=f"f{i}"))
        turn(ws, "show it", act_call("show_proposal", {"id": world["idea"]}))
        turn(ws, "and that branch", act_call("wt_diff", {"slug": "tidy"}))
        seen = turn(ws, "approve the plan", act_call("approve_plan", {"id": world["plan"].id}), then=None)
        (card,) = of(seen, "card")
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "cancel"})
        until(ws, "card_done", timeout=20)
        turn(ws, "what happened?", then="Cancelled.")
        turn(ws, "which storage?", call("ask_user", {"question": "SQLite or files?", "category": "data_source",
                                                     "options": ["SQLite", "files"], "context_refs": ["spec"]}, "q"),
             then=None)
        SAID.append("what does this mean?")
        fake.responses.append(reply_chunks("It means a tiny CLI."))
        ws.send_json({"v": 1, "type": "say", "text": "> the CLI\n\nwhat does this mean?",
                      "ref": {"kind": "plan", "id": world["plan"].id, "title": "other plan"}})
        idle_after_job(ws)
    return everything_deepseek_got(fake)


def test_the_browser_chat_never_hears_of_the_terminal_or_a_slash_command(proj, fake) -> None:  # noqa: F811
    """Break 5 target: put "approves it in the terminal" back in the propose tools' results."""
    texts = conversation(proj, fake)
    joined = "\n".join(texts)
    problems = [f"{m.group(0)!r} in {t[max(0, m.start() - 120):m.end() + 80]!r}"
                for t in texts for m in [*TERMINAL_RE.finditer(t), *COMMAND_RE.finditer(t)]]
    assert not problems, "\n".join(problems)
    # ... and the scenario reached what it's for: a draft's result, a card's result next turn, the real prompt.
    assert "Queued as" in joined and "rejected: rejected" in joined and "not now" in joined
    assert "# Playbook" in joined and "# Active project (alpha): AGENTS.md" in joined


def test_the_switch_message_names_every_source_of_the_prompt(proj, fake) -> None:  # noqa: F811
    """Break 6 target: it names PLAYBOOK.md, and every other file the new system prompt was built from."""
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        command(ws, "/vault gamma")
        seen = idle_after_job(ws)
    text = " ".join(text_of(of(seen, "notice")).split())
    sources = prompts.sources(srv.app.session, "ui")
    assert "the shared PLAYBOOK.md" in sources
    for source in sources:
        assert source in text, (source, text)
    blocks = prompts.blocks(srv.app.session, "ui")[1:]
    assert len(sources) == len(blocks), "one source for every block after the preamble"
    for source, block in zip(sources, blocks):
        name = source.split()[-1] if source.endswith(".md") else None
        assert name is None or name in block.splitlines()[0], (source, block.splitlines()[0])


def test_bad_news_isnt_failure(proj, fake) -> None:  # noqa: F811
    """Break 7 target: lint that finds errors ran fine (•); a refused call is ✗; a read is a sentence with ✓."""
    from core_conftest import write_raw

    write_raw(proj.alpha, "concepts/broken.md", "---\ntype: concept\nstatus: draft\n---\n# Broken\n\n[[nowhere]]\n")
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(fake, ws, "lint and read", act_call("lint", {}, cid="l"),
                   call("read_note", {"ref": "red-test-first"}, "r"), call("read_note", {"ref": "nowhere"}, "n"),
                   then="Lint found errors.")
    assert of(seen, "error") == []
    lint, read, missing = of(seen, "tool_call")
    assert re.fullmatch(r"Ran lint: \d+ errors?(, \d+ warnings?)?", lint["text"]), lint["text"]
    assert lint["mark"] == "•", "lint finding errors isn't a failed tool call"
    result = json.loads(lint["result"])
    assert result["ok"] is True, "and DeepSeek is told it ran"
    assert (read["text"], read["mark"]) == ("Read red-test-first", "✓")
    assert missing["mark"] == "✗" and missing["detail"], missing
    assert json.loads(read["args"]) == {"ref": "red-test-first"}


def test_a_reference_survives_a_reload_and_a_take_over(proj, fake) -> None:  # noqa: F811
    """Break 9 target (the server's half; the page's is ask.test.mjs): the ids the chat replays are the server's,
    the same after a reload, and a chip resolves to the message it was made on."""
    srv = make_server(proj, fake)
    with client(srv) as c:
        with tab(c) as (ws, _):
            fake.responses += [reply_chunks("SQLite keeps it simple."), reply_chunks("Files are easier to diff.")]
            say(ws, "why sqlite?")
            first = idle_after_job(ws)
            say(ws, "and files?")
            second = idle_after_job(ws)
        ids = [m["id"] for m in of(first + second, "said") + of(first + second, "message_done") if m["id"]]
        assert len(set(ids)) == 4
        with tab(c, take_over=True) as (ws, _):
            seen: list[dict] = []
            until(ws, lambda m: m["type"] == "status", 10, seen)
            replayed = [m["id"] for m in seen if m["type"] in ("said", "message_done") and m["id"]]
            assert sorted(replayed) == sorted(ids), "a reload or a take-over replays the same ids"
            reply_one = of(first, "message_done")[-1]["id"]
            fake.responses.append(reply_chunks("That was about SQLite."))
            ws.send_json({"v": 1, "type": "say", "text": "> simple\n\nsimple how?",
                          "ref": {"kind": "message", "id": reply_one, "title": "DeepSeek's reply"}})
            idle_after_job(ws)
            ws.send_json({"v": 1, "type": "say", "text": "> x\n\nand this?",
                          "ref": {"kind": "message", "id": "m3", "title": "DeepSeek's reply"}})
            error = until(ws, "error")
    sent = fake.bodies()[-1]["messages"][-1]["content"]
    assert "It's your reply that starts “SQLite keeps it simple.”, earlier in this conversation" in sent
    assert error["message"] == "reference: there's no message m3 in this session", "never a quote pointing nowhere"
    assert len(fake.bodies()) == 3


def test_a_refusals_line_says_why() -> None:
    """A draft refusal's first line is only its header ("…: draft refused:"); the reasons follow on their own
    lines. The chat line showed the header alone, so Mohamed couldn't see why (16f live check)."""
    from daedalus.app import describe
    from daedalus.core.errors import DraftInvalid

    text = str(DraftInvalid("scratch2:inbox/x.md", ["created is set by the server; leave it out"]))
    line = describe.tool_line("propose_note", {"rel_path": "inbox/x.md"}, False, None, text)
    assert line["mark"] == "✗"
    assert "created is set by the server" in line["detail"], line["detail"]
    assert describe.tool_line("read_note", {"ref": "x"}, False, None, "")["detail"] == "refused"


def test_search_works_on_every_turn(proj, fake) -> None:  # noqa: F811
    """Each chat turn runs in its own worker thread. In the 16f live check the first turn's search worked and every
    later search and find_precedent failed: the index's connection was bound to the first turn's thread."""
    from daedalus.core import tools

    srv = make_server(proj, fake)
    # Open the index from this thread first. A finished worker's thread id can be reused by the next worker, and
    # sqlite compares ids, so without this the turns could share one id and the test would prove nothing.
    tools.search(srv.app.session, "practice", 5)
    with client(srv) as c, tab(c) as (ws, _):
        marks = []
        for n in range(3):
            seen = ask(fake, ws, f"search {n}", call("search", {"query": "practice"}, f"s{n}"),
                       call("find_precedent", {"topic": "practice"}, f"p{n}"), then="ok")
            marks += [(m["text"], m["mark"], m["detail"]) for m in of(seen, "tool_call")]
    assert all(mark == "✓" for _, mark, _ in marks), marks
    assert len(marks) == 6
