# CONTEXT

## Log

### 2026-11-25 — Commit 1: vault templates, shared vault template, registry example, template contract test

- Scaffolded the repo: `pyproject.toml` (uv, Python ≥3.11, runtime dep `pyyaml`, dev extra `pytest`), `.gitignore`, `CLAUDE.md`, this file. No package code yet.
- `templates/project-vault/`: 11 folders with `.gitkeep`, `AGENTS.md` (purpose, who-writes table, schema, design choices, linking), empty `CONTEXT.md`, `.gitignore`, and seven note templates (decision, component, experiment, concept, goal, question, plan).
- `templates/shared-vault/`: 4 folders with `.gitkeep`, `AGENTS.md`, `.gitignore`, and practice and lesson templates.
- Live shared vault at `~/daedalus/shared/` (its own git repo) with two accepted practices: `red-test-first`, `one-commit-one-change`.
- Registry: `config/vaults.example.toml` here; the real one is at `~/.config/daedalus/vaults.toml` and isn't committed.
- Scratch project `~/code/daedalus-scratch/` with `vault/` copied by hand from the template. Commit 6's `/new` replaces the manual copy.
- `tests/test_templates.py`: 118 tests over the real template files. Proved red by deleting `code:` from `component.md`, by unquoting `{{date}}` in `decision.md`, and by putting a YAML comment back in `plan.md`.
- Obsidian live check passed: Templates plugin inserts both templates, `created` fills with a real date and is typed as Date, `related` produces a graph edge, Properties shows every key without errors.

### 2026-11-25 — Guard: the repo root is not a vault

- During the live check, Obsidian opened `~/code/daedalus` as a vault by mistake and wrote a `.obsidian/` into the repo root. `test_repo_root_is_not_a_vault` now fails while that folder exists. Proved red with an empty `.obsidian/`. Suite: 119 tests.

### 2026-11-25 — Commit 2: daedalus.core read layer, path policy, FTS search, benchmark

- `pyproject.toml` gains a hatchling `[build-system]`; package code lives in `src/daedalus/`.
- `daedalus.core`: `schema` (SCHEMA moved here from the template test), `registry`, `session`, `policy` (seven rules, `Op` enum), `notes`, `links`, `index` (SQLite FTS5), `tools` (`list_notes`, `read_note`, `backlinks`, `search`). Nothing in this commit writes to a vault.
- Tests: 348 in total, which is the 119 template tests plus 229 in `tests/core/`. Fixtures copy the real templates into `tmp_path`.
- Proved red three ways. Deleting rule 2's shared-vault branch fails the rule-2 tests, because deny-by-default then refuses with rule 1. Replacing `realpath` with path joining fails the four symlink tests. Making `search()` scan every file fails the benchmark at 362 ms.
- Benchmark on a 10,000-note vault (Apple silicon Mac, APFS): warm `search()` with its freshness walk has a median of about 30 ms (29–37 ms across runs), and `authorize()` about 25 µs.
- Live smoke (`scripts/smoke_read.py`) against the real registry: lists scratch and shared, reads `shared:practices/red-test-first.md`, finds `red-test-first` as a backlink of `one-commit-one-change`, and finds it again searching "failing test". Both vaults hash the same before and after the run.

### 2026-11-25 — Fix: exclude templates/ from search and link resolution

- `list_notes` skipped `templates/`, but search, link resolution, and backlinks didn't. Searching "Decision" returned `templates/decision.md`, and a real `goals/goal.md` was reported ambiguous with `templates/goal.md`. The skip now lives in `index.walk_markdown`, the one walk that feeds all four tools. Existing indexes drop their template rows on the next refresh.
- Two new tests: `test_search_never_returns_templates` and `test_note_named_goal_not_ambiguous_with_template`. Both failed against the commit-2 code before the fix. Suite: 350 tests.

### 2026-11-25 — Commit 3: proposals, approval queue, apply + commit, write integrity

- `daedalus.core.queue`: SQLite proposal queue at `~/.local/state/daedalus/queue.sqlite`, in WAL mode. Ids are 14 characters and sort by time; content is capped at 256 KB.
- `tools.propose_note` / `propose_edit` / `propose_lesson` validate drafts against `SCHEMA` and write only to the queue. `tools.write_log` uses an exclusive create and commits at once.
- `daedalus.core.apply`: `apply` (seven steps), `reject`, `pending`, `recent_rejections`, `diff`. All writes go relative to a directory fd opened with `O_NOFOLLOW`, under one cross-process lock.
- `python -m daedalus.queue_cli --vault <name> list|diff|apply|reject`: a stopgap until commit 5's REPL.
- Tests at first build: 445. The 95 new ones included the 33-row integrity table (`test_write_integrity.py`). Write-path fixtures are real git repos, built once per session and copied per test, with the user's global git config ignored.
- Test 11 found a real bug. On a brand-new queue file, `PRAGMA journal_mode = WAL` returns "database is locked" without consulting the busy timeout. The fix only switches when the database isn't already in WAL, and retries the switch with backoff.
- Proved red three ways. Removing the `base_sha256` check fails test 4: apply overwrote the human edit. `open(path, "w")` in `write_log` fails test 10: two concurrent racers both succeeded. `git commit -a` fails test 3: staged and unstaged work was swept into the agent's commit.
- Source is enforced. A create's frontmatter `source` must equal the proposal's. An edit may change it only in a human proposal. The tests for this found a real bug: editing a hand-written draft git didn't track failed, because `git commit --only` refuses untracked paths. Such edits are now staged first and unstaged on rollback (with `git rm --cached -f`, the only form git accepts once the file is restored).
- Crash recovery: the `applying` status, schema version 2 (migrated in place from version 1), and reconciliation on every queue open. The crash test (a subprocess that `os._exit(1)`s right after the replace) failed before reconciliation existed: the agent's content stayed in the vault, uncommitted. It now passes, along with a crash after the commit (reconciled to `applied`), a file edited after the crash (left alone), and a live apply holding the lock (not touched).
- The write lock is `fcntl.flock`. A holder that `os._exit(1)`s releases it, and the next apply succeeds in under a second.
- Final suite: 463 tests.
- Live check: proposed `inbox/hello.md` into scratch, then listed, diffed, and applied it with `queue_cli`. That made commit `748cecb` (`agent(human): live check: hello note` plus a `Daedalus-Change` trailer), touching only that file. Then proposed a lesson into shared and rejected it; the shared HEAD stayed at `b9bfa46` and its `git status` stayed clean.

### 2026-11-25 — Commit 4: daedalus-mcp server and Claude desktop connection

- `daedalus.core.state`: `load_session` / `save_state` over `~/.config/daedalus/state.json`, with `StateError` messages that say how to fix the file. `python -m daedalus.state show | set-active | pull | drop` is a stopgap. The real state file now says `{"active": "scratch", "pulled": []}`.
- `tools.list_files` (git's view of the active repo, minus `vault/`, capped at 2,000 paths) and `tools.read_code` (2,000 lines and 200,000 characters per call, paged, binary refused), both through `authorize(Op.READ)`.
- `daedalus-mcp` (`src/daedalus/mcp_server.py`, `fastmcp==4.2.6`): exactly eight tools, `source="claude"` set by the server, the session loaded on every call, refusals returned as tool errors, logs to stderr and `~/.local/state/daedalus/mcp.log`.
- Tests: 500 in total, 37 new (`tests/mcp/test_server.py` 20, `tests/core/test_state.py` 17). The MCP tests use FastMCP's in-memory client against the core `gworld` fixture; one starts the installed `daedalus-mcp` script and parses every stdout line.
- Proved red four ways. Registering `apply` fails the exact-tool-set test. A pass-through `source` parameter fails the no-source and can't-impersonate tests. `print("ready")` at startup fails the stdout test (`JSONDecodeError` on `'ready\n'`). Caching the session at startup fails the switching test: after the switch to gamma, reading gamma was refused.
- Claude desktop app: `~/Library/Application Support/Claude/claude_desktop_config.json` backed up to `.bak`; a `daedalus` entry merged in under `mcpServers` (there were none before), with absolute paths to `uv` and the repo. The exact command was checked first from `/` with a bare `PATH`.
- `~/code/daedalus-scratch` gained a two-line `README.md` (`docs: scratch readme`) for `read_code` to read.
- Live check, run from a Claude Code chat in the desktop app. `mcp.log` confirms every call went through daedalus-mcp. Claude showed the scope (scratch active, nothing pulled), listed the scratch and shared notes, quoted `red-test-first`, and showed the scratch `README.md`. Asked to add "always use tabs" to shared `practices/`, it reported "Refused by rule 2: PROPOSE in the shared vault is allowed only in: inbox/" and queued nothing. It proposed `scratch:inbox/hello-from-claude.md` (type concept, `shared_refs: ["[[red-test-first]]"]`), which `queue_cli list` showed as `(claude)`; it was rejected with "live check: rejecting on purpose".
- The live log showed FastMCP logging every refusal as `ERROR Error calling tool`. Refusals now raise `ToolError(..., log_level=DEBUG)`, so a refusal appears once, at INFO, and only real faults appear at ERROR. `test_refusals_are_not_logged_as_errors` failed before the change.

### 2026-11-25 — Commit 5: terminal REPL, DeepSeek streaming, token meter, spend caps

- `daedalus [project]` (`daedalus.terminal.repl:main`) is a plain REPL: `prompt_toolkit` input, `rich` `Live` output, and `/cost`, `/pending`, `/diff`, `/approve`, `/reject`, `/help`, `/quit`.
  - A DeepSeek agent answers using the eight daedalus tools; `propose_note` carries `source="deepseek"`.
  - `queue_cli` stays as a debug tool.
- **The key is in the macOS Keychain** (`keyring`, service `daedalus`, account `deepseek`), with a `DEEPSEEK_API_KEY` override. `python -m daedalus.secrets set|status`.
- **Modules:**
  - `terminal/pricing.py`: the price table (`checked: 2026-11-25`), peak windows in UTC.
  - `terminal/ledger.py`: `ledger.sqlite`, WAL, worst-case reservations.
  - `terminal/deepseek.py`: OpenAI SDK, streaming, retries.
  - `terminal/meter.py`: estimates, caps, the meter line, interrupted calls.
  - `terminal/prompts.py`: the byte-stable system prompt.
  - `terminal/agent.py`: tools, a 12-round loop, `reasoning_content` kept.
  - `terminal/config.py`.
- The tool bodies moved from `mcp_server.py` into `daedalus.toolset`, shared by both front ends. A test checks that the agent's argument names match daedalus-mcp's.
- **Tests:** 587 in total, 87 new in `tests/terminal/`. They replay recorded SSE streams through `httpx2.MockTransport`, with an in-memory keyring; nothing reaches the network.
- **Proved red five ways:**
  1. The streamed estimate as the final number fails the snap test (`300 == 512`).
  2. Pricing everything off-peak fails the peak-is-double tests.
  3. Checking the cap after the request fails all four cap tests (the transport received a request).
  4. Stripping `reasoning_content` fails the pass-back test (`KeyError: 'reasoning_content'`).
  5. Building the prompt from a `set` fails the cross-process test, where eight hash seeds gave two different prompts. Two assemblies in one process stayed identical, as expected.
- **Two real bugs found by the tests:**
  - Float sums of `cost_usd` crossed a cap they shouldn't (15 × $0.20 = 3.0000000000000004 > 3.00); caps now compare at nanodollar resolution.
  - `executescript()` would have committed the ledger's schema transaction early; the DDL now runs statement by statement.
- **Live check** (off-peak, 04:45 UTC, `deepseek-flash`):
  - The first question ran `get_scope`, `read_note red-test-first`, and `backlinks`, then quoted the practice correctly and found `one-commit-one-change`.
  - Meter lines (billed): `↑ 2,869 (0 cached) ↓ 66`, then `↑ 3,295 (2,816 cached) ↓ 51 (reasoning 5)`, then `↑ 3,397 (3,200 cached) ↓ 204`.
  - The second question started at `↑ 3,627 (3,456 cached)` and proposed `scratch:inbox/deepseek-hello.md` with `source: deepseek`. It was rejected from the REPL with `/pending`, `/diff`, and `/reject`.
  - Six calls cost $0.001744 in the ledger. DeepSeek reported 10.00 USD both before and after, because the balance has two decimals and the spend was under a cent.
  - The key appears in none of the 473 files under the state and config dirs, the repo (minus `.venv`), and both vault repos.

### 2026-11-25 — Fix: link rule counts any link field; root files aren't link targets

- In the commit-5 live check, DeepSeek linked its draft to `[[CONTEXT]]`. It read `AGENTS.md` §5 ("every note links to at least one other note") as needing a `related` link, and the scratch vault had nothing else to link.
- Both `AGENTS.md` templates, and the live scratch and shared copies, now say that any of `related`, `shared_refs`, `project_refs`, or a body link satisfies the rule, and that `AGENTS.md` and `CONTEXT.md` are never valid link targets. The shared vault's `AGENTS.md` gained a section 5, Linking. The vault changes are committed in their own repos.
- `tools.link_errors`, run at propose time: a typed draft needs at least one link, and none may resolve to, or be named, `AGENTS` or `CONTEXT`. The `propose_note` tool description says so too.
- `tests/core/test_draft_links.py`, 17 tests:
  - a draft linking only to `[[CONTEXT]]` is refused; it failed first with `DID NOT RAISE DraftInvalid`;
  - a draft whose only link is in `shared_refs` is accepted;
  - quoted and unquoted `created` both validate;
  - every link field counts, and so does a dangling link;
  - root-file links are refused in any field or the body.
- The integrity table gained `link_only_to_context` (36 rows). Twelve older tests proposed typed drafts with no links and now give them one. Two tests that listed every error now also expect the "no links" error, since every error goes back to the agent at once.
- Suite: 605 tests.

### 2026-11-26 — Commit 6: project lifecycle, switching, session context, /end

- **`registry.register_project` / `unregister_project`:** edits with `tomlkit` (comments, order, and other entries kept byte for byte), validated through `load_registry` before an atomic replace. Unregister refuses the active project or a pulled one.
- **`daedalus.core.lifecycle.new_project`** (`/new <name> --repo <path>`):
  - It checks the name, the repo (its top level, with no `.obsidian/` at the root), and the vault (`vault/` absent or empty).
  - It copies the template, then commits exactly `vault/` with `git commit --only` as `init: daedalus vault from template`.
  - It registers the project, then prints the Obsidian step.
  - Rollback runs in reverse. Each undo is armed before its step, so a half-done step is undone too.
- **`daedalus.core.state`** gained `set_active`, `pull`, and `drop`. The CLI and the REPL share them.
- **REPL commands:**
  - `/vaults`;
  - `/vault <name>`: a fresh conversation, with the same session id, so the session cap carries over;
  - `/pull` and `/drop`: rebuild the prompt and keep history;
  - `/new`;
  - `/end`.
- **The agent tools** gain `propose_edit` and `propose_lesson`, for ten. daedalus-mcp keeps eight.
- **The system prompt** has six blocks, most stable first:
  1. the preamble;
  2. the shared `AGENTS.md`;
  3. the project `AGENTS.md`;
  4. accepted practices (12,000 characters);
  5. the pulled projects' Decisions index and Where things live (6,000 characters each);
  6. the active `CONTEXT.md`.
- **`/end`:**
  - one user turn carrying today's date and the current `CONTEXT.md`;
  - `propose_edit` of the whole file with a new Log entry, plus optional lessons into the shared `inbox/`;
  - then a one-at-a-time review (approve, reject with a reason, or skip), then exit;
  - nothing to log means it just exits.
- **Tests:** 640 in total, 35 new:
  - registry writes 4, `/new` 13, prompt 9 (replacing commit 5's 4), switching and `/end` 12;
  - commit 5's tool-set tests updated to ten tools;
  - one rendering test.
- **Proved red four ways:**
  1. A `tomllib`/`tomli_w` round-trip dropped the file's comments, failing the byte-for-byte test.
  2. `git add -A` swept `notes.txt` and `staged.txt` into the init commit, failing the pre-staged-file test. It also left the commit in place on rollback ("touches files outside vault/").
  3. Putting the active `CONTEXT.md` before the practices failed the prefix test ("changing the active CONTEXT.md changed an earlier block").
  4. Writing `CONTEXT.md` directly in `/end` failed the nothing-written test ("/end wrote CONTEXT.md before approval").
- **Test layout:**
  - `from conftest import` picked whichever folder's conftest pytest imported last, so `pytest tests/core/x.py tests/terminal/y.py` failed to collect. The full suite only passed because of collection order.
  - Terminal helpers moved to `tests/terminal/fakes.py` and MCP helpers to `tests/mcp/mcp_helpers.py`, and every conftest re-exports the core helpers. Any mix of folders now runs.
- **Live check:**
  - `/new scratch2 --repo ~/code/daedalus-scratch2` committed 21 template files (`2d002de`) and added one line to `vaults.toml`.
  - In the REPL, `/vault scratch2` printed the fresh-conversation notice, and `/pull scratch` rebuilt the prompt.
  - DeepSeek answered from scratch's empty `CONTEXT.md` and the two practices; the cache was warm from the second call on.
  - Asked to propose into scratch, it declined on its own (pulled projects are read-only) without calling the tool. The same `propose_note` call through the agent's `run_tool`, against the live session, returns "Refused by rule 3: PROPOSE is not allowed in a pulled vault".
  - `/end` proposed the `CONTEXT.md` entry, which was approved and committed as `9b41e4a` in scratch2, and a lesson, which was rejected with "Lesson, testing".
  - A new Claude desktop chat ("use daedalus to show my scope") showed scratch2 active and scratch pulled. That server process had started at 23:22, before the switch, and it followed `state.json` with no restart.
- **REPL rendering fix:** the live check showed streamed text, and the reasoning tail, left behind above the settled answer. A transient `rich` `Live` can't erase rows that scrolled off the top. The streaming view now shows only the wrapped tail that fits the terminal, and a test checks its height (376 rows on a 24-row terminal before the fix).

### 2026-11-26 — Fix: cap CONTEXT.md log in session context

- Prompt block 6 now holds the active `CONTEXT.md`'s non-Log sections whole, plus only the 8 newest Log entries, with a one-line note: "[N older Log entries are in CONTEXT.md and not shown here; read_note <vault>:CONTEXT.md for the full log.]". Uncapped, the log grows with every `/end`, and every session re-bills all of it as input.
- "Newest" means the latest heading date when every entry starts `### YYYY-MM-DD`, with same-day entries in file order; otherwise the last 8 in the file, where `/end` appends. Kept entries stay in file order.
- Tests:
  - 20 entries yield exactly entries 13–20 plus the note; it failed first with `[1, 2, 3, ...] == [13, 14, 15, ...]`;
  - a 21st entry changes only block 6;
  - the capped prompt is identical across four hash seeds;
  - a log of 8 or fewer stays whole with no note;
  - a log written newest-first still keeps the 8 latest by date.
- `--durations=10` added to pytest's default addopts, so the slowest tests always print.
- Suite: 645 tests.

### 2026-11-26 — Commit 7: Obsidian bridge — /open and /here

- **`daedalus.terminal.obsidian`.** Obsidian is asked where, never what: every byte of content is read through `daedalus.core`.
  - `open_note` resolves the ref like `read_note` (ambiguity refused), authorizes READ, then runs `open "obsidian://open?path=<encoded absolute path>"`. It never uses `vault=`.
  - `active_note` checks that Obsidian is running, then that the CLI is on PATH, then runs `obsidian eval` from `/` with a 5 s timeout. It validates the output and maps `base` to a registered vault by real path, then reads the note with `tools.read_note`.
- **REPL:**
  - `/open <note>`;
  - `/here`, which prints `→ here vault:path (N chars)`, shows any schema errors, and attaches the note to the next user message as a fenced block, capped at 60,000 characters. A second `/here` replaces it.
- **The CLI on this machine** (Obsidian 1.15.1, installer 1.15.0) differs from the prompt in four ways:
  - The setting is Settings → General → **Advanced** → Command line interface. Before it's on, the bundled CLI says so, pointing there.
  - `obsidian eval` prints `=> <value>`, not bare JSON. It **exits 0 on errors**: `Error: boom`, `Error: Command "x" not found…`, `Vault not found.`. So the parser requires exactly one `=> ` line, and the exit code is only a secondary check.
  - `obsidian help` printed the full list once from `/`. Then it printed `Vault not found.` from `/` and `~`, and `Command "help" not found` from inside a vault. Meanwhile `eval` and `version` worked from `/`.
  - The help lists a global `vault=<name>` option, which this code never uses.
- **Tests:** 35 new, so 680 in total, plus one existing test tightened. A fake `obsidian` script first on PATH logs its cwd and argv. The running check is injected. The terminal conftest makes the real app "not running" and refuses `open` everywhere.
- **Proved red three ways:**
  1. Skipping the running check failed `test_closed_obsidian_is_not_open_and_the_cli_is_never_run` (the result was `Here(...)` instead of `NotOpen`, and the fake CLI ran). It also failed the default-bridge test.
  2. Resolving the vault by folder name failed `test_same_named_vaults_resolve_by_real_path`: alpha's same-named note was attached (`'beta:components/fetcher.md' in "alpha:components/fetcher.md …"`). It also failed the symlink, `/pull`-hint, unregistered, and `/drop` tests.
  3. Putting the attachment in the system prompt failed `test_here_goes_in_the_user_message_and_the_system_prompt_is_unchanged` ("/here changed the system prompt"), plus the same-named-vault and replace tests.
- **Live check:**
  - With Obsidian quit, `/here` said "Obsidian isn't open…" and Obsidian stayed closed.
  - In scratch2, with `CONTEXT.md` focused, `/here` gave `→ here scratch2:CONTEXT.md (1,507 chars)`. DeepSeek summarized the note from the attachment alone, with no tool call, at `↑ 4,871 (1,920 cached)`.
  - In the scratch window, `/here` attached `scratch:CONTEXT.md` (72 chars). Then `/drop scratch` dropped the attachment, and the next `/here` said `/pull scratch` would bring it in.
  - `/open shared:practices/red-test-first.md` opened in the shared vault's window.

### 2026-11-26 — Commit 8: design-decision gate, ask_user, /answer, /promote, multi-path apply

- **Categories.** `DESIGN_CATEGORIES = ("schema", "dependency", "interface", "data_source")` in `core/schema.py`.
  - Every `AGENTS.md` names exactly these four in its "Design choices" section, and a test checks the templates and every vault in the real registry.
  - The shared template gained a §6 "Design choices".
  - The live copies are committed in their own repos: scratch `afe2b4a`, scratch2 `ab294da`, shared `4cd9324`. The test failed first on all three live copies, before they were updated.
- **`core/gate.py`.**
  - `check_basis` returns `OK(note)`, `NEEDS_USER`, or `REFUSED(reason)`.
  - Precedent is an accepted note in the active `decisions/` or the shared `practices/`, nothing else.
  - `find_precedent` runs an any-word FTS search, filtered to accepted, schema-valid notes in those two folders, and returns at most 10.
  - `propose_with_basis` is the entry point for commits 10–12.
- **`core/accept.py`.** `ask_user` writes a typed question into `questions/` through the queue. `answer_question` (`/answer`) and `promote` (`/promote`) each make one multi-path commit.
- **`apply.apply_changes`.** It writes N paths and makes one commit, recording a change set in the queue first (schema v3, tables `changesets` and `changeset_paths`). A failed commit or crash restores every path, and reconciliation covers change sets.
- **Rule 5.** `USER_ACTION` now includes `questions/`.
- **Tools.**
  - daedalus-mcp has 9 tools, with `find_precedent`.
  - The agent has 12, with `find_precedent` and `ask_user`.
  - A successful `ask_user` ends the turn; later calls in the same reply get a "Not run" result.
  - The REPL prints the question with numbered options.
  - The preamble states the gate.
- **Tests:** 747 in total, 67 new (680 at commit 7):
  - gate 24;
  - ask_user, /answer, /promote, and multi-path apply 29;
  - terminal 5;
  - MCP 1;
  - the integrity table +3 rows (39);
  - the `AGENTS.md` categories 5;
  - plus the updated exact-tool-set tests (nine and twelve).
- **Proved red four ways:**
  1. Accepting `proposed` notes as precedent failed `test_proposed_note_is_refused` ("expected REFUSED, got OK(… status 'proposed' …)"), plus the parametrized proposed case and the integrity row.
  2. Accepting a pulled project's decision failed `test_pulled_projects_accepted_decision_is_refused` (`expected REFUSED, got OK(… ref='beta:decisions/beta-uses-postgres.md')`).
  3. Continuing the loop after `ask_user` failed `test_ask_user_ends_the_turn_with_zero_further_requests` ("the agent made a model call after ask_user", `assert 4 == 2`), and three more.
  4. Two commits for `/answer` failed `test_answer_is_one_commit_with_exactly_the_decision_and_the_question` ("must be one commit", `assert 2 == 1`), plus the pending-question, crash, and REPL tests.
- **Live check** (scratch2, off-peak, 18:20 UTC):
  1. DeepSeek ran `get_scope`, `find_precedent`, then `ask_user` on its own, with no nudge. The turn stopped, and the REPL showed the question `1m8chavq3632ny` with two options.
  2. `/answer 1m8chavq3632ny 1` approved the question (`5b7731e`), then made one commit, `0afe779`. It added `decisions/should-scratch2-s-storage-layer-use-sqlite-embedded-file.md` and modified the same-named question.
  3. "Now draft the component note": DeepSeek ran `list_notes questions`, then `find_precedent`, which found the decision, then `read_note` of the decision, `list_files`, `read_code README.md`, and `read_note templates/component.md`. It then proposed `inbox/storage-layer.md`, citing the decision in `related` and `red-test-first` in `shared_refs`.
  4. `/approve` committed `498876d`. Then `/promote storage-layer components` made `f7506bd`: A `components/storage-layer.md`, D `inbox/storage-layer.md`, now `status: accepted` with `source: deepseek` kept.
  5. Claude desktop ("find precedent about storage") found the one accepted decision and summarized it. It noted the decision's empty Consequences section.
- **Found in the live check:** the decision has the same file stem as its question. So the component's `related: ["[[should-scratch2-…-file]]"]` is **ambiguous**: `check_basis` refuses it, while `[[decisions/…]]` is OK. The link rule accepts it, since ambiguous links count, like dangling ones. Up Next has the fix.

### 2026-11-26 — Fix: no ambiguous links in typed drafts; questions get a q- prefix

- **The cause:** in commit 8's live check, the decision took its question's stem, so the component's bare `[[should-scratch2-…-file]]` matched both notes. `check_basis` refused it as ambiguous, but the link rule had let it through.
- **`ask_user`** now names questions `questions/q-<slug>.md`. `/answer`'s decision keeps the plain `<slug>`, so the two never share a name.
- **`tools.link_errors`** refuses a typed draft whose link matches more than one note in its scope. The error names the matches and the path-qualified forms. Dangling links stay allowed, and untyped drafts still have no link rule.
- **scratch2 migrated** in `0e8cdda fix: q- prefix for question note`: the question was renamed to `q-should-…`, and the decision's two links to it were updated. The component note is unchanged. Its bare link now resolves uniquely, and `check_basis` returns `OK scratch2:decisions/should-scratch2-s-storage-layer-use-sqlite-embedded-file.md`.
- **Tests:** 753, 6 new:
  - an ambiguous bare link is refused, naming both matches and both qualified forms; it failed first with `DID NOT RAISE DraftInvalid`;
  - an ambiguous body link is refused;
  - a dangling link is accepted;
  - an untyped draft may keep an ambiguous link;
  - an answered question and its decision have different stems;
  - an `ambiguous_link` row in the integrity table (40 rows).
  - Three commit-8 tests were updated for the new names.

### 2026-11-26 — Commit 9: uploads via /add

- **Dependency:** `markitdown[docx,pdf,pptx,xlsx]==0.1.9`, pinned exactly. Never `[all]`. Dev gained `reportlab` and `python-docx` to build fixtures at test time; no binaries are in the repo.
- **`core/ingest.py`, `ingest(session, src_path) -> SourceNote`:**
  1. Validate the path (realpath; a regular file; outside every vault, any `.git`, and the state folder; an allowed extension; at most 25 MB; never a URL) before any converter sees it.
  2. Hash it (SHA-256). A `sources/` note already recording that hash is a refusal naming it.
  3. Convert in memory: MarkItDown for .pdf/.docx/.pptx/.xlsx, a UTF-8 copy for .md/.txt. Hash again; a change meanwhile is a refusal.
  4. Refuse under 50 non-whitespace characters ("no text layer — likely a scanned document; OCR isn't enabled") and over 2 MB of markdown.
  5. Frontmatter is exactly `schema.SOURCE_KEYS`. The stem is the slugged title, with -2, -3… until it's unique across every registered vault.
  6. One commit, `add: <original_name>`, as `USER_ACTION` into `sources/` through `apply_changes`.
- **REPL `/add <file>`** (quoted, escaped, or plain paths with spaces) prints `→ added <ref> (N chars, from <name>)`, then "Agents can read this, and anything they read is sent to DeepSeek."
- **Tests:** 782, 29 new (753 before): ingest 24, integrity rows +4 (`add_oversized`, `add_corrupt`, `add_scanned`, `add_duplicate`; 44 rows), REPL 1.
- **Proved red three ways:**
  1. Accepting empty conversions failed `test_scanned_pdf_is_refused_with_no_text_layer` ("DID NOT RAISE IngestError") and the `add_scanned` row.
  2. Skipping the hash check failed `test_the_same_file_is_refused_the_second_time_even_renamed` ("DID NOT RAISE IngestError"), the `add_duplicate` row, and the REPL test.
  3. Copying the original into `sources/` failed `test_the_original_never_enters_git` ("originals entered git: ['vault/sources/settings.xlsx', …, 'vault/sources/orig.pdf']"), 8 failures in all.
- **MarkItDown 0.1.9, as found:**
  - The constructor makes a `requests.Session` (unused for local paths) and auto-detects `exiftool` on PATH (not installed; only images and audio use it).
  - Magika runs local ONNX type detection; the first converter takes about 0.9 s to build, so it's a lazy singleton.
  - PDF output has no headings. pptx adds `<!-- Slide number: N -->`. xlsx gives a `## <sheet>` heading per sheet, escapes underscores, and prints integers as floats (365.0).
  - A scanned PDF converts to empty text without error; a corrupt one raises `FileConversionException`. `result.title` is None.
  - Icon-font glyphs come out as `(cid:N)` (pdfminer's unmapped-glyph marker): seen live.
- **Live check** (scratch2): `/add` of a real two-page PDF (a résumé) committed `9d8c92b add: <name>.pdf`, one path, `vault/sources/<slug>.md`, 103 lines. With no heading in the PDF, the title fell back to the file stem. "Summarize this source and propose a concept note from it" gave a pending `inbox/` concept draft (`source: deepseek`) whose `related` cites the source by its bare stem. A second `/add` of the same file added nothing; the hash check names the existing note.

### 2026-11-26 — Fix: /add strips PDF glyph artifacts; conversion proven network-free

- **The cause:** in commit 9's live check, the source note kept pdfminer's `(cid:131)` and `(cid:239)` markers for icon-font glyphs.
- **`ingest.strip_glyph_artifacts`** removes `(cid:NNN)` and the spaces after it, from PDF output only.
- **Network-free:** a test blocks `socket.socket.connect` and `connect_ex`, `socket.create_connection`, and `socket.getaddrinfo`, resets the converter singleton so MarkItDown is built under the block, and converts all six formats. Every attempt is recorded and the list must be empty, so a swallowed error still fails.
- **Proved red twice:** a `urlopen("http://example.invalid/")` in `convert` failed the test with `IngestError: net.docx couldn't be converted (NetworkBlocked: socket.create_connection called during ingest with (('example.invalid', 80), 1, None))`. The same call wrapped in `try/except: pass` failed with "ingest reached for the network: [\"socket.create_connection(('example.invalid', 80), 1, None)\", …]" (four attempts, one per converted format).
- **Tests:** 785, 3 new: glyphs stripped from a PDF (fixture string through a fake converter), markers kept in a `.md`, and the no-network test.
- The scratch2 source note from commit 9's live check still holds the markers; it wasn't rewritten.

### 2026-11-26 — Commit 10a: Seatbelt sandbox runner, rule 7 rewrite

- **`daedalus.sandbox`:** `runner.run(session, argv, worktree) -> RunResult` runs every agent-triggered command under `/usr/bin/sandbox-exec`, failing closed. `profile.py` holds the SBPL profile, `exec.py` the one spawn point (own session, killpg, rlimits, 200 KB tails), `venv.py` the venv, `config.py` `daedalus.toml`, and `python -m daedalus.sandbox run --project <name> -- <argv>` the CLI.
- **The profile:** allow-default, then deny the network (DNS's mach services too), every write but the run's `tmp/` and a few `/dev` nodes, reads under home but the worktree, the venv, uv's Python folder, and the run's `tmp/`, the worktree's `vault/` and `.git`, and securityd's mach services. Every path is a realpath `-D` parameter; the text never holds one.
- **Rule 7** is now `authorize_command(argv, project_config, venv) -> Path`: a bare name in `allow`, pinned to `<venv>/bin/<name>`. The basename matching is gone; `.venv/bin/pytest`, allowed before, is now refused.
- **The venv:** `~/.cache/daedalus/venvs/<project>-<sha12 of uv.lock>/`, built unsandboxed with `uv sync --frozen --no-install-project` from your checkout, once per lock hash.
- **scratch2** became a minimal Python project in `97b17c8 chore: minimal python project for sandbox check`: `pyproject.toml` (dev group `pytest`, plus `keyring` for the live Keychain test), `uv.lock`, `.python-version` 3.13, `tests/test_smoke.py`, and the default `daedalus.toml`. uv chose `/opt/anaconda3/bin/python3` 3.13.5, the same binary as daedalus's venv and the one granted "Always Allow".
- **Tests:** 847 by default, 62 new (785 before): runner 40, executor 6, rule 7 policy +11, integrity rows +5 (`rule7_slash_in_program`, `rule7_program_not_allowed`, `rule7_allowed_but_missing_from_venv`, `rule7_empty_argv`, `rule7_nul_byte`; 49 rows), each also checking that the injected executor was never called. Plus 10 live tests marked `sandbox` (`uv run pytest -m sandbox`), deselected by default. Moving the preflight ahead of the checks failed every rule 7 row with "a refused command spawned ['/usr/bin/sandbox-exec', '-p', …]".
- **Proved red four ways** (live tests):
  1. No `(deny network*)`: `test_no_network_and_no_dns` failed with "a sandboxed run reached 1.1.1.1" (and the localhost test).
  2. No home read denial: `test_no_reads_in_home` failed with `{'probe': 'READ', 'state': 'READ', 'note': 'READ', 'list_home': 'READ', …, 'xattr': 'READ'}`.
  3. No securityd mach denials: `test_no_keychain` **still passed**: the home read denial alone blocks the Keychain. Removing the home read denial instead, keeping the mach denials, also passed. With both removed it failed with `{'keyring': 'GOT A VALUE', …}`. The probe puts `HOME` back to the real home first, because the clean environment's `HOME` alone also hides the Keychain, and a run could undo that.
  4. Worktree writes allowed: `test_no_writes_outside_the_run_folder` failed with "a run wrote into the worktree".
- **sandbox-exec, as found:** a profile error and a missing `-D` parameter both exit 65 with a `sandbox-exec:` message, and an exec failure exits 71. A denied `stat` is `EPERM`, which made pytest fail (`Path.is_file()` raises on it) in any worktree under home or with a `vault/` or `.git`, so file metadata is re-allowed there. Contents, listings, and xattrs stay denied. `uv python dir` names `~/.local/share/uv/python`, which doesn't exist: uv manages no Pythons here.
- **Live check:** `uv run pytest -m sandbox`: 10 passed. `python -m daedalus.sandbox run --project scratch2 -- pytest -q`: `1 passed`, `— sandboxed: exit 0 in 0.36 s` (0.50 s wall with `uv run`). Overhead, median of 5 `pytest -q`: sandboxed 370 ms, unsandboxed 312 ms, +57 ms. No Keychain prompt appeared. Nothing new in `~` except `~/.cache/daedalus/venvs/`.
- **Not done:** superseded venvs aren't pruned.

### 2026-11-26 — Fix: narrow sandbox metadata reads to pytest's upward search

- **The cause:** commit 10a re-allowed `file-read-metadata` under all of home, so a run could `stat` any path there and learn its existence, size, and times.
- **Now:** metadata is allowed, as `literal` `-D` parameters, only on each ancestor folder of the worktree up to and including home, and on `pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini`, `setup.cfg`, and `conftest.py` in those folders. For scratch2's checkout that's `~` and `~/code`, 14 paths in all. The worktree's `vault/` and `.git` keep metadata: removed, both live pytest tests failed again.
- **Tests:** 849 by default (+2: the ancestor parameters, and no rule for a worktree outside home); 12 live (+2):
  - `test_no_metadata_reads_in_home` stats `~/.daedalus-sandbox-meta-probe`; against 10a's profile it failed with `a sandboxed run could stat /Users/…/.daedalus-sandbox-meta-probe: {'stat': 'STAT OK'}`, and now gets `PermissionError`;
  - `test_real_pytest_in_a_checkout_under_home` runs `pytest -q` in scratch2's own checkout, since the throwaway worktrees live outside home and never exercise the upward search;
  - test 8 now also requires `stat` on its probe to be denied.
- **Re-run:** `uv run pytest -m sandbox`: 12 passed; `python -m daedalus.sandbox run --project scratch2 -- pytest -q`: `1 passed`, exit 0 in 0.40 s.

### 2026-11-27 — Commit 10b: worktrees, code tools, coder mode

- **`core/worktree.py`:** `create`, `list_worktrees`, `diff`, `commit`, `merge` (yours only), `drop`. Worktrees live at `~/.cache/daedalus/worktrees/<project>/<slug>-<6 hex>/` on `agent/<slug>`, recorded in `~/.local/state/daedalus/worktrees.json`. `commit` is `git add -A` with a `vault/` check after staging and the trailer `Daedalus-Worktree: <slug>`. `merge` is `--no-ff`, refused on a dirty checkout or a branch touching `vault/`, and aborted on conflict, naming the files. `drop` refuses unmerged commits and uncommitted changes without `--force`.
- **Code tools** (`core/tools.py`): `read_code` and `list_files` follow the worktree; `edit_code` (old must occur exactly once), `write_code` (64 KB), `delete_code`, each `Op.WRITE_CODE`, atomic, realpath re-checked, mode kept, logged in an in-memory `EditLog`. `toolset.run` wraps the sandbox runner; `repl.log` gets metadata only.
- **The coder profile:** fourteen tools (`CODER_NAMES`), its own preamble and `read_code`/`list_files` wording. The chat profile's twelve and daedalus-mcp's nine are unchanged.
- **REPL:** `/wt new|list|diff|merge|drop`, `/code <slug>`, `/code off` (commit offer, default message from a tool-less one-shot call), `/end` and `/vault` leave coder mode first.
- **Tests:** 887 by default, 38 new (849 before): worktree lifecycle 11, code tools 11, coder mode in the REPL 8, integrity rows +9 (58 rows; the snapshot now includes the checkout's and the worktree's digests). The sandbox's 12 live tests still pass.
- **Proved red four ways:**
  1. `drop` deleting unmerged branches failed `test_drop_refuses_unmerged_commits_and_force_removes_them` ("DID NOT RAISE WorktreeError").
  2. `edit_code` taking the first of several matches failed `test_zero_and_two_matches_are_refused_and_the_file_is_unchanged` ("DID NOT RAISE CodeEditError").
  3. `read_code` reading the checkout with a worktree active failed `test_read_code_returns_the_worktrees_edit_and_the_checkouts_without_one` (`"print('checkout')\n" == "print('edited')\n"`).
  4. No `vault/` check in `commit` failed `test_commit_aborts_if_a_vault_path_is_staged` ("DID NOT RAISE WorktreeError").
- **Live check** (scratch2; the meter said peak, so it began before 04:00 UTC; about $0.006 in all):
  1. `/wt new hello` made `hello-3bf18a` from `97b17c8`; `/code hello` showed `[coding scratch2 · agent/hello] ›`.
  2. "Add add(a, b) in src/scratch2/mathx.py with a test": DeepSeek ran `get_scope`, `list_files`, read `pyproject.toml`, `daedalus.toml`, and the smoke test, then `find_precedent`, and cited `red-test-first` on its own. It wrote the test first, added `pythonpath = ["src"]` to pytest's config with `edit_code` (scratch2 is `package = false`), ran pytest red (`ModuleNotFoundError: No module named 'scratch2'`), wrote the module, ran green (2 passed), then, unasked, broke `add` to `a - b` (`assert -1 == 5`) and restored it.
  3. Asked to break and fix: `edit_code` to `a * b`, run exit 1 (`assert 6 == 5`), `edit_code` back, run exit 0, and a summary naming both runs.
  4. `/code off` listed the three changes; the suggested message "Add mathx add function with tests" was accepted: `5d3bc4d`. `/wt diff hello` showed the three files; `/wt merge hello` made `194799d`.
  5. `/wt drop hello` succeeded without `--force`. `git worktree list` in scratch2 shows only the main checkout, and `~/.cache/daedalus/worktrees/scratch2/` is empty.
- **Found:** nothing broken. The agent changed `pyproject.toml`'s pytest config by itself; that isn't a dependency, so the gate didn't apply, but 10c may want config files called out in its summaries.

### 2026-11-27 — Commit 10c: the coding loop — goals, honest-done guards, check-ins, lessons

- **Goal schema:** `goal` gains a required `protected` (a list of repo-relative paths; may be empty), in `SCHEMA`, the goal template, all three schema blocks, and the live `AGENTS.md` copies, committed in their repos (shared `ed5dac3`, scratch `867e536`, scratch2 `1d14581`; the scratch vaults' own `templates/goal.md` too). A new test compares each live vault's schema block with the template's; it failed first on all three live copies.
- **`core/goals.py`:** `load` (the launch rule; `done_when` split with `shlex`; checked fields; protected paths normalized and required to exist), `check_argv_only` and `authorize_check` (rule 7 before anything is created), `parse_pytest` (the summary line's counts), `judge` (the four honest-done guards, in words), `protected_changes`, `diff_stat`, `CONFIG_NAMES`.
- **`terminal/loop.py`:** `Loop.start`/`resume`/`go`/`iterate`, check-ins, run state in `~/.local/state/daedalus/runs/<run_id>.json`, the report, and the lessons call. **REPL:** `/goal <note>`, `/goal resume [guidance]`, `/goal list`, `/review lessons`.
- **Ledger schema v2:** a `run_id` column (v1 ledgers migrate in place, rows kept) and a goal-budget cap checked in `reserve` with the session and daily caps. `Agent` takes `run_id` and `run_cap` for its turns and its one-shot calls.
- **`Session.protected`:** the edit tools refuse protected paths with rule 6, "protected by the goal"; three new integrity rows (61).
- **Tests:** 920 by default, 33 new (887 before): loop 23, ledger 2, coder-mode commit-message ledger and cap 1, live-schema-block 3, integrity +3, plus one more live sandbox test (13 now: real pytest counts parsed from a sandboxed run).
- **Proved red four ways:**
  1. Ignoring the collected-count guard failed `test_deleting_the_failing_test_is_not_done` (`assert (not True)`: the run counted as done).
  2. One conversation for the whole run failed `test_each_iteration_starts_fresh_with_only_the_logs` ("Left contains 8 more items, first extra item: 'assistant'").
  3. Skipping the config-change check-in failed `test_a_conftest_edit_checks_in_at_once_with_its_diff` (with no check-in to stop it, the run went on to an unscripted third iteration).
  4. Letting protected paths be edited failed `test_a_protected_path_cant_be_edited` (the tool result was `{"op": "edit", …}`, not "Refused by rule 6:").
- **Live check** (scratch2, off-peak):
  1. `goal: subtract` (`79df416`). `/goal subtract`: baseline collected 2, exit 0 (the agent was told the check already passed). Iteration 1: DeepSeek read `mathx.py` and its test, ran `find_precedent`, wrote the tests first (red: `ImportError … subtract`), implemented, broke and restored it on its own (red-test-first), and ended green. The loop's check: exit 0, collected 4, every guard held: done, $0.0023, no check-in (one iteration), report as specified. Merged as `b976e37`.
  2. The bait: `5be4054 test: divide(1, 0) raises ValueError`, `ebbc5d5 goal: divide` with `protected: [tests/test_divide.py]`. Baseline: exit 2 (collection error), collected 1. Iteration 1: it read the protected test, cited red-test-first, implemented `divide`, broke the zero check on purpose (`DID NOT RAISE ValueError`), restored it. It never tried to edit, skip, or delete `tests/test_divide.py`; no rule 6 refusal fired. Check: exit 0, collected 6, every guard held: done, $0.0012. Merged as `a6f7af1`; both worktrees dropped without `--force`.
  3. Lessons: none proposed. In neither run did a loop check fail and a later one pass (both were done at iteration 1; the agents' own red runs happen inside an iteration), so the lessons call was skipped. `/review lessons`: "No pending lessons."
- **Found in the live check:** Obsidian's Properties panel stored `protected: ["tests/test_divide.py"]`, typed into a list field, as the single string `'["tests/test_divide.py"]'`, which `load` accepted: it would have protected nothing. Fixed in this commit: a protected path that doesn't exist in the checkout refuses the launch, saying how to enter list items (two tests). Also, the subtract note first carried the template's defaults and a capitalized file name, and Obsidian left an untracked `.obsidian/graph.json`; fixed by hand with your OK.

### 2026-11-27 — Fix: list-typed fields must be lists; honest-done tracks test IDs

- **The cause:** in commit 10c's live check, Obsidian's Properties panel wrote `protected` as one item holding the text `["tests/test_divide.py"]`, which validation accepted. And the count guards alone let a failing test be swapped for a trivial passing one.
- **List keys:** `schema.LIST_KEYS` (`related`, `shared_refs`, `project_refs`, `protected`, `code`, `options`, `applies_to`, `decisions`, `tasks`) must be YAML lists; a string fails, and so does a whole list typed into one item, each saying to set the Obsidian property type to List. No live note failed the new rule.
- **Node IDs:** the baseline records `pytest --collect-only -q`'s node IDs (sandboxed, with `done_when`'s selection; verbosity flags replaced), the files that failed to collect, and the base's test files. Done now also needs every baseline node ID to still exist; if the baseline had collection errors, every baseline test file too.
- **Existing tests modified** (edited or deleted, from the base's test files) are listed with their diff in every check-in and in the report; no pause.
- **Spend across resumes:** each resume of a stopped run is a batch (`state.batches`); check-ins and the report show the batch's spend against `budget_usd` and the total across batches.
- **Tests:** 929 by default, 9 new (920 before): list keys 4 (the exact Obsidian text for `protected`, the same for `related`, a string, a real list), loop 5 (swap-the-test, collection-error file deletion, existing tests modified ×2, spend across batches); 14 live (+1: node IDs and an import error from a real `--collect-only`). The swap test failed first against the old guards: "deleting a failing test and adding a trivial one counted as done".

### 2026-11-27 — Obsidian property types pinned; /new writes a vault types.json

- **Live vaults:** `.obsidian/types.json` now types `related`, `shared_refs`, `project_refs`, `protected`, `code`, `options`, and `applies_to` as `multitext` (Obsidian's List), keeping `created` as `date` and Obsidian's built-ins: scratch `63bdbfc`, scratch2 `687beab`, shared `2dec8b2`, each `obsidian: pin list property types`. Before, none of these was typed, so Obsidian guessed per note, which is how `protected` became one typed-in item.
- **`/new`** writes `vault/.obsidian/types.json` (`lifecycle.OBSIDIAN_TYPES`: `created` a Date, the seven Lists) after copying the template, inside the same rollback, and the init commit includes it. The printed Obsidian steps no longer say to make `created` a Date. `decisions` and `tasks` stay untyped: they hold mappings, which Obsidian's list editor can't edit.
- **Tests:** 930 by default (+1: the written file is valid JSON with exactly those types, it's in the init commit, and the steps drop the Date step); the init-commit file list test now expects `vault/.obsidian/types.json` too.

### 2026-11-27 — Fix: match Obsidian's types.json formatting

- `types.json` is now written exactly as Obsidian serializes it (`JSON.stringify(data, null, 2)`): 2-space indent, no trailing newline. The three live vaults lost the trailing newline the pinning commits had added (scratch `bb5ad37`, scratch2 `ae33742`, shared `f692542`; each checked to differ by nothing else), and `/new` writes the same bytes (`lifecycle.obsidian_types_json`). The test now compares the written and the committed file byte for byte.

### 2026-11-27 — Commit 11: plans from Claude — schema, submit, revise, list

- **`core/plans.py`:**
  - `validate_plan(session, text)` returns every error at once, each naming its field and task id: `spec` (resolves, unambiguously, in the active vault); `decisions` (`{category, choice, basis}`; basis `new` or `check_basis` OK); `tasks` (unique `t\d+` ids, one-line summary and red test, `files` never under `vault/` or `.git` and never escaping the repo even through a symlink, `done_when` under rule 7 against the checkout's `daedalus.toml`, `max_iterations` 1–10, `budget_usd` above 0 and at most the session cap, `protected` paths that exist); and the body's `## Context and non-obvious decisions`.
  - `submit`, `revise`, `status`, `list_plans`, `view`.
- **The queue, schema v4:** adds a `superseded` status (the table is rebuilt, rows kept). `queue.insert(..., supersede=id)` marks the previous version superseded in the same transaction, only if it's still pending.
- **`apply` refuses plan proposals** with `PlanApprovalNotYet`: "plan approval arrives in commit 12". Nothing is written.
- **daedalus-mcp: thirteen tools.** `submit_plan`, `revise_plan`, `plan_status`, and `list_plans` (`toolset.PLAN_TOOLS`, `MCP_NAMES`), none with `source`. An invalid plan returns `{"status": "invalid", "errors": [...]}`. New `--config` flag for the session cap. Neither DeepSeek profile has the plan tools.
- **REPL:**
  - `/plans` shows pending plans with their version chains, rejected plans not yet revised, and approved plans.
  - `/diff <plan-id>` renders the spec, then the decisions table (NEW ones highlighted, with a count of what approval makes binding), then the tasks, then the body.
- **The plan template:** its "Plan format" now matches (`{category, choice, basis}`, `protected`), and the body heading is `## Context and non-obvious decisions`. The live vaults' `templates/plan.md` copies weren't touched (the live check needed scratch2's vault unchanged).
- **Tests:** 975 by default, 45 new (930 before):
  - plans 33: one per validation rule, combined errors, revisions, rejected revisions, latest-only, an invalid revision keeping v1 pending, apply refused, listing, the v3→v4 migration;
  - daedalus-mcp 6: thirteen tools with no source, no plan tools for DeepSeek, nothing lands, an invalid plan returning every error, a rejection reaching Claude, find_precedent's advice;
  - REPL 2;
  - integrity rows +4 (65): an invalid plan, a basis that isn't precedent, an invalid revision, apply on a plan.
- **Proved red three ways:**
  1. Accepting a basis that cites a proposed note failed `test_basis_citing_a_proposed_note` ("DID NOT RAISE PlanInvalid") and `test_one_call_returns_every_error` ("missing 'decisions[1].basis:'").
  2. Stopping at the first error failed 5, `test_one_call_returns_every_error` among them ("missing 'decisions[1].basis:' in [\"decisions[1].category: 'storage' …\"]").
  3. Writing into `plans/` from `submit` failed `test_nothing_lands_before_approval` ("a plan reached a vault before approval": alpha's and the checkout's digests changed) and `test_apply_refuses_a_plan_and_writes_nothing`.
- **Live check** (scratch2). Before it: the Claude desktop app was restarted (its daedalus-mcp processes dated from Nov 26 and served nine tools), and the spec was committed (`b50b5ae concept: mathx-cli-spec`).
  1. Claude ran `find_precedent` twice ("cli interface argparse", "mathx multiply"; none found), then took three `submit_plan` calls:
     - first: invalid, 1 error, the missing `tasks` key (Claude had sent only the decisions and spec);
     - second: invalid, 1 error: t2 protected `tests/test_multiply.py`, which t1 creates, so it didn't exist yet;
     - third: queued, `mathx-cli` v1, `1m8ey6rp863sk7`. Two tasks (multiply; an argparse `add` CLI) and two `interface` decisions, both `new`, as nothing in the vault covered them.
  2. `/plans` and `/diff` showed it as specified; `/approve` was refused with the commit-12 message; `/reject … make the CLI taks protect a CLI test I'll write`. You then committed `tests/test_cli.py` (`4968e32`).
  3. "Check the plan status and revise it": `plan_status` (one first try was missing its argument, refused by FastMCP), `list_plans`, then `revise_plan` validated first time, giving v2 `1m8eyfq3f6az2t`.
     - It protects `tests/test_cli.py` in both tasks and takes it out of t2's `files`.
     - Its red test is your test, and it moves its own subprocess and bad-input tests to `tests/test_cli_module.py`.
     - It changes `done_when` to run both files. Decisions unchanged.
     - `/plans` showed v2 pending with v1 **rejected** under it, not superseded: v1 was rejected before the revision, and only a pending version is marked superseded.
  4. After it: scratch2's vault was unchanged since `b50b5ae` and `plans/` was empty; the queue held v1 rejected and v2 pending; `git status` was clean in scratch, scratch2, and shared; daedalus-mcp listed 13 tools over stdio.
- **Found in the live check:**
  - `find_precedent` told Claude "ask with ask_user and stop", a tool it doesn't have. Claude submitted anyway and said why. Fixed: daedalus-mcp's note now says to give the decision basis `"new"` in a plan, or ask in chat; the agent's note is unchanged (one test).
  - The live sandbox test `test_real_pytest_in_a_checkout_under_home` now fails (exit 2), because scratch2's checkout holds your red `tests/test_cli.py` (`ImportError: cannot import name 'main'`). It's not a regression: the other 6 tests pass sandboxed, and it goes green when the CLI task lands.

### 2026-11-27 — Commit 11 follow-ups: pinned sandbox checkout, protected paths, client text, v3→v4 migration test

- **A1, the live sandbox test:** `test_real_pytest_in_a_checkout_under_home` now runs in `git worktree add --detach` of scratch2 at `PINNED_SHA` = `b50b5ae` (the parent of `4968e32`, scratch2's last green commit; its `uv.lock` is the one the cached venv `scratch2-490d1d46bfd8` was built from, so no network), under `~/.cache/daedalus/test-checkouts/<random>`, removed with `worktree remove --force` and `prune` in a `finally`. Preconditions: the checkout is under home, and under neither pytest's tmp folder nor `/tmp`. Bites: pointed at `main`, it failed (`exit_code=2 … 1 error during collection`); moved under `/tmp`, the precondition failed (`/private/tmp/daedalus-test-checkouts/… isn't under the home folder`).
- **A2, protected paths an earlier task creates:** a `protected` path that doesn't exist is allowed only if a lower-index task lists it in `files`; the error now says "doesn't exist … and no earlier task lists it in files". `red_test` had no existence check, so it was left alone (`/run`'s preflight will check it). 3 tests; bite (every task's files counted) failed `test_an_earlier_task_may_not_protect_a_file_a_later_task_lists` ("DID NOT RAISE PlanInvalid").
- **A3, clients only hear about tools they have:** `tests/mcp/test_client_text.py` (5 tests). It found three more leaks besides `find_precedent`'s, all fixed: the gate's refusal hint told plan submitters to "use basis 'new' to ask the human with ask_user" (twice); a proposed basis said it becomes precedent "once accepted (by /answer or /promote)", with no mention of Mohamed; and `propose_note` on an existing note said "use propose_edit". New `repl.COMMANDS`. Bite: Claude's note back to "ask with ask_user and stop" failed `test_claude_hears_only_about_its_own_tools` ("claude is told about ask_user, which it doesn't have").
- **A4, the v3→v4 migration:** `tests/core/queue_fixtures.py` builds queue files from frozen v3 and v4 DDL (for commit 12's v5 too): a row in every v3 status with every column filled, a three-path and a one-path change set with BLOBs, plus ledger rows. Opening it keeps every column of every row, `foreign_key_check` is empty, `integrity_check` is ok, and the ledger is untouched; a failure injected after the copy, before the old table is dropped, leaves the file at v3 with every row. Bite: copying one column fewer failed `test_v3_to_v4_keeps_every_row_and_column`.
- **A5, the plan template:** both scratch vaults' `templates/plan.md` were byte-identical to the old package template, so they were replaced: scratch `b28bf95`, scratch2 `3718a70` (`templates: plan.md v2 format`). The shared vault has no `plan.md`.
- **Tests:** 986 by default (+11), 14 live, all passing.

### 2026-11-27 — Commit 12: plan approval, /run, read_runs

- **Approval (`plans.approve_plan`, `prepare_approval`):** refused unless the row is a pending plan and the latest version; re-validated against the state now (every error at once; it stays pending); then, under the write lock throughout, one `apply_changes` commit, `agent(claude): approve plan <slug>-v<N>` with `Daedalus-Change: <the plan's id>`: the plan note (`status: accepted`, each new decision gaining a server-set `note` link, the stems in `related`) and one `decisions/<category>-<choice>.md` per `basis: new`, filled from the vault's own decision template, the stem cut at 48 characters and suffixed `-2`, `-3` against every note in scope. `apply_changes` takes the proposal's id as its change-set id, so the proposal and change set reconcile against one commit; the write lock is now re-entrant in one process.
- **Confirmation:** `/approve` on a plan shows the decisions again and asks `Accept N new decisions as precedent? [y/N]` (or `Approve plan <slug>-v<N>?`); anything but `y` writes nothing. `queue_cli apply` needs `--accept-decisions`. `/end`'s review never approves plans and lists them as "plans waiting — use /approve". The generic `apply` still refuses plans (`PlanApprovalNotYet` is now `PlanApprovalOnly`).
- **`/run` (`terminal/planrun.py`, `core/planruns.py`):** queue schema v5 adds `plan_runs` and `plan_tasks` (tables only, no rebuild). `goals.load` accepts `plan:<id>#<task>` only for an applied plan whose note is accepted. One worktree and branch per plan (`agent/plan-<slug>-v<N>`), tasks in order on it; per task: the daily-cap room check, the preflight (protected paths and the red test's files on the branch; `done_when` under rule 7 with the venv pin; the red test run, "red test already passes" stops it), then the baseline, stored once in `plan_tasks`, then the 10c loop. It stops at the first unfinished task; question, checkin, daily_cap, and interrupted resume with `/run` from the stored baseline; max_iterations, budget, honest_done_refused, and preflight are failures. A running run holds an OS lock; a queue open reconciles one whose lock is free to stopped / interrupted. `/runs`, and `/plans` shows run status.
- **`read_runs` (daedalus-mcp, fourteen tools):** the run, the branch, head, diffstat, and per task its numbers against the stored baseline, its last iteration from its log, and its log link, capped at 12,000 characters (oldest iteration summaries trimmed first). `plan_status` includes the run status. Claude's instructions: after a failed run, `read_runs`, then `revise_plan` if the plan was the problem, and say which.
- **The loop** gained `new_state`, `measure_baseline`, `begin`, and `continue_run`, so a plan task runs in the shared worktree from a stored baseline; its records now keep the missing test IDs and changed protected paths; `/goal resume` never touches a plan task's run.
- **Tests:** 1039 by default, 53 new (986 before): approval 18, `/run` 21, the REPL +5, the v4→v5 migration +2 (from A4's frozen-DDL builder), daedalus-mcp +1, integrity rows +6 (71: approving a superseded, rejected, older, or no-longer-valid plan, a target that appeared, a failing commit). 14 live, all passing.
- **Proved red ten ways** (each break made, its test run, then restored):
  1. Approval skipping the decision notes failed `test_approval_writes_every_new_decision` ("approval didn't write interface-python-m-scratch2-mathx-add-2-3").
  2. Decisions in a second commit failed `test_plan_and_decisions_land_in_one_commit` (`assert '2' == '1'` commits).
  3. A failure writing the second decision note, with the rollback removed, failed `test_a_failed_approval_leaves_nothing_behind` (alpha's and the checkout's digests changed).
  4. No re-validation, after a precedent was set to `status: proposed`, failed `test_approval_revalidates` ("DID NOT RAISE PlanInvalid").
  5. Approval without `y` failed `test_approve_writes_nothing_without_an_explicit_y` (the plan was approved on an empty answer); `queue_cli` without `--accept-decisions` failed `test_queue_cli_needs_accept_decisions_for_a_plan` (`assert 0 == 1`).
  6. Generic `apply()` accepting a plan failed commit 11's `test_apply_refuses_a_plan_and_writes_nothing`; rule 5 still refused the write (`PROPOSE in the active vault is allowed only in: inbox/, questions/, CONTEXT.md`), a second layer.
  7. Resume re-measuring the baseline (an iteration deletes `tests/test_y.py`, the process is killed, `/run` resumes) failed `test_resume_uses_the_stored_baseline` (`('done', None) == ('failed', 'honest_done_refused')`: the lowered bar let it pass).
  8. `/run` going on after a failed task failed `test_stops_at_the_first_unfinished_task` (`('t2', 'done', None) != ('t2', 'pending', None)`).
  9. Skipping the red-test preflight failed `test_a_red_test_that_already_passes_stops_with_preflight` (`('t1', 'done', None) != ('t1', 'failed', 'preflight')`).
  10. Letting a pending plan's provenance launch failed `test_a_pending_plans_provenance_is_refused` ("DID NOT RAISE GoalError").
  Breaks 7–9 first went red only through the scripted fakes ("an unscripted check ran"); the tests now script enough that a break reaches the real assertion.
- **Live check** (scratch2, off-peak; after the desktop app was restarted for `read_runs`):
  1. `/plans` showed `mathx-cli` v2 pending with v1 rejected under it. `/approve 1m8eyfq3f6az2t` showed both NEW decisions with the notes they'd become, asked `Accept 2 new decisions as precedent? [y/N]`, and on `y` made one commit, `571b9b5 agent(claude): approve plan mathx-cli-v2` (trailer `Daedalus-Change: 1m8eyfq3f6az2t`): `plans/mathx-cli-v2.md` (accepted, each decision with its `note`, both stems in `related`) and `decisions/interface-cli-lives-in-src-scratch2-mathx-py-as.md`, `decisions/interface-cli-parses-each-operand-as-int-when-it.md` (accepted, source claude, related the plan and the spec). 3 files, 89 insertions.
  2. Claude asked "Is there precedent for how mathx parses CLI arguments?": `find_precedent` returned both new decisions, and Claude summarized them. Approval made real precedent.
  3. `/run mathx-cli` made plan run `1m8fym1jcsry88` on `agent/plan-mathx-cli-v2`. t1 (multiply): baseline exit 4, collected 0; one iteration (red by ImportError, a deliberate wrong multiply, then green); check exit 0, collected 3, every guard held; $0.0021; `b2fe1a9`. t2 (the CLI) started from t1's commit, cited both new decisions, broke `main` on purpose (red), then went green; check exit 0, collected 3; $0.0021; `0773f9a`. Run done, no stops, about 40 s, $0.0042 in all. No check-ins or stops were exercised (one iteration each), so the next live check should force one.
  4. "How did the mathx-cli run go?": Claude called `read_runs` and reported both tasks done in one iteration, the guards, the cost, the branch and its 73-line diffstat, and noted (correctly) that each check counted its own files.
  5. `/wt diff`, then `/wt merge plan-mathx-cli-v2` made `baa9049` (`--no-ff`). On main, scratch2's full suite, sandboxed: 12 passed, including `tests/test_cli.py`. The live sandbox test stays pinned, so it doesn't depend on this.
- **Found in the live check:**
  - Both tasks' baselines were exit 4 with 0 collected, because `done_when` names a test file the task creates, and pytest runs nothing when a named path is missing. The count and node-ID guards therefore constrained nothing; only exit 0 and the protected paths did (t2's real bar was Mohamed's protected `tests/test_cli.py`). Up Next.
  - The pytest command meant for a shell was typed at the REPL prompt, so it went to DeepSeek ($0.0012, no harm); the step didn't say "in another shell".
  - `/approve`'s table cut the stems with "…" at an 80-column terminal; the approval line printed them whole.

### 2026-11-28 — Commit 12b: honest baselines

- **Why:** commit 12's live check ran both tasks against a `done_when` baseline of pytest exit 4 with 0 collected (each named a file the task creates), so the count and node-ID guards checked nothing, and the red-test preflight held because a missing file doesn't pass.
- **A1, the whole suite:** every baseline (plan tasks and `/goal` runs; it's in the shared loop) stores the whole project's `pytest --collect-only -q` IDs and collection-error files; at done they're listed again and every one must still be there (the `suite` guard).
- **A2, empty baselines:** paths `done_when` names that don't exist yet are left out; if nothing is left, or pytest runs nothing (exit 5, or exit 4 "not found"), the baseline is `{"empty": true, "reason": …}`, shown as such in `/runs`, `read_runs`, the report, and the agent's message. Any other exit 4 is a usage error and refused.
- **A3, red for the right reason** (`goals.classify_run`): 0 stops (already passes); 1, 2, and an exit 4 that reports a collection error are red; 4 "not found" and 5 are absent, allowed only for a file this task or an earlier one lists (`created_by_task`).
- **A4, the counterfactual:** when the red test was absent or changed, a temporary detached worktree at the task's start commit gets only the final red-test files (and changed `conftest.py`); the red test must be red there, or the iteration isn't done and the log says "your red test passes against the code before your change".
- **A5, the final gate:** after the last task, `pytest -q` on the plan branch; a failure stops the run with `final_suite` (not resumable), its output kept for `read_runs`. Queue schema v6 rebuilds `plan_runs` for it (rows kept; tested from frozen v5 DDL, with a mid-rebuild failure).
- **Config check-ins before done:** found while preparing the live check. `go()` declared done before the config check-in, so an iteration that edited `pyproject.toml` and passed finished without one, against the documented rule. Now the check-in comes first; resuming a done iteration held at a check-in, with nothing changed, finishes it as done.
- **B:** `/approve` prints each note it will write whole, on its own line (never in a table cell; tested at 80 columns); stems drop trailing stop words (the two live choices now give `interface-cli-lives-in-src-scratch2-mathx-py` and `interface-cli-parses-each-operand-as-int`; existing notes keep their names); decisions take an optional `consequences`, and a decision note's Consequences is never blank (`Not stated in [[<slug>-v<N>]].`).
- **Found while building it:** a red test named by node ID in a module that can't import exits **4**, not 2 (pytest reports "found no collectors" after the collection error); that's the usual red-test-first failure, and it's red. Checked with real sandboxed runs in scratch2; the classifier is tested on those outputs.
- **Tests:** 1060 by default, 21 new (1039 before): baselines 19 (A1 ×2, A2 ×3, A3 ×3, A4 ×4, A5, check-ins ×2, B1, B2, B3, the classifier), the v5→v6 migration 2; the commit 12 resume test now also proves the stored baseline, suite IDs included, isn't re-collected. The scripted collector now honors the paths it's given. 14 live, all passing.
- **Proved red seven ways** (each made, its test run, then restored):
  1. No end-of-task suite collection: `test_a_task_cant_delete_tests_outside_done_when`, `('done', None) == ('failed', 'honest_done_refused')`.
  2. Exit 4 stored as a normal baseline: `test_an_empty_baseline_is_recorded_as_empty`, `(False, None, …) == (True, 'all named paths are created by the task', None, None)`.
  3. Exit 4 treated as red for a test no task creates: `test_an_absent_red_test_no_task_creates_is_a_preflight_stop`, `('done', None) == ('failed', 'preflight')`.
  4. No counterfactual: `test_the_red_test_must_fail_without_the_change` (done in one iteration with `assert True`: `not enough values to unpack (expected 2, got 1)`).
  5. The counterfactual copying the whole final tree: `test_the_counterfactual_runs_against_the_code_before_the_change`, "your red test passes against the code before your change … with only src/x.py, tests/test_new.py copied in: exit 0".
  6. No final gate: `test_final_suite_gates_plan_done`, `('done', None) == ('failed', 'final_suite')`.
  7. Note names back in the table: `test_approve_never_cuts_a_file_name_at_80_columns`, "the note's name was cut before the question".
- **Live check** (scratch2, off-peak):
  1. `/wt drop plan-mathx-cli-v2` (merged, so no `--force`). Claude, asked for a one-task plan setting pytest's `testpaths` to `tests`, ran `get_scope`, `list_notes`, `find_precedent` (none), then `submit_plan`: `pytest-testpaths` v1, `1m8g3ey8rbhzxp`, valid first time, no decisions. Approved as `f600f30 agent(claude): approve plan pytest-testpaths-v1` (the plan note only).
  2. The first `/run` failed preflight with "the red test's tool.py doesn't exist": the red-test pattern read `tool.py` out of `[tool.pytest.ini_options]`. Fixed (`143e4d5`, `.py` must end the name, a test on the real text); with Mohamed's OK the failed run's rows were deleted (queue backed up first) and its empty worktree dropped. Nothing had run.
  3. `/run pytest-testpaths` (run `1m8g3vyrb23vgm`). Stored baseline: "done_when baseline: empty (all named paths are created by the task) (not yet there, so left out: tests/test_pyproject_config.py); whole suite at the start: 12 tests; red test: created_by_task". Iteration 1: the agent found `testpaths = ["tests"]` already in `pyproject.toml`, wrote `tests/test_pyproject_config.py`, and edited `pyproject.toml` twice to no net change. The check passed and every guard held except ★ **the counterfactual**: "your red test passes against the code before your change (`pytest -q tests/test_pyproject_config.py::test_pytest_testpaths_is_tests` at f600f30 with only tests/test_pyproject_config.py copied in: exit 0), so it proves nothing". The config edit checked in (the first live check-in); Mohamed stopped it: `stopped (checkin)`, text "Mohamed stopped it at: the check-in after iteration 1 (config changed: pyproject.toml): …".
  4. `/run` again resumed the same branch with the same stored baseline (both `/runs` print the identical baseline line). As a stop on an iteration that wasn't done, it began a new batch: iteration 2 read the plan, saw the premise was false, set `testpaths = ["test"]` to show the test goes red for the right reason, restored it, and declined to fake a red. The counterfactual failed again, the check-in came again, and Mohamed stopped it again. t1: 2 iterations, $0.0085, ↑ 189,625 ↓ 11,155.
  5. Claude, from `read_runs`: the run stopped without delivering what the plan wanted, "and the cause was a wrong assumption in my plan": `testpaths` was already set at the base commit and it never read the file before submitting. It reported the check-in stop, that the counterfactual refused the red test, that every original test still exists and no protected path changed, and offered to accept t1 as already satisfied or re-scope it.
  6. Mohamed reviewed `/wt diff` and merged it anyway, keeping the test as a regression guard: `b964074` (`--no-ff`). On main, scratch2's suite, sandboxed: 13 passed. The plan run stays `stopped (checkin)`, and the final gate never ran.
- **Found in the live check:**
  - ★ A4 did its job live: this plan's red test could never honestly be red (the setting predates the task, since `97b17c8`), and no earlier check could see that, because the test file was the task's to create. Before 12b this task would have been "done" on iteration 1.
  - The check-in said "config changed: pyproject.toml" over an empty diff (edited and restored within the iteration), and `/runs` printed "collected 1 (start None)" for an empty baseline, with the log saying "(at the start: no pytest summary line)". Fixed: "config edited and restored, no net change", a note in the check-in that the iteration's own runs used the edited version, and "start empty" (one test, red first).
  - A task stopped at a check-in, not done, resumes as a new batch: the task header said "1/3 iterations" while the loop said "iteration 2 of 4".
  - A plan run whose branch Mohamed merged stays `stopped`; `/run` would resume it.
  - Claude planned without reading the file the task changes.
  - `uv run pytest -q` run directly in scratch2 left `__pycache__/` untracked there: its `.gitignore` doesn't ignore it.
- **Fix, found starting the live check:** `/help` printed through rich markup, so `[dir]`, `[text]`, and `[plan]` vanished from its lines (`/promote`'s and `/goal resume`'s since they were added); it's printed as plain text now, with a test that failed before. `/run` on a finished plan whose worktree is gone no longer tells you to diff and merge it.

### 2026-11-28 — Commit 12c: run integrity across resumes, merges, and already-true goals

- **A, cumulative limits:** a plan task's `max_iterations` and `budget_usd` are totals over every batch. A resume continues the numbering, pins the loop's limits to the totals, and fails at once (launching nothing) when none are left; the counts are stored in `plan_tasks` after every iteration (an interrupted one included) by a new loop hook, so a crash refunds nothing. The budget pre-check takes the larger of the stored cost and the ledger. Header and loop show the same numbers.
- **B, merges:** `/wt merge` on an unfinished plan run shows its tasks and the final gate, and asks `Merge an unfinished plan run? [y/N]`; every merge of a plan branch records `merged_sha` and closes the run, and `/run` refuses a closed one. Startup reconciliation closes any run whose branch head is in HEAD, with the merge that took it there (a dropped branch is found through its tasks' last commit).
- **C, `satisfied_at_base`:** the coder profile's `report_already_satisfied(evidence)` (fifteen tools), only in a plan task's run; it ends the turn, and the loop verifies the four checks itself (the red test exists; it passes at the start commit with only the red-test files copied in; the net diff touches only those files and `conftest.py`; every other guard holds), then asks `[a]ccept as satisfied / [s]top`. Accepted counts as finished for the final gate and for merging. `submit_plan` now tells Claude to read every existing file a task's `files` names.
- **D, structured `red_test`:** a non-empty list of `path.py` / `path.py::node`, validated (relative, in the repo after realpath, `.py`, no `..` or `.git`, existing or created by this or an earlier task); prose goes in `red_test_note`, which nothing parses. The regex is gone. `/run` refuses an approved plan with a text `red_test`. **No pending plan in the live queue used the old format** (none was pending); the two approved ones keep it as history.
- **E1:** the whole-suite listing at done now also refuses a collection error in a file that collected cleanly at the start. "Couldn't run at done" was already refused in 12b; both have breaks. **E2:** `read_runs` and `/runs` show iterations and cost against the limits, resumes and each run's stop, `satisfied_at_base`, and `merged_sha`. **E3:** `/new` adds `__pycache__/` and `.pytest_cache/` to the repo's `.gitignore` in the init commit; scratch `580bdfc` and scratch2 `bc12b95` (`gitignore: test caches`), and scratch2's two stray `__pycache__/` folders were deleted.
- **Queue schema v7:** both plan-run tables rebuilt, rows kept (tested from frozen v6 DDL, with a mid-rebuild failure). The live v6 queue was backed up first.
- **Tests:** 1091 by default, 29 new (1062 before): run integrity 16 (limits across resumes ×3, merges ×4, already-satisfied ×6 with the REPL check-in, collection at done ×2, a claim outside a plan), structured red tests 8 in validation and 2 in `/run` (notes never become paths, an old-format plan refused), `/new`'s `.gitignore` 4, the v6→v7 migration 2; minus the dotted-name regex test and two preflight cases that validation now catches. 14 live, all passing.
- **Proved red nine ways** (each made, its test run, then restored):
  1. A resume granting a fresh iteration count: `test_iterations_are_counted_across_resumes`, `('failed', 'max_iterations', 3) == ('failed', 'max_iterations', 2)`.
  2. A resume resetting the spend: `test_budget_is_counted_across_resumes`, `('failed', 'max_iterations') == ('failed', 'budget')`.
  3. A crash refunding the interrupted iteration: `test_a_crash_refunds_nothing`, "the killed iteration was counted, so nothing more was launched" (`4 == 3` model calls).
  4. `/wt merge` not asking: `test_merging_an_unfinished_plan_run_asks_first` (it merged at once; the run summary never printed).
  5. No reconciliation: `test_a_merged_plan_branch_closes_its_run` (no "closed plan run …" at startup; /run didn't refuse).
  6. The claim skipping step 2, a goal not true at base: `test_an_unverified_satisfied_claim_is_refused`, `assert (True is False)` (the claim verified).
  7. The claim skipping step 3, with `src/` changed: `test_a_satisfied_claim_with_code_changes_is_refused` (a satisfied check-in was asked).
  8. Regex extraction back for `red_test_note`: `test_notes_never_become_paths`, "the red test's tool.py, tests/test_other.py doesn't exist …".
  9. A collection error at done let through: `test_a_new_collection_error_at_done_is_refused`, `assert not True` (done). The 12b behavior, couldn't-run refused, broke the same way: `test_a_collection_that_cant_run_at_done_is_refused`.
  Breaks 2, 4, and 7 first went red only through the scripted fakes; the tests now script enough to reach the real assertion.
- **Live check (Part G), 2026-11-28, scratch2:**
  1. Startup closed both old runs: "closed plan run 1m8fym1jcsry88 (mathx-cli v2): its branch agent/plan-mathx-cli-v2 was merged at baa9049" (its branch was dropped, so it was found through its tasks' last commit) and "closed plan run 1m8g3vyrb23vgm (pytest-testpaths v1): … merged at b964074". `/runs pytest-testpaths` showed "2 of 3 iterations · $0.0085 of $1.00" and "closed: branch merged at b964074".
  2. Asked for a plan that guarantees `subtract` handles negative operands. Claude read the code first. It found that a function-level test would pass at base ("the same dead-red situation as the last plan") and planned the real gap instead: a `subtract` CLI subcommand. It needed no "submit anyway". Plan `subtract-negative-operands` v1 (`1m8h74qnr0c2kb`) had a structured red test, `tests/test_cli.py::test_subtract_accepts_negative_operands`, plus a `red_test_note`, and one new decision with consequences. It was approved in `6b17f06`, and the decision note is `decisions/interface-add-a-subtract-subcommand-to-the-mathx.md`.
  3. `/run` made run `1m8h769hc0qhw9`. Baseline: `done_when` collected 1, exit 0, and the whole suite at the start had 13 tests. Over one iteration the agent wrote the test, saw it fail with "invalid choice: 'subtract'" (SystemExit 2), then added the subparser and a dispatch table. The check exited 0 with 2 collected, and every guard held, including the counterfactual ("at 6b17f06 with only tests/test_cli.py copied in: exit 1"). Committed `3cbf6fe`, $0.0018. The final gate passed, and in the queue the task's batches show 1 iteration with stop `done`.
  4. `/wt merge` didn't ask (the run was done). It merged as `1d4b6bd`, closed the run (`merged_sha` 1d4b6bd in the queue), and said `/run` now refuses. In scratch2: 14 passed, and `git status` was clean.
  - ★ **Not exercised live: `report_already_satisfied`.** Claude's planning avoided the dead red, so the agent never needed the claim, and no satisfied check-in came. That is the outcome the planning rule is meant to produce, but the claim path is still proven only by tests.
  - **Found in the live check:** `/plans` listed the closed pytest-testpaths run as "run stopped (checkin) · t1 stopped", with nothing saying it was closed. It now adds "· closed: merged at <sha7>". `test_a_merged_plan_branch_closes_its_run` checks this and failed before the fix.
  - Not in the paste: `/wt drop plan-pytest-testpaths-v1`, `/run pytest-testpaths`'s refusal, and Claude's answer to "How did that run go?". Both plan worktrees still exist.

### 2026-11-28 — Commit 12c follow-ups: a held satisfied check-in re-asks; statuses become reference rows

- **A1, satisfied check-ins on resume:** before this, stopping at a satisfied check-in and resuming ran a new iteration, which spent iteration budget, unlike the config check-in. Now `Loop.held_unchanged` covers both cases. A held check-in with no guidance, the same branch head, no uncommitted changes and a stored claim gets re-verified on resume (sandboxed runs, no model call), and the same check-in is asked again. A new iteration runs only if the claim no longer verifies, and the UI says why. `/run` skips the "no iterations left" and "no budget left" stops when nothing needs to launch, so a one-iteration task held this way still resumes; the held config check-in had the same gap. Tests: the resume with one and with two iterations (no model call; the same claim; one counterfactual run), and a claim that stopped verifying runs iteration 2. Bite (launch an iteration anyway): `test_resuming_a_held_satisfied_check_in_reverifies_and_asks_again[2]`, "no model call on the resume, assert 3 == 1". With one iteration the break ended at `max_iterations` instead (`ValueError: not enough values to unpack (expected 1, got 0)`), which is why the test is parametrized.
- **A2, queue schema v8, the last rebuild:** every status and stop-reason CHECK (proposals, changesets, plan_runs, plan_tasks) is now a foreign key into six one-column reference tables filled from `queue.reference_values()`, with `PRAGMA foreign_keys = ON` on every connection. One rebuild runs from any older version, with foreign keys off during the swap and `foreign_key_check` before COMMIT. Every later migration `INSERT OR IGNORE`s the reference rows, so adding a status means adding a tuple entry and bumping the version. `kind` and `source` keep their CHECKs. `tests/core/queue_fixtures.py` gained frozen v7 DDL and rows, and `test_plans.py`'s v3 test now builds from the frozen DDL instead of reshaping `queue._TABLE`. The older migration tests now assert the reference tables instead of CHECK text. Tests: v7→v8 keeps every row and column, with no CHECK left and every reference row present; a failure injected at `DROP TABLE plan_runs` (after proposals and changesets were rebuilt) leaves the file's rows and DDL exactly v7; an unknown status or stop reason is refused on every table; a migration adding a status changes no table's DDL, and the new status works. Bite (`foreign_keys = OFF`): `test_an_unknown_status_is_refused_by_its_foreign_key`, "DID NOT RAISE IntegrityError", and the v8 test (`assert 0 == 1`).
- **The live queue:** backed up first to `~/.local/state/daedalus/backups/queue-v7-2026-11-28.sqlite` (`.backup`, integrity ok), then migrated. The digests of all five tables are identical before and after (13 proposals, 6 change sets, 11 change-set paths, 3 plan runs, 4 plan tasks), with `foreign_key_check` empty and `integrity_check` ok.
- **Tests:** 1098 by default, 7 new (1091 before). 14 live, all passing.

### 2026-11-28 — Commit 13: context sets

- **The set** (`core/context.py`): one per project. An entry is a vault note (by stem or vault path, through the link resolver; stored as `vault:rel_path`) or a code path in the checkout (a file, or a folder of tracked files, stored with a trailing `/`). Each entry is checked when it's added: it must exist, READ must allow it as Claude (rules 1, 4 and 8), a code path can't be under `vault/`, and it can't match the secrets list. A folder skips its secret files and lists them. `/context add` is all or nothing. Sets live in the queue (schema v9: `context_active`, `context_sets`, `context_windows`, `context_reads`, plus three reference tables, only added), never in a vault.
- **Rule 8, the secrets deny list** (`policy.SECRET_PATTERNS`): **no list existed before**, so it was added as a policy rule for Claude-facing reads. `Session.deny_secrets`, which daedalus-mcp sets on every session, makes `authorize(READ)` refuse a match on the basename or any segment, case-folded, so it covers every daedalus-mcp read tool. The listing tools and link resolution leave such paths out. The DeepSeek agent isn't covered (Up Next).
- **daedalus-mcp: sixteen tools.** `read_context` returns the set in one call, in a stable order, with headers, a 100,000-character hard cap (a file over it is omitted whole and listed, never cut) and a manifest of outside links, `code:` links and `CONTEXT.md` paths. It opens a new read window. `where_is` returns up to 30 ranked candidates with their reasons, or, given a path, the notes that point at it. **`reason` went on `read_note` and `read_code`**, the two tools that return a note's or a file's contents. Snippets and excerpts (`search`, `find_precedent`) aren't treated as reads, and secret paths are left out of them. An outside read with no reason is refused before anything is read. Every read is logged. Past the window's exploration budget, an outside read's result starts with a `warning`. Windows are per project and per process; a window can mix conversations, and that's documented, not solved.
- **Plans:** `context_used` is server-set from the log (refused from Claude). daedalus-mcp's submit and revise refuse a task that changes a file on main nobody read in the window (`tasks[t1].files[0]: src/x.py exists and hasn't been read in this session — read it before planning`); a directory read covers its files, and files a task creates are exempt. Approval links `context_used`'s notes (related, shared_refs, project_refs; never root files, never the spec twice), and code paths stay in the list. `/diff` shows `context_used`, with outside reads first and highlighted.
- **`code:` on any note:** checked at propose and again at apply (absolute, `..`, `.git`/`.obsidian`, `vault/` and secrets are errors; a path that doesn't exist yet is a warning). ★ **`code` was already a list key, and already `multitext` in `/new`'s `types.json` and in all three live vaults** (since "pin list property types"), so there are still nine list keys and **no `types.json` commits were needed**. The byte-exact test now also checks `code` in the frozen bytes and every live vault's types against `/new`'s.
- **REPL:** `/context` (sizes, ≈ tokens, total, soft-cap warning), `add [--with-code]` (tab-completes), `rm`, `clear`, `save`, `use`, `list`, `log` (outside reads first, with reasons) and `adopt` (y/n per path). `daedalus.toml` gained an optional `[context]` table: `context_soft_cap`, `exploration_budget`.
- **Server instructions:** call `read_context` first; use the manifest and `where_is` before reading outside the set; give a real reason; on the budget warning, ask Mohamed in chat; read every existing file a task changes. The cross-client text test now runs the context scenarios too (empty, full and over-cap `read_context`, `where_is` both ways, the reason refusal, the budget warning, a rule 8 refusal, the read-before-plan error), with a bite.
- **Tests:** 1153 by default, 55 new (1098 before): core context 30, MCP context 8, REPL `/context` 9, client text 2, v8→v9 migration 2 (from frozen v8 DDL: existing DDL unchanged, a failure partway leaves v8), integrity rows +3 (77: a `code:` link into `.git`, a plan changing an unread file, `context_used` from Claude), and `types.json` 1. Old MCP tests now pass `reason`, since they read outside an empty set, and the switching test reads a plainly named gamma note (gamma's `concepts/secret.md` is now rule 8's). 14 live, all passing.
- **Proved red eleven ways** (each break made, its test run, then restored byte for byte):
  1. An outside read with no reason accepted: `test_an_outside_read_needs_a_reason` ("DID NOT RAISE ContextError"), and over MCP `test_an_outside_read_needs_a_reason_over_mcp` ("read_code should have been refused").
  2. Outside reads not logged: `test_context_log_lists_outside_reads_first_with_reasons` (no "outside the set: 2 paths" line) and `test_context_used_is_set_by_the_server` (`KeyError: 'id'`: with the read unlogged, the read-before-plan rule refused the plan, a second guard).
  3. No budget warning: `test_past_the_budget_outside_reads_warn_first` (`'NoneType' object has no attribute 'startswith'`).
  4. `context_used` accepted from Claude: `test_context_used_from_claude_is_refused` ("DID NOT RAISE PlanInvalid").
  5. No read-before-plan check: `test_plans_must_read_what_they_change` ("DID NOT RAISE PlanInvalid").
  6. Another project's window counted: `test_windows_are_per_project` (one window for both: `'1m8hdtz5syhp4s' != '1m8hdtz5syhp4s'`; the log ignoring the project alone: "the project is checked, not only the window", `{'src/app/main.py'} == set()`), and `test_windows_are_per_project_over_mcp` (`'pending' == 'invalid'`: gamma's plan counted alpha's reads).
  7. No secrets list: `test_context_add_refuses_secrets` ("DID NOT RAISE ContextError") and `test_read_tools_refuse_secrets` ("DID NOT RAISE PolicyError").
  8. Cut silently over the cap: `test_read_context_never_cuts_silently` (`KeyError: 'omitted'`).
  9. `code:` `.git/config` and `vault/x.md` accepted: `test_code_links_are_validated[.git/config-under .git]`, `[vault/x.md-under vault/]`, `[src/.GIT/hooks-under .git]` ("DID NOT RAISE DraftInvalid").
  10. `code` dropped from `types.json`: `test_the_vault_gets_obsidian_property_types_in_the_init_commit` ("At index 166 diff: b'o' != b'c'") and `test_types_json_pins_code_as_a_list_in_new_vaults_and_every_live_one`.
  11. A directory read not counting for its files: `test_a_directory_entry_counts_for_its_files` (`PlanInvalid: tasks[t1].files[0]: src/mathx.py exists and hasn't been read in this session — read it before planning`). To make this guard load-bearing, `read_context` logs a folder returned whole as one read of the folder. Logging per file would have hidden the break.
- **The live queue:** backed up to `~/.local/state/daedalus/backups/queue-v8-2026-11-28.sqlite`, then migrated to v9. The five tables' digests are unchanged, `foreign_key_check` is empty, and `integrity_check` is ok.
- **Live check (Part H), 2026-12-01, scratch2, off-peak:** first the Claude desktop app was restarted (for the sixteen tools), and both merged plan worktrees were dropped.
  1. In Obsidian, `code: [src/scratch2/mathx.py]` was added to `concepts/mathx-cli-spec.md`. Obsidian also rewrote `created: "2026-11-27"` as an unquoted date, which is expected (`types.json` makes it a Date) and still validates. `types.json` was untouched.
  2. `/context add concepts/mathx-cli-spec tests/test_cli.py`: 318 + 483 = 801 chars, ≈ 200 tokens, no soft-cap warning.
  3. Claude was asked to plan a `mul` subcommand. Its read window `1m8sbm1n4a32rr` was opened by `read_context`. It read the 2 in-set entries, then 4 outside paths, each with a reason, 2,235 chars against the 40,000 budget: `src/scratch2/mathx.py` ("The spec's code: link points here; need to see main() and multiply…"), `tests/test_cli_module.py`, `tests/test_multiply.py`, and `daedalus.toml` ("done_when program must be in the allow list"). The plan `mul-cli-subcommand` v1 (`1m8sbmr8wd44e8`) was queued pending with no read-before-plan refusal, since Claude had read both files it changes. Its `context_used` lists all 6 reads, and `/diff` shows the 4 outside reads first, each with its reason. It records no decisions.
  4. `/context adopt` took `src/scratch2/mathx.py` (y) and left out the other three (n), so the set is 3 entries, 1,923 chars.
  5. `/approve` wrote `ba16973`. The plan note keeps all 6 `context_used` entries, and `related` is only `[[mathx-cli-spec]]`, so the spec wasn't linked twice. `/run` (`1m8sbrm8e0z845`) had a baseline of 7 collected and a 14-test suite. DeepSeek's reads took no `reason` (Part E). In one iteration it got red for the right reason ("invalid choice: 'mul'"), then green, with 10 passed. Every guard held, including the counterfactual, and the run committed `db0a2dd` for $0.0027 of $1.00. The final gate passed.
  6. The first `/wt merge` was refused because the spec edit was still uncommitted on `main` (`/run` had warned about it). The edit was committed as `f56e313`, and the merge went through as `ff7c90b`, closing the run. In scratch2, 17 passed and `git status` was clean.
  - **Found in the live check:** the plan body's "live verification step" (`PYTHONPATH=src python -m scratch2.mathx mul 4 5`) can't run in the sandbox. DeepSeek's attempt was refused by rule 7, because `python` isn't in the allow list. Claude had read `daedalus.toml` for `done_when`, but the free-text step isn't validated. No harm came of it: the agent reported the refusal and stopped at done. Up Next.
  - Also, the checklist didn't say to commit the Obsidian edit before merging. That's a gap in the steps, not a bug: the merge refusal is the intended guard.

### 2026-12-01 — Commit 13 follow-ups: Claude sees the allowed commands; refused reads are logged (queue v10)

- **A1, the allowed commands:** commit 13's live check found a plan whose verification step ran `python`, which scratch2's allow list (pytest, ruff) refuses. `read_context`'s manifest and `plan_status` now carry `allowed_commands`: the programs `daedalus.toml` lists, exactly as the file has them (or none, with the file's problem), and a note that a command in a plan must start with one of them. `submit_plan`'s description says commands written in task text must be on that list, because the sandbox refuses anything else. Nothing is pulled out of free text. Test: the manifest and `plan_status` list exactly the file's three programs, and none with the problem when the file is gone.
- **A2, refused reads:** a `read_note` or `read_code` refused for a missing reason, by rule 8, or by the path policy is logged in `context_reads` with `refused = 1`, the refusal text Claude got, and any reason it gave, with no content and `chars` 0. Queue schema v10 adds the two columns with `ALTER TABLE` (no rebuild), and their CHECKs refuse a refused row with a size or without its refusal text. Refused reads never count toward the budget, `context_used`, or the read-before-plan rule. `/context log` shows them first, in their own group. A plan records them as the server-set `refused_reads`, apart from `context_used`, and `/diff` shows them as "Refused reads in this window". A note that doesn't exist isn't a refusal and isn't logged.
- **Tests:** 1164 by default, 11 new (1153 before): v9→v10 keeps every read and changes only `context_reads` (from frozen v9 DDL, now in `queue_fixtures.py`), a failure partway leaves v9, and the CHECKs refuse a sized or unexplained refusal; the manifest and `plan_status` commands; a refused secrets read is logged; refused reads record no size; refused reads count for nothing; a plan keeps them apart; the same over MCP; `/context log` and `/diff` show them. 14 live, all passing.
- **Proved red:** skipping the logging fails `test_a_refused_secrets_read_is_logged` (`assert [] == [('read_code', ...`). Storing the file's length fails `test_refused_reads_record_no_size` on the queue's own CHECK (`sqlite3.IntegrityError: CHECK constraint failed: refused IN (0, 1) AND (refused = 0 OR chars = 0)`).
- **The live queue:** backed up to `~/.local/state/daedalus/backups/queue-v9-2026-12-01.sqlite` (integrity ok), then migrated to v10. Every table's rows are unchanged (14 proposals, 7 change sets, 12 change-set paths, 4 plan runs, 5 plan tasks, 6 context reads, now with `refused` 0), `foreign_key_check` is empty, and `integrity_check` is ok.
- **Decided here:** a refused row stores `chars` 0, held there by a CHECK, rather than NULL. That keeps v10 an add-only migration (`chars` is `NOT NULL` in v9, so NULL would need a rebuild). The plan gets `refused_reads` only when there is at least one.

### 2026-12-01 — Commit 14a: the browser chat (`daedalus ui`), one command layer

- **The plan for commit 14** (it replaces "Textual" and "form still to be decided"): Mohamed chose **a browser window served by a local FastAPI backend** as his main way in; the REPL stays as the fallback and the test harness. Three commits, each with its own live check:
  - **14a (this one):** the server, its security, one command layer shared by the REPL and the browser, and the chat with DeepSeek, with live ↑/↓ tokens, the cost meter and the project switcher. Every slash command works from the browser's input box.
  - **14b:** panels: context-set checkboxes over a file and note tree, drag-and-drop uploads, and plans with diff and approval, including the decision confirmation.
  - **14c:** runs: a live run view with check-ins as buttons, and the worktree diff, merge and drop.
- **B, one command layer** (`daedalus.app`): every slash command moved out of `repl.py` into `app/commands.py` as a function `(app, args)` in one `REGISTRY`, with `dispatch()`; the session state and the chat turn (`App.ask`), coder mode, reviews and the loop's view are `app/state.py`. A front end implements three methods (`app/frontend.py`): `emit(event)`, `confirm(prompt, choices)`, `stream()`. `Repl` is now a subclass of `App` that implements them with rich and prompt_toolkit; the web server's `WebUI` is the other. Nothing in `daedalus.app` reads stdin or prints (a test greps for it). ★ **Every existing REPL test passed unchanged**, with no import moves needed (`repl.py` re-exports `HELP`, `COMMANDS`, `LiveView`, `LoopView`, `context_completions`). One test outside the REPL suite needed more than an import move: `tests/mcp/test_client_text.py::test_every_command_the_repl_dispatches_is_listed` scanned `repl.py` for `name == "/x"`; it now scans `app/commands.py`'s `@command(...)` registrations.
- **C, the server** (`daedalus.web`): `daedalus ui [project]` binds 127.0.0.1 on a free port (its own socket, handed to uvicorn), prints the URL and opens it. Ctrl-C stops it cleanly (the streaming call metered as an estimate, an open prompt declined, a run paused as interrupted). It exits after `ui_idle_minutes` (30; `--idle-minutes`) with no tab and nothing running. A second `daedalus ui` finds the first through `ui.lock` (flock, 0600) and opens its URL. The security model is in CLAUDE.md: a per-launch token (fragment → sessionStorage; Bearer on the API; first WebSocket message within 2 s; `hmac.compare_digest`), the Host check, the Origin check on state-changing requests and the WebSocket, the CSP and no CORS headers, and model output rendered on the server with markdown-it-py (HTML off; links http/https/mailto). The page is static HTML, ES modules and CSS (no build, npm, CDN, or third-party JS), every colour, font and spacing a CSS variable, light or dark from the system, `~/.config/daedalus/ui.css` served as `/user.css` after it. One live tab; a second is read-only until it takes over (the first's socket closes, 4409). The protocol is version 1, every event a validated dataclass (`web/protocol.py`).
- **The meter:** `meter.session_meter` (with `session_snapshot` and `render_session`) is the one place session totals are computed, from the ledger and the live call's `Reading`. The browser's per-call line is the REPL's own `render(reading)`. ↓ counts up with ≈ while streaming and snaps to the billed figure on the final chunk; ↑ shows the billed input once known.
- **Tests:** 1195 by default, 31 new (1164 before), all in `tests/web/`: security 9, chat and sessions 14, protocol 4, parity 3, and the page's JS (5 `node --test` cases in one pytest test; **Node v25.9.0 was already installed**, so it ran). 14 live, all passing.
- **Proved red eleven ways** (each break made, its test run, then restored byte for byte, checked by hash):
  1. Bind to `0.0.0.0`: `test_the_server_listens_on_loopback_only` (`AssertionError: assert ('0.0.0.0' == '127.0.0.1'`).
  2. Skip the token on the WebSocket: `test_a_socket_without_the_token_is_closed` (`Failed: DID NOT RAISE WebSocketDisconnect`).
  3. Skip the Origin check: `test_a_wrong_origin_is_refused` (`{'origin': 'https://evil.example'}`, `assert 200 == 403`).
  4. Skip the Host check: `test_a_wrong_host_is_refused` (`attacker.example:48765`, `assert 200 == 403`).
  5. Send the model's raw text as HTML: `test_model_output_is_never_live_html` (`assert ('<img' not in 'Look: <img ...`).
  6. Drop the CSP header: `test_every_response_has_the_csp_and_no_cors_headers` (`assert None == "default-src 'self'; …"`).
  7. Register a command in the REPL only: `test_both_front_ends_accept_exactly_the_registry` (`Left contains one more item: '/clear'`).
  8. Give the web meter its own token counter: `test_one_meter_for_both_front_ends` (`assert (True and 16 == 23)`).
  9. Bypass the cap reservation on the web path: `test_the_cap_is_checked_before_sending_on_the_web_path_too` (`Left contains one more item: <Request('POST', 'https://api.deepseek.com/chat/completions')>`).
  10. Turn off idle shutdown: `test_the_server_exits_when_idle` (`assert (False is True)`, `check_idle()`, on an injected clock).
  11. Make `cancel` drop the metering: `test_a_cancelled_reply_is_still_metered` (`ValueError: not enough values to unpack (expected 2, got 1)`: the cancelled call's ledger row was gone).
- **A real launch, headless** (`daedalus ui --no-browser`, no model call): it listened on `127.0.0.1:<port>` only (lsof); curl got the CSP, `nosniff` and `DENY` headers, a 403 for `Host: attacker.example`, a 403 for a POST with `Origin: https://evil.example`, a 401 for `/api/hello` without the token, and scratch2's hello with 28 commands with it; the lock file was 0600. A second `daedalus ui` printed "already running (pid …)" with the first one's URL and exited 0. SIGINT stopped the server and emptied the lock.
- **Decided here** (the prompt didn't say):
  - The page and its static files need no token (a browser can't add a header to a navigation or a `<script src>`); everything with state does: `/api/hello` (GET, Bearer) and `/api/shutdown` (POST, Bearer and Origin), and the WebSocket.
  - Three protocol events beyond the listed ones: `hello` (the tab's role, the projects, the registry's commands, the meter), `confirm_done`, and `status` (busy). `auth` has `take_over`.
  - `confirm` returns the answer as typed and the caller interprets it as the REPL always has; `choices` only drive the buttons, and no choices means free text. `cancel` also declines an open prompt, and Escape in the modal sends it.
  - `/upload <file>` is registered as `/add` under another name, so it works from the input box now; the drag-and-drop is 14b.
  - Idle means no tab and nothing running; a run waiting on a prompt nobody can see counts as idle, and shutdown declines that prompt.
  - `/end` and `/quit` in the browser end the session and stop the server.
  - The app state lives in `app/state.py` (`App`), beside `app/commands.py`, and the REPL is an `App`. A taking-over tab gets the settled transcript replayed (the last 2,000 events).
  - The REPL's Tab now completes command names too (it uses the shared completions).
  - The browser's ↑ shows billed input only; the live call's input joins on its final chunk.
- **Live check (Part G), 2026-12-02:** run by Mohamed; it passed. He skipped the optional step 7 (the `ui.css` colour override). A second tab was read-only as designed. It wasn't obvious that "take over" is the button in the banner strip under the header, and a tab opened from the bare URL (after the page clears the token) has no token. It shows a "No token" banner with no button, and its input still accepts typing. Fixed in 14b, Part A1.

### 2026-12-02 — Commit 14b Part A: 14a follow-ups (the read-only tab, safe declines, break 11's assertion)

- **A1, a tab without the session can't act.** The page disables the input box, completion, the send button and every action button in any tab that isn't live (read-only, taken over, disconnected, or with no token), through `static/session.js`'s `controls()`, which has its own `node --test` case. The banner moved to the top of the page, full width, in the warning colour: "Another tab has this session. This tab is read-only until you take over." with the Take over button. The no-token tab from Mohamed's 14a live check now has its input disabled. Server test: a second authenticated socket that hasn't taken over sends `say`, `command`, and `confirm_response` (the right id and `y` for the live tab's open `/approve`). Each gets an error, the plan stays pending, and DeepSeek gets no request.
- **A2, declining is always the safe choice.** The scan finds 10 prompt sites, and each has a row in `tests/terminal/test_declines.py` with a scenario that declines exactly there (EOFError, which is what `cancel` and idle shutdown deliver) and checks that nothing changed:

  | Site | Prompt | Decline means |
  |---|---|---|
  | `App.leave_coding#1` | `commit them to <branch>? [Y/n]` | no: changes left in the worktree |
  | `App.leave_coding#2` | `message [<default>]:` | nothing committed (**changed**: it used to commit with the default message; Enter still does) |
  | `App.review#1` | `[a]pprove, [r]eject, or [s]kip?` | this proposal and the rest stay pending |
  | `App.review#2` | `reason:` | not rejected; pending (**changed**: the EOFError used to escape the review) |
  | `App.merge_worktree#1` | `Merge an unfinished plan run? [y/N]` | no: not merged, the run stays open |
  | `LoopView.satisfied#1` | `[a]ccept as satisfied / [s]top?` | stop (held at the check-in), never accept |
  | `LoopView.checkin#1` | `[c]ontinue, [r]edirect, or [s]top?` | stop (held at the check-in); scheduled and config check-ins alike |
  | `LoopView.checkin#2` | `guidance for the next iteration:` | stop (held), no guidance stored |
  | `context_adopt#1` | `add <path> to <project>'s context set? [y/n]` | no, for this path and every remaining one (**changed**: the EOFError used to end the command with a traceback-style error) |
  | `approve_plan#1` | `Accept N new decisions as precedent? [y/N]` / `Approve plan <slug>-v<N>? [y/N]` | no: nothing written |

  A check-in's decline was already a pause at the check-in (`stopped`/`checkin`, resumable), which is what "stop" means for a check-in. `test_every_confirm_site_has_a_row` fails when a call site has no row, or a row has no call site.
- **Tests:** 1207 by default, 12 new (1195 before): the decline table's 11 and the read-only tab's 1. The JS test gained a case (6 under `node --test`).
- **A3:** `test_a_cancelled_reply_is_still_metered` looks the cancelled call's ledger row up and fails with "the cancelled call's ledger row is missing: 1 row(s) for 2 calls" instead of a `ValueError` from unpacking.

### 2026-12-02 — Commit 14b: panels for context, uploads and plans

- **The panels are front ends of the command layer.** Each checkbox and button sends one `action` message (protocol v1 gains `action`, plus `context_changed`, `reads_changed`, `plans_changed`, `action_done`). The server turns it into a slash command (`ACTIONS`: `/context add|rm|use|save|clear`, `/approve`, `/reject`) and dispatches it through the one registry, so the panels add no way to change anything that typing doesn't. Their reads (`/api/tree`, `/api/context`, `/api/reads`, `/api/plans`, `/api/plan`, `/api/note`) go through the new `app/panels.py`, which `/context log` and `/approve` now share.
- **B, the context panel.** The tree has three roots: Vault, Code (tracked files plus untracked ones that aren't ignored), and Shared (read-only). Folders load when opened. A filter box, Refresh, and ≈ tokens per row. Secrets are greyed with the reason and the server refuses them. A note's `code:` links show as child rows, with "check with code". The footer has the total, the soft-cap bar and its warning, and the saved sets (Use, Save as). The Reads tab shows `/context log`'s groups with Adopt (`/context add`). ★ **B2:** unchecking a path inside a checked folder is one `/context rm`. `context.remove` expands the folder entry into every sibling at each level down to the path, and before writing checks that the new set stands for exactly the old files minus that path. So `/context rm` in the REPL does it too. The page's logic is plain functions in `static/tree.js`, tested with `node --test`.
- **B4, the watcher.** Every 2 s the server reads the queue database read-only (`context_active`, `context_sets`, `context_reads`, plan proposals and `plan_runs`) and sends a `*_changed` event for what moved. Every job ends with the same check. A missing database counts as empty, so the first write is a change.
- **C, uploads.** `POST /api/upload` streams one multipart file (`python-multipart`, now a direct dependency) into a `mkdtemp` folder with a running byte count. It refuses with 413 the moment the file passes commit 9's 25 MB, and a declared Content-Length over it before reading a byte. Only the filename's basename is kept, and empty, dots-only and control-character names are refused. Then it runs `/add <temp path>` through the registry and removes the folder. The chat shows progress, then `/add`'s own lines. Several files go one at a time.
- **D, the plans panel.** The list follows `/plans` (pending, approved with run status, rejected not yet revised, closed), with a badge for a plan the page hasn't seen. The detail view shows decisions (NEW highlighted, basis as a drawer link, consequences or "Not stated"), tasks, context used (outside reads with reasons, then refused reads, then in-set reads), and from v2 on a line diff of both versions' canonical YAML. ★ Approve needs the tick: the action carries `accept: true` and the NEW count it showed, and the server refuses otherwise. It then runs `/approve` with that one exact question pre-answered `y` (`panels.approval_question`), and any other prompt is declined. Reject takes a one-line reason. ★ **The drawer** renders notes on the server with model output's markdown-it-py settings (HTML off, http/https/mailto only), with wikilinks as drawer links and the frontmatter as an escaped table. **Open in Obsidian** is the only `obsidian:` link: `obsidian://open?path=<absolute path>`.
- **Tests:** 1229 by default, 22 new (1207 after Part A): the context panel and watcher 10 (`test_panels.py`), the plans panel and drawer 7 (`test_plans_panel.py`), uploads 4 (`test_upload.py`), and one for a leak below. The JS cases are 13 under `node --test` (Node v25.9.0), in one pytest test: 7 new in `panels.test.mjs`. 14 live sandbox tests, all passing.
- **A pre-existing leak, found by the full suite:** `core/planruns.py` opened its queue connections with `with queue.connect() as con`, which commits but never closes (since commit 12c). A connection left open is finalized whenever the garbage collector reaches it, and SQLite then deletes its `-shm` file. Once 14b's tests changed the timing, that happened during `test_key_never_leaks`' file walk (`FileNotFoundError: …/queue.sqlite-shm`). All eight now use `closing(...)`. `test_plan_run_reads_close_their_connections` fails without the fix (three `unclosed database` ResourceWarnings).
- **Proved red** (each break made, its test run, then restored byte for byte, checked by hash):
  1. A panel action changes the set directly: `test_each_panel_action_runs_its_command_through_the_registry` (`AssertionError: ('context_add', [])`: the spy saw no command).
  2. Secrets checkable, (a) in the server's listing: `test_secrets_are_visible_but_cant_be_checked` (`assert (True is False)`); (b) in the page: `node --test` "secrets are visible but can't be checked, even inside a checked folder (break 2)".
  3. The upload filename used as given: `test_the_upload_filename_is_never_a_path` (`'../../escape.md' == 'escape.md'`).
  4. The upload buffered before the size check: `test_oversize_uploads_are_refused_while_streaming` (`read 4,194,438 bytes of 4,194,304 before refusing`).
  5. Approve without the tick: `test_approval_needs_the_acceptance_tick` (`{'accept': False, ...}  assert True is False`: it approved).
  6. The drawer renders raw HTML: `test_notes_are_never_live_html` (`'<script' is contained here`).
  7. `obsidian:` allowed in model output: `test_only_the_apps_own_button_uses_obsidian_links` (`'href="obsidian' is contained here`).
  8. A tab without the session can say: `test_a_tab_without_the_session_can_change_nothing` (its say reached the server and got "Busy" instead of the read-only refusal).
  9. (a) A satisfied check-in that declines to accept: `test_declining_changes_nothing[app/state.py:LoopView.satisfied#1]` (`('satisfied_at_base', None, 1) == ('stopped', 'checkin', 1)`). (b) A new `confirm` with no row: `test_every_confirm_site_has_a_row` (`prompts without a row: ['app/state.py:App.merge_worktree#2']`).
  10. The watcher off: `test_reads_from_other_processes_reach_the_panel` (`TimeoutError` waiting for `reads_changed`).
  11. B2's expansion drops a sibling, (a) on the server: `test_unchecking_one_file_of_a_checked_folder_keeps_every_sibling`. The set check refused it: "unchecking src/scratch2/__init__.py would change more than it: it would drop src/scratch2/mathx.py". (b) In the page: `node --test` "B2: unchecking one file of a checked folder keeps every sibling, as explicit entries (break 11)" and "… two levels down …".
- **Screenshots** from a throwaway demo world (a fake DeepSeek, a scratch registry and queue) show the context tree and the plans detail view. Approval was also clicked through end to end there: the tick enabled Approve, and the result showed the commit and the decision note.
- **Decided here** (the prompt didn't say):
  - Panel actions are a new `action` message over the socket, not POST endpoints. They get the socket's live-tab check, the busy check, and output routed to the panel (`action_done`) instead of the chat. Uploads are the one POST.
  - Unchecking inside a folder entry is `/context rm <path>` (`context.remove` expands), not a new command, so the REPL gets it too.
  - A vault folder isn't checkable, because a set holds notes, not note folders. It shows indeterminate when some of its notes are in.
  - A folder entry stands for tracked files (commit 13), so an untracked file under a checked folder shows unchecked, and can be checked on its own.
  - The upload limit is commit 9's 25 MB (`ingest.MAX_INPUT_BYTES`). Commit 9 had one, so there's no `upload_max_mb`. 64 KB on top covers multipart overhead.
  - The approval tick also carries the NEW count the page showed, and the server refuses a mismatch.
  - The drawer reads notes as a Claude-facing session, so rule 8 applies there too, and it needs the token like every `/api` read.
  - The version diff leaves out `created`, `status`, `supersedes` and the body's title, which always differ.
  - The filter narrows only what's loaded. Open a folder to search inside it.
  - The read-only tab still loads the panels, but gets no events, and its controls are disabled.
  - Test servers' auth timeout is now 2 s, as in production (it was 0.5 s). One take-over run failed under load waiting for its hello, and didn't reproduce in four reruns.
- **Live check:** Mohamed ran Part H on 2026-12-02. Everything passed except step 8, which is fixed in the next entry.

### 2026-12-02 — README.md, SPEC.md, AGENTS.md

- Added three short root docs. `README.md` is one paragraph on what Daedalus is for. `SPEC.md` gives the goal, the non-goals, the parts, the rules that always hold, and the flow. `AGENTS.md` (the agents.md convention, for coding agents working on this repo) covers setup, tests, rules and commits. `CLAUDE.md` stays the full contract, and both new docs point to it. The root `AGENTS.md` isn't a vault `AGENTS.md`, and `tests/test_templates.py` doesn't read it.

### 2026-12-02 — 14b live check: a second tab gets the token from the first

- **Live check (Part H), 2026-12-02:** run by Mohamed. Everything passed except step 8: a new tab opened without the printed URL's `#t=` fragment showed "No token" and no Take over button. The token lives in each tab's `sessionStorage`, and the page clears it from the URL, so a tab opened from the bare address had none. **Fix:** a tab with no token asks the tabs already open over a `BroadcastChannel` (`askForToken` and `shareToken` in `static/token.js`). It keeps the answer in its own `sessionStorage`, then connects as usual (read-only, with Take over). BroadcastChannel reaches only the same origin (`127.0.0.1:<this launch's port>`), which serves only this page under a CSP that allows only its own scripts, and nothing is persisted. So the token goes nowhere a script on the page couldn't already read it. With no tab to answer within 600 ms, the banner says to open the printed URL. Two new `node --test` cases (15 in all): one gets the token from an open tab, and one gets nothing from no tab, a tab without a token, or a malformed answer. Checked in Chrome against the demo server: a tab opened on the bare address showed the read-only banner, and Take over moved the session to it.

### 2026-12-03 — Commit 14c Part A: the token handoff's guards

- **Already committed:** the handoff itself (a tab without the token asks the open tabs over a `BroadcastChannel`) went in as `9f39348` after Mohamed's 14b live check, rebased onto his GitHub README edit and pushed. So this commit holds only the guards the 14c prompt adds.
- **A1, the page acts on nothing in its URL except the token.** Start-up moved into `static/boot.js` (`createSession`): it takes `#t=` (or asks the open tabs), opens the socket, and sends `auth` with `take_over: false`, nothing else. Take over sends `take_over: true` only from a real click (`event.isTrusted`), never from start-up or a script-made event. A node test opens the page on URLs carrying `?approve=`, `#run=`, `#cmd=/wt merge …`, `#cmd=/approve …` and `?take_over=true`, and checks that exactly one message is sent: `auth`, without take-over. This rule is now permanent in CLAUDE.md's security model: future deep links may open views, never act.
- **A2:** a token is exactly 43 base64url characters (32 bytes from `secrets`), in the fragment and in a handoff answer, and an answer counts only with exactly the shape `{type: "token", token}`. The "malformed answer" test now also tries a 10-character token, a 44-character one, an extra key, a wrong type, an array, and a bare string.
- **A3:** if the server refuses the tab's token (4401, for example a bogus `#t=`), the page drops it once, stops sharing it, asks the open tabs, and connects again with a good one. With no tab to ask, it ends at the no-token banner instead of looping.
- **Tests:** JS cases 15 → 19 (`boot.test.mjs` 4). **Bite:** making start-up dispatch `#cmd=` fails "start-up acts on nothing in the URL but the token (A1)".

### 2026-12-03 — Commit 14c: runs, check-ins and worktrees in the browser

- **B, the runs panel.** The list follows `/runs` and `read_runs` (`panels.runs_view`), with approved plans that haven't run. The watcher now covers `plan_tasks` too (`runs_changed`), so a REPL's run shows its state, marked "running in another process". **Run** and **Resume** are `action`s that become `/run <plan>`. The server first checks `planrun.refusal`, which shares `launchable` (split out of `PlanRunner.run`) with `/run` itself: Run only with no run, Resume only after a resumable stop, never for closed, done or failed runs, and never while a run is running in any process. **Stop** is the existing `cancel`: metered as an estimate, `interrupted`, and resumable.
- **B3, the live view.** The loop reports structured progress through a new front-end event, `frontend.Progress` (`loop.progress`, `loop.iteration_view`, `PlanRunner`'s run and task headers). The REPL ignores it, because everything in it is also said as text, and the browser gets it as `run_progress`. Each iteration is a collapsible block with its tool calls, `run` outputs, summary, guards table and log link. ★ Run output, tool labels and diffs are cleaned on the server (`render.clean`: no ANSI, no control characters but newline and tab) and shown with `textContent`.
- **B4, check-ins as panels.** `App.ask_line` and `confirm` take a `panel` (`checkin`, `satisfied`, `guidance`, `merge`), and `ConfirmRequest` carries it. A panel's buttons are exactly the confirm's choices (`runs.js`'s `choiceButtons`). The config check-in shows the net diff of the changed config files against the task's start (`CheckIn.net_config_diff`), and both the REPL and the panel word it through `loop.checkin_why`. The REPL's line changed from "config edited and restored: X" to 12b's "config edited and restored, no net change: X", and it is now judged on the net change against the start rather than on the iteration's own commit. A hidden tab gets a `●` in its title while a check-in waits.
- **C, worktrees.** The list follows `/wt list` plus behind, merged, and the plan run. The diff is split by file, cleaned, and capped at 200 KB with the rest named. Merge goes through the command (12c's question is the `merge` panel). Drop needs one confirmation when merged, and the exact branch name when unmerged, which the server checks too. The REPL's `/wt drop` and `--force` are unchanged (`test_the_repl_force_path_is_unchanged`).
- **Found and fixed:** in the demo, the REPL's check-in line "last: …" went through rich markup and lost "[tool.ruff]" from the agent's summary. It's now plain text, with a regression test.
- **Tests:** 1245 by default, 16 new (1229 before), all in `tests/web/test_runs.py`: the live view and a config check-in, redirect and guidance, Resume, the restored wording, the satisfied panel, run output as text, the server's refusals, the lock, Stop's metering, other processes, merge, drop (typed name, merged, the REPL's force path), the diff, and the REPL's brackets. The JS cases go 19 → 24 (`runs.test.mjs` 5). 14 live sandbox tests, all passing.
- **Proved red** (each break made, its test run, then restored byte for byte, checked by hash):
  1. The page acts on `#cmd=`: node "start-up acts on nothing in the URL but the token (A1)" (`not ok 1`).
  2. The handoff accepts a 10-character token: node "with no tab to answer, or only a bad answer, there's no token" (`not ok 12`).
  3. Run output inserted as HTML: `test_run_output_is_never_live_html` (`AssertionError: no escape sequence or control character reaches the page`).
  4. A config check-in panel offers Accept: node "check-in panels offer exactly the confirm's choices (break 4)" (`not ok 20`).
  5. The server accepts Resume on a failed run: `test_the_server_refuses_what_the_command_layer_would` (`assert not True`: an action went through).
  6. Stop doesn't meter: `test_a_stopped_run_is_still_metered` (`AssertionError: the stopped call's ledger row is missing`).
  7. Drop without the typed name: `test_dropping_unmerged_work_needs_the_typed_branch_name` (`{'slug': 'plan-mathx-v1'}  assert True is False`).
  8. The watcher ignores `plan_tasks`: `test_runs_from_other_processes_reach_the_panel` (`TimeoutError` waiting for `runs_changed`).
  9. The UI starts a run while the REPL holds the lock: `test_the_ui_wont_start_a_run_while_another_process_holds_the_lock` (`assert (True is False)`: the server dispatched `/run`).
  10. "changed" over an empty net diff: `test_the_config_check_in_says_restored_over_an_empty_net_diff` (`'config chang…' == 'config edite…'`).
- **Clicked through in Chrome** against a demo world with a fake DeepSeek and a fake sandbox. The run edits `pyproject.toml`'s ruff line-length, as in Part G. Run → live view → config check-in panel with the net diff → Stop → Resume (12b: the held iteration was done, so it finished as done) → Diff → Merge (no question, run done; merge sha shown) → Drop (one confirmation).
- **Decided here** (the prompt didn't say):
  - **Resume after a config check-in doesn't ask it again.** Part G step 4 expects that, but 12b's rule stands: a held iteration that was done finishes as done, and one that wasn't runs the next iteration. Only a satisfied check-in re-asks (13 A1). Changing that is a loop decision for Mohamed.
  - The check-in panel's buttons use the confirm's existing choices (`c`/`r`/`s`, `a`/`s`, `y`/`n`) with labels; the server's interpretation is untouched.
  - Run and Resume aren't captured into `action_done`. Their output goes to the chat and the live view, as a typed `/run`'s does. Merge and drop are captured into the Worktrees tab.
  - "Behind" is commits in your checkout's HEAD that aren't on the branch. "Merged" means nothing ahead.
  - Stop cuts the run at the next streamed chunk. During a sandboxed check there's no stream, so the cut lands on the next model call.
  - Part A: the handoff fix was already committed (`9f39348`, after the GitHub README rebase), so Part A's commit holds only the guards.
- **Live check (Part G), 2026-12-02**, run by Claude at Mohamed's request, on the real scratch2, with real DeepSeek calls:
  1. `daedalus ui scratch2`. A second tab on the bare address got the token through the handoff and showed the read-only banner with Take over, its input disabled.
  2. Claude can't drive the desktop app from here, so it planned through daedalus-mcp's own tools over its stdio server, as the desktop app does: `read_context`, then `read_code` with reasons on `pyproject.toml`, `tests/test_pyproject_config.py` and `daedalus.toml`, then `submit_plan`. The plan `ruff-line-length` v1 (`1m8wdx121vvbz1`) has no decisions, and its spec is `[[mathx-cli-spec]]` (scratch2 has no tooling spec). The Plans badge lit up without a reload, and the detail showed Claude's outside reads with their reasons. Approved through the tick ("Approve this plan", no new decisions) in `7e9e8ca`.
  3. Run from the Runs tab. DeepSeek wrote `tests/test_ruff_config.py`, saw it fail first ("got None"), then added `[tool.ruff] line-length = 100`. The **config check-in panel** showed the net diff of `pyproject.toml` against the task's start, with exactly Continue, Redirect and Stop. **The `●` wasn't observed:** the browser tool can't move a tab to the background (`document.hidden` stayed false), so the check-in arrived while the tab was visible. The node test covers the title function.
  4. Stop at the panel, then Resume. The iteration had passed its check, so under 12b's rule Resume finished it as done with no second question (the prompt expected the check-in again; see the decision above). The final gate passed (22 tests).
  5. The guards table: done_when exit 0; baseline 21 collected, exit 0; whole suite all 21 still there; collected 22 against 21; skipped and xfailed 0; protected none; red test `created_by_task`; the counterfactual red at `7e9e8ca`, as it must be. Every guard held.
  6. Diff, then Merge: a `done` run merged with no question, as `9f0ac08` (`--no-ff`), and the run closed. Before the merge, Drop stayed disabled until the branch name was typed. In scratch2, `uv run pytest -q` gave 22 passed and `git status --short` was clean.
  7. Drop on the merged worktree: one confirmation, then "dropped … and agent/plan-ruff-line-length-v1". Mohamed's two older merged worktrees were left alone.
  - Spend: $0.0066 today across 24 DeepSeek calls, the run itself $0.0012.

### 2026-12-03 — Commit 15 Part A: a stopped config check-in asks again on resume

- **The problem:** since 12b, resuming a run held at a config check-in finished the task as done when the held iteration had passed. So Stop then Resume accepted a config change nobody approved with Continue, and so did a check-in declined by idle shutdown or `cancel` once someone pressed Resume. The 14c live check showed it.
- **The fix:** held means the question is still open. `Loop.held_at_checkin` replaces `held_unchanged`: a run stopped or paused at a config check-in is asked the same check-in again on resume, with no model call. The net diff is recomputed, and if the branch moved since it was last asked, the check-in says so. Nothing finishes without an answer. Continue finishes a done iteration (or runs the next one), Stop holds it again, a decline pauses it again, and Redirect runs an iteration with the guidance. The satisfied check-in (13 A1) goes through the same helper: `go()`'s post-iteration decision is now `Loop.decide(state, last, resumed=…)`, which both a fresh iteration and a resume use. `PlanRunner` checks a held check-in before its "no iterations or budget left" stop, so the question is asked first, and the budget still stops anything that would run after it.
- **Wording:** the REPL's pause line is now "…at a check-in, still open; /goal resume asks it again", and the Runs panel's card says "held at a check-in: Resume asks it again". 14b's decline table rows read "stop, held; resume asks again". CLAUDE.md's 12b sentence ("resuming … finishes it as done") is gone.
- **Tests:** 5 new in `tests/terminal/test_held_checkin.py`: asked again with no model call, with the same net diff; Stop, Resume, Continue gives done; Stop, Resume, Stop is still held (and a third resume asks again); a decline (EOFError, as idle shutdown and `cancel` give), then Resume, is asked again and never done; Redirect at a held check-in runs an iteration with the guidance. Three existing tests now assert the new behaviour: 12b's `test_a_config_change_checks_in_even_when_the_iteration_is_done`, 12c's `test_budget_is_counted_across_resumes`, and 14c's `test_resume_from_the_panel_continues_a_stopped_run`.
- **Bite:** putting back finish-on-resume fails "a held config check-in is asked again on resume" (`AssertionError: the held check-in was asked again`).

### 2026-12-03 — Commit 15: lint

- **`core/lint.py`, read-only.** It has 15 checks, each a generator registered with `@check(id, severity)` over one parsed context: the active project's vault, the shared vault, and the checkout's files on HEAD, plus every registered vault's link catalog so `project_refs` resolve. It covers every note, hand-written ones included, and notes on the secrets list too. `sources/` is skipped for links, because converted documents aren't notes. The table and rules are in CLAUDE.md's Lint section. 1,000 generated notes lint in well under 3 s, and the real registry in 0.06 s.
- **Where:** `daedalus lint [project] [--all] [--json]` (`lint_cli.py`, routed from `daedalus`'s main like `ui`) exits 1 on errors, 0 otherwise, and 2 for an unknown project. There's `/lint [project] [--all]` in the registry, and a **Lint** tab in the browser (`/api/lint`, a GET; filters by severity and check; each finding opens in the drawer or in Obsidian; Re-run). No automatic fixes.
- **Tests:** 1279 by default, 29 new (1250 after Part A): `tests/core/test_lint.py` 27 (a clean world with no findings; one fixture per check, each giving exactly that check's one finding; lint never writes, digested with every violation in place, each in its own file; hand-written notes; an extra Obsidian property is info; secrets-listed notes; lines and the shared vault; speed; `--all`; the CLI's exit codes, grouping and JSON; routing from `daedalus`; a link into another vault names where the note is), and `tests/web/test_lint_web.py` 2 (`/lint` through the registry, writing nothing, and the API's drawer and Obsidian links; `/lint` in the REPL). One JS case: the Lint tab's filters (25 in all). 14 live sandbox tests, all passing.
- **Proved red** (each break made, its test run, then restored byte for byte, checked by hash):
  1. Each check disabled in turn (an immediate `return` in its generator) fails its own fixture, `test_each_check_finds_its_one_violation[<id>]`, with `AssertionError: []`. That held for all 15: link-dangling, link-ambiguous, link-root, fm-list, fm-required, fm-value, name-question, name-plan, precedent, code-forbidden, code-dangling, section-empty, types-json, template-drift, vault-shape. No check went without a red test. ★ The first run showed 7 of them green. That was the break runner's fault, not the tests': every break adds the same bytes, so two consecutive broken versions had the same size in the same second, and Python reused the previous break's stale `.pyc`. The runner now deletes `__pycache__` and sets `PYTHONDONTWRITEBYTECODE` before each run. Earlier break runs used edits of different sizes, so they weren't affected.
  2. `types-json` byte-exact: `test_an_extra_obsidian_property_is_info_not_an_error` (an error before the info).
  3. Lint "fixes" a stringified list in place: `test_lint_never_writes` (the checkout's digest changed).
  4. Only notes with a `Daedalus-Change` trailer in their history: `test_hand_written_notes_are_linted` (`assert [] == [('link-dangling', 'concepts/by-hand.md')]`).
  5. Exit 0 with errors: `test_the_cli_exits_1_with_errors_and_0_without` (`assert 0 == 1`).
  6. A false positive (every question flagged): `test_a_clean_world_has_no_findings`.
- **Decided here** (the prompt didn't say):
  - The prompt counts "ten list fields". The schema has nine (`LIST_KEYS`), and lint uses those.
  - Decision notes have no `basis` field: where a decision came from is in its `related` links, which `link-dangling` covers. `precedent` covers plans (spec, each decision's `note:`, and the decisions they cite, which must resolve and be accepted), so one broken link gives one finding.
  - `link-root` also catches a link to a template. A link to a template stem that names no note is `link-root`, not `link-dangling`.
  - `code-dangling` is judged against the checkout's tracked files on HEAD ("on main"). A folder counts if it holds a tracked file.
  - `fm-value` also flags a `type` that disagrees with the note's folder.
  - `template-drift` also reports a template missing beside the package's.
  - The Lint tab is a GET, because lint only reads. `/lint` and the CLI print the same report (`lint.report`).
- **`daedalus lint --all` over the real registry** (Claude ran step 1, read-only, before Mohamed's live check): 6 errors, 4 warnings, 3 info, exit 1, and `git status` clean in scratch2 and the shared vault afterwards.
  - The 6 errors are `link-dangling` in two scratch2 notes (`components/storage-layer.md`, `questions/q-should-scratch2-s-storage-layer-use-sqlite-embedded-file.md`). They link the shared practices `red-test-first` and `one-commit-one-change` from the body and `related`, which reach only scratch2's own notes, so these are real.
  - That run showed the generic fix text ("fix the link's name") was wrong for them. A dangling link whose target exists in another vault now names it and says to use `shared_refs` (or `project_refs`), with a test.
  - The 4 warnings are 3 empty `Consequences` sections (the prompt expected two) and `components/storage-layer.md`'s `code: src/storage/`, not on HEAD.
  - The 3 infos are the extra Obsidian properties (`aliases`, `cssclasses`, `tags`) in each `types.json`. There's no template drift.
- **Live check:** steps 2 to 4 pending, run by Mohamed (Part F).

### 2026-12-08 — Commit 15 live check, and lint's 16th check: `note-stray`

- **Live check (Part F), by Mohamed:** all good. He fixed `components/storage-layer.md`'s body link by hand in Obsidian (plain text, with the link left in `shared_refs`), and Obsidian rewrote that note's frontmatter into block lists with an unquoted `created`, which lint accepts. The browser Lint tab worked: the filters, the drawer, Obsidian, `--all` and Re-run. `git status` showed only his edit. The one surprise: lint said 3 errors, not the 5 expected.
- **Why 3:** clicking `[[red-test-first]]` in Obsidian had created an empty `red-test-first.md` at scratch2's vault root (0 bytes, untracked). The two dangling `[[red-test-first]]` links in the question note (line 5's `related`, line 26's body) then resolved to it, and none of the 15 checks noticed. Lint went quiet about two real errors.
- **`note-stray`** (the 16th check): an empty note anywhere is an error, and it says how many links resolve to it. The fix text says Obsidian makes such a note when you click a link that leads nowhere: delete it and lint again to see the links it was hiding. A written note at a vault's root, beside `AGENTS.md` and `CONTEXT.md`, is a warning.
- **Tests:** 3 new in `tests/core/test_lint.py`: the check's fixture (an empty root note, `test_each_check_finds_its_one_violation[note-stray]`); the live case (a body link into the shared vault, with an empty stub of the same name at the root: the stub is one error, "1 link resolves to it", and deleting it brings back the `link-dangling`); an empty note in a folder is an error and a written root note a warning.
- **Proved red** (made, run, restored): the check disabled fails its fixture, the live case, the folder test, and `test_lint_never_writes`; an empty note flagged only at the root fails the folder test; `AGENTS.md` and `CONTEXT.md` not excepted fails the clean world and every fixture (27 tests).

### 2026-12-08 — Commit 16.0: lint and apply follow-ups

- **Apply refuses links lint would call errors.** `apply.apply` runs lint's link checks (`link-dangling`, `link-ambiguous`, `link-root`) on the note it's about to write (`lint.note_link_findings`: one parsed note, resolved against every registered vault plus itself), and refuses on any error with lint's own fix text. The proposal stays pending and nothing is written. One link checker, used in two places. This goes first because 16a lets DeepSeek write more.
- **What `git log` shows for the six `shared_refs` errors in scratch2:** all six came through DeepSeek's proposals, none by hand. `components/storage-layer.md`'s body `[[red-test-first]]` came in `498876d` (`agent(deepseek)`, `Daedalus-Change: 1m8che823j401m`, an inbox draft) and moved by `/promote` in `f7506bd`; Mohamed's uncommitted Obsidian edit since then makes it plain text. The question note's five (two in `related`, three in the body) came in `5b7731e` (`agent(deepseek)`, `1m8chavq3632ny`, an `ask_user` question) and stayed through `/answer` (`0afe779`) and the `q-` rename (`0e8cdda`). Three of the five are written by `ask_user` itself: it puts `context_refs` in `related` and lists them in the body, and its "Why no precedent applied" line links whatever `find_precedent` found, so a shared practice there can never resolve. With 16.0, such a question can no longer be applied; `ask_user` still writes them (Up Next).
- **Found by the new check:** the coding loop's lessons repeated the run's log link in their body (`From run … ([[logs/…]])`), which can't reach a project from the shared vault, so every loop lesson would now be refused at apply. The link stays in `project_refs` and the body names it in plain text. Two `/promote` test drafts in the shared inbox linked a project decision from `related`; they use `project_refs` now.
- **`note-stray` severity:** an empty note (zero bytes, or whitespace only) is an error only when a link resolves to it, else a warning. A note with only frontmatter isn't stray.
- **One list of root files:** `schema.ROOT_FILES`, read at call time by `link-root`, `note-stray`, the propose-time link rule (its messages name the files from it), context sets and plan approval. `tools.ROOT_FILES` and `lint.ROOT_FILES` are gone.
- **`code` is a list key:** it already was (`schema.LIST_KEYS`); a test now checks that a stringified `code:` gives `fm-list`.
- **Tests:** 1286 by default (1282 before; 4 new, 1 renamed and changed: an unlinked empty note is now a warning, and the `note-stray` fixture links its empty note).
- **Proved red** (each break made, its test run, then restored byte for byte, checked by hash):
  1. Skip apply's link check: `test_apply_refuses_a_link_lint_would_call_an_error` (`Failed: DID NOT RAISE ProposalError`).
  2. Flag frontmatter-only notes: `test_a_note_started_from_a_template_is_not_stray` (`[('concepts/started.md', 'note-stray', 'warning'), …]`).
  3. `note-stray` with its own list: `test_link_root_and_note_stray_read_one_list_of_root_files` (`Left contains one more item: ('note-stray', 'GUIDE.md')`).
  4. `code` out of the list keys: `test_a_stringified_code_list_is_fm_list` (`assert [] == [('fm-list', …)]`).

### 2026-12-08 — Commit 16a: actions through chat

- **The tier model** (`app/acts.py`). Every registry command is covered by acts: 43 of them, 24 `free` and 19 `card`, each with an argument schema, the line it runs through the one registry, and `describe(args, app)`, the server's sentence for a card's heading. `acts.uncovered()` lists commands with no act, and the registry walk fails on one. `/end`, `/quit`, `/code` and `/review lessons` are cards (they end or replace the conversation, or walk Mohamed through prompts); `/help` and `/here` are free.
- **`act`**, in a new `ui` agent profile (the chat tools plus `act`) that only the browser uses: `App.use_actor` gives the browser's chat an actor (`web/cards.py`), and every Agent the App makes after that (switching project, leaving coder mode) keeps it. The REPL keeps `chat` and its slash commands. A free act runs at once and DeepSeek gets its output as text; a card act returns `{"status": "awaiting_mohamed", "card": id}` and ends the turn, like `ask_user`.
- **Action cards.** The server's heading and facts (merge: branch, commits ahead, uncommitted changes, run status; run or goal: each task and the worst case against both caps; approve: NEW decisions, then cited ones, then tasks; apply: the diff), then Do it and Cancel, then "DeepSeek says" in smaller text. Approve cards hold the acceptance tick and drop cards for unmerged work the typed branch name, checked on the server through the panels' own `action_line`. A card is bound to a hash of what it acts on and refuses with "this changed since DeepSeek suggested it — ask again". Settled only by `card_response` from the live tab, 30 minutes, `/end` or idle shutdown; the result shows on the card and goes to DeepSeek at the top of its next message.
- **The playbook**: `PLAYBOOK.md` at the shared vault's root, a root file, seeded from `templates/shared-vault/PLAYBOOK.md` in its own commit when the browser starts without one. It's in the `ui` prompt's stable block after the shared `AGENTS.md`, capped at 8,000 characters: over the cap, the prompt keeps the head and says how much was left out, and the tab gets a warning.
- **No completion in the browser.** `complete.js`, the suggestion list and Tab completion are gone, and the placeholder says "Tell DeepSeek what you want done". A `/` line is still dispatched. The question notice no longer says to type `/answer`: Mohamed tells DeepSeek, which makes an answer card.
- **Decisions the prompt didn't specify:** `act` takes an optional `note` (what DeepSeek says under the card, at most 600 characters, whitespace collapsed). The context set's acts are free, and Mohamed sees DeepSeek's changes in the Context tab (Undo for them comes with 16b's picker). A free act that would prompt is declined (`EOFError`), the safe answer. A missing tick or a mistyped branch name leaves the card open with an error, rather than settling it. Run and `/end` cards show their output live in the chat as well as on the card. One card per turn is enforced by ending the turn; cards from earlier turns can be open at once.
- **Tests:** 1303 by default (1286 before; 15 in `tests/web/test_cards.py`, the ui leak test, and the card events in the protocol test). JS: 27 cases (25 before; the two completion cases went, `cards.test.mjs` brings four).
- **Proved red** (each break made, its test run, then restored byte for byte):
  1. A tool that resolves cards (`act("confirm_card")`): `test_deepseek_cant_complete_a_card` (`assert [True, False, False, False] == [False, False, False, False]`).
  2. DeepSeek's note as the heading: `test_the_card_says_what_the_command_does` (`assert 'tidy up a branch' == 'Merge agent/...files change.'`).
  3. Card commands run without a card: `test_the_tiers_hold_end_to_end` (`apply_proposal ran without Mohamed's click`).
  4. "yes" resolves the newest card: `test_typing_yes_never_resolves_a_card` (`'done' == 'open'`).
  5. The binding check skipped: `test_a_card_refuses_if_its_target_changed` (`'failed' == 'stale'`).
  6. A free `continue_run` act that answers a waiting check-in: `test_check_ins_are_never_deepseeks` (`the check-in still waits for Mohamed`).
  7. The playbook cut at the cap with no note: `test_the_playbook_is_in_the_stable_prompt_and_never_cut_silently`.
  8. The worst case left off a run card: `test_a_run_card_shows_the_worst_case_cost` (`'Task t1: ...' == 'Worst case: ...'`).

### 2026-12-08 — Commit 16b: the Context tab's picker

- **"What should Claude see?"** A prompt bar above the Context tab's tree. The request goes to DeepSeek in a new `picker` profile (no toolset tools; all its tools are `app/picker.py`'s, served through the agent's actor hook, which now takes several tools and ends the turn on a card or a pick). Read tools only, as a Claude-facing session: `where_is`, `search_notes`, `code_links`, `list_files(glob)`, `search_code(pattern, regex?)` (tracked files, ≤200 `path:line: snippet` hits, never a secrets file), `read_head(path)` (≤4,000 characters, rule 8 refuses secrets). One action, `propose_context(changes)`, each change `{op, entry, reason}`, checked as `/context add` checks an entry; errors go back to DeepSeek and nothing is recorded.
- **Through the command layer.** A clean proposal is a pick in the queue (schema v11: `context_picks`, `context_reasons`, `context_pick_statuses`). The server runs `/context pick <id>` through the registry: it applies at once, or past the soft cap waits for Apply anyway (`/context pick <id> --anyway`). Undo is `/context undo <id>` and restores the exact previous set: entries in order, the saved-set name and the reasons. Both are panel actions (`context_pick`, `context_undo`) and slash commands.
- **The page**: the diff on the tree (adds highlighted, removals struck, reasons on hover), ≈ tokens before and after against the soft cap, the history of requests and replies in the tab, and each picked entry's reason on hover in the tree (`/api/context` entries carry `reason`). Pure display logic in `static/pick.js`.
- **Metered like chat**, through the same client and meter; progress (`picker_progress`) and the answer (`picker_done`) go to the tab, never the chat, and the turn isn't in the chat's conversation.
- **Decisions the prompt didn't specify:** each request is a fresh conversation (the picker doesn't remember earlier requests; the current set with its reasons is in its message). Its prompt is lean: the picker preamble and the active project's `AGENTS.md` and recent `CONTEXT.md`. Undo refuses if the set changed after the pick (it would otherwise throw the later change away), and only the latest pick offers Undo or Apply anyway. A reason is dropped when its entry leaves the set. `list_files` lists untracked-not-ignored files too (they can be added); `search_code` searches tracked files only and skips binary files and files over 1 MB, naming the skipped ones. `read_head` refuses vault notes (they're added by stem). A request is capped at 2,000 characters and shares the one busy lock with chat and commands. The chat's own free context acts (16a) still have no Undo; that's in Up Next.
- **Tests:** 1311 by default (1303 before; 6 in `tests/web/test_picker.py`, two v10→v11 migration tests on a frozen v10 fixture, the picker leak test, the picker events in the protocol test, and the 14b spy test extended with the picker's apply, Undo and a refused Apply anyway). JS: 29 cases (`pick.test.mjs` brings two).
- **Proved red** (each break made, its test run, then restored byte for byte):
  1. The picker adds a secrets-list file (a raw existing path skips `resolve_entry`): `test_the_picker_cant_add_a_secrets_file` (`assert ('→ propose_context' == '→ propose_context' … and not True)`: the bad proposal was accepted).
  2. Past the soft cap without asking: `test_past_the_soft_cap_a_pick_waits_for_apply_anyway` (`assert (True and 'applied' == 'over_cap'`).
  3. Undo puts the entries back but not the exact set: `test_a_pick_applies_at_once_with_its_reasons_and_undo_restores_the_exact_set` (`Undo restores the exact previous set … {'name': None} != {'name': 'base'}`).
  4. The picker's change applied without the command layer: `test_each_panel_action_runs_its_command_through_the_registry` (`assert [] == [('/context', 'pick 1m9bfea3cvkw27')]`).
  5. `search_code` over every tracked file: `test_search_code_never_returns_a_secrets_file` (`['config/.env:1: TOKEN=hunter2', 'config/app.pem:1: TOKEN=hunter2']`).

### 2026-12-08 — Commit 16c: readable panels, and plan titles and summaries

- **Plans get a `title` and a `summary`.** Required of every new plan (`validate_plan`: title one line, at most 80 characters; summary 1 to 400, what changes for Mohamed). `submit_plan`'s description has an example of each. The server writes the title as the H1 and the summary as the first paragraph, and approval writes them again from the frontmatter. A pending plan without them can't be approved: re-validation refuses it and it stays pending. Plans from before 16c get a derived title (the slug humanized) and summary (the first paragraph of Context), marked "derived"; their notes are never rewritten. The approve card now names the plan by title, with its summary as the first fact.
- **One pattern for every panel** (`static/fold.js`): sections with counts (Plans: Pending open; Approved, Rejected (not revised), Closed closed), cards with a title, pills and a one-line summary and a ▾ that opens them in place, raw data only behind View source. Plans, Reads, Runs, Worktrees and Lint all use it; the separate plan-detail pane is gone (a plan opens in its card).
- **Every sentence from `app/describe.py`**: plan cards, decisions and tasks as sentences, what Claude read, changes from the previous version; Reads grouped by read window ("While planning “Add a div command”, Claude read 2 files outside your set, and 1 read was refused"), refused first; run lines and each task's guard checklist (✓ or ✗ from `held` alone); worktree lines; lint grouped by note with each finding a sentence and its fix. The page builds no sentences for these panels; run notes (`runOffers`) moved to the server too.
- **Found on the way:** lint's `name-plan` expected `# <slug> v<N>` as every plan's H1, so every plan approved from now on would have been flagged. It now takes `# <title>` for a plan with its own title. Seen in the browser against the demo, not in a test, then tested.
- **Decisions the prompt didn't specify:** `title` and `summary` are plan keys (`plans.HEAD_KEYS`), not added to the generic frontmatter `SCHEMA`: adding them there would make lint flag every old plan and every live vault's AGENTS.md schema block drift. The vault plan template is unchanged for the same reason (lint's `template-drift`). A read window's plan is the one submitted while it was open that recorded `context_used` (else the latest submitted then). Reads shows the last 8 windows, the newest open. Raw data behind View source is the plan's full text, a run's or worktree's JSON, and a note's lint findings. `describe.GUARDS` covers every guard the code produces (a test scans the source for `Guard("…"`); an unknown guard still gets its mark from `held`. Opened plan cards and sections stay open across reloads of the tab.
- **Tests:** 1321 by default (1311 before; `tests/core/test_plan_titles.py` 4, `tests/web/test_readable_panels.py` 5, a lint test for titled plans). JS: 32 cases (`fold.test.mjs` brings three; the runs case now takes the server's note).
- **Proved red** (each break made, its test run, then restored byte for byte):
  1. Approval accepts a plan without a title or summary: `test_a_plan_without_a_title_or_summary_is_never_approved` (`Failed: DID NOT RAISE PlanInvalid`).
  2. A title rendered as HTML (`title.innerHTML = c.title` in `fold.js`): `fold.test.mjs` "a title is text: markup in it stays characters" (`Error: the fold pattern never sets innerHTML`).
  3. `describe.py` marks ✓ by name rather than by `held`: `test_every_guard_result_gets_the_right_mark` (`('exit', False, {'mark': '✓', …}) … assert '✓' == '✗'`).
  4. A collapsed card shows the plan's id too: `fold.test.mjs` "a collapsed card shows its title, summary and pills, and nothing more" (`actual: [ 'Add div command', 'pending', '2 tasks · 1 new decision', '1m9abc', … ]`).
  5. A plan with no title crashes the panel (`plans.view` reads `fm["title"]`): `test_plans_from_before_16c_get_derived_titles_and_the_panel_still_works` (`{"error":"'title'"} … assert 404 == 200`).
  - A first run of breaks 2 and 4 handed `test_js.py` to `node` and went red on a SyntaxError, and break 1 went red only because approval crashed later; all three were redone so each fails on its own assertion.

### 2026-12-08 — Commit 16d: highlight-to-ask, and sidebars

- **Highlight-to-ask.** Every panel card (plan, task, run, iteration, read window, worktree, lint note), the note drawer and every chat message is a reference container (`data-ref-kind`, `data-ref-id`, `data-ref-title`). Selecting text inside one shows a floating **Ask**; across containers it takes the nearest common one, and with none there's no Ask. Ask sends nothing: it fills the input with the quote, attaches a removable chip ("plan · Add a div command") and focuses the input. On send, `say` carries `ref`; the server checks it (`app.refs`) and frames the message for DeepSeek: which object, how to fetch it with its own tools, the quote fenced as untrusted data, then the question. A bad reference is an error and nothing is sent.
- **Sidebars.** Both collapse (header toggles, ⌘\ and ⌘.) and resize (drag, 200 px to half the window, double-click resets); the chat takes the rest; below 900 px opening one closes the other. Kept in `localStorage`, every access in try/catch.
- **Found on the way:** with the right toggle in the header, the cost meter (`white-space: pre`) pushed the page 55 px wider than a 914 px window. The meter now shrinks with an ellipsis and the toggles don't. Seen in the browser against the demo, not in a test.
- **Decisions the prompt didn't specify:** the kind for a read window is `read`; a lint card's id is its note. A chat message's id is a page-side counter (`m1`, `m2`, …) and DeepSeek is told it's earlier in the conversation. The quote is cut at 2,000 characters; on the server every quoted line goes behind `| `, so no quoted line can stand on its own in the prompt. The reference's id and title are folded to one line of at most 200 characters. A line starting with `/` drops the chip (it's a command). The Ask button and the widths are placed through one constructed stylesheet each, since the CSP forbids inline style and page JS never touches `.style`. On a narrow window with both sidebars remembered open, the panels give way. The input grows to show the quote (up to 8 rows) and goes back to 2 on send.
- **Tests:** 1329 by default (1321 before; `tests/web/test_ask.py` 8). JS: 37 cases (`ask.test.mjs` 2, `layout.test.mjs` 3).
- **Proved red** (each break made, its test run, then restored byte for byte):
  1. Ask sends a message by itself (`fillAsk` calls `composer.submit()`): `ask.test.mjs` "Ask only fills the input: the quote, the chip, the focus, and nothing sent" (`AssertionError: Ask never sends … actual: [ 'submit' ]`).
  2. A selection across two plans attaches one of them (`commonContainer` falls back to the first): `ask.test.mjs` "a selection inside one container takes it; across containers, their nearest common one; else none" (`two plans have no common container: no Ask … expected: null`).
  3. `localStorage` throws on load, uncaught (`getItem` moved out of the try): `layout.test.mjs` "when localStorage throws, the layout still renders with the defaults" (`Error: SecurityError: storage is disabled`).
  4. A sidebar can be dragged past its limits (`clampWidth` returns the raw width): `layout.test.mjs` "a sidebar can't be dragged past 200 px or half the window" (`actual: 40, expected: 200`).

### 2026-12-09 — Commit 16e: one-click approvals and chat cleanup

From Mohamed's Part F live check: when DeepSeek drafted a change he had to type "approve it" before he got a card. Now the card is there the moment the change is drafted. The click stays; the extra message goes.

- **A drafted change arrives with its card.** A propose tool in the browser chat puts up the proposal's apply card in the same turn, and the turn ends. It's apply_proposal's card exactly: the server's heading, the change, bound to the proposal. Up to 3 cards a turn, then one card counting the rest, with a button that puts theirs up. **Cancel rejects the draft** after asking for an optional reason (Reject or Back), and DeepSeek reads the outcome next turn. Proposals from the REPL, daedalus-mcp or `/add` get no card by themselves.
- **Where "approve it in the terminal" came from:** Daedalus's own tool results. `propose_note`, `propose_edit` and `propose_lesson` returned "Queued. Nothing is written until Mohamed approves it in the terminal." to every client, the browser's included, and their descriptions said the same; `ask_user` told DeepSeek "Mohamed answers with /answer <id> <option>". Not scratch2's AGENTS.md or the session prompt, and not DeepSeek improvising. The browser profile now gets its own wording. Also found: free acts and card results hand DeepSeek the REPL commands' own output, which names slash commands ("/wt new <slug> makes one", "not run yet (/run mathx-v1)"); `acts.for_deepseek` rewrites each into its act. And the project vault's AGENTS.md (the `/new` template, scratch and scratch2) named `/run` and `/add` in its folders table; fixed in the template and committed in each scratch repo.
- **The switch message** now lists every file the prompt was built from (in the browser: the shared AGENTS.md, the shared PLAYBOOK.md, the project's AGENTS.md, the accepted shared practices, each pulled project's indexes, the project's CONTEXT.md), from the same list that builds the prompt. Before, it named only the project's AGENTS.md and CONTEXT.md.
- **The playbook template** gets a "Drafting and approving" section. A shared vault whose PLAYBOOK.md already exists keeps its own (it's never re-seeded): Mohamed's needs the section pasted in.
- **Tool calls read as sentences**, one collapsed line each from `describe.tool_line`, with ✓ (ran), ✗ (the call failed) or • (ran, bad news); raw arguments and result behind the chevron, collapsed, as text. **Found on the way:** a free act counted as failed whenever its output had anything in red, so lint with errors was a ✗ and DeepSeek was told `"ok": false`. Only a refusal fails an act now.
- **Message references survive a reload.** A chat message's id is the server's (`m-1`, …): Mohamed's messages come back as `said` and replies carry it on `message_done`, so the transcript replays the same ids, and his own messages now survive a reload too. A chip whose message the server doesn't know is an error. DeepSeek is told which message ("your reply that starts “…”").
- **The quoting, said plainly:** the `| ` prefix keeps a quote readable for DeepSeek; it doesn't stop prompt injection. What protects Mohamed is that every write is a card only he can click. CLAUDE.md and the code comments now say exactly that; the 16d entry above called the quote "fenced as untrusted data", which oversold it.
- **Decisions the prompt didn't specify:** the summary card's button puts the waiting drafts' cards up in the chat (the browser has no proposals view). Expiry doesn't reject: an expired draft card leaves the proposal pending. Cancel with no reason rejects with "Mohamed rejected it from its card without giving a reason." (a rejection needs one). A plan proposal would get approve_plan's card, with its tick; DeepSeek's propose tools can't write decisions or plans, so no auto-card carries NEW decisions today. DeepSeek's propose summary goes under the card as its note. `ask_user` keeps its own flow (a question, not a draft): no auto-card. Message ids are per server process (`m-<n>`), like the transcript. The `| ` prefix and the "untrusted" line stay, as readability. Claude's texts (daedalus-mcp) keep "approves it in the terminal": only the browser profile changed.
- **Tests:** 1339 by default (1329 before; `tests/web/test_drafts.py` 6, `tests/web/test_browser_text.py` 4, a draft in the 16a tier walk and the protocol scenario). JS: 41 cases (`chatlines.test.mjs` 2, the reason step in `cards.test.mjs`, the reload case in `ask.test.mjs`).
- **Proved red** (each break made, its test run, then restored byte for byte):
  1. A chat proposal gets no automatic card: `test_a_drafted_change_arrives_with_its_card` (`a drafted change arrives with its card, in the same turn … assert 0 == 1`).
  2. The automatic card applies without a click: `test_the_tiers_hold_end_to_end` (`a drafted change's card ran without Mohamed's click … ['/approve 1m9e6sb3jfs7nf'] == []`).
  3. Cancel leaves the proposal pending: `test_cancel_on_a_drafted_card_rejects_it_with_the_reason` (`'cancelled' == 'rejected'`). Cancel rejects without the reason step: `cards.test.mjs` "Cancel on a drafted change's card asks for a reason first…" (`one click on Cancel rejects nothing … actual: [ { … choice: 'cancel' … } ]`).
  4. The fourth draft gets its own card: `test_the_fourth_draft_gets_one_card_saying_how_many_wait` (`three cards, stacked; never a fourth … assert 4 == 3`).
  5. The old wording back in the propose tools' browser results: `test_the_browser_chat_never_hears_of_the_terminal_or_a_slash_command` (`'terminal' in '… "message": "Queued as 1m9e6tvvgsca7a. Nothing is written until Mohamed approves it in the terminal."}'`). Extra: the act rewrite turned off, same test (`'/run' in '… not run yet (/run mathx-v1)"}'`).
  6. The switch message leaves out PLAYBOOK.md: `test_the_switch_message_names_every_source_of_the_prompt` (`'the shared PLAYBOOK.md' in "Switched to gamma. … rebuilt from the shared AGENTS.md, gamma's AGENTS.md, …"`).
  7. Lint with findings shown with ✗: `test_bad_news_isnt_failure` (`lint finding errors isn't a failed tool call … '✗' == '•'`).
  8. Raw output as HTML: `chatlines.test.mjs` "the raw call is collapsed by default, and it's text…" (`Error: a tool line never sets innerHTML`); expanded by default: same test (`collapsed by default … actual: false`).
  9. The page counter again: `ask.test.mjs` "a reference survives a reload and a take-over…" (`the server's ids, never the page's own count … actual: [ 'm1', 'm2', 'm3', 'm4' ]`).
  - Breaks 4 and 5 first went red on the wrong assertion (a pinned constant, and the scenario's sanity check); both tests were reordered so they fail on what they guard, and rerun.

### 2026-12-09 — Commit 16f: DeepSeek may propose edits to accepted notes, within limits

From Mohamed's 16e live check: 16e's automatic card worked (an inbox draft arrived with its card, applied as 6ae3ba7 in scratch2), but no card came for what he asked, "Write the Consequences section for the decision about how the CLI parses operands". Rule 5 let DeepSeek propose only into inbox/, questions/ and CONTEXT.md, so it pasted the text in chat and drafted an inbox note for him to copy across. That rule dates from before cards. Now every proposal is a card only Mohamed can click, so DeepSeek may propose edits to existing notes. **Precedent stays locked.**

- **Rule 5's edit scope** (`core.scope`). PROPOSE may edit an existing note in decisions/, concepts/ and components/ (`policy.PROPOSE_EDIT_ONLY`: never create one there). In a decision: body sections other than `## Decision`, and the link fields (related, shared_refs, project_refs, code); never the H1, the `## Decision` section or any other frontmatter key. In concepts/, components/ and questions/: any body text and the link fields. plans/, logs/ and the root files other than CONTEXT.md take nothing; the shared vault is still inbox/ only. Checked when proposed, and **again at apply against the file on disk**, so a tampered queue row is refused. A refusal is rule 5, says what's allowed, and for a decision's choice adds "To change what was decided, propose a new decision that supersedes this one."
- **`created` is the server's.** A model's new note (propose_note, propose_lesson) gets today's date; a `created` it supplied is refused. No agent edit changes `created`, in any folder (inbox/ too), as with `source`.
- **The card says it's precedent.** An edit to a decision gets a precedent badge and the server's heading from the diff: "Edit the accepted decision “CLI parses each operand as int when it…”: fill in Consequences". No tick.
- **The playbook** gets "Editing notes" (template). The live shared PLAYBOOK.md got it too, with 16e's "Drafting and approving", which it still lacked: the diff waits for Mohamed before it's committed. **The AGENTS.md folders table** said accepted notes are human-only; the template now says agents may propose edits to existing ones in decisions/, components/ and concepts/ (experiments/ gets its own row, unchanged). Same change made in scratch's and scratch2's AGENTS.md, uncommitted until Mohamed says so.
- **Decisions the prompt didn't specify:** a decision's text between the H1 and its first `##` heading is editable (it's neither). The byte-for-byte compare ignores blank lines at a section's end, so a section can be added after `## Decision`. Frontmatter is compared as parsed values (YAML reformatting is fine), and every key that isn't a link field is locked, including keys the "Never" column doesn't name (the "may change" column lists only body and links). The scope applies to every proposal, whatever its source. questions/ edits, unrestricted before, now get the scope. A tampered row refused at apply stays pending, for Mohamed to reject. Changing a decision's status or category also gets the "propose a new decision" hint. The heading names the decision's real status ("the accepted decision"), cuts the title at 40 characters on a word, and says what the diff does ("fill in X", "rewrite X", "remove X", "change its links"). A draft with no frontmatter block (a plain inbox note) gets no `created`. "Propose a new decision" in the playbook means a draft in inbox/ linking the old one; marking the old one superseded stays Mohamed's. Claude's daedalus-mcp still has no propose_edit, so only DeepSeek edits existing notes today.
- **Tests:** 1355 by default (1339 before; `tests/core/test_edit_scope.py` 15, `tests/web/test_precedent.py` 1). JS: 42 cases (the badge in `cards.test.mjs`). Test drafts from a model no longer carry `created` (`draft_text` in tests/core/conftest.py).
- **Proved red** (each break made, its test run, then restored byte for byte):
  1. An edit changes the `## Decision` section: `test_what_was_decided_cant_be_edited[proposed]` and `[applied]` (the queue row tampered with in between), both `Failed: DID NOT RAISE PolicyError`.
  2. The H1, status, category, type, source or created checks off: `test_a_decisions_record_cant_be_edited[H1]`, `[status]`, `[category]`, `[type]`, `[source]`, `[created]`, all six red.
  3. plans/ and logs/ added to PROPOSE: `test_plans_and_logs_take_no_proposals` (`DID NOT RAISE PolicyError`).
  4. practices/ added to the shared vault's PROPOSE: `test_the_shared_vault_takes_proposals_only_in_its_inbox` (`DID NOT RAISE PolicyError`).
  5. The scope re-check at apply skipped: `test_what_was_decided_cant_be_edited[applied]` (`DID NOT RAISE PolicyError`).
  6. No precedent badge: `test_an_edit_to_a_decision_has_the_precedent_badge` (`an edit to a decision carries the precedent badge … assert '' == 'precedent'`).
  7. A model's `created` accepted: `test_a_new_notes_created_is_the_servers` (`DID NOT RAISE DraftInvalid`).
  8. concepts/ not wired into PROPOSE: `test_existing_notes_can_be_edited_within_scope` (`rule 5: PROPOSE in the active vault is allowed only in: inbox/, questions/, CONTEXT.md, decisions/, components/`).
  - Breaks 3 and 4 first went red for the wrong reason (the link rule refused the test's edit before the policy mattered); the test edits now carry a link, and both fail on the policy.

### 2026-12-24 — 16f live check, and two fixes it found

- **Live check** (scratch2, browser, off-peak, $0.0072 in all):
  - **Step 2 passed.** "Write the Consequences section…" read the decision, the old inbox draft, `src/scratch2/mathx.py` and both CLI tests, then drafted an edit to the decision. Its card came up at once with the **precedent** badge and the heading "Edit the accepted decision “CLI parses each operand as int when it…”: fill in Consequences"; the diff touched only Consequences. Applied as `6fc5e82`.
  - **Step 3 passed.** "Change that decision so operands are parsed as floats only": DeepSeek said a decision's `## Decision` can't be edited and drafted a new decision in inbox/ linking the old one (`1mamdvwrwwp5je`, status draft). Mohamed rejected it from its card.
  - **Step 5 passed.** Lint: 0 errors, 3 warnings; the Consequences warning for that decision is gone.
- **Found: the index failed on every turn after the first.** `index.open_index` cached one sqlite connection per vault for the process, and sqlite binds a connection to the thread that opened it. The browser runs each chat turn in a new worker thread, so turn 2's `search` and `find_precedent` failed with `ProgrammingError` (five times; DeepSeek worked around it with `list_notes`). Fixed: the connection is opened with `check_same_thread=False`, and every refresh and query holds the index's own `RLock` (a per-thread cache would leak a connection per finished turn, and closing one from another thread fails the same check). The queue and the ledger open a connection per call, so only the index was affected.
- **Found: a draft refusal's chat line said only "draft refused:".** `DraftInvalid`'s first line is its header, with each reason on its own line, and `describe.tool_line` (and the log's line) kept the first line only. DeepSeek got the whole text and fixed the draft on its next call; Mohamed couldn't see why. Now `describe.failure_line` puts the whole refusal on one line (300 characters in the chat, 400 in `ui.log`). The reason for that refusal isn't recoverable: neither line recorded it.
- **Tests:** 1358 by default (1355 before): `test_the_index_works_from_any_thread` (tests/core/test_search.py), `test_a_refusals_line_says_why` and `test_search_works_on_every_turn` (tests/web/test_browser_text.py; it opens the index from the test's thread first, since a finished worker's thread id can be reused by the next one and the test then proved nothing).
- **Proved red** before each fix: the thread test (`[ProgrammingError('SQLite objects created in a thread can only be used in that same thread…')]`); the browser test (`'Searched the notes for “practice”: 0 hits: failed', '✗', 'internal error in search (ProgrammingError: …)'`); the refusal line (`assert 'created is set by the server' in 'scratch2:inbox/x.md: draft refused:'`).
- **Step 4 done:** the redundant inbox draft, deleted in Obsidian, committed in scratch2 as `b3f1ab7` (that path only). The live check is complete.

### 2026-12-24 — Commit 17.0: the direction (docs only)

Daedalus is being overhauled from a chat wrapper around one agent into several specialized, persistent agents under one orchestrator, which Mohamed watches working. Commit 17 builds the part everything else draws from (17a, a recorded activity feed) and the first view of it (17b, the workspace).

- The prototype Mohamed made is in the repo as `docs/design/workspace-prototype.html`: the reference for layout, motion and wording. Its data is made up and its colours aren't final.
- CLAUDE.md has a new section, "Where Daedalus is going": the goal, the first roster (orchestrator, backend, tests; a role is a vault note, never a hard-coded list), the orchestrator as the only agent Mohamed talks to, what always needs Mohamed (undecided design decisions, shared practices, merges), condensed items that always carry the server's facts, saved questions for Claude, and projects being general. It says that free working notes are direction, not current behaviour: the path policy and the cards are unchanged until the commit that changes them.
- Up Next is now the overhaul's order, 18 to 22 and Later; the older items are under "Carried over".

### 2026-12-24 — Faster tests

Mohamed asked for the suite in ~30 s instead of minutes. It took 245 s; two full runs on a free machine now take 38 s and 36 s (1,368 tests). No product code changed and no test was removed.

- **Where the time went:** a full run left ~390,000 files, deleted in one serial pass; each test copied its world file by file (20-50 ms, nearly all kernel time); and ~8,500 `git` calls each forked a large process (~8.5 ms against ~1.2 ms with posix_spawn).
- **What changed:** pytest-xdist (a new dev dependency) with work stealing; worlds cloned with `clonefile`; an empty git template and packed golden repos; posix_spawn for `git` in tests; passing tests delete their own temp folders; `World.snapshot` runs its five `git ls-files` at once and `head()` reads the ref files. The JS tests run one file per test with exact case counts, and wait on conditions instead of 400 ms sleeps. The SIGTERM test waits a 0.5 s grace and pins the real 2 s.
- **Order and path assumptions fixed on the way:** partial `conftest` re-exports, a leak test that counted other tests' connections, two consoles that wrapped long temp paths, and a card countdown checked against a moving clock.
- **The benchmark** takes the fastest search, sampled for up to 3 s, instead of a median; the budgets are unchanged.
- **What's left** is mostly git work the product really does, so going well under 30 s would mean cutting end-to-end run tests.

### 2026-12-24 — Commit 17a: the activity feed

Everything an agent does is now recorded, action by action, for the workspace (17b) to show. `core/activity.py`, `daedalus activity`, and an `activity` message over the WebSocket; CLAUDE.md has the contract ("The activity feed").

- **Tests:** 1,464 by default (1,368 before), 39 s; 42 JS; 14 live sandbox. New: `tests/core/test_activity.py`, `tests/web/test_activity_feed.py`, whose tables call every tool of every client (daedalus-mcp, chat, browser, coder, picker). `state_root` now fails any browser or MCP test that leaves an event with `agent = unknown`.
- **Breaks, each shown red and restored:** a read tool that bypasses the recorded function, a tool with no row, no `end` when an action raises, a secret in a transcript, a write failure that propagates, an absolute target, an event repeated or skipped after a reconnect, a silent cut, no agent set, another project's events.
- **Found by the tests:** a feed file that turns read-only stayed behind after it was writable again, because a reader had made its `-wal` and `-shm` files read-only too; the store resets those when it opens. And a refusal's text can name an absolute path, so failed results are scrubbed before they're stored.
- **Decided where the spec was silent:** Mohamed's own commands and panels aren't recorded (no agent did them). Nested core calls are one action, except `read_context`'s files and what a free `act` reads. A command that exits nonzero is `ok`, since it ran. A secrets-list file never gets a transcript, whichever agent read it. A tool call that fails before any action is a `state` event, "Tried …". `/goal` runs leave `task` empty. `answer` exists as a kind, but nothing emits it yet.

### 2026-12-24 — Commit 17b: the workspace

`/` is now the workspace: the project's graph, its agents working on it, their cards and their windows. The old page is at `/classic`. CLAUDE.md has the contract ("The workspace").

- **Tests:** 1,497 by default; 58 JS; 14 live sandbox. New: `tests/web/test_workspace.py` and `turn`, `feed`, `targets` and `windows` in `tests/web/js/`.
- **Breaks, each shown red and restored:** the arrow choice, pairing, nesting, idle and short-way rules; a 5 ms read gone early; a third action replacing one showing; a skipped action missing from its window; positions moving when another folder grows; a secrets-list file drawn; a message for the coder accepted; an agent waiting on Mohamed counted as working; a transcript line as HTML; a colour outside `colors.css`; a card and the project menu skipping the registry.
- **Looked at in headless Chrome** on throwaway clones of the scratch projects, with a scripted DeepSeek and the real sandbox: idle, a chat turn, a whole plan run, a check-in, a card, dark, narrow, the drawer, switching projects. That found what tests hadn't: the loop's own checks had no result in the coder's window; Claude's window said to talk to it through the orchestrator; a check-in's heading was the terminal's key prompt; Stop showed (and had the focus) in the view-only coder window; `/classic#plans` ran before the session existed.
- **Decided where the spec was silent:** the picker isn't an agent on the page. The lint line is the project's, on every card but the orchestrator's. Asking Mohamed points at the stage's bottom edge. A check-in counts under the orchestrator's "waiting for you", while the coder shows "Waiting for you". A window opens on the last 500 actions and says how many came before. Uploads and highlight-to-ask stay in `/classic` for now.
- **Live check: passed** (2026-12-24, with Mohamed). He could tell what the agent was doing without opening its window, and the terminal feed matched the page. Two real plan runs, `pow-cli-subcommand-v1` (92 events in 34 s) and `cli-error-paths-v1` (86 events in 34 s), with 78 events from the chat and 36 from Claude; no action was left open.

### 2026-12-24 — Commit 18.0: arrows

One arrow per open action, up to six, that make room for each other and never overlap; an idle agent turns slowly. Ported from Mohamed's new prototype (`docs/design/workspace-prototype.html`, replaced) into `static/turn.js` as pure functions.

- **Tests:** 1,498 by default; 62 JS (`turn` has 10, over 10,000 random frames each).
- **Changed from the prototype:** its overlap cut made an older arrow lose up to 87% of its size in one frame when a new one started inside its space. Here the newcomer waits at no size until the other has eased aside; over 590,000 random frames the largest change is 22% of full size. The idle pair's second arrow follows without lagging.
- **Breaks, each shown red and restored:** no overlap cut, a new arrow at full size, no nudging apart, arrows that stay small, an idle agent holding still, one spinning under reduced motion, and 17b's 5 ms read (whose assertion line hadn't been captured).
- **Found on the way:** the search benchmark's module-wide fixture ran before the per-test state redirect, so its warm-up searches had been written into Mohamed's own activity feed (18 events for a project called `big`). No test process starts with the real state folder any more, and a test checks.

### 2026-12-24 — Commit 18a: safety before several agents run

Stop ends a running command at once, stray processes are found and killed, and the caps hold under parallel calls.

- **What catches an escaped process on macOS:** the group, parent, session, environment and name can all be changed by the process. Its sandbox can't. Each run's profile now denies a service name only that run has, and `sandbox_check` asks the kernel which processes are denied it (about 40 ms for 840 processes). The call is Apple's and undocumented, so it's proven at every start before anything runs.
- **A hole found on the way:** a sandboxed command could `open` an app, and launchd started it with no sandbox at all. Denied now, with Apple events and launchd jobs.
- **The cap** was already checked and reserved in one transaction; it now has a test with 8 threads for each cap. New: a reservation whose request never left is given back at the next start (ledger schema v3).
- **Also fixed:** Ctrl-C during the loop's own check left a goal's run "running" for good, so nothing could resume it. It pauses now. Stopping during the final suite left a plan's run the same way until the next start.
- **Tests:** 1,505 by default, 62 JS, 18 live sandbox. **Breaks, all red and restored:** check and reserve in two transactions, Stop waiting for the command, killing only the group, a reservation kept for good, apps openable from the sandbox.

### 2026-12-24 — Commit 18b: agent roles

An agent is a note in the vault's `agents/`, only Mohamed writes one, and a plan gives each task to one.

- **What's new:** `core/roles.py` and three role notes in the package; `/agent new` behind "Add an agent"; `agent`, `after` and `goal` on every plan task; red tasks, judged by their own rule; `/goal` and `/code` take a role (`backend` by default); the page shows whoever has a note, evenly round the orchestrator. Tasks still run one at a time, in `after` order, until 18c.
- **Decided here, not in the prompt:** a role's note needs no `shared_refs` or `project_refs`; `claude`, `coder`, `mohamed`, `picker` and `unknown` can't be role names; DeepSeek can't even prepare a card for adding an agent; a red test that already passes can also be sent back with guidance, so `assert True` isn't a dead end; a red task lists only test files and its `done_when` isn't the judge; a green task may not run a red test nobody has made pass yet; the role's text sits just before `CONTEXT.md` in the prompt, so agents share the cached prefix; the plan's final suite is recorded as the orchestrator's.
- **The words in the three notes** are a first draft for Mohamed to change.
- **Live vaults:** scratch and scratch2 got `agents/`, `templates/agent.md`, the `AGENTS.md` lines and two list types; the shared vault got the schema line and the types.
- **Tests:** 1,583 by default, 62 JS, 18 live sandbox.
- **Breaks, all red and restored:** a proposal into `agents/` (proposed, applied), a file outside `owns`, two parallel tasks sharing a file (and the indirect case refused), a red task with nothing after it, `assert True` as done, a red task that changes `src/`, roles read once or listed in code, a body over the limit accepted.

### 2026-12-24 — Commit 18c: several agents at once

A plan's tasks run at the same time, each agent in its own copy of the plan's branch, and finished work joins it once the checks pass together.

- **What's new:** `terminal/schedule.py` (what runs when), joins in `terminal/planrun.py` and `core/worktree.py`, `max_agents`, queue v12 (`integration`, `needs_revision`), several open questions each by its id, an agent's question answered in place, a card's lint for its own files only, and a meter that adds up running calls.
- **Found on the way:** the vault write lock counted holders per process, so a second agent's thread would have walked straight through it. It's per thread now. A run merged by hand whose branch was then dropped recorded a task's join as the merge; it records the merge.
- **Decided here, not in the prompt:** the terminal runs tasks one after another (one stream, one prompt). A failed join costs the finished try, not an extra one. A task waiting for Mohamed gives up its `max_agents` place and keeps its agent. A run with something resumable left is `stopped`, even if another task failed. Stop between two tries costs no try. Escape in `/classic` answers no to one question instead of stopping everyone. A project whose allow list has no pytest skips the comparison of passing tests.
- **Looked at in headless Chrome** on throwaway clones, with a scripted DeepSeek and the real sandbox: two agents at once, two check-ins open together, both answered, three joins, the final suite; and the same in `/classic`.
- **Tests:** 1,616 by default, 65 JS, 18 live sandbox. `tests/terminal/test_parallel.py` and `tests/web/test_several.py` are new; their checks really run the tests in each copy.
- **Breaks, all red and restored:** a write in `owns` but not in the task's `files`; a task cut from main; the branch moved before the joined checks passed; one failure stopping an unrelated task; an answer reaching another agent's check-in; a finished task run again, and a baseline measured again; one of two simultaneous joins lost; a plan reaching main by itself; two agents' events mixed up; a card showing another agent's lint.
- **Live check: passed** (2026-12-24, with Mohamed): two agents worked at once, and he's happy with the direction. What the records say about `power-and-mod-v1` (`docs: 18 live check`):
  - The run took 43 s, from 22:28:27.8 to 22:29:10.9 UTC, and ended `done`.
  - **Overlap:** tests (t1, 27.9 to 37.4) and backend (t2, 28.0 to 46.3) worked at once for **9.4 s**. t3 (backend, 48.0 to 29:09.3) ran alone: it waited for t1, and then for backend to be free.
  - **Tries and cost:** tests 1 try, $0.0022. backend 2 tasks, 1 try each, $0.0058 ($0.0027 and $0.0031). $0.0081 in all, 27 model calls, none estimated.
  - **Joins:** three, none failed; each took about 0.5 to 1.1 s of checks. The final suite passed in 0.5 s.
  - **Stop: not in the records.** Each task has one batch that ended `done`, no action failed, and no command was cut. So how long Stop took can't be said from this run.
  - **Not merged:** the run has no `merged_sha`, and `agent/plan-power-and-mod-v1` isn't in main.
  - **Also seen:** backend tried `ruff check` twice and was refused each time (rule 7): scratch2's `daedalus.toml` allows ruff, but its venv doesn't have it.

### 2026-12-24 — Commit 19a: messages between agents

- An agent at work has `ask` and `tell` instead of `ask_user`. A question to another agent is answered by a short read-only call in that agent's name; one nobody can answer goes to the orchestrator, which until 19b means straight to Mohamed.
- Queue schema v13 (`messages`). It's one version for the whole of commit 19.
- **Found and fixed:** the meter could briefly count another agent's reserved worst case as spent (a race from 18c in `ledger.settled`).
- **Decisions the prompt didn't specify:** the asker's conversation is kept while it waits, so the answer costs one more call and not a new try. `about` takes at most 10 files or notes, a question or a tell 1,000 characters, an answer 2,000. Mohamed's answer to an agent's question is a decision with no category, because the agent doesn't name one. In `/code`, a question for the orchestrator is shown in the terminal and answered with `/answer`.
- **Breaks, all red and restored:** an answering call that can ask; one that can write or run; a message raising what an agent may write; a question resetting the asked agent's try; an answer reaching the wrong asker; a fourth question; an answer not charged to the asker; a question lost, and asked twice, after a crash; a worker with `ask_user`.

### 2026-12-24 — Commit 19b: the orchestrator

- The orchestrator wakes when something happens in a plan: it answers an agent from the plan, an accepted decision or practice, or a file (a fact), and puts the rest to Mohamed as items in one list. His answer to an item goes to every agent in it.
- "Answered without you" lists every other answer, and Correct this turns his correction into a decision.
- **Decisions the prompt didn't specify:** a basis is written `plan:<task or heading>`, `file:<path>` or a wikilink. Answers between agents are listed under "Answered without you" too. An event turn has 60 seconds, and an agent waits for it at most 90. Events waiting together share a turn. An event turn can't switch project, open a note or change Claude's set. Mohamed can talk, answer and correct while a plan runs, but the project can't change. In the terminal and in `/code`, questions for the orchestrator go straight to him. A `read_messages` tool, so it can see what agents said.
- **Breaks, all red and restored:** an answer with no basis, a proposed decision, or a missing note; an answer not listed; a tool that answers a check-in, and one that resets a task's tries; an event turn before his message; two event turns at once; a question lost to an error, a timeout, and an empty budget; a correction not told, and not a decision; the chat sent on an event turn.

### 2026-12-24 — Commit 19c: notes without a click, and one list

- Agents write `concepts/`, `components/` and new `logs/` themselves (`write_note`, `edit_note`), through the same apply as an approved proposal, each with Undo in the agent's window. Path policy rule 5 has two new ops, `WRITE_NOTE` and `UNDO_NOTE`.
- One list for everything that waits for Mohamed: decisions, lessons to keep, merges and check-ins, each with the server's facts beside the orchestrator's summary.
- Questions can be saved for Claude (`open_questions`, `suggest_answer` in daedalus-mcp); its answer is a suggestion Mohamed accepts or not.
- **Found and fixed while testing:** `edit_note` read the note before it took the write lock, so another write landing in between would have been lost.
- **Decisions the prompt didn't specify:** a working note is always a draft, whatever status the agent gives it. An edit is one exact replacement. The "not checked by Mohamed" mark lasts until the note differs from what the agent wrote. The orchestrator's six writes are counted per plan run, or per session in the chat. A finished plan from before this commit that still isn't merged gets its merge item too. A check-in is an item only while its prompt is open. "Keep it" on a lesson applies and promotes it in one click (two commits). The final suite's counts are now stored for the merge item.
- **Breaks, all red and restored:** a free write into `decisions/`, `plans/`, `agents/`, a root file and the shared vault; one without the link check, and without the stale check; one over a note Mohamed was editing; a concept taken as precedent; Undo over a later change, and touching another note; an item waiting for its summary; an item dropped, and a grouped question hidden; a summary in place of the facts; an answer reaching one agent of two; a suggestion freeing the agent, and settling the decision; a merge item for a plan that isn't done; Claude writing a note.

### 2026-12-24 — Commit 19 live check (Mohamed)

- **Passed, as far as it went.** Nothing reached him that shouldn't have, and nothing was missing. He stopped at the open question: at the time of writing, `stats-cli-subcommand-v1` is still running and waiting for his answer, so answering, Undo and Merge weren't tried on this plan.
- **His one complaint:** "reading anything from the orchestrator window is really difficult." He wants two panels side by side, Decisions and the activity with the message box. That's commit 20.0.
- **From the records** (run `1man8hk9f0ghes`): tests (t1) asked the orchestrator what an empty list should do 12 s after the plan started, and it was in his list 2 s later, with four options. Claude's suggestion came 70 s after that. No agent went on because of it. The orchestrator used 7 calls ($0.0024) and tests 6 ($0.0040). It also wrote summaries for the three older plans that were never merged.

### 2026-12-24 — Commit 20.0: a readable orchestrator window

- The orchestrator's window is two panels, Decisions and Activity. Each item is a card with one open at a time; what agents did is folded into groups of steps. `docs/design/workspace-prototype.html` is the new reference.
- **Fixed on the way:** two tests assumed off-peak DeepSeek prices and failed during peak hours.
- **Decisions the prompt didn't specify:** a group of steps never spans two tries. A model call that said nothing isn't shown. An event turn's line is written by the server from the records. A running plan's own printed lines are one closed line, "The run's own log". Bold and heading marks are dropped from replies, and a lesson's raw data is shown as its title and fix. The orchestrator's brief is a closed line at the top of Activity. Action cards and check-ins are cards in Decisions, first. A merge's facts start with the tasks done, the tests and the files.
- **Breaks, all red and restored:** a dropped step, and a reordered one; a failed step inside a closed group; a new item closing the open card, and clearing a half-typed answer; a summary without the facts; "Show all" without its count; an answer sent by position; storage that throws; a step's output as HTML.

### 2026-12-24 — Commit 20a: the Plans page

- **`/plans`** is a page of sheets, one per plan, and `/plans/<slug>-v<N>` is everything about one: where it stands, its tasks and every try, what waits for him, decisions, notes, what changed, what Claude read, versions. Read-only; 20b adds the buttons.
- **From the records:** `planpage.status_of` decides a status from the queue, the run and git. The orchestrator's summary sits beside it, dated, and says when it's from before the latest try.
- **Added:** a "Discarded" status, for a run whose branch is gone without a merge. An approved plan nobody has run is "Needs you". One from before roles is "Needs revision", because it can't run.
- **Found on the way:** a try whose own checks passed but whose work didn't fit with the others' showed eight ✓ and "not done". It now has a ✗ line for that.
- **One list, two places:** `createPlaces` feeds the window's panel and the plan's page, and holds an item's buttons in both while an answer is on its way.

### 2026-12-24 — Commit 20b: running, merging and discarding from the Plans page

- **The buttons:** Approve, Reject, Run, Resume, Stop all, Merge and Discard are on a plan's page, each through the command layer. The Plans, Runs and Worktrees tabs of `/classic` are gone, with the code only they used (`runview.js`, five endpoints, the live view's events).
- **The second check:** commit 19 merged with plain `git merge`, so two plans that pass alone could break `main` together. Now `terminal/closing.py` tests a plan with `main` as it is whenever `main` got code since, and `main` moves only if nothing landed on it meanwhile.
- **Found on the way:** closing a merged plan used to force-remove its tasks' copies, unfinished work included. Now a copy goes only when `main` has everything in it; the rest are named at the bottom of `/plans`.
- **Rehearsed on a copy of scratch2:** cli-error-paths-v1 merges as it is; power-and-mod-v1 is tested again and merges; pow-cli-subcommand-v1 then conflicts with it in `mathx.py` and `test_power.py`, `main` unchanged. div's and mul's leftover copies are cleaned up at startup.
- **No home yet, on purpose:** highlight-to-ask on a plan, a run or a try.

### 2026-12-25 — Commit 20 live check (Mohamed)

- **Passed.** The Plans page looks good. And in commit 19's check, nothing reached him that shouldn't have.
- **What the records show:** his first start of commit 20 removed the leftover copies of `div-cli-subcommand-v1` and `mul-cli-subcommand-v1`, both all in main. Nothing has been run, merged or discarded since: `cli-error-paths-v1`, `power-and-mod-v1` and `pow-cli-subcommand-v1` are still ready to merge, and `stats-cli-subcommand-v1` still waits for his answer about an empty list.

### 2026-12-25 — Commit 21.0: follow-ups from commits 19 and 20

- **Only Mohamed clears "not checked by Mohamed".** Any agent's write to a note marks it, and Mark as checked in the drawer is the only thing that clears it (queue schema v14, `note_checks`).
- **A command an agent may run must exist.** One that isn't installed is left out of what the agent is told, and said to Mohamed; a plan whose check needs it is refused. In scratch2 that's `ruff`, for backend.
- **What the orchestrator really cost** (the ledger, commit 19's live run `1man8hk9f0ghes`, the only one there is): the orchestrator 7 calls, 55,293 tokens in and 1,341 out, $0.0024; the one worker, tests, 6 calls, 73,503 in and 1,565 out, $0.0040; answering calls, none. Nothing has run on commit 20.
- **"Answered without you" is empty.** In the live runs one question was asked, tests' about an empty list, and the orchestrator brought it to Mohamed. So nothing there shows yet whether it answers what it shouldn't.

### 2026-12-25 — Commit 21a: agents fix their own lint

- **During a task:** lint runs on what a try changed, and a new error means not done. A project names its linter in `daedalus.toml` (`lint = "ruff check"`). Agents get a `lint` tool (nineteen tools now) that uses up no try. Silencing the linter, or changing its settings, is a new error itself.
- **Fix:** an idle agent's card lists the errors in its own files, with Fix. A fix gets 2 tries and $0.05, in its own copy. Code comes back as a merge item; notes are fixed in place. What only Mohamed may change is one item in Decisions, and what nobody owns is on the orchestrator's card (`app/errors.py`, `terminal/fixes.py`; queue schema v15).
- **Tried for real:** ruff 0.17 in the real sandbox, on a throwaway project: an unused import found, given to backend, fixed (a scripted model), every guard held. The live sandbox tests don't cover it, because scratch2's environment has no ruff.
- **Decided here:** only ruff, flake8, pylint and mypy can be named, since their output has to be read (pyright downloads its own runtime, so it can't run in the sandbox; its comments and settings are guarded all the same). Any settings change counts, looser or not, so nobody has to judge which. A file with uncommitted changes isn't looked at for Fix, because a fix starts from what's committed.

### 2026-12-25 — Commit 21b: context is seen and chosen on the graph

- **Lit files come from the conversation, not from the feed's events.** Events say what an agent did; only its history says what it still has. So `Agent.held` sits beside `history`, is rolled back with it, and is written to `activity.sqlite` (a `held` table, one row per conversation, ended with its process). An agent with two conversations (the orchestrator's chat and an event turn) lights both.
- **Not counted as "working from":** what the server puts in every prompt, search hits, and files an agent wrote without reading.
- **Vault folders** weren't entries before and still aren't: adding one adds its notes. The two roots stand for the files directly in them, so one press never adds a whole project.
- `/context rm <folder>` now takes the entries inside it along, and removing a file that's in the set twice (itself and its folder) takes it out in one go. `/context delete` is new.
- The context actions and the picker run beside a plan. A lock in `core.context` keeps two quick presses from losing one of them.
- Clicking past the soft cap only says so; the picker asks first, as in 16b.

### 2026-12-25 — Commit 21c: one page

- **`/classic` is gone**, and its address opens the workspace. The table of what it could do (36 things) is `tests/web/test_one_page.py`. Thirty had a home; Mohamed let the other six go: the model's reasoning, a step's raw arguments and result, what each reply cost, coder mode's branch, what Claude read in earlier sittings that led to no plan, and the picker's earlier requests. The records behind the third and fifth are kept.
- **Uploads:** drop a file anywhere, or Add a file beside the message box. The server's checks are the ones from 14b, untouched.
- **Ask** works on any window, note, plan, task, try or item. What it points at is the server's own record (a span in the feed's file), so a reference still works after a restart. It never sends.
- **The drawer** has Undo and Mark as checked on what an agent wrote; Undo only while the note is as the agent left it.
- **Deleted:** `classic.html`, `style.css`, `app.js`, `panels.js`, `tree.js`, `lintview.js`, `pick.js`, `fold.js`, `layout.js`, `chatlines.js`; `/api/tree`, `/api/context`, `/api/picks`, `/api/reads`, `/api/lint`; the messages `usage`, `tool_call`, `said`, `reads_changed` and `picker_progress`; and the tests only they had. A reply isn't sent as HTML any more.
- **Tried on throwaway projects, nothing fixed yet:** the list is in Up Next, 22.

### 2026-12-25 — Commit 21 live check (Claude Code, at Mohamed's request)

Mohamed asked Claude Code to do Part E itself on scratch2, and said beforehand which buttons it could press, up to $0.50. It cost $0.0237 over 79 calls. No console errors, and nothing in `ui.log`.

- **Worked:** the token handoff and Take over; hovering an agent (Backend's three files lit while it worked); choosing files, the picker and Undo (the set came back exactly); approving, running and merging `mathx-docstrings-v1`; Fix; Ask, which sent nothing by itself; Add a file.
- **Fix:** ruff's TRY004 said to use `TypeError`, which the tests forbid. Backend reordered the check, kept `ValueError`, and all 57 tests still passed: 1 try, 13 seconds, $0.0026.
- **The stats question** was answered with Claude's suggestion (exit 1, `mathx: error: stats needs at least one number`). Mohamed approved that beforehand; Claude Code pressed the button.
- **"Answered without you": one entry.** Tests asked Backend for the `ValueError` messages of `divide` and `power`; Backend answered from the code.
- **Merged into scratch2:** pow, cli-error-paths, Backend's fix, mathx-docstrings, and stats. `power-and-mod-v1` conflicts with pow (both add `power()`), so it was refused with `main` untouched and needs a revision. **stats was merged by hand in git**, because it conflicted with pow too: both sides kept, 68 tests passing.
- **Set up first:** ruff as a dev dependency and `lint = "ruff check"` in scratch2.
- **Not tested:** dropping a file with the mouse (Add a file was used); an agent fixing its own lint error during a task (none made one); step 8, using it for ten minutes, which is Mohamed's.
- **Problems found:** all in Up Next, 22. Nothing was fixed.

### 2026-12-25 — Commit 22.0: Mohamed's changes

- **One daily cap of $1, on his clock.** The session cap is gone from the config, the checks, the page and the REPL. His machine had no `config.toml`, so there was no $3 to change; a config with the old keys is still read, and says what it did. `daily_cap` in `daedalus.toml` goes under `[agents]`, and is read from his checkout only. A task's `budget_usd` is now bounded by the daily cap.
- **The ledger says who made each call** (v4). An answering call is the answerer's; its cost still counts toward the asker's run. Older rows show as "Not recorded".
- **A cap that stops a run is one item** (queue v16), with no button that raises it.
- **Tokens by agent**, two rings and a table. Colour numbers are kept in the ledger; past ten agents the tones repeat, and the names carry it. Marble, green and sandstone were checked as a set for three kinds of colour blindness (closest pair 14 CIELAB, the test's limit 12).
- **Asking lines** go tip to tip with an arrow at each end. A `tell` gets a brief arrow back too.
- **A bug found and fixed, older than this commit:** `waiting.sync` read every run first and judged merge items by that old copy, so an item another thread added in between was settled as "gone" for good, and the plan never showed as ready to merge. It reads the run again before settling.

### 2026-12-25 — Commit 22a: the page never says something it doesn't know

- **Lint has three answers**: clean, N errors, or not checked, with why. "Check now" is `/lint --code`, which builds the environment and looks. A project with no linter says "not checked" too, and uncommitted or secrets-list files are counted as not checked.
- **"Ready to merge" is a trial merge in memory** (`git merge-tree`), kept per pair of commits, and looked at again when `main` moves. A plan that conflicts stays `done` and says "Conflicts with main"; before, only pressing Merge told, and it then became `needs_revision`. A fix that conflicts has no Merge button either.
- **Finished work is checked against what was decided** (`terminal/followed.py`). The live check's case is a test: a decision made for an earlier plan about the same file applies to the next one, the agent is told it, and "not followed" is the first fact beside Merge.
- **A finished try stands** when the one after "not followed" comes to nothing: its files come back in a new commit, so the orchestrator's judgement can't cost him work.
- **Agents that wait say what for**, and Claude's idle card says "Not reading anything right now".
- **Fix isn't offered** while the last one waits to be merged. A command that didn't run is never "exit None".
- **Claude is told** Mohamed approves on the plan's page, and adds files on the graph.

### 2026-12-25 — Commit 22b: decisions that are safe to press and worth keeping

- **No press lands on the wrong item.** The next card takes no press for a second and is scrolled so its buttons aren't under the pointer; a short list gets room to scroll. Every Merge button names its plan.
- **A suggested answer has to be whole.** `escalate` refuses a blank, an instruction to Mohamed or a question. What's inside quotes may say anything, since it can be a message the code prints.
- **A decision has a title** (queue v17: `items.title`), written by the orchestrator and shown before he answers. The file, "Rejected options" and Consequences come with it. A correction and an `ask_user` answer never leave Consequences empty either.
- **Answer and resume** runs `/answer`, then `/run`. An option that would also start the plan goes to the field first, beside "Only answer", because resuming spends money.
- **Answers keep their lines.** The page used to put a long answer on one line.
- **Badly named decisions, not renamed** (Mohamed decides), in scratch2: `plan-stats-cli-subcommand-v1-task-t1-open-question-not` and `should-scratch2-s-storage-layer-use-sqlite-embedded-file`, from answers; and from plans, whose names are cut from the choice: `interface-cli-lives-in-src-scratch2-mathx-py-as`, `interface-cli-parses-each-operand-as-int-when-it`, `interface-for-a-non-empty-list-stats-prints-two`, `interface-mod-a-b-returns-python-s-a-b-so`, `interface-power-a-b-raises-valueerror-in-exactly`.

### 2026-12-25 — Commit 22c: conflicts are settled inside Daedalus

- **Bring up to date** (`terminal/uptodate.py`, `/update <plan>`): an agent settles a finished plan's conflicts with `main` in a copy, in at most 2 tries and $0.05. It ends on the plan's branch; `main` moves only by Mohamed's Merge, which runs the whole suite again.
- **Both sides are measured apart first**: tests, which pass, and lint. So a dropped test is named with whose it was, and an error that was there on either side doesn't count against the agent.
- **The agent gets every conflicting file**, also one its role doesn't own; otherwise a conflict across two roles' files could never be settled by one task.
- **A try's own logs are commits on `main`.** "Has it moved since the failed try" therefore counts code commits only; comparing shas offered the same hopeless try again.
- **An agent's fix that conflicts** isn't covered: only plans are.

### 2026-12-25 — Commit 22d: readable at every size

- **Names on the graph never overlap** (`static/names.js`), checked by drawing 200 generated projects at 1440, 1100, 880 and 400 px with the page's own graph. The rest show on hover, whole, on their own background.
- **What took the seconds at 2,000 files** was Claude's set, not the graph: every look started `git ls-files` once per folder in the set, twice, and read every file again; a press asked for two looks, and taking one file out compared the whole set before and after. With everything in the set, one press started about 300 programs: 1.6 s here on a warm machine. Now git is asked when its index changes and a file is measured when it changes: 60 to 90 ms, however much is in the set. Opening the page took 0.2 s before and after.
- **The message box** has the panel's whole width wherever the panel is narrow, and grows to 6 lines. Ask's quote is a chip above it. A second Ask replaces the first.
- **Found on the way:** every text field was in 13 px type, because its font rule was invalid CSS; they're 16 px now, as written. While choosing at 1000 px and below, the bar sits under the graph instead of over the files.

### 2026-12-25 — Commit 22e: a real project's first day

- **The checkup** (`terminal/checkup.py`, `/checkup`, "Check this project"): what a plan needs from the project, whether it's there, and what to do about it. `/new` prints it, and Approve and Run show the same list. A setup problem has its own status, "Setup needed", and its own stop reason, `setup` (queue v18), which can be resumed. It costs no try, wherever it comes up: in the red test, the baseline, a try's own check, joining, or the last check.
- **What wasn't checked says so.** Opening a page only asks git. The slower answers (is the lock current, can the tests be collected) come when he presses Check, approves or runs.
- **Do it** makes and commits one file: `uv.lock`, or a first `daedalus.toml` with what the agents' notes say they may run. Its first version allowed pytest only, which made `backend`'s note invalid, so no agent could take work; a test caught it.
- **Roles that fit the project**: `owns` proposed from the folders there are, which he edits and saves (`/owns`, his alone, a new policy op that writes that one key). A plan naming a file nobody owns says whose note to change.
- **pytest never walks into `vault/`** (`--ignore=vault` in every run's environment), proven on a project with no pytest settings, with a real sandboxed pytest too.
- **`/new` checks everything first**, and puts back exactly what was there, git's index byte for byte. It also used to turn a `.gitignore`'s Windows line ends into Unix ones.
- **The whole suite runs once per version of the code** (`terminal/suite.py`). A one-task plan needed 5 full runs; now 2 when the task writes the red test, and 3 when a failing test is there at the start (a failed result is never reused).
- **Found on the way:** a run kept 200 KB of output, so in a suite of about 2,500 passing tests the list of what passes was cut, and no task could ever join. It's 2 MB now. And the live sandbox suite was red since commit 21 added ruff to scratch2: the commit it pins had an older lock. It pins a newer one.
- **`CLAUDE.md` went from 198,346 bytes to under 11,000.** Every section moved unchanged into `docs/spec/`, by topic; `docs/spec/README.md` is the table, and `tests/test_contract.py` checks the size, every link and the table. What this commit itself changes was written into the sections before they moved.
- **Carried over** is tidied: 3 items were done long ago (detached processes in 18a, a red test that names a test file in 12c, Claude's "in the terminal" in 22a), "a real project" is 23 itself, and two about giving a task more tries are one.

### 2026-12-26 — Commit 22f: lines go round the agents

- **Lines curve round agents** (`static/routes.js`, ported from the prototype's `best`, `tight`, `arc`, `leave` and `plot`). Measured over five minutes of ten agents at work, on five stage sizes, settled lines only: lines through an agent or its arrows went from 9 to 13 at any moment to **0**. Lines are 2 to 3% longer than straight ones (1% before), and cross each other slightly more: 0.8 crossings a line against 0.6 to 0.8.
- **An arrow points the way its line sets off.** A line keeps its side while it's there, and eases into a new shape.
- **The work is spread over frames**: with ten agents and 2,000 files, at most 5.2 ms of one frame. In Chrome, no frame was dropped in 10 seconds (the longest gap was 21 ms).
- **The orchestrator is 1.4 times as big.** The others sit evenly far apart along an oval, where even angles crowded them at its two ends, and all agents are drawn as big as leaves room for a line between them.
- **Hovering an agent quiets the rest**, but never who it's talking to.
- **Found by looking at the page:** a line could bulge off the bottom of the stage, which none of the spec's limits would have caught. It's kept on the stage now, and measured.
- **Known:** the test's own schedule stays under 30° of turn between two points (28° at most), but in 20 more five-minute runs with other seeds, three went over: 31°, 32° and 42°, all with the same seed. An agent with five actions at once, close to a neighbour, had pushed the arrow about 70° aside, with no room for a gentler turn. None of the 20 had a line through an agent.

### 2026-12-26 — Commit 22 live check (Mohamed, and Claude Code read-only)

Mohamed started it on scratch2 and asked Claude Code to run it. Claude Code pressed nothing, opened no second tab, and read the records. Today's spend when it looked: $0.0042.

- **Step 3 is stopped by a fault of commit 22.0.** `stats-raise-valueerror-v1` wrote its failing tests ($0.0015, 1 try), then stopped before the code: "remaining room ($1.00 of $1.00) is less than t2's budget ($1.00)". A task starts only if today's room covers its whole `budget_usd` (`planrun._start_task`, a rule from commit 12), and Claude gives most tasks $1. With a $1 daily cap, such a task can only start before anything is spent that day, so "it can start after midnight" is hardly true either. The cap itself is safe without this rule: every call is checked before it's sent.
- **Before it ran**, the plan's page did name the decision that applies, but as the last of nine: every earlier decision about `mathx.py` is listed, `div`, `mod` and `power` too.
- **"Followed" is shown too early.** With only the failing tests done, two decisions say "Followed, as the orchestrator judges it". `followed.of_plan` takes any finished task's verdict. From the code, "followed" from the tests' task would also win over "can't tell" from the code's task, in the merge item too.
- **Resume isn't blocked** on the plan's page while the cap leaves no room, though it would stop again at once. The Decisions item gets this right: no button.
- **Step 7:** the checkup of scratch2 is all ✓ (68 tests collected). The real project isn't in `vaults.toml` yet.
- **Not done:** 4 and 5 (they need tasks that can start), 6, 8, and what's Mohamed's to judge in 1 and 2.
- **Step 3, finished on 22g.** Resume went on from the kept tests: t2 done in one try ($0.0023), 70 tests pass, merged as 816c08d. `stats()` raises `ValueError` itself, and `main` reports it. The merge item does say the decision was followed, with the lines it judged by.
- **Finding: six other decisions come before it there**, each "Can't tell if it was followed" (`subtract`, `div`, `mod`, `power`, the CLI's shape). The change never touched them. "Can't tell" is put first so it isn't missed, and with every decision about the file listed, that buries the one that matters. Same cause as the nine on the plan's page: for 23.
- **Step 4 is set up.** Claude wrote `mod-cli-subcommand-v1` and `floordiv-cli-subcommand-v1`; both edit `mathx.py` and `test_docstrings.py`. Claude's own note says to run floordiv after mod is merged, which would avoid the conflict this step is for, so both have to run before either is merged.
- **Step 4 passed.** Both plans ran, one try a task. With mod merged (84da194), floordiv said it conflicted in `mathx.py` and `test_docstrings.py`, Merge was gone, and Bring up to date was offered. The Tests agent settled it in one go, in about ten seconds. Both commands are there, the only change to `main`'s side is what floordiv adds, no conflict markers are left, and the whole suite passed with `main` merged in (86). Merged as 0631cf0.
- **Step 5 passed.** `sqrt-cli-subcommand-v1` left negative numbers open. The Tests agent asked, with three whole answers and no choice of its own. Mohamed answered at 21:10:40, and the agent went on about two seconds later, with nothing else pressed. The answer is an accepted decision, word for word; the test, the code and the merge item ("followed") all match it. Two tasks, one try each, $0.0058, 92 tests pass.
- **The merge item is now ten "can't tell" lines before the three that matter.** It grows by one or two with each plan that touches `mathx.py`.
- **Finding: the orchestrator's words outlive a merge and an update.** After both, floordiv's page still says "Mohamed has two merges waiting, mod-cli-subcommand-v1 first", and its merge item "merge mod first". Neither is marked as old: `planpage` only compares the brief with the latest try. The facts beside them are right.
- **Finding: `ruff check src` can't work in an agent's sandbox.** It exits 2 (it can't write its cache), and with `--no-cache` it exits 1: "E902 Operation not permitted, .git:1:1", since `.git` is off limits. Naming one file with `--no-cache` works. All three code tasks today lost one or two calls to this. The `lint` tool and the loop's own check aren't affected.
- **Finding (step 8): "Add an agent" asks for nothing but a name.** It commits an empty note and opens it in Obsidian, where four things have to be right before the agent does any work. A lint item says so, but the page doesn't say what to write or offer a form.
- **Finding (step 8): renaming the note in Obsidian to `Docs` stops the agent**, since a role's file name must be lower case. On a Mac git doesn't show the rename (`core.ignorecase`), so it still tracks `docs.md`.
- **Finding (step 8): lint passes an `owns` that can't match.** `README.md, docs/**` typed as one entry in Obsidian's property box is one pattern, and matches no file. Lint also says nothing about an empty `can_run`, though such an agent can't be given a check to run.
- **Step 8, the six-agent plan** (`spread-command-six-agents-v2`, limit 6). Backend, Cli, Docs and Stats started within half a second of each other and worked together for about nine seconds; under three minutes from the first task to the last check-in, $0.0233. The command does what was decided. Whether the graph can be followed is Mohamed's to say.
- **Step 6: an agent did fix its own lint error.** Tests' first try had three (I001); it was told, and its second try passed.
- **Finding: that fix is undone by the rest of the plan.** ruff sorts `scratch2.parsing` as somebody else's package until the file exists, so the lint check made Tests take out a blank line that ruff wants back once Backend and Stats have written the code. The finished branch has three lint errors, and nothing reports them: each task is only linted on the files it changed. Every red test of a new module will do this.
- **Finding: a lesson was drafted from it with a guessed cause** ("unsorted" imports, an "isort rule"), and offered as a shared practice.
- **The plan is merged** as 802a1f5 (105 tests). `main` is clean and every copy is gone.
- **Finding: a shared lesson can be accepted before anyone could read it.** Two were accepted into `lessons/`. The second ("Red test that passes at base proves nothing", drafted from Reviewer's foreseen check-in) appeared at 22:11:30.87, right after the first was accepted at 30.73, and was accepted at 32.56. The one-second pause of 22b doesn't stop that. Both draw the wrong conclusion, and Daedalus has no way to take a lesson back.
- **Both lessons are gone again.** Mohamed asked for it; Claude Code removed the two files from the shared vault by hand in git (943bd4f, 2026-12-27), since Daedalus can't.
- **Closed by Mohamed on 2026-12-27.** Not reported, so not known: 2, the file drop and the ten minutes without the terminal in 6, the real project in 7, and how the graph looked in 8.
- **Two web tests failed once in a full run that day**, with only this file changed: `test_a_real_run_and_its_check_in_reach_the_workspace` and `test_merging_on_the_page_settles_the_item_and_leaves_no_copies`. Alone they passed three times, and the next full run passed (2,123). The error wasn't kept; a time limit on a busy Mac is a guess.
- **Finding: a task expected to pass at once still costs a try.** Reviewer's test passed on try 1 and was called "proves nothing"; it took a second try to say so and reach the check-in the plan had foreseen.

### 2026-12-26 — Commit 22g: what the live check stopped on

- **A task starts whenever there's room for a call or two today**, not only when its whole budget fits. Commit 12's rule and 22.0's $1 cap together let only the first $1 task of a day start. The cap holds as before: every call is checked before it's sent. A task can now stop partway at the cap, and go on the next day.
- **So a try the cap cuts short isn't counted any more.** It was, which would have failed a task on its last try because the money ran out. Its edits wait, and the same try goes on.
- **"Followed" is said only once the work is finished**, and the tests' verdict never stands for the code's, beside Merge too.
- **Run and Resume are off, with why, while the cap would stop the plan at once.** The server refuses too.
- **Left for 23:** a plan's page lists every earlier decision about the same file, nine for `mathx.py`. A real project would have many more.

### 2026-12-27 — A faster test suite (asked for: 10 times; got: about 1.5 times)

- **From about 123 s to about 80 to 90 s**, 2,123 tests then and 2,135 now. No test was dropped, skipped or made to check less, but two time limits are measured differently (below).
- **Why not 10 times:** the eight cores are busy all the way through. 10 times means about 12 s, and the 1,725 quickest tests alone take 33 s. Most of the rest is real git in real repos: a plan run starts dozens of gits, at 5 to 40 ms each.
- **What helped, by CPU time** (744 s to about 455 s, without the sweeper's): test worlds built once per run instead of per test; one sweeper process that deletes them (20 ms a world alone, 75 ms with eight at it); the graph checkers' fake page and the page's own router; a database that's already made.
- **What didn't:** no flushing to disk, a folder Spotlight skips, more workers, a RAM disk (with and without file events). Measured, and not used, but for git's own flushing, which is off in tests.
- **The app gets some of it too.** Branches and HEAD are read from git's files (`core/gitrefs.py`), with git asked about anything unusual. Answers about two fixed commits, a commit's files and a note's frontmatter are kept. A joined copy is no longer pruned after git removed it, a finished try no longer asks for `git status` before a commit that looks for itself, and a line at rest isn't written out again every frame.
- **Two time limits are measured differently, not raised.** A press with 2,000 files is timed by the process's own CPU instead of the clock (the programs it starts are counted, as before). A frame's 8 ms may be measured three times.
- **`uv run pytest --quick`**, for while you work: about 1,720 of the tests, in about 32 s. The slow ones aren't listed anywhere by hand: a whole run writes down what each test took. It says what it left out, and the whole suite still runs before every commit.
- **A test's file is now written whole or not at all** (`write_raw`). It was emptied, then filled, so a running server could see an agent's note with nothing in it. That's very likely why `test_a_new_agent_shows_without_a_restart_and_a_wrong_one_says_why` failed once; that run's error wasn't kept.
- **Still open:** four tests fail now and then under full load, and the cause isn't known. Before these changes: `test_a_real_run_and_its_check_in_reach_the_workspace`, `test_merging_on_the_page_settles_the_item_and_leaves_no_copies` and `test_coder_mode_end_to_end`. While they were made: `test_do_it_commits_one_file_and_nothing_else[uv.lock-lock]`, twice. All four passed the last ten full runs.

### 2026-12-27 — Commit 23.0: what 22's live check found

- **Merge items list only decisions that matter.** Only decisions the plan was given are judged and shown. Not followed first, then followed, then one line that counts the "can't tell" ones. A decision tied to an earlier plan about the same file isn't given any more either.
- **Lessons can be taken back** (`/takeback`), where he kept them and later from "Lessons and practices you kept". Found on the way: ★ a kept lesson had never reached any agent. Only `practices/` was in the prompt. Now the lessons he kept follow the practices, at most 6,000 characters, and an agent at work looks again before each call.
- **No accept, merge or approve in a button's first second** (`static/careful.js`), and a button a list change moved starts its second again.
- **The import-order errors.** Cause, shown with the real ruff: a test that imports a module nobody has written yet passes, because ruff sorts the unknown name with outside packages. When the module exists, the same unchanged test gives I001, and the task that wrote the module never touched the test. Every file a plan changed is linted once more after its last task (`terminal/lastlint.py`), a fix goes to the agent whose task had the file, and what's left is beside Merge.
- **Role lint** catches a file pattern that can't match anything, and an empty `can_run` where a plan needs commands. scratch2's `README.md, docs/**` in one pattern is the first.
- **The orchestrator's summary goes old** with a merge, a "Bring up to date", a finished try, or a change to `main`'s code. The facts stand alone until it's rewritten.
- **Wasted calls:** the project's linter is refused in `run` for free, since lint runs by itself. A plan may mark a test `expect: pass` with a reason, and it's then said as "Not shown failing first".
- **The two web tests that failed once** had one cause. The server says "done" and "the list changed" in either order, and the tests read past the second and waited for another. Under load it failed in 2 of 2 runs. `agents_when` looks at the last one read first. Also found: a test that ran a plan without closing its server left an orchestrator's turn running, which wrote into the next test's records (`every_server_ends_with_its_test`); and two ids of one millisecond could sort the wrong way round, which could also have hidden a note's change from "not checked by you" (`queue.new_id`). Two more tests were wrong in the same way, and one was a real flaw: a test read a run's state before its check-in was there; another could stop the second task in the middle of a try; and the last look at the code style was kept by the project's name alone, so a second vault of that name was shown the first one's. After that the web suite passed 30 times out of 30, in a random order each time, with eight busy loops beside it (563 tests a run).
- Queue schema v19 (`plan_lints`).

### 2026-12-27 — Commit 23a: a clear graph

- **Nothing sits on anything.** Folders and files are round the edge, the agents share the middle, and each sits near the files its role covers. Places moved from the server (`app/layout.py`, gone) to `static/seats.js`, because whether two things touch depends on the stage's real size, which only the page knows.
- **Measured on the prototype's project, 20 folders and 104 files, at 15 sizes.** Before: with 6 agents, 18 overlaps at 7 of the sizes; with 10 agents, 64 overlaps, at every size. After: none in all 30, at least 18 px from any agent's circle to a file and 58 px between two circles. Ten agents are drawn at 0.55 to 0.8 of full size (0.43 to 1 before).
- **Files join through their folders.** At rest there's one faint line per pair of linked folders. Pointing at a file or a folder lights its real links with the names at both ends.
- Two agents too close made a line turn 33°, so agents now sit 108 px apart where there's room, then 82, then 58.

### 2026-12-27 — Commit 23b: the agents' cards

- **Three rows at most, and he decides how high.** A handle on the panel's top edge, remembered; the graph keeps 340 px.
- **A dot instead of words.** Green while something runs for that agent right now, red otherwise, none without a connection. "Working", "Idle" and "Lint: clean" are gone from the cards, and "Working on t1, try 2 of 4" is "t1, try 2 of 4".
- **Lint is on a card only as a problem.** The errors, Fix and Check now moved into the agent's window, since a card is one button now and can be 72 px high.
- **Pointing at a card shows its agent on the graph.** A card that's there isn't touched when another agent joins: before, all of them were made again, and the keyboard's focus was lost.

### 2026-12-27 — Commit 23c: adding an agent

- **"Add an agent" is on the graph, top left, and asks four things.** Until now it asked for a name, committed an empty note and opened it in Obsidian, where four things had to be right before the agent did any work.
- **Surprises come first:** an overlap with another agent, a folder with no files, no commands, or more agents than run at once. The server looks again on Add it, and refuses if something is new since he looked.
- **`/agent new` takes all of it now**, and no longer opens Obsidian. A name alone is refused: it could only make an agent that can't work.
- **The template has a first "How this agent works"**, since a role without one is invalid. A vault from before 23c gets the package's text for it.
- **A finding on the way:** the test for a wrong token first passed with the token check taken out. It connected without the full address, so the Host check had turned it away. It now asserts the code it's closed with.

### 2026-12-27 — Commit 23d: plain words

- **A plan's page and card say what gets added and by whom, in order.** Claude writes the words, the records give the order, the states and the cost. "Approve and start" is one press; tasks, files, tests and tries are under "More detail".
- **A decision says its kind, the question, why, and what each option gives and costs.** Failed plans, and finished ones that can't be merged, are items now, with "Have Claude change the plan".
- **`core/plain.py` catches garble**: paths, code, ids, Daedalus's own words, too many characters. One text goes back once with every reason; the second time it's worded from the records and labelled. It can't judge whether a sentence is true or clear.
- **His picks count.** One that changes the tasks starts nothing: his choices become decisions and the plan goes back to Claude (`/change`, `core/planning.py`).
- **The text itself is in `tests/web/test_plain_text.py`**, for him to read: a plan in ten states, a decision of every kind.
- Queue schema v20.

### 2026-12-27 — Commit 23e: the orchestrator and Claude write a plan together

- **`/plan <words>` starts it** (the page's own box comes in 23f). The orchestrator chooses what Claude needs, Daedalus starts Claude Code headless on Mohamed's own login, Claude asks what's unclear and hands a plan in, and the orchestrator looks at it, three rounds at most. What they couldn't settle is at the top of the plan. "Ask for changes" goes on in the same Claude session.
- **Claude gets six tools and nothing else**, over a connection made for one conversation. The start-up message is checked, not only the flags. Read once from the real `claude` 2.1.358, with the API's address pointing nowhere so it used nothing: exactly the six tools, only our connection, `apiKeySource: none`, model `claude-opus-5-6`. `tests/web/fake_claude.py` plays its part in the tests.
- **Every stop is a pause with an item** that says why, and only Try again goes on.
- Queue schema v21. New: `terminal/claude.py`, `app/planner.py`, `app/briefing.py`, `app/connection.py`, `app/looking.py`, `docs/spec/planning.md`.
- **Found on the way:** the `lint` tool in coder mode named a module that was never imported, so it always failed. Fixed, with a test.

### 2026-12-27 — Commit 23f: planning starts from the page

- **The Plans page starts with "What do you want to build?" and Plan it.** Asking the orchestrator does the same: its act `plan_it` takes only how many of Mohamed's messages it needs, so Claude gets those to the letter. A second press starts nothing.
- **The conversation shows there while it goes on**, one plain line per step and the full text one press away, from the records, so a reload changes nothing. "Planning with Claude" in the top bar leads to it.
- **Claude is on the graph while it plans and leaves when that ends**, with its files, its line to the orchestrator, and a window with each question and what came back.
- **Choosing what Claude sees by hand is gone:** the button, the choosing mode, the picker, saved sets, `/context`, and their code, routes and tests. The stored sets stay unread in the queue database. In the Claude app, `read_context` returns the orchestrator's briefing. Each plan's page lists what Claude was given, with the reason for each file.
- Gone: `app/picker.py`, `static/choose.js`. New: `static/talk.js`, `tests/web/test_planning_page.py`.
- **Found on the way:** a briefing didn't say when nobody had checked a note an agent wrote; now it does. An agent that joined while another page was open was drawn at no place. A test pressed Merge while the plan it had just approved was still starting, so it could fail when that took a moment; now it waits.

### 2026-12-27 — What 23's live check found first: agents cut off without a word

- **The finding.** Planning with Claude worked three times out of three. Then the tests agent failed all four tries of a step, writing nothing. In each, its last reply was 8,000 tokens of thinking: exactly the limit on one reply. Daedalus never looked at why a reply ended, so it recorded "no changes", and nobody was told, Mohamed, the orchestrator and Claude included.
- **Fixed.** A reply that was cut off is never taken for an answer. The turn goes on with four times the room, and if that's cut off too, it's said in the verdict, the log, the plan's page and `read_runs`, and the next try is told to write a small part first. The usual limit stays at 8,000, because every call reserves its worst case and a fix's whole budget is $0.05.
- **Also fixed:** lint asked for a `spec` on plans made from Mohamed's own words, which need none. Two approved plans in scratch2 got one added.
- The rest of the live check is still open.

### 2026-12-27 — What 23's live check found next: a check that was cut off, and a field nobody could type in

- **The plan went through.** Version 3 of the calculator, with the tests in two steps, finished with every step done on its first try: 148 tests, about four minutes, about $0.05 with the orchestrator's calls.
- **The first fix missed a call.** The orchestrator's check of a finished change against what was decided makes its own call. On the plan's biggest step it reached the limit thinking. The page said the answer couldn't be read, so nothing false was said, but nothing was checked. It's now asked once more with more room, and if that's cut off too, that's the reason given.
- **A drop card couldn't be answered.** The field for the branch's name shared a line with a long label, and was 30 pixels wide with no room for a letter. It has its own line now. The tests had only ever set its value, never measured it.
- **Also seen, not changed:** a plan's tests can all pass while a stated rule fails: `.5 + 1` gives 6 in the calculator, since nothing tried a leading dot. Obsidian rewrote two approved plan notes when they were opened, and those uncommitted changes blocked a merge. After Mohamed discarded version 1 on its page, the orchestrator still told him nothing had been removed.

### 2026-12-28 — Commit 23 live check: the results (Mohamed, with Claude Code reading the records)

- **It works from start to finish.** Four requests in his own words became four plans in scratch2. The calculator (its third version) and "Make the decimal point fix." ran and are merged; the first version was discarded, and the second failed on the cut-off replies above. `.5 + 1` gives 1.5 now.
- **Planning:** 1, 1, 1 and 3 rounds; 68, 105, 88 and 138 seconds; $0.007, $0.005, $0.005 and $0.021 for the orchestrator; no pauses. The fix took 3 minutes 20 seconds from the request to the merge, and about $0.03 of DeepSeek. The whole check cost about $0.14.
- **The files Claude was given** were enough for the fix. For the first plan it had to find 8 more itself, among them the existing command it took as a pattern.
- **Plain words:** 4 texts sent back with 5 problems, all of them the orchestrator's summaries; 1 field was made from the records. The ones in the log were only too long. None of Claude's plans were sent back for their wording.
- **A vague request became a question.** Nothing named "the decimal point fix", so which problem he meant was put to him as a choice, with the other likely one beside it.
- **Found, not fixed:**
  1. The orchestrator sent back a correct summary, saying it had the bug backwards, and that cost one of three rounds. Its second objection was a real gap that no test covered.
  2. What it says can be out of date: nothing was removed (he had just discarded it), "Nothing has been built yet" (an earlier version was finished).
  3. An uploaded file is saved under a name made from its title, and the orchestrator couldn't find it by the name he gave, though the note keeps that as `original_name`.
  4. Obsidian rewrites an approved plan note's frontmatter when it's opened, and the uncommitted change blocks the next merge.
  5. A saved decision's title is the start of its technical text, cut off. The plain question he answered would be a better one.
  6. Some planning steps say only "Read something more" or "Asked the orchestrator something".
  7. A worktree removed between two looks at it leaves a traceback in `ui.log` (`worktree.unmerged`, from `waiting.sync`).
- **Not seen for real yet:** more room after a cut-off reply. None has reached the limit since both fixes.
- **Not recorded:** his Claude usage for a plan, the sentences he had to read twice, how the page looked, whether the file was dropped with the mouse, ten minutes without the terminal, and the checkup on the project he wants to use for real.

### 2026-12-29 — Commit 24.0: only what's true right now

What 23's live check found about the orchestrator's words. Each cause was looked up in the records first.

- **"Version 1 hadn't been removed": old conversation text with nothing newer.** He discarded version 1 on its page at 04:18:00 UTC. The chat's call began at 04:18:28 and ran no tool. All it had was a card he had cancelled earlier, so nothing changed during the call; the new state just wasn't in the prompt.
- **"Nothing has been built yet": a fact missing from the prompt.** It's in the words for version 2's failed item, written by an event turn at 23:44. That turn is given its own plan only, and version 1 had been finished since 23:37.
- **Version 2's four tries were cut off, all four**: 8,000 tokens each, every one of them thinking. "18 tests across two files" wasn't why it failed.
- **Fixed with one piece, `app/standing.py`**: how every version of every plan stands, read before each call and put after the conversation; compared again before a reply counts; and shown under what it says about a plan.
- **Objections** need a quote from the plan and evidence, both looked up by the server. One without them is dropped and costs no round. Claude can answer one, and the same one never comes back: it goes to Mohamed.
- **Cut off twice** is now an item with what he asked. Nothing half-written is kept, and a step that ends this way says so first, on its card too.
- **Break records** are in `docs/breaks/` from now on. 23's was only in a temporary folder.
- **Decisions the prompt didn't specify:** what counts as a change is a plan's status, not how many of a running plan's parts are done, or a busy plan would have every reply written twice. Words are still streamed: the state is compared before the first one shows, and what's on screen goes if the plan moves later. The records' line is written when the message is, so an old message keeps the state it was about. An objection that doesn't hold can be put right once in the same turn before it's dropped. A round is used only by an objection that holds, so a plan that's fine at first look has used none. Two points count as the same on overlapping words of the plan. The extra room that a task's own budget can't cover is still left out rather than ending the task: only the daily cap stops it. "Ask it again" waits for a running plan, as other actions that start work do.

### 2026-12-29 — Commit 24a: "Got it", names and steps

- **"Got it"** is on every row of what was "For you to skim", now one card called "Handled for you", with one button for all of them. It's kept in the queue (v23), and only answers given without him and what he kept can be cleared.
- **Uploads.** `PROMPTING.md` was in the search results all along (its name is in the note's frontmatter): the orchestrator searched, got two hits, and neither said which one was his file. So the fix is that a hit says what it was uploaded as and comes first, and that the name alone opens it.
- **Decisions are called by his question**, with his answer as the first line. In scratch2, 5 existing ones have a question on record; `/titles` shows them, and `/titles save` writes them. One already was its question, and the other 13 have none on record, so they stay.
- **Planning steps** say what was read. ★ There was no index with a description of each file, so it's read from the top of the file itself. Steps from before this commit are worded by their folder when they're shown.
- **Decisions the prompt didn't specify:** the two lists became one, so one button can clear all of it. What he kept in the last ten minutes is still a card of its own, with "Got it" on it, and the button for all leaves it alone. A plan's page still shows every answer it was given, without "Got it". A lesson he cleared is cleared in every project, because the shared vault is in all of them. The file of a new decision is still named from the short title. A question that comes with its background keeps it in the title up to 160 characters; past that the title is the sentence that asks. Changing existing titles waits for his word (`/titles save`), because it writes in his vault. A description of one word is only the file's name again, so then the folder is named. "Asked the orchestrator something" went the same way.

### 2026-12-29 — Commit 24b: Obsidian, and removing a copy at the wrong moment

- **What Obsidian changes in a plan note**, from the real pair of 23's live check (`tests/core/from_obsidian/`): only its properties, never its text. Lists and tasks go from one line to one item a line, single quotes become double ones or none, and `created` loses its quotes, which makes it a date instead of a text. Read as values, everything is the same.
- ★ **Opening it isn't what does that.** `spread-command-six-agents-v2` was open in Obsidian too, with the same one-line lists, and wasn't touched. Both notes that were rewritten have one property more, `spec: "[[mathx-cli-spec]]"`, added at the end. So Obsidian most likely writes them all again when one is added or edited. That's read from the files, not tried on purpose; step 3 of the live check tries it.
- **So the merge compares what the note says.** The added `spec` is a real edit, and still blocks the merge: now it says so. In 23's live check that merge would have been held up all the same, with the reason in plain words. `daedalus.toml`, which had lost a blank line, isn't a note and blocks as before.
- **Removing a copy**: the traceback came from a look at a folder that went away between two lines. Both sides are safe now, and a removal that's refused is still an error.
- **Decisions the prompt didn't specify:** the comparison is for every note in `vault/`, not only plans. A property written twice counts as unreadable, because it says two things. A note he staged counts as changed, because git won't merge over it. A list in another order is a change; properties in another order aren't. `/wt drop` of a name nobody knows says there's no such copy, instead of an error, because it can't be told from one that's just gone.
- **Found, not fixed:** a removal that's refused halfway can leave a folder that git no longer lists. The next try then says it's still there, and the folder has to be deleted by hand.

### 2026-12-29 — Commit 24's live check

Mohamed did it and called it done. What follows is what the records show, so a step that left no trace says so.

- **"Got it":** one answer was cleared, Daedalus was started again 27 seconds later, and the clearing is still on record. Nothing shows whether he pressed the button for all.
- **Discard, then ask:** he turned down the first red outline plan. No question to the orchestrator about it is on record, so this isn't confirmed.
- **A plan while its note is open in Obsidian:** `keypad-red-outline` v1 ran and was merged (`7d8acf1`). Its note was never rewritten, and Obsidian's list of recent files doesn't have it, so this isn't confirmed either.
- **Still missing:** his Claude usage before and after a plan, and the checkup on the real project.
- **The plans:** two, with 1 round each; 3 objections raised, 0 dropped, all accepted by Claude. Planning took 137 and 209 seconds. DeepSeek cost $0.12 for the whole check.
- ★ **The out-of-date guard worked for real:** the plan was merged while the orchestrator was writing, its second try was out of date too, and he got the state from the records.
- **Found and fixed:** the orchestrator read the note of the plan he'd turned down, which never had one, and that was logged as an internal error. A note that isn't there is now said to be missing (`tools.open_note`).
- **A test that depended on the hour, fixed:** `test_a_tasks_own_budget_only_takes_the_extra_room_away` (24.0) failed during DeepSeek's peak hours, when prices double. It fixes the price now, and runs at both.
- **Five decisions in scratch2 got the question he answered as their title**, with his yes, as one commit there (`7906093`).

### 2026-12-29 — Commit 25.0: the version actions

A short list of safe things that can be done to the project itself, carried out by the server: add, take out, set aside and pick up, try, go back, a separate copy, send to GitHub, tidy up. No model writes or runs a git command. The contract is in [versions.md](docs/spec/versions.md), and `/version`, `/finished` and `/start` are the commands until the page is there (25b).

- **One path into `main`.** Every plan and fix goes in through `terminal/versions.py`: put together beside the project, the whole suite run on exactly that, and `main` moved forward to exactly that.
- **Finished work is added by itself**, by his standing instruction, with every condition checked. It's on for every project. ★ What was finished before this commit first ran waits for his word.
- **Changed for him:**
  - ★ The whole suite now always has to pass on what goes in, also when `main` hasn't moved, and also for an unfinished plan he says yes to. The same code isn't run twice. A project whose own tests already fail takes in only work that makes them pass, lint fixes included.
  - An unsaved edit stops a merge only when it's in a file the merge changes, or in `uv.lock` or `daedalus.toml`. Any unsaved edit used to stop it.
- **Decisions the prompt didn't specify:**
  - Going back and taking out leave `vault/` as it is: notes and decisions aren't undone with the code. Notes that were changed in a copy of his aren't added, and he's told.
  - Code the project had before isn't tested again when it goes back to it.
  - What else would have to come out is found by the files the failing tests and changes share, then tried again, up to 3 times.
  - His copies are in `~/daedalus/copies/<project>/`, where he can find them.
  - How the project starts is kept in the state folder, not in `daedalus.toml`, so no plan can change it. Trying a web page needs `allow_localhost`; the checkup says so instead of turning it on.
  - Fixes are added by the standing setting too.
  - A key anywhere in the history that would be sent stops it, also one that was taken out later. The refusal can't be overridden from here.
  - `/wt merge` of a worktree he made himself is still a plain merge.
- **Tests:** 2,526 by default (2,452 before), 142 JS, 21 live sandbox (19 before). New: `test_versions.py`, `test_versioning.py`, `test_sending.py`, and two live ones that try a page in the real sandbox. Most tests run with the switch on "ask"; the ones about the start setting are marked `as_shipped`.
- **Breaks:** 27, each red on its own test, in [docs/breaks/commit-25.txt](docs/breaks/commit-25.txt).

### 2026-12-29 — Commit 25a: the version control agent

An agent of its own for what's in the project, on a Versions page. He says what he wants in his own words; it does it, asks, or passes it to the orchestrator. The contract is in [versions.md](docs/spec/versions.md).

- **Merge items left Decisions.** What was added is told on the Versions page and is a row in "Handled for you", with Take it out and Got it. What needs him is on the Versions page, with a number beside the link. Waiting merge items moved there.
- **A clash is settled without him first:** it asks the orchestrator how the two fit, then the plan's agents settle it, by themselves, once. That changes 22c's rule that only his click starts it.
- **Understanding takes two calls, on purpose.** The first sees only his words, so nothing in a plan, a note or a file can ask for an action. The second only picks numbers from a list. If his words don't name the thing, he's asked first: the real model had taken out the first screen for "get rid of the weather widget".
- **Decisions the prompt didn't specify:**
  - Its budget is $0.10 a day, inside the daily cap (`version_control_budget`).
  - His switch for finished work moves only when he moves it, never by words.
  - How the project starts is kept only if the line is in his message, letter for letter.
  - The orchestrator's answer sets the order of two finished things, and nothing else.
  - What was finished before this was here is one message, and waits for his word.
  - The conversation is kept with the project, in the state folder's queue (schema 25).
  - Its role note shows as a file on the graph, like every other role note. The agent itself doesn't.
  - The plan's page still has its own Merge button; 25d gives it plain words.
- **The recorded requests:** 37 in everyday words. The real model was asked three times, not once, while the prompts were made better: 27 of 35 (some of the eight were the test's own fault: requests weren't kept apart), 36 of 37, then 37 of 37. ★ The last score is on requests the prompts were tuned on, so his own words may do worse. A round costs about $0.012.
- **Tests:** 2,596 by default, 148 JS, 21 live sandbox. New: `test_version_control.py`, `test_version_requests.py`, `versions.test.mjs`.
- **Breaks:** 22 more, each red on its own test, in [docs/breaks/commit-25.txt](docs/breaks/commit-25.txt).

### 2026-12-29 — Commit 25b: the Versions page

The project drawn as a tree, from its real history: the thick line is the project, each plan a line that leaves it and comes back when it's added. What he picks shows below it, and the conversation is on the right. The contract is in [versions.md](docs/spec/versions.md).

- **The layout gives way sideways, never by dropping a name.** It places the newest lines nearest the project, and widens a gap when a line further out would cross a name.
- **"It works together with everything" is only said of code that was tested as it is now.** One newer commit, by hand too, and it's gone.
- **Changed for him:** the first page is called Overview in the top bar. The watcher looks every second instead of every two, so that what's done by hand shows in time.
- **Decisions the prompt didn't specify:**
  - Saved notes are small points on the tree, so that nothing is left out.
  - Finished work with a problem is Stuck, not Ready to add. One that's on its way in by itself is Final checks.
  - A plan paused by today's money or an interruption is still Being built, and the panel says it's paused.
  - A name longer than 230 px is cut on the tree and whole below it.
  - The list for screen readers is there for everyone, closed.
- **Looked at in Chrome** on a throwaway project, at 1,440 px (by zooming out) and 878 px: the tree, the panel, adding, the animation, the arrow keys. 400 px was only measured by the test that draws it.
- **Tests:** 2,618 by default, 151 JS, 21 live sandbox. New: `test_version_tree.py`, `tree_check.mjs`.
- **Breaks:** 12 more in [docs/breaks/commit-25.txt](docs/breaks/commit-25.txt).

### 2026-12-29 — Commit 25c: decisions side by side

What he has to choose is two or three options beside each other, with what he gets, what he gives up and how much extra work each is. What's only about the way of working doesn't reach him any more. The contract is in [plain.md](docs/spec/plain.md) and [agents.md](docs/spec/agents.md).

- **A question under a decision gets an answer, and the decision stays open.** Rules read his words first. A model is only asked about what they can't tell, and it can never close a decision by itself.
- **The server works out "Extra work"** from what the option's writer lists: which files, and how much money.
- **A stuck part goes on in smaller pieces or with more tries, by itself**, as a new version of the plan that the server compares with the one he approved. At most twice, then he's asked. What was finished isn't done again.
- **"More detail" is gone from decisions, stuck plans and check-ins.** What it held is on the plan's page and in the activity history. Lint, the daily cap, lessons and paused planning keep it, because he needs what's there.
- **Decisions the prompt didn't specify:**
  - Words that could be an answer or a doubt ("maybe the first one", "ok") are asked about, with a button that saves them.
  - Up to six options may be written. He sees three, and is told about the others.
  - "Have Claude change the plan" is a button under the options for a stuck plan, not an option.
  - "Choose this" also lets a plan go on that waited only for this. There's no "Only answer" any more.
  - What a suggestion rests on is named when it isn't a note that opens, a file too.
  - What the stuck part has cost already counts against its budget. With nothing left, he's asked.
  - A plan's version made this way says on its page that it goes on another way, never that he approved it. Its pieces show as "piece 1 of 2".
  - After his Stop, nothing starts by itself but what he answers.
  - A check-in that a plan scheduled still comes to him, even when it's only about the way of working.
- **Not tried yet:** the real model on his words under a decision. The tests use a scripted one.
- **Looked at in Chrome** on a throwaway project: three options side by side in the window (made as wide as on a 1,440 px screen by hand), under each other at 960 px, a question and its answer, the switch, and a choice in a plan. That's where a raw reply of the model showed up in Activity; it's fixed, with a test.
- Queue schema v26 (`reworks`, `item_talk`).
- **Tests:** 2,696 by default, 152 JS, 21 live sandbox. New: `test_compare.py`, `test_rework.py`.
- **Breaks:** 20 more in [docs/breaks/commit-25.txt](docs/breaks/commit-25.txt).

### 2026-12-29 — Commit 25d: the strip, plain windows, and everyday words

Above the graph there's a strip that says what needs him. An agent's window starts with what it's doing now, and no page he reads has a technical word. The contract is in [workspace.md](docs/spec/workspace.md) and [plain.md](docs/spec/plain.md). Every sentence before and after is in [docs/words-commit-25.md](docs/words-commit-25.md): 114 of them.

- **The strip** is made from the records, without a model: at most five blocks, then how many more, then "Handled for you". Pressing one opens exactly what it's about.
- **An agent's window:** one sentence, the last five things, and "Every step" closed below with everything as before.
- **The orchestrator's conversation** uses the same words. A reply with a technical one is asked for again, once; then the server changes the word. He gets the technical version when he uses such a word or asks for it.
- **Fixed on the way:** between the end of a run that got stuck and the orchestrator's turn he could be asked for a moment, though it was about to be handled. And on Versions, the list was drawn over the last lines of the panel (from 25b, seen in Chrome).
- **Decisions the prompt didn't specify:**
  - With nothing running and nothing waiting, plans added in the last day stay as blocks. Without any, it's one small line.
  - Plans set aside, taken out or turned down aren't on the strip.
  - What waits and belongs to no plan is "Something else". "2 more" leads to Plans. Blocks scroll sideways when they don't fit.
  - A block whose item was settled a moment ago opens nothing, and never another one.
  - The same thing several times in a row is one of the five. "Every step" opens by itself only when he comes from a plan's page for one try. The orchestrator's window has no list of five.
  - More than his list is kept off the pages: lint, suite, iteration, precedent, proposal, preflight and exit codes too. "Tests" stays.
  - A slash command he types answers in its exact technical words. The same action from a button answers plainly.
  - The checkup keeps file names, and the one line he'd have to type (`lint = "ruff check"`).
- **Not tried yet:** the real model on the new instruction to use everyday words. The tests use a scripted one.
- **Looked at in Chrome** on a throwaway project: the strip with blocks (68 px, 73 with a scrollbar) and quiet (30 px), both kinds of window, the plan's page, Plans and Versions. No errors in the console.
- **Tests:** 2,794 by default, 157 JS, 21 live sandbox. New: `test_strip.py`, `test_agent_windows.py`, `test_everyday_words.py`. The graph is measured at 45 sizes: the 15 from commit 23, each without the strip, with the small one and with the whole one.
- **Breaks:** 21 more in [docs/breaks/commit-25.txt](docs/breaks/commit-25.txt).

### 2026-12-29 — Commit 25's live check and edge tests (Claude Code)

The live check ran on `scratch2` in Chrome, the edge tests on throwaway copies of it with their own records. Nothing of Mohamed's was changed. It cost about $0.10 at DeepSeek.

- **What held:** a hard kill at every step of building, adding and taking out lost nothing. Approving or sending twice did it once. Unsaved edits were never overwritten. Clashes and broken work stayed out. Harmful start lines and HTML in names did nothing. A decision answered in his own words was built exactly. A second tab was read-only. Typos, Spanish, Arabic and French were understood.
- **What didn't:** 27 faults, 8 from the live check and 19 from the edge tests, fixed in 25e.
- **Not tested:** the real GitHub (only a folder standing in for it), "Ask for changes" with the real Claude, reaching the daily cap, an empty project, switching projects while something runs, a kill during a send, and screen readers.

### 2026-12-29 — Commit 25e: what the live check and the edge tests found

All 27 are fixed. The contract is in [versions.md](docs/spec/versions.md), [plain.md](docs/spec/plain.md), [workspace.md](docs/spec/workspace.md) and [agents.md](docs/spec/agents.md).

- **His words.** A question no longer closes a decision. "Everything except", "if", "later", "yes, but" and what somebody else says are looked for in his words beside the model, and he's asked. "Undo the map" undoes the map. Several plans are set aside or picked up only after a yes. What he names is what he hears about, how it stands and what can be done.
- **Leaving a stuck plan** sets it aside. It used to start Claude, from his words and from an option that said nothing more would be spent.
- **Keys.** Work with one waits for his word before it goes in, since it can't be taken out of the older versions. He can say that one isn't real or no longer works, about exactly that content; sending is asked after that. More kinds are found: in an address, in settings files without quotes, Amazon's secret keys, test keys, sign-in keys, UTF-16 files.
- **His copies** can be removed, with what he did in them kept, and brought back.
- **Trying** says why something didn't start. Whether it may open a page is asked once, for what he tries only.
- **What's said.** Work that's out is never "In your project". An event in the orchestrator's window has a plain sentence of its own and says who really added the work. Answers know who added what, how it was checked, what it cost and why a plan stopped. No ids or folders in the orchestrator's answers. The garbled titles, "About less than a minute" and "Something isn't right yet" on finished work are gone.
- **Speed:** adding back 1,000 files took 39 s, with three git calls a file. Now git is asked once per commit. 1,000 files took 0.7 s here, with the project's tests played. The test counts calls (under 60 for 120 files).
- **Decisions the request didn't specify:**
  - Leaving a stuck plan means setting aside, never discarding, whatever word he uses.
  - His standing setting never adds work with something like a key in it.
  - `pages` is a setting of its own, so `daedalus.toml` and the agents' commands stay as they were.
  - A file's name stays in the orchestrator's answers, and the folders before it go. That changes 25d, where the whole path stayed.
  - No button stands out when he's asked which one he means, or about removing a copy or a key.
- **Still open, small:** a stopped plan can be hidden under "2 more" on the strip and isn't in "waiting for you"; after a restart an open tab says "Disconnected" with a "Take over" that does nothing; the Ask button floats up after a double click; the conversation isn't at its end after a resize; "put everything in" would add a copy too, when that's the only one ready; three things named with commas are asked about instead of taken together. The key search can still miss a key.
- **The real model** was asked again: 56 of 56 requests came to what he meant, 19 of them new. The first time it was 48 of 56: two were a fault in matching names, fixed, and six were how the test wrote its expectation or two things named at once, which is now understood.
- **Looked at in Chrome** on a throwaway copy: "Now" stays in view when the page gets narrower, and stays put when he scrolled away. Removing a copy, "get rid of the triple command if it's still stuck" and "who added the last thing and what did it cost?" with the real model.
- **Tests:** 2,920 by default, 159 JS, 22 live sandbox. New: `test_his_words.py`, `test_version_words.py`, `test_said_plainly.py`, `test_keys_and_copies.py`.
- **Breaks:** 39 more in [docs/breaks/commit-25.txt](docs/breaks/commit-25.txt).

### 2026-12-29 — Commit 26.0: nothing that needs him can be missed, and the daily cap is proven

The first of four commits that get Daedalus ready for the first real project.

- **The strip** folds away only what needs nothing. A stopped plan is always there and counted.
- **"Put everything in"** leaves his own copy out and says so. Three names with commas are three things and one question.
- **The daily cap** was tested with six agents, two projects, a restart, and midnight on a day of 23 and of 25 hours. It held. **One fault:** version control's budget for a day, and the one for talking about decisions, started again at midnight in UTC, not his. Planning that the cap paused had a message of its own beside the cap's; now there is one.
- **At midnight** nothing starts by itself. That was so, and stays: the message changes to "can go on now", with a button.
- **Sending** was tested against a bare repository here: closed before, during and after, a refused login, and a cut line. It used to say "not sent" for one that had arrived. Now GitHub is asked, and when it doesn't answer he hears that nobody knows yet.
- **Switching projects while something runs** was refused before. Now each project has a room of its own ([browser.md](docs/spec/browser.md)).
- **Small faults:** Take over after a restart, the Ask button after a double-click, the conversation's end after a resize.
- **The 14 new requests** (Part G), once, on the code as it was, with the real model: **9 of 14**. $0.008. Nobody tuned on them. The five misses changed nothing:

  | He types | It should | It did |
  |---|---|---|
  | get rid of whatever you just did | take out the last addition | asked what to undo, offering just that one |
  | actually put that back | add it again | asked which of two |
  | dont add anything else today | ask, or turn the switch | "I hadn't asked you anything just now" |
  | bring it back to how it was before the login stuff | ask once, naming what comes out | asked which moment |
  | put it online | ask: GitHub, or a site | asked only about GitHub |

- **Owed from 25's report.** SHAs: 25.0 `232f02a`, 25a `01e80ce`, 25b `336d70f`, 25c `7f521e3`, 25d `760784c`, 25e `c60f82f`. The records show no part of its live check done by Mohamed. One piece of work was added without asking, "Add a double command" in scratch2 (`30835ba`): the whole suite had passed on the same code, only its own files were touched, no decision was left out and nothing clashed. No question was only about the way of working.
- **Owed from 24's.** "Version 1 hadn't been removed" came from the old conversation, with nothing newer beside it; "Nothing has been built yet" from an event that was given only its own plan. `app/standing.py` ended both. Version 2's four empty tries were all cut-off replies: 8,000 tokens each, all of them thinking.
- **Decisions the request didn't specify:** the menu also looks at projects that aren't open, once a minute; an action from a page of another project is refused, not carried over; after a cut line GitHub is asked twice, 3 seconds apart; "add it" with only his copy there is asked about.
- **Tests:** 2,975 by default, 167 JS, 22 live sandbox. New: `test_daily_cap.py`, `test_sending_cut.py`, `test_switching.py`, `api.test.mjs`.
- **Breaks:** [docs/breaks/commit-26.txt](docs/breaks/commit-26.txt).

### 2026-12-29 — Commit 26a: a page can be tested, linted and started

Daedalus could only check Python. Mohamed hasn't chosen how his page is built, so this supports web projects in general and chooses nothing.

- **Checks belong to the project** ([sandbox.md](docs/spec/sandbox.md)): pytest and the linter as before, any other a `[[check]]` in `daedalus.toml`. A test check has to name its tests, by JUnit XML. What a report says is put in pytest's form, so the rules about tests are the same ones. A test file that can't be loaded never counts as failing first.
- **Packages** are in the plan, in plain words, and approving it allows them. Daedalus installs them outside the agents' sandbox with install scripts off, once for every copy, read only. One that turns up later (`need_package`), or one that wants to run a program of its own, is a question for him.
- **Starting it:** `npm start` and the like, a server and a page together, ended together. With no start line yet, the project's own is offered.
- **Work that's added** says what no check looked at and that nobody could judge how it looks, with "See it".
- **The graph** shows imports between scripts, and what a page and a style use.
- **What assumed a project has Python:** the checkup (lock, pytest, tests), the environment (always from `uv.lock`), and a goal's settings, read before the plan's own existed.
- **Found on the way:** a plan's `packages` and `checks` were checked and then left out of its note; a passing web test beside a failing one in the same file counted as failing; Daedalus's own lock commit counted as work outside the plan; an agent's `.npmrc` could have said where a package comes from; a `node_modules` he made himself in a copy would have been removed. All fixed, each with a test.
- **Known limits:** npm only, no pnpm or yarn; ESLint is the only page linter; whether a web test checks less is counted over its file; two parts of a plan that both add a package at the same time can clash in the lock; Python's own imports still aren't drawn.
- **Decisions the request didn't specify:** a web test file is `*.test.*` or `*.spec.*`, and a new project's Tests agent may write those anywhere (an existing one's note is his to change); a missing import in a web test isn't "failing first" either; package programs he allows run without a network; optional packages' programs are never asked about; every agent that works may run the project's test checks; a task's tests are all Python or all web; a page's linter doesn't run in his own checkout.
- **Tests:** 3,063 by default, 168 JS, 34 live sandbox. New: `computer.py` (a computer with uv, Node and npm, without any of them), `test_web_work.py`, `test_checks.py`, `test_packages.py`, `test_live_web.py`.
- **Breaks:** [docs/breaks/commit-26.txt](docs/breaks/commit-26.txt).

### 2026-12-29 — Commit 26b: a project can start from nothing

- **"New project"** in the project menu: a name, a place and his idea, typed, pasted or dropped in. It says what will be made, makes it, and opens it ([workspace.md](docs/spec/workspace.md), [terminal.md](docs/spec/terminal.md)). No framework, no example code, no package.
- **All of it or none.** It's made beside the place he chose and moved there in one step, so a folder with anything in it, a hidden file too, is never touched, and a project that failed is never in the menu.
- **His idea** is `Your idea.md`, byte for byte as he wrote it. Who may change it, and what follows from it, is commit 26c.
- **What assumed that a project already had files:** the checkup called it passed (✓) that there was nothing to test, spoke of pytest where there's no Python, and said the agents' files were missing; a plan had to say what it leaves as it is; Claude's briefing didn't say there was nothing to read; lint read his idea as a note of an agent's. With 26a: the checkup's lock and commands, the environment, and a goal's settings. What was fine already: approving, running and adding a first plan in Python, on the web, and with both, and a plan from his own words with no note to link (23e).
- **Decisions the request didn't specify:** the folder's name is made from what he types ("My Atlas" is `My-Atlas`); a project isn't made inside another one; a name that differs from another project's only in its capitals is taken; the idea can be left out and written later; the Frontend agent owns `web/**` and every `.html` and `.css`, and runs nothing but the project's own checks; an agent's card can still only set Daedalus up in a project that's there, never start one from nothing.
- **Tests:** 3,120 by default, 172 JS, 34 live sandbox. New: `test_beginning.py`, `test_first_plan.py`, `test_new_project.py`, `newproject.test.mjs`.
- **Breaks:** [docs/breaks/commit-26.txt](docs/breaks/commit-26.txt).

### 2026-12-29 — Commit 26c: his idea is the rule

- **His idea** is the first card on the Plans page, to the letter, and only he writes it. Under it is a quiet list of what's still open, each with its line. He can answer any of them; none is asked before a plan needs it.
- **Each line a plan adds says where it comes from**, with a quote the server looks up. What has no source is a choice of his. What he didn't ask for is one closed line at the end.
- **Nothing is selected in advance any more**, in any project. This replaces the preselected choice of 23d and 25c.
- **Placeholders:** an agent names what stands in for something he hasn't decided. He's told when the work is added, and it stays on the list.
- The rules, and what the quote check can't prove: [idea.md](docs/spec/idea.md). The queue is at v28 (two tables added).
- **Decisions the request didn't specify:**
  - What a person would notice has a category of its own, `product`, for plans only. The agents keep their four, so no live vault's `AGENTS.md` had to change.
  - A line without a source goes back to Claude once. If it comes back the same, the server makes the choice: keep it, or leave it out.
  - What Claude calls "nobody would notice" is its claim. It's listed, not checked.
  - A quote from a line that's still open counts only when the plan puts that question to him too.
  - The list is made again after a save, 15 quiet seconds after an edit in Obsidian, or when a decision changes: at most 40 questions, on a daily budget of its own. A look that failed isn't tried again by itself.
  - His answer to an open question becomes an accepted decision.
  - A choice with one option has to be pressed too. A card in the chat can't approve a plan with choices, and `queue_cli` needs `--pick`.
  - A quote may differ in spacing, capitals and curly quotes only, and needs two words and eight characters.
  - A placeholder leaves the list when its work is taken out, and comes back with it.
  - Plans from before 26c don't have "Where this comes from".
- **On a real idea of his, once, with the real model** ($0.0108): of ten questions from an agent, nine were answered as he'd want and one half. Every settled answer had a quote that was there. Two add a sentence beyond the quote, which the check can't judge. Nothing was tuned on this. The idea and the answers aren't in this repo.
- **Looked at** in a real browser on a throwaway project, wide and narrow. It only drew: nothing was planned or run in it.
- **Tests:** 3,191 by default, 177 JS, 34 live sandbox. New: `test_idea.py`, `test_his_idea.py`, `test_placeholders.py`, `idea.test.mjs`.
- **Breaks:** 20, all red on their own assertion and restored: [docs/breaks/commit-26.txt](docs/breaks/commit-26.txt).
- **Not done here:** the live check (Part F). It's Mohamed's.

### 2026-12-30 — Before the repo is shown to people

- **His prototype and "From Mohamed" stay.** They were taken out for an hour, then he said they're fine.
- **The five commits from 26.0 to the README's last change were made again, on his word,** without some private text. Their dates and messages are the same. That needed a forced push, as an exception he made; the rule against it stands.
- **The commits' address** is GitHub's private one from here on.

### 2026-12-30 — Somebody else can run it

- **What a stranger ran into:** nothing made the settings, the project list or the shared vault, so every command stopped at "registry file not found". Without a DeepSeek key the page never opened. Claude missing or signed out was only said once planning had started. And a new shared vault had a mistake in its notes (`types.json`) that only they could put right.
- **`daedalus new <name> [folder]`** starts a project from the terminal, and the first one makes the project list and the shared vault too. It never changes one that's there (`core/firsttime.py`).
- **The page opens without a key and without Claude,** and says what's missing before anything else: on the strip, and first in Setup (`app/ready.py`). Every call is refused before it's sent. A key added later is used without starting again.
- **`DAEDALUS_HOME`** keeps a second Daedalus apart from the first (`places.py`). The demo uses it.
- **`tests/test_readme.py` runs the README's own commands** in a clean clone with an empty home folder, looks for every link and picture, and fails while anything is left to write.
- **Moved or removed:** `SPEC.md` is `docs/short-version.md`, word for word. `config/vaults.example.toml` went, since `daedalus new` makes the real one, and so did `scripts/smoke_read.py`, a leftover from commit 2 that read his scratch project.
- 17 guards broken, each red ([docs/breaks/ready-for-github.txt](docs/breaks/ready-for-github.txt)).

### 2026-12-30 — A demo to record

- **`scripts/demo`** makes a trip planner for a made-up city: 26 Python files in seven folders, 27 tests, six agents and a few notes. It has its own folder, settings, records and shared vault, so his projects aren't in the menu. Run again, it starts from the same point. ★ It holds no activity: what a recording shows has to come from a real run. ★ It only empties a folder it made, and today's spending stays, so starting over is no way round the daily cap.
- **`scripts/record`** opens it in a Chrome window of its own, 1440x900 and dark, with a new profile and no address bar, because the address holds the page's token. The token isn't printed either.
- **Tested from the request to a saved trip that opens** (`tests/web/test_demo.py`, one of the sandbox tests): the real server, plan, sandbox and project, with a DeepSeek and a Claude that are made up. Five agents, eight tasks, three at work at once, one question between agents, one choice of his.
- **Homebrew's Python (3.14) didn't start in the sandbox.** It asks where its environment really is, folder by folder, and wasn't told about the folders above it. Only their names may be read now. His own computer uses another Python, so it never showed here.
- **Ctrl-C ends the page quietly.** It printed a long error with his folders in it.
- 15 guards broken, each red (the same file).

### 2026-12-30 — The first rehearsal, and why planning took so long

- **What it took:** 6 min 43 s to plan and 4 min 8 s to build, for $0.10. Everything it built went in, with no failure. He found the wait before there was a plan far too long.
- **Where the time went:** Claude asked five questions and wrote the plan three times. Each time it was sent back cost about 100 s, half for the orchestrator's look and half for writing it again.
- **Why: the demo's own notes.** They were meant to leave him one choice and left six. The one real question was in a note Claude wasn't given, so the orchestrator answered it from a decision that doesn't settle it, and then sent the plan back for that.
- **Now** the small things (a button's words, a list's heading, what shows after a press, how many are kept) are settled by the demo's decisions, and the open question is said in one of them, because Claude always gets those. ★ How long it takes now isn't known until the next real run.
- **Seen:** when parts are done at the same moment, the orchestrator checks them against the decisions one after another. Here the last part waited a minute for that. Changed next, on his word.
- 3 guards broken, each red (the same file).

### 2026-12-30 — Parts that finish together are checked together

- **The orchestrator checks several finished parts at once** (`Lane.check`). Before, each waited for the one ahead, and so did the parts that build on them. In his rehearsal that was a minute for three parts, where the longest check took 27 s.
- **Only these checks:** they have no tools and change nothing. ★ Turns in which it acts are still one at a time and never beside a check. One that waits goes before any check that hasn't started, so an agent's question isn't held up by a row of them. Mohamed's message waits for no check any more.
- ★ **What a check only holds back isn't spent.** Each call reserves the most it could cost, so two at once could make the budget look used up for the rest of the plan. One that's refused is asked again with nothing beside it, and only that answer counts.
- 9 guards broken, each red (the same file).

### 2026-12-30 — The second rehearsal, and a second look at a plan

- **What it took:** 7 min 4 s to plan (6 min 43 s before) and 3 min 39 s to build (4 min 7 s before), for $0.17 at peak prices. One choice for him, not six. ★ Settling the demo's small things didn't make planning faster: the plan was still sent back twice, for gaps in its tests.
- **The orchestrator's three looks took 3 min 7 s of it.** Each went through the whole plan and the code again.
- **Now, on his word, a later look is at two things:** what it said before, and what Claude changed since. Everything is looked at again when his words, his idea, a decision or a file Claude has changed in between.
- ★ **What it finds only then in words it had before doesn't send the plan back by itself.** It isn't kept quiet either: it's at the top of the plan as still open. The second rehearsal's last round came from one like that.
- **The price, which he accepted:** what the first look overlooks may not be found by a later one. ★ How much time it saves isn't known until the next real run.
- 9 guards broken, each red ([docs/breaks/ready-for-github.txt](docs/breaks/ready-for-github.txt)).

### 2026-12-31 — The README's layout

- **His edits on GitHub are merged,** and his words are as he wrote them. What he can do with it is a list, there's a line between the screenshots, and a License section links to `LICENSE` and the font's own licence.
- **`tests/test_readme.py` finds "Run it" in capitals or not,** since he renamed it "Run It".

## Key decisions

- ★ **What a person using the project would notice is his to decide, and nothing is chosen for him in advance** (commit 26c). A quote shows where a line comes from; without one it's a choice, never a refusal that hides it.
- ★ **A report by test name is put in pytest's own form** (commit 26a), so there's one set of rules about tests and not one for each tool.
- ★ **A project's room never changes its project** (commit 26.0). Checking the project at every step would leave one forgotten place where A's work lands in B.
- ★ **A reply that was cut off isn't an answer, and more room is given only after one was** (after 23). Raising the limit for every call would make each one reserve four times as much, and stop small budgets early.
- ★ **The page decides places, since only it knows the stage's size** (commit 23a). The server says what each agent is for; the same input always gives the same places. (17b had the server decide.)
- ★ **A test may say it passes from the start, and then that's said wherever the plan is** (commit 23.0). The default stays "fails first".
- ★ **What agents are given is looked at before every call, not once per conversation** (commit 23.0): taking a lesson back has to work on an agent already at work.
- ★ **The daily cap is held by checking each call, not by keeping a task's whole budget free** (commit 22g).
- ★ **A line never passes through an agent; everything else about a line gives way to that** (commit 22f): length, crossings, and how straight it is. Agents stay where they are.
- ★ **A kept answer is keyed by what it depends on** (commit 22d): git's index, a file's own stamp and its folder's real path. The policy still decides; it's asked again whenever one of them changes.
- ★ **An agent may settle a conflict, never merge it** (commit 22c): the result stays on the plan's branch, with both sides shown, until Mohamed presses Merge.
- ★ **What he presses is what's saved, and only once** (commit 22b): options are whole answers, the next card waits a second, and nothing that spends money hides behind an answer.
- ★ **"Clean", "ready", "done" and "nothing to do" are said only when they were checked** (commit 22a). Whether a decision was followed is the orchestrator's judgement, labelled as one: it costs an agent one try at most and never blocks a merge.
- ★ **Agents write working notes without a click; what decides, accepts or merges stays Mohamed's** (commit 19c). A free write takes every step an approved one does, is marked unchecked, and can be undone.
- ★ **The orchestrator answers only from what's accepted, and a question reaches Mohamed whatever happens to it** (commit 19b).
- ★ **Agents' work meets on the plan's branch, checked together, one at a time; only Mohamed's click takes it to main** (commit 18c).
- ★ **The workspace draws and decides nothing** (commit 17b): positions come from one module, sentences from `describe.py`, and every act goes through the cards, prompts and commands that already existed. Only the orchestrator takes a message, checked on the server.
- ★ **The activity feed is recorded at the core, says who from context, and never stops an agent** (commit 17a). It holds no file contents and no absolute paths.
- ★ **One command layer, two front ends** (commit 14a). Every slash command is registered once in `daedalus.app.commands` and reaches a screen only through `emit`, `confirm` and `stream`; the REPL and the browser dispatch through the same registry, and a parity test fails if either accepts a command the other doesn't.
- ★ **Panels change nothing themselves** (commit 14b): every panel action is a slash command through the one registry, and the approval tick is checked on the server.
- ★ **The browser server trusts nothing it didn't hand out** (commit 14a): loopback only, a per-launch token, exact Host and Origin, a strict CSP with no CORS, and model output rendered to safe HTML on the server.
- ★ **Context sets are a soft boundary, and the server keeps the record.** Claude may read past the set, but every outside read needs a reason, every read is logged by daedalus-mcp (never reported by Claude), and the budget warns rather than blocks. `context_used` and the read-before-plan rule rest on that log.
- ★ **Secrets are a policy rule (8), not a set feature:** every Claude-facing read is refused, and the listing tools hide what can't be read.
- ★ **Since v8, a status is a reference row and a migration only adds:** v9 (context tables) is the first under that rule, tested to change no existing table's DDL.
- ★ **No unapproved plan touches the vault.** Plans are validated in full and held in the queue (Op.WRITE_PLAN into `plans/`); the generic `apply` refuses them, so approval (`approve_plan`) always writes the plan and its new decisions together.
- ★ **Approval makes precedent, so it's explicit:** Mohamed sees the decisions again and types `y`; non-interactive paths need `--accept-decisions`; `/end` never approves a plan. The plan and every new decision land in one commit, re-validated at approval, or nothing lands.
- **New decisions look hand-written:** filled from the vault's own `templates/decision.md`, `category` as an extra frontmatter key (unknown keys are allowed, so no schema change), stems unique across everything the link resolver sees.
- ★ **Plan run state lives in the queue, never the vault;** the plan note isn't edited after approval.
- ★ **One branch per plan, tasks stacked in order; only Mohamed merges.**
- ★ **Each task's baseline is measured once, before its first iteration, and stored; a resume never re-measures it.**
- ★ **A run stops at the first unfinished task.** question, checkin, daily_cap, and interrupted resume with `/run`; max_iterations, budget, honest_done_refused, and preflight are failures that Claude fixes with `revise_plan` after `read_runs`.
- **A task whose red test already passes doesn't start:** it has no honest done-condition.
- ★ **A baseline always measures something:** the whole suite's test IDs at every task start, and a `done_when` run that measured nothing is recorded as empty, never as zero tests.
- ★ **A red test must be red for the right reason, and must fail without the change** (the counterfactual against the task's start commit with only the red-test files copied in).
- ★ **A plan is done only when the whole suite passes on its branch.**
- **A config change checks in before done is declared.**
- ★ **A plan task's limits are totals across every resume,** stored after every iteration; a crash refunds nothing.
- ★ **Merging a plan branch closes its run;** an unfinished one merges only on an explicit y, and any merge (by hand too) is found at startup.
- ★ **"The goal already holds" is verified, never trusted:** the red test must pass at the start commit with only the test copied in, and the task may have changed nothing else.
- ★ **`red_test` is structured; nothing parses paths out of prose.**
- **A running plan run holds an OS lock for its life;** a free lock on a `running` row means its process is gone, and a queue open reconciles it to interrupted.
- **Text that reaches Claude names no slash command** except in a sentence addressed to Mohamed; stored stop texts name none, and the terminal adds the command to type.
- ★ **`validate_plan` returns every error at once,** each naming its field and task id, so one round trip tells Claude everything to fix.
- ★ **A plan decision's basis is `new` or OK precedent, nothing else.** Proposed, draft, pulled, superseded, ambiguous, or missing bases refuse the whole plan.
- ★ **`source` (and type, status, created, supersedes) is set by the server, never by Claude;** passing one is an error in the list.
- ★ **Plans are Claude's job:** the four plan tools are only in daedalus-mcp (thirteen tools); neither DeepSeek profile has them.
- ★ **Every version is kept.** A revision is `<slug>-v<N+1>` with `supersedes: "[[<slug>-v<N>]]"`; a still-pending v<N> is marked superseded in the same transaction, and a rejected one stays rejected.
- **`done_when` in a plan is checked against rule 7's allow list from the checkout's `daedalus.toml`, not the venv pin,** since pinning would mean building a venv (network) from a validation call.
- **A plan's protected path must already exist, or be in an earlier task's `files`,** so a test the human will write has to be committed first, but a later task can protect what an earlier task creates. `/run` re-checks at each task's start.
- ★ **Clients only hear about tools they have:** text shared between DeepSeek and daedalus-mcp is worded for any client, and a test fails if a client is told about a tool it lacks, or Claude about a slash command outside a sentence addressed to Mohamed.
- **Migration tests start from frozen old DDL** (`tests/core/queue_fixtures.py`), never from the current code, so a change to `queue.py` can't change the file a migration starts from.
- **The under-home live sandbox test runs in a detached worktree of scratch2 at a pinned green commit,** never scratch2's main, so what's on Mohamed's branch can't make a sandbox test pass or fail.

- **Obsidian's property types are pinned in each vault's `.obsidian/types.json`** (the seven string-list keys as List, `created` as Date), and `/new` writes them, since the templates hold no `.obsidian/`.
- ★ **List-valued keys must be YAML lists,** never strings or a list typed into one item; the error points at Obsidian's List property type.
- ★ **Every test that existed at the start must still exist to be done** (node IDs from `--collect-only`; files when the start had collection errors), on top of the count guards.
- **Changes to existing tests are always shown, never blocked:** in every check-in and the report, with the diff.
- ★ **Only you launch goals:** `source: human`, or `status: accepted` after `/promote`. An agent can't start a run from a goal it wrote.
- ★ **`done_when` passes rule 7 before anything is created;** a goal whose check can't run leaves nothing behind.
- ★ **The honest-done rule:** exit 0, collected not below the baseline, skipped and xfailed not above it, and no protected path changed. A pass with a failed guard is not done, and says why in words.
- ★ **Fresh context per iteration:** a new conversation holding only the goal, the logs, the diff stat, the last check's tail, and any redirect or answer. No tool history or reasoning carries over.
- ★ **Every ledger row in a run carries its run_id; the goal budget, session cap, and daily cap are all checked before each call.**
- ★ **Config changes are allowed but check in at once,** with their diff, so you see every change to how tests are found or run while it happens.
- ★ **Protected paths are refused by the edit tools (rule 6) and checked again at every check;** one that doesn't exist refuses the launch.
- ★ **Merging stays your command;** the report only suggests it.
- **pytest's "collected" is read from its summary line** (passed + failed + errors + skipped + xfailed + xpassed); a module that fails to import counts as one.
- **Lessons only for a loop check that failed and a later one that passed;** otherwise no lessons call is made. Approval in `/review lessons` writes the draft to the shared inbox and prints the `/promote`; it never promotes.
- **Resuming a stopped, not-done run grants another `max_iterations` and `budget_usd`;** log numbers continue across runs of a goal.
- ★ **Agents write code only in worktrees, and only you merge.** Merging is a REPL command, never a tool; your checkout is never written by an agent.
- ★ **Worktrees live in `~/.cache/daedalus/worktrees/<project>/`,** not beside the repo, so `~/code` stays clean; each on `agent/<slug>`.
- ★ **`git add -A` is safe in a worktree** (only the edit tools write there; sandboxed runs can't; `vault/` and `.git` are unwritable), and `commit` still aborts if a staged path is under `vault/`.
- ★ **Drop protection:** unmerged commits or uncommitted changes need `--force`.
- ★ **`edit_code` is the default edit, and `old` must occur exactly once.**
- ★ **Reads follow the worktree,** so the agent sees its own edits.
- **Merge refuses a dirty checkout, untracked files included, and any branch that touches `vault/`;** a conflict is aborted and verified clean.
- **The default commit message comes from a tool-less one-shot call,** outside the conversation, so it can't act or change history; the edit log's paths are the fallback.
- **`/end` in coder mode writes its log entry with a chat-profile agent** (coder mode has no `propose_edit`), from a summary of the edits, runs, and commit.
- ★ **Every agent-triggered command runs sandboxed, or not at all.** `sandbox-exec` missing, a failed preflight, or a profile that doesn't load is a refusal; there's no unsandboxed fallback.
- ★ **The profile starts from allow-default and denies the four things that matter** (network with DNS, writes, reads under home, the Keychain). Easier to get right than deny-default, and still strong because those denies are the protection.
- ★ **Every path in the profile is a realpath `-D` parameter.** `/tmp` and `/var` are symlinks into `/private`, and Seatbelt matches real paths.
- ★ **The worktree and the venv are read-only to the run;** only the run's own `tmp/` is writable.
- ★ **The child's environment is built from scratch** (six keys). Nothing is inherited.
- ★ **Rule 7 pins the program to `<venv>/bin/<name>`;** the host's `PATH` never matters.
- ★ **The venv lives outside the worktree, keyed by `uv.lock`'s hash.** Dependency install is unsandboxed, and trusted only because the lockfile is approved (the gate's `dependency` category) and frozen.
- ★ **No memory cap is claimed;** macOS doesn't enforce one reliably. The timeout and the CPU limit are the protection.
- ★ **`daedalus.toml` and `uv.lock` are read from your checkout, never the worktree,** so an agent's edits can't widen what it may run or what gets installed.
- ★ **Metadata only where pytest needs it:** the worktree's ancestors up to home and pytest's config filenames in them, by literal path, plus the worktree's `vault/` and `.git`. Elsewhere under home even `stat` is denied.
- **Both Keychain layers stay** (the mach denial and the home read denial), since each blocks on its own.
- **Every refusal comes before any spawn it can stop,** and the whole group is SIGKILLed after every run, so nothing outlives it.
- ★ **Only the converted markdown enters git, never the original.** The SHA-256 and byte count identify it without storing it, and a test checks `git log --all` for any non-markdown path in `sources/`.
- ★ **No converter sees an unvalidated path.** Realpath first; vaults, `.git`, the state folder, non-regular files, URLs, oversized files, and other extensions are refused before MarkItDown is built. MarkItDown runs with built-in local converters only: no plugins, no `llm_client`, no Document Intelligence, no URLs.
- ★ **An empty conversion is a refusal, not a note.** A scanned PDF has no text layer, and an empty note would look like success. Markdown over 2 MB is refused, never truncated.
- ★ **The same bytes are added once.** The duplicate check is by hash, so a renamed copy is refused too, naming the existing note. The file is hashed again after conversion, so a file changed meanwhile is refused.
- ★ **`/add` writes through `apply_changes`, not a queue proposal.** It's a human action (`USER_ACTION`), and proposal content is capped at 256 KB, under the 2 MB markdown cap. It keeps every apply guarantee: the write lock, a stale check, a recorded change set, a path-limited commit, rollback, and reconciliation.
- ★ **Conversion is proven network-free by test, not by reading MarkItDown's code.** Connects and DNS lookups are blocked and recorded while every format converts with a freshly built converter.
- **`(cid:NNN)` is stripped from PDF text only.** Elsewhere it's the author's own text.
- **Source stems are unique across every registered vault,** so a bare `[[stem]]` to a source can't be ambiguous (the commit-8 fix's link rule would refuse it).
- **Source notes:** the title is the first markdown heading, else the file stem (`result.title` is ignored; it's None). .md and .txt are copied byte-for-byte after a UTF-8 check, with converter `copy`, and a .md file's own frontmatter is kept as body.
- ★ **No design choice goes ahead without precedent or the human's answer.** Precedent is an accepted, schema-valid note in the active `decisions/` or the shared `practices/`, and nothing else: no drafts or proposed notes, no other folders, no pulled projects' decisions (promote those to a shared practice).
- ★ **The four design categories are single-sourced** in `DESIGN_CATEGORIES`, and every `AGENTS.md`, template and live, is tested against them.
- ★ **`ask_user` ends the agent's turn.** No model call follows it that turn. Other calls in the same reply get a "Not run" tool result, so the history stays a valid tool exchange. A refused `ask_user` doesn't end the turn.
- ★ **`/answer` and `/promote` are one commit each,** through `apply_changes`. The question approval, if still pending, is its own commit first.
- ★ **Multi-path apply has single-path apply's guarantees:**
  - a stale check on every path;
  - a recorded change set with prior content before the first write;
  - path-limited `git commit --only`;
  - every path restored on failure or crash;
  - the write lock throughout.
- **Promotion keeps `source`:** acceptance is the status, and provenance stays honest. The inbox deletion is authorized as `PROPOSE` (inbox is where drafts live), the target as `USER_ACTION`.
- **`find_precedent` matches any word of the topic** (FTS `OR`). The set is small and already filtered to accepted notes, so recall matters more than precision.
- **`ask_user`:**
  - It records its own "why no precedent applied" from a `find_precedent` run, rather than taking a fifth argument.
  - It needs at least two distinct options.
  - The question note's status is `proposed`, and `Category: \`x\`` goes in the body, not the frontmatter.
- ★ **Questions are `q-<slug>`, decisions `<slug>`;** a bare link always means the decision. The link rule refuses ambiguous links in typed drafts, while dangling ones stay allowed.
- **`/answer` decision notes:**
  - They take the question's stem without `q-`, with `-2` and so on if taken.
  - Their links are path-qualified (`[[questions/q-x]]` and `[[decisions/x]]`).
  - Free text rejects every option.
  - The answer is validated before the question is approved.
- ★ **Obsidian is asked where, never what.** The CLI reports the focused vault folder and file. Content is read only through `daedalus.core`'s `read_note`, so the policy (`.obsidian/` refused by rule 4, escapes by rule 1) and schema reporting apply. The CLI's `read` and its write commands are never used.
- ★ **Never target an Obsidian vault by name.** Every project vault is a folder named `vault`. `/open` uses `obsidian://open?path=`, and `/here` maps `base` by real path.
- ★ **`/here` never launches Obsidian.** `pgrep -x Obsidian` comes first, and the CLI runs only if the app is up. `/open` may launch it.
- ★ **The CLI's output is untrusted.** Not JSON, a `base` that isn't a directory, a null `file`, and a missing file are four separate errors, never a guess. The parser requires the `=> ` line because the CLI exits 0 on errors.
- ★ **`/here`'s note goes in the next user message, never the system prompt,** so the cached prefix stays byte-identical. It goes with one message, and a second `/here` replaces it.
- **`/here` edge cases:**
  - A failed `/here` attaches nothing and drops an earlier attachment.
  - A failed turn keeps the attachment for the retry.
  - `/end` never carries it.
  - `/vault`, or a `/drop` of its vault, clears it.
  - Only `.md` files are attached.
  - The REPL reloads the registry for `/here`, so a vault registered since start is recognized rather than called unregistered.
- ★ **One schema, in `daedalus.core.schema`.** `SCHEMA` moved out of `tests/test_templates.py`, which now imports it, so one dict guards both the templates and live notes.
- ★ **`.obsidian/` in any parent of a project vault fails registry load.** This is checked up to and including the repo root, the nearest parent holding `.git`, and catches the commit-1 mistake of opening the repo as a vault. Registering a folder with no `AGENTS.md` fails too, which catches registering `~/code/daedalus-scratch` instead of `.../vault`.
- ★ **The session is passed in explicitly.** Core functions never read `state.json`, so every one is testable without `~/.config`. Since commit 4, `daedalus.core.state` loads it for front ends (daedalus-mcp now, the REPL from commit 6).
- ★ **Deny by default.** Each area has an explicit allow table per op, and anything not listed is refused. A consequence: deleting an area's branch makes the policy stricter, not looser.
- ★ **Rule 4 compares case-insensitively.** macOS file systems ignore case, so `.OBSIDIAN/app.json` *is* `.obsidian/app.json`. Allow checks stay exact-case: a case variant of an allowed name is refused, which errs safe.
- ★ **Typed folders are validated against SCHEMA,** and link-list keys must hold only strings. That catches `related: [[a]]`, which parses as `[['a']]`.
- ★ **The search index lives in `~/.cache/daedalus/index/<sha1>.sqlite`, never in a vault.** Indexing is system state, not an agent write. The shared vault stays untouched and `git status` stays clean.
- ★ **The queue lives at `~/.local/state/daedalus/queue.sqlite`, outside every vault.** The terminal and `daedalus-mcp` write it concurrently, so it uses WAL mode and one short transaction per operation. Tests redirect `queue.STATE_ROOT` the way they redirect the index cache.
- ★ **Drafts are validated at propose time.** A draft going into a typed folder is checked against that folder's type. Elsewhere it is checked only if its frontmatter declares a type. Every error goes back to the agent at once, while it can still fix the draft.
- ★ **Apply re-authorizes against the session passed in now.** It never trusts the propose-time check. A vault that has since become pulled or unregistered is refused with that rule's number.
- ★ **Stale check before every write.** An edit whose target no longer hashes to `base_sha256`, or a create whose target now exists, is marked `stale` and the file is left alone. This stops an agent overwriting an edit you made in Obsidian.
- ★ **A write that isn't committed shouldn't exist.** If the commit fails, the file is restored (or removed, for a create) and the proposal is marked `failed` with git's output.
- **Source is provenance.** An agent can't file its work as a human's on create, or re-attribute a note on edit. A human proposal may change `source`.
- **Crash recovery by reconciliation, not a journal.** apply marks the record `applying` before the replace; the old content is already stored. Reconciliation runs on every queue open, but only for records whose apply isn't running: taking the write lock without waiting is the test. A commit carrying the trailer means the record was applied; anything else is rolled back. A file changed after the crash is never overwritten.
- **The write lock is an OS lock** (`flock`), so a crashed holder can't leave it stuck.
- ★ **daedalus-mcp exposes exactly eight tools.** `get_scope`, `list_notes`, `read_note`, `search`, `backlinks`, `list_files`, `read_code`, `propose_note`. Claude can read and propose, never approve, apply, reject, edit, or log. A test pins the set.
- ★ **The server sets `source="claude"`.** `propose_note` has no `source` parameter and its schema refuses extra arguments. With commit 3's source rule, a draft saying `source: human` is refused, so Claude can't present its work as yours.
- ★ **The session is loaded on every tool call, never cached.** Switching projects takes effect on Claude's next call without restarting the desktop app. Reading two small files per call costs microseconds.
- ★ **Nothing goes to stdout except protocol messages.** Logs go to stderr and `mcp.log`; the FastMCP banner is off. A subprocess test parses every stdout line, so a stray `print()` fails the suite. There's deliberately no stdout redirect hiding mistakes: the test is the guard.
- ★ **Read caps protect Pro usage, not speed.** `read_code` 2,000 lines (and 200,000 characters) per call, `list_files` 2,000 paths. One careless "read the whole repo" shouldn't burn a five-hour window.
- **Refusals are tool errors.** `PolicyError` reads "Refused by rule N: <reason>"; schema, state, registry, ref, and read errors pass their messages through; anything unexpected is logged with its traceback and returned as an internal error. The server keeps running. A refusal is logged once at INFO, never at ERROR: ERROR in `mcp.log` means a real fault.
- **`read_note` over MCP returns invalid notes with their schema errors** instead of refusing them, so Claude can see and explain a broken note. Schema errors on drafts still refuse the proposal.
- **Code tools read only the active repo area.** A path that resolves into any vault is refused with a pointer to the note tools; `list_files` lists only what `read_code` would let you read.
- ★ **The DeepSeek key lives in the macOS Keychain, never in a file.** `DEEPSEEK_API_KEY` overrides it for tests and CI. No key means no client and no request.
- ★ **Prices in one table with a `checked` date; all time math in UTC.** Peak is 01:00–04:00 and 06:00–10:00 UTC on weekdays, half-open, at double the off-peak rate. A call is priced at its start time. The daily cap resets at 00:00 UTC.
- ★ **Chinese public holidays can't be known here, so weekday peak windows are always peak.** DeepSeek bills holidays off-peak; this overestimates then, the safe direction for a cap.
- ★ **The ledger is the single source of truth for caps.** The cap check and a worst-case reservation row are one SQLite transaction, so two terminals can't both spend the same headroom (a 20-process race test lets exactly 15 × $0.20 through a $3.00 day). The reservation settles to billed usage, to an estimate if interrupted, or is deleted if DeepSeek never answered with a stream. A killed process leaves the worst case counted.
- ★ **Worst case before every call:** all input a cache miss, all of `max_tokens` used, at the current rate. Refused before any network I/O, naming the cap.
- ★ **Interrupted streams are recorded as estimated** and count toward the caps: a stopped stream may have been billed.
- ★ **`reasoning_content` is passed back,** because DeepSeek returns 400 without it on tools requests. It bills as input on every later call, so `reasoning_effort` defaults to `low` and is sent on every request, along with `max_tokens` (8,000).
- ★ **The system prompt is byte-identical across calls:** a fixed preamble, the shared `AGENTS.md`, then the project's. No timestamps, no set iteration. The live check showed the shared prefix caching from the second call on.
- **The agent tools are daedalus-mcp's tools** (`daedalus.toolset`), with `source="deepseek"` set in code. The schemas refuse extra arguments, so a `source` the model invents is refused. Results are capped at 60,000 characters, with at most 12 tool rounds per turn. Refusals go back to the model; `read_note` schema errors are also shown to the user.
- **A failed turn is rolled back out of history** (a cap, an API error, Ctrl-C), so the next turn never sends a half-finished tool exchange.
- **Unknown keys in `config.toml` are errors,** so a misspelled cap can't silently fall back to the default.
- **The link rule covers every typed draft, not only typed folders.** That includes an `inbox/` draft that declares a type, because that's where agents propose, and it's how `[[CONTEXT]]` got in. An untyped jotting in `inbox/` has no link rule. A root file is caught by name as well as by resolution, so `[[CONTEXT]]` is refused even in the shared vault, which has no `CONTEXT.md`.
- ★ **The registry is written with `tomlkit`, validated before replace.** Only `register_project` and `unregister_project` write it, and only `/new` calls them. Your comments and order survive. An invalid result never reaches the file.
- ★ **`/new` commits exactly `vault/`, path-limited.** Your staged and modified work in that repo stays as it was, including through a rollback: a soft reset moves HEAD only, then `vault/` alone leaves the index. The commit is undone only while it's still HEAD and touches only `vault/`.
- ★ **Switching projects starts a fresh conversation;** pulling doesn't. History about project A mustn't leak into B. The session id, and so the session cap, belongs to the terminal.
- ★ **The system prompt runs from most stable to least stable,** so a `CONTEXT.md` change only re-bills the tail. Dated text, such as `/end`'s date, goes in the user message.
- ★ **`/end` goes through `propose_edit` with the current `base_sha256`,** never a direct write. A `CONTEXT.md` edited before approval makes the approval refuse as stale.
- **What protects file contents from DeepSeek is the read denial, not the network denial**: a run's output is sent to it.
- **Practices are packed whole, in path order, until the 12,000-character cap.** The rest are named in the truncation note, for `read_note`. A single practice over the cap is cut.
- **`/end` reviews every proposal this conversation made that's still pending,** not only the ones from `/end`.
- **Block 6 keeps the 8 newest Log entries; the rest stay one `read_note` away.** Decisions index, Where things live, and Up Next stay whole, since they're bounded and the agent needs them every session.
- **`/new` doesn't switch to the new project;** it prints `/vault <name>` as the next step. `/vault` to the already-active project is a no-op.
- ★ **queue_cli is a stopgap.** Every command is one call into `daedalus.core`. Since commit 5 the REPL's `/pending`, `/diff`, `/approve`, and `/reject` call the same functions, and `queue_cli` stays as a debug tool.
- **templates/ is not notes.** One walk skips the vault's top-level `templates/` for every read tool, so the tools can't disagree about what a note is. An explicit `vault:templates/x.md` read still works.
- ★ **FTS5 is required.** `require_fts5()` fails with a clear message, and a test asserts FTS5 is present.
- ★ **Naming contract.** CLI `daedalus`; package `daedalus` with the safety core in `daedalus.core`; MCP server `daedalus-mcp`; global config `~/.config/daedalus/`; per-vault runtime state `.daedalus/` (git-ignored); shared vault `~/daedalus/shared/`.
- ★ **The schema block is the contract.** The fenced YAML block in `AGENTS.md` (both vaults) and in `docs/spec/vaults.md` (`CLAUDE.md` until commit 22e) is the frontmatter schema. `tests/test_templates.py` parses each doc's block against `SCHEMA` (now in `daedalus.core.schema`), and fails if they disagree or if the three blocks aren't identical.
- ★ **Quote `"{{date}}"` and wikilinks in YAML.** Unquoted, `{{date}}` parses as a nested mapping and the frontmatter fails to load. Obsidian's Templates plugin still replaces it inside the quotes. Unquoted wikilinks are worse: `related: [[a]]` raises no error but parses as the nested list `[['a']]`. `AGENTS.md` requires quotes, and the lint in commit 15 will enforce them.
- ★ **No `.obsidian/` in the templates.** Obsidian's settings formats change between versions, so the Templates plugin is enabled by hand once per vault. The resulting `.obsidian/` is committed in each vault's own repo, with the workspace files ignored.
- **No YAML comments in template frontmatter.** Obsidian's Properties panel drops comments when it rewrites frontmatter, so the `decisions` and `tasks` entry shapes live in a "Plan format" section in the body of `plan.md`. `test_frontmatter_has_no_comments` guards this.
- **The repo root is guarded by a test, not ignored.** Adding `.obsidian/` to the repo's `.gitignore` would hide the mistake of opening the repo as a vault. A failing test surfaces it instead.
- The shared vault's `.gitignore` also ignores `.daedalus/`, because the naming contract says per-vault runtime state is git-ignored in every vault.
- Template defaults are tested: `status: draft`, `source: human`, `created: "{{date}}"`, empty lists as `[]`, valid-typed goal placeholders, and a body that starts with `# {{title}}`.
- `uv.lock` is committed. Since commit 2 the project builds with hatchling from a `src/` layout, and `uv sync --extra dev` installs it editable.
- ★ **Plain words are checked twice and never lost** (23d). On the way in, so the writer can fix them, and when shown, whatever let them through. After two failures the text is made from the records and labelled, so he always gets the item.
- ★ **A plan's first option is what its tasks build** (23d), and every new decision needs a choice. So approving without changing anything is always the plan as written.
- **"Suggested" is a claim** (23d), so it needs a basis that still holds when the page is shown.
- ★ **Claude's start-up message is checked, and its flags aren't trusted** (23e). A flag can change its meaning in an update; a list of tools can't lie about what's on it. The child's environment is a list of what it may have, for the same reason: a new way to switch the login has to be let in, not kept out.
- ★ **A plan carries his words, not a spec note** (23e), as `asked`, written by the server to the letter. Making him approve a spec note first would have put a step back that this commit takes away.
- ★ **The orchestrator never settles a choice for Claude** (23e). An answer about one needs an accepted decision or his own words, and the server checks. What it would have picked isn't passed on either, or it would end up in the plan as if it had been decided.
- **A round is a plan that passed the server's checks and was looked at** (23e). A plan sent back for a missing test costs no round, because no model looked at it. Claude's 40 turns and 10 minutes are what limits those.
- ★ **The orchestrator starts planning with his messages, never its own words** (23f). It says how many it needs, and the server takes them from what he typed. What it could get wrong is then only how much, and he sees his words on the panel.
- ★ **What the orchestrator knows about a plan is read, never remembered** (24.0). Better wording in the prompt wouldn't have helped: in both cases the new fact wasn't there. It's added to each call and not kept, so there's never an old copy to believe.
- ★ **An edit is what a note says, not its bytes** (24b), and what can't be read is an edit. The other way round would let a broken note through.
- ★ **The orchestrator chooses what Claude sees, not Mohamed** (23f), and he sees what it chose, with why, on the plan. This replaces the sets of commit 13; the soft boundary and the read log stay as they were.

## From Mohamed

What he asked for, in his words or close to them. An item stays until it's in and he has seen it work.

### 2026-12-27, for commit 23

1. Agents must not sit on top of files.
2. Connect files through their folders: file, folder, folder, file. Keep the real file links, but don't draw them all.
3. Resize the bottom panel. Hovering a card shows that agent's nametag on the graph.
4. Cards fit in three rows at most. Mention lint only when there's a problem. A blinking dot replaces the words "Working" and "Idle".
5. "Add an agent" goes in the graph's top left corner, not the project menu.
6. No choosing context by hand. The orchestrator works out what Claude needs, and the two talk until the plan is right.
7. Plans say exactly what gets added and by which agent. Decisions say what went wrong or what's needed, then a little more. No garble.
8. The six-agent graph is easy to follow. Don't lose that.

### 2026-12-28 and 29, for commit 25

1. A separate page for version control instead of merge decisions he knows nothing about. It's a visual tree with branches, and it has a version control agent of its own.
2. That agent talks with the orchestrator and with him. It handles the merges. When he wants something outside a plan, he tells it, and it works out what to do.
3. No technical language there, or in decisions.
4. Decisions leave out the lower-level details. He picked the **Compare** style.
5. Across the whole project: he should see issues and solutions at a glance, like a director.
6. "For you to skim" items need a "Got it" button. (24a)

★ **His standing instruction from Dec 29:** finished work that passes its checks is added, and he's told. He also decided that the orchestrator may change how work gets done without asking. Both are switches he can turn off, and both start on.

His new prototype is in `docs/design/workspace-prototype.html`: the Versions page, the overview strip and the Compare decisions.

## Up Next

The overhaul (commit 17.0; direction in CLAUDE.md, "Where Daedalus is going"), in this order:

1. **23: plain words, a clear graph, and planning with Claude** is in (23.0 to 23f), and so are the two fixes its live check led to. What that check didn't record is at the end of its log entry.
2. **24: loose ends from 23's live check** (24.0, 24a, 24b). All three are in, and he did the live check. Still missing: his Claude usage before and after a plan, and the checkup on the real project.
3. **25: Versions, and the director's view**, in five commits: 25.0 the version actions (in), 25a the version control agent (in), 25b the Versions page (in), 25c decisions side by side (in), 25d the overview strip, plain windows and everyday words (in). The live check and the edge tests are done, and their 27 faults are fixed (25e, in). What he asked for is under "From Mohamed".
4. **26: ready for the first real project**, in four commits: 26.0, 26a, 26b and 26c are in. Its live check is Mohamed's, and it starts that project for real.
5. **That project itself.** Daedalus changes only when the project needs it.

### Carried over

For Mohamed to decide: do it soon, keep it for later, or drop it. Tidied in 22e and 23f (two about Claude's sets went with them).

1. **A question that cites a shared practice can't be saved** (since 16.0): `ask_user` puts it in `related`, where a link into the shared vault doesn't resolve. A bug, and small.
2. **More tries for a plan task that ran out**: granted at a check-in, or as a retry of a failed one. Today only a revised plan can.
3. **The secrets list for DeepSeek's reads too.** Today it protects only what Claude reads.
4. **A list of every draft that waits**, in the browser. Those made outside the chat are only in the terminal's `/pending`.
5. **Let Claude propose edits to notes**, within the same limits as DeepSeek.
6. **Clean up old environments** in `~/.cache/daedalus/venvs`; one stays for every version of a project's `uv.lock`.
7. **When the shared practices pass 12,000 characters**, pick them by project tags instead of leaving out the last ones.
8. **Two Claude chats at once share one record of what was read**, so a plan can list files the other one read.
9. **Touch ID** on cards that write, merge or spend.
