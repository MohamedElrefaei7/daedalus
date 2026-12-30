# Plain words

What Mohamed reads of a plan or a decision, who writes it, and what's checked before he sees it. [Where every section is](README.md).

## Plain words (commit 23d)

**He should know what a plan adds, or what a decision needs, within ten seconds, without knowing the code.** The writer's text comes first and the records are one press away, under "More detail". `tests/web/test_plain_text.py` holds the whole text of a plan in each state and of a decision of each kind.

**Who writes it.** Claude writes a plan's, as fields of `submit_plan` and `revise_plan`. The orchestrator writes a decision's, with `escalate` and `summarize`. ★ Neither writes a fact: the order, the states, the costs, the checks and who waits come from the records.

| A plan's field | What it says | At most |
|---|---|---|
| `title` | what it's called | 80 |
| `summary` | what it does for whoever uses the project | 140 |
| each task's `adds` | what there will be: "A sign-in page", not "Implement auth views" | 80 |
| `choices` | `{decision, question, options, suggested?}`, one for each decision whose basis is `new` | question 90 |
| each option | `{name, good, but, changes_tasks}`: what he gets, and what he gives up. ★ The first is what the tasks build | name 40, others 80 |
| `suggested` | `{why, basis}`, for the first option | 120 |
| `leaves_alone`, `not_included` | what stays as it was, and what isn't part of it (a list) | 140 a line |

A decision has `headline` (90), `why` (160), the same options with `work` in place of `changes_tasks`, and `suggested` with `option`, its number. What an option may say is in [Options side by side](#options-side-by-side-commit-25c).

**What's checked** (`core/plain.py`, ★ every pattern and every word in that one file): the length, one line, and no paths, file, function or test names, ids, SHAs, code marks, wiki links or Daedalus's own words. ★ **The checks catch garble. They can't tell whether a sentence is true or clear**, and nothing may say they do. A name that looks like any product's (`TripStore`, `GitHub`) passes, since the project's own users may know it. Activity windows, "More detail" and logs aren't covered.

- ★ **A text that fails goes back to its writer with every reason at once. The second time it's taken** (`plain.TRIES`), and what fails is made from the records (`plain.made`), under the label "Written from the task list" or "Written from the records". So an item or a plan always reaches him. Claude is told which fields aren't in its words (`not_in_your_words`).
- ★ **The page checks again when it shows a text**, whatever let it through: a note edited by hand, or a plan from before 23d. Those get the label. No call is spent on rewriting them.
- `plain.counts()` says how many texts and fields were sent back, and how many were made from the records in the end.

★ **"I'd pick this" needs a basis he can check**: an accepted decision or practice, what he asked for (the plan's spec), or a file; for a decision, the plan too (`plans.basis_of`, `orchestrator.check_basis`). It's looked at again when the page is shown, so a decision that's superseded takes the suggestion with it. ★ It's advice only: nothing is picked for him, and Approve waits until he has chosen (commit 26c, [idea.md](idea.md)).

**A plan's page** (`app/plainplan.py`), in this order: its state, title and one sentence; where it is; what it adds and who does it; his choices; which of his decisions it follows; what it leaves alone; the cost, with **Approve and start** and **Ask for changes**, which stay in view; "More detail", with where each line comes from; and, closed, what he didn't ask for (commit 26c). A card on `/plans` has the title, the sentence and who adds what.

- ★ **The groups are the tasks' real order** (`plainplan.levels`): nothing in a group waits, directly or through others, for something else in it. "At the same time" is said only of as many as may work at once (`max_agents`), and an agent does one part at a time. Once it stops, the groups are Added, Stopped and Not started.
- ★ **A time is given only from this project's own finished plans**, otherwise only the budget: "Up to $0.30".

**A decision** (`app/waiting.py`): which of the four kinds it is (Your call, Something is stuck, Worth remembering?), the question, why he's asked, what was checked, the options side by side, a field for his question or his own answer, who waits and whether the others go on.

- ★ **Claims are only what was checked** (`describe.tests_check`, `followed_check`). "Every test that passed before still passes" is the plan's final check. A run whose own words say something failed is never called passed.
- A plan that failed, or finished and can't be merged, is an item of its own, with **Have Claude change the plan**.

## Everyday words everywhere (commit 25d)

Overview, Plans, Versions, Decisions, "Handled for you", the add-an-agent form and every message from a template say add, take out, set aside, copy, clash, your project and send. ★ They never say merge, commit, branch, rebase, conflict, HEAD, `main`, SHA, diff, push, worktree, repository or stash, nor Daedalus's own words for how it works (lint, suite, iteration, precedent, proposal, preflight, an exit code). `plain.not_for_a_page` has the list, and [words-commit-25.md](../words-commit-25.md) what each sentence was before.

- **What stays technical:** "Every step", a plan's "More detail", the logs, what a slash command he typed answers, a note's own text, and the names of files. ★ A sentence in `describe.py` that has such a word is on the list in `tests/web/test_everyday_words.py` (`ON_PURPOSE`), with why no page shows it. That test also opens every page in every state.
- **What a button answers** is said plainly (`describe.on_page`): commit ids are left out and the words are swapped. A change in a note (`@@`) isn't touched.
- ★ **The conversation follows the same words** (`plain.spoken`, `Agent.wording`). A reply that has one is asked for again, once. The second time the server swaps the words (`plain.swapped`). The names of his things and of files stay. ★ A record's id, and the folders on the way to a file, are treated the same as such a word (`plain.inside`, commit 25e). **When he uses such a word himself, or asks for the technical version, he gets it.** In the terminal nothing is changed.

## Options side by side (commit 25c)

**A choice of his looks the same everywhere** (`app/compare.py`, `static/compare.js`): in a decision and in a plan. Two or three options beside each other, each with its name, **You get**, **You give up**, **Extra work** and **Choose this**; under each other on a narrow panel. The suggested one is first, marked "I'd pick this", with one line on why and what it rests on: the note opens, and anything else is named. ★ Nothing is picked already, in a decision or a plan (commit 26c).

- ★ **An option says what he, or whoever uses the project, will notice.** The kinds in `plain.CHOICE` also refuse the words about how it's built (`plain._BUILDING`): test, step, task, file, function, error code, and those of commit 25a. What's made from the records has something else in their place.
- ★ **The server sets "Extra work"**, never the writer. The writer lists what would have to be done for the option (`work`: `[]`, or a list of `{files, budget_usd}`), and `compare.extra` works it out: **None** for nothing, **Small** when it's all in the files the part that asked may change and fits what's left of what the plan may cost, **Big** otherwise, and when there's no plan. A list that's missing or can't be read is sent back. In a plan, `changes_tasks` says it: Big, since the plan goes back to Claude.
- ★ **"You give up" is never empty**, and "Nothing" is refused unless the extra work is None. An old option without it says it isn't written down.
- ★ **Without a basis that holds, no option is marked**, and it says "I don't have a favourite here."
- With more than three, he sees the suggested one and those that differ most from it and from each other (`compare.shown`, by their words, so it's always the same three), and it says there are others.
- ★ **There's no "More detail" on a decision, a stuck plan or a check-in** (`waiting.NO_MORE`). Who asked, what was tried and the errors are on the plan's page and in the activity history, and `facts` still carries them to the orchestrator. The other kinds keep it: what's under it is what he has to look at (the notes to fix, the lesson itself, how to raise the cap).

**The field under them** (`app/about.py`; the action `about`, `/about <id> <words>`, his alone) takes a question or his own answer:

- ★ **A question gets an answer, and the decision stays open**, whatever a model makes of it. What reads like a question is one (`about.read`).
- Naming an option, or its place ("the second one"), chooses it, without a model.
- His own answer closes it, word for word, only when nothing in it reads like a question or a doubt **and** the model, asked once, takes it for an answer too. ★ The model chooses nothing: what's saved is what he wrote.
- ★ **What isn't quite his answer isn't saved** (commit 25e): one with a question mark, a condition, somebody else's wish ("Backend wants the second"), "try again", or "forget it" (`plain.hearsay`, `conditional`, `again`, `leaves`). He's asked. Only an option's exact name counts with a question mark in it.
- ★ **Leaving a stuck plan starts nothing** (commit 25e). "Drop it" under one, the button **Leave it as it is**, and an option that says nothing more is done (`work: "end"`, `plain.ends`) set the plan aside. None of them asks Claude for anything, spends or throws away. Picking it up again brings the item back. Before other words of his go to Claude, he's told that they start it.
- Why a plan stopped is in what an answer rests on (`about._stopped`).
- Anything else, and everything while no model answers, is asked about: "Is that your answer: “…”?", with a button (`/settle <id>`), which saves the words the server kept.
- The answer to a question comes from the item's facts, in plain words. One that has a refused word is asked for again, then replaced by the reason he's asked. ★ He gets the technical version when he uses such a word himself or asks for it.
- What was said is kept with the item (`item_talk`). For a stuck plan his answer goes to Claude (`/change`). In the terminal `/answer` refuses a question, and saves nothing.

## His picks, and asking for changes (commit 23d)

**Approve and start** sends his pick for each choice, by number (`/approve <id> --pick 1,2`, then `/run`). ★ Every choice is answered, by an option that's there, or nothing is approved. ★ Since commit 26c none is picked in advance: until he has, the button waits and says what's missing (`plans.NotChosen`). ★ A new decision Claude wrote no choice for is shown as a choice with one option, so nothing new is approved unseen.

- **A pick the tasks already allow** goes into every task's text ("Mohamed chose, for “…”: …") and is saved as his decision when the plan is approved.
- ★ **A pick that changes the tasks starts nothing** (`plans.choose_otherwise`). All his picks are saved as decisions in one commit, this version is rejected, and the request goes to Claude. The button says "Send it back to Claude" before he presses it.

**Asking for changes** (`/change <plan> <words>`, his alone: it has no act). `core/planning.py` keeps his own words until a version comes that answers them: `list_plans` gives Claude `mohamed_asked_for`, and `plan_status` gives `mohamed_asked_to_change`. A plan that waits for him is rejected with those words, so it can't be approved by mistake. One that ran keeps its work. A running or merged one can't be sent back. Asking again adds to what he asked before. ★ A request approves nothing and runs nothing. In the browser Claude starts on it at once ([planning.md](planning.md), commit 23e).
