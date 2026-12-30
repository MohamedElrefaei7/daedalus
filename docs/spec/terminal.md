# The REPL: its commands, /new, prices, the daily cap, the system prompt, /end, Obsidian and /add

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## The terminal: `daedalus`

`daedalus [project]` sets the active project (like `python -m daedalus.state set-active`), then starts a plain REPL: `prompt_toolkit` input with history, `rich` `Live` output. A DeepSeek agent answers with the daedalus tools. Commands:
- `/new <name> --at <folder>` (from nothing; `daedalus new <name> [folder]` is the same in a terminal), `/new <name> --repo <path>` (a project that's there), `/vaults`, `/vault <name>`, `/pull <name>`, `/drop <name>`, `/end`;
- `/open <note>`, `/here`, `/add <file>` (also `/upload <file>`, commit 14a);
- `/answer <question-id> <option-number | "free text">`, `/promote <inbox-note> [folder]`;
- `/wt new <slug>`, `/wt list`, `/wt diff <slug>`, `/wt merge <slug>`, `/wt drop <slug> [--force]`, `/code <slug> [agent]`, `/code off`;
- `/version …`, `/finished add|ask`, `/start <command> [--no-page]` ([versions.md](versions.md));
- `/agent new "<name>" "<what it's good at>" --owns <folders>… [--run <commands>…]` (commits 18b, 23c); `/correct <id> <answer>` (commit 19b); `/claude <item>`, `/undo <id>` (commit 19c); `/checked <note>` (commit 21); `/takeback <note>` (commit 23.0); `/again <id> [drop]` (commit 24.0); `/gotit <what>…`, `/titles [save]` (commit 24a);
- `/checkup`, `/setup lock|commands`, `/owns <agent> <files>…` (commit 22e);
- `/fix <agent>` (commit 21a); `/update <plan>` (commit 22c); `/goal <note> [agent]`, `/goal resume [guidance]`, `/goal list`, `/review lessons`;
- `/cost`, `/pending`, `/plans`, `/diff <id>`, `/approve <id> [--pick 1,2]`, `/plan <what you want to build>`, `/planning [stop | again <id> | drop <id> | chat <how many of his messages>]`, `/change <plan> <what should be different>`, `/idea` (commit 26c: his idea; the page writes it), `/reject <id> <reason>`, `/run <plan>`, `/runs [plan]`, `/lint [project] [--all]`, `/help`, `/quit`.

`daedalus` isn't on your PATH: run it as `uv run --directory ~/code/daedalus daedalus [project]`, or `… daedalus ui [project]` for the browser (below). Since commit 14a the commands are the command layer's (`daedalus.app`), shared with the browser.

`queue_cli` stays as a debug tool. The REPL changes the session only through its own commands, which write `state.json` through `daedalus.core.state`; `daedalus-mcp` follows on its next call.

**Switching.**
- `/vault <name>` starts a **fresh conversation**: history is cleared, the system prompt is rebuilt, and the REPL says so. History about project A mustn't carry into B. The session id is kept. The daily cap counts spend in every project.
- `/pull` and `/drop` change `pulled` and rebuild the system prompt, keeping history. Pulled projects stay read-only (rule 3).

**`/new <name> --repo <path>`** (`daedalus.core.lifecycle`), in order. ★ Everything is checked before the first file changes (commit 22e), so a refusal has nothing to undo:
1. The name is valid under the registry's rules and not registered yet.
2. `--repo` is an existing git repo's top level, with no `.obsidian/` at its root (refused with the commit-1 message).
3. `<repo>/vault/` doesn't exist, or is empty. Git would take the commit: it doesn't ignore any of `vault/` (the refusal names the file, line and pattern), no merge or rebase is half done, no other git program is at work, and it knows who's committing.
4. `templates/project-vault/` is copied into `<repo>/vault/`, and `vault/.obsidian/types.json` is written: `created` a Date, and `related`, `shared_refs`, `project_refs`, `protected`, `code`, `options`, `applies_to`, `owns`, `can_run` Lists (`multitext`), so Obsidian's Properties panel writes real YAML lists. It's written byte for byte as Obsidian serializes it (2-space indent, no trailing newline). The templates hold no `.obsidian/`, so `/new` writes it.
5. Exactly `vault/` is committed (`git add -- vault`, then `git commit --only -- vault`) as `init: daedalus vault from template`, plus the repo's `.gitignore` when /new adds `__pycache__/` and `.pytest_cache/` to it (only the missing lines; a `.gitignore` with uncommitted changes, or one git doesn't track, is yours and left alone; its line ends stay as they are). Anything else staged or modified in that repo stays as it was.
6. The project is registered.
7. The manual Obsidian step is printed: Open folder as vault on `<repo>/vault`, then turn on Templates and set Deleted files to system trash.

Any failure rolls back in reverse, to exactly what was there. Each undo is armed before its step and tolerates a half-done step:
- unregister: the registry's own bytes;
- undo the init commit, only if it's still HEAD and touches only `vault/` and `.gitignore`. ★ Git's index is put back byte for byte, so what was staged is staged as it was;
- `.gitignore`'s bytes and mode;
- remove the copied folder.

Then it prints the checkup (commit 22e) for the new project.

**`/new <name> --at <folder>`** (commit 26b, `daedalus.core.beginning`) starts a project from nothing.
- ★ **It never touches a folder with anything in it**, a hidden file included. All of it is made in a folder of its own beside the place he chose and moved there in one step, which the file system refuses if something has turned up. It isn't made inside another project either.
- ★ **The menu knows it last.** If a step fails, only what was made here goes: the folders on the way too, and never a file that came from somewhere else.
- ★ **The name is one plain folder name**, whatever he typed (`name_of`): never a path, an option or a hidden file. The place is `~/code/<name>` unless he writes another, whole.
- **What's made:** the folder and its history with one version in it, the vault, `Your idea.md` to the letter if he wrote one, a `daedalus.toml` with what the starting agents' notes say they may run, a `.gitignore`, and the starting agents, with `templates/more-agents/frontend.md` if he ticked it. Nothing else.

**The first project on a computer** (`daedalus new <name> [folder]`, `core/firsttime.py`) makes the registry and the shared vault too, from `templates/shared-vault`, committed, before it makes the project and opens on it. ★ It never changes a registry that's there, not even one it can't read. A shared vault that's there is used as it is, and a folder with something else in it is refused. With no project yet, `daedalus` and `daedalus ui` say to type that command.

**`DAEDALUS_HOME`** (`places.py`) names a folder that stands in for the home folder in everything Daedalus keeps for itself: settings, registry, state, shared vault, records, worktrees, environments and copies. It's for a second Daedalus with none of the first one's projects. Every one of those paths comes from `places.at`, and a test compares them all. The Keychain, git's settings and Claude's login stay the real ones. ★ It has to be inside the home folder, which is what the sandbox hides from agents; anything else is refused at the start.

**The registry** is written only by `registry.register_project` and `unregister_project` (only `/new` calls them, in both its forms). They edit with `tomlkit`, so comments, key order, and other entries survive byte for byte. They validate the new text with `load_registry` before an atomic replace, so an invalid result leaves the old file untouched. `unregister_project` refuses the active project and a pulled one.

**The API key lives in the macOS Keychain,** through `keyring`: service `daedalus`, account `deepseek`, never in a file. `python -m daedalus.secrets set deepseek` stores it (via `getpass`), and `status` says whether one is present without printing it. `DEEPSEEK_API_KEY` overrides the Keychain, for tests and CI. With no key, `daedalus` exits saying how to set one, before any client exists; `daedalus ui` opens, says what's missing, and refuses every call before anything is sent (`NoKey`). A key he adds is used without starting again.

**Agent tools.** Exactly `get_scope`, `list_notes`, `read_note`, `search`, `backlinks`, `list_files`, `read_code`, `propose_note`, `find_precedent`, plus `propose_edit` and `propose_lesson` for `/end`, and `ask_user`: twelve. daedalus-mcp shares the first nine and adds the two context tools, the five plan tools and the two for saved questions; the agent never has those, since writing plans is Claude's. Coder mode has its own nineteen (below). The policy limits `propose_edit` to `CONTEXT.md`, `inbox/`, `questions/`, and existing notes in `decisions/`, `concepts/` and `components/` within the edit scope (rule 5), and `propose_lesson` to the shared `inbox/`. The schemas refuse extra arguments, and none has `source`: the agent code calls `propose_note` with `source="deepseek"`. Tool results are capped at 60,000 characters, with a truncation note. There are at most 12 tool rounds per user turn. Refusals go back to the model as the tool result, naming the rule. Schema errors that `read_note` reports are also shown in the terminal.

**Pricing** (`terminal/pricing.py`, one table with `checked: 2026-11-25`). USD per 1M tokens, off-peak; peak is double.

| Model | Cache-hit input | Cache-miss input | Output |
|---|---|---|---|
| `deepseek-flash` | $0.003 | $0.15 | $0.60 |
| `deepseek-v4-pro` | $0.022 | $0.66 | $1.98 |

- **Peak** is 01:00–04:00 and 06:00–10:00 UTC, Monday to Friday. Each window is half-open: 04:00:00 is off-peak.
- **Prices follow UTC; the day follows Mohamed's clock** (commit 22.0). The daily cap resets at local midnight (`ledger.start_of_day`), worked out from the machine's time zone at every call, so a 23- or 25-hour day is one day and a change of zone while running takes effect at once. ★ **So does every smaller budget for a day** (commit 26.0): version control's and the talk about decisions counted from midnight in UTC before.
- ★ **At the cap** (commit 26.0, `tests/web/test_daily_cap.py`): no new call starts, in any project, by any agent; the ones running finish inside what was reserved for them. He has one item: what is paused (plans, and planning), that nothing is lost, and when it goes on. **At local midnight the meter starts at zero and nothing starts by itself:** that item then says it can go on now, with a button for each. A restart changes nothing about what was spent.
- **Chinese public holidays are off-peak** in DeepSeek's billing, but they can't be known here. A weekday in a peak window is always priced as peak, which overestimates on holidays: the safe direction for a cap.
- **A call is priced at its start time.** Reasoning tokens are part of `completion_tokens` and bill as output.

**Requests.** OpenAI SDK, `base_url="https://api.deepseek.com"`, `stream=True` with `stream_options={"include_usage": True}`. `max_tokens` (default 8,000) and `reasoning_effort` (default `low`) are set on every request, never left to the API defaults (64K and `high`). `thinking` is enabled explicitly, and `tool_choice` is `auto` (`required` is a 400 in thinking mode). 429 and 5xx retry twice with backoff; 400, 401, 402, and 422 surface as clear messages. **`reasoning_content` is passed back:** every assistant message in history keeps it, because DeepSeek returns 400 on a tools request without it. That passed-back reasoning bills as input on every later call, which is why the default effort is `low`.

★ **A reply that was cut off is never taken for an answer** (after commit 23). `max_tokens` counts the model's thinking, so a reply can reach it (`finish_reason: length`, `Reply.cut_off`) with nothing written. Then nothing in it runs or stays in the conversation, the model is told, and the same turn goes on with four times the room (`agent.ROOM`). A call outside a conversation is made once more the same way (`one_shot`, `Orchestrator.judge`). Cut off again, the turn ends with `TurnResult.cut_off`, and it's said. ★ Since commit 24.0 nothing half-written is used, saved or left on screen, an answer Mohamed was already reading included (`Events.taken_back`), and the feed never has it as what the agent said. What he had asked becomes an item (`unanswered`), with **Ask it again** and **Leave it** (`/again <id> [drop]`, his alone); an event turn's questions go to him with why; a one-off call gives "". Every call reserves its worst case first. ★ The bigger reservation has to fit under the daily cap, or it isn't sent. Only where a task's own budget can't cover it is the call made with the usual limit instead.

**One cap, per day** (commit 22.0): `daily_cap`, default **$1.00**, in `~/.config/daedalus/config.toml` or under `[agents]` in the project's `daedalus.toml`, which wins while you're in that project. Spend counts across every project. It's read again at every call, so raising it needs no restart, and only from Mohamed's own files: nothing an agent can write, and no command or button, raises it. There's no session cap; one left in a config is ignored, and said once per start. The old `daily_cap_usd` is still read, and its old default of 3.00 counts as 1.00. An unknown key is an error; `ui_idle_minutes = 30` since commit 14a, and `plan_minutes = 10` and `plan_turns = 40` since commit 23e. **Worst case before every call:**
- The worst case assumes every input token is a cache miss and the full `max_tokens` is used, at the current period's rate. Input is estimated at 3.0 characters per token, then calibrated from the last call's billed `prompt_tokens`.
- If `spent_today + worst_case > daily_cap`, the call is refused before any network I/O, and the message names the cap.
- The check and a worst-case reservation row are one SQLite transaction in `~/.local/state/daedalus/ledger.sqlite`. The ledger is the single source of truth, so two terminals share the daily cap, and so do agents working at once (`test_parallel_calls_never_pass_the_cap`).
- ★ **Each row says which agent made the call** (ledger v4, commit 22.0), from the acting context: an answering call is the answerer's, though the asker's run pays. Fix is counted too, and so are the picker's old rows. Rows from before v4 show as "Not recorded". `agent_colours` keeps each agent's colour number for good, given the first time it's seen.
- The row then settles to the billed usage (`estimated = 0`), or is deleted if DeepSeek never answered with a stream (nothing was billed).

**Interrupted streams are recorded as estimated.** On Ctrl-C, a dropped connection, or a stream with no usage chunk, the row settles to an estimate (`estimated = 1`): input all cache-miss, output from the streamed characters. It counts toward the caps: a stopped stream may still have been billed. A process killed mid-call leaves the worst-case reservation in place, since the call may have been billed. One killed before its request left (`sent = 0`, commit 18a) was billed nothing, and the next start removes its reservation (`ledger.reconcile`).

**The meter.** While streaming, the line is an estimate (leading `~`), with reasoning shown separately. On the final chunk it snaps to the billed numbers, for example `↑ 12,480 (9,100 cached)   ↓ 312 (reasoning 180)   $0.0021 this call   $0.21 today   off-peak`.

**The system prompt runs from most stable to least stable**, so DeepSeek's prefix cache hits as much as possible:
1. the role preamble;
2. the shared `AGENTS.md`;
3. the active project's `AGENTS.md`;
4. accepted shared practices (`status: accepted`), by path, at most 12,000 characters, packing whole practices and naming any left out. Then the lessons he kept, the newest first, whole, at most 6,000 characters (commit 23.0: until then a kept lesson reached no agent);
5. each pulled project, sorted by name: only the "Decisions index" and "Where things live" sections of its `CONTEXT.md`, at most 6,000 characters each;
6. the active project's `CONTEXT.md`, last, because it changes most: every section whole except Log, which keeps its 8 newest entries (by heading date when every entry is dated, else the last in the file) and a one-line note counting the older ones.

It's byte-identical for identical files: fixed order, sorted paths, no timestamps, no set iteration. A test compares all six blocks across processes with different hash seeds. Anything dated, such as `/end`'s date, goes in the user message, never the system prompt.

**`/end`.**
- If the session ran no tools and made no proposals, it just exits.
- Otherwise it sends one more user turn, carrying today's date and the current `CONTEXT.md`. The agent proposes, through `propose_edit` (so with the current `base_sha256`), the full file plus a dated Log entry: what was asked, learned, proposed or decided, and open threads. Up Next changes only if the session clearly changed it.
- The agent may also propose lessons into the shared `inbox/`. A lesson records what failed, why, and the fix; nothing else qualifies.
- The REPL then walks this session's pending proposals one at a time (diff, then approve, reject with a reason, or skip), and exits.
- Nothing is written until you approve. A `CONTEXT.md` edited meanwhile makes the approval refuse as stale.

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
- `original_name`: ★ it stays findable by this name, whatever it's stored under ([vaults.md](vaults.md#search-index));
- `original_sha256`
- `original_bytes`
- `converter`: `markitdown <version>`, or `copy` for `.md` and `.txt`;
- `added`: today's local date, quoted;
- `source: human`

`sources/` stays exempt from the typed schema and the link rule.

**The original never enters git.** Only the converted markdown is committed; the hash identifies the original without storing it, so PDFs and decks don't bloat every clone.

**Names.** The stem is the slugged title, with `-2`, `-3` … until it matches no note stem in any registered vault, so a bare link to it is never ambiguous.

**The write** is one path through `apply.apply_changes`, as `USER_ACTION` into `sources/`, so it carries apply's guarantees: the lock, the stale check, the atomic write, the path-limited commit, rollback, and crash reconciliation. It uses `apply_changes` rather than a queue proposal because a proposal's content is capped at 256 KB, and `/add` is a direct human action.
