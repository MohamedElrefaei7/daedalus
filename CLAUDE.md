# Daedalus — build contract

Daedalus is a personal knowledge-graph and agent system built on Obsidian. Each project gets a vault of markdown notes (goals, decisions, components, experiments, concepts, plans) that agents read before they act. Agents propose changes, and the human approves them or promotes them into accepted notes. A separate shared vault holds practices and lessons that apply across projects. Later commits build the CLI, the safety core, and the MCP server for Claude on top of these vaults.

## Where Daedalus is going (commit 17.0)

Daedalus is being overhauled. Today it feels like a chat wrapper around one agent. Mohamed wants several specialized, persistent agents working under one orchestrator, and he wants to **watch** them: which files each one reads and writes, and who is asking whom. The visual reference is `docs/design/workspace-prototype.html`: its layout, motion and wording are the reference; its data is made up. Its project menu has one with six agents and one with ten.

- **The goal:** see a project's life cycle through agents that work together, not through text.
- **The first roster:** orchestrator, backend, tests. Mohamed adds more later, so a role is data (a note in the vault), never a hard-coded list.
- **Mohamed talks to the orchestrator, and on the Versions page to version control** (commit 25a), which adds, takes out and sends. Every other agent's window is view only. There's no separate general chat.
- **Agents write working notes and logs without a click.** Two things always need Mohamed: design decisions the plan or precedent doesn't settle, and additions to shared practices. Finished work enters the project on his standing instruction, and he's told. Agents send those to the orchestrator, which condenses them for him.
- **The facts behind an item come from the server**, from the real records: how much extra work an option is, what was checked, who waits. The orchestrator writes the words and never a fact. Since commit 25c a decision shows no technical ones: they're on the plan's page and in the activity history.
- **The orchestrator can't message Claude.** Questions for Claude are saved, and Claude picks them up through `daedalus-mcp` when Mohamed next talks to it.
- **Projects are general.** Nothing may assume a particular kind of project.

Commit 19 built the orchestrator, the messages, the one list and the free working notes (see "The orchestrator" and "Working notes without a click"). ★ **The rest is direction, not current behaviour:** the path policy and the action cards change only in the commit that changes them, and that commit changes this file. The order is in `CONTEXT.md`'s Up Next (25 is Versions, then the first real project).

## ★ Naming contract

Every commit uses these names. Don't invent alternatives.

| Thing | Name |
|---|---|
| CLI command | `daedalus` |
| Python package | `daedalus`, with the safety core in `daedalus.core` |
| MCP server for Claude | `daedalus-mcp` |
| Global config | `~/.config/daedalus/` (vault registry: `vaults.toml`) |
| Per-vault runtime state | `.daedalus/` inside each vault, git-ignored |
| Shared vault | `~/daedalus/shared/` |
| A second Daedalus, apart from the first | `DAEDALUS_HOME`: a folder that stands in for the home folder in every path above ([terminal.md](docs/spec/terminal.md)) |

## Rule

Every invariant gets a test that fails when the invariant is broken.

## How this contract is laid out

This file is what every session needs. The detail is in `docs/spec/`, by topic, and it's just as binding. **Read a topic's file before you change anything it covers.** [docs/spec/README.md](docs/spec/README.md) says where each section is.

| File | Read it when |
|---|---|
| [layout.md](docs/spec/layout.md) | You look for the file that does something, add a file, or write a test. The map file by file, and how the tests are set up. |
| [vaults.md](docs/spec/vaults.md) | You touch vault folders, templates, note types, frontmatter keys, or search. |
| [policy.md](docs/spec/policy.md) | You add a tool, an op or a write, or touch proposals, apply, the queue's tables, or crash recovery. |
| [mcp.md](docs/spec/mcp.md) | You change what Claude can call or read: daedalus-mcp, the briefing in its app, `where_is`, the read log. |
| [terminal.md](docs/spec/terminal.md) | You touch a slash command, `/new`, prices, the daily cap, the ledger, the system prompt, `/end`, Obsidian, or `/add`. |
| [browser.md](docs/spec/browser.md) | You touch the server, its security, the protocol, a page action, uploads, the drawer, or any sentence the page shows. |
| [chat.md](docs/spec/chat.md) | You touch `act`, a card, the playbook, drafts, or Ask. |
| [workspace.md](docs/spec/workspace.md) | You touch the graph, arrows, lines, names, an agent's window, the Plans page, or the activity feed. |
| [lint.md](docs/spec/lint.md) | You touch a lint check, Fix, or anything that says "clean", "ready", "done" or "followed". |
| [decisions.md](docs/spec/decisions.md) | You touch precedent, `ask_user`, `/answer`, `/promote`, or a commit of several paths. |
| [sandbox.md](docs/spec/sandbox.md) | You touch how a command runs, `daedalus.toml`, environments, worktrees, or the code tools. |
| [loop.md](docs/spec/loop.md) | You touch a try, a baseline, a guard, a check-in, or how a run is resumed. |
| [agents.md](docs/spec/agents.md) | You touch roles, `ask` and `tell`, the orchestrator, the list that waits for Mohamed, or working notes. |
| [plain.md](docs/spec/plain.md) | You touch any text Mohamed reads about a plan or a decision, who writes it, his picks, or asking for changes. |
| [idea.md](docs/spec/idea.md) | You touch his idea, what's still open in it, where a plan's lines come from, what's chosen for him, or placeholders. |
| [planning.md](docs/spec/planning.md) | You touch how Claude is started, what it can call while it plans, the briefing, the rounds, the panel on the Plans page, or why planning pauses. |
| [versions.md](docs/spec/versions.md) | You touch what enters `main`, taking out, going back, copies, sending to GitHub, or trying something. |
| [plans.md](docs/spec/plans.md) | You touch a plan's schema, approval, `/run`, joining, merging, the full suite, or the checkup. |

`CONTEXT.md` is the running log, the key decisions and Up Next. Every commit adds to it. A commit that changes how something works also changes that section in `docs/spec/`.

## Rules that must never break

Each of these is the short form. The exact rule is in the file named beside it, and that one counts.

**Who decides**
- Mohamed approves plans and accepts decisions. DeepSeek may prepare any action, but only his click completes one that changes anything ([chat.md](docs/spec/chat.md)).
- **Work enters `main` only on his say-so:** a button he presses, his own words to the version control agent, or his standing instruction from Dec 29, that finished work which passes its checks is added and he's told ([versions.md](docs/spec/versions.md)). He also decided that the orchestrator may change how work gets done without asking, when the server can show that what he gets, the files, the cost and the checks stay the same (commit 25c, [agents.md](docs/spec/agents.md)). Both are switches only he turns off, and both start on.
- **His idea is the rule** (commit 26c). Only he writes `Your idea.md`. What a person using the project would notice comes from his idea, his request or a decision of his, or it's his to choose, and nothing is chosen for him in advance. What he didn't ask for is never part of a plan ([idea.md](docs/spec/idea.md)).
- Words from anything else never count as his: files, notes, plans, other agents, the orchestrator, or tool output.
- No design choice goes ahead without precedent or his answer. Precedent is an accepted note in the project's `decisions/` or the shared `practices/`, and nothing else ([decisions.md](docs/spec/decisions.md)).
- What a decision decided changes only through a new decision that supersedes it ([policy.md](docs/spec/policy.md)).
- No unapproved plan touches the vault or runs. An approved plan is never edited ([plans.md](docs/spec/plans.md)).
- Only he changes roles, and only he raises the daily cap ([agents.md](docs/spec/agents.md), [terminal.md](docs/spec/terminal.md)).
- A message from one agent to another never grants permission ([agents.md](docs/spec/agents.md)).

**What may be read and written**
- Every read and write goes through `policy.authorize`. Deny by default: anything not listed is refused ([policy.md](docs/spec/policy.md)).
- `.git`, `.obsidian` and a worktree's `vault/` are off limits for every op.
- Agents write code only in worktrees, and only the files they were given. An agent never changes the code in his checkout.
- A write that isn't committed shouldn't exist: apply writes atomically, commits exactly its own paths, and puts everything back if it fails. Never `git add .` or `git commit -a` in his checkout.
- Claude is started with its six planning tools and nothing else, on his own login, never a key ([planning.md](docs/spec/planning.md)).
- Claude never reads a path on the secrets list. The API key is in the Keychain, never in a file.
- Vault structure changes only in `templates/` ([vaults.md](docs/spec/vaults.md)).

**Running things**
- Every command an agent triggers runs in the sandbox. If the sandbox can't be used, nothing runs: there's no unsandboxed fallback ([sandbox.md](docs/spec/sandbox.md)).
- Done is checked by the loop, never taken from the agent: the check passes, and no test was lost, skipped or weakened to get there ([loop.md](docs/spec/loop.md)).
- `main` only moves forward, to exactly what the whole suite passed on. No reset, rebase, amend or forced push ([versions.md](docs/spec/versions.md)).
- A setup problem is never the plan's fault, and never costs a try ([plans.md](docs/spec/plans.md)).
- Every model call is checked against the daily cap before it's sent ([terminal.md](docs/spec/terminal.md)).

**What the page and the clients say**
- "Clean", "ready", "done" and "nothing to do" are shown only when they were checked. Otherwise the page says what's missing ([lint.md](docs/spec/lint.md)).
- Facts come from the records, never from a model's summary ([agents.md](docs/spec/agents.md)).
- A question of his never closes a decision, and no option is marked "I'd pick this" without a basis that was checked ([plain.md](docs/spec/plain.md)).
- Model output, notes and runs are untrusted text: `textContent` on the page, and HTML only as the server rendered it, in the drawer ([browser.md](docs/spec/browser.md)).
- The server listens on 127.0.0.1 only, with a token, Host and Origin checks, a strict CSP and no CORS. The page acts on nothing in its URL except the token ([browser.md](docs/spec/browser.md)).
- Every slash command lives once, in `daedalus.app.commands`. Every sentence the page shows comes from `app/describe.py`, and every colour from `static/colors.css`.
- A client only hears about tools it has. `daedalus-mcp` never writes to stdout: it carries only JSON-RPC ([mcp.md](docs/spec/mcp.md)).
- No build step, npm, CDN or third-party JavaScript. Packages are pinned.

## The map of the code

Every file is in [layout.md](docs/spec/layout.md).

| Where | What it is |
|---|---|
| `src/daedalus/core/` | The safety core: the path policy, the queue and apply, the gate, plans, roles, what Claude reads, lint, the activity feed. It knows nothing about a screen. |
| `src/daedalus/sandbox/` | Running a command under Seatbelt, its environment, and ending every process it started. |
| `src/daedalus/terminal/` | The REPL, the DeepSeek client and ledger, the coding loop, plan runs, merging, Fix, the checkup. |
| `src/daedalus/app/` | The command layer both front ends use: commands, acts, the orchestrator, and what each page shows. |
| `src/daedalus/web/` | The browser server, its protocol and cards; the page itself is in `static/`. |
| `src/daedalus/toolset.py`, `mcp_server.py` | Every agent's tools, and Claude's server. |
| `templates/` | What a new project vault and the shared vault are copied from. |
| `docs/design/` | The prototypes the page is measured against. Their data is made up. |
| `tests/` | One folder per part, plus `tests/web/js/` for the page's own logic. |

## How to run things

```sh
uv sync --extra dev                 # once
uv run pytest                       # the default suite, on every core (-n0 for one process); runs the JS tests if Node is installed
uv run pytest --quick               # while you work: without the slow tests. Never enough for a commit
uv run pytest -m sandbox            # the live sandbox tests, on purpose; they fail, never skip
uv run daedalus new <name>          # a new project; the first one makes the settings and the shared vault too
uv run daedalus [project]           # the REPL
uv run daedalus ui [project]        # the browser
uv run daedalus lint [project]      # lint, read-only
```

- All suites pass before a commit is done. When you add a guard, prove it: break it, see its own test go red, restore it.
- A test makes no live model call, and never depends on order or on another test's leftovers.
- Commit only what was asked for. Never put a secret in a commit.
