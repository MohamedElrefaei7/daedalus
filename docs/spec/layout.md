# The map of the code, file by file, and the test setup

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## Repo layout

```
daedalus/
├── CLAUDE.md                 # the contract: what every session needs
├── CONTEXT.md                # running log, key decisions, Up Next
├── pyproject.toml            # hatchling build, src/ layout; deps pyyaml, fastmcp (pinned), openai, keyring, prompt_toolkit, rich, markitdown (pinned, 4 local extras), fastapi, uvicorn, markdown-it-py, python-multipart
├── uv.lock
├── LICENSE                   # MIT
├── README.md                 # Mohamed writes every word of it; tests/test_readme.py runs its commands
├── docs/
│   ├── short-version.md      # the goal, the parts and what it isn't, on one page (was SPEC.md)
│   ├── spec/                 # commit 22e: this contract's detail, by topic; README.md there says where each section is
│   └── design/
│       └── workspace-prototype.html   # the workspace's visual reference: six and ten agents, plans, decisions, versions (sample data)
├── scripts/
│   ├── demo, demo.py         # a trip planner to record, in ~/daedalus-demo with settings and records of its own; again from the same point each time, with no activity in it
│   ├── demo-project/         # what it's made from: the code, its tests, and the vault's notes and agents
│   └── record, record.py     # opens it in a Chrome window without an address bar (that holds the token), 1440x900, dark, with a new profile
├── src/daedalus/
│   ├── places.py             # where Daedalus keeps its own files, and DAEDALUS_HOME
│   ├── new_cli.py            # `daedalus new <name> [folder]`: a project from the terminal, the first one too
│   ├── mcp_server.py         # daedalus-mcp: the stdio MCP server for the Claude desktop app
│   ├── activity_cli.py       # `daedalus activity [project] [--follow]` (commit 17a): the feed as sentences; read-only
│   ├── lint_cli.py           # `daedalus lint [project] [--all] [--json]` (commit 15): read-only; exit 1 on errors
│   ├── toolset.py            # the agent tools: daedalus-mcp (eighteen), the terminal agent (twelve; plus act and the orchestrator's ten in the browser; nineteen for an agent with a worktree)
│   ├── secrets.py            # API keys in the macOS Keychain (`python -m daedalus.secrets set|status`)
│   ├── queue_cli.py          # debug CLI for the queue (list/diff/apply/reject); the REPL replaces it
│   ├── state.py              # `python -m daedalus.state` entry point (logic in core/state.py)
│   ├── sandbox/              # every command an agent triggers runs here, under Seatbelt (commit 10a)
│   │   ├── marks.py          # commit 18a: each run's mark, and finding every process that carries it
│   │   ├── runner.py         # run(session, argv, worktree) -> RunResult: checks, preflight, venv, execute
│   │   ├── profile.py        # the SBPL profile; every path a realpath passed with -D
│   │   ├── exec.py           # the one place a process is spawned: own session, killpg, rlimits, output tails
│   │   ├── packages.py       # commit 26a: a page's npm packages: installed once from the lock, links and caches for each copy
│   │   ├── approved.py       # commit 26a: the settings and locks Daedalus wrote for what he approved
│   │   ├── adding.py         # commit 26a: writing a plan's packages and checks into its copy, as one commit
│   │   ├── venv.py           # ~/.cache/daedalus/venvs/<project>-<sha12 of uv.lock>, via uv sync --frozen
│   │   ├── config.py         # daedalus.toml ([sandbox] allow, timeout_s, allow_localhost)
│   │   └── __main__.py       # python -m daedalus.sandbox run --project <name> -- <argv>
│   ├── app/                  # the command layer (commit 14a): every slash command and the chat, for both front ends
│   │   ├── frontend.py       # the front-end interface: emit(event), confirm(prompt, choices), stream(); the event types
│   │   ├── state.py          # App: the session, the conversation, coder mode, /end's carry, ask(), the loop's view
│   │   ├── commands.py       # REGISTRY of every slash command, dispatch(), HELP, completions; no stdin, no print
│   │   ├── acts.py           # commit 16a: every command as acts (tier, schema, describe), act's tool, card prep and binding
│   │   ├── describe.py       # commit 16c: every human sentence the page shows
│   │   ├── startup.py        # commit 18a: what a starting front end clears up after a crash
│   │   ├── refs.py           # commit 16d: a highlight-to-ask reference, checked, and framed for DeepSeek
│   │   ├── orchestrator.py   # commit 19b: when the orchestrator runs, its eleven tools, and the basis an answer needs
│   │   ├── waiting.py        # commit 19b: the list that waits for Mohamed and "Handled for you", from the records; read-only but for Got it
│   │   ├── compare.py        # commit 25c: options side by side: how much extra work each is, and which three he sees
│   │   ├── about.py          # commit 25c: what he writes under a decision: a question, or his own answer
│   │   ├── errors.py         # commit 21a: whose lint errors are whose, each in exactly one place; read-only
│   │   ├── workspace.py      # commit 17b: the workspace's graph, agent cards and windows; read-only
│   │   ├── newproject.py     # commit 26b: what "New project" says before anything is made
│   │   ├── ideas.py          # commit 26c: what's still open in his idea, found in the background and checked, and the card that shows it
│   │   ├── newagent.py       # commit 23c: what "Add an agent" offers, and what would surprise Mohamed; read-only
│   │   ├── plainplan.py      # commit 23d: a plan in plain words: what it adds, who does it, in which order, and what it costs; read-only
│   │   ├── planner.py        # commit 23e: a plan the orchestrator and Claude write together: the rounds, the pauses, and what each of Claude's calls does
│   │   ├── standing.py       # commit 24.0: how every plan stands right now, for the orchestrator's calls and under what it says
│   │   ├── versioning.py     # commit 25.0: when a version action is carried out and when he's asked first
│   │   ├── versioncontrol.py # commit 25a: the agent on the Versions page: what he said, what it does with it, and finished work that needs him
│   │   ├── ready.py          # what the computer itself lacks: DeepSeek's key, Claude signed in
│   │   ├── strip.py          # commit 25d: the strip above the graph: what needs him, what's at work, what was added; read-only, no model
│   │   ├── versiontree.py    # commit 25b: the project's history as a tree, where each line stands, and what one of them is; read-only
│   │   ├── reading.py        # commit 24a: what a planning step says Claude read, from the file's own description
│   │   ├── briefing.py       # commit 23e: the orchestrator's part in it: the briefing, its answers, its look at the plan, and Claude's instructions
│   │   ├── connection.py     # commit 23e: the six tools Claude has while it plans, over HTTP for one conversation
│   │   ├── looking.py        # commit 23e: the read tools the briefing has; read-only
│   │   ├── planpage.py       # commit 20a: the Plans page, every plan and one plan, from the records, with what he can do about it (20b); read-only
│   │   └── panels.py         # what more than one part of the page shows (commit 14b): Claude's reads, a plan, the worktrees, a note; read-only
│   ├── web/                  # `daedalus ui` (commit 14a): the browser front end
│   │   ├── server.py         # FastAPI + uvicorn on 127.0.0.1, the guard, the WebSocket, idle exit, ui.lock; ACTIONS, uploads, the watcher
│   │   ├── house.py          # commit 26.0: one room per project behind the one page: switching, the project menu, idle, closing
│   │   ├── protocol.py       # the WebSocket events (v1) as dataclasses, and their validator
│   │   ├── cards.py          # commit 16a: the Actor that runs act, and the Desk of action cards only Mohamed's click completes
│   │   ├── render.py         # server-side HTML: markdown-it-py with HTML off, links http/https/mailto only
│   │   └── static/           # no build. The page: index.html, colors.css, workspace.css, workspace.js; the graph: graph.js, seats.js (every position on it), names.js, turn.js, wires.js, routes.js (how lines go round agents), slots.js, targets.js; the top bar: rings.js, phrases.js; strip.js (the strip above the graph); the windows: windows.js, feed.js, decisions.js, items.js, compare.js (options side by side), questions.js, runs.js, cards.js, split.js, agentcard.js (the cards, and an agent's lint errors), panel.js (the cards' rows and height), newagent.js (the form that adds an agent), ask.js, uploads.js; the Plans page: plans.js, idea.js (his idea, the first card), talk.js (asking for a plan, and the conversation), checkup.js, route.js; the Versions page: versions.js, tree.js, treelayout.js (where everything on it sits); drawer.js, dom.js, careful.js (no accept in a button's first second); api.js (asks the server, and asks again when the answer is another project's), boot.js, session.js, token.js; michroma.woff2, and michroma-ofl.txt, which has to go with it
│   ├── terminal/             # `daedalus`: the REPL (commit 5), now one front end over app/ (commit 14a)
│   │   ├── repl.py           # Repl: the front-end interface with rich and prompt_toolkit; main() is the script
│   │   ├── agent.py          # tool specs, the 12-round tool loop, reasoning_content kept in history
│   │   ├── deepseek.py       # OpenAI SDK client for DeepSeek: streaming, accumulation, errors, retries
│   │   ├── meter.py          # token estimates, worst-case cap check, the meter line, interrupted calls
│   │   ├── claude.py         # commit 23e: Claude Code as a child: its environment, its command, the check of its start-up message, and its end
│   │   ├── ledger.py         # spend ledger (SQLite, WAL): reservations, spent(), caps
│   │   ├── pricing.py        # the price table, peak windows (UTC), cost(), worst_case()
│   │   ├── prompts.py        # the byte-stable system prompt
│   │   ├── obsidian.py       # the Obsidian bridge: /open by path, /here via `obsidian eval`
│   │   ├── asking.py         # commit 19a: the short, read-only call that answers another agent's question
│   │   ├── loop.py           # the coding loop: /goal, iterations, check-ins, run state, report, lessons
│   │   ├── planrun.py        # /run: an approved plan's tasks as loop runs, joining one branch; preflight; read_runs
│   │   ├── closing.py        # commit 20b: a plan's work in the end: added (`versions`), discarded, its copies cleaned up
│   │   ├── linting.py        # commit 21a: what a try's changes add: the project's linter (sandboxed), suppressions, settings, its notes
│   │   ├── followed.py       # commit 22a: whether a finished task did what was decided: what applied, the orchestrator's verdicts, the quoted lines checked
│   │   ├── lastlint.py       # commit 23.0: every file a plan changed linted once more after its last task, on the final code
│   │   ├── fixes.py          # commit 21a: Fix: an idle agent fixes the errors in its own files, on his click
│   │   ├── versions.py       # commit 25.0: what can be done to the project itself; the one place main moves, and finished work added by his setting
│   │   ├── sending.py        # commit 25.0: sending the project to GitHub, after a look for keys in everything that would go
│   │   ├── trying.py         # commit 25.0: running something before it's in, in its own folder and the agents' sandbox
│   │   ├── uptodate.py       # commit 22c: Bring up to date: an agent settles a finished plan's conflicts with main, in a copy
│   │   ├── suite.py          # commit 22e: the whole suite, once per version of the code; the only code that runs it
│   │   ├── checkup.py        # commit 22e: what a plan needs from the project, whether it's there, and what Do it does
│   │   ├── schedule.py       # commit 18c: which of a plan's tasks runs when; it knows only names and states
│   │   └── config.py         # ~/.config/daedalus/config.toml: model, effort, max_tokens, caps
│   └── core/                 # the safety core
│       ├── schema.py         # SCHEMA: single source of truth for frontmatter
│       ├── firsttime.py      # the project list and the shared vault, made when there are none
│       ├── registry.py       # vaults.toml loading + validation; register/unregister_project (tomlkit)
│       ├── roles.py          # commit 18b: the agents, read from the vault's agents/ notes every time
│       ├── session.py        # Session dataclass, Area enum
│       ├── state.py          # state.json -> Session (load_session, save_state, set_active/pull/drop) + CLI
│       ├── lifecycle.py      # /new: vault from template, path-limited init commit, register; full rollback
│       ├── playbook.py       # commit 16a: the shared vault's PLAYBOOK.md: seeded once, capped, never cut silently
│       ├── policy.py         # Op enum, authorize(), authorize_command() (rule 7, pinned to the venv), secrets (rule 8): the eight rules
│       ├── scope.py          # commit 16f: what an agent's edit to an accepted note may change (the edit scope)
│       ├── notes.py          # frontmatter parsing + schema validation (NoteSchemaError)
│       ├── links.py          # wikilink extraction + Obsidian-style resolution
│       ├── index.py          # SQLite FTS5 search index
│       ├── errors.py         # ProposalError and its subclasses
│       ├── gitrefs.py        # which commit a branch or a checkout is at, read from git's files; anything unusual is asked of git
│       ├── vaultio.py        # write lock, fd-relative file ops, path-limited git commits
│       ├── queue.py          # proposal queue (SQLite, WAL) + crash reconciliation
│       ├── apply.py          # apply, apply_changes (several paths, one commit), reject, pending, diff
│       ├── gate.py           # the design-decision gate: check_basis, find_precedent, propose_with_basis
│       ├── accept.py         # ask_user's question, /answer (an agent's question too), /promote, /takeback
│       ├── titles.py         # commit 24a: a decision is called by the question he answered; /titles
│       ├── messages.py       # commit 19a: what agents ask and tell each other, one row each, in the queue
│       ├── items.py          # commit 19b: what waits for Mohamed: one row each, no facts stored
│       ├── freenotes.py      # commit 19c: the working notes agents write without a click, their mark, and Undo
│       ├── ingest.py         # /add: local documents into sources/ as markdown (MarkItDown)
│       ├── samenote.py       # commit 24b: whether a note still says what it said when it was committed
│       ├── history.py        # commit 25.0: git for the version actions: new commits beside the checkout, and main only ever forward
│       ├── versions.py       # commit 25.0: the records of those actions, what he was asked, and his settings
│       ├── rework.py         # commit 25c: a stuck part worked on another way, when nothing he'd notice changes
│       ├── worktree.py       # agent worktrees: create, list, diff, commit, merge (yours), drop
│       ├── goals.py          # goal notes and plan tasks: the launch rule, done_when under rule 7, pytest counts, honest-done guards
│       ├── plans.py          # plans from Claude: validate_plan (every error at once), submit, revise, status, list, approve_plan
│       ├── plain.py          # commit 23d: what a text he reads may say: lengths, garble, and wording made from the records
│       ├── planning.py       # commit 23d: what he asked Claude to plan or to change, in his words, until a plan comes of it
│       ├── planruns.py       # plan run state in the queue (schema v5): runs, tasks, stored baselines, the run lock
│       ├── context.py        # what Claude reads in its own app (commit 13): the boundary round the briefing, where_is, the read log, read windows
│       ├── alive.py          # commit 18a: which daedalus processes are still running
│       ├── activity.py       # the activity feed (commit 17a): who does what, recorded at the core; its own SQLite file
│       ├── beginning.py      # commit 26b: a project from nothing, all of it or none
│       ├── idea.py           # commit 26c: his idea: read, kept, saved by him alone, quoted; what's open in it, and placeholders
│       ├── sources.py        # commit 26c: where each line of what a plan adds comes from; what has no source becomes his choice
│       ├── checks.py         # commit 26a: a project's checks, and what a report by test name says
│       ├── needs.py          # commit 26a: the packages and checks a plan brings, and what agents may not write
│       ├── weblinks.py       # commit 26a: what a page, a script and a style use
│       ├── codelint.py       # commit 21a: reading linters' output, and the one table of what silences or loosens each
│       ├── lint.py           # lint (commit 15): every check, read-only; Finding(check, severity, path, line, message, fix)
│       └── tools.py          # note read tools; list_files/read_code; propose_*; write_log; edit/write/delete_code
├── templates/
│   ├── project-vault/        # copied wholesale to create a project vault
│   ├── more-agents/          # agents he can add when he starts a project
│   └── shared-vault/         # copied to create ~/daedalus/shared/
└── tests/
    ├── test_templates.py     # template contract test
    ├── test_contract.py      # commit 22e: CLAUDE.md stays short, and every link in it and in docs/spec/ resolves
    ├── core/                 # one file per core part, test_bench.py, test_write_integrity.py
    ├── mcp/                  # daedalus-mcp via FastMCP's in-memory client, plus a stdio subprocess test
    ├── sandbox/              # runner unit tests (fake executor); test_live.py and test_live_web.py are marked `sandbox`
    ├── terminal/             # recorded SSE streams through httpx2.MockTransport; no live calls
    └── web/                  # the browser server through FastAPI's TestClient (HTTP and WebSocket); js/ runs with `node --test` if Node is installed

Test helpers live in plain modules (`tests/terminal/fakes.py`, `tests/terminal/computer.py` (a computer with uv, Node and npm, without any of them), `tests/mcp/mcp_helpers.py`), not in conftest:
pytest binds `conftest` to whichever folder's it imported last. Every conftest re-exports the core helpers.
```

Run the tests with `uv run pytest`, which uses every core (pytest-xdist, `--dist worksteal`; `-n0` runs one process, for a debugger or a profile). So **a test never depends on order, on another test's leftovers, or on the length of its temp path**. The test worlds are built once per run, shared by every worker and cloned per test (`golden`, `clone_tree`, APFS copy-on-write), and `git` starts through posix_spawn in tests only (`_spawned_git`): both are in `tests/core/conftest.py`. **A fixture many tests start from is a stage** (`staged(root, name, change)`): what it changes is done once and cloned, so `change` may only write files and commit, and nothing in it may depend on where the world is. **A test starts with the queue and the ledger already made**; one that tests how they're made or migrated is marked `new_state` and gets an empty folder. **A passed test's folder is deleted by the run's one sweeper process** (`throw_away`), since eight workers deleting at once was the slowest thing in the suite; a failed test's folder stays. **`uv run pytest --quick`** (`tests/conftest.py`) leaves out the tests that took 0.3 s or more in the last whole run, whose times that run wrote to `.pytest_cache`; one that's new or didn't pass always runs. It says how many it left out, and it never stands for the whole suite, which runs before every commit. Helpers a test imports from `conftest` are listed once, in its `HELPERS`. A few tests have time limits (the search benchmark, lint over 1,000 notes, lock release) and fail on a throttled machine, such as behind a full-screen game; `--durations=10` is in the default addopts, so the ten slowest tests always print. The default addopts also deselect the live sandbox tests: run them on purpose with `uv run pytest -m sandbox`. They run the real `sandbox-exec` with scratch2's real venv, and **fail, never skip**, if the sandbox is unavailable.
