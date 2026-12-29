# Technical words on the page: before and after (commit 25d)

Every sentence that had a technical word and that Overview, Plans, Versions, Decisions, "Handled for you", the add-an-agent form or a message from a template could show. `{…}` is filled in when it's shown. "Every step", a plan's "More detail" and the logs stay technical, and so does what a typed slash command answers. `tests/web/test_everyday_words.py` keeps it this way.

## Statuses, sentences and messages from templates

| Before | After |
|---|---|
| I accept {…} {…} as precedent | I accept {…} {…}, and every agent follows {…} from now on |
| out of iterations | out of tries |
| stopped: its work conflicts with the plan's branch | stopped: its work clashes with the rest of the plan |
| stopped: the whole suite failed | stopped: some tests fail once it's all put together |
| git has a commit to start from | The project has a saved state to start from |
| This git repository has no commit yet | Nothing in this project is saved in git yet |
| Commit something first: each plan works on a copy of the last commit. | Save something in git first: each plan works on a copy of what was saved last. |
| It's made from pyproject.toml, then committed. | It's made from pyproject.toml, then saved in git. |
| git ignores uv.lock, so its environment can't be told from the last commit | git ignores uv.lock, so its environment can't be told from what was saved last |
| uv.lock isn't committed as it is now | uv.lock isn't saved in git as it is now |
| It's brought up to date, then committed. | It's brought up to date, then saved in git. |
| uv.lock is committed and current | uv.lock is saved and current |
| pyproject.toml has changes that aren't committed. Commit them first, so the lock matches what's saved. | pyproject.toml has changes that aren't saved in git. Save them there first, so uv.lock matches. |
| It's made with pytest and what the agents' notes say they may run, then committed. | It's made with pytest and what the agents' notes say they may run, then saved in git. |
| Add it to the dependencies with `uv add --dev pytest`, then commit. | Add it to the dependencies with `uv add --dev pytest`, then save it in git. |
| No linter is named, so agents' code isn't linted | No program is named that looks for small problems in the code, so agents' code isn't looked at that way |
| To have it linted, add lint = "ruff check" under [sandbox] in daedalus.toml, with ruff in allow and installed. | To have one, add lint = "ruff check" under [sandbox] in daedalus.toml, with ruff in allow and installed. |
| Code is linted with {command} | {command} looks for small problems in the code |
| {program} is this project's linter, but it isn't installed | {program} should look for small problems in the code, but it isn't installed |
| Add {program} to the dependencies, or take lint out of daedalus.toml. | Add {program} to the dependencies, or take the line that names it out of daedalus.toml. |
| Correct pytest's settings, then commit. | Correct pytest's settings, then save them in git. |
| Correct the dependencies, then commit pyproject.toml and uv.lock. | Correct the dependencies, then save pyproject.toml and uv.lock in git. |
| Name only the folders with tests in them, then commit. | Name only the folders with tests in them, then save that in git. |
| {file} is there and committed. | {file} is there and saved. |
| Make or update {project}'s uv.lock and commit it | Make or update {project}'s uv.lock and save it in git |
| Add daedalus.toml to {project} and commit it | Add daedalus.toml to {project} and save it in git |
| uv works the lock out from pyproject.toml. Only uv.lock is committed. | uv works the lock out from pyproject.toml. Only uv.lock is saved. |
| Agents may then run pytest and what their notes say they may run, sandboxed. Only daedalus.toml is committed. | Agents may then run pytest and what their notes say they may run, sandboxed. Only daedalus.toml is saved. |
| Correct it, then commit. | Correct it, then save it in git. |
| Ready to merge | Ready to add |
| Not checked against main | Not checked against your project |
| Conflicts with main | Clashes with your project |
| Merged | In your project |
| Every task is done and the full test suite passed | Every part is done and all the tests passed |
| {…} in the project's main folder | {…} in the project's top folder |
| It's in main since {…}. | It's in your project since {…}. |
| {…} It only needs your merge. | {…} It only has to be added. |
| {…} But main changed in the same places since, so it can't be merged yet. | {…} But your project changed in the same places since, so it can't be added yet. |
| {…} But nobody could check whether it fits what's in main now. | {…} But nobody could check whether it fits your project as it is now. |
| Merged into main as {…} | It's in your project, as {…} |
| the plan was merged | the plan was added |
| main's code changed | your project's code changed |
| took back {…} in commit {…}: agents aren't given it from their next call on. The note stays, and says when | took back {…} ({…}): agents aren't given it from their next call on. The note stays, and says when |
| main has changed since this was tested. It will be tested again before merging. | Your project has changed since this was tested. It will be tested again before it's added. |
| This plan and main both changed the same lines in {…}, so it can't be merged as it is. | This plan and your project both changed the same lines in {…}, so it can't be added as it is. |
| {…} settles the conflict in a copy, in at most {…} tries and ${…}. main doesn't change until you merge. | {…} settles the clash in a copy, in at most {…} tries and ${…}. Your project doesn't change until it's added. |
| Bring {…} up to date with main: {…} settles the conflict in {…}, in a copy, spending real money | Bring {…} up to date with your project: {…} settles the clash in {…}, in a copy, spending real money |
| the plan's branch changed meanwhile | the plan's work changed meanwhile |
| Bringing it up to date didn't work: {…}. The plan and main are as they were. | Bringing it up to date didn't work: {…}. The plan and your project are as they were. |
| {…} brought it up to date with main in {…}, changing {…}. It's tested again when you merge | {…} brought it up to date with your project in {…}, changing {…}. It's tested again before it's added |
| {…}, what main changed: {…} | {…}, what your project changed: {…} |
| Every task is done, but whether it fits with main couldn't be checked: {…} | Every task is done, but whether it fits your project couldn't be checked: {…} |
| {…} with main as it is now: {…}{…} | {…} with your project as it is now: {…}{…} |
| the full test suite fails with main as it is now (exit {…}) | the tests fail with your project as it is now (exit {…}) |
| It wasn't merged, and main is unchanged: {…}. | It wasn't added, and your project is unchanged: {…}. |
| changed and not committed | with unsaved changes |
| Everything in it is already in main, so nothing is lost. | Everything in it is already in your project, so nothing is lost. |
| Cleaned up {…}, with nothing in them that main lacks: {…} | Cleaned up {…}, with nothing in them that your project lacks: {…} |
| {…} has work that isn't in main: {…}. Nothing was discarded. /wt drop {…} --force throws it away. | {…} has work that isn't in your project: {…}. Nothing was discarded. /wt drop {…} --force throws it away. |
| lint error | small problem |
| {…} got a clearer title, in commit {…} | {…} got a clearer title ({…}) |
| Merge {…} | Add {…} to your project |
| {…} ({…}) is done, and its work joined the plan's branch | {…} ({…}) is done, and its work joined the rest of the plan |
| The plan is done: every task finished and the full test suite passes | The plan is done: every task finished and all the tests pass |
| it conflicts with the others' work | it clashes with the others' work |
| the full test suite fails | some tests fail once it's all put together |
| Lint: checking | Looking for small problems |
| This project's daedalus.toml names no linter, so only its notes are checked | This project's daedalus.toml names no program that looks for small problems, so only its notes are checked |
| {…} has changes that aren't committed, so it wasn't checked | {…} has changes that aren't saved in the project yet, so it wasn't checked |
| What it changed is kept in {…}, and nothing was merged. | What it changed is kept in {…}, and nothing was added to your project. |
| This fix and main both changed the same lines in {…}, so it can't be merged. Ask the orchestrator to throw it away, then press Fix again | This fix and your project both changed the same lines in {…}, so it can't be added. Ask the orchestrator to throw it away, then press Fix again |
| The last merge didn't go through: {…} | It couldn't be added last time: {…} |
| {…}'s fix of its lint errors: press Fix to go on | {…}'s fix of its small problems: press Fix to go on |
| Lint: {…} | {…} in files no agent owns |
| Lint: not checked | Not checked for small problems |
| Lint: clean | No small problems |
| precedent (the mark on a decision) | agents follow this |
| t1, try 2 of 4 | A place to keep saved trips, try 2 of 4 |
| t2 waits for t1 | “X” comes after “Y” |

## The cards that ask for a yes

| Before | After |
|---|---|
| Task {…}: {…} — at most {…} iterations and ${…}; {…}. | Task {…}: {…} — at most {…} tries and ${…}; {…}. |
| {…} {…}:{…} with {…}'s proposal {…} ("{…}") and commit it to {…}'s git repo. | {…} {…}:{…}, as {…} suggests ("{…}"), and save it in {…}. |
| … {…} more diff lines (show_proposal shows them all). | … {…} more lines that change. |
| and make {…} new decision{…} binding precedent | and make {…} new decision{…} that every agent follows |
| Approve plan “{…}” ({…} v{…}): write it to {…}:{…}{…}, in one commit. | Approve plan “{…}” ({…} v{…}): save it as {…}:{…}{…}. |
| Merge {…} into your checkout of {…} ({…}) with a merge commit (--no-ff). Your checkout's files change. | Add the work in {…} to your project {…} ({…}). Your project's files change. |
| Branch: {…} | The copy it's in: {…} |
| Commits ahead of your checkout: {…} | Saved changes your project doesn't have: {…} |
| Uncommitted changes in the worktree: | Unsaved changes in the copy: |
| yes (not merged) | yes, and they aren't added |
| . It isn't finished: you'll be asked again before it merges. | . It isn't finished: you'll be asked again before it's added. |
| {…} has nothing to merge: it's no commits ahead of your checkout | {…} has nothing to add: everything saved in it is in your project |
| Its unmerged work is thrown away. | Its work isn't in your project, and it's thrown away. |
| Discard the work of plan {…}: its branch {…} and every copy its tasks left.{…} | Discard the work of plan {…}: {…} and every copy its parts left.{…} |
| Remove the worktree {…} ({…}) and delete its branch {…}.{…} | Remove the copy {…} ({…}, {…}).{…} |
| Branch: {…} | The copy: {…} |
| Commits not merged into your checkout: {…} | Saved changes your project doesn't have: {…} |
| Uncommitted changes: | Unsaved changes: |
| Merged: | In your project: |
| {…} has work that isn't merged: type the branch name to drop it | {…} has work that isn't in your project: type that name to throw it away |
| Answer the question {…} with "{…}": this writes an accepted decision (source: you) and marks the question answered, in one commit. | Answer the question {…} with "{…}": this writes an accepted decision (source: you) and marks the question answered. |
| Accept the inbox draft {…}{…} as status: accepted, in one commit. | Accept the inbox draft {…}{…} as status: accepted. |
| Convert {…} to markdown and commit it to {…}'s sources/ as a source note. Agents can read it, and anything they read is sent to DeepSeek. | Convert {…} to markdown and save it in {…}'s sources/ as a source note. Agents can read it, and anything they read is sent to DeepSeek. |
| Create a new project {…}: copy the vault template into {…}/vault/, commit it there, and register the project. | Create a new project {…}: copy the vault template into {…}/vault/, save it there, and register the project. |
| Create a git worktree for agents on a new branch agent/{…}, from {…}'s HEAD. | Make a separate copy of {…} for agents, agent/{…}, from what was saved last. |
| Run the coding loop on the goal {…} in a fresh worktree: DeepSeek edits code there until its check passes honestly or a cap stops it, spending real money. | Work on the goal {…} in a new separate copy: DeepSeek edits code there until its check passes honestly or a cap stops it, spending real money. |

## What a button says when it's done

| Before | After |
|---|---|
| {…} new decision(s) are now precedent. /run {…} runs its tasks. | {…} new decision(s), and every agent follows them from now on. /run {…} starts it. |

## What the server refuses, and why

| Before | After |
|---|---|
| plan: a proposal id | plan: its id |
| slug: a worktree slug | slug: which copy |
| That plan isn't finished and waiting to be merged. Nothing was merged. | That plan isn't finished and waiting to be added. Nothing was added. |
| no worktree {…} in {…} | There's no copy called {…} in {…}. |
| {…} has work that isn't merged: type the branch name exactly to drop it. Nothing was dropped. | {…} has work that isn't in your project: type that name exactly to throw it away. Nothing was thrown away. |
| {…} has work that isn't in main: type its name exactly to discard it. Nothing was discarded. | {…} has work that isn't in your project: type its name exactly to discard it. Nothing was discarded. |

## Buttons the page makes itself

| Before | After |
|---|---|
| Merge anyway | Add it anyway |
| Don't merge | Don't add it |

## Words changed as they come

What the orchestrator says to him, and what a button answers, can hold words nobody listed. The orchestrator is asked once to say it again; after that, and for a button's answer, the server swaps the word (`plain.swapped`): merge to add, commit to save, branch to version, worktree to separate copy, conflict to clash, rebase to bring up to date, stash to set aside, repository to project, diff to change, push to send, `main` and HEAD to your project, SHA to one of the records. Commit ids are left out.
