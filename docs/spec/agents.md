# Roles, messages between agents, the orchestrator, and working notes

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## Agent roles (commit 18b)

★ **A role is a note in the project vault's `agents/`, and nothing in the code lists the roles there are** (`core.roles`). The folder is read every time, so a new or changed note takes effect without a restart. The package has `orchestrator`, `backend` and `tests`; `/new` copies them. The file name is the agent's name in plans and in the feed.
- `status`: `active` or `paused`. `name` and `specialty`: what the page shows. `owns`: patterns of files it may write (`src/**`). `can_run`: programs it may run, each on `daedalus.toml`'s list. ★ One that isn't installed in the project is left out of what the agent is told and may run (`Role.missing`, commit 21), and Mohamed is told on its card and when he approves or runs a plan. A `done_when` that needs one refuses the plan, when it's submitted, approved and started. Submitting never builds the environment, so before the first build only approving and starting can tell. `source` is always `human`.
- ★ `## How this agent works` goes into its prompt, just before `CONTEXT.md` (so agents share the cached prefix). At most 4,000 characters: **a longer one makes the note invalid; it's never cut**.
- `orchestrator` must exist and owns nothing. `backend` takes a `/goal` or `/code` that names nobody.
- An invalid note is still shown, with a card that says what's wrong, and takes no work. Lint's `role` check says the same.
- ★ **Only Mohamed changes roles.** Every proposal into `agents/` is refused, when it's made and when it's applied (rule 5), a draft with `type: agent` is refused anywhere, and `/promote` refuses one. He changes `owns` in the checkup (`/owns`, commit 22e), which writes that key and nothing else. "Add an agent" on the graph (`/agent new`, commit 23c; the form is in [workspace.md](workspace.md#adding-an-agent-commit-23c)) makes one new note from the vault's template, with exactly what he entered, and commits it. It has no act, not even a card, so DeepSeek can't ask for it (`acts.MOHAMEDS`).

**Plans give tasks to roles.** Each task has `agent`, `after` (the task ids it waits for; it replaces list order) and `goal` (`green`: make the red test pass; `red`: write a failing test). `validate_plan` also refuses:
- an agent that's unknown, paused, invalid or the orchestrator, and a cycle in `after`;
- a file outside the agent's `owns` (a green task may still list its own red-test file; the error names who owns the file or, if nobody does, whose note Mohamed can add it to, commit 22e), and a `done_when` program outside its `can_run`;
- ★ **the same file in two tasks that could run at the same time**, that is, when neither waits for the other, directly or through other tasks;
- a red task that lists anything but test files, or with no green task that waits for it and protects its test files;
- a green task whose `done_when` would also run a red test nobody has made pass yet.

`read_context`'s manifest and `plan_status` list the agents that can take work. A plan approved before 18b stays as history; `/run` refuses it.

★ **When a red task is done** (`planrun.check_red`; its `done_when` isn't the judge). All must hold: the red test fails (12b's classification) in a temporary worktree at the task's start commit with only the test files copied in, so a change to the code can't be why it fails; only its listed test files and `conftest.py` changed; every test from the start is still collected, and every one that passed still passes; no protected path changed. **A red test that already passes is a check-in**: Accept (the behaviour is there: `satisfied_at_base`), Redirect (try again, with guidance) or Stop.

## Messages between agents (commit 19a)

An agent at work has two tools for the others (`core.messages`, `terminal.asking`):
- **`ask(to, question, about)`** needs an answer. `to` is a role or `orchestrator`; each file or note in `about` is checked by the path policy as the asker's own read. The asker's turn ends, and the same try, in the same conversation, goes on with the answer. **Asking uses up no try.**
- **`need_package(name, origin, use)`** (commit 26a) asks Mohamed at once, in the server's words: a package he hasn't approved is never the orchestrator's to allow.
- **`placeholder(what, rel_path, stands)`** (commit 26c) says that something he hasn't decided has something obvious in its place for now: [idea.md](idea.md). An answer to an agent may also rest on his idea (`idea:<his words>`).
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

- **It wakes for events, and never polls:** an agent's question, a task done, failed or at a check-in, a plan started, resumed or ended. Events that are waiting together share one turn. ★ **One turn at a time, and Mohamed's message goes before any event turn that hasn't started** (`Lane`). Checks of finished work are the exception ([lint.md](lint.md)): they have no tools and change nothing, so parts that finish together are checked together. An event turn waits for the ones that are running and goes before any that hasn't started; Mohamed's message waits for none.
- ★ **An event turn never gets the chat.** It's told the plan, its tasks as they stand, its decisions, what happened, and what already waits for him (an item with no summary comes with its facts). Its prompt (the `event` profile) is a preamble, `PLAYBOOK.md`, and the "How this agent works" of its role note, with no `CONTEXT.md`. A line about each event turn goes with Mohamed's next message, so it knows what it did.
- **Its tools**, in the chat and in an event turn: the read tools, `find_precedent`, `act` (16a, unchanged; an event turn can't run the free acts that move his session), and `answer(question, text, basis)`, `escalate(questions, title, headline, why, options, suggested, item)`, `save_for_claude(question, why)`, `tell(role, text)`, `brief(text)`, `read_messages()`, `summarize(item, headline, why, options, suggested)`, `rework(task, pieces)` (commit 25c, below), `order(items)`, `write_note` and `edit_note` (commit 19c). None changes a task's limits or its checks, a switch of his, or answers a check-in (`test_nothing_it_calls_changes_a_task_or_answers_a_checkin` calls every one).
- ★ **No answer without a basis** (`check_basis`): `plan:<task or heading>`, an accepted decision or practice (`gate.check_basis`), or, for a fact, `file:<path>`. Without one the answer is refused and it's told to escalate.
- ★ **A question reaches Mohamed whatever happens to it.** An event turn has 60 seconds and the asker waits at most 90. After an error, a stall, silence, or a spent budget, `items.hand_over` makes the question his, in one transaction and with no model.
- **Budget:** `[agents] orchestrator_budget` in `daedalus.toml`, default $0.25 per plan run, inside the daily cap (its calls carry the run id `orchestrator-<plan run>`). Once it's spent, event turns stop, its card says so, and Mohamed can still talk to it.

**What waits for Mohamed** (`core/items.py`, shown by `app/waiting.py`) is a list in the queue database, kept across restarts, at the top of the orchestrator's window. ★ An item stores no facts: they're read from the records every time it's shown, beside the orchestrator's summary and labelled apart from it. ★ Since commit 25c a decision, a stuck plan and a check-in don't show them: he asked for no technical content there. What's shown as fact on those (how much extra work, what was checked, who waits, what happens next) is still the server's, and the rest is on the plan's page and in the activity history. `escalate` can put several questions in one item; every question stays in its facts, and one answer goes to every agent in it. `/answer <item> <text>` (the item's buttons and field) writes the decision.

**"Handled for you"** (commit 24a; "Answered without you" on a plan's page) lists every answer given without him, by the orchestrator or another agent, with its basis. **Correct this** (`/correct <id> <text>`, his alone: it has no act) makes his correction an accepted decision and tells the agent.

While a plan runs, Mohamed can talk to the orchestrator, answer and correct (`status.talk`); the project can't change until it stops. The terminal has no event turns: there, and in `/code`, a question for the orchestrator goes straight to him.

**One list** (commit 19c). Everything that waits for him is an item, each made by the server when its record appears (`waiting.sync` follows the records):

| Kind | Its facts | His buttons |
|---|---|---|
| decision | who asked, each exact question, what's held up | the options, his own answer, Ask Claude |
| shared practice | the run and log it comes from, the whole text to be saved | Keep it (`/promote <proposal>`: applies and accepts it), Don't keep it |
| lint (commit 21a) | each error in what only he changes, with its suggested fix | none: he fixes it in Obsidian |
| cap (commit 22.0) | what's spent, what's paused, when it starts again, how to raise it | Resume, only once there's room; none raises the cap |
| failed (commit 23d) | the plan's run: which task stopped, its tries, its last error | the options (another way of working: `/rework`; else words for Claude: `/change`), Have Claude change the plan, or his own words |
| planning (commit 23e) | why planning paused, and his words | Try again, or Don't plan it |
| planned (commit 23e) | the plan the two wrote | read it, on its page |
| check-in | as the check-in's panel | exactly its choices, answered by its id |
| unanswered (commit 24.0) | what he asked, when the reply to it was cut off twice | Ask it again, or Leave it (`/again`) |

- ★ **No press lands on the wrong item** (commit 22b, `static/decisions.js`). A card that opens in place of the one he just answered takes no press for 1 second (`HOLD_MS`), and the page scrolls so none of its buttons is under the pointer.
- ★ **No accept, merge or approve button works in its first second on the screen** (commit 23.0, `static/careful.js`), wherever it is: an item, a card in the chat, a check-in, a plan's page. The browser says when the button came into sight, and out of sight and back starts again. A button that a change to the list moved starts its second again, so a new item never puts one under his press.
- ★ **What he kept can be taken back** (commit 23.0, `/takeback <note>`, his alone): on the card, where he kept it, for ten minutes, and later from "Handled for you", the panel's last card. The note stays, `superseded`, with the day he took it back, in one commit. ★ No agent gets it from its next call on, one at work included: an agent looks before each call whether the shared practices or lessons changed.
- ★ **"Got it"** (commit 24a, the action `got_it`, `/gotit`, his alone) clears a row of "Handled for you" for good, on every open page and after a restart (the queue's `cleared`). One more button clears all of them: ★ it sends the rows that were on the page as he pressed it, so what arrives a moment later stays. ★ It only ever clears what needs nothing from him (`waiting.got_it`): an answer that was given without him, a lesson or practice he kept, work that was added by his setting, or a plan that went on another way. Whatever the page sends, a question or a failure is refused, and then nothing is cleared. The answer, the note, the feed and the plan's page keep their records.
- ★ **A suggested answer is whole** (`items.unfinished`): the one he presses is saved word for word, so `escalate` refuses an option with a blank, an instruction to him or a question.
- ★ **A decision made from an answer can be found later** (`accept._decide`). ★ Since commit 24a its title is the question he answered, whole (`titles.question_of`: without where it was asked, never cut), and his answer is the note's first line. A plan's choices are saved the same way, with the option he picked. Only the file is named from the orchestrator's short `title`, or from the question (`accept.title_from`). What he was offered and didn't take is under "Rejected options", and Consequences names the tasks and files it affected, or says nothing is recorded yet.
- **Decisions from before that** get their question as a title with `/titles save` (his alone; `/titles` only shows them), in one commit, when the note has the question on record. ★ No file is renamed, so every link keeps working, and nothing from `## Context` down changes.
- ★ **After an answer the work goes on** (`waiting.after`). If the answer is all the plan was stopped for, the item says that the work goes on once he chooses, and it does (the action `answer_resume`: `/answer`, then `/run`, and the server checks again that nothing else is needed). Otherwise the item says exactly what's still needed, with a button to it.
- ★ **An item is there at once, with its facts.** Until the orchestrator's words come, and if they never do, its headline and why are made from the records and say so (commit 23d, [plain.md](plain.md)). A failed item leaves the list while a request to change its plan waits for Claude.
- ★ **The orchestrator can word an item (`summarize`), group questions (`escalate`) and order the list (`order`).** It can't remove an item, answer one, or hide a question that's in one.
- ★ **Finished work is never an item here** (commit 25a): it's on the Versions page ([versions.md](versions.md)). Lessons are practice items, at most 3 per plan run. A check-in's item lives as long as its prompt.

**Questions for Claude** (commit 19c). **Ask Claude** on a decision (`/claude`, his alone), or the orchestrator's `save_for_claude`, saves it. Claude reads them with `open_questions` and answers with `suggest_answer`; `read_context` and `plan_status` say how many wait. ★ **It's a suggestion**: the item shows it as "Claude suggests", nothing is written and no agent goes on until Mohamed accepts it or writes his own.

## When only the way of working changes (commit 25c)

Mohamed decided on Dec 29 that a change to how the work is done doesn't need him, when nothing he'd notice changes. `core/rework.py`. A part of a plan that failed is split into 2 to 4 smaller pieces, or gets more tries, and the plan goes on from what was finished.

- ★ **The server shows that it's the same; nobody's word counts** (`rework.differences`, between the version he approved and the new one). Every "What it adds" line, the files that may change, the title, the summary, what it leaves alone and what's decided are the same. The pieces together cost no more than what the part has left. Every check still runs whole, every test that had to fail and then pass still has to, nothing new may pass from the start, protected files stay protected, and the code style isn't checked less. The same agent does it, after what it waited for. Anything else, and anything that can't be shown, is his to decide.
- ★ **An approved plan is still never edited.** The change is the plan's next version, made by the server, checked like any other and written in one commit. Its record says "by his standing setting", or "Mohamed chose it", never that he approved it (`reworks`).
- ★ **At most twice for a plan without him** (`rework.MOST`). Then something bigger is wrong and he's asked. Only what went ahead without him counts.
- **It goes on by itself** (`Server.go_on`), as soon as nothing else runs, on the branch of the run that got stuck. What was finished comes along with its record and isn't done again. After his Stop nothing starts by itself but what he answers. One that can't start says why on the plan's page.
- **The orchestrator does it with `rework(task, pieces)`**, in its turn about the plan that got stuck. ★ While that turn lasts he isn't asked, and once it's over he is, unless it went on (`waiting.being_handled`, in memory only). The same holds between the end of the run and that turn (`waiting.going_on`, commit 25d). When every option it gives him is only about the way of working, the server takes the suggested one, or the first.
- **He's told** in "Handled for you", in words made from the records: "The calculator with buttons got stuck. I split the work into smaller pieces, and it's moving again." ★ It says that it's moving only while the new version's run is.
- **The switch** is at the bottom of Decisions, "When only the way of working changes": **Handle it, then tell me** (where it starts) or **Ask me first** (`/ways handle|ask`, `versions.SETTINGS`). With the second he gets the ways side by side, and it says that what he gets is the same. ★ Only his press or his command moves it or the one on Versions: there's no act or tool for either, and no reply reaches them.
- A check-in he scheduled himself in a plan still comes to him.

## Only what's true right now (commit 24.0)

It told Mohamed that a version "hadn't been removed" after he discarded it, and that "nothing has been built yet" while another version was finished. It had the conversation, and the one plan an event was about, and nothing newer.

- ★ **Every call of the orchestrator's ends with how every plan stands** (`app/standing.py`, `Agent(now=...)`): every version of every plan, in the Plans page's own words, read from the records just before the call. It comes after the conversation, says it's newer than anything in it, and is never kept in the history. A project with no plans gets none. If the plans can't be read, it's told to say nothing about them. After them comes what was added, taken out and put back lately, and on whose word (commit 25e).
- ★ **A reply that a plan outran isn't shown.** The states are compared when the first word would be shown, and again when the reply is whole. If a plan came, went or moved on, nothing in the reply is said or run, what was on screen goes, and it's written once more with the new state. If that happens again, he's shown how the plans stand, from the records, and no sentence of the model's. How many of a running plan's parts are done is told to it, and isn't compared.
- ★ **What it says about a plan has the records' line under it** (`Now.beside`, the transcript role `records`), written when it was said: the plans it names by reference, title or version number, or, if it only says "the plan" or what became of one, those that aren't settled. Its summary of the plan has one too, and a failed plan's card has how its other versions stand.
- While it plans with Claude it gets the same states, and its replies aren't compared: they're about the plan being written, and are checked by themselves ([planning.md](planning.md)).
- ★ **This can't catch every wrong sentence.** A reply can still misread what it was given, or be wrong about something that isn't a plan's state. The records' line beside it is what counts.

## Working notes without a click (commit 19c)

`core/freenotes.py`. The agents, the orchestrator included, write `concepts/`, `components/` and new `logs/` themselves, with `write_note` (a new note, always a draft) and `edit_note` (one exact replacement). ★ **Only the click is gone.** Each write is a queue row applied at once by the same `apply`: `Op.WRITE_NOTE`, the edit scope, the draft and link checks, the stale check, one path-limited commit `agent(<role>): …` with the trailer. A refused one is `failed`, tells the agent why, and never waits for Mohamed.
- At most 6 writes per task and 8,000 characters per note.
- ★ **A note with changes that aren't committed is never written over**: Mohamed is editing it.
- ★ **Never precedent, and marked wherever a model reads it**: "Written or changed by an agent (role), not checked by Mohamed" (`freenotes.mark`). Any agent's write marks the note, whoever wrote it first. ★ **Only Mohamed clears the mark** (commit 21), with **Mark as checked** in the note drawer (`/checked`, his alone, bound to the text he was shown): no agent's edit clears it, nor does his own in Obsidian, and a later agent's write brings it back.
- **Undo** (`/undo <id>`, his alone, in the agent's window) puts back what was there before that one write, in one commit of that path. If the note has changed since, nothing is written and he gets the diff.
- ★ **Claude has none of this**: it proposes, as before.
