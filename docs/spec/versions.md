# What enters the project, and what's done to it

The version actions (commit 25). Read [plans.md](plans.md) for how a plan is built and tested first.

## The version actions (commit 25.0)

Everything that changes the project itself is one of these, in `terminal/versions.py`, `sending.py` and `trying.py`. ★ No model writes or runs a git command: one picks an action, and the server does it. `app/versioning.py` says when he's asked first; `/version` is the one command.

| Action | What it does |
|---|---|
| `add` | Puts a plan's work, a fix or a copy of his into `main`: the two are put together beside the project, the whole suite passes on that, and `main` moves to exactly what passed. |
| `out` | A new commit that undoes it. Its branch and its commits stay. |
| `aside`, `pickup` | It's neither built on nor added until he picks it up. |
| `try`, `stop` | Runs it in a folder of its own, in the agents' sandbox. |
| `back` | A new commit with the code as it was then. ★ `vault/` stays as it is now. |
| `copy` | A branch and a folder of his, in `~/daedalus/copies/<project>/`. |
| `send` | A normal push of `main`, after the checks below. |
| `tidy` | Removes the folders whose work is fully in `main`. |
| `keep` | His unsaved edits that are in the way, saved in a copy, only when he says yes. |
| `drop` | Removes the folder of a copy of his, finished or not. ★ Always asked first. Everything in it is saved on its branch before, new files too, and undoing it brings the folder back. What git ignores there goes for good, and he's told which files that is (commit 25e). |

**Nothing is ever lost**
- ★ **History is never rewritten.** `core/history.py` makes every change as new commits beside the checkout (`merge-tree`, `commit-tree`), and `history.land` is the only thing that moves `main`: `git merge --ff-only`. No reset, rebase, amend or forced push, in any path; a test looks at the git calls that are really made.
- ★ **Adding back** what was taken out undoes the undo, then brings in whatever is newer on its branch. Git calls that branch merged already, so a plain merge would bring nothing and say it worked. Every file is checked (`_is_back`) before anything is said.
- ★ **Taking out what later work needs** is tried on the side first. If the tests fail or git can't undo it, nothing changes, and he's told what else would have to come out with it (looked for up to 3 times). A yes takes them all out.
- ★ **His unsaved edits** are never touched, overwritten or included. Only edits to files the change touches are in the way (a file git ignores counts), and unsaved changes to `uv.lock` and `daedalus.toml`, which decide how the tests run. Edits anywhere else stay as they are and stop nothing.
- Commits he or Claude Code made are steps like any other (`step:<commit>`), and can be taken out.
- ★ **A crash leaves it before or after.** `core/versions.py` writes an action down as `moving`, with both commits, before `main` moves; `recover` finishes it or puts the files back at the next start. A file that's neither version is his, and is left alone.

**When it acts, and when he's asked**
- It acts when he asked, one thing fits, and it can be undone. What it did carries **Undo**, which works once.
- ★ It asks once before sending, going back, tidying up, moving his edits, removing a copy, letting something go that looks like a key, and anything about more than one thing (`MANY`: adding, taking out, setting aside, picking up).
- ★ A press and a yes carry what he was shown (`versions.seen`: the code on `main`, and each thing's newest commit and state). If that changed, nothing happens and he's told. A newer question replaces the open one, so an old yes never answers it.
- What's said is made from the record after the server did it (`describe.version_done`).

**Sending to GitHub.** It fetches first. What GitHub has that isn't here comes in like other work, tested, and is never overwritten. ★ Every version of every file that would be sent is looked at, so a key that was taken out again is still found: private keys, the usual API keys, sign-in keys, passwords written in code, in an address or in a settings file without quotes, and files on the secrets list. The same content in two files is looked at under both names. One hit stops it, naming the file and the kind of thing, never the thing itself.

★ **A key is looked for before work goes in, too** (commit 25e): what was in `main` once is in its older versions for good. His standing setting doesn't add such work; it waits for him. ★ **The way on is his alone:** he says that it isn't a real one, or that it no longer works (`safe`, kept as an action with git's names for exactly that content, `versions.said_safe`). It sends nothing by itself: he's asked about sending after that. One changed letter and he's asked again. The search can miss a key, and nothing may say a project has none.

★ **Whether it was sent is GitHub's word, never a guess** (commit 26.0, `terminal/sending.py`). The record says what it's about to send before git starts. When the line goes, or Daedalus closes in the middle, GitHub is asked what it has, twice, 3 seconds apart, since a push can arrive after its connection ended. It has it: "sent". It hasn't: "not sent". It doesn't answer: "I don't know yet whether it arrived", and it's asked again when Daedalus starts and before the next send. A refused login is said as one, with what to do. Git runs in a process group of its own that ends with Daedalus.

**Who can see it.** That is asked without his login; without a clear answer he's told it isn't known.

**Trying.** How the project starts is his setting alone (`/start`, in the state folder, so no plan can change it). ★ It runs through `runner.prepared`, the same sandbox as every agent's command, in a folder that's gone afterwards. The start line is one program: anything that needs a shell is refused with why. A web page gives a link. ★ Opening a page on this computer is off until he says yes to being asked (`pages`, a setting per project that nothing else sets): it's for what he tries, and the agents' own commands keep to `allow_localhost` in `daedalus.toml`. A program for the terminal gives the line to type (`daedalus try <project> <what>`). It ends when he stops it or Daedalus closes; what a crash leaves is ended at the next start. ★ **Two or three parts** (26a), a server and a page, are one line each; they start together and end together, whoever ends first, with everything they started. The link is shown once something answers there, and it's the page's. With no start line yet, he's offered what the project's own `package.json` names (`npm start`, `npm run dev`): one press, and only one of those.

## Finished work is added, and he's told (commit 25.0)

★ His standing instruction from Dec 29. `finished` is a setting per project, `add` (the start) or `ask`, and only he changes it (`/finished`). After every job and at startup, `add_finished` looks at each finished plan and fix, one at a time. All of this has to hold:
- the whole suite passes with today's `main`;
- it changed only files its plan names, and what Daedalus itself wrote for what he approved (26a, checked to the byte);
- no decision is "not followed" ("can't tell" doesn't stop it, and the message names it);
- it clashes with nothing, no question about it is open, and he hasn't edited its note;
- it was finished after commit 25.0 was here (`versions.since`). What waited before that is his to add.

★ The record says `standing`, never "approved". Two that finish together go in one after the other, the second tested with the first. One that doesn't go in says every reason, once, and is looked at again when something about it changes. What he set aside or took out never comes back by itself.

★ **What passing doesn't say is said** (commit 26a). The files that changed and no check covers, by what they are to him: "I couldn't check the page's styles." And when something people see changed (a page, a style, a picture, or a script a page reaches): "I can't judge how it looks.", with **See it**, which starts a copy.

## The version control agent (commit 25a)

He talks to it on the Versions page, and nowhere else: `app/versioncontrol.py`. It's built in. Its role note is `agents/version-control.md`, where he can change how it words its answers, and it's there without the note too (`roles.version_control`). It can't be paused, removed or given files. ★ `roles.load` never lists it, so it isn't on the graph, on a card, in "X of Y agents" or anyone's to ask. Its tokens show under its name.

**What gets something done.** ★ Only two things reach an action: a button he pressed, and his own words from his window (`hear`).
- What he wants is read by one call (`UNDERSTAND`) that's shown his words and which kind of thing just happened. ★ It never sees a title, a note, a file name or another agent's words, so none of them can ask for anything.
- Which thing he means is picked from a numbered list by a second call (`WHICH`), which can answer with numbers and nothing else. ★ If his words don't have a word of that thing's name in them, he's asked before it's added, taken out, set aside or picked up.
- `app/versioning.py` does it or asks first, and only then is anything said. A template says it, filled from the record. A plain yes, no or undo, and the page's own buttons, need no model.
- "It" with one thing that fits is that one. With two he's asked. ★ "Undo that" undoes the last thing done here; said again it asks, and never takes out a second thing.

**What it does with the rest of what he says**
- Something to build goes to the orchestrator in his words, as soon as it's free, and he's told.
- A question is answered from the history and the plans' states: who added each thing, what was checked, what it cost at DeepSeek, where his copies are, and when it was last sent (commit 25e). ★ The model words the answer, and what the records say is under it. An answer with a technical word is asked for again, then the records stand alone. It isn't, if he used such a word or asked for the technical version.
- How the project starts is kept only if the line is in his message, letter for letter. His switch for finished work moves only when he moves it himself.
- ★ **What limits a wish counts, whatever the model made of it** (commit 25e). `plain.conditional`, `plain.hearsay` and `_EXCEPT` look at his words beside the model:
  - "Everything except the map": what stays is found first, and never touched. If it can't be told what stays, he's asked.
  - "If", "when", "later", and what somebody or something else says or wants: nothing is done, and he's asked whether to do it now.
  - "Yes, but …" is no yes. The question stays open, and he's told what can't be done.
  - "Undo the map" undoes that, not the newest thing. More than one undo at once, or a name nothing was done with, gets the list.
- ★ **What he names is what he hears about.** If the action can't be done to it, he's told how it stands and offered the closest thing that can (`_instead`); nothing else is offered in its place. "My copy" is only ever about his copies. ★ **"Everything" is finished plans that passed, never a copy of his** (commit 26.0): one with changes in it is mentioned as left out, and "add it" with nothing but a copy there is asked about. A copy goes in when he names it, after the same tests. Several names with commas are several things, and one question.
- A name whose words are all in one thing's name and in no other's needs no second call, and "the map and the fares" is both.
- A copy has the name he gave it ("called …"), or "Your own copy", with a number when that's taken.
- When he's asked which one he means, no button stands out.
- A complaint without a wish ("I hate the new page") gets a question.

**Finished work**
- ★ **Merge items left Decisions.** What his setting added is told here, and is a row in "Handled for you" with **Take it out** and **Got it** until he has seen it. What needs him is on the Versions page (`needs`), and the number beside "Versions" counts it. ★ That comes from the records, so every finished thing is in one of the two, whatever was said about it.
- Two that change the same places: it asks the orchestrator which goes first (`order`). ★ The answer sets the order and nothing else.
- ★ **A clash is settled without him first.** It asks the orchestrator how the two fit, then the plan's own agents settle it with `/update`, by itself, once ([plans.md](plans.md)). A real choice becomes a decision like any other. If they can't, it's his, with **Have them settle it** and **Have it changed**.
- He sees each question to the orchestrator and its answer in the conversation. ★ Its words are shown and never carried out.

**Money.** `version_control_budget` in `[agents]`, $0.10 a day unless he changes it, inside the daily cap. Once it's spent it says so, and every button still works.

**Its words.** `plain.technical` finds the words he doesn't want: merge, commit, branch, rebase, conflict, HEAD, `main`, SHA, diff, push, worktree, repository, stash. A test looks at every template and at every message of the recorded conversations. The technical record is under "Every step".

**The recorded requests.** `tests/web/recorded/` has his requests in everyday words with what each should come to, and what the real model answered once. The suite plays those. ★ A changed prompt makes them stale, and a test says so: `uv run pytest -n0 -m model` asks the real model again, which costs about a cent.

## The Versions page (commit 25b)

`static/versions.js` is the page, `static/tree.js` draws the tree, and `static/treelayout.js` says where everything sits. `app/versiontree.py` makes the data. In the top bar it's beside Overview and Plans.

**The tree**
- ★ **It's the real history.** The thick line is `main`, read from git (`versions.points`): every step of it is on exactly one point, whoever made it. What no record of ours is about is one point per group, "Your own changes, December 20", and saved notes are small points.
- Each plan, fix and copy is a line from where its work started. It comes back at the step that added it, with a dot for each finished part. A line that's still being worked on, or waits for him, reaches Now.
- ★ **The state is written beside every line**, and comes from the run's own record (`versiontree.state`): Being built, Final checks, Ready to add, Stuck, Set aside, In the project, Taken out but kept, Yours to play with. "Ready to add" shows only when it's waiting for his word. One with a question in Decisions is Stuck, and leads to it.
- ★ **No two names overlap, and no line crosses a name.** The layout is pure. What doesn't fit gets more room and the tree scrolls sideways; it never drops a name. A test draws 160 generated histories, of up to 60 plans, at three widths, and measures what was drawn.
- It shows the last 12 additions and everything unfinished. "Earlier" opens the rest.
- It opens on Now, and stays there until he scrolls away, in a window made narrower too. What's added draws itself back in over 0.9 s, once, and not with reduced motion.

**What he picks** shows below, read then (`/api/version_item`): one sentence, its state, what was checked, and buttons. A button sends `versions_press`, or only opens a place on the page.
- ★ **"It works together with everything already in the project"** is said only of the very code a whole run of the tests passed on. For what's in, that's the code of a tested step that's the same as today's. For what isn't, its last check has to have run on today's code. Any newer code, by hand too, and it's gone until it's tested again. Notes aren't code.

**By keyboard** the tree is one stop: the arrows go along it, Home and End to its ends, and Enter picks. "The same as a list" says all of it in words, for a screen reader or anyone.

★ **It's there within two seconds.** What Daedalus does is told at once; what's done by hand or in another process is seen by the watcher, which looks every second.
