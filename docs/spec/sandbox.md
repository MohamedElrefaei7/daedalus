# Running commands, worktrees, the code tools, and coder mode

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## The sandbox: running commands

Once a program runs, the path policy no longer applies: it can do anything your user account can. So **every command an agent triggers runs through `daedalus.sandbox.runner.run`**, under macOS's built-in Seatbelt (`/usr/bin/sandbox-exec`), the mechanism Anthropic's sandbox-runtime uses for Claude Code on macOS. Nothing is installed and nothing runs in the background.

★ **Fail closed.** At first use per process, the runner runs `sandbox-exec -p "(version 1)(allow default)" /usr/bin/true`. If that fails, or `sandbox-exec` is missing, this run and every later one refuse with "sandbox unavailable — Daedalus won't run commands unsandboxed". A profile that doesn't load (exit 65 or 71 with a `sandbox-exec:` message, which is how a missing `-D` parameter shows up too) is the same refusal, never a result. There is no unsandboxed fallback.

**`run(session, argv, worktree) -> RunResult(exit_code, stdout_tail, stderr_tail, duration_s, timed_out)`**, in an order where every refusal comes before any spawn it can stop:
1. `daedalus.toml` from your checkout of the project repo, never the worktree, so code an agent edits can't widen what it may run.
2. Rule 7's shape and name checks.
3. The worktree must be the session's worktree or the active repo, and not the home folder or above it.
4. The venv for the current `uv.lock` (below), or the page's packages.
5. Rule 7's pin.
6. The preflight.
7. A fresh run folder (`mkdtemp`, then `realpath`) holding the profile and `tmp/`.
8. `/usr/bin/sandbox-exec -f <profile> -D KEY=<realpath> ... -- <venv>/bin/<name> <args>`, in exec form (no shell), with `cwd=<worktree>`, in its own session.
9. The last 2 MB of stdout and stderr are kept (200 KB until commit 22e, which cut the list of passing tests in a suite of about 2,500), and the run folder is deleted, even if the run made parts of it read-only.

**The profile** (`sandbox/profile.py`) starts from `(version 1) (allow default)` and denies the four things that matter. In SBPL the later rule wins, so each deny comes before its exceptions.
- ★ **Why allow-default, not `(deny default)`:** allow-everything-then-deny is far easier to get right (a deny-default profile has to list every mach service, sysctl, and file Python touches, and breaks quietly when macOS changes), and it's still strong here, because the denies cover the four things that matter: network, writes, reads in the home folder, and the Keychain.
- **Network:** `(deny network*)`, Unix sockets included. DNS also goes over mach, so `com.apple.dnssd.service` and `com.apple.mDNSResponder` are denied as well. `allow_localhost = true` re-allows only `localhost:*` bind, inbound, and outbound (by address: name lookup stays off, so use `127.0.0.1`).
- **Writes:** `(deny file-write*)`, then only the run's `tmp/` (also `HOME` and `TMPDIR`), `/dev/null`, `/dev/zero`, `/dev/tty*`, and `/dev/fd`. ★ **The worktree is read-only to the run,** so tests can't modify the code they test; code changes go only through 10b's policy-checked `edit_code`. The venv is read-only too, so a run can't plant code for the next one.
- **Reads:** `(deny file-read*)` under the real home folder, then re-allowed for the worktree, the venv, uv's Python folder (`uv python dir`, realpath'd), the venv's base Python if it lives under home, and the run's `tmp/`. That keeps `~/.ssh`, `~/.aws`, `~/.config`, `~/.local/state/daedalus`, every vault, other repos, `~/Library/Keychains`, and the Claude desktop config unreadable. The worktree's `vault/` and `.git` are denied again (rule 4). System paths outside home stay readable; Python needs them.
- ★ **Metadata only where pytest needs it.** pytest walks up from its rootdir looking for its config, and stats every entry it collects. Seatbelt answers a denied `stat` with `EPERM`, and Python's `Path.is_file()` raises on `EPERM` rather than returning False, so plain `deny file-read*` breaks pytest in any worktree under home or with a `vault/` or `.git`. So `file-read-metadata` is re-allowed, by `literal` path only, on each ancestor folder of the worktree up to and including home, and on pytest's config filenames in those folders (`pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini`, `setup.cfg`, `conftest.py`), each its own `-D` parameter. Inside the worktree, `vault/` and `.git` keep metadata (pytest fails without it). Everything else under home can't even be `stat`ed, and metadata never gives contents, a listing, or xattrs; the live tests check all of it. A worktree outside home needs no such rule. The folders above the environment and above uv's Python may be named too, by `literal` path: Homebrew's Python asks where its environment really is, folder by folder, and doesn't start without an answer.
- **The Keychain:** `com.apple.SecurityServer` and `com.apple.securityd` are denied over mach, since securityd isn't reached through files. Each layer (the mach denial, the home read denial) blocks the Keychain on its own, even when the run puts `HOME` back to the real home folder; with both removed, the scratch2 venv's interpreter, the one granted "Always Allow", reads the key silently. That's why both stay.

- ★ **Nothing starts outside the sandbox** (commit 18a): `lsopen`, `appleevent-send` and `job-creation` are denied. Before that, a run could `open` an app, which launchd starts with none of these rules.

★ **The realpath rule.** Every path goes in as a `-D` parameter, resolved with `realpath` first, and the profile text names only `(param "KEY")`, never a path. On macOS `/tmp` and `/var` are symlinks into `/private`, and Seatbelt matches real paths: a profile allowing `/tmp/run123` allows nothing.

★ **A clean environment.** The child's whole environment is built from scratch, never inherited: `PATH=<venv>/bin:/usr/bin:/bin`, `HOME=<run tmp>`, `TMPDIR=<run tmp>`, `LANG=en_US.UTF-8`, `PYTHONDONTWRITEBYTECODE=1`, `PYTEST_ADDOPTS=-p no:cacheprovider --ignore=vault`. ★ So pytest never walks into `vault/`, whatever the project's settings say (commit 22e): the sandbox denies reading it, and a denied folder stops pytest. Nothing else, so `DEEPSEEK_API_KEY` and `SSH_AUTH_SOCK` never reach it.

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

An optional `[context]` table (commit 13) takes `exploration_budget` (default 40,000: past it in a read window, reads the briefing didn't give warn). `context_soft_cap` is still accepted, and does nothing since commit 23f. Both are positive integers, and other keys are errors. No file means the project can't run commands, and the refusal shows how to add one; the `[context]` defaults still apply. An optional `[agents]` table takes `max_agents` (commit 18c), `orchestrator_budget` (commit 19b) and `daily_cap` (commit 22.0). Unknown tables or keys are errors, and so are an `allow` entry with a `/`, a non-integer timeout, and a non-boolean `allow_localhost`.

**`python -m daedalus.sandbox run --project <name> [--worktree <path>] -- <program> [args]`** runs one command for a registered project without touching `state.json`. The worktree defaults to your checkout, which the run can read but never write. It prints the output tails and `— sandboxed: exit N in S s`, and exits with the command's code (124 on timeout, 2 if refused).

## A web page's commands, checks and packages (commit 26a)

A project may be Python, a page, or both. What it's built with is Mohamed's choice: nothing here brings a framework, a tool or a linter in by itself.

**Checks belong to the project** (`core/checks.py`). Python's pytest and its linter are the first two, from `[sandbox]` as before; any other is a table in `daedalus.toml`:

```toml
[[check]]
name = "The page's tests"    # as Mohamed reads it
kind = "test"                # or "lint" (ESLint)
run = "vitest run"           # or "node --test", or another tool with {report} where its JUnit file goes
covers = ["web/**/*.ts"]     # optional for a tool Daedalus knows
```

- ★ **A test check has to name its tests.** JUnit XML is the one format; Node's own runner and Vitest write it (confirmed on Node 25.9 and Vitest 4.1.12). One that can't is refused as a test check, because "it fails first, then it passes" couldn't be shown.
- The runner asks for the report and puts it in pytest's own form (`checks.said`), so every rule about tests is one rule. A test is `path::group > name`. A web test file is `*.test.*` or `*.spec.*`.
- ★ **A test file that can't be loaded shows nothing.** It has an exit code of its own and never counts as failing first, not even for a missing import: what isn't there yet is imported inside the test.
- ★ **A file no check covers never counts as checked** (`checks.unchecked`): [versions.md](versions.md) says what he's told.
- An agent's own `daedalus.toml` or lock never counts. ★ What Daedalus wrote for a plan he approved does, in that plan's copy, to the byte (`sandbox/approved.py`, in the state folder, where no agent can write).

**Packages** (`sandbox/packages.py`). Installed by Daedalus outside the agents' sandbox, from `package-lock.json`, once for every copy, at `~/.cache/daedalus/packages/<project>-<sha12>/`.
- ★ **No package's own program runs without his yes.** Everything is `npm ci --ignore-scripts`. One that has such a program is an item in his list (`script`), for that version only; after his yes it runs without a network and can write only there. One the lock calls optional isn't asked about: npm goes on without it.
- ★ Every package comes over https with the lock's own fingerprint. Anything else in the lock refuses the install.
- **Read only for the agents.** Each copy gets a `node_modules` of links, hidden from git by `.git/info/exclude`. ★ The folders tools cache in (`.cache`, `.vite`, `.vite-temp`) lead to a folder of that copy's own, emptied before each command. His own checkout never gets links, so a page's linter runs only in copies. A `node_modules` Daedalus didn't make is never removed.
- `node` and `npm` are the only programs from the computer itself. If Node isn't there he's told once, with where to get it. Daedalus never installs it.

**Adding one** (`sandbox/adding.py`, `core/needs.py`). ★ Only for a plan he approved, or a yes to `need_package`. Daedalus writes the package file, the lock, `daedalus.toml` and `.gitignore` in the plan's copy as one commit of its own (`setup: …`), or puts everything back. npm only makes the lock, in a folder apart, so an agent's `.npmrc` has no say; uv takes only ready-made packages (`--no-build`). ★ If a lock or `daedalus.toml` was changed by anything else, nothing is added to it. Agents can't write a lock, `node_modules`, or what `package.json` depends on; its scripts are theirs.

## Worktrees and coder mode

★ **Agents write code only in worktrees, and only you merge into `main`.** Your checkout is never written by an agent: rule 6 confines `WRITE_CODE` to the session's worktree, and merging is a REPL command, never a tool. (A plan's finished tasks join the plan's own branch by themselves; see "Running a plan".)

**Where.** ★ Each worktree lives at `~/.cache/daedalus/worktrees/<project>/<slug>-<6 hex>/`, not beside the repo, so `~/code` stays clean, on branch `agent/<slug>`. Slugs follow the registry's project-name rules. `daedalus.core.worktree` records what it creates in `~/.local/state/daedalus/worktrees.json`. `Session.worktree` is set only while coder mode is on; `state.json` never holds it, so daedalus-mcp's sessions never have one.

**The lifecycle** (`daedalus.core.worktree`; create, merge, and drop hold the vault write lock, since apply commits into the same repo):
- `create(session, slug)`: `git worktree add -b agent/<slug> <path> HEAD` from your checkout. Refused if the slug, branch, or path is taken. If your checkout has uncommitted changes, it warns that the worktree starts from HEAD and won't see them.
- `list_worktrees(registry, project)`: slug, branch, path, commits ahead of your HEAD, and uncommitted changes, merged with `git worktree list --porcelain`. A worktree git knows but daedalus didn't create is reported as unrecorded; a recorded one that's gone, as missing.
- `diff(registry, project, slug)`: `git diff HEAD...agent/<slug>`, the branch against its merge base.
- `commit(session, message)`: `git add -A` in the worktree, then commit with the trailer `Daedalus-Worktree: <slug>`. ★ `git add -A` is safe here, unlike in your checkout: only the edit tools write the worktree (sandboxed runs can't), and its `vault/` and `.git` are unwritable. It still checks after staging that no staged path is under `vault/`, and if one is, unstages everything and aborts.
- `merge(registry, project, slug)`, **your action only**: refused if your checkout has uncommitted changes (untracked files included; a note that only looks different isn't one, below), if the branch has nothing to merge, or if it touches `vault/`. Then `git merge --no-ff agent/<slug>` (subject `merge: agent/<slug>`, same trailer), so the merge shows in history. On a conflict it runs `git merge --abort`, confirms HEAD and `git status` are as before, and names the conflicting files.
- `drop(registry, project, slug, force=False)`: `git worktree remove`, then deletes the branch. ★ **Drop protection:** refused if `agent/<slug>` has commits not merged into HEAD, or the worktree has uncommitted changes, unless `force`. Unmerged agent work is never thrown away by accident. ★ **Two removals at once, or one of a copy that's gone already, end quietly** (commit 24b): the second returns None, and only the one that did it says so. A copy that vanishes while it's being looked at holds nothing. ★ Only "it isn't there" counts as gone (`_gone`): a copy that can't be looked at, or that git couldn't remove, is an error, and its record stays.
- ★ **A note that says the same doesn't hold up a merge** (commit 24b, `samenote.changes`). Obsidian writes a note's properties its own way as soon as one of them is touched: lists one item to a line, other quotes, a date without quotes. So a committed note in `vault/` is compared by what it says: every property, every task with its files and checks, and its text. The order of properties, quotes, spacing and line endings don't count. ★ Anything else does, and is said in plain words ("part t1 may change other files: ..."). ★ A note that can't be read counts as changed, and so does one with a property twice, one he staged, and anything that isn't a note. His file is never put back, tidied or committed: it stays as he left it, after the merge too.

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
