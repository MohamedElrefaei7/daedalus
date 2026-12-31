# Planning with Claude

Read this before you change how Claude is started, what it can call or read while it plans, the orchestrator's part in a plan, or what happens when planning stops.

## The conversation (commit 23e)

Mohamed says what he wants (on the Plans page, or to the orchestrator in its window; `/plan <words>` and `/change <plan> <words>`, which are his alone and have no act). The orchestrator prepares a briefing, Daedalus starts Claude Code with it, and a plan comes out that waits for him like any other. `app/planner.py` runs it, `app/briefing.py` is the orchestrator's part, `app/connection.py` is what Claude can call, `terminal/claude.py` is the process, and `core/planning.py` keeps the records.

- ★ **His words are kept to the letter**: no trimming, no tidying, spaces at the end included. They stand between two random marks in the briefing, and in the plan under `asked`, which the server writes. A plan with `asked` needs no spec note, and needs no link when there's nothing to link to yet. A suggestion in it may rest on `"asked"`; a decision's basis is still precedent or `new`. Words a button sent (`describe.BUTTONS_WORDS`) or the server wrote are never called his own (`typed`).
- **The briefing** is written by the server: his words, his whole idea with what's still open in it ([idea.md](idea.md), commit 26c), the agents and what each may change, the programs a task may run, every accepted decision, the shared practices and lessons, the files and notes whole with a reason each, what's unclear, and the names of the other files. The orchestrator only chooses which files, why, and what's unclear, and each entry is checked against the path policy as Claude's. ★ A file is there whole or it's named as too long; only a whole one counts as read. ★ The orchestrator designs nothing.
- **Claude's questions** go to the orchestrator as a fact or a choice. ★ A choice is answered only from an accepted decision or practice, or from Mohamed's own words, quoted, what he asked for or his idea; a fact also from a file. The server checks that. Anything else comes back as "his to choose", without what the orchestrator would have picked, and the plan is refused until one of its decisions puts that question to him.
- **What code can check, code checks** (`plans.check`): the files, the agents, the order, a test for every task, precedent, plain words. ★ No file and no model can talk it out of one. Then the orchestrator looks at what's left: is everything he asked for in it, would a test catch the new behaviour, does it go against a decision. ★ A problem has to point at his exact words, a task, or an accepted decision, or it isn't taken.
- ★ **At most three rounds** (`planning.ROUNDS`). Since commit 24.0 a round is used only by a look that found something that holds. A later look is at two things: what it said before, and what Claude changed since (`briefing.AGAIN`, with the whole plan beside it to look things up in). ★ Everything is looked at again when his words, his idea, a decision or a file Claude has changed in between (`briefing.Seen`), or in a new conversation. ★ What it finds only then in words the earlier look had before it doesn't send the plan back by itself: it goes along with something that does, or to the top of Mohamed's plan. After the third round it goes to Mohamed, and what's still open is at the top of its page in plain words. When the orchestrator couldn't look, the page says that instead: it's never "it's fine".
- ★ **What Claude has is kept with its version** (`planning_files`, a sha256 each). If one of those files changed before the plan arrives, Claude is told and looks again, and that costs no round.
- **A change goes on in the same Claude session**, with the plan as it is and his words. If that session is gone, a new one gets the whole briefing, the old plan, and how its run went.
- **One conversation at a time.** A second press starts nothing and leaves no request behind. Every step is a row in `planning_steps`: one plain line, and the full text.

## What the orchestrator objects to (commit 24.0)

In 23's live check it said a correct plan had a bug backwards, and that took one of three rounds.

- ★ **An objection quotes the plan's exact words, says what's wrong, and points to evidence** (`review_plan`): his own words (`asked:`, or `idea:` since commit 26c), an accepted decision or practice (`[[...]]`), or lines of a file (`file:<path>:<first>-<last>`). The server looks both up (`briefing.in_plan`, `check_evidence`). The quote is compared without line breaks and YAML's quoting, and has at least 8 characters.
- ★ **Without both it's dropped and costs nothing.** The orchestrator is told once, in the same turn, so a slip can be put right. What still doesn't hold is dropped (`planning_objections`, status `dropped`), the panel says how many, and no round is used.
- **Claude may answer instead of changing the plan**: `submit_plan`'s `answers`, each with the objection's id, one plain line, and evidence of the same kinds. The orchestrator lets the answer stand, or names the id in `disagree`.
- ★ **It can't raise the same objection twice.** The same is: about the same thing and on overlapping words of the plan, or, once Claude has answered it, on the same evidence (`planning.same_objection`). One it raises again, or doesn't let go, is Mohamed's: both sides are at the top of the plan, and Claude isn't asked again.
- ★ **None of this proves that an objection is right.** It only makes a baseless one free.

## Starting and watching it on the page (commit 23f)

- **The Plans page starts with "What do you want to build?" and Plan it** (`static/talk.js`). What he typed goes out to the letter, as the `plan` action. ★ A second press starts nothing: the button waits, and the server refuses one as well.
- ★ **Asking the orchestrator does the same, with his words and not the orchestrator's.** Its act `plan_it` takes only a number: how many of his latest messages it needs, five at most (`/planning chat <n>`, `App.his_words`). They're joined as he typed them. A request of his starts one plan, and an event turn can't call it.
- **The conversation shows at the top of the page** (`planpage.talk`): one line per step, with the full text one press away, what goes on now, and Stop planning. ★ All of it comes from the records, so a reload changes nothing. While it goes on, "Planning with Claude" in the top bar leads there from anywhere.
- A paused one says why, with Try again. ★ Once the plan is ready the panel says so and leads to it, the steps fold away, the plan is the first on the page, and one item says it's ready. When he has decided about the plan, the panel goes.
- **"What Claude was given"** is on each plan's page: every file with its reason, then what Claude read itself with its reason, then what it was refused. ★ It's the plan's own `context_used`, written by the server. If something was missing, he says so in Ask for changes.
- ★ A note an agent wrote and Mohamed hasn't checked says so in the briefing too.
- ★ **A step says what was read** (commit 24a, `app/reading.py`), without a model call: a note by what its folder holds and its title, a file by what it says about itself at its top (its docstring, first comment, heading, or a `description` in the project's settings). If that isn't plain words, or there's none, the step names the folder. Reads that follow each other and differ only in number are one line: "Read 2 notes about past decisions". The files and why are one press away. A question with a path or a name in it is shown by its first plain sentence that asks something.

## Starting Claude Code (commit 23e)

The installed, unmodified `claude`, as checked on 2.1.358 ([the docs](https://code.claude.com/docs/en/headless)):

```
claude -p --output-format stream-json --verbose --input-format text --session-id <id> (or --resume <id>)
  --tools "" --strict-mcp-config --mcp-config <file> --allowedTools <the six> --permission-mode dontAsk
  --setting-sources "" --disable-slash-commands --no-chrome --system-prompt-file <file> --max-turns <n>
```

- ★ **His plan's login, never a key.** The child's environment is a list of what it may have (`claude.KEPT`), so a key, another provider or a setting nobody has thought of can't reach it. `claude auth status` is asked first, and the start-up message has to say `apiKeySource: none`. Daedalus never reads, copies or stores the login, and keeps nothing `auth status` says about the account. ★ `--bare` is never used: it ignores the plan login. The docs say it will become the default for `-p`, which is why every start is checked.
- ★ **The start-up message is what counts, not the flags** (`claude.check_start`): exactly `claude.TOOLS`, and only our connection. One tool more or less and Claude is stopped, and nothing it said is used. No call is answered before that check.
- **The briefing goes in on standard input.** The rules and how a plan is written are the system prompt, because Claude Code cuts a tool's description at 4,096 characters. It starts in an empty folder of its own, so no settings, hooks or `CLAUDE.md` of the project are loaded.
- ★ **The connection can only plan**: `read_file`, `search`, `read_note`, `list_decisions`, `ask_orchestrator`, `submit_plan`. It's HTTP on 127.0.0.1, on a port and with a token made for this conversation, in a file only he can read. It refuses a request with an `Origin` or another `Host`, and it ends with the conversation. Reads go through the path policy as Claude's, secrets list included, and each has a reason he can see.
- ★ **It never outlives Daedalus.** Its whole process group is ended with the conversation, and one a crash left is ended at the next start, found by its session id on its own command line (`claude.reconcile`).
- **No test may start the real one.** `core_conftest` puts a path that isn't there in its place; `tests/web/fake_claude.py` writes down what it was given.

## When planning pauses (commit 23e)

It pauses, with one item that says why, when Claude isn't installed or signed in, isn't on his plan, had the wrong tools, took more than `plan_minutes` (10) or `plan_turns` (40), is out of usage (and until when, if it says), ended early, when there's no DeepSeek key, when the orchestrator reached its budget or couldn't be reached, when he stopped it, and when Daedalus closed (`describe.PLANNING_PAUSED`, one entry for each).

- ★ **Only his Try again goes on.** Nothing is tried again by itself, and Daedalus never switches to a key or another model. Try again resumes the same session; each pause is an item of its own.
- ★ **Claude's cost figure is an estimate, not a charge.** It never goes into the ledger or toward the daily cap. The orchestrator's part does both (`run_id` `planning-<id>`, on the orchestrator's budget for one plan).
- The checkup says once that planning uses his normal Claude usage. The plan's page says which model wrote it.
- ★ **This is for Mohamed's own use, on his own login. Before anyone else uses Daedalus, check Anthropic's terms: each person needs their own login or key.**
- The Claude app stays as the way in when this can't be used: `list_plans` there still gives what he asked for, except what's being planned right now.
