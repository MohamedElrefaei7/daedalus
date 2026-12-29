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

**Nothing is ever lost**
- ★ **History is never rewritten.** `core/history.py` makes every change as new commits beside the checkout (`merge-tree`, `commit-tree`), and `history.land` is the only thing that moves `main`: `git merge --ff-only`. No reset, rebase, amend or forced push, in any path; a test looks at the git calls that are really made.
- ★ **Adding back** what was taken out undoes the undo, then brings in whatever is newer on its branch. Git calls that branch merged already, so a plain merge would bring nothing and say it worked. Every file is checked (`_is_back`) before anything is said.
- ★ **Taking out what later work needs** is tried on the side first. If the tests fail or git can't undo it, nothing changes, and he's told what else would have to come out with it (looked for up to 3 times). A yes takes them all out.
- ★ **His unsaved edits** are never touched, overwritten or included. Only edits to files the change touches are in the way (a file git ignores counts), and unsaved changes to `uv.lock` and `daedalus.toml`, which decide how the tests run. Edits anywhere else stay as they are and stop nothing.
- Commits he or Claude Code made are steps like any other (`step:<commit>`), and can be taken out.
- ★ **A crash leaves it before or after.** `core/versions.py` writes an action down as `moving`, with both commits, before `main` moves; `recover` finishes it or puts the files back at the next start. A file that's neither version is his, and is left alone.

**When it acts, and when he's asked**
- It acts when he asked, one thing fits, and it can be undone. What it did carries **Undo**, which works once.
- ★ It asks once before sending, going back, tidying up, moving his edits, and anything about more than one thing.
- ★ A press and a yes carry what he was shown (`versions.seen`: the code on `main`, and each thing's newest commit and state). If that changed, nothing happens and he's told. A newer question replaces the open one, so an old yes never answers it.
- What's said is made from the record after the server did it (`describe.version_done`).

**Sending to GitHub.** It fetches first. What GitHub has that isn't here comes in like other work, tested, and is never overwritten. ★ Every version of every file that would be sent is looked at, so a key that was taken out again is still found: private keys, the usual API keys, passwords written in code, and files on the secrets list. One hit refuses it, naming the file and the kind of thing, never the thing itself. Who can see the repository is asked without his login; without a clear answer he's told it isn't known.

**Trying.** How the project starts is his setting alone (`/start`, in the state folder, so no plan can change it). ★ It runs through `runner.prepared`, the same sandbox as every agent's command, in a folder that's gone afterwards. A web page gives a link, which needs `allow_localhost`; a program for the terminal gives the line to type (`daedalus try <project> <what>`). It ends when he stops it or Daedalus closes; what a crash leaves is ended at the next start.

## Finished work is added, and he's told (commit 25.0)

★ His standing instruction from Dec 29. `finished` is a setting per project, `add` (the start) or `ask`, and only he changes it (`/finished`). After every job and at startup, `add_finished` looks at each finished plan and fix, one at a time. All of this has to hold:
- the whole suite passes with today's `main`;
- it changed only files its plan names;
- no decision is "not followed" ("can't tell" doesn't stop it, and the message names it);
- it clashes with nothing, no question about it is open, and he hasn't edited its note;
- it was finished after commit 25.0 was here (`versions.since`). What waited before that is his to add.

★ The record says `standing`, never "approved". Two that finish together go in one after the other, the second tested with the first. One that doesn't go in says every reason, once, and is looked at again when something about it changes. What he set aside or took out never comes back by itself.
