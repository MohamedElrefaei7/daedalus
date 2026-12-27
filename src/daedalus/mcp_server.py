"""daedalus-mcp: the MCP server the Claude desktop app talks to, over stdio.

A thin layer over daedalus.core. Claude can read the session's vaults and the
active project's code (the orchestrator's briefing first, with read_context;
every read logged, and a reason for every read past the briefing), propose new notes, submit and revise plans (into the
queue, never the vault), and read how an approved plan's run went. It can't approve, apply, reject, edit, or write
logs: those tools are never registered here.

The tool bodies live in daedalus.toolset, shared with the terminal agent.

Three rules this file keeps:
  * The session is loaded from state.json on every tool call, never cached,
    so `python -m daedalus.state set-active <name>` takes effect on Claude's
    next call without restarting the app.
  * propose_note, submit_plan, and revise_plan have no source parameter; the
    server always passes source="claude", so Claude can't file its work as yours.
  * Nothing but protocol messages goes to stdout. Logs go to stderr and to
    ~/.local/state/daedalus/mcp.log.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import logging
import os
from pathlib import Path
from typing import Annotated, Any, Callable, TypeVar

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from daedalus import toolset
from daedalus.app import describe as sentences
from daedalus.core import activity, context, queue
from daedalus.core.state import load_session
from daedalus.terminal.config import load_config

SOURCE = "claude"

log = logging.getLogger("daedalus.mcp")

F = TypeVar("F", bound=Callable[..., Any])

INSTRUCTIONS = """\
Daedalus gives you read access to the user's Obsidian project vaults, the shared vault of practices and \
lessons, and the active project's code. You can't change anything directly: propose_note queues a new note \
for the user to approve in Daedalus, and submit_plan queues a plan written to their spec, which they approve on \
the plan's page there (revise_plan after a rejection; plan_status tells you why). After a plan run stops with a failure, call read_runs, then \
revise_plan if the plan was the problem, and say in chat which it was: the plan, or the code. Call get_scope \
first to see which project is active, then read_context: it returns the briefing the orchestrator prepared for \
what Mohamed asked for last, with the files in it, in one call. Before reading anything else, use read_context's \
manifest and where_is to find what you need. Give a real reason for each such read \
(read_note and read_code take reason): it's logged, and Mohamed sees it. If a result starts with the \
exploration-budget warning, tell Mohamed in chat what you still need before reading on. Read every existing \
file a plan's task changes before submitting it: the server checks. Each task in a plan goes to one of the \
project's agents, listed in read_context's manifest; give tasks that don't depend on each other to different \
agents, so they can work at the same time. Notes are addressed as \
vault:path/to/note.md (for example shared:practices/red-test-first.md) or by bare wikilink target \
(red-test-first)."""

refusal = toolset.refusal

# read_note's and read_code's reason (commit 13). Module level: tool annotations are resolved here.
Reason = Annotated[str | None, Field(description=toolset.REASON_DESCRIPTION)]


def _tool_errors(name: str, session: Callable[[], Any]) -> Callable[[F], F]:
    """Turn every refusal into a tool error; the server never crashes on one. Each call is Claude's in the activity
    feed, with its result as one sentence, never what it read."""

    def told(calls: list, kwargs: dict[str, Any], ok: bool, result: Any, text: str, outcome: str = "ok") -> None:
        try:
            body = sentences.tool_result(name, kwargs, ok, result if isinstance(result, dict) else None, text)
            activity.result(calls, None if calls or ok else session(), name, body, ok, outcome)
        except Exception:  # noqa: BLE001 - the feed never stops an agent
            log.debug("couldn't record the result of %s", name, exc_info=True)

    def wrap(fn: F) -> F:
        @functools.wraps(fn)
        def inner(*args: Any, **kwargs: Any) -> Any:
            log.info("call %s %s", name, _brief(kwargs))
            try:
                with activity.acting(SOURCE), activity.tool_call() as calls:
                    try:
                        result = fn(*args, **kwargs)
                    except Exception as e:
                        told(calls, kwargs, False, None, toolset.error_text(e) or type(e).__name__,
                             activity.outcome_of(e))
                        raise
                    told(calls, kwargs, True, result, "")
                return result
            except ToolError:
                raise
            except Exception as e:
                text = toolset.error_text(e)
                if text is None:
                    log.exception("internal error in %s", name)
                    raise ToolError(f"daedalus-mcp internal error in {name} ({type(e).__name__}: {e})") from None
                # A refusal is the server working as designed: it's logged once
                # here at INFO, and FastMCP's own "Error calling tool" line for it
                # is demoted to DEBUG so the log doesn't read like a fault.
                log.info("refused %s: %s", name, text)
                raise ToolError(text, log_level=logging.DEBUG) from None

        return inner  # type: ignore[return-value]

    return wrap


def _brief(kwargs: dict[str, Any]) -> str:
    """Arguments for the log, with long strings (note content) shown by size only."""
    return str({k: (f"<{len(v)} chars>" if isinstance(v, str) and len(v) > 120 else v) for k, v in kwargs.items()})


def build_server(registry_path: str | os.PathLike[str] | None = None,
                 state_path: str | os.PathLike[str] | None = None,
                 config_path: str | os.PathLike[str] | None = None) -> FastMCP:
    """The server object. Paths default to ~/.config/daedalus/{vaults.toml,state.json,config.toml}."""
    mcp = FastMCP("daedalus", instructions=INSTRUCTIONS, mask_error_details=False)
    # ★ One read window per project, from this server starting until read_context opens a new one. The server
    # records what Claude reads; Claude never reports it.
    reader = context.Reader()

    def session():
        # Every call: switching projects needs no restart. ★ Claude-facing: rule 8 refuses the secrets deny list.
        return dataclasses.replace(load_session(registry_path, state_path), deny_secrets=True)

    def describe(name: str) -> str:
        return toolset.description(name, SOURCE) + toolset.MCP_EXTRA.get(name, "")

    def daily_cap(s: Any) -> float:
        return load_config(config_path).at(s.active_repo).cap()  # every call, like the session

    @mcp.tool(name="get_scope", description=describe("get_scope") + (
        " The scope follows the user's current project, so it can change between calls."))
    @_tool_errors("get_scope", session)
    def get_scope() -> dict[str, Any]:
        return toolset.get_scope(session())

    @mcp.tool(name="list_notes", description=describe("list_notes"))
    @_tool_errors("list_notes", session)
    def list_notes(folder: str | None = None, type: str | None = None, status: str | None = None) -> dict[str, Any]:
        return toolset.list_notes(session(), folder, type, status)

    @mcp.tool(name="read_note", description=describe("read_note"))
    @_tool_errors("read_note", session)
    def read_note(ref: str, reason: Reason = None) -> dict[str, Any]:
        return toolset.read_note(session(), ref, reason, reader)

    @mcp.tool(name="search", description=describe("search"))
    @_tool_errors("search", session)
    def search(query: str, limit: int = 20) -> dict[str, Any]:
        return toolset.search(session(), query, limit)

    @mcp.tool(name="backlinks", description=describe("backlinks"))
    @_tool_errors("backlinks", session)
    def backlinks(ref: str) -> dict[str, Any]:
        return toolset.backlinks(session(), ref)

    @mcp.tool(name="list_files", description=describe("list_files"))
    @_tool_errors("list_files", session)
    def list_files(subdir: str = "") -> dict[str, Any]:
        return toolset.list_files(session(), subdir)

    @mcp.tool(name="read_code", description=describe("read_code"))
    @_tool_errors("read_code", session)
    def read_code(rel_path: str, start_line: int | None = None, end_line: int | None = None,
                  reason: Reason = None) -> dict[str, Any]:
        return toolset.read_code(session(), rel_path, start_line, end_line, reason, reader)

    @mcp.tool(name="propose_note", description=describe("propose_note"))
    @_tool_errors("propose_note", session)
    def propose_note(rel_path: str, content: str, summary: str, vault: str | None = None) -> dict[str, Any]:
        result = toolset.propose_note(session(), SOURCE, rel_path, content, summary, vault, client="claude")
        log.info("proposed %s -> %s:%s", result["id"], result["vault"], result["rel_path"])
        return result

    @mcp.tool(name="find_precedent", description=describe("find_precedent"))
    @_tool_errors("find_precedent", session)
    def find_precedent(topic: str, category: str | None = None) -> dict[str, Any]:
        return toolset.find_precedent(session(), topic, category, asker=SOURCE)

    @mcp.tool(name="read_context", description=describe("read_context"))
    @_tool_errors("read_context", session)
    def read_context() -> dict[str, Any]:
        from daedalus.app import briefing  # only here: it brings the terminal's client with it

        result = briefing.in_the_app(session(), reader)
        log.info("read_context %s: window %s, %d files", result["project"], result["window"], len(result["entries"]))
        return result

    @mcp.tool(name="where_is", description=describe("where_is"))
    @_tool_errors("where_is", session)
    def where_is(query: str) -> dict[str, Any]:
        return toolset.where_is(session(), query)

    @mcp.tool(name="submit_plan", description=describe("submit_plan"))
    @_tool_errors("submit_plan", session)
    def submit_plan(slug: str, frontmatter: dict[str, Any], body: str) -> dict[str, Any]:
        s = session()
        result = toolset.submit_plan(s, SOURCE, slug, frontmatter, body, daily_cap(s), reader)
        log.info("submit_plan %s: %s", slug, result.get("id") or f"invalid, {len(result.get('errors', []))} errors")
        return result

    @mcp.tool(name="revise_plan", description=describe("revise_plan"))
    @_tool_errors("revise_plan", session)
    def revise_plan(plan_ref: str, frontmatter: dict[str, Any], body: str) -> dict[str, Any]:
        s = session()
        result = toolset.revise_plan(s, SOURCE, plan_ref, frontmatter, body, daily_cap(s), reader)
        log.info("revise_plan %s: %s", plan_ref, result.get("id") or f"invalid, {len(result.get('errors', []))} errors")
        return result

    @mcp.tool(name="plan_status", description=describe("plan_status"))
    @_tool_errors("plan_status", session)
    def plan_status(plan_ref: str) -> dict[str, Any]:
        return toolset.plan_status(session(), plan_ref)

    @mcp.tool(name="list_plans", description=describe("list_plans"))
    @_tool_errors("list_plans", session)
    def list_plans() -> dict[str, Any]:
        return toolset.list_plans(session())

    @mcp.tool(name="read_runs", description=describe("read_runs"))
    @_tool_errors("read_runs", session)
    def read_runs(plan_ref: str | None = None) -> dict[str, Any]:
        return toolset.read_runs(session(), plan_ref)

    @mcp.tool(name="open_questions", description=describe("open_questions"))
    @_tool_errors("open_questions", session)
    def open_questions() -> dict[str, Any]:
        return toolset.open_questions(session())

    @mcp.tool(name="suggest_answer", description=describe("suggest_answer"))
    @_tool_errors("suggest_answer", session)
    def suggest_answer(id: str, text: str) -> dict[str, Any]:  # noqa: A002 - the question's id, as open_questions calls it
        return toolset.suggest_answer(session(), id, text)

    return mcp


# Running over stdio --------------------------------------------------------------------

def default_log_path() -> Path:
    return queue.STATE_ROOT / "mcp.log"


def setup_logging(log_path: Path) -> None:
    """stderr and a log file; never stdout, which carries the protocol."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(fmt)
    for name in ("daedalus", "fastmcp", "mcp"):
        logger = logging.getLogger(name)
        logger.addHandler(file_handler)
        if name == "daedalus":
            err = logging.StreamHandler()  # stderr
            err.setFormatter(fmt)
            logger.addHandler(err)
            logger.setLevel(logging.INFO)
            logger.propagate = False


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="daedalus-mcp", description="Daedalus MCP server (stdio).")
    parser.add_argument("--registry", help="vault registry (default ~/.config/daedalus/vaults.toml)")
    parser.add_argument("--state", help="session state (default ~/.config/daedalus/state.json)")
    parser.add_argument("--log-file", help="log file (default ~/.local/state/daedalus/mcp.log)")
    parser.add_argument("--config", help="caps (default ~/.config/daedalus/config.toml)")
    args = parser.parse_args(argv)

    setup_logging(Path(os.path.expanduser(args.log_file)) if args.log_file else default_log_path())
    activity.startup()
    server = build_server(args.registry, args.state, args.config)
    log.info("daedalus-mcp starting (pid %d)", os.getpid())
    try:
        server.run(transport="stdio", show_banner=False)
    finally:
        log.info("daedalus-mcp stopped")


if __name__ == "__main__":
    main()
