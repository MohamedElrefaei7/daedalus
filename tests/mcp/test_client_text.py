"""Clients only hear about tools they have (commit 11 follow-up A3).

Every fixed string a client can receive is collected: tool descriptions, the
server instructions or system-prompt preambles, the notes tools return, and the
refusal and invalid-plan texts the scenarios below trigger. Any known tool name
in a client's text must be one of that client's tools. Slash commands are
Mohamed's: in Claude's text one may appear only in a sentence that names him
("Mohamed approves it in the terminal (/plans, …)").

`run`, `ask` and a few others are also English words, so each counts as the tool only in
backticks or as `run( … )`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))

from conftest import write_note, write_raw  # noqa: E402
from mcp_helpers import run  # noqa: E402
from test_plans import BODY, good, plan_world  # noqa: E402

from daedalus import toolset  # noqa: E402
from daedalus.core import gate  # noqa: E402
from daedalus.terminal import agent, loop, prompts  # noqa: E402
from daedalus.terminal.repl import COMMANDS  # noqa: E402

AGENT_ONLY = set().union(*agent.PROFILES.values())  # chat, coder, and the browser's ui (act)
ALL_TOOLS = set(toolset.MCP_NAMES) | AGENT_ONLY
WORDY = {"run", "ask", "tell", "reply", "answer", "escalate", "brief", "lint"}  # tool names that are also words


def named_tools(text: str) -> set[str]:
    found = set()
    for name in ALL_TOOLS:
        if name in WORDY:
            if re.search(rf"`{name}`|\b{name}\(", text):
                found.add(name)
        elif re.search(rf"(?<![\w/]){re.escape(name)}(?!\w)", text):
            found.add(name)
    return found


COMMAND_RE = re.compile(r"(?<![\w/.:<>~-])(" + "|".join(re.escape(c) for c in sorted(COMMANDS, key=len,
                                                                                         reverse=True)) + r")(?![\w-])")


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(\[])|\n\n", text) if s.strip()]


def leaks(client: str, texts: list[str], allowed: set[str]) -> list[str]:
    problems = []
    for text in texts:
        for name in sorted(named_tools(text) - allowed):
            problems.append(f"{client} is told about {name}, which it doesn't have: {text[:300]!r}")
        if client == "claude":
            if re.search(r"\bterminal\b", text):  # commit 22a: he approves on the page
                problems.append(f"claude is told about a terminal: {text[:300]!r}")
            for sentence in sentences(text):
                if COMMAND_RE.search(sentence) and "Mohamed" not in sentence:
                    problems.append(f"claude is told a slash command outside a sentence addressed to Mohamed: "
                                    f"{sentence[:300]!r}")
    return problems


# Claude ---------------------------------------------------------------------------------

def bad_plan() -> dict:
    """A plan whose every decision basis is refused a different way, plus task errors."""
    fm = good()
    fm["source"] = "human"
    fm["decisions"] = [
        {"category": "interface", "choice": "a", "basis": "[[maybe-postgres]]"},   # proposed
        {"category": "interface", "choice": "b", "basis": "[[old-way]]"},          # superseded
        {"category": "interface", "choice": "c", "basis": "[[components/cache]]"},  # not a precedent folder
        {"category": "interface", "choice": "d", "basis": "[[beta-cli]]"},          # a pulled project's
        {"category": "interface", "choice": "e", "basis": "[[nowhere]]"},           # missing
        {"category": "interface", "choice": "f", "basis": "[[cache]]"},             # ambiguous
        {"category": "interface", "choice": "g", "basis": "cache"},                 # not a wikilink
        {"category": "storage", "choice": "h", "basis": "new"},                     # unknown category
    ]
    fm["tasks"][0].update(max_iterations=99, protected=["tests/nope.py"], files=["vault/x.md"])
    return fm


OUTCOME_STATES = [  # every way a coding-loop run ends, as read_runs reports it
    {"status": "paused", "pause": "checkin", "iterations": [{"summary": "s"}], "next": 2},
    {"status": "paused", "pause": "interrupted", "iterations": [], "next": 1},
    {"status": "stopped", "stop_reason": "max_iterations", "iterations": [{"guards": [1], "exit_code": 1,
                                                                            "done": False, "verdict": "v"}]},
    {"status": "stopped", "stop_reason": "budget_usd", "iterations": []},
    {"status": "stopped", "stop_reason": "the daily cap", "iterations": []},
    {"status": "stopped", "stop_reason": "the session cap", "iterations": []},
    {"status": "stopped", "stop_reason": "stopped at a check-in", "iterations": []},
]


def claude_texts(mcp, mworld) -> list[str]:
    plan_world(mworld)
    write_note(mworld.alpha, "decisions/old-way.md", "decision", "# Old way\n", status="superseded")
    write_raw(mworld.alpha, "inbox/existing.md", "# Existing\n")

    async def go():
        texts: list[str] = [mworld.server.instructions or ""]
        async with mcp:
            for t in await mcp.client.list_tools():
                texts.append(t.description or "")
                for prop in t.input_schema.get("properties", {}).values():
                    texts.append(prop.get("description", ""))
            texts.append((await mcp.ok("find_precedent", {"topic": "zebra unicorn"}))["note"])
            texts.append((await mcp.ok("find_precedent", {"topic": "storage"}))["note"])
            invalid = await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": bad_plan(), "body": ""})
            texts += [invalid["message"], *invalid["errors"]]
            ok = await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": good(), "body": BODY})
            texts.append(ok["message"])
            texts.append(str(await mcp.ok("plan_status", {"plan_ref": "mathx"})))
            texts.append(str(await mcp.ok("list_plans")))
            texts.append((await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": good(), "body": BODY}))
                         ["errors"][0])
            texts.append(await mcp.refused("plan_status", {"plan_ref": "nothing-here"}))
            texts.append(await mcp.refused("revise_plan", {"plan_ref": "mathx-v0", "frontmatter": good(),
                                                           "body": BODY}))
            note = "# x\n\nSee [[decisions/cache]].\n"
            texts.append((await mcp.ok("propose_note", {"rel_path": "inbox/x.md", "content": note,
                                                        "summary": "x"}))["message"])
            texts.append(await mcp.refused("propose_note", {"rel_path": "inbox/existing.md", "content": note,
                                                            "summary": "x"}))
            texts.append(await mcp.refused("propose_note", {"rel_path": "decisions/x.md", "content": note,
                                                            "summary": "x"}))
            texts.append(await mcp.refused("read_runs"))
            texts.append(await mcp.refused("read_runs", {"plan_ref": "mathx"}))
            from daedalus.core import queue
            from daedalus.terminal import planrun

            texts += [*planrun.STOP_TEXTS.values(), queue.INTERRUPTED_RUN]  # read_runs returns these to Claude
            texts += [planrun.outcome(st)[2] for st in OUTCOME_STATES]
        return texts

    return run(go())


def test_claude_hears_only_about_its_own_tools(mcp, mworld) -> None:
    texts = claude_texts(mcp, mworld)
    assert any("Mohamed approves" in t for t in texts)  # the scenarios ran
    assert sum("basis" in t for t in texts) >= 8
    problems = leaks("claude", texts, set(toolset.MCP_NAMES))
    assert not problems, "\n".join(problems)


def test_the_check_catches_the_commit_11_bug(mcp, mworld, monkeypatch) -> None:
    """The bite: put 'ask with ask_user and stop' back in Claude's no-precedent note."""
    monkeypatch.setitem(toolset.NO_PRECEDENT, "claude", toolset.NO_PRECEDENT["agent"])
    problems = leaks("claude", claude_texts(mcp, mworld), set(toolset.MCP_NAMES))
    assert any("ask_user" in p for p in problems), problems


def test_claude_is_told_where_a_plan_is_approved(mcp, mworld) -> None:
    texts = claude_texts(mcp, mworld)
    told = [t for t in texts if "approve" in t and "Daedalus" in t]
    assert sum("on the plan's page" in " ".join(t.split()) for t in told) >= 3, "the instructions, submit_plan and what it returns"
    assert leaks("claude", ["Mohamed approves it in the terminal."], set())


def test_a_slash_command_not_addressed_to_mohamed_is_caught() -> None:
    assert leaks("claude", ["It becomes precedent once accepted (by /answer or /promote)."], set())
    assert not leaks("claude", ["Ask Mohamed to run /answer q-x 1."], set())
    assert not leaks("claude", ["Notes are addressed as shared:practices/red-test-first.md or plans/<slug>-v1.md."],
                     set())


# DeepSeek -------------------------------------------------------------------------------

def deepseek_texts(profile: str) -> list[str]:
    texts = [prompts.PREAMBLES[profile]]
    if profile in ("chat", "ui"):  # only these talk to Mohamed (commit 19a)
        texts += [toolset.NO_PRECEDENT["agent"], agent.NOT_RUN]
    if profile == "coder":
        texts += [toolset.NO_PRECEDENT["worker"], agent.NOT_RUN_ASK]
    if profile == "answer":
        texts += [toolset.NO_PRECEDENT["answer"], agent.NOT_RUN_REPLY]
    if profile == "event":
        texts.append(toolset.NO_PRECEDENT["event"])
    specs = list(agent.TOOLSETS[profile])
    if profile in ("ui", "event"):  # commit 16a: act, its description generated from the acts, and the playbook's template
        from daedalus.app import acts, orchestrator
        from daedalus.core import playbook

        specs += [acts.tool_spec(), *orchestrator.SPECS]
        texts += [agent.NOT_RUN_CARD, acts.STALE]
        if profile == "ui":  # an event turn gets it too, and is told that its drafting part is the chat's
            texts.append(playbook.template_text())
        else:
            assert "drafting and editing notes doesn't apply here" in prompts.EVENT_PREAMBLE
    if profile == "picker":  # commit 16b: every tool is the picker's own
        from daedalus.app import picker

        specs += picker.Picker(None, "").specs()  # type: ignore[arg-type]
        texts.append(agent.NOT_RUN_PICK)
    for spec in specs:
        fn = spec["function"]
        texts.append(fn["description"])
        texts += [p.get("description", "") for p in fn["parameters"].get("properties", {}).values()]
    if profile == "coder":
        texts += [v for k, v in vars(loop).items() if k.isupper() and isinstance(v, str)]
    if profile != "picker":
        texts.append(gate._valid_basis_hint())
    return texts


def test_each_deepseek_profile_hears_only_about_its_own_tools() -> None:
    from daedalus.app import picker

    own = {**{p: set(agent.PROFILES[p]) for p in agent.PROFILES}, "picker": set(picker.SPECS)}
    for profile in ("chat", "coder", "answer", "ui", "event", "picker"):
        texts = deepseek_texts(profile)
        assert len(texts) > 7
        problems = leaks(f"deepseek-{profile}", texts, own[profile])
        assert not problems, "\n".join(problems)


def test_the_browser_agent_is_never_told_a_slash_command() -> None:
    """Commit 16a: in the browser, Mohamed talks and DeepSeek acts. Nothing DeepSeek reads there names a command for
    anyone to type: not its preamble, its tools, act's generated description, or the playbook."""
    found = [f"{m.group(1)} in {text[:200]!r}" for text in deepseek_texts("ui") for m in COMMAND_RE.finditer(text)]
    assert not found, "\n".join(found)


def test_every_command_the_repl_dispatches_is_listed() -> None:
    """Commit 14a: the commands live in the command layer's registry (app/commands.py), which the REPL and the
    browser both dispatch through; every registration must be in COMMANDS."""
    source = (Path(__file__).parents[2] / "src/daedalus/app/commands.py").read_text()
    dispatched: set[str] = set()
    for m in re.finditer(r'@command\(([^)]*)\)', source):
        dispatched |= set(re.findall(r'"(/[a-z]+)"', m.group(1)))
    assert dispatched and dispatched <= set(COMMANDS), dispatched - set(COMMANDS)


def context_texts(mcp, mworld, monkeypatch) -> list[str]:
    """Commit 13: every text the context tools can send Claude: read_context (empty, full, over the cap),
    where_is both ways, the reason refusal, the budget warning, and the read-before-plan error."""
    from conftest import git_commit_all

    from daedalus.core import context
    from daedalus.core.session import Session

    plan_world(mworld)
    git_commit_all(mworld.alpha_repo)
    monkeypatch.setattr(context, "_budget", lambda session: 0)

    async def go():
        texts: list[str] = []
        async with mcp:
            texts.append(str(await mcp.ok("read_context")))  # no set yet
            context.add(Session(mworld.registry, "alpha", ("beta",)), ["mathx-cli-spec", "tests/test_mathx.py"])
            texts.append(str(await mcp.ok("read_context")))
            monkeypatch.setattr(context, "HARD_CAP", 10)
            texts.append(str(await mcp.ok("read_context")))  # everything omitted, by name
            monkeypatch.setattr(context, "HARD_CAP", 100_000)
            texts.append(await mcp.refused("read_code", {"rel_path": "src/mathx.py"}))
            texts.append(str(await mcp.ok("read_code", {"rel_path": "src/mathx.py", "reason": "r"})))  # warned
            texts.append(str(await mcp.ok("where_is", {"query": "mathx cache"})))
            texts.append(str(await mcp.ok("where_is", {"query": "src/cache.py"})))
            texts.append(await mcp.refused("where_is", {"query": " "}))
            texts.append(await mcp.refused("read_code", {"rel_path": ".env", "reason": "r"}))
            bad = await mcp.ok("submit_plan", {"slug": "mathx", "frontmatter": {**good(), "context_used": []},
                                               "body": BODY})
            texts += bad["errors"]
        return texts

    return run(go())


def test_claude_hears_only_about_its_own_tools_in_the_context_texts(mcp, mworld, monkeypatch) -> None:
    texts = context_texts(mcp, mworld, monkeypatch)
    joined = "\n".join(texts)
    assert "Exploration budget passed" in joined and "an outside read needs a reason" in joined
    assert "omitted whole, never cut" in joined and "hasn't been read in this session" in joined
    assert "“Claude sees”" in joined or 'with "Claude sees"' in joined, "the scenarios reached the text that says where he builds a set"
    problems = leaks("claude", texts, set(toolset.MCP_NAMES))
    assert not problems, "\n".join(problems)


def test_the_context_texts_check_bites(mcp, mworld, monkeypatch) -> None:
    from daedalus.core import context

    monkeypatch.setattr(context, "REASON_NEEDED", context.REASON_NEEDED + " Or use ask_user, or /context add it.")
    problems = leaks("claude", context_texts(mcp, mworld, monkeypatch), set(toolset.MCP_NAMES))
    assert any("ask_user" in p for p in problems) and any("slash command" in p for p in problems), problems
