# Lint, what counts as checked, and Fix

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## Lint (commit 15)

`daedalus.core.lint` checks the active project's vault, the shared vault, and the project's checkout where `code:` links point. ★ **It only reads**: no file is written, no proposal made, nothing committed (`test_lint_never_writes` digests every file before and after). ★ **Every note is in scope, however it got there**: through a proposal, or written by hand in Obsidian (hand-written notes are why lint exists; `test_hand_written_notes_are_linted`). Notes on the secrets deny list are linted too, for links and frontmatter, since lint is local and nothing goes to a model. `sources/` (converted documents) is skipped for links; `templates/` isn't notes.

Each finding has a check id, a severity, the vault and path, a line where there is one, a message, and a suggested fix as plain text. **No automatic fixes**: a fix needs a `source`, and lint is neither Claude nor DeepSeek, so each fix is Mohamed's, in Obsidian.

| Id | Severity | Check |
|---|---|---|
| `link-dangling` | error | A wikilink (body or `related`/`shared_refs`/`project_refs`, in each key's own scope) that resolves to nothing. |
| `link-ambiguous` | error | A wikilink matching more than one note in its scope. |
| `link-root` | error | A wikilink to `AGENTS.md`, `CONTEXT.md` or a template. |
| `fm-list` | error | A list key (`schema.LIST_KEYS`) that isn't a YAML list, or has a non-string or stringified-list item. |
| `fm-required` | error | A typed note missing a key its type's package template has. ★ A plan with `asked` (made from Mohamed's own words) needs no `spec`: `schema.spared`, which writing a plan asks too. |
| `fm-value` | error | `created` isn't a date; `status` or `source` isn't allowed; `type` disagrees with the folder. |
| `name-question` | error | A question note without the `q-` prefix. |
| `name-plan` | error | A file in `plans/` not named `<slug>-v<N>.md`, or whose title isn't `# <slug> v<N>`. |
| `precedent` | error | An accepted plan whose `spec` or a decision's `note:` doesn't resolve, or that cites a decision that doesn't resolve or isn't accepted. |
| `code-forbidden` | error | A `code:` path that's absolute, has `..`, is under `.git`, `.obsidian` or the checkout's `vault/`, or matches the secrets list. |
| `code-dangling` | warning | A `code:` path not tracked on the checkout's HEAD (a file, or a folder holding one). |
| `section-empty` | warning | An empty `##` section in a decision note. |
| `types-json` | error / info | `created` or a list property missing from `.obsidian/types.json` or of the wrong type (error); extra properties Mohamed added in Obsidian (info). **Never byte-exact**: Obsidian rewrites the file whenever a property is added. |
| `role` | error | A note in `agents/` that can't work as an agent (a bad name, `owns` or `can_run`, a missing or too long "How this agent works", since commit 23.0 a pattern in `owns` that can't match any file a project could hold, or an empty `can_run` while a plan gives it a task that needs a command), or a project with no `orchestrator`. |
| `template-drift` | info | A vault template that differs from (or is missing beside) the package's, with `+n −m` lines. |
| `vault-shape` | error | `.obsidian` at the checkout's root, a symlink anywhere in a vault, or a `.git` inside a vault (the shared vault's own root `.git` excepted). |
| `note-stray` | error / warning | An empty note (zero bytes, or whitespace only) that a link resolves to (error, with how many): clicking a link that leads nowhere in Obsidian creates one at the vault's root, and the dangling link then resolves to it and stops being reported. An empty note nothing links to (warning). A note with only frontmatter isn't empty: it's a note started from a template. A written note at the vault's root beside the root files (warning). |

★ **One list of root files** (`schema.ROOT_FILES`, commit 16.0): `link-root`, `note-stray` and the propose-time link rule all read it at call time, and a test adds a file to it and checks that both checks agree.

Each check is a generator registered with `@check(id, severity)` over one parsed `Context` (every note read once, every registered vault's link catalog, each checkout's files on HEAD); 1,000 notes lint in well under 3 seconds. **Where it shows up:** `daedalus lint [project] [--all] [--json]` prints findings grouped by severity, then by file, and exits 1 if any is an error (0 otherwise; 2 for a bad project); `--all` lints every registered project and the shared vault once; `--json` is for scripts. `/lint [project] [--all]` is in the command registry, so the REPL and the browser's input box run it. On the page, each error has one place ("Fix", below), and the orchestrator can run the whole lint.

## Never say what isn't known (commit 22a)

★ **"Clean", "ready", "done" and "nothing to do" are shown only when they were checked; otherwise the page says what's missing.** For lint there are three answers, which the page calls "No small problems", "N small problems" and "Not checked for small problems" (commit 25d): clean, N errors, or **not checked**, with why (`errors.Code`, `Sorted.not_checked`): no linter named, its environment not built, a linter that broke down, a look that failed. A file left out (uncommitted, or on the secrets list) is counted: "No small problems, but 1 file not checked". **Check now** (`/lint --code`) builds the environment and looks. A command that didn't run says so and why (`describe.check_ran`), never "exit None".

★ **Whether what was decided was done** (`terminal/followed.py`). When a plan's task is done, before it joins, the orchestrator reads its change beside every decision that applied and says followed, not followed or can't tell, quoting the lines it judged by.
- **What applied comes from the records** (`followed.applying`): the plan's own decisions and those it links, decisions made for this plan or an earlier version, Mohamed's answers while it ran, and the answers that task got. ★ Never one that only mentions a file the plan touches (commit 23.0): ten of those, which nobody could judge, once stood above the three that mattered. The agent is told them in every try, and the plan's page lists them before it runs.
- ★ **The server checks that every quoted line is in the diff and that at least one was changed.** Otherwise the verdict is "can't tell".
- **"Not followed" goes back to the agent once**, and costs a try. If nothing after it is finished, the finished try stands (`Loop.keep`).
- ★ **Nothing is "followed" before the work is finished** (commit 22g). While a task a decision applies to isn't done, it's "not checked yet"; one that wasn't followed is still said at once. And tests that expect what was decided don't show that the code does it: the verdict on a task that only writes tests counts only where no task that changes code was judged.
- ★ **It never blocks a merge.** What wasn't followed, can't be told, or wasn't checked ("Not checked against N decisions", with why) leads the merge item's facts, never behind "Show all", labelled as the orchestrator's judgement. Not followed comes first, then followed; "can't tell" is one line with a count (commit 23.0).
- One call with no tools, on the orchestrator's own budget (`Orchestrator.judge`). Parts that finish together are checked together (`Lane.check`). ★ A check the budget refuses while others run is asked again with nothing beside it, because what those only hold back isn't spent; the budget is used up only when that one is refused too. The terminal has no orchestrator, so there nothing is checked, and it says so. ★ A reply that was cut off is no answer: it's asked once more with more room (`agent.more_room`), as a turn of its own with its own time, so what waits goes first. Cut off again, it's "not checked", and why.

★ **A summary is old once what it's about moved** (commit 23.0, `planpage.outdated`): the plan was merged, a "Bring up to date" landed, a try finished, or `main`'s code changed. Then the page shows the facts alone and says why, everywhere the summary shows, and the orchestrator is woken to write a new one.

## Lint once more after a plan's last task (commit 23.0)

Three import-order errors reached a project's `main` although every task was clean. The cause: a test that imports a module nobody has written yet is in order, because the linter takes the name for a package from outside. Once the module is there, the same unchanged test isn't, and the task that wrote the module never touched the test.

★ So `terminal/lastlint.py` lints every file the plan changed once more, on the final code, before the final suite. New errors go to the last task's agent that listed the file, in a copy of the plan's branch, with Fix's own limits (2 tries, $0.05) and Fix's checks: a fix that checks less never joins. ★ What's left, or a look that couldn't run, is beside Merge, never behind "Show all", and it never stops the plan. `plan_lints` keeps what was found and left.

★ **A page's linter** (commit 26a) is a `[[check]]` of kind lint; ESLint is the one Daedalus can read. Each linter looks only at the files it covers. It runs in copies, never in his own checkout, and the page says so. None is ever brought in unasked.

## Fix: errors nobody is working on (commit 21a)

`app/errors.py` puts every lint error, in the notes and in the checkout's tracked code as committed, in exactly one place:

| Where the error is | Where it shows |
|---|---|
| A file a role `owns`, or a note in `concepts/` or `components/` that role wrote last | That agent's window, with **Fix** while it's idle and no plan runs; its card says how many there are (commit 23b) |
| Decisions, plans, roles, goals, shared notes, and anything else only Mohamed changes | One `lint` item in Decisions, each error with its suggested fix. No button: he fixes it in Obsidian. It's there exactly while an error is |
| Anything else | The orchestrator's window, and its card |

The look runs in the background after something is written. It never builds a project's environment, so code is looked at once a plan was approved there. A file with uncommitted changes is left out.

★ **Nothing starts by itself.** `/fix <agent>` runs on his click, or on the card the orchestrator's `act fix` puts up. `terminal/fixes.py` is the coding loop with a narrower rule: 2 tries, $0.05, its own copy (`fix-<agent>`), at most 20 errors, whole files at a time. It writes only the files with the errors, and with no click only the notes it was given (`Session.notes`). Done means: those errors are gone and none was added or silenced; nothing else changed; every test is still there and still passes; and no test checks less (`fixes.weakened` counts each test's checks and skips).
- Code comes back as a merge item, and Merge tests it with main first, as for a plan. While it waits, Fix isn't offered again: the agent's window links to the item. A note is fixed in place, with Undo in the agent's window.
- An unfinished fix keeps its copy, and `/plans` names it. One that was stopped goes on when Fix is pressed again; `/goal resume` never takes it.
