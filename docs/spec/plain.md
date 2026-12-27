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
| each option | `{name, good, but, changes_tasks}`. ★ The first is what the tasks build | name 60, others 140 |
| `suggested` | `{why, basis}`, for the first option | 140 |
| `leaves_alone`, `not_included` | what stays as it was, and what isn't part of it (a list) | 140 a line |

A decision has `headline` (90), `why` (260), the same options without `changes_tasks`, and `suggested` with `option`, its number.

**What's checked** (`core/plain.py`, ★ every pattern and every word in that one file): the length, one line, and no paths, file, function or test names, ids, SHAs, code marks, wiki links or Daedalus's own words. ★ **The checks catch garble. They can't tell whether a sentence is true or clear**, and nothing may say they do. A name that looks like any product's (`TripStore`, `GitHub`) passes, since the project's own users may know it. Activity windows, "More detail" and logs aren't covered.

- ★ **A text that fails goes back to its writer with every reason at once. The second time it's taken** (`plain.TRIES`), and what fails is made from the records (`plain.made`), under the label "Written from the task list" or "Written from the records". So an item or a plan always reaches him. Claude is told which fields aren't in its words (`not_in_your_words`).
- ★ **The page checks again when it shows a text**, whatever let it through: a note edited by hand, or a plan from before 23d. Those get the label. No call is spent on rewriting them.
- `plain.counts()` says how many texts and fields were sent back, and how many were made from the records in the end.

★ **"Suggested" needs a basis he can check**: an accepted decision or practice, what he asked for (the plan's spec), or a file; for a decision, the plan too (`plans.basis_of`, `orchestrator.check_basis`). It's looked at again when the page is shown, so a decision that's superseded takes the suggestion with it. Without a suggestion nothing is picked for him, and Approve waits.

**A plan's page** (`app/plainplan.py`), in this order: its state, title and one sentence; where it is; what it adds and who does it; his choices; which of his decisions it follows; what it leaves alone; the cost, with **Approve and start** and **Ask for changes**, which stay in view; "More detail". A card on `/plans` has the title, the sentence and who adds what.

- ★ **The groups are the tasks' real order** (`plainplan.levels`): nothing in a group waits, directly or through others, for something else in it. "At the same time" is said only of as many as may work at once (`max_agents`), and an agent does one part at a time. Once it stops, the groups are Added, Stopped and Not started.
- ★ **A time is given only from this project's own finished plans**, otherwise only the budget: "Up to $0.30".

**A decision** (`app/waiting.py`): which of the four kinds it is (Your call, Something went wrong, Ready to merge, Worth keeping?), the headline, why he's asked, what was checked, the options, a field for his own answer, who waits and whether the others go on, "More detail".

- ★ **Claims are only what was checked** (`describe.tests_check`, `followed_check`). "Every test that passed before still passes" is the plan's final check. A run whose own words say something failed is never called passed.
- A plan that failed, or finished and can't be merged, is an item of its own, with **Have Claude change the plan**.

## His picks, and asking for changes (commit 23d)

**Approve and start** sends his pick for each choice, by number (`/approve <id> --pick 1,2`, then `/run`). ★ Every choice is answered, by an option that's there, or nothing is approved. ★ A new decision Claude wrote no choice for is shown as a choice with one option, so nothing new is approved unseen.

- **A pick the tasks already allow** goes into every task's text ("Mohamed chose, for “…”: …") and is saved as his decision when the plan is approved.
- ★ **A pick that changes the tasks starts nothing** (`plans.choose_otherwise`). All his picks are saved as decisions in one commit, this version is rejected, and the request goes to Claude. The button says "Send it back to Claude" before he presses it.

**Asking for changes** (`/change <plan> <words>`, his alone: it has no act). `core/planning.py` keeps his own words until a version comes that answers them: `list_plans` gives Claude `mohamed_asked_for`, and `plan_status` gives `mohamed_asked_to_change`. A plan that waits for him is rejected with those words, so it can't be approved by mistake. One that ran keeps its work. A running or merged one can't be sent back. Asking again adds to what he asked before. ★ A request approves nothing and runs nothing. In the browser Claude starts on it at once ([planning.md](planning.md), commit 23e).
