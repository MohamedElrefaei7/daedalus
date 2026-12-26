# daedalus-mcp, the tools Claude has, and its context sets

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## daedalus-mcp

The MCP server for the Claude desktop app, in `src/daedalus/mcp_server.py` (FastMCP, pinned in `pyproject.toml`), run over stdio as `daedalus-mcp`. It's a thin layer over `daedalus.core`: every tool goes through the same session, path policy, and queue. The tool bodies and descriptions live in `daedalus.toolset`, shared with the terminal agent.

**The exact tool set.** `get_scope`, `list_notes`, `read_note`, `search`, `backlinks`, `list_files`, `read_code`, `propose_note`, `find_precedent`, the two context tools `read_context` and `where_is` (commit 13), plus the five plan tools `submit_plan`, `revise_plan`, `plan_status`, `list_plans`, `read_runs`, and the two for saved questions, `open_questions` and `suggest_answer` (commit 19c) (eighteen, `toolset.MCP_NAMES`). Nothing else: never `apply`, `reject`, `propose_edit`, `ask_user`, `write_log`, or anything that applies or rejects. `tests/mcp/test_server.py::test_exact_tool_set` fails if a tool is added or removed.

- **The server sets `source="claude"`.** `propose_note`, `submit_plan`, and `revise_plan` have no `source` parameter, and their input schemas refuse extra arguments. With the source rule, a draft saying `source: human` is refused, so Claude can't present its work as the human's.
- **Never write to stdout.** Over stdio, stdout carries only JSON-RPC; one stray `print()` corrupts the stream. Logging goes to stderr and to `~/.local/state/daedalus/mcp.log`; the FastMCP banner is off. `test_stdout_is_only_json_rpc` runs the real script and parses every stdout line.
- **The session is loaded on every tool call, never cached,** so `python -m daedalus.state set-active <name>` takes effect on Claude's next call without restarting the app. So is the daily cap (`~/.config/daedalus/config.toml`, or `--config`), which bounds a plan task's `budget_usd`. Adding or changing tools does need a restart: quit the desktop app with ⌘Q and reopen it.
- ★ **Clients only hear about tools they have.** `tests/mcp/test_client_text.py` collects every fixed string each client can receive (Claude: tool and parameter descriptions, the server instructions, tool notes, and the refusal and invalid-plan texts a set of scenarios triggers; each DeepSeek profile: its preamble, tool descriptions, and fixed notes) and fails if one names a tool that client doesn't have. Slash commands (`repl.COMMANDS`) are Mohamed's: in Claude's text one may appear only in a sentence that names him. `run` counts as the tool only as `` `run` `` or `run(`. Shared core messages (the gate's refusals, `propose_note`'s "already exists") are worded for any client.
- **`find_precedent` advises each asker in its own terms.** With no precedent, the chat agent is told to `ask_user` and stop, and an agent at work to ask the orchestrator; Claude, which has no `ask_user`, is told to give the decision basis `"new"` in a plan, or to ask in its chat.
- **Refusals are tool errors, never crashes.** `PolicyError` becomes "Refused by rule N: <reason>. (path: ...)"; `NoteSchemaError`, `DraftInvalid` and other `ProposalError`s, `StateError`, `RegistryError`, `RefError`, and `ReadError` pass their messages through; anything else is logged with its traceback and returned as an internal error. Refusals are logged at INFO (FastMCP's own line for them is demoted to DEBUG), so ERROR in `mcp.log` always means a fault.
- ★ **The soft boundary** (commit 13, below): `read_note` and `read_code` (`toolset.REASON_TOOLS`, the two tools that return a note's or a file's contents) take an optional `reason`, which is required for a target outside the active context set. Every read through them is logged. The server builds its sessions with `deny_secrets` (rule 8).
- **Caps protect usage:** `read_code` returns at most 2,000 lines and 200,000 characters per call (page with `start_line`), `list_files` and `list_notes` at most 2,000 entries, `search` at most 50 hits. `read_code` refuses binary files (a NUL byte in the first 8 KB) and anything outside the active repo area, including its `vault/`.

The desktop app's entry, merged into `~/Library/Application Support/Claude/claude_desktop_config.json` under `mcpServers` with absolute paths (the app doesn't expand `~`):

```json
"daedalus": {
  "command": "/opt/homebrew/bin/uv",
  "args": ["--directory", "/Users/<you>/code/daedalus", "run", "daedalus-mcp"]
}
```

`daedalus-mcp --registry <toml> --state <json> --log-file <path> --config <toml>` overrides the defaults; tests use these.

## Context sets (commit 13)

★ **A context set is what Mohamed checks in for Claude to read first, in one call** (`daedalus.core.context`), which keeps Pro-plan usage down. Each set belongs to one project. An entry is either:
- **a vault note**, by stem or vault path, resolved with the link resolver (an ambiguous entry is refused, as with links) and stored as `vault:rel_path`; or
- **a code path** in the project's checkout: a file, or a folder meaning every tracked file under it, stored with a trailing `/`.

**Each entry is checked when it's added.** It must exist, and READ must allow it under a Claude-facing session, which brings in rule 8 and rule 4 (`.git`, `.obsidian`). It can't be a code path under the checkout's `vault/` (vault notes go in as notes, and the refusal names the note form). It can't match the secrets list. A folder skips its secret files and lists them as skipped, both when it's added and on every read. `/context add` is all or nothing: one refused entry means nothing is added, and every refusal is listed.

**Sets are state, not knowledge**, so they live in the queue database (schema v9, v10, v11), never in a vault, where a commit per toggle would bury real history. `context_active` holds one active set per project, as entries JSON, with the name of the saved set it was last loaded from or saved as. `context_sets` holds the saved sets. `context_windows` and `context_reads` are the read log. The enum-like columns are foreign keys to reference tables (`context_kinds`, `context_read_tools`, `context_window_openers`), following the v8 pattern. v9 only adds tables; v10 adds the `refused` and `refusal` columns to `context_reads`.

**`read_context()`** returns the active set's contents in one call, in a stable order: notes, then code, each sorted by path, a folder expanded with its files sorted, and a header line per file (`===== code src/x.py (1,234 chars) =====`). ★ **The hard cap is 100,000 characters, and nothing is ever cut.** A file that doesn't fit is omitted whole and listed by name, the packing goes on with later files, and an omitted file is never logged as read. The result also has a **manifest** of hints, not contents: the wikilinks and `code:` links of in-set notes that point outside the set, and every `CONTEXT.md` in the active vault and the code, plus **`allowed_commands`** (commit 13 follow-ups): the programs the project's `daedalus.toml` allows, exactly as the file lists them, with a note that a command written in a plan must start with one of them. `plan_status` returns the same. They're read from the file, never pulled out of free text, and `submit_plan`'s description says commands in task text must be on that list, because the sandbox refuses anything else. Every call opens a new read window. With an empty set, it says that Mohamed builds one with `/context add`.

**`where_is(query)`** answers "where is X implemented?" without contents. It returns at most 30 ranked candidates, each with its reasons: a `code:` link in a note whose name matches (4), a mention in a `CONTEXT.md` line (3), a search hit in a note that links code (2), and a path match (1). Scores add up across reasons. Given a code path instead, it lists the notes whose `code:` links point at it, or at a folder holding it. It's READ-only, and secrets are left out.

★ **The soft boundary** (`context.Reader`, one per daedalus-mcp process). `read_note` and `read_code` take `reason`.
- A target outside the active set with no reason, or a blank one, is a tool error ("an outside read needs a reason: …"). Nothing is read. The policy (rule 8 included) is checked before the boundary.
- **Every read is logged** in `context_reads`: project, window id, kind, target, tool, `in_set`, reason, characters returned, and time. That includes in-set reads and `read_context`'s own reads, where a folder returned whole is one read of the folder.
- ★ **Refused reads are logged too** (commit 13 follow-ups, schema v10): a `read_note` or `read_code` refused for a missing reason, by rule 8, or by the path policy gets a row with `refused = 1`, the refusal text Claude got, and any reason it gave, with **no content and no size** (`chars` is 0; a CHECK in the queue refuses a refused row with a size, and one without its refusal text). A refused read never counts toward the exploration budget, `context_used`, or the read-before-plan rule. A note that doesn't exist (`RefError`) isn't a refusal and isn't logged.
- ★ **The exploration budget** (`exploration_budget`, default 40,000) is soft. Once the outside reads in the current window pass it (counting the read just made), each outside read still succeeds, but its result **starts** with a `warning` key. The warning gives the total so far and the five outside paths read most, and tells Claude to ask Mohamed in chat whether to add them to the set. In-set reads never count.

★ **Read windows.** A window runs from the latest `read_context` call or from the server starting, whichever is later, **per project**: the `Reader` keeps one window id per project, and the log is always queried by project and window together, so another project's reads never count. One daedalus-mcp process can serve several Claude conversations, so a window can mix reads from more than one of them. That isn't solved in commit 13.

**The server, not Claude, records what was read.** That's what makes `context_used` (set by the server, refused from Claude) and the read-before-plan rule real checks; see Plans from Claude.

**REPL `/context`:**
- `/context` shows the active set: each entry with its size in characters and ≈ tokens (characters ÷ 4, always labelled ≈), then the total, with sizes first and the path whole at the end of the line. It warns above `context_soft_cap`.
- `add <entry>… [--with-code]` adds entries. `--with-code` also adds a note's `code:` paths, listing any it can't add as skipped. Note stems, vault paths, code files, and folders tab-complete through prompt_toolkit.
- `rm` (a folder takes the entries inside it along), `clear`, `save <name>` (which replaces a saved set of that name), `use <name>`, `delete <name>`, and `list`. Since commit 14b, `rm` of a code path inside a folder entry expands that entry, keeping every sibling (see "What the page may do").
- `log` shows the latest window's reads: refused reads first in their own group (tool, target, the refusal, any reason given; no sizes), then outside reads, each path with its total characters, its tools, and its reasons, most characters first, then in-set reads.
- `adopt` offers each outside path from the latest window that isn't in the set yet, one `y`/`n` per path. It reads a line, like the other confirmations.

**DeepSeek is unchanged.** The set is for Claude. The REPL's DeepSeek prompt is untouched, because adding a block would move the cache boundary. The agent has neither context tool nor `reason` (Up Next).
