# Daedalus — build contract

Daedalus is a personal knowledge-graph and agent system built on Obsidian. Each project gets a vault of markdown notes (goals, decisions, components, experiments, concepts, plans) that agents read before they act. Agents propose changes, and the human approves them or promotes them into accepted notes. A separate shared vault holds practices and lessons that apply across projects. Later commits build the CLI, the safety core, and the MCP server for Claude on top of these vaults.

## Where Daedalus is going (commit 17.0)

Daedalus is being overhauled. Today it feels like a chat wrapper around one agent. Mohamed wants several specialized, persistent agents working under one orchestrator, and he wants to **watch** them: which files each one reads and writes, and who is asking whom. The visual reference is `docs/design/workspace-prototype.html`: its layout, motion and wording are the reference; its data is made up, and **its colours are not final**.

- **The goal:** see a project's life cycle through agents that work together, not through text.
- **The first roster:** orchestrator, backend, tests. Mohamed adds more later, so a role is data (a note in the vault), never a hard-coded list.
- **The orchestrator is the only agent Mohamed talks to.** Every other agent's window is view only. There's no separate general chat.
- **Agents write working notes and logs without a click.** Three things always need Mohamed: design decisions the plan or precedent doesn't settle, additions to shared practices, and merges. Agents send those to the orchestrator, which condenses them for him.
- **A condensed item always shows the facts behind it, written by the server** from the real records. The orchestrator's summary sits beside those facts and never replaces them. This is 16a's action-card rule carried over.
- **The orchestrator can't message Claude.** Questions for Claude are saved, and Claude picks them up through `daedalus-mcp` when Mohamed next talks to it.
- **Projects are general.** Nothing may assume a particular kind of project.

Commit 19 built the orchestrator, the messages, the one list and the free working notes (see "The orchestrator" and "Working notes without a click"). ★ **The rest is direction, not current behaviour:** the path policy and the action cards change only in the commit that changes them, and that commit changes this file. The order is in `CONTEXT.md`'s Up Next (21 and 22).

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

## Repo layout

```
daedalus/
├── CLAUDE.md                 # this file
├── CONTEXT.md                # running log, key decisions, Up Next
├── pyproject.toml            # hatchling build, src/ layout; deps pyyaml, fastmcp (pinned), openai, keyring, prompt_toolkit, rich, markitdown (pinned, 4 local extras), fastapi, uvicorn, markdown-it-py, python-multipart
├── uv.lock
├── docs/
│   └── design/
│       └── workspace-prototype.html  # commit 17.0: the workspace's visual reference (sample data, colours not final)
├── config/
│   └── vaults.example.toml   # shape of ~/.config/daedalus/vaults.toml
├── scripts/
│   └── smoke_read.py         # live read-layer smoke test against the real registry
├── src/daedalus/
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
│   │   ├── venv.py           # ~/.cache/daedalus/venvs/<project>-<sha12 of uv.lock>, via uv sync --frozen
│   │   ├── config.py         # daedalus.toml ([sandbox] allow, timeout_s, allow_localhost)
│   │   └── __main__.py       # python -m daedalus.sandbox run --project <name> -- <argv>
│   ├── app/                  # the command layer (commit 14a): every slash command and the chat, for both front ends
│   │   ├── frontend.py       # the front-end interface: emit(event), confirm(prompt, choices), stream(); the event types
│   │   ├── state.py          # App: the session, the conversation, coder mode, /end's carry, ask(), the loop's view
│   │   ├── commands.py       # REGISTRY of every slash command, dispatch(), HELP, completions; no stdin, no print
│   │   ├── acts.py           # commit 16a: every command as acts (tier, schema, describe), act's tool, card prep and binding
│   │   ├── describe.py       # commit 16c: every human sentence the panels show (plans, reads, runs, worktrees, lint)
│   │   ├── startup.py        # commit 18a: what a starting front end clears up after a crash
│   │   ├── refs.py           # commit 16d: a highlight-to-ask reference, checked, and framed for DeepSeek
│   │   ├── orchestrator.py   # commit 19b: when the orchestrator runs, its ten tools, and the basis an answer needs
│   │   ├── waiting.py        # commit 19b: the list that waits for Mohamed and "Answered without you", from the records; read-only
│   │   ├── errors.py         # commit 21a: whose lint errors are whose, each in exactly one place; read-only
│   │   ├── workspace.py      # commit 17b: the workspace's graph, agent cards and windows; read-only
│   │   ├── layout.py         # commit 17b: every position in the graph, and the only code that decides one
│   │   ├── planpage.py       # commit 20a: the Plans page, every plan and one plan, from the records, with what he can do about it (20b); read-only
│   │   ├── panels.py         # what the browser's panels show (commit 14b): the tree, the set, reads, plans, a note; read-only
│   │   └── picker.py         # commit 16b: the Context tab's picker: read tools and propose_context, for the picker profile
│   ├── web/                  # `daedalus ui` (commit 14a): the browser front end
│   │   ├── server.py         # FastAPI + uvicorn on 127.0.0.1, the guard, the WebSocket, idle exit, ui.lock; panel ACTIONS, uploads, the watcher
│   │   ├── protocol.py       # the WebSocket events (v1) as dataclasses, and their validator
│   │   ├── cards.py          # commit 16a: the Actor that runs act, and the Desk of action cards only Mohamed's click completes
│   │   ├── render.py         # server-side HTML: markdown-it-py with HTML off, links http/https/mailto only
│   │   └── static/           # 17b workspace: index.html, colors.css, workspace.css, workspace.js, graph.js, turn.js, slots.js, feed.js, targets.js, windows.js, agentcard.js, decisions.js, items.js, questions.js, split.js and dom.js (20.0), route.js and plans.js (20a), drawer.js, michroma.woff2; the page before it: classic.html, style.css (all variables), app.js, boot.js, panels.js, tree.js, runs.js, lintview.js, session.js, token.js, cards.js, pick.js (16b), fold.js (16c), ask.js and layout.js (16d), chatlines.js (16e); no build
│   ├── terminal/             # `daedalus`: the REPL (commit 5), now one front end over app/ (commit 14a)
│   │   ├── repl.py           # Repl: the front-end interface with rich and prompt_toolkit; main() is the script
│   │   ├── agent.py          # tool specs, the 12-round tool loop, reasoning_content kept in history
│   │   ├── deepseek.py       # OpenAI SDK client for DeepSeek: streaming, accumulation, errors, retries
│   │   ├── meter.py          # token estimates, worst-case cap check, the meter line, interrupted calls
│   │   ├── ledger.py         # spend ledger (SQLite, WAL): reservations, spent(), caps
│   │   ├── pricing.py        # the price table, peak windows (UTC), cost(), worst_case()
│   │   ├── prompts.py        # the byte-stable system prompt
│   │   ├── obsidian.py       # the Obsidian bridge: /open by path, /here via `obsidian eval`
│   │   ├── asking.py         # commit 19a: the short, read-only call that answers another agent's question
│   │   ├── loop.py           # the coding loop: /goal, iterations, check-ins, run state, report, lessons
│   │   ├── planrun.py        # /run: an approved plan's tasks as loop runs, joining one branch; preflight; read_runs
│   │   ├── closing.py        # commit 20b: a plan's work in the end: merged (tested again if main moved), discarded, its copies cleaned up
│   │   ├── linting.py        # commit 21a: what a try's changes add: the project's linter (sandboxed), suppressions, settings, its notes
│   │   ├── fixes.py          # commit 21a: Fix: an idle agent fixes the errors in its own files, on his click
│   │   ├── schedule.py       # commit 18c: which of a plan's tasks runs when; it knows only names and states
│   │   └── config.py         # ~/.config/daedalus/config.toml: model, effort, max_tokens, caps
│   └── core/                 # the safety core
│       ├── schema.py         # SCHEMA: single source of truth for frontmatter
│       ├── registry.py       # vaults.toml loading + validation; register/unregister_project (tomlkit)
│       ├── roles.py          # commit 18b: the agents, read from the vault's agents/ notes every time
│       ├── session.py        # Session dataclass, Area enum
│       ├── state.py          # state.json -> Session (load_session, save_state, set_active/pull/drop) + CLI
│       ├── lifecycle.py      # /new: vault from template, path-limited init commit, register; full rollback
│       ├── playbook.py       # commit 16a: the shared vault's PLAYBOOK.md: seeded once, capped, never cut silently
│       ├── policy.py         # Op enum, authorize(), authorize_command() (rule 7, pinned to the venv), secrets (rule 8): the eight rules
│       ├── notes.py          # frontmatter parsing + schema validation (NoteSchemaError)
│       ├── links.py          # wikilink extraction + Obsidian-style resolution
│       ├── index.py          # SQLite FTS5 search index
│       ├── errors.py         # ProposalError and its subclasses
│       ├── vaultio.py        # write lock, fd-relative file ops, path-limited git commits
│       ├── queue.py          # proposal queue (SQLite, WAL) + crash reconciliation
│       ├── apply.py          # apply, apply_changes (several paths, one commit), reject, pending, diff
│       ├── gate.py           # the design-decision gate: check_basis, find_precedent, propose_with_basis
│       ├── accept.py         # ask_user's question, /answer (an agent's question too), /promote
│       ├── messages.py       # commit 19a: what agents ask and tell each other, one row each, in the queue
│       ├── items.py          # commit 19b: what waits for Mohamed: one row each, no facts stored
│       ├── freenotes.py      # commit 19c: the working notes agents write without a click, their mark, and Undo
│       ├── ingest.py         # /add: local documents into sources/ as markdown (MarkItDown)
│       ├── worktree.py       # agent worktrees: create, list, diff, commit, merge (yours), drop
│       ├── goals.py          # goal notes and plan tasks: the launch rule, done_when under rule 7, pytest counts, honest-done guards
│       ├── plans.py          # plans from Claude: validate_plan (every error at once), submit, revise, status, list, approve_plan
│       ├── planruns.py       # plan run state in the queue (schema v5): runs, tasks, stored baselines, the run lock
│       ├── context.py        # context sets (commit 13): entries, the store, read_context, where_is, the read log, read windows
│       ├── alive.py          # commit 18a: which daedalus processes are still running
│       ├── activity.py       # the activity feed (commit 17a): who does what, recorded at the core; its own SQLite file
│       ├── codelint.py       # commit 21a: reading linters' output, and the one table of what silences or loosens each
│       ├── lint.py           # lint (commit 15): every check, read-only; Finding(check, severity, path, line, message, fix)
│       └── tools.py          # note read tools; list_files/read_code; propose_*; write_log; edit/write/delete_code
├── templates/
│   ├── project-vault/        # copied wholesale to create a project vault
│   └── shared-vault/         # copied to create ~/daedalus/shared/
└── tests/
    ├── test_templates.py     # template contract test
    ├── core/                 # one file per core part, test_bench.py, test_write_integrity.py
    ├── mcp/                  # daedalus-mcp via FastMCP's in-memory client, plus a stdio subprocess test
    ├── sandbox/              # runner unit tests (fake executor); test_live.py is marked `sandbox`
    ├── terminal/             # recorded SSE streams through httpx2.MockTransport; no live calls
    └── web/                  # the browser server through FastAPI's TestClient (HTTP and WebSocket); js/ runs with `node --test` if Node is installed

Test helpers live in plain modules (`tests/terminal/fakes.py`, `tests/mcp/mcp_helpers.py`), not in conftest:
pytest binds `conftest` to whichever folder's it imported last. Every conftest re-exports the core helpers.
```

Run the tests with `uv run pytest`, which uses every core (pytest-xdist, `--dist worksteal`; `-n0` runs one process, for a debugger or a profile). So **a test never depends on order, on another test's leftovers, or on the length of its temp path**. The test worlds are built once per worker and cloned per test (`clone_tree`, APFS copy-on-write), and `git` starts through posix_spawn in tests only (`_spawned_git`): both are in `tests/core/conftest.py`. Helpers a test imports from `conftest` are listed once, in its `HELPERS`. A few tests have time limits (the search benchmark, lint over 1,000 notes, lock release) and fail on a throttled machine, such as behind a full-screen game; `--durations=10` is in the default addopts, so the ten slowest tests always print. The default addopts also deselect the live sandbox tests: run them on purpose with `uv run pytest -m sandbox`. They run the real `sandbox-exec` with scratch2's real venv, and **fail, never skip**, if the sandbox is unavailable.

## Templates are the source of truth

`templates/project-vault/` and `templates/shared-vault/` are the source of truth for vault structure: folders, `AGENTS.md`, `.gitignore`, and one note template per type. Change vault structure there and nowhere else. `tests/test_templates.py` guards them. The `SCHEMA` dict in `daedalus.core.schema` validates both the templates and live notes, and must agree with the block below.

## Path policy

Every read and write goes through `daedalus.core.policy.authorize(path, op, session)` (eight rules), which resolves the path with `os.path.realpath`, classifies it into exactly one area, and raises `PolicyError(rule, path, reason)` on refusal.

**Deny by default.** Every op has an explicit list of allowed areas and folders, and anything not listed is refused. Never write "allow unless it's X".

`Op`: `READ`, `PROPOSE`, `CREATE_LOG`, `WRITE_PLAN`, `USER_ACTION`, `WRITE_CODE`, `CREATE_ROLE`, `WRITE_NOTE`, `UNDO_NOTE`.

1. **Location.** Inside a registered vault, the active repo, or the worktree. The repo is read-only; its only write is `WRITE_CODE` in the worktree.
2. **Shared vault.** `READ`; `PROPOSE` into `inbox/`; `USER_ACTION` into `practices/` and `lessons/`.
3. **Pulled vaults.** `READ` only.
4. **Off limits for every op.** Any `.obsidian` or `.git` component (case-folded), and anything in `<worktree>/vault/`.
5. **Active vault writes.** `PROPOSE`: `inbox/`, `questions/`, `CONTEXT.md`, and (commit 16f) **edits to existing notes** in `decisions/`, `concepts/`, `components/`, within the edit scope below. `CREATE_LOG`: new files in `logs/`. `WRITE_PLAN`: `plans/`. `USER_ACTION`: `goals/`, `sources/`, `decisions/`, `components/`, `experiments/`, `concepts/`, `questions/` (since commit 8, so `/answer` can mark a question answered), `CONTEXT.md`. Never `AGENTS.md`, `templates/` or (commit 18b) `agents/`: ★ roles are Mohamed's, because an agent that could change its own `owns` could write anywhere. `CREATE_ROLE`, his "Add an agent", makes a new note in `agents/` and changes none. ★ `WRITE_NOTE` (commit 19c), an agent's own write with no click: `concepts/`, `components/`, and new files in `logs/`, within the edit scope; never for Claude. `UNDO_NOTE`, Mohamed taking one back: the same three. No proposal creates a note in `decisions/`, `concepts/` or `components/` (`policy.PROPOSE_EDIT_ONLY`: the target must exist), and none goes to `plans/` (approved plans are immutable), `logs/` (create-only), `experiments/`, `goals/`, `sources/` or a root file other than `CONTEXT.md`.

   ★ **The edit scope** (`core.scope`, commit 16f). The rule used to be inbox-only because nothing stood between a proposal and the vault but the queue. Now every proposal is a card only Mohamed's click completes, so an agent may propose edits to accepted notes. **Precedent stays locked**: what a decision decided changes only through a new decision that supersedes it, through the gate.

   | Folder | A proposal may change | Never |
   |---|---|---|
   | `decisions/` (any status) | Body sections other than `## Decision`; the link fields `related`, `shared_refs`, `project_refs`, `code` | The H1; the `## Decision` section; every other frontmatter key (`type`, `status`, `category`, `source`, `created`, …) |
   | `concepts/`, `components/`, `questions/` | Any body text; the link fields | Every other frontmatter key; renaming the file |
   | `plans/`, `logs/`, root files but `CONTEXT.md` | Nothing | |
   | Shared vault | Unchanged: `inbox/` only (rule 2) | |

   A section runs from its `## ` heading to the next; the `## Decision` section and the H1 are compared byte for byte, except blank lines at a section's end (so a section can be added after it); frontmatter keys are compared as parsed values. The check runs when the proposal is made (`tools._propose`), and **again at apply** (`apply.apply`) against the file on disk, so a queue row changed in between is refused and stays pending. The refusal is rule 5 and says what's allowed; for a decision's choice it adds "To change what was decided, propose a new decision that supersedes this one." The scope applies to every proposal, whatever its source (a human edits in Obsidian).
6. **Code.** `WRITE_CODE` only in the worktree, never in your own checkout, and only the files the agent was given (`Session.writes`, commit 18b): its task's `files`, or its role's `owns` for a goal or `/code`. The refusal names them.
7. **Commands.** `authorize_command(argv, project_config, venv) -> Path`. `argv` is a non-empty list of strings with no NUL bytes; `argv[0]` is a bare name (no `/`) in `daedalus.toml`'s `allow`; and it runs **only** as `<venv>/bin/<name>`, which must exist and be executable. The host's `PATH` never matters, so `/tmp/evil/pytest` is unreachable. An agent may also run only its role's `can_run` (`check_role_program`, commit 18b). The pinned path is returned unresolved, because a venv's `bin/python` is a symlink and Python finds its venv from the path it was started as.

8. **Secrets** (commit 13). A **Claude-facing** read never reads a path whose basename, or any segment below its area's root, matches the deny list, compared case-folded: `.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`, `*credentials*`, `*secret*`, `.netrc`, `.npmrc`, `.pypirc` (`policy.SECRET_PATTERNS`). A Claude-facing read is one whose `Session` has `deny_secrets` set, and daedalus-mcp builds every session that way. `authorize(…, Op.READ, …)` refuses with rule 8, so it holds for every daedalus-mcp read tool, not only sets. The listing tools (`list_files`, `list_notes`, `search`, `backlinks`, `find_precedent`, link resolution) leave such paths out (`policy.hidden`), so they list only what can be read. The list didn't exist before commit 13. It doesn't apply to the DeepSeek agent (Up Next). It's overbroad by design: a note named `api-secrets.md` is unreadable to Claude.

The `Session` is passed in explicitly to every core function. Only `daedalus.core.state` reads `~/.config/daedalus/state.json` (`{"active": "scratch", "pulled": []}`), and only front ends call it: `load_session()` builds a Session or raises `StateError` saying how to fix it; `save_state()` validates against the registry, then writes atomically. `python -m daedalus.state show | set-active <name> | pull <name> | drop <name>` is the stopgap until commit 6's `/vault` and `/pull`.

## Search index

One SQLite FTS5 database per vault at `~/.cache/daedalus/index/<sha1 of vault realpath>.sqlite`, never inside a vault. It's refreshed before each query by walking the vault and comparing each file's `(mtime_ns, size)`. The vault's top-level `templates/` holds templates, not notes: one walk (`index.walk_markdown`) skips it for search, link resolution, backlinks, and `list_notes` alike. A template stays readable by explicit path. ★ **One connection per vault per process, safe from any thread**: `open_index` caches it, opened with `check_same_thread=False`, and every refresh and query holds the index's own lock, because the browser runs each chat turn in a new worker thread (`test_the_index_works_from_any_thread`).

## Frontmatter schema

```yaml
# Base keys — required on every note type
type:          # must equal the template's filename stem
status:        # one of: draft, proposed, accepted, superseded
created:       # "{{date}}" in templates, filled by Obsidian
related:       # list of quoted wikilinks
shared_refs:   # list of quoted wikilinks into the shared vault
project_refs:  # list of quoted wikilinks into other projects
source:        # one of: human, deepseek, claude

# Extra required keys by type
component:  code              # list of repo-relative paths that implement it
goal:       done_when, max_iterations, budget_usd, checkin_every, protected
question:   options, answered # answered: false until resolved
plan:       spec, decisions, tasks
practice:   applies_to
lesson:     applies_to
agent:      name, specialty, owns, can_run # status: active or paused; no shared_refs or project_refs; only the human writes one
```

**`code:` on any note** (commit 13). `code` was a component's required key. Since commit 13 any note may carry it: a YAML list of paths, files or folders, relative to the project's checkout. Each path is checked when the note is proposed, and again when the proposal is applied. It's refused if it's absolute, escapes with `..`, is under `.git` or `.obsidian`, is under the checkout's `vault/`, or matches the secrets list. A path that doesn't exist yet is only a warning (`tools.code_link_problems`), because a note can describe code that's coming; dangling `code:` links are commit 15's lint. `where_is`, `read_context`'s manifest, and `/context add --with-code` use these links. `code` was already in `LIST_KEYS` and in every `types.json` (`multitext`), so it's still nine list keys and no vault changed.

**List-valued keys must be YAML lists:** `related`, `shared_refs`, `project_refs`, `protected`, `code`, `options`, `applies_to`, `owns`, `can_run`, `decisions`, and `tasks` (`schema.LIST_KEYS`). A string fails, even one that looks like `["x"]`, and so does a list item that is a whole list typed into one item (what Obsidian's Properties panel writes when the property's type isn't List). Both errors say to set the Obsidian property type to List and add each entry as its own item.

## Rule

Every invariant gets a test that fails when the invariant is broken.

## Writes: proposals, the queue, apply

Agents write a vault only through the queue: a proposal waits for Mohamed, and a working note (commit 19c, below) goes through the same steps at once. `propose_note`, `propose_edit`, and `propose_lesson` validate the draft against `SCHEMA` and write only to the queue. **The link rule.** A typed draft must link at least one other note. A typed draft is one for a typed folder, or one that declares a type elsewhere, such as an `inbox/` draft. Any of `related`, `shared_refs`, `project_refs`, or a body link counts, dangling links included (the note may not be written yet). A link to `AGENTS.md` or `CONTEXT.md` is refused, whether it resolves to one or just names one. A link that matches more than one note in its scope is refused too, and the error names the matches and their path-qualified forms (`[[decisions/x]]`). **Source is provenance.** A create's frontmatter `source` must equal the proposal's source. An edit may change it only when the proposal's source is `human`, so an agent may edit a human's draft but can't re-attribute it. ★ **So is `created`** (commit 16f). A model's new note (the `propose_note` and `propose_lesson` tools, for DeepSeek and Claude alike) gets the server's `created`, today's date, set in its frontmatter (`tools.stamp_created`); a `created` the model supplied is refused, so a draft can't be backdated. No agent edit changes `created`, in any folder (`notes.source_errors`). Notes the server writes itself (a question from `ask_user`, a plan's decisions) already set their own. The queue is SQLite at `~/.local/state/daedalus/queue.sqlite`, outside every vault, in WAL mode with short transactions. Content is capped at 256 KB.

**A write that isn't committed shouldn't exist.** `daedalus.core.apply.apply(session, change_id)`, in order:

1. Load the record; refuse unless it is `pending`, so a second apply is refused.
2. Re-authorize against the session passed in now, not the propose-time check.
   ★ Then lint's link checks (`link-dangling`, `link-ambiguous`, `link-root`) run on the note about to be written (`lint.note_link_errors`, commit 16.0), and any error refuses the apply with lint's own fix text, the proposal left pending. One link checker, used by lint and by apply. Propose-time still allows a dangling link (the note may not be written yet); apply doesn't.
3. Stale check. An edit's target must still hash to `base_sha256`; a create's target must still not exist. Otherwise mark it `stale` and refuse.
4. Mark the proposal `applying`, recording the target, its repo, and HEAD. Then write atomically, relative to a directory fd opened with `O_NOFOLLOW`: temp file, `fsync`, `os.replace`. Confirm `realpath(target)` is still the authorized path, or restore and refuse.
5. Commit exactly that path with `git commit --only -- <path>`. Never `-a`, never `git add .`.
6. If the commit fails, restore the previous content (or remove a create) and mark it `failed` with git's output.
7. Mark it `applied` and store `commit_sha`.

The commit message is `agent(<source>): <summary>`, a blank line, then the trailer `Daedalus-Change: <id>`. `write_log` creates `logs/<run_id>.md` with an exclusive create (`open(..., "x")`) and commits it at once as `log(<source>): <run_id>`; no approval is needed. Every vault write, whether apply, reject, or `write_log`, holds one write lock. It's an OS lock (`fcntl.flock`) on `~/.local/state/daedalus/write.lock`: the kernel releases it when the holder exits, crashes included, and the file's existence means nothing. It's re-entrant within one thread, never across two (commit 18c: agents are threads; plan approval holds it from its checks to its commit, around `apply_changes`).

**Queue statuses** (schema v15; v9 only adds the context-set tables, v10 two columns for refused reads, below, v11 the picker's tables, v12 two stop reasons, v13 `messages`, v14 `note_checks`, and v15 the `lint` item kind): `pending`, `applying`, `applied`, `rejected`, `stale`, `failed`, and `superseded` (a plan version replaced by its revision while still pending). ★ **Statuses are rows, not CHECKs** (v8). Every status and stop-reason column (`proposals.status`, `changesets.status`, `plan_runs.status` and `stop_reason`, `plan_tasks.status` and `stop_reason`) is a foreign key to a one-column reference table (`proposal_statuses`, `changeset_statuses`, `run_statuses`, `task_statuses`, `run_stop_reasons`, `task_stop_reasons`), filled from the tuples in `queue.reference_values()`, and `PRAGMA foreign_keys = ON` is set on every connection. Adding a status means adding it to its tuple and bumping `SCHEMA_VERSION`: every migration `INSERT OR IGNORE`s the reference rows, and no table is rebuilt (`test_a_migration_adding_a_status_changes_no_tables_ddl`). The older history is v3→v4, v5→v6 and v6→v7, each of which rebuilt a table only to change a CHECK. v8 is the last rebuild: one pass from any older version into the current definitions, rows kept, with `foreign_keys` off during the swap and `foreign_key_check` before COMMIT. `kind` and `source` keep their CHECKs, since they aren't statuses. Migration tests start from frozen old DDL (`tests/core/queue_fixtures.py`, v3 to v13), never from the current code, and check every column of every row, `foreign_key_check`, `integrity_check`, and that a failure partway leaves the old version intact.

**Crash recovery.** Every queue open reconciles `applying` records whose apply isn't running; "not running" means the write lock is free. If a commit with the proposal's `Daedalus-Change` trailer exists, the record is marked `applied` with that sha. Otherwise the old content is restored (or a create removed), the path unstaged, and the record marked `failed` with reason `interrupted`. A file changed after the crash is left alone.

A refused write leaves every vault's digest, every repo's HEAD, and the queue unchanged; `tests/core/test_write_integrity.py` checks this for every refusal path.

## daedalus-mcp

The MCP server for the Claude desktop app, in `src/daedalus/mcp_server.py` (FastMCP, pinned in `pyproject.toml`), run over stdio as `daedalus-mcp`. It's a thin layer over `daedalus.core`: every tool goes through the same session, path policy, and queue. The tool bodies and descriptions live in `daedalus.toolset`, shared with the terminal agent.

**The exact tool set.** `get_scope`, `list_notes`, `read_note`, `search`, `backlinks`, `list_files`, `read_code`, `propose_note`, `find_precedent`, the two context tools `read_context` and `where_is` (commit 13), plus the five plan tools `submit_plan`, `revise_plan`, `plan_status`, `list_plans`, `read_runs`, and the two for saved questions, `open_questions` and `suggest_answer` (commit 19c) (eighteen, `toolset.MCP_NAMES`). Nothing else: never `apply`, `reject`, `propose_edit`, `ask_user`, `write_log`, or anything that applies or rejects. `tests/mcp/test_server.py::test_exact_tool_set` fails if a tool is added or removed.

- **The server sets `source="claude"`.** `propose_note`, `submit_plan`, and `revise_plan` have no `source` parameter, and their input schemas refuse extra arguments. With the source rule, a draft saying `source: human` is refused, so Claude can't present its work as the human's.
- **Never write to stdout.** Over stdio, stdout carries only JSON-RPC; one stray `print()` corrupts the stream. Logging goes to stderr and to `~/.local/state/daedalus/mcp.log`; the FastMCP banner is off. `test_stdout_is_only_json_rpc` runs the real script and parses every stdout line.
- **The session is loaded on every tool call, never cached,** so `python -m daedalus.state set-active <name>` takes effect on Claude's next call without restarting the app. So is the session cap (`~/.config/daedalus/config.toml`, or `--config`), which bounds a plan task's `budget_usd`. Adding or changing tools does need a restart: quit the desktop app with ⌘Q and reopen it.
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

## The terminal: `daedalus`

`daedalus [project]` sets the active project (like `python -m daedalus.state set-active`), then starts a plain REPL: `prompt_toolkit` input with history, `rich` `Live` output. A DeepSeek agent answers with the daedalus tools. Commands:
- `/new <name> --repo <path>`, `/vaults`, `/vault <name>`, `/pull <name>`, `/drop <name>`, `/end`;
- `/open <note>`, `/here`, `/add <file>` (also `/upload <file>`, commit 14a);
- `/answer <question-id> <option-number | "free text">`, `/promote <inbox-note> [folder]`;
- `/wt new <slug>`, `/wt list`, `/wt diff <slug>`, `/wt merge <slug>`, `/wt drop <slug> [--force]`, `/code <slug> [agent]`, `/code off`;
- `/agent new <name>` (commit 18b); `/correct <id> <answer>` (commit 19b); `/claude <item>`, `/undo <id>` (commit 19c); `/checked <note>` (commit 21);
- `/fix <agent>` (commit 21a); `/goal <note> [agent]`, `/goal resume [guidance]`, `/goal list`, `/review lessons`;
- `/context`, `/context add <entry>… [--with-code]`, `/context rm <entry>…`, `/context clear`, `/context save <name>`, `/context use <name>`, `/context delete <name>`, `/context list`, `/context log`, `/context adopt` (commit 13; below);
- `/cost`, `/pending`, `/plans`, `/diff <id>`, `/approve <id>`, `/reject <id> <reason>`, `/run <plan>`, `/runs [plan]`, `/lint [project] [--all]`, `/help`, `/quit`.

`daedalus` isn't on your PATH: run it as `uv run --directory ~/code/daedalus daedalus [project]`, or `… daedalus ui [project]` for the browser (below). Since commit 14a the commands are the command layer's (`daedalus.app`), shared with the browser.

`queue_cli` stays as a debug tool. The REPL changes the session only through its own commands, which write `state.json` through `daedalus.core.state`; `daedalus-mcp` follows on its next call.

**Switching.**
- `/vault <name>` starts a **fresh conversation**: history is cleared, the system prompt is rebuilt, and the REPL says so. History about project A mustn't carry into B. The session id is kept, so the session spend cap carries over: it belongs to this terminal, not to a project.
- `/pull` and `/drop` change `pulled` and rebuild the system prompt, keeping history. Pulled projects stay read-only (rule 3).

**`/new <name> --repo <path>`** (`daedalus.core.lifecycle`), in order:
1. The name is valid under the registry's rules and not registered yet.
2. `--repo` is an existing git repo's top level, with no `.obsidian/` at its root (refused with the commit-1 message).
3. `<repo>/vault/` doesn't exist, or is empty.
4. `templates/project-vault/` is copied into `<repo>/vault/`, and `vault/.obsidian/types.json` is written: `created` a Date, and `related`, `shared_refs`, `project_refs`, `protected`, `code`, `options`, `applies_to`, `owns`, `can_run` Lists (`multitext`), so Obsidian's Properties panel writes real YAML lists. It's written byte for byte as Obsidian serializes it (2-space indent, no trailing newline). The templates hold no `.obsidian/`, so `/new` writes it.
5. Exactly `vault/` is committed (`git add -- vault`, then `git commit --only -- vault`) as `init: daedalus vault from template`, plus the repo's `.gitignore` when /new adds `__pycache__/` and `.pytest_cache/` to it (only the missing lines; a `.gitignore` with uncommitted changes, or one git doesn't track, is yours and left alone; rollback restores it). Anything else staged or modified in that repo stays as it was.
6. The project is registered.
7. The manual Obsidian step is printed: Open folder as vault on `<repo>/vault`, then turn on Templates and set Deleted files to system trash.

Any failure rolls back in reverse. Each undo is armed before its step and tolerates a half-done step:
- unregister;
- undo the init commit, only if it's still HEAD and touches only `vault/`: a soft reset (or deleting HEAD for a first commit), then `vault/` alone is dropped from the index;
- remove the copied folder.

**The registry** is written only by `registry.register_project` and `unregister_project` (only `/new` calls them). They edit with `tomlkit`, so comments, key order, and other entries survive byte for byte. They validate the new text with `load_registry` before an atomic replace, so an invalid result leaves the old file untouched. `unregister_project` refuses the active project and a pulled one.

**The API key lives in the macOS Keychain,** through `keyring`: service `daedalus`, account `deepseek`, never in a file. `python -m daedalus.secrets set deepseek` stores it (via `getpass`), and `status` says whether one is present without printing it. `DEEPSEEK_API_KEY` overrides the Keychain, for tests and CI. With no key, `daedalus` exits saying how to set one, before any client exists.

**Agent tools.** Exactly `get_scope`, `list_notes`, `read_note`, `search`, `backlinks`, `list_files`, `read_code`, `propose_note`, `find_precedent`, plus `propose_edit` and `propose_lesson` for `/end`, and `ask_user`: twelve. daedalus-mcp shares the first nine and adds the two context tools, the five plan tools and the two for saved questions; the agent never has those, since plans and context sets are Claude's. Coder mode has its own nineteen (below). The policy limits `propose_edit` to `CONTEXT.md`, `inbox/`, `questions/`, and existing notes in `decisions/`, `concepts/` and `components/` within the edit scope (rule 5), and `propose_lesson` to the shared `inbox/`. The schemas refuse extra arguments, and none has `source`: the agent code calls `propose_note` with `source="deepseek"`. Tool results are capped at 60,000 characters, with a truncation note. There are at most 12 tool rounds per user turn. Refusals go back to the model as the tool result, naming the rule. Schema errors that `read_note` reports are also shown in the terminal.

**Pricing** (`terminal/pricing.py`, one table with `checked: 2026-11-25`). USD per 1M tokens, off-peak; peak is double.

| Model | Cache-hit input | Cache-miss input | Output |
|---|---|---|---|
| `deepseek-flash` | $0.003 | $0.15 | $0.60 |
| `deepseek-v4-pro` | $0.022 | $0.66 | $1.98 |

- **Peak** is 01:00–04:00 and 06:00–10:00 UTC, Monday to Friday. Each window is half-open: 04:00:00 is off-peak.
- **All time math is in UTC.** The daily cap resets at 00:00 UTC.
- **Chinese public holidays are off-peak** in DeepSeek's billing, but they can't be known here. A weekday in a peak window is always priced as peak, which overestimates on holidays: the safe direction for a cap.
- **A call is priced at its start time.** Reasoning tokens are part of `completion_tokens` and bill as output.

**Requests.** OpenAI SDK, `base_url="https://api.deepseek.com"`, `stream=True` with `stream_options={"include_usage": True}`. `max_tokens` (default 8,000) and `reasoning_effort` (default `low`) are set on every request, never left to the API defaults (64K and `high`). `thinking` is enabled explicitly, and `tool_choice` is `auto` (`required` is a 400 in thinking mode). 429 and 5xx retry twice with backoff; 400, 401, 402, and 422 surface as clear messages. **`reasoning_content` is passed back:** every assistant message in history keeps it, because DeepSeek returns 400 on a tools request without it. That passed-back reasoning bills as input on every later call, which is why the default effort is `low`.

**Caps** (`~/.config/daedalus/config.toml`, defaults `session_cap_usd = 1.00`, `daily_cap_usd = 3.00`; an unknown key is an error; `ui_idle_minutes = 30` since commit 14a). **Worst case before every call:**
- The worst case assumes every input token is a cache miss and the full `max_tokens` is used, at the current period's rate. Input is estimated at 3.0 characters per token, then calibrated from the last call's billed `prompt_tokens`.
- If `spent_session + worst_case > session_cap` or `spent_today + worst_case > daily_cap`, the call is refused before any network I/O, and the message names the cap.
- The check and a worst-case reservation row are one SQLite transaction in `~/.local/state/daedalus/ledger.sqlite`. The ledger is the single source of truth, so two terminals share the daily cap, and so do agents working at once (`test_parallel_calls_never_pass_the_cap`).
- The row then settles to the billed usage (`estimated = 0`), or is deleted if DeepSeek never answered with a stream (nothing was billed).

**Interrupted streams are recorded as estimated.** On Ctrl-C, a dropped connection, or a stream with no usage chunk, the row settles to an estimate (`estimated = 1`): input all cache-miss, output from the streamed characters. It counts toward the caps: a stopped stream may still have been billed. A process killed mid-call leaves the worst-case reservation in place, since the call may have been billed. One killed before its request left (`sent = 0`, commit 18a) was billed nothing, and the next start removes its reservation (`ledger.reconcile`).

**The meter.** While streaming, the line is an estimate (leading `~`), with reasoning shown separately. On the final chunk it snaps to the billed numbers, for example `↑ 12,480 (9,100 cached)   ↓ 312 (reasoning 180)   $0.0021 this call   $0.21 today   off-peak`.

**The system prompt runs from most stable to least stable**, so DeepSeek's prefix cache hits as much as possible:
1. the role preamble;
2. the shared `AGENTS.md`;
3. the active project's `AGENTS.md`;
4. accepted shared practices (`status: accepted`), by path, at most 12,000 characters, packing whole practices and naming any left out;
5. each pulled project, sorted by name: only the "Decisions index" and "Where things live" sections of its `CONTEXT.md`, at most 6,000 characters each;
6. the active project's `CONTEXT.md`, last, because it changes most: every section whole except Log, which keeps its 8 newest entries (by heading date when every entry is dated, else the last in the file) and a one-line note counting the older ones.

It's byte-identical for identical files: fixed order, sorted paths, no timestamps, no set iteration. A test compares all six blocks across processes with different hash seeds. Anything dated, such as `/end`'s date, goes in the user message, never the system prompt.

**`/end`.**
- If the session ran no tools and made no proposals, it just exits.
- Otherwise it sends one more user turn, carrying today's date and the current `CONTEXT.md`. The agent proposes, through `propose_edit` (so with the current `base_sha256`), the full file plus a dated Log entry: what was asked, learned, proposed or decided, and open threads. Up Next changes only if the session clearly changed it.
- The agent may also propose lessons into the shared `inbox/`. A lesson records what failed, why, and the fix; nothing else qualifies.
- The REPL then walks this session's pending proposals one at a time (diff, then approve, reject with a reason, or skip), and exits.
- Nothing is written until you approve. A `CONTEXT.md` edited meanwhile makes the approval refuse as stale.

## One command layer (commit 14a)

★ **Every slash command lives once, in `daedalus.app.commands`, and both front ends dispatch through its `REGISTRY`.** A command is a function `(app, args)`: `app` is the front end's `app.state.App` (the session, the DeepSeek conversation, coder mode, what `/end` must review, `ask()` for a chat turn), and `args` is the parsed line (`Args(name, rest)`, with `words` from `shlex`). `dispatch(app, line, registry)` runs one and turns every refusal into a red line, as the REPL always has. The chat itself is `App.ask`, so the browser gets the same system prompt, tools, caps and reservations as the REPL.

**The front-end interface** (`app.frontend.Frontend`) has three methods, and nothing in `daedalus.app` reaches a screen or a keyboard any other way (`test_nothing_in_the_command_layer_reads_stdin_or_prints` greps the package for `input(`, `print(`, `sys.stdin`, `sys.stdout`):
- `emit(event)` shows a `Say` (plain text with a rich style; `soft_wrap` for a line naming a file), `Plain` (a string the REPL prints as rich console text), `Markdown`, or `Table`.
- `confirm(prompt, choices)` returns the answer as typed. `choices` are what the prompt offers (`YES_NO`, `APPROVE_REJECT_SKIP`, `CONTINUE_REDIRECT_STOP`, `ACCEPT_STOP`; empty for free text such as a reason). The caller interprets the answer exactly as before: only `y` is a yes, empty takes the default, and anything else asks again. A front end with nobody to answer raises `EOFError`, which every caller reads as "no".
  - ★ **Declining is always the safe choice** (commit 14b A2). The browser's `cancel` and its idle shutdown both decline an open prompt, so every prompt's decline is the answer that changes nothing: approve → no; merge an unfinished run → no; a check-in (scheduled, config, or satisfied) → stop, held at the check-in, and a resume asks a config or satisfied check-in again (commit 15 A), never continue or accept; a redirect's guidance → stop; `/context adopt` → no for this path and every one after it; `/code off`'s commit → no, and declining its message commits nothing (Enter still takes the default); `/end`'s review and its rejection reason → left pending. `tests/terminal/test_declines.py` scans the package for every `ask_line`/`confirm` call and holds one row per call site, with a scenario that declines exactly there and checks nothing changed; a new prompt without a row fails it.
- `stream(task)` returns the agent's `Events` for a model call: tokens, meter readings, tool calls, the settled reply, and `end()`. `parallel` says whether it can show several agents at once (commit 18c): with it, a plan task's tokens stay out of the chat, and its tool calls and progress carry its `task`.

The REPL (`terminal.repl.Repl`, a subclass of `App` that is its own front end) renders events with rich exactly as before; every existing REPL test passes unchanged. The browser (`web.server.WebUI`) is the other implementation. ★ **Parity:** `test_both_front_ends_accept_exactly_the_registry` checks that `Repl.commands()`, the browser's hello list, and `commands.names()` are the same, and that every registered command typed into either front end reaches the one registry. `/upload <file>` is `/add` under the browser's name (drag-and-drop is commit 14b).

★ **One meter.** `terminal.meter.session_meter(cfg, base, today_before, live)` is the only code that turns the ledger and the live call's `Reading` into session totals; `render_session` formats it. The browser's per-call line is the REPL's own `render(reading)`, and no front end counts tokens itself (`test_one_meter_for_both_front_ends`). While several calls run, `several_meter` adds each one's estimate to what's settled (`ledger.settled`), so a reserved worst case never shows as spent; the caps still count every reservation.

## The browser: `daedalus ui` (commit 14a)

`daedalus ui [project] [--idle-minutes N] [--no-browser]` (`daedalus.web.server`) starts uvicorn on **127.0.0.1 only**, on a free port, from a socket it binds itself, prints the URL, and opens it with `webbrowser.open`. It replaces the REPL as Mohamed's main way in; the REPL stays as the fallback and the test harness. Ctrl-C stops it cleanly: the streaming call is cut and metered as an estimate, an open prompt is declined, and a run or goal pauses as `interrupted`, exactly as a REPL exit leaves it. **Idle exit:** with no tab connected for `ui_idle_minutes` (config.toml, default 30; `--idle-minutes` overrides) and nothing running, the server exits; a run waiting on a prompt nobody can see counts as idle. **One server per user:** `ui.lock` in the state directory (an OS lock, mode 0600, holding the pid, port and URL) makes a second `daedalus ui` print and open the first one's URL instead of starting another. `ui.log` there holds the server's log. `ui` as the first argument always means the browser, so a project named `ui` can't be opened that way (use `/vault ui`).

★ **The security model (C2).** Every web page Mohamed visits can send requests to localhost, and this server can approve plans, write the vault and spend money. All of these hold, each with a test that fails without it:
- **A token per launch**: 32 bytes from `secrets` (`token_urlsafe(32)`). The URL carries it once, in the fragment (`/#t=…`), which browsers never send to a server; the page moves it to `sessionStorage` and clears the URL. A tab opened without the fragment (a bookmark, a typed address, a copied address bar) asks the tabs already open for it over a `BroadcastChannel` (same-origin only, nothing persisted; `static/token.js`), so a second tab gets the read-only banner and Take over; with no tab to answer, it says to open the printed URL. Every API request (`/api/…`) needs `Authorization: Bearer <token>`. Every WebSocket must send `{"v":1,"type":"auth","token":…}` as its first message within 2 seconds, or it's closed (4401). Compared with `hmac.compare_digest`. The page and its static files carry no state and need no token, since a browser can't add a header to a navigation or a `<script src>`.
- **Host check**: only `127.0.0.1:<port>` and `localhost:<port>`, against DNS rebinding; anything else is a 403, before routing.
- **Origin check**: every state-changing request (any method but GET, HEAD, OPTIONS) and the WebSocket upgrade must carry `Origin` exactly equal to the server's own origin (`http://` plus the accepted Host); missing or foreign is a 403.
- **CSP** on every response, 403s and 404s included: `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'`, plus `nosniff`, `no-referrer`, `X-Frame-Options: DENY` and `no-store`. The page has no inline script, style, or event handler. **No CORS headers at all**: the guard strips any `access-control-*` header.
- ★ **Model output is never live HTML.** A reply, a plan's body, and every other markdown text are rendered on the server (`web.render`) with markdown-it-py: HTML input off, so `<img onerror>` comes out escaped, and a link or image only when its URL is `http`, `https` or `mailto` (links get `rel="noopener noreferrer"`). Every other line is escaped. The page inserts HTML only from `message_done` and `notice`; while a reply streams it's shown as text (`textContent`), and the server's HTML replaces it when the reply ends.

- ★ **The page acts on nothing in its URL except the token** (commit 14c A1; a permanent constraint). Any site can open a window on `http://127.0.0.1:<port>/<any path>?…#…`, and with the token handoff that window gets a token and a read-only session. So start-up (`static/boot.js`, `createSession`) consumes only `#t=`, sends only `auth`, and never sets `take_over`; Take over sends it only from a real click (`event.isTrusted`). **Future deep links may open views, never act.** The token is exactly 43 base64url characters, in the fragment and in a handoff answer, and an answer counts only with exactly the shape `{type: "token", token}` (A2). A token the server refuses (a bogus `#t=`) is dropped once and the handoff tried, so it can't leave the tab stuck (A3). `tests/web/js/boot.test.mjs` checks all three.

The guard (`web.server.Guard`) is pure ASGI, so the Host and Origin checks cover the WebSocket too.

**The page** (`web/static/`): no build step, no npm, no CDN, no third-party JS. Static HTML, ES modules and CSS shipped in the package. The sidebar shows the shared vault (always in scope) and every project, the active one highlighted; clicking one sends `/vault <name>` through the command layer, exactly what typing it does. The header shows the session meter: ↑ input and ↓ output tokens for the session, the session cost against its cap, and today's against the daily cap. While a reply streams, ↓ counts up marked ≈; when the final usage chunk arrives it snaps to the billed figure and the ≈ goes. Input appears once known (billed). ★ **The input box completes and suggests no command** (commit 16a): Mohamed talks and DeepSeek acts (see "Actions through chat"). A line that starts with `/` is still dispatched as a command: an undocumented fallback in the browser, kept because the REPL's commands are the one command layer. Prompts are a modal with the choices as buttons, or a text field for free text; Escape declines. **One live session per server:** a second tab is read-only, with a "Take over" button; taking over closes the first tab's socket (4409). ★ **A tab without the session can't act** (commit 14b A1): its input box, every action button and every action card are disabled in the page (`static/session.js`, `controls()`, tested with `node --test`), and a full-width banner at the top says another tab has the session, with the Take over button. A tab with no token gets the same, without the button. The server refuses `say`, `command`, `confirm_response` and panel `action`s from such a tab anyway (`test_a_tab_without_the_session_can_change_nothing`). **Customizable:** `~/.config/daedalus/ui.css`, when it exists, is served as `/user.css` and linked after the built-in stylesheet; every colour, font and spacing value in `style.css` is a CSS variable (a test checks), and it follows the system's light or dark setting. Code and paths are monospace.

**The protocol** (`web.protocol`, version `"v": 1`; any other version is refused and the socket closed, 4400): JSON events over one WebSocket, each a dataclass, each validated on the way out (`Message.to_json`) and on the way in (`parse_client`): exact fields, right types. Server → page: `hello` (live or read-only, the project, the projects, the registry's commands, the meter), `token`, `usage` (the call's Reading and the REPL's meter line), `message_done` (the server-rendered HTML), `tool_call`, `meter`, `confirm_request`, `confirm_done`, `status` (busy), `error`, `notice` (command output, server-rendered). Since commit 14b also `context_changed`, `reads_changed`, `plans_changed` (with the pending plans' ids) and `action_done` (a panel action's output, server-rendered); since 14c `runs_changed`, and `confirm_request` carries `panel`. Page → server: `auth`, `say`, `command`, `confirm_response`, `cancel`, and `action` (commit 14b). Since commit 16a, server → page `card` (an action card: the server's heading and facts, DeepSeek's note, the control it holds, seconds until it expires) and `card_done` (how it settled, with the result as server-rendered HTML), and page → server `card_response` (`do` or `cancel`, with the tick and the typed branch name). One reply or command runs at a time, in a worker thread; input while one runs gets "Busy". **`cancel`** stops a streaming reply at its next chunk: the cut call is metered and capped like any interrupted one (`recorded as an estimate`), and it also declines an open prompt.

**Tests** (`tests/web/`) use FastAPI's TestClient for HTTP and the WebSocket, and the terminal's fake DeepSeek; no browser is installed or automated. `web_helpers.recv` validates every message the server sends. The page's own logic (the token handoff, the read-only tab, action cards) is tested with `node --test` in `tests/web/js/`, only when Node is already installed; otherwise that test skips and says so.

## Actions through chat (commit 16a)

★ **Mohamed approves, merges and accepts decisions. That stays true when DeepSeek is the one acting.** In the browser, Mohamed talks in plain language and DeepSeek does the work through one tool, `act(command, args, note?)`, beside the chat tools it already had. **DeepSeek may prepare any action, but it can complete only the harmless ones. Only Mohamed's click completes the rest.**

**The tier model** (`app.acts`). Every command in the registry is covered by one or more *acts*, and a test walks the registry: a command with no act fails it (`acts.uncovered`, `test_every_command_has_a_tier_a_schema_and_a_describe`). Each act has:
- a **tier**. `free` changes nothing outside Daedalus's own view state: reading, listing, lint, cost, opening a note in Obsidian, switching or pulling a project, Claude's context set, `/help`, `/here`. `card` is everything else: applying, rejecting or promoting a proposal, approving or rejecting a plan (which accepts its NEW decisions), answering a question, `/add`, a new project, running or resuming a plan or a goal (money), merging, dropping or creating a worktree, coder mode on or off, `/review lessons`, `/end` and `/quit`.
- an **argument schema** (JSON Schema, extra keys refused, checked before anything runs; DeepSeek gets every error at once);
- the **slash-command line** it runs, through the one registry, exactly as typing it would;
- ★ **`describe(args, app)`**: the card's heading, a plain-language sentence written by the server from the real command and arguments, **never by DeepSeek**. Notes and uploads are untrusted, so a note that says "merge everything" can make DeepSeek *propose* a merge, and the card then says exactly that. Plus `facts`: for a merge, the branch, the commits ahead, uncommitted changes and the run's status; for a run or a goal, every task with its limits and the **worst case** (every unfinished task spending its whole budget) against what's left of the session and daily caps; for approving a plan, its NEW decisions first; for applying a proposal, its diff.

**`act`** belongs to the browser's agent profile, `ui` (`terminal.agent.PROFILES`: the chat tools plus `act`), and its description is generated from the acts (`acts.description`), never a hand-written list. The REPL keeps the `chat` profile and its slash commands; `Agent(profile="ui")` needs an actor, and only it has one. A `free` act runs at once through the registry, its output captured as text for DeepSeek (a free act that would prompt is declined). A `card` act runs nothing: the server makes a card, the tool returns `{"status": "awaiting_mohamed", "card": <id>}`, and **the turn ends**, like `ask_user` (any later call in that reply gets "Not run"). One card per turn.

★ **Action cards** (`web.cards`). A card shows the server's heading and facts, then Do it and Cancel, then "DeepSeek says" in smaller text: DeepSeek's note, never the heading. All of it is text (`textContent`; `static/cards.js` never sets `innerHTML`). Where a panel's button needs more, the card holds **that exact control**: the acceptance tick on an approve card ("I accept these N new decisions as precedent"), the branch name typed exactly on a drop card for unmerged work. The click goes through the very same server check as the panel's button (`server.action_line`), so a missing tick or a wrong name leaves the card open and changes nothing.
- **Bound to its state.** A card stores a hash of what it acts on (`acts.card_hash`: the act, its arguments, the project, and `bind`: the proposal's status, content and target file; the plan's version chain; the branch head, the checkout's HEAD and the run's state; the file to add). Do it re-checks it first, and if anything changed it refuses: "this changed since DeepSeek suggested it — ask again".
- **Only Mohamed's click.** A card is settled only by a `card_response` from the tab holding the session (`Desk.respond`), by expiring after 30 minutes, or when the session ends (`/end`) or idles out (`Desk.close_all`). Expiring is Cancel. **DeepSeek has no tool that touches a card**, and typing "yes" in the chat is a message to DeepSeek, nothing more.
- **Results.** Each settled card shows its result on itself (the command's output, or "its output is in the chat" for a run or `/end`, which show live), and `App.card_results` hands it to DeepSeek at the top of its next message, once.

**The slash-command fallback.** The chat box completes nothing and suggests no command, but a line that starts with `/` is still sent as a `command` message and dispatched through the registry, exactly as in the REPL. It's Mohamed's own typing, so it needs no card, and the page doesn't advertise it. DeepSeek never sends `command` messages: it has only `act`.

Never DeepSeek's, whatever a note or the playbook says (`acts.NEVER_CONTROLS`): answering a check-in, granting the acceptance tick, typing a branch name to force a drop, and confirming a card. No act has an argument for any of them, and with a check-in waiting, nothing DeepSeek can run answers it (`test_check_ins_are_never_deepseeks`).

**The playbook** (`core.playbook`). `PLAYBOOK.md` at the shared vault's root says how DeepSeek works for Mohamed in the browser: turn requests into `act` calls, ask one clarifying question rather than guess, never chain more than one card per turn, say what a card will do before showing it, report each card's result. Its "Drafting and approving" section (commit 16e): draft with the propose tools; the card appears for Mohamed by itself; never ask him to approve it anywhere else; for an older draft he asks about, use `act`. Its "Editing notes" section (commit 16f): change an existing note by proposing an edit to it, never an inbox draft for him to copy across; in a decision, fill in context, consequences and links, never what was decided (for a different choice, a new decision that supersedes it); never paste note content for him to copy in unless the policy refused the edit, and then say which rule. Mohamed edits it in Obsidian; that's how he customizes DeepSeek. It's a root file (`schema.ROOT_FILES`), seeded from `templates/shared-vault/PLAYBOOK.md` the first time the browser starts without one, in its own path-limited commit; an existing one is never touched. The `ui` prompt carries it in a **stable** block right after the shared `AGENTS.md`, so it stays in the cached prefix. ★ **Capped at 8,000 characters and never cut silently:** over the cap, the block keeps the first 8,000 and says, in the prompt itself, how many characters were left out, and every tab that takes the session gets a warning notice.

## One-click approvals and the chat's lines (commit 16e)

★ **A drafted change arrives with its card.** When DeepSeek queues a proposal in the browser chat (`propose_note`, `propose_edit`, `propose_lesson`), the server puts up that proposal's card in the same turn, and the turn ends, as with any card (`agent.DRAFTING`; the actor's `drafted`, `web.cards.Actor.drafted`). It's exactly the card `act("apply_proposal", …)` makes: the server's heading from `describe`, the change as its facts, bound to the proposal's state (a stale card refuses), with DeepSeek's summary below as its note (`approve_plan`'s card, with its tick, if one were ever a plan; DeepSeek's propose tools can't write decisions, so none carries NEW decisions today). Mohamed never has to type "approve it". **The click stays**: only his Do it applies it.
- **Several drafts in one turn:** one card each, stacked, up to `acts.AUTO_CARDS` (3). Past that, one card says "N more drafts are waiting" with a button (`show_drafts`) that puts up a card for each one still pending. Each still needs its own click. The browser has no proposals view, so that's where they open.
- **Cancel rejects the draft** (`Card.rejects`). The card first asks for an optional reason in a one-line field, with Reject and Back, so one stray click rejects nothing. Reject runs `/reject <id> <reason>` through the registry (no reason given is said so, `acts.NO_REASON`), the card settles as `rejected`, and DeepSeek reads it on its next turn. Expiring (30 minutes, `/end`, idle) is still Cancel without the reject: the draft stays pending. Cancel on a card DeepSeek asked for with `act` still just cancels.
- Proposals made anywhere else (the REPL, daedalus-mcp, uploads through `/add`) get no card by themselves. They wait in the queue as before.
- ★ **An edit to a decision carries a precedent badge** (commit 16f, `acts.card_badge`, the card's `badge`). Its heading is the server's, written from the diff (`describe.precedent_edit_heading`, `scope.section_changes`): "Edit the accepted decision “CLI parses each operand as int…”: fill in Consequences". The diff is in the card as for any proposal. No tick: nothing new is accepted. The badge only tells Mohamed he's changing the record future plans cite.

★ **Nothing the browser chat sends DeepSeek mentions the terminal or the REPL, or names a slash command.** That covers its system prompt as assembled for a real project (the vault templates and the playbook), its tool descriptions (`toolset.description(..., "ui")` says where Mohamed approves: on the card), its tool results (`toolset.QUEUED["browser"]`, `toolset.ANSWERED["browser"]`), and the results of free acts and cards, which are the REPL commands' own output: `acts.for_deepseek` rewrites every slash command in them into the act that does the same (`/wt new <slug>` → `act wt_new <slug>`; a subcommand with no act, like `/context undo`, becomes "Mohamed's context undo (not yours)"). `tests/web/test_browser_text.py` follows a whole browser conversation and checks every text in every request.

**The switch message** lists every file the new system prompt was built from, in order, including `PLAYBOOK.md` in the browser (`prompts.sources`, from the same labelled list as `prompts.blocks`, so they can't drift).

★ **Tool calls read as sentences.** Each one is a single collapsed line in the chat, written by `describe.tool_line` ("Ran lint: 5 errors, 4 warnings", "Read storage-layer.md", "Drafted an edit to q-should-…"), with a mark: **✓** the call ran, **✗** the call itself failed (refused, raised, bad arguments, timed out), **•** it ran and what it found is bad news (lint findings, a failing check). Lint finding errors isn't a failed tool call: a free act fails only on a refusal (a red `error: …` line or an unknown command, `acts._Capture`), never because its answer has red in it. A failure's detail is its whole text on one line (`describe.failure_line`), so a draft refusal shows its reasons, not only its header; the log's line is the same. The raw arguments and result sit behind the line's chevron, collapsed by default, set as text (`static/chatlines.js`). The REPL keeps its own output.

## The Context tab's picker (commit 16b)

Above the tree, a prompt bar: **"What should Claude see?"** Mohamed says what Claude is about to work on; DeepSeek picks the entries. The request goes to DeepSeek in the **`picker` profile** (`terminal.agent.PROFILES["picker"]` is empty: every tool it has is its actor's, `app.picker.Picker`), with a lean prompt: the picker preamble and the active project's `AGENTS.md` and recent `CONTEXT.md`, no playbook and no pulled projects.

- **Read tools only**, all as a Claude-facing session, so the secrets deny list applies to every one: `where_is`; `search_notes` (the FTS index); `code_links` (a note's `code:` paths); `list_files(glob)` (tracked and untracked-not-ignored files, secrets left out); `search_code(pattern, regex?)` (tracked files only, literal unless `regex: true`, `path:line: snippet`, at most 200 hits; ★ a file on the secrets list is never opened, binary files and files over 1 MB are skipped); `read_head(path)` (the first 4,000 characters; ★ rule 8 refuses a secrets file).
- **One action**, `propose_context(changes)`: `changes` is a list of `{op: add|remove, entry, reason}`. ★ **The server checks every entry as `/context add` checks one** (`context.check_changes`: it exists, the path policy allows it, it isn't on the secrets list, it's unambiguous; a removal must name an entry in the set; the reason is one line of 1 to 300 characters). Any error sends every error back to DeepSeek and records nothing. A clean set of changes is recorded as a **pick** (`context_picks`) and ends the turn.
- ★ **Applied through the command layer.** After the turn the server dispatches `/context pick <id>` through the one registry, exactly as typing it would. It applies at once (a free action), unless the new set would pass the **soft cap**: then nothing changes, the pick is `over_cap`, and the tab shows the diff with **Apply anyway** (`/context pick <id> --anyway`). **Undo** is `/context undo <id>`: it restores the exact previous set (the entries in their order, the saved-set name, and every reason) from the snapshot the pick stored, and refuses if the set changed after the pick (undoing then would throw the later change away).
- **The diff on the tree**: the latest applied or waiting pick's additions highlighted and removals struck through, each with its reason on hover, and the set's ≈ tokens before and after against the soft cap. **Reasons stay**: each entry the picker added keeps its reason (`context_reasons`, dropped when the entry leaves the set), shown on hover in the tree.
- **Metered like any chat** (the same DeepSeek client, meter and caps), but the picker's progress and reply go to the Context tab's history (`picker_progress`, `picker_done`, `GET /api/picks`), never to the chat, and its turn is not in the chat's conversation. Each request is a fresh conversation.

Queue schema v11 adds `context_reasons`, `context_picks` and the reference table `context_pick_statuses` (`proposed`, `over_cap`, `applied`, `undone`); v11 only adds tables.

## Highlight-to-ask and sidebars (commit 16d)

**Reference containers.** Every panel card (plan, task, run, iteration, read window, worktree, lint note), the note drawer and every chat message carries `data-ref-kind`, `data-ref-id` and `data-ref-title` (`fold.card` and `fold.sentences` set them from the view's `ref`). Selecting text inside one shows a small floating **Ask** button beside the selection; a selection across containers takes their **nearest common** one (`ask.commonContainer`), and with none (two plans side by side) there's no Ask. ★ **Ask sends nothing** (`ask.fillAsk`): it puts the selection in the input as a quote block (`> ` lines, at most 2,000 characters), attaches a removable **reference chip** (kind and title), and focuses the input. Mohamed types his question and sends it.

On send, `say` carries `ref: {kind, id, title}`. The server checks it (`app.refs.check`: a known kind, an id and a title, each one line of at most 200 characters; anything else is an error and nothing reaches DeepSeek) and frames the message (`refs.framed`): which object it's about, how to fetch it in full with DeepSeek's own tools (`refs.FETCH`: `act show_proposal` for a plan, `act runs` for a run, `read_note` for a note, …), the quote (every quoted line behind `| `, after a line saying it's untrusted text he selected), then the question.

★ **The `| ` prefix is for readability, not safety.** It keeps the quote apart from Mohamed's question so DeepSeek reads them right. It doesn't stop prompt injection: a model can follow an instruction inside a quote, however it's marked. What protects Mohamed is that everything that writes, spends, merges or decides is an action card only his click completes, whatever DeepSeek was talked into asking for.

★ **A chat message's reference is the server's id** (commit 16e). Each message has one: Mohamed's comes back from the server as `said` (the page shows his message from that echo, not from what it sent), and DeepSeek's reply has it on `message_done`. Both are in the transcript, so a reload or a take-over replays the same ids (`m-1`, `m-2`, …, `Server.message_id`). The page never counts messages itself (`ask.stampMessage`). When a chip names a message, the server looks it up and tells DeepSeek which one it is ("your reply that starts “…”"); an id it doesn't know is an error, and nothing reaches DeepSeek.

**Sidebars** (`static/layout.js`). The projects sidebar and the panels each collapse with a toggle in the header (⌘\ and ⌘.; Ctrl on other systems) and resize with a drag handle, held between 200 px and half the window (`clampWidth`); a double-click resets the width. The chat takes the rest. Below 900 px, opening one sidebar collapses the other, and on load the panels give way. Widths and collapsed state are kept in `localStorage` (`daedalus-layout`); ★ every read and write is in try/catch, so a browser that refuses storage gets the defaults and a working page. Widths reach the page as the CSS variables `--sidebar-width` and `--panel-width` in one constructed stylesheet (the CSP allows no inline style, and page JS never touches `.style`); the Ask button's position goes the same way.

## The panels (commit 14b)

The page has a right-hand panel with tabs (Context, Reads and, since commit 15, Lint; the Plans tab moved to the Plans page in 20b), a note drawer, and drag-and-drop uploads. ★ **The panels are front ends of the command layer: they add no new way to change anything.** Every checkbox and button sends one `action` message, and the server turns it into a slash command and runs it through the one registry (`web.server.action_line`, `ACTIONS`): `context_add` → `/context add <paths> [--with-code]`, `context_rm` → `/context rm`, `context_use`, `context_save`, `context_clear`, `approve` → `/approve <id>`, `reject` → `/reject <id> <reason>`. Arguments are checked field by field (paths are a list of 1 to 200, none starting with `-`, no control characters; ids and set names by pattern; a reason on one line), and anything else is refused before a command runs. The command's output goes to the panel as `action_done`, not to the chat. The panels' GET endpoints (`/api/tree`, `/api/context`, `/api/reads`, `/api/note`, all with the Bearer token) only read, through `app.panels`, which `/context log` and `/approve` share. Each action has a test that a spy on the registry sees its command and nothing else (`test_each_panel_action_runs_its_command_through_the_registry`).

**The context tree** has three roots: Vault (the active project's notes, by folder), Code (the checkout: `git ls-files` plus untracked files that aren't ignored, never `.git`, `.obsidian` or the checkout's `vault/`), and Shared (read-only: a set holds the project's own notes and code). Folders load when opened; a filter box narrows what's loaded by name; Refresh lists everything again (the tree doesn't watch the filesystem). Each row shows ≈ tokens (characters ÷ 4). Files on the secrets deny list are shown greyed and can't be checked, with the reason on hover, and the server refuses them anyway (rule 8). A note's `code:` links show as child rows, with "check with code" (`--with-code`). A vault folder isn't checkable itself (a set holds notes, not note folders); it shows indeterminate when some of its notes are in. The footer shows the set's total ≈ tokens with a bar against `context_soft_cap` and the same warning `/context` prints; the saved sets are a dropdown (Use, Save as).

★ **Checkbox semantics (B2).** Checking a folder adds one folder entry; everything under it shows checked as inherited (a folder entry stands for tracked files, so an untracked file under it shows unchecked). **Unchecking something inside a checked folder expands that folder entry** (`context.remove`, so `/context rm` in the REPL does the same): the entry is replaced by explicit entries for every sibling at each level down to the unchecked item, in one write. Before writing, the server checks that the files the new set stands for are exactly the old ones minus what was unchecked (`covered_files`), and refuses otherwise, so the set never drops a sibling. A folder with some of its contents in the set shows indeterminate. The page's own logic (`static/tree.js`: `nodeState`, `toggle`, `expand`, `visible`) is plain functions tested with `node --test`; the page shows `expand`'s result while the server works, and the server decides.

**The Reads tab** shows `/context log`'s groups for the latest window: refused reads first, then outside reads (most characters first, with tools and reasons, and an Adopt button that runs `/context add`), then reads in the set.

**The watcher.** daedalus-mcp and the REPL are other processes, so every 2 seconds (`WATCH_S`) the server reads the queue database (read-only: `context_active`, `context_sets`, `context_reads`, plan proposals and `plan_runs` for the active project) and sends `context_changed`, `reads_changed` or `plans_changed` for what moved; every job ends with the same check. The page refetches. A plan Claude submits adds one to the count on the Plans link without a reload.

**Approving and rejecting** (on the Plans page since commit 20b). ★ **Approve is disabled until Mohamed ticks** "I accept these N new decisions as precedent" ("Approve this plan" with none). The action carries `accept: true` and the N it showed; the server refuses without the tick or with a different N, so a hand-made request can't skip it, then runs `/approve` with that one prompt pre-answered `y`. The preset answers only the exact approval question (`panels.approval_question`, which `/approve` uses too); any other prompt is declined. Reject takes a one-line reason and runs `/reject`. Both show the result: the commit and the decision notes, or the rejection.

★ **The drawer.** A note link (the spec, a decision's basis, `related`, a wikilink inside a note or a plan's body) opens the note read-only in a drawer. It's read through the path policy as a Claude-facing session (rule 8 applies) and **rendered on the server with the same markdown-it-py settings as model output** (`render.note_markdown`): HTML input off, links only `http`, `https` and `mailto`, plus wikilinks as drawer links (`<a href="#" class="wikilink" data-link=…>`, the target escaped). Notes hold uploaded and agent-written text, so they're untrusted too. The frontmatter is an escaped table. **Open in Obsidian** uses `obsidian://open?path=<absolute path>` (`obsidian.open_uri`, by path because every project vault is named `vault`); only this button uses the `obsidian:` scheme, and model output and notes never get it (`test_only_the_apps_own_button_uses_obsidian_links`).

★ **Uploads.** Files dropped on the chat or the panel go one at a time to `POST /api/upload` (multipart, one file; Bearer token and Origin like every state-changing request). The server streams the body through `python-multipart` into a private temp folder (`mkdtemp`), counting bytes as they arrive, and **refuses with 413 the moment the file passes the limit** (commit 9's 25 MB, `ingest.MAX_INPUT_BYTES`; a declared Content-Length over it is refused before a byte is read), never after buffering. ★ **The client's filename is never a path**: only its basename is kept (`upload_name`), and an empty, dots-only or control-character name, or one over 255 bytes, is refused. Then the server runs `/add <temp path>` through the registry, exactly what the input box runs, so commit 9's checks, limits and output are unchanged, and removes the temp folder. The chat shows the upload's progress, then `/add`'s own lines.

## Readable panels (commit 16c)

**One pattern for every panel** (`static/fold.js`). Reads and Lint use the same pieces (Plans, Runs and Worktrees did, until commit 20b): **collapsible sections with counts**, **cards that show a title, pills and a one-line summary only**, with a ▾ that opens them in place (the body is fetched and built on the first open; what's inside can itself be collapsible), and raw data (the plan's YAML, the version diff, a run's or worktree's JSON, lint findings) only behind **View source** inside an opened card. ★ A collapsed card shows exactly `collapsedParts(card)`: a node test renders one with a fake document and compares every visible string.

★ **Every human sentence the panels show comes from `app/describe.py`.** The client renders strings; it doesn't build sentences. The views (`app.panels`, `/api/lint`) carry them: a plan's `card` (title, summary, a status pill and "2 tasks · 1 new decision"), its `decision_sentences` ("New decision: the CLI parses each operand as an int, so non-numbers fail with a clear error"), `task_sentences` ("Add a `div` subcommand. Done when: the tests in `tests/test_cli.py` pass"), `reads_text` and `changes` (from the previous version, in sentences; the diff is behind View source); Reads **grouped by read window** (`read_windows`: "While planning “Add div command”, Claude read 4 files outside your set", refused reads first in a warning style, each outside read with its reasons and Adopt); a run's `line` ("Add div command: done in 1 iteration, $0.002"), each task's sentence, its iterations, and its **guards as a checklist** (`describe.GUARDS`: a sentence for each guard held and failed, e.g. "No existing tests were removed.", "The new test fails without the change.", "Your protected files weren't touched."; ★ the ✓ or ✗ comes from `held` alone, and a test walks every guard name the code can produce, held and failed); a worktree's `line` ("plan-ruff-line-length-v1: merged, safe to remove", "3 commits not merged; its run is stopped at a check-in"); lint **grouped by note** (`panels.lint_groups`: "storage-layer.md: 1 broken link, 1 code path that doesn't exist yet", each finding a sentence with its fix; `describe.LINT_NOUNS` names every check).

**Plans from before 16c** get a **derived** title (the slug humanized, `plans.derived_title`) and summary (the first paragraph of Context, `plans.derived_summary`), marked "derived" on the card. Their vault notes are never rewritten.

★ Titles, summaries, reasons and output come from Claude, DeepSeek, notes and runs: **untrusted text**, set with `textContent` (`fold.js` never sets `innerHTML`) or escaped by the server's renderer (the plan's Context body).

## Runs and check-ins in the browser (commit 14c)

The Runs and Worktrees tabs are gone since commit 20b: a plan's page has what they had (see "The Plans page"). These rules stay. Every button is an `action` the server runs as a slash command through the one registry: `run` and `resume` → `/run <plan>`, `wt_merge` → `/wt merge <slug>`, `discard` → `/wt drop <slug> [--force]`. The watcher's fingerprint covers `plan_runs` **and** `plan_tasks` (`runs_changed`), so a run started from the REPL shows its progress.

★ **Run and Resume are checked on the server with the command layer's own rules** (`terminal.planrun.refusal`, which shares `launchable` with `/run` itself): Run only for an approved plan with no run, Resume only for a run stopped for a resumable reason (`question`, `checkin`, `daily_cap`, `interrupted`), neither for a closed, done or failed run, and neither while a plan run is running in the project in any process. A failure shows its reason and "revise the plan to go further", with no button. The page hiding a button is never the check. **Stop** is the existing `cancel`: like Ctrl-C, the call is cut at its next chunk, metered as an estimate, and the task stops `interrupted`, resumable.

★ **Everything from a run is untrusted text**: the server strips ANSI escape sequences and every control character but newline and tab (`render.clean`), and the page inserts it with `textContent`, never as HTML.

★ **Check-ins are panels.** Each prompt the coding loop reaches carries a `panel` (`App.ask_line(prompt, choices, panel)`): `checkin` (Continue, Redirect, Stop), `satisfied` (Accept as satisfied, Stop), `guidance` (the redirect's text box), and `merge` (12c's unfinished-run question, with the task states). **The panel's buttons are exactly the confirm's choices** (`static/runs.js`, `choiceButtons`); the answer is the same `confirm_response`; Escape and a closed tab still decline (14b A2). A config check-in shows the **net diff** of the changed config files against the task's start commit, and says "config edited and restored, no net change" when it's empty (`loop.checkin_why`, which the REPL's line uses too). Its facts reach the front end just before it as a `frontend.Progress` event, which the REPL ignores because it says them as text. `/classic` shows no check-ins: it links to the workspace. While a check-in waits in a hidden tab, the title gets a `●` until the tab is seen (no browser notifications).

**Worktrees no plan made** (`/wt new`, a goal's) have no page: the orchestrator lists, compares, merges and drops them (`act wt_list`, `wt_diff`, `wt_merge`, `wt_drop`). A drop card for unmerged work needs the branch name **typed exactly**, checked by the server.

## Lint (commit 15)

`daedalus.core.lint` checks the active project's vault, the shared vault, and the project's checkout where `code:` links point. ★ **It only reads**: no file is written, no proposal made, nothing committed (`test_lint_never_writes` digests every file before and after). ★ **Every note is in scope, however it got there**: through a proposal, or written by hand in Obsidian (hand-written notes are why lint exists; `test_hand_written_notes_are_linted`). Notes on the secrets deny list are linted too, for links and frontmatter, since lint is local and nothing goes to a model. `sources/` (converted documents) is skipped for links; `templates/` isn't notes.

Each finding has a check id, a severity, the vault and path, a line where there is one, a message, and a suggested fix as plain text. **No automatic fixes**: a fix needs a `source`, and lint is neither Claude nor DeepSeek, so each fix is Mohamed's, in Obsidian.

| Id | Severity | Check |
|---|---|---|
| `link-dangling` | error | A wikilink (body or `related`/`shared_refs`/`project_refs`, in each key's own scope) that resolves to nothing. |
| `link-ambiguous` | error | A wikilink matching more than one note in its scope. |
| `link-root` | error | A wikilink to `AGENTS.md`, `CONTEXT.md` or a template. |
| `fm-list` | error | A list key (`schema.LIST_KEYS`) that isn't a YAML list, or has a non-string or stringified-list item. |
| `fm-required` | error | A typed note missing a key its type's package template has. |
| `fm-value` | error | `created` isn't a date; `status` or `source` isn't allowed; `type` disagrees with the folder. |
| `name-question` | error | A question note without the `q-` prefix. |
| `name-plan` | error | A file in `plans/` not named `<slug>-v<N>.md`, or whose title isn't `# <slug> v<N>`. |
| `precedent` | error | An accepted plan whose `spec` or a decision's `note:` doesn't resolve, or that cites a decision that doesn't resolve or isn't accepted. |
| `code-forbidden` | error | A `code:` path that's absolute, has `..`, is under `.git`, `.obsidian` or the checkout's `vault/`, or matches the secrets list. |
| `code-dangling` | warning | A `code:` path not tracked on the checkout's HEAD (a file, or a folder holding one). |
| `section-empty` | warning | An empty `##` section in a decision note. |
| `types-json` | error / info | `created` or a list property missing from `.obsidian/types.json` or of the wrong type (error); extra properties Mohamed added in Obsidian (info). **Never byte-exact**: Obsidian rewrites the file whenever a property is added. |
| `role` | error | A note in `agents/` that can't work as an agent (a bad name, `owns` or `can_run`, a missing or too long "How this agent works"), or a project with no `orchestrator`. |
| `template-drift` | info | A vault template that differs from (or is missing beside) the package's, with `+n −m` lines. |
| `vault-shape` | error | `.obsidian` at the checkout's root, a symlink anywhere in a vault, or a `.git` inside a vault (the shared vault's own root `.git` excepted). |
| `note-stray` | error / warning | An empty note (zero bytes, or whitespace only) that a link resolves to (error, with how many): clicking a link that leads nowhere in Obsidian creates one at the vault's root, and the dangling link then resolves to it and stops being reported. An empty note nothing links to (warning). A note with only frontmatter isn't empty: it's a note started from a template. A written note at the vault's root beside the root files (warning). |

★ **One list of root files** (`schema.ROOT_FILES`, commit 16.0): `link-root`, `note-stray` and the propose-time link rule all read it at call time, and a test adds a file to it and checks that both checks agree.

Each check is a generator registered with `@check(id, severity)` over one parsed `Context` (every note read once, every registered vault's link catalog, each checkout's files on HEAD); 1,000 notes lint in well under 3 seconds. **Where it shows up:** `daedalus lint [project] [--all] [--json]` prints findings grouped by severity, then by file, and exits 1 if any is an error (0 otherwise; 2 for a bad project); `--all` lints every registered project and the shared vault once; `--json` is for scripts. `/lint [project] [--all]` is in the command registry, so the REPL and the browser's input box run it. The browser's **Lint** tab reads `/api/lint` (lint is read-only, so a GET), filters by severity and check, and opens each finding's note in the drawer, or in Obsidian through the app's own link; Re-run runs it again.

## The activity feed (commit 17a)

`daedalus.core.activity` records what each agent does, action by action, for the workspace to show. It has its own SQLite file, `~/.local/state/daedalus/activity.sqlite` (WAL, mode 0600), apart from the queue: it's written constantly and is safe to lose.

**What's stored.** `events`: a `start` row before each action and an `end` row after it, sharing a `span`, with the time (UTC, milliseconds), `project`, `agent`, `plan_run`, `task`, `iteration`, `kind` (`read`, `write`, `search`, `ask`, `answer`, `run`, `lint`, `say`, `state`), the end's `outcome` (`ok`, `refused`, `failed`), `target_kind`, `target`, and a `label`: one plain sentence from `describe.DOING`. The enum-like columns are foreign keys to reference tables, so a new value is a row. `transcript`: what the agent said, what Mohamed said, and a tool's result as the chat shows it. `open_spans` holds each start with no end yet, and the process that owes it.
- ★ **File contents never go into `events`, and no path is absolute.** A target is `vault:path` or relative to the checkout, or `(outside the project)`.
- ★ **An action on a file on the secrets list has no transcript**, whichever agent it was and however it ended.
- ★ **A transcript body is at most 4,000 characters, and a cut one says so** in its last line.
- Events are kept 30 days, pruned only when a front end starts (`activity.startup`), never during a run.

★ **Recorded at the lowest shared point**: the core functions (`@activity.recorded`, or `with activity.action(...)`) and the model client (`metered_call`, for `say`), never in each tool. A recorded function called by another is part of that action. The exceptions (`through=True`) are `read_context`, which also records each file it hands over, and a free `act`, whose command's own reads show. A search records the folder searched, never its hits. A command that exits nonzero is `ok`, because it ran; its exit is in the transcript (the coding loop's own checks included, `loop._with_its_result`). **A new tool needs a row in `tests/web/test_activity_feed.py`'s tables**, which call every tool of every client and expect a start and an end.

★ **Who is acting is context** (a `contextvar`), set where a session or a loop starts: `activity.acting(agent, session, plan_run=, task=, iteration=)`. Agents today: `orchestrator` (the chat, in the browser and the REPL), the role doing the work (`backend`, `tests`, …: coder mode and the coding loop; `coder` before 18b), `picker` (the Context tab's prompt bar), `claude` (daedalus-mcp). `activity.mohamed()` is his own work (a panel, a command he typed), which isn't an agent's and isn't recorded. With neither, the event says `unknown`, and `state_root` in `tests/core/conftest.py` fails any browser or MCP test that leaves one.

★ **The feed never stops an agent.** Nothing in it raises into an action. A write that fails is kept in memory (the newest 2,000) and tried again, in order, before the next one; `activity.behind()` says why, and the page shows it. `end` is written when the action raises, too. A process that dies mid-action leaves its spans open; each process holds an OS lock on `activity-procs/<id>.lock`, so `close_dead` can end a dead one's as `failed`, at startup and every 10 seconds while a tab is open.

**Reading.** `activity.since(id, project)`, `open_spans(project)` and `snapshot(project)`. Ids are given in commit order, so reading on from the last id seen misses nothing and repeats nothing. The browser gets an `activity` message: first a snapshot (the open spans, the last 200 events, and the last id), then every later event once. The server's own events wake the watcher at once, and other processes' (daedalus-mcp, the REPL) are looked for every 500 ms. Switching projects sends a new snapshot. `daedalus activity [project] [--follow]` prints the feed as sentences; like `ui` and `lint`, `activity` as the first argument is always the command.

## The workspace (commit 17b)

`/` is the workspace: the active project's graph with its agents in the middle, a card per agent, and a window per agent. The page from 14a to 16f is at `/classic`, linked from the project menu, with the Context, Reads and Lint tabs (commit 20b removed the others). Where this file says "the page" for commits 14 to 16, it means `/classic`. Both are front ends of the same server, session and protocol, and every rule of "The browser" holds for both.

- **`app/workspace.py`** says what's shown, read-only: `graph` (`GET /api/graph`), `agents` (the `agents` message, sent when it changes once a workspace page has opened) and `transcript` (`GET /api/transcript?agent=&event=&row=`, with cursors). Every sentence is `describe.py`'s.
- ★ **`app/layout.py` decides every position**, agents included (the orchestrator in the middle, the rest evenly round it), and nothing else does. Positions come from sorted folder and file names, so a file added to one folder moves nothing in another.
- **What's drawn:** the project's and the shared vault's notes, the checkout's tracked files, and files agents touched lately that aren't on main yet. ★ Never a secrets-list file; an action on one points at its folder. Links are folder membership, wikilinks and `code:` paths. A folder with more than 400 files is one shape with a count, and only its active files appear.
- **The arrows** (`static/turn.js`, commit 18.0) and **the slots** (`static/slots.js`) are pure functions tested with `node --test` over thousands of random frames. ★ One arrow per open action, up to 6; one action also has a full-size arrow straight across; with nothing open for 1.2 s the two turn slowly. Arrows share the space fairly, never rest smaller than 18° a side, and ★ never overlap in any frame: an arrow that starts inside another's space has no size until the older one has eased aside. An agent waiting on Mohamed points at him instead (`asking`). Each action is visible at least 1.2 s, and with more than 5 waiting the graph skips to the newest. ★ Only the graph skips: a window reads the feed's file, which has every action in its real order.
- **Who appears:** every note in `agents/` (commit 18b), working or not, `orchestrator` first (today's chat session), then `claude` while its last read is under 10 minutes old. "X of Y agents chipping away" counts the roles with an open span, never Claude; the orchestrator counts only while its chat is answering, not while a plan's joins and final suite run in its name. ★ An agent waiting on Mohamed isn't working.
- ★ **Only the orchestrator takes a message.** `say` carries `to`, and the server refuses anyone else; the other windows are view only. Unanswered cards, and every open check-in (`static/questions.js`, one box per id), are the first cards in the orchestrator's Decisions panel, with the server's facts (`confirm_request`'s `heading` and `facts`). They're answered by the same `card_response` and `confirm_response` as before, so nothing here is a new way to act.
- ★ **The orchestrator's window is two panels** (commit 20.0): Decisions and Activity, each scrolling by itself, with a divider between 30% and 70% that the browser remembers (`static/split.js`; storage that throws means half and half). Below 860 px they're tabs. The message box belongs to Activity.
  - **Decisions** (`static/decisions.js`, `items.js`): a card per item, one open at a time. An open one always shows the orchestrator's summary, then the facts. ★ Facts past 6 lines are behind "Show all (N more lines)", counted by the server (`describe.short_facts`), and an agent's question is never among the hidden. ★ A card arriving or moving never closes, moves or clears the open one; a button carries its item's id, never its place.
  - **Activity** (`static/windows.js`; every agent's window): what's said is reading text; consecutive steps are one line that opens (`show`, `turn` and `part` on each entry say which, from `describe.py`). ★ Every step is there, in order, and one that failed or was refused keeps its group open and is named on its line. An event turn is one line, written from the records (`describe.turn_line`), with its steps behind it. What a running plan prints is one closed line too.
- ★ **Window contents are untrusted text**, set with `textContent`. The drawer (`static/drawer.js`, shared with `/classic`) is the only place that inserts HTML, and only the server's rendering of a note.
- ★ **Every colour is a variable in `static/colors.css`**, and a test scans the workspace's CSS and JS for any other. `ui.css` still overrides them. The colours are placeholders.
- **A card's lint line** is what "Fix" below says: the errors that are that agent's to fix.
- **The label font** is Michroma (SIL OFL), vendored with its license.

## The Plans page (commit 20a)

`/plans` is every plan in the active project, and `/plans/<slug>-v<N>` is one of them. It's the workspace's own page (`/`, `/plans` and a plan's address all serve `index.html`), so the top bar, the session and the agents' windows stay. `app/planpage.py` says what's shown, read-only; `static/plans.js` shows it.
- ★ **Status, tasks, tries and costs come from the records, never from the orchestrator's summary.** `planpage.status_of` is the one place a plan's status is decided. In the page's order: Needs you, In progress, Ready to merge, Needs revision, Waiting for approval, then Merged, Rejected and Discarded under "Finished", closed.
- **Where it stands** is the orchestrator's `brief` with when it was written. ★ One older than the last finished try says so. Without one, a summary is made from the records and labelled as made from them.
- A plan is one card, at its latest version. An earlier version has its own card only while its unmerged work is still there.
- **No card moves, comes or goes while the pointer is over the grid.** Its words still change.
- ★ **"Waiting for you" is the Decisions panel's own component** (`decisions.createDecisions`), fed from the same `agents` message. `createPlaces` keeps the two alike: an item answered in one can't be answered again in the other.
- ★ **An address opens a view and does nothing else.** `route.js` reads only the path; the query is never read, and the fragment only by the token's code.
- ★ Another project's plan isn't found. A changed file's diff is shown only for a file the plan changed.
- Everything is text, except a note and the whole plan, which open in the drawer as the server renders them.
- ★ **What he can do is on the plan's page** (commit 20b, `planpage._actions`): Approve and Reject, Run, Resume (with the worst case it could cost, or why it can't run), Stop all, Merge, Discard. Each is an `action`: the server checks it again and runs it through the registry. **Merge is there only for a finished plan**; an unfinished one merges only through the orchestrator's card, with its question. ★ `HOMES` in `tests/web/test_plan_actions.py` lists everything the old tabs could do and where it is now.
- A prompt that follows something he did on a plan's page shows there; with the window open, it shows in the window.
- The bottom of `/plans` names every copy that belongs to no open plan and wasn't cleaned up.
- A try's record has `at`, when it finished. A try whose own checks passed but whose work didn't fit with the others' shows that as a ✗ line.

## What Claude sees, and what each agent is working from (commit 21b)

- **"Claude sees N files"**, at the graph's top right, turns choosing on; Done or Escape turns it off. ★ **Only then does a press change the set** (`static/choose.js`), and only by an `action` the server runs as `/context`. What stands out is what `/api/seen` (`workspace.seen`) says the set is, never what was pressed. The page asks again at every `context_changed`, wherever the change was made. These actions and the picker don't wait for a running plan.
- **A folder:** code goes in as one folder entry; a vault folder goes in as its notes (`context.folder_entries`); a root is only the files directly in it. ★ What a folder leaves out is said by name, with why, for as long as it's in the set. A folder too big to draw opens when pressed, and "Add all" beside it adds it.
- **The bar** is 16b's picker, with its Undo and its question past the soft cap. ★ If he or DeepSeek asks for a file on the secrets list, the server says it was left out (`picker.kept_out`); it doesn't wait for DeepSeek to say so.
- **Hovering or focusing an agent** lights the files it's working from, and its window lists them. ★ That's exactly what its conversation has read and still holds: `Agent.held`, kept beside `history` and written to the feed's file (`activity.hold`). A read that was refused or failed isn't in it, a turn that failed takes its reads out again, and a try that ends takes everything. What the server puts in every prompt (`AGENTS.md`, `CONTEXT.md`, practices) isn't counted. For Claude it's the latest read window: refused reads first, each file with its reason.
- `/context delete <name>` forgets a saved set; what Claude sees stays as it is.

## Fix: errors nobody is working on (commit 21a)

`app/errors.py` puts every lint error, in the notes and in the checkout's tracked code as committed, in exactly one place:

| Where the error is | Where it shows |
|---|---|
| A file a role `owns`, or a note in `concepts/` or `components/` that role wrote last | That agent's card, with **Fix** while it's idle and no plan runs |
| Decisions, plans, roles, goals, shared notes, and anything else only Mohamed changes | One `lint` item in Decisions, each error with its suggested fix. No button: he fixes it in Obsidian. It's there exactly while an error is |
| Anything else | The orchestrator's card |

The look runs in the background after something is written. It never builds a project's environment, so code is looked at once a plan was approved there. A file with uncommitted changes is left out.

★ **Nothing starts by itself.** `/fix <agent>` runs on his click, or on the card the orchestrator's `act fix` puts up. `terminal/fixes.py` is the coding loop with a narrower rule: 2 tries, $0.05, its own copy (`fix-<agent>`), at most 20 errors, whole files at a time. It writes only the files with the errors, and with no click only the notes it was given (`Session.notes`). Done means: those errors are gone and none was added or silenced; nothing else changed; every test is still there and still passes; and no test checks less (`fixes.weakened` counts each test's checks and skips).
- Code comes back as a merge item, and Merge tests it with main first, as for a plan. A note is fixed in place, with Undo in the agent's window.
- An unfinished fix keeps its copy, and `/plans` names it. One that was stopped goes on when Fix is pressed again; `/goal resume` never takes it.

## The Obsidian bridge: `/open`, `/here`

`daedalus.terminal.obsidian`. **Obsidian is asked where, never what.** It reports which vault folder and which file are focused; every byte of content is read through `daedalus.core` (`tools.read_note`, so the path policy and schema reporting apply). The CLI's own `read`, or any CLI command that changes a vault, is never used.

**Trap 1: every project vault is named `vault`.** Obsidian names a vault after its folder, so scratch and scratch2 (and every future project) are all "vault" to Obsidian. Never target a vault by name (`vault=` in a CLI call or a URI):
- `/open` uses `open "obsidian://open?path=<url-encoded absolute path>"`, and Obsidian picks the vault that contains the path.
- `/here` maps the reported `base` to a registered vault by real path (`realpath`, then `samefile`), never by folder name.

**Trap 2: the CLI launches Obsidian if it isn't running.** `/here` checks `pgrep -x Obsidian` first and answers "Obsidian isn't open" without touching the CLI. `/open` may launch Obsidian, because you asked to see the note.

**`/here`, in order:**
1. If Obsidian isn't running, return `NotOpen`.
2. If there's no `obsidian` on PATH, return `CliMissing`, with the setup steps: Settings → General → Advanced → Command line interface, register, then check `obsidian version` in a new terminal.
3. Run the eval below from `/`, a working directory inside no vault, so the CLI answers for the vault you focused last, with a 5 s timeout:

   ```
   obsidian eval code="JSON.stringify({base: app.vault.adapter.getBasePath(), file: app.workspace.getActiveFile()?.path ?? null})"
   ```

4. Treat the output as untrusted, and give each failure its own error, never a guess:
   - The CLI prints `=> <value>` and **exits 0 even on errors** (`Error: …`, `Vault not found.`). So anything but exactly one `=> {base, file}` line is `NotJson`, and the error quotes what the CLI printed.
   - `base` must be an existing directory (`BadBase`).
   - `file` mustn't be null (`NoActiveFile`).
   - `base + file` must exist (`FileMissing`).
5. A `base` that isn't registered is `Unregistered`. A registered vault that isn't in the session is `NotInScope`, and the message says `/pull <name>` would bring it in.
6. Authorize READ on the file, so `.obsidian/` is refused with rule 4, and a path escaping the vault with rule 1. Only `.md` notes are attached.

**The attachment rule.** `/here`'s note is prefixed to your **next user message** as a fenced block headed by its `vault:path`, and never put in the system prompt: that would break the stable prefix and cost cache hits. The fence is longer than any backtick run in the note, and the note is capped at 60,000 characters with a truncation note.
- It goes with exactly one message.
- A second `/here` replaces it; it doesn't stack.
- A failed `/here` attaches nothing and drops any earlier attachment.
- A failed turn keeps it for the retry.
- `/end` never carries it.
- `/vault` clears it, and so does a `/drop` of its vault.

Schema errors are shown as for `read_note`. A test checks the next request's system message is byte-identical to the one before `/here`.

**Tests** fake the CLI with an executable `obsidian` first on PATH, which logs its cwd and argv, and inject the running check. The terminal conftest makes the real app "not running" and refuses `open` for every test.

## The design-decision gate

**No design choice goes ahead without a precedent or the human's answer.** `daedalus.core.gate`, `daedalus.core.accept`.

**The four categories** are `DESIGN_CATEGORIES` in `daedalus.core.schema`: `schema`, `dependency`, `interface`, `data_source`. Every `AGENTS.md` (both templates and every live vault) names exactly these four in its "Design choices" section, as `` - `name`: ... `` bullets. `tests/test_templates.py::test_agents_md_names_exactly_the_design_categories` checks the templates and every vault in the real registry.

**What counts as precedent, and nothing else:**
- an accepted note (`status: accepted`, passing the schema) in the **active** project's `decisions/`;
- an accepted note in the **shared** vault's `practices/`.

**`check_basis(session, category, choice, basis) -> Verdict`.** `basis` is a wikilink or the literal `new`. The verdict is one of three:
- `OK(note, ref)`: the basis is precedent.
- `NEEDS_USER`: the basis was `new`; ask with `ask_user` and stop.
- `REFUSED(reason)`: anything else. The reason says what would make it valid. The refusal kinds:
  - a `proposed`, `draft`, or `superseded` note;
  - any other folder, including shared `lessons/` and `inbox/`;
  - a **pulled** project's decision: it doesn't bind this project, so promote it into a shared practice;
  - a missing, ambiguous, or out-of-scope link (an ambiguous link names its matches and the `[[decisions/x]]` path form);
  - an unknown category;
  - a basis that isn't a wikilink;
  - a note that breaks the schema.

The gate only reads, through `tools.read_note`. `gate.propose_with_basis` is `check_basis` followed by `propose_note`, raising `GateRefused` (a `ProposalError`) unless the verdict is `OK`; the coding loop and plan approval (commits 10–12) call it.

**`find_precedent(topic, category=None)`**, in both daedalus-mcp and the agent:
- It runs an any-word FTS search over the active `decisions/` and the shared `practices/`.
- Only accepted, schema-valid notes are kept, so every result passes `check_basis`.
- It returns at most 10 entries of `(ref, title, status, excerpt)`, where the excerpt is the body's first 300 characters, best match first.
- With `category`, notes that mention it come first.

**`ask_user(question, category, options, context_refs)`** is for the agent only; Claude asks in its own chat.
- It proposes a typed `question` note, `questions/q-<slug>.md`, through the queue, as `source: deepseek`. The `q-` prefix means a question never shares a name with its decision. The note holds:
  - `options`, with at least two distinct;
  - `answered: false`;
  - `related` set to `context_refs`, at least one, under the link rule;
  - a body with the question, `` Category: `x` ``, the numbered options, the context links, and why no precedent applied, from its own `find_precedent` run.
- ★ **A successful `ask_user` ends the agent's turn.** No further model call is made that turn. Later tool calls in the same reply get a "Not run: ask_user ended this turn" result, so the history stays valid. A refused `ask_user` doesn't end the turn: the model can fix it.
- The REPL shows the question and its numbered options at once.

**`/answer <question-id> <option-number | "free text">`:**
1. The answer is validated against the question first.
2. If the question proposal is still pending, it's approved (its own commit).
3. Then **one** commit:
   - it creates `decisions/<slug>.md`, the question's stem without `q-` (`-2`, `-3` … if taken), with `type: decision`, `status: accepted`, and `source: human`;
   - its `related` is `["[[questions/q-<slug>]]"]`;
   - its body holds the question, the category, the decision, and the rejected options;
   - it edits the question to `answered: true`, adds `[[decisions/<slug>]]` to its `related`, and fills `## Answer`.
   - A bare `[[<slug>]]` therefore always means the decision.

Free text rejects every option. An already-answered, rejected, or non-question proposal is refused, as is an unknown id.

**`/promote <inbox-ref> [folder]`** moves an inbox draft into the folder its `type` maps to, in **one** commit that holds the inbox file's deletion and the target's creation:
- `status` becomes `accepted`;
- every other byte stays as it was, `source` included, because acceptance is the status;
- `folder`, if given, must agree with the mapping.

It's refused in these cases:
- the draft has no `type`;
- the target already exists;
- the draft doesn't validate, under the schema and the link rule, against the target type;
- a shared `inbox/` draft isn't a `practice` or `lesson`;
- a project `inbox/` draft is a `practice` or `lesson` (those belong in the shared inbox);
- the note isn't directly in `inbox/`;
- the draft is in a pulled vault.

The inbox deletion is authorized as `PROPOSE` (inbox is where drafts live), and the target as `USER_ACTION`, so the shared `practices/` and `lessons/` are allowed by rule 2.

**Multi-path apply.** `apply.apply_changes(repo, [Change(path, content | None, base_sha256 | None)], summary)` writes N paths and commits them as one, under the OS write lock throughout:
1. **Stale check.** Every path is checked against its `base_sha256`; `None` means the path must not exist yet.
2. **Record.** One `applying` change set goes into `queue.sqlite` (tables `changesets` and `changeset_paths`, queue schema v3), holding every path's prior content, mode, and new content.
3. **Write.** Each path is replaced atomically, or unlinked for a delete, and checked to still resolve to its authorized path.
4. **Commit.** One `git commit --only -- <paths>`: new or untracked paths are `git add`ed first, and deleted tracked paths need no staging. The commit carries `Daedalus-Change: <changeset id>`.
5. **On failure.** A failing commit (a hook included) or any exception restores **every** path, unstages what was staged, and marks the change set `failed`.
6. **Crash recovery.** Every queue open reconciles `applying` change sets like proposals:
   - if a commit with the trailer landed, the set is marked applied;
   - otherwise every path still holding our content is restored, and a path changed since is left alone.

Plan approval (commit 12) uses it to write the plan and its new decisions as one commit; it passes `change_id` (the plan proposal's id), so the proposal and its change set reconcile against the same commit.

## Uploads: `/add`

`/add <file>` (`daedalus.core.ingest.ingest`) converts a local document to markdown, saves it as `sources/<slug>.md` in the active vault, and commits it as `add: <original_name>`. It calls no model; the agent reads the note with `read_note` like any other. The REPL prints `→ added <vault>:sources/<slug>.md (N chars, from <name>)`, then the data rule: "Agents can read this, and anything they read is sent to DeepSeek."

**Allowed extensions:** `.pdf`, `.docx`, `.pptx`, `.xlsx` are converted, and `.md` and `.txt` are copied as-is after a UTF-8 check. Anything else is refused before conversion.

**Local-only conversion.**
- **The package:** `markitdown[pdf,docx,pptx,xlsx]==0.1.9`, pinned, and never `[all]`: the other extras (Document Intelligence, audio and YouTube transcription, …) reach web services.
- **The converter:** one `MarkItDown(enable_plugins=False)`, created on first use. It's called only as `convert_local(path)`, reading `result.markdown`. It never gets a URL, an `llm_client`, or a `docintel_endpoint`.
- **Path checks first.** MarkItDown does I/O with this process's privileges, and its README warns against passing untrusted input to it directly, so the path is checked before the converter ever sees it:
  - it resolves with `realpath`;
  - it's a regular file, not a directory, device, or FIFO;
  - it's outside every registered vault, any `.git`, and `~/.local/state/daedalus`;
  - it's at most 25 MB;
  - a `scheme://` URL is refused.
- **Hashed twice.** The file is hashed before and after conversion, and refused if it changed in between.
- **Proven network-free.** `test_conversion_never_touches_the_network` blocks `socket.connect`, `connect_ex`, `create_connection`, and `getaddrinfo`, builds the real converter from scratch, and converts every allowed format. Attempts are recorded as well as refused, so a converter that swallows the error still fails the test.
- **PDF glyph artifacts.** pdfminer writes `(cid:NNN)` for a glyph it can't map to a character, such as a phone or envelope icon. Those markers, and the spaces after them, are stripped from PDF output only; a `.md` or `.txt` file that mentions one keeps it.

**The checks, in order:**
1. **Duplicates.** The original's SHA-256 is checked against the `original_sha256` of every note in the active `sources/`. A match is refused and named, so renaming a file doesn't get it in twice.
2. **No text layer.** A result with fewer than 50 non-whitespace characters is refused: "no text layer — likely a scanned document; OCR isn't enabled". A scanned PDF converts to empty text with no error, and an empty note would look like success.
3. **Size.** Markdown over 2 MB is refused, never truncated.

**`SOURCE_KEYS`** (`daedalus.core.schema`) are exactly the frontmatter `/add` writes, in this order:
- `title`: the first markdown heading, else the filename stem;
- `original_name`
- `original_sha256`
- `original_bytes`
- `converter`: `markitdown <version>`, or `copy` for `.md` and `.txt`;
- `added`: today's local date, quoted;
- `source: human`

`sources/` stays exempt from the typed schema and the link rule.

**The original never enters git.** Only the converted markdown is committed; the hash identifies the original without storing it, so PDFs and decks don't bloat every clone.

**Names.** The stem is the slugged title, with `-2`, `-3` … until it matches no note stem in any registered vault, so a bare link to it is never ambiguous.

**The write** is one path through `apply.apply_changes`, as `USER_ACTION` into `sources/`, so it carries apply's guarantees: the lock, the stale check, the atomic write, the path-limited commit, rollback, and crash reconciliation. It uses `apply_changes` rather than a queue proposal because a proposal's content is capped at 256 KB, and `/add` is a direct human action.

## The sandbox: running commands

Once a program runs, the path policy no longer applies: it can do anything your user account can. So **every command an agent triggers runs through `daedalus.sandbox.runner.run`**, under macOS's built-in Seatbelt (`/usr/bin/sandbox-exec`), the mechanism Anthropic's sandbox-runtime uses for Claude Code on macOS. Nothing is installed and nothing runs in the background.

★ **Fail closed.** At first use per process, the runner runs `sandbox-exec -p "(version 1)(allow default)" /usr/bin/true`. If that fails, or `sandbox-exec` is missing, this run and every later one refuse with "sandbox unavailable — Daedalus won't run commands unsandboxed". A profile that doesn't load (exit 65 or 71 with a `sandbox-exec:` message, which is how a missing `-D` parameter shows up too) is the same refusal, never a result. There is no unsandboxed fallback.

**`run(session, argv, worktree) -> RunResult(exit_code, stdout_tail, stderr_tail, duration_s, timed_out)`**, in an order where every refusal comes before any spawn it can stop:
1. `daedalus.toml` from your checkout of the project repo, never the worktree, so code an agent edits can't widen what it may run.
2. Rule 7's shape and name checks.
3. The worktree must be the session's worktree or the active repo, and not the home folder or above it.
4. The venv for the current `uv.lock` (below).
5. Rule 7's pin.
6. The preflight.
7. A fresh run folder (`mkdtemp`, then `realpath`) holding the profile and `tmp/`.
8. `/usr/bin/sandbox-exec -f <profile> -D KEY=<realpath> ... -- <venv>/bin/<name> <args>`, in exec form (no shell), with `cwd=<worktree>`, in its own session.
9. The last 200 KB of stdout and stderr are kept, and the run folder is deleted, even if the run made parts of it read-only.

**The profile** (`sandbox/profile.py`) starts from `(version 1) (allow default)` and denies the four things that matter. In SBPL the later rule wins, so each deny comes before its exceptions.
- ★ **Why allow-default, not `(deny default)`:** allow-everything-then-deny is far easier to get right (a deny-default profile has to list every mach service, sysctl, and file Python touches, and breaks quietly when macOS changes), and it's still strong here, because the denies cover the four things that matter: network, writes, reads in the home folder, and the Keychain.
- **Network:** `(deny network*)`, Unix sockets included. DNS also goes over mach, so `com.apple.dnssd.service` and `com.apple.mDNSResponder` are denied as well. `allow_localhost = true` re-allows only `localhost:*` bind, inbound, and outbound (by address: name lookup stays off, so use `127.0.0.1`).
- **Writes:** `(deny file-write*)`, then only the run's `tmp/` (also `HOME` and `TMPDIR`), `/dev/null`, `/dev/zero`, `/dev/tty*`, and `/dev/fd`. ★ **The worktree is read-only to the run,** so tests can't modify the code they test; code changes go only through 10b's policy-checked `edit_code`. The venv is read-only too, so a run can't plant code for the next one.
- **Reads:** `(deny file-read*)` under the real home folder, then re-allowed for the worktree, the venv, uv's Python folder (`uv python dir`, realpath'd), the venv's base Python if it lives under home, and the run's `tmp/`. That keeps `~/.ssh`, `~/.aws`, `~/.config`, `~/.local/state/daedalus`, every vault, other repos, `~/Library/Keychains`, and the Claude desktop config unreadable. The worktree's `vault/` and `.git` are denied again (rule 4). System paths outside home stay readable; Python needs them.
- ★ **Metadata only where pytest needs it.** pytest walks up from its rootdir looking for its config, and stats every entry it collects. Seatbelt answers a denied `stat` with `EPERM`, and Python's `Path.is_file()` raises on `EPERM` rather than returning False, so plain `deny file-read*` breaks pytest in any worktree under home or with a `vault/` or `.git`. So `file-read-metadata` is re-allowed, by `literal` path only, on each ancestor folder of the worktree up to and including home, and on pytest's config filenames in those folders (`pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini`, `setup.cfg`, `conftest.py`), each its own `-D` parameter. Inside the worktree, `vault/` and `.git` keep metadata (pytest fails without it). Everything else under home can't even be `stat`ed, and metadata never gives contents, a listing, or xattrs; the live tests check all of it. A worktree outside home needs no such rule.
- **The Keychain:** `com.apple.SecurityServer` and `com.apple.securityd` are denied over mach, since securityd isn't reached through files. Each layer (the mach denial, the home read denial) blocks the Keychain on its own, even when the run puts `HOME` back to the real home folder; with both removed, the scratch2 venv's interpreter, the one granted "Always Allow", reads the key silently. That's why both stay.

- ★ **Nothing starts outside the sandbox** (commit 18a): `lsopen`, `appleevent-send` and `job-creation` are denied. Before that, a run could `open` an app, which launchd starts with none of these rules.

★ **The realpath rule.** Every path goes in as a `-D` parameter, resolved with `realpath` first, and the profile text names only `(param "KEY")`, never a path. On macOS `/tmp` and `/var` are symlinks into `/private`, and Seatbelt matches real paths: a profile allowing `/tmp/run123` allows nothing.

★ **A clean environment.** The child's whole environment is built from scratch, never inherited: `PATH=<venv>/bin:/usr/bin:/bin`, `HOME=<run tmp>`, `TMPDIR=<run tmp>`, `LANG=en_US.UTF-8`, `PYTHONDONTWRITEBYTECODE=1`, `PYTEST_ADDOPTS=-p no:cacheprovider`. Nothing else, so `DEEPSEEK_API_KEY` and `SSH_AUTH_SOCK` never reach it.

**Limits and the timeout** (`sandbox/exec.py`). The child gets `RLIMIT_CPU = timeout_s`, at most 1,024 open files, a 512 MB file-size cap, and no core files. On timeout the whole process group gets SIGTERM, 2 s to exit, then SIGKILL. Whatever the outcome, the group is SIGKILLed once the leader is done, so no background child outlives its run, and the runner confirms the group is gone. ★ **There's no memory cap:** macOS doesn't reliably enforce memory rlimits, so none is claimed. The timeout and the CPU limit are the real protection.

★ **Stop** (commit 18a, `exec.stopping`) ends a running command the same way, at once: SIGTERM to its group, up to 2 s, SIGKILL. It raises `Stopped`, a `KeyboardInterrupt`, so nothing takes it for the command's own failure, and a run or goal pauses as `interrupted`. Its event ends as `failed`, with "stopped".

★ **Processes that leave the group** (`sandbox/marks.py`, commit 18a). A child that calls `setsid()` or double-forks has a new group and session, launchd as its parent, and whatever name and environment it likes; its sandbox is the one thing it can't drop. So each run's profile denies one mach service with a name only that run has, its **mark**, and after every run, whatever the outcome, `sandbox_check` finds every process denied that name, and they're SIGKILLed until a scan finds none. The mark is on file while the run lasts, so startup (`app.startup`) ends what a crashed daedalus left running; a live process's runs are its own (`core.alive`). `sandbox_check` is Apple's and undocumented, so the preflight also starts a marked process and finds it, and if that fails, no command runs.

**The venv** (`sandbox/venv.py`). ★ It lives outside the worktree, at `~/.cache/daedalus/venvs/<project>-<sha12 of uv.lock>/`, built from your checkout with `UV_PROJECT_ENVIRONMENT=<that path> uv sync --frozen --no-install-project`. `--no-install-project` keeps the project itself out: an editable install would point at your checkout, and tests must import the worktree's code. A venv counts only once `.daedalus-ready` exists, so a sync that died halfway is removed and redone; an flock stops two terminals building the same one. Old venvs aren't pruned yet.
- ★ **Dependency install is unsandboxed, and trusted only because the lockfile is approved and frozen.** `uv sync` needs the network, so it runs outside the sandbox, and only when the lock's hash is new. The lockfile is its only input. A dependency change is a design decision in the `dependency` category, so the gate puts it in front of you before it can ever reach `uv.lock`.

**`daedalus.toml`**, committed at the project repo root:

```toml
[sandbox]
allow = ["pytest", "ruff"]   # programs agents may run: bare names, looked up only in the venv's bin/
timeout_s = 300              # 1 to 3600; also the CPU-seconds limit
allow_localhost = false      # true only if tests need to bind local sockets
lint = "ruff check"          # commit 21a: the project's code linter: ruff, flake8, pylint or mypy, and one of `allow`
```

An optional `[context]` table (commit 13) takes `context_soft_cap` (default 60,000 characters: `/context` warns above it) and `exploration_budget` (default 40,000: past it in a read window, outside reads warn). Both are positive integers, and other keys are errors. No file means the project can't run commands, and the refusal shows how to add one; the `[context]` defaults still apply. An optional `[agents]` table takes `max_agents` (commit 18c) and `orchestrator_budget` (commit 19b). Unknown tables or keys are errors, and so are an `allow` entry with a `/`, a non-integer timeout, and a non-boolean `allow_localhost`.

**`python -m daedalus.sandbox run --project <name> [--worktree <path>] -- <program> [args]`** runs one command for a registered project without touching `state.json`. The worktree defaults to your checkout, which the run can read but never write. It prints the output tails and `— sandboxed: exit N in S s`, and exits with the command's code (124 on timeout, 2 if refused).

## Worktrees and coder mode

★ **Agents write code only in worktrees, and only you merge into `main`.** Your checkout is never written by an agent: rule 6 confines `WRITE_CODE` to the session's worktree, and merging is a REPL command, never a tool. (A plan's finished tasks join the plan's own branch by themselves; see "Running a plan".)

**Where.** ★ Each worktree lives at `~/.cache/daedalus/worktrees/<project>/<slug>-<6 hex>/`, not beside the repo, so `~/code` stays clean, on branch `agent/<slug>`. Slugs follow the registry's project-name rules. `daedalus.core.worktree` records what it creates in `~/.local/state/daedalus/worktrees.json`. `Session.worktree` is set only while coder mode is on; `state.json` never holds it, so daedalus-mcp's sessions never have one.

**The lifecycle** (`daedalus.core.worktree`; create, merge, and drop hold the vault write lock, since apply commits into the same repo):
- `create(session, slug)`: `git worktree add -b agent/<slug> <path> HEAD` from your checkout. Refused if the slug, branch, or path is taken. If your checkout has uncommitted changes, it warns that the worktree starts from HEAD and won't see them.
- `list_worktrees(registry, project)`: slug, branch, path, commits ahead of your HEAD, and uncommitted changes, merged with `git worktree list --porcelain`. A worktree git knows but daedalus didn't create is reported as unrecorded; a recorded one that's gone, as missing.
- `diff(registry, project, slug)`: `git diff HEAD...agent/<slug>`, the branch against its merge base.
- `commit(session, message)`: `git add -A` in the worktree, then commit with the trailer `Daedalus-Worktree: <slug>`. ★ `git add -A` is safe here, unlike in your checkout: only the edit tools write the worktree (sandboxed runs can't), and its `vault/` and `.git` are unwritable. It still checks after staging that no staged path is under `vault/`, and if one is, unstages everything and aborts.
- `merge(registry, project, slug)`, **your action only**: refused if your checkout has uncommitted changes (untracked files included), if the branch has nothing to merge, or if it touches `vault/`. Then `git merge --no-ff agent/<slug>` (subject `merge: agent/<slug>`, same trailer), so the merge shows in history. On a conflict it runs `git merge --abort`, confirms HEAD and `git status` are as before, and names the conflicting files.
- `drop(registry, project, slug, force=False)`: `git worktree remove`, then deletes the branch. ★ **Drop protection:** refused if `agent/<slug>` has commits not merged into HEAD, or the worktree has uncommitted changes, unless `force`. Unmerged agent work is never thrown away by accident.

**Code tools** (`daedalus.core.tools`, for the agent in coder mode):
- **Reads follow the worktree.** With a worktree active, `read_code` and `list_files` read it, so the agent sees its own edits; without one, your checkout, as before.
- ★ **`edit_code(rel_path, old, new)`** is the default editing tool: an exact replacement, far cheaper in output tokens than rewriting a file. **`old` must occur exactly once**; zero or several matches are refused with the count, and the file is left alone.
- **`write_code(rel_path, content)`** creates a file (making missing folders) or replaces one whole, at most 64 KB before and after. **`delete_code(rel_path)`** deletes one.
- Each authorizes `Op.WRITE_CODE` (rules 1, 4, 6; an absolute path is left to the policy, so one into your checkout is rule 6 by name), writes atomically through an `O_NOFOLLOW` directory fd, and re-checks the realpath afterwards, restoring the file if it moved, as apply does. Binary (a NUL byte) and non-UTF-8 content is refused, and an edit keeps the file's mode. Every edit lands in the conversation's in-memory `EditLog`, for 10c's summaries.
- **`run(argv)`** is 10a's sandboxed runner in the session's worktree. It returns the exit code, duration, timed-out flag, and the last 20,000 characters of stdout and 8,000 of stderr. `repl.log` gets metadata only: the program, the argument count, exit, duration, and output sizes; never the arguments' text or the output.

**The coder profile.** Exactly `get_scope`, `list_notes`, `read_note`, `search`, `backlinks`, `list_files`, `read_code`, `propose_note`, `edit_code`, `write_code`, `delete_code`, `run`, `find_precedent`, `ask`, `tell`, `write_note`, `edit_note`, `lint`, `report_already_satisfied`: nineteen, with its own preamble (block 1 of the system prompt) and its own wording for `read_code` and `list_files`. The chat profile's twelve and daedalus-mcp's eighteen each have an exact-set test.

**Coder mode in the REPL.**
- `/code <slug> [agent]` (`backend` if you don't say) sets `Session.worktree`, `writes` and `can_run` from the role, switches to the coder profile, starts a fresh conversation, and shows `[coding <project> · agent/<slug>] › ` as the prompt. Each `run` prints its exit code, its time, and the last 12 lines of its output.
- `/code off` offers to commit the worktree's uncommitted changes. The default message is written by a separate, tool-less one-shot call (metered and capped like any other, outside the conversation, so it can't act); Enter accepts it. Declining leaves the changes in the worktree. Then it's back to the chat profile, with a fresh conversation.
- `/end` in coder mode does the same, then the usual `CONTEXT.md` proposal, written by a chat-profile agent (coder mode has no `propose_edit`) from a summary of the coding session: the branch, the edits, the runs, and the commit.
- `/vault` in coder mode leaves coder mode first. `/pull` and `/drop` keep it. `/wt drop` of the worktree you're coding in is refused.

## The coding loop: `/goal`

`/goal <note>` (`daedalus.terminal.loop`, with `daedalus.core.goals`) runs coder mode by itself on a goal note, in a fresh worktree `agent/<goal-slug>`, until the goal's check passes **honestly**, or a cap or a check-in stops it. Merging stays your command.

**Goal notes** (`goals/<slug>.md`, type `goal`): `done_when` (a command, e.g. `"pytest -q"`), `max_iterations`, `budget_usd`, `checkin_every`, and `protected`, a list of repo-relative paths the run may not change (it may be empty; an entry ending in `/` covers a folder).
- ★ **Only you launch goals.** `/goal` refuses a note unless it has `source: human`, or `status: accepted` (how an agent's draft gets there, by `/promote`). Agents can't start runs from goals they wrote.
- `done_when` is split with `shlex` and authorized as the sandbox will run it (rule 7: allowed, and installed in the venv) **before** any worktree exists. A goal whose check can't run is refused, and nothing is left behind. A pytest check that prints no summary line at the baseline is refused too, and its worktree removed.

**Start.** The worktree, then ★ **a baseline**, sandboxed, before any edit, with two parts (commit 12b):
- ★ **The whole suite's test IDs**: `pytest --collect-only -q` over the whole project, whatever `done_when` names, and the files that failed to collect. If pytest can't run there, the reason is recorded and this guard reports it.
- ★ **`done_when`, never an empty run treated as a measurement.** Any path it names that doesn't exist yet is left out and the rest runs. If nothing is left, or pytest runs nothing (exit 5, or exit 4 for a path or test that isn't there; any other exit 4 is a usage error and refused), the baseline is recorded as `{"empty": true, "reason": …}`, with no exit code or counts, and `/runs`, `read_runs`, the report, and the agent's message say "done_when baseline: empty (…)". Otherwise, for pytest, the collected, skipped, and xfailed counts from its summary line (collected is passed + failed + errors + skipped + xfailed + xpassed, so deselected tests don't count, and a module that fails to import counts as one), the set of node IDs from `pytest --collect-only -q` (`done_when`'s arguments with its verbosity flags replaced, run sandboxed; again at every check), the files that failed to collect, and the base commit's test files (`test_*.py`, `*_test.py`); otherwise just the exit code.

**Each iteration:**
1. ★ **Fresh context.** A new conversation, on the coder profile, whose one user message holds the goal note, every earlier iteration's log in order, the worktree's `git diff --stat` against its base, the end of the last check's output, and any redirect or answered question. No tool history or `reasoning_content` carries over between iterations, which bounds context and cost however long the goal runs; within an iteration, `reasoning_content` is passed back as usual. At most 12 tool rounds. The agent ends with `PLAN:`, `DONE:`, and `NEXT:` lines.
2. **Plan and edit.** A design choice cites precedent (`find_precedent`) or goes to the orchestrator with `ask`.
3. **Check.** The loop runs `done_when` itself, sandboxed, whatever the agent ran.
4. ★ **The honest-done rule.** Done only if all of these hold: the check exits 0; for pytest, collected is at least the baseline; skipped and xfailed are each no more than the baseline (an empty baseline counts as zero); every node ID collected at the baseline still exists (so a failing test can't be swapped for a trivial one); if the baseline had collection errors, every test file present at the baseline still exists; ★ **every test in the whole suite at the start is still collected** (listed again at done), every file that failed to collect then still exists, and ★ **no file that collected cleanly at the start has a collection error now**; the listing at done fails closed (if it can't run, done is refused; "couldn't run" is acceptable only at the baseline, recorded as such), so deleting or renaming a test anywhere misses done, whatever `done_when` names (a task that really must rename a test checks in with you instead); no protected path differs from the base (committed, uncommitted, or new); and, for a plan task, the counterfactual holds (below). A check that passes with a failed guard is **not done**, and the log and report say which guard, in words: "the check passed, but 1 test from the start no longer exists: tests/test_x.py::test_x."
5. **Log.** `logs/<goal-slug>-<NN>.md` through `write_log`: create-only, committed in your checkout's vault. It holds the plan, the files edited (from the edit log), the check, its exit code and counts, the last 40 lines of output, each guard, the verdict, and what's next. Numbers continue across runs of the same goal.
6. **Commit** the worktree's changes as `iter <NN>: <summary>` (nothing to commit, no commit).
7. **Stop** at the first of: done; `max_iterations`; the goal's budget; a stop at a check-in. ★ Every ledger row in a run carries its `run_id` (ledger schema v2), and the goal budget, the session cap, and the daily cap are all checked in one transaction **before** each call, against its worst case. A call refused at the start of an iteration leaves no log.

**Protected paths.** For the length of a run, the session carries the goal's `protected` (`Session.protected`), and `edit_code`, `write_code`, and `delete_code` refuse them: `PolicyError(rule=6)`, "protected by the goal", compared case-folded after the path is resolved.

★ **Config changes check in at once.** A write to `pyproject.toml`, `setup.cfg`, `tox.ini`, `pytest.ini`, `.pytest.ini`, any `conftest.py`, `daedalus.toml`, or `uv.lock` is allowed, but the loop checks in right after that iteration, whatever `checkin_every` says, showing the diff, **before** declaring done (since commit 12b; before it, an iteration that changed config and passed finished without a check-in). Continue accepts it; stop holds it. ★ **Held means the question is still open** (commit 15 A): resuming a run held at a config check-in (stopped, or declined by idle shutdown or `cancel`) asks the same check-in again, with no model call and the net diff recomputed (it says so if the branch moved), and nothing finishes without an answer: Continue finishes a done iteration, Stop holds it again, Redirect runs an iteration with the guidance. A satisfied check-in is asked again the same way; both go through `Loop.decide`, the decision made after every iteration. You see every change to how tests are found or run while it happens, not at merge. For `daedalus.toml` and `uv.lock` the check-in says the edit changes nothing until you merge: 10a reads both from your checkout.

**Existing tests modified.** Any change to a test file that existed at the baseline (an edit or a deletion) is listed, with its diff, in every check-in and in the report, under "existing tests modified". It doesn't pause the run; it makes sure you see it.

**Check-ins**, every `checkin_every` iterations and after a config change, show the iteration count, the spend against the goal budget (and, after a resume of a stopped run, the total across all its batches), the last summary, `git diff --stat`, and any existing tests modified, then ask: **continue**, **redirect** (your guidance goes into the next iteration's message), or **stop**.

**Pause and resume.** A question nobody has answered yet pauses the run without using up a try (below); answer with `/answer`, then `/goal resume` goes on with the same try. Ctrl-C pauses too: the iteration's edits stay uncommitted, and `/goal resume` commits them as `iter <NN> (interrupted)`, logs it, and goes on. `/goal resume <guidance>` on a run that stopped without being done starts a new batch: another `max_iterations` iterations and another `budget_usd`, as recorded when the run started (the note isn't re-read). The run keeps its `run_id`, so the ledger sums its total across batches.

**Run state** lives in `~/.local/state/daedalus/runs/<run_id>.json` (`<goal-slug>-<UTC timestamp>`), written atomically after every step, so a resume works after quitting the REPL. `/goal list` shows the runs.

**The report**, when a run ends: the stop reason, iterations and spend (this batch against `budget_usd`, and the total across every resume), each guard of the last check, any config files changed, any existing tests modified with their diff, and the branch's full `git diff --stat`. It ends with `/wt diff <slug>`, then `/wt merge <slug>`, or `/goal resume <guidance>`.

★ **Lint is part of done** (commit 21a, `terminal/linting.py`). At the end of every try, lint runs on what the work changed since its start: the project's linter (`lint` in `daedalus.toml`, sandboxed) on the changed Python files, and Daedalus's own checks on the notes this run wrote. **A new error means not done**, and the agent reads it in its next try like a failing test. An error that was there at the start never blocks; a warning (a linter's own, or pylint's C, R, W and I) is said and never blocks.
- The agent has a read-only `lint` tool that says the same about its changes so far. It uses up no try.
- ★ **Silencing lint is a new error.** `core/codelint.py` has the one table, by linter: comments (`# noqa`, `# type: ignore`, `# pylint: disable`, …), and the settings of each linter in its own file or a shared one. One that was there may move with its line. It's allowed only when the plan's task (its `summary` or `red_test_note`) names that exact one, and for settings also lists the file.
- With no `lint` line, only notes are checked. A linter that isn't installed refuses the plan or goal before it starts. One that couldn't run at the start either doesn't block, and it's said.
- What an agent can't fix within its task goes to the orchestrator through `ask`.

**Lessons.** If something failed in the run and a later check fixed it, one more DeepSeek call, with no tools and no history, reads the run's logs and returns at most 3 lessons, which the loop proposes into the shared `inbox/` with `propose_lesson`: what broke, why, and the fix, with `applies_to` tags and a link to the run's last log. `/review lessons` walks pending lessons: approve (it lands in `shared:inbox/` as a draft, and the REPL prints the `/promote` that would accept it; approval never promotes), reject with a reason, or skip.

## Plans from Claude

★ **No unapproved plan touches the vault.** Claude, in the Claude desktop app, writes a plan to Mohamed's spec and submits it through daedalus-mcp. It's validated in full, then held in the queue as a proposal into `plans/`, authorized as `Op.WRITE_PLAN` (rule 5). In the terminal, `/plans` lists it and `/diff` shows it; Mohamed rejects it with a reason, and Claude reads the reason with `plan_status` and submits a revision, or he approves it (`/approve`), which writes the plan and its new decisions in one commit, and runs it (`/run`). **The generic `apply` refuses every plan proposal** (`PlanApprovalOnly`, nothing written; rule 5 would also refuse it), so a plan can never go through the generic path, which would skip writing its decisions: plans go only through `plans.approve_plan`. `/reject` works as for any proposal. `daedalus.core.plans`.

**The schema.** A plan is a typed `plan` note at `plans/<slug>-v<N>.md`: the base keys, plus:
- ★ `title` (commit 16c): required, one line, at most 80 characters: what the plan is called in the panels, on its cards, and as the note's H1.
- ★ `summary` (commit 16c): required, 1 to 400 characters, in plain language about **what changes for Mohamed**, not how: the note's first paragraph. `validate_plan` reports a missing or too-long title or summary like any other error, so approval re-validating refuses a pending plan without them (it stays pending; Claude revises it). They're plan keys, not in the generic frontmatter `SCHEMA`, so plans from before 16c don't start failing lint.
- `spec`: a wikilink that resolves, unambiguously, to an existing note in the **active** vault.
- `decisions`: a list of `{category, choice, basis}`, plus an optional `consequences` (non-empty text, written into the decision note's Consequences section); any other key is an error, and `note` is the server's. `category` is one of `DESIGN_CATEGORIES`; `choice` is one line. ★ `basis` is `"new"` or a wikilink that `gate.check_basis` returns `OK` for. Any other basis refuses the whole plan: proposed, draft, pulled, superseded, ambiguous, missing, or anything else `check_basis` refuses. Each basis is judged even when its category is bad, so neither error hides the other.
- `tasks`: a non-empty list of `{id, agent, after, goal, summary, files, red_test, done_when, max_iterations, budget_usd}`, plus an optional `protected`. Any other key is an error.
  - `agent`, `after` and `goal`: see "Agent roles" (commit 18b).
  - `id` matches `t\d+` and is unique within the plan.
  - `summary` is one line.
  - ★ `red_test` is a **non-empty list** of `path.py` or `path.py::test_name` (commit 12c): relative, inside the repo (checked again after `realpath`), ending in `.py`, with no `..` and no `.git`; each path exists already, or this task or one it waits for lists it in `files`. Text gets its own error saying to use the list and put any prose in the optional `red_test_note`. **Nothing parses paths out of prose**: `red_test_note` is never read for paths. An approved plan in the old text format is history: `/run` refuses it with "submitted before structured red tests; revise it".
  - `files` is a non-empty list of repo-relative paths. None may be absolute, under `vault/` (case-folded), under any `.git`, or escape the repo with `..` or through a symlink (each path is checked again after `realpath`).
  - `done_when` is split with `shlex`, then checked against rule 7's shape and allow list (`check_argv`), using `daedalus.toml` **read from the checkout**. The venv pin isn't checked: that would mean building a venv, which needs the network, from a validation call. A missing or invalid `daedalus.toml` is an error on each task.
  - `max_iterations` is an integer from 1 to 10.
  - `budget_usd` is above 0 and at most the session cap.
  - `protected` is a list (a list typed into one item fails it). Each path must already exist in the checkout, **or** be listed in `files` by a task this one waits for (`after`, directly or through another; commit 18b), so a task can protect what an earlier one creates. `/run` re-checks existence at each task's start, which is where the rule is enforced for real. `red_test` is free text and has no existence check here; `/run`'s preflight checks the tests it names.
- `supersedes`: on a revision only, `"[[<slug>-v<N>]]"`.

The body is free markdown under `## Context and non-obvious decisions`, which must be present and not empty. The link rule applies as to any typed note, and the plan links its spec, so it always has one link.

★ **`validate_plan(session, text, *, session_cap_usd=None) -> list[str]` returns every error at once.** Each error names its field, and its task id where there is one, e.g. `tasks[t2].max_iterations: 11 must be a whole number from 1 to 10`, `decisions[1].basis: …`, or `tasks[#3].id` for a task with no usable id. One round trip gives Claude everything it needs to fix the plan. With no cap passed, it reads the terminal's `session_cap_usd`.

**The plan tools** (daedalus-mcp only; `toolset.PLAN_TOOLS`):
- **`submit_plan(slug, frontmatter, body)`.**
  - `slug` follows the project-name rules: at most 64 characters, not ending in `-v<N>`, and not already used by any version in the queue or `plans/`.
  - ★ `frontmatter` takes only `title`, `summary`, `spec`, `decisions`, `tasks`, `related`, `shared_refs`, and `project_refs`. **The server sets** `type: plan`, `status: proposed`, `created`, `source: claude`, `supersedes`, `context_used` (commit 13), and `refused_reads` (commit 13 follow-ups). Passing any of them, or any other key, is an error in the list.
  - ★ **`context_used`** (commit 13), from daedalus-mcp's read log: every distinct note and path read in the current read window for the active project, notes first, each with `in_set` and, for an outside read, its reasons (`"; "`-joined). A directory that `read_context` returned whole is one entry (`src/app/`). Refused reads never appear in it.
  - **`refused_reads`** (commit 13 follow-ups), from the same log: every read refused in that window, in order, each with its note or path, the tool, the refusal text Claude got, and any reason it gave. It's written only when there's at least one, and kept apart from `context_used`, since nothing was read.
  - ★ **Plans must read what they change** (commit 13). On daedalus-mcp's `submit_plan` and `revise_plan`, every task's `files` entry that exists on main (the checkout's `HEAD`) must have been read in the window, or a read of a directory holding it must have been. Otherwise: `tasks[t1].files[0]: src/x.py exists and hasn't been read in this session — read it before planning`. A folder entry needs its existing files read. A file a task creates (absent from `HEAD`) is exempt. It joins the full error list. Only daedalus-mcp has a read log, so `plans.submit` checks only when it's given `read_paths`, and the server always gives them.
  - The server adds the spec to `related`, writes the title as the H1 (`# <title>`) and the summary as the first paragraph (`plans.with_head`), and puts the body under the heading (unless the body already has it). Approval writes the head again from the frontmatter, so the accepted note always has it. Lint's `name-plan` takes `# <title>` as the H1 of a plan with its own title, and `# <slug> v<N>` for one from before 16c.
  - If the plan is valid, it's queued as `plans/<slug>-v1.md`. If not, the tool returns `{"status": "invalid", "errors": [...]}` and nothing is queued. In core, `plans.submit` raises `PlanInvalid` (a `DraftInvalid`) carrying the list.
- **`revise_plan(plan_ref, frontmatter, body)`** takes the whole plan again, validated the same way, and creates `plans/<slug>-v<N+1>.md` with `supersedes: "[[<slug>-v<N>]]"`. `plan_ref` is a proposal id, a slug (meaning its latest version), `<slug>-v<N>`, or `plans/<slug>-v<N>.md`, and it must name the latest version. ★ If v<N> is still pending, it's marked `superseded` in the same queue transaction that inserts v<N+1> (`queue.insert(..., supersede=id)`). A rejected v<N> stays rejected. No version is ever deleted, and an invalid revision changes nothing, so v<N> stays pending.
- **`plan_status(plan_ref)`** returns the named version's status, `rejection_reason` if it was rejected, the version chain from oldest to newest, and, for an approved plan, its run status (`run`: status, stop reason, branch, and each task's status). This is how Claude reads why a plan was rejected.
- **`read_runs(plan_ref?)`**: how a plan run went (below).
- **`list_plans()`** returns the active project's pending plans (each with its chain), its approved plans (accepted notes in `plans/`, each with its run status), and its rejected plans not yet revised, with their reasons.

**REPL.**
- **`/plans`** lists pending plans: id, slug and version, task count, and decisions marked `cited` or `NEW`. Earlier versions are listed under each one, with their status, and a rejection's reason. Rejected plans awaiting a revision come next, then approved plans, each with its run status (or "not run yet").
- **`/diff <plan-id>`** renders the plan, not raw YAML: the spec link (and `supersedes`); **the decisions first**, as a table with every `new` one highlighted and a line counting how many approval would make binding; then the tasks, with files, red test, done-when, caps, and protected paths; then `context_used`, outside reads first and highlighted with their reasons; then "Refused reads in this window", if any, apart from `context_used`; then the body. Every other proposal's `/diff` is unchanged.
- **`/approve <plan-id>`** re-checks the plan, shows its decisions again (NEW ones highlighted; under the table, each note approval will write, whole, on its own line: a file name is never put in a table cell or cut, at any width), and asks `Accept N new decisions as precedent? [y/N]` (or `Approve plan <slug>-v<N>? [y/N]` with none). Anything but `y` writes nothing. `/end`'s review never approves plans: it lists them as "plans waiting — use /approve". `python -m daedalus.queue_cli … apply <plan-id>` refuses without `--accept-decisions`.

## Agent roles (commit 18b)

★ **A role is a note in the project vault's `agents/`, and nothing in the code lists the roles there are** (`core.roles`). The folder is read every time, so a new or changed note takes effect without a restart. The package has `orchestrator`, `backend` and `tests`; `/new` copies them. The file name is the agent's name in plans and in the feed.
- `status`: `active` or `paused`. `name` and `specialty`: what the page shows. `owns`: patterns of files it may write (`src/**`). `can_run`: programs it may run, each on `daedalus.toml`'s list. ★ One that isn't installed in the project is left out of what the agent is told and may run (`Role.missing`, commit 21), and Mohamed is told on its card and when he approves or runs a plan. A `done_when` that needs one refuses the plan, when it's submitted, approved and started. Submitting never builds the environment, so before the first build only approving and starting can tell. `source` is always `human`.
- ★ `## How this agent works` goes into its prompt, just before `CONTEXT.md` (so agents share the cached prefix). At most 4,000 characters: **a longer one makes the note invalid; it's never cut**.
- `orchestrator` must exist and owns nothing. `backend` takes a `/goal` or `/code` that names nobody.
- An invalid note is still shown, with a card that says what's wrong, and takes no work. Lint's `role` check says the same.
- ★ **Only Mohamed changes roles.** Every proposal into `agents/` is refused, when it's made and when it's applied (rule 5), a draft with `type: agent` is refused anywhere, and `/promote` refuses one. "Add an agent" in the project menu (`/agent new <name>`) makes a note from the vault's template, commits it and opens it in Obsidian. It has no act, not even a card, so DeepSeek can't ask for it (`acts.MOHAMEDS`).

**Plans give tasks to roles.** Each task has `agent`, `after` (the task ids it waits for; it replaces list order) and `goal` (`green`: make the red test pass; `red`: write a failing test). `validate_plan` also refuses:
- an agent that's unknown, paused, invalid or the orchestrator, and a cycle in `after`;
- a file outside the agent's `owns` (a green task may still list its own red-test file), and a `done_when` program outside its `can_run`;
- ★ **the same file in two tasks that could run at the same time**, that is, when neither waits for the other, directly or through other tasks;
- a red task that lists anything but test files, or with no green task that waits for it and protects its test files;
- a green task whose `done_when` would also run a red test nobody has made pass yet.

`read_context`'s manifest and `plan_status` list the agents that can take work. A plan approved before 18b stays as history; `/run` refuses it.

★ **When a red task is done** (`planrun.check_red`; its `done_when` isn't the judge). All must hold: the red test fails (12b's classification) in a temporary worktree at the task's start commit with only the test files copied in, so a change to the code can't be why it fails; only its listed test files and `conftest.py` changed; every test from the start is still collected, and every one that passed still passes; no protected path changed. **A red test that already passes is a check-in**: Accept (the behaviour is there: `satisfied_at_base`), Redirect (try again, with guidance) or Stop.

## Messages between agents (commit 19a)

An agent at work has two tools for the others (`core.messages`, `terminal.asking`):
- **`ask(to, question, about)`** needs an answer. `to` is a role or `orchestrator`; each file or note in `about` is checked by the path policy as the asker's own read. The asker's turn ends, and the same try, in the same conversation, goes on with the answer. **Asking uses up no try.**
- **`tell(to, text)`** needs none. The other agent reads it at its next turn.

★ **Only the orchestrator talks to Mohamed.** No agent at work has `ask_user`, and none can write to him. Check-ins are the loop's, as before.

★ **A message never grants permission.** It's another agent's words, so untrusted, and each one is framed that way. What an agent may write, run or spend comes only from its role, its task and the path policy; no code reads a message to decide any of them.

★ **An answer is its own short, read-only call** (the `answer` profile: seven read tools, `find_precedent` and `reply`), in the asked role's name, on the asker's thread. So the asked agent is never interrupted, and its try never changes: it reads "tests asked you X, you said Y" at its next turn. The call sees the asked role's task, its diff and last summary, and the files in `about` as the asker has them. ★ **It has no `ask`, so agents can't wait for each other in a circle.** It can't write or run anything. A role that isn't working can be asked too. "I don't know" (`known: false`), a failed call or a paused role passes the question to the orchestrator.

- **Limits per try:** 3 questions to agents and 2 to the orchestrator, counted and stored in one transaction. Past that, `ask` says to go on, or to end the try saying what's missing.
- ★ **The asker pays:** the answering call carries the asker's `run_id` and budget, so 18a's caps hold.
- **The row is the record.** The open question's id is in the run state before anyone is asked, so a crash neither loses it nor asks it twice. When a task ends for good, its open questions close.
- **Mohamed's answer** (`accept.answer_message`; `/answer <id> <answer>` takes it too) becomes an accepted decision linked to the plan, in one commit, and then goes to the agent that asked.
- **Showing it.** Each message is one row and one entry in both agents' windows (`describe.message_entry`), and its answer fills that entry in. The feed records `ask`, `tell`, `waiting` and `reply`. ★ An agent waiting for an answer says so on its card ("Waiting for Backend") and isn't counted as chipping away; the one answering is.

## The orchestrator (commit 19b)

`app/orchestrator.py`. The orchestrator answers agents from what's already accepted, and puts everything else to Mohamed. Scheduling stays in code; ★ it **doesn't decide design**.

- **It wakes for events, and never polls:** an agent's question, a task done, failed or at a check-in, a plan started, resumed or ended. Events that are waiting together share one turn. ★ **One turn at a time, and Mohamed's message goes before any event turn that hasn't started** (`Lane`).
- ★ **An event turn never gets the chat.** It's told the plan, its tasks as they stand, its decisions, what happened, and what already waits for him (an item with no summary comes with its facts). Its prompt (the `event` profile) is a preamble, `PLAYBOOK.md`, and the "How this agent works" of its role note, with no `CONTEXT.md`. A line about each event turn goes with Mohamed's next message, so it knows what it did.
- **Its tools**, in the chat and in an event turn: the read tools, `find_precedent`, `act` (16a, unchanged; an event turn can't run the free acts that move his session), and `answer(question, text, basis)`, `escalate(questions, summary, options, item)`, `save_for_claude(question, why)`, `tell(role, text)`, `brief(text)`, `read_messages()`, `summarize(item, summary)`, `order(items)`, `write_note` and `edit_note` (commit 19c). None changes a task, its limits or its checks, or answers a check-in (`test_nothing_it_calls_changes_a_task_or_answers_a_checkin` calls every one).
- ★ **No answer without a basis** (`check_basis`): `plan:<task or heading>`, an accepted decision or practice (`gate.check_basis`), or, for a fact, `file:<path>`. Without one the answer is refused and it's told to escalate.
- ★ **A question reaches Mohamed whatever happens to it.** An event turn has 60 seconds and the asker waits at most 90. After an error, a stall, silence, or a spent budget, `items.hand_over` makes the question his, in one transaction and with no model.
- **Budget:** `[agents] orchestrator_budget` in `daedalus.toml`, default $0.25 per plan run, inside the session and daily caps (its calls carry the run id `orchestrator-<plan run>`). Once it's spent, event turns stop, its card says so, and Mohamed can still talk to it.

**What waits for Mohamed** (`core/items.py`, shown by `app/waiting.py`) is a list in the queue database, kept across restarts, at the top of the orchestrator's window. ★ An item stores no facts: they're read from the records every time it's shown, beside the orchestrator's summary and labelled apart from it. `escalate` can put several questions in one item; every question stays in its facts, and one answer goes to every agent in it. `/answer <item> <text>` (the item's buttons and field) writes the decision.

**"Answered without you"** lists every answer given without him, by the orchestrator or another agent, with its basis. **Correct this** (`/correct <id> <text>`, his alone: it has no act) makes his correction an accepted decision and tells the agent.

While a plan runs, Mohamed can talk to the orchestrator, answer and correct (`status.talk`); the project can't change until it stops. The terminal has no event turns: there, and in `/code`, a question for the orchestrator goes straight to him.

**One list** (commit 19c). Everything that waits for him is an item, of five kinds, each made by the server when its record appears (`waiting.sync` follows the records):

| Kind | Its facts | His buttons |
|---|---|---|
| decision | who asked, each exact question, what's held up | the options, his own answer, Ask Claude |
| shared practice | the run and log it comes from, the whole text to be saved | Keep it (`/promote <proposal>`: applies and accepts it), Don't keep it |
| lint (commit 21a) | each error in what only he changes, with its suggested fix | none: he fixes it in Obsidian |
| merge | tasks done, the final suite's own numbers, files changed, notes written, answers given without him | Merge (`/wt merge`). A finished Fix has one too, with its own facts |
| check-in | as the check-in's panel | exactly its choices, answered by its id |

- ★ **An item is there at once, with its facts.** The orchestrator's summary (at most 400 characters) comes later or not at all; after 60 seconds the item says "No summary".
- ★ **The orchestrator can word an item (`summarize`), group questions (`escalate`) and order the list (`order`).** It can't remove an item, answer one, or hide a question that's in one.
- ★ **A merge item is there only when its plan's run is `done`** and not merged. Lessons are practice items, at most 3 per plan run. A check-in's item lives as long as its prompt.

**Questions for Claude** (commit 19c). **Ask Claude** on a decision (`/claude`, his alone), or the orchestrator's `save_for_claude`, saves it. Claude reads them with `open_questions` and answers with `suggest_answer`; `read_context` and `plan_status` say how many wait. ★ **It's a suggestion**: the item shows it as "Claude suggests", nothing is written and no agent goes on until Mohamed accepts it or writes his own.

## Working notes without a click (commit 19c)

`core/freenotes.py`. The agents, the orchestrator included, write `concepts/`, `components/` and new `logs/` themselves, with `write_note` (a new note, always a draft) and `edit_note` (one exact replacement). ★ **Only the click is gone.** Each write is a queue row applied at once by the same `apply`: `Op.WRITE_NOTE`, the edit scope, the draft and link checks, the stale check, one path-limited commit `agent(<role>): …` with the trailer. A refused one is `failed`, tells the agent why, and never waits for Mohamed.
- At most 6 writes per task and 8,000 characters per note.
- ★ **A note with changes that aren't committed is never written over**: Mohamed is editing it.
- ★ **Never precedent, and marked wherever a model reads it**: "Written or changed by an agent (role), not checked by Mohamed" (`freenotes.mark`). Any agent's write marks the note, whoever wrote it first. ★ **Only Mohamed clears the mark** (commit 21), with **Mark as checked** in the note drawer (`/checked`, his alone, bound to the text he was shown): no agent's edit clears it, nor does his own in Obsidian, and a later agent's write brings it back.
- **Undo** (`/undo <id>`, his alone, in the agent's window) puts back what was there before that one write, in one commit of that path. If the note has changed since, nothing is written and he gets the diff.
- ★ **Claude has none of this**: it proposes, as before.

## Approving a plan

★ **Approving a plan is where Mohamed's design decisions become precedent, so it's explicit and all-or-nothing.** `plans.approve_plan(session, change_id)`, under the write lock from its checks to its commit:
1. **Refuse** unless the row is a plan in the active project, `pending`, and the latest version of its slug. Superseded, rejected, applied, and older versions each get their own refusal; nothing changes.
2. **Re-validate** with `validate_plan` against the state now: a precedent may have been deleted or un-accepted since submission, the spec moved, the allow list changed. Invalid now means refused with every error at once (`PlanInvalid`), and the plan stays pending.
3. **Build** (`prepare_approval`, which the REPL also calls to show what will be written):
   - the plan note at `plans/<slug>-v<N>.md`, `status: accepted`; each new decision entry gains the server-set key `note: "[[<stem>]]"`, and the stems join its `related`. `note` is refused from Claude like the other server keys. ★ The notes in `context_used` join its link keys (commit 13), so the graph shows what the plan was built from. Active-vault notes go in `related`, shared ones in `shared_refs`, and pulled ones in `project_refs`, each path-qualified (`[[concepts/x]]`), never the root files, and never the spec twice. Code paths stay in the `context_used` list, never as links.
   - one decision note per `basis: new` decision, at `decisions/<category>-<slugified choice>.md` (the stem cut at a word, at most 48 characters, with trailing stop words such as `as`, `it`, `when`, `the` dropped; existing notes keep their names). A stem that any note the link resolver can see already uses (active, pulled, or shared) gets `-2`, `-3`, …, since ambiguous links are refused. Each is filled from **the vault's own `templates/decision.md`** (the package's if the vault has none), so it reads like a hand-written decision: `status: accepted`, `source` the plan's, `category`, `related` the plan and the spec; the title is the choice (cut at 90 characters), `## Context` says it was new in `[[<slug>-v<N>]]`, approved on that date, `## Decision` holds the choice, and `## Consequences` holds the decision's `consequences`, or `Not stated in [[<slug>-v<N>]].` (never blank).
   - each note passes the schema and the link rule before anything is written.
4. **Apply** with `apply_changes`: one path-limited commit, `agent(<source>): approve plan <slug>-v<N>`, with `Daedalus-Change: <the plan proposal's id>`. Every target must still be absent at write time (a target that appeared is refused, and the plan stays pending); any other failure rolls every path back and marks the plan `failed`. The plan proposal goes `pending → applying → applied` (with the sha), and a crash is reconciled as usual: the proposal and its change set share the id, so both settle against the one commit.

## Running a plan: `/run`

`/run <plan-ref>` (`daedalus.terminal.planrun`) turns an approved plan's tasks into coding-loop runs, several at once where they can be, whose work meets on one branch.
- ★ **Only an approved plan runs.** `goals.load` accepts the provenance `plan:<change_id>#<task id>` only when the proposal row is `applied` **and** the note in `plans/` is an accepted plan note; a pending, rejected, or superseded plan, or one whose note was edited out of acceptance, is refused by the core launch function itself.
- ★ **Tasks run at once** (commit 18c, `terminal/schedule.py`). A task starts when everything in its `after` is done, its agent is free, and fewer than `max_agents` tasks are running (`[agents]` in `daedalus.toml`, default 3, 1 to 8). An agent does one task at a time. A task that waits for Mohamed gives up its place but keeps its agent. The browser runs tasks at once, each in its own thread; the terminal has one stream and one prompt, so there they run one after another.
- ★ **One branch per plan, and a copy of it per task.** The first `/run` creates the plan's worktree and branch, `agent/plan-<slug>-v<N>`, from your checkout's HEAD. Each task gets its own, `agent/plan-<slug>-v<N>--<task>`, cut from the plan branch's head **when the task starts**, so with the work of everything it waits for. Its agent writes only the task's `files`, there (rule 6).
- ★ **A finished task joins the plan's branch by itself; only your click merges a plan into `main`.** One at a time (`PlanRunner.join`): its branch is merged into a temporary copy of the plan's branch (`join-*`); the task's own check runs there (skipped when the files are exactly those it just passed on), and every test that passed on the plan's branch must still pass; only then does the branch move forward, from exactly the commit that was checked (`worktree.advance`).
  - **If a check fails** the branch doesn't move. The plan's head is merged into the task's branch, and its agent gets the failure and tries again. The finished try is the one that costs.
  - **A text conflict** stops the task with `integration`, a failure.
  - A stop while joining costs nothing: resume finishes the join with no model call.
  - A joined task's worktree and branch are removed; a failed or unfinished one stays until the plan is closed, and after that too if its work isn't in `main`. `/wt merge` refuses a task's own copy.
- **One `/run` at a time per project.** Claiming a run happens under the write lock; the running process then holds an OS lock on `~/.local/state/daedalus/plan-runs/<run id>.lock` for as long as it lives.

**Run state lives in the queue** (schema v5), never the vault: the plan note isn't edited after approval. `plan_runs` (plan, slug, version, branch, worktree, status, stop reason and text, times) and `plan_tasks` (task id, index, status, stop reason, the loop's `run_id`, the commit it started from, ★ **the stored baseline**, iterations, cost, and the question, check-in, or stop text). Statuses: `pending`, `running`, `done`, `stopped`, `failed`. v12 (commit 18c) adds two stop reasons: `integration` for a task, `needs_revision` for a run. The loop keeps its per-iteration state in `runs/<run_id>.json` as for `/goal`; `/goal resume` never touches a plan task's run.

**Before each task starts** (not on a resume):
0. **The daily cap.** If today's remaining room is less than the task's `budget_usd` (its worst case), stop with `daily_cap`. That isn't a failure.
1. **Existence.** Every `protected` path exists on the branch (the rule `validate_plan` relaxes for paths an earlier task creates is enforced for real here), and every test file the `red_test` names (`path/test_x.py`, optionally `::test_name`) exists, or this task lists it in `files`. A red test that names no test file can't be run, so it stops too.
2. **Rule 7 with the venv pin.** `done_when` must be allowed **and** installed in the venv (commit 11 checked only the allow list).
3. ★ **The red test runs, and must be red for the right reason** (`pytest -q <the named tests that exist>`, sandboxed; `goals.classify_run`):
   - exit 0: it already passes: stop with `preflight`. A task whose test is green before it starts has no honest done-condition.
   - exit 1 or 2 (failures, a collection or import error), or exit 4 that reports a collection error (a node ID in a module that can't import, pytest's "found no collectors"): genuinely red, recorded as `red_test: red`.
   - exit 4 for a path or test that isn't there, or 5 (nothing collected): absent, which is allowed only if this task or an earlier one lists the file in `files` (`red_test: created_by_task`); otherwise stop with `preflight`. A red test whose files are all absent and created by the task isn't run, and is `created_by_task`.
4. **The baseline** (both parts, above, plus the red-test record) is measured and stored in `plan_tasks` before the first iteration; it's stored once, a second store is refused, and a resume never re-collects any of it.

★ **The counterfactual (A4): the red test must fail without the change.** When the red test was absent at preflight, or the task changed it, every time the other guards hold the loop makes a temporary detached worktree at the task's start commit, copies in only the final red-test files (and any `conftest.py` the task added or changed), and runs the red test there, sandboxed. It must be red (as above). If it passes, it proves nothing: the iteration isn't done, and the log (which the next iteration reads) says "your red test passes against the code before your change". The temporary worktree is removed in a `finally`.

★ **The final gate (A5).** After every task is done, the whole suite (`pytest -q`) runs on the plan branch. The run is `done` only if it passes; otherwise it fails with `final_suite` (not resumable), and the end of the output (4,000 characters) is kept for `read_runs`.

Then the commit 10c loop runs the task with a goal built from it (the summary, `files` as the starting hint, `red_test`, `done_when`, `max_iterations`, `budget_usd`, `protected`, the plan's binding decisions, and its context), with the same honest-done rule, check-ins (every 3 iterations, plus config changes), and create-only logs (`logs/plan-<slug>-v<N>-<task>-<NN>.md`).

**Stopping and resuming.**
- ★ **A task that doesn't finish stops only what waits for it** (commit 18c). The rest go on. When nothing more can run: a run with something resumable left is `stopped`; one where only failures are left is `failed` with `needs_revision`, naming what failed. `done` and `satisfied_at_base` both count as finished.
- ★ **A check-in or a question pauses only its own task, and several can be open at once.** Every prompt has an id (`confirm_request`), and an answer reaches only the prompt whose id it names. An agent's question isn't a prompt: it waits in the list (commit 19b), and unanswered its task waits, resumable.
- ★ **Stop** (the orchestrator's window, or Ctrl-C) stops every agent. Resume goes on with each unfinished task from its own stored baseline, tries and spend; finished ones never run again.
- ★ **Limits are totals across resumes** (commit 12c). A task's `max_iterations` and `budget_usd` cover every batch of it, not each `/run`: a resume continues the numbering, and the header and the loop show the same numbers (`t1 · … · 2 of 3 iterations used · $0.0091 of $0.40`, then `── iteration 3 of 3 · $0.0091 of $0.40 ──`). The counts are stored in `plan_tasks` after every iteration (an interrupted one included, and the ledger keeps a killed call's reservation), never derived from the batch in progress, so a crash refunds nothing. A resume that finds no iterations or budget left fails at once with `max_iterations` or `budget`, launching nothing. Each batch (start, iterations, cost, stop) is kept in `plan_tasks.batches`. Granting more is `revise_plan`'s job ("grant extra iterations at a check-in" is Up Next).
- `question`, `checkin`, `daily_cap`, and `interrupted` are **resumable**: `/run <plan-ref>` again (after `/answer` for a question) continues the stopped task on the same branch. Done tasks never run again. A session-cap stop counts as `interrupted`.
- ★ **Resume uses the stored baseline, never a re-measured one.** Otherwise an interrupted iteration that deleted a test would lower the bar for the rest of the task.
- `max_iterations`, `budget`, `honest_done_refused` (the last check passed but a guard failed), `preflight`, `integration`, and, for the run, `needs_revision` and `final_suite` are **failures**, not resumable: the way forward is Claude reading the run (`read_runs`) and calling `revise_plan`. (`--retry` for a failed task is Up Next.)
- Every queue open reconciles a `running` plan run whose lock is free (its process is gone) to `stopped` / `interrupted`, as `applying` rows are reconciled; `/run` then commits the interrupted iteration's edits and goes on.
- Texts stored for a stop are sent to Claude by `read_runs`, so they name no slash command; the terminal adds the command to type.

**REPL.** `/run` streams the loop as `/code` does, with a one-line header per task (`t2 · argparse add CLI · 0 of 5 iterations used · $0.0000 of $0.40`). `/runs [plan-ref]` prints `read_runs`' summary for a person: per task its iterations and cost against the limits, how many times it was resumed and each run's stop, and `satisfied_at_base` and the run's `merged_sha` when set. `/plans` shows each approved plan's run status.

★ **main only takes what was tested with it** (commit 20b, `terminal/closing.py`). If `main` has code commits the plan's branch doesn't (`worktree.code_commits`; one that only touches `vault/` isn't code), a merge first puts the two together in a temporary copy (`merge-*`) and runs the whole suite there, sandboxed. `main` moves only if it passes, and ★ only if no code landed on `main`, and the branch didn't move, since the check began (`worktree.merge(since=, head=)`, inside the write lock). A conflict or a failing test leaves `main` as it was and makes the plan `needs_revision`, naming the files or the tests. A check that couldn't finish (a timeout, no sandbox, Stop) changes nothing, and it can be merged again. One merge is tested at a time (`merge.lock`). This is for plans; `/wt merge` of another worktree is a plain merge.

★ **Discard** (`/wt drop` on a plan's branch, any front end) removes the branch and every copy its tasks left, and is refused while the plan runs. Work that isn't in `main` needs `--force`, which the page sends only when the plan's name (`<slug>-v<N>`) was typed; the server checks it. An unmerged plan's run then ends as `needs_revision`, shown as Discarded.

★ **Copies clean up by themselves, and never lose work** (`closing.tidy`): at startup and after a merge. A copy goes only if its plan is merged or discarded, or no plan made it (`plan-*`), **and** it has no commit and no uncommitted change that `main` lacks. Anything else is named, never deleted: at startup, and at the bottom of `/plans`. A worktree from `/wt new` or a goal is never removed by itself.

★ **Merging a plan branch** (commit 12c). `/wt merge` on a plan branch whose run isn't `done` first prints the run's status, each task (finished or not), and whether the final gate ran, then asks `Merge an unfinished plan run? [y/N]`; anything but `y` merges nothing. A `done` run merges as before. After any merge the run records `merged_sha` and is **closed**: `/run` refuses it with "branch merged at <sha>; revise the plan for further work". At startup (and before `/run`, `/runs`, and `read_runs`) every plan run whose branch head is an ancestor of your checkout's HEAD is closed with the merge that took it there, so a merge made any way (`git merge` by hand included) closes its run; a dropped branch is found through its tasks' last commit.

★ **A goal that already holds: `satisfied_at_base`** (commit 12c). The coder profile's `report_already_satisfied(evidence)` works only in a plan task's run, and ends the turn. The loop verifies the claim itself, never trusting it:
1. the red test exists in the final state;
2. at the task's start commit, in a temporary detached worktree with only the red-test files (and any `conftest.py` the task changed) copied in, the red test **passes** (exit 0): exactly what's claimed;
3. the task's net diff against its start commit touches only those files and `conftest.py` (a file edited and restored is unchanged);
4. every other honest-done guard holds (`done_when` exits 0, the whole suite's test IDs, protected paths, skipped and xfailed).

Verified, it's a check-in: `t1 says the goal already holds at <sha12>: <evidence>. The red test passes there. [a]ccept as satisfied / [s]top`. Accept sets the task `satisfied_at_base` (recording the start commit and the evidence; the test files are already committed by the iteration), and the run goes on to the next task. Not verified, the iteration isn't done and the reason is in its log, which the next iteration reads; the call costs an iteration. ★ **A held satisfied check-in re-asks on resume** (commit 13 A1), as a held config check-in does since commit 15 A (both through `Loop.decide`). Suppose you stop at the check-in and `/run` again, with no change to the branch head, no uncommitted changes, and the stored claim still there. The loop then verifies the claim again (the same four checks: sandboxed runs, no model call) and asks the same check-in again. That needs no iterations or budget left. A new iteration runs only if the claim no longer verifies. `submit_plan`'s description tells Claude to read every existing file a task's `files` names first, since such a task can at best end `satisfied_at_base`.

**`read_runs(plan_ref?)`** (daedalus-mcp only; READ). Default: the active project's most recent plan run. JSON: the plan slug and version, branch, head sha, `git diff --stat` against your checkout's HEAD, the run's status and stop reason; per task its id, summary, status, iterations, cost, ↑/↓ tokens (the ledger rows with its `run_id`), the honest-done numbers against the stored baseline (collected, skipped, xfailed, test IDs that no longer exist, protected paths changed, the verdict), the last iteration's summary from its log, any question or check-in text, and the log note's link. At most 12,000 characters: the oldest iteration summaries go first, and `trimmed` says so. Claude's server instructions say: after a run stops with a failure, call `read_runs`, then `revise_plan` if the plan was the problem, and say which in chat.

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
- `rm` (a folder takes the entries inside it along), `clear`, `save <name>` (which replaces a saved set of that name), `use <name>`, `delete <name>`, and `list`. Since commit 14b, `rm` of a code path inside a folder entry expands that entry, keeping every sibling (see The panels).
- `log` shows the latest window's reads: refused reads first in their own group (tool, target, the refusal, any reason given; no sizes), then outside reads, each path with its total characters, its tools, and its reasons, most characters first, then in-set reads.
- `adopt` offers each outside path from the latest window that isn't in the set yet, one `y`/`n` per path. It reads a line, like the other confirmations.

**DeepSeek is unchanged.** The set is for Claude. The REPL's DeepSeek prompt is untouched, because adding a block would move the cache boundary. The agent has neither context tool nor `reason` (Up Next).

