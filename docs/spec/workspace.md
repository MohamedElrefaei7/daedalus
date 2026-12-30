# The graph, the windows, the Plans page, and the activity feed behind them

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## The activity feed (commit 17a)

`daedalus.core.activity` records what each agent does, action by action, for the workspace to show. It has its own SQLite file, `~/.local/state/daedalus/activity.sqlite` (WAL, mode 0600), apart from the queue: it's written constantly and is safe to lose.

**What's stored.** `events`: a `start` row before each action and an `end` row after it, sharing a `span`, with the time (UTC, milliseconds), `project`, `agent`, `plan_run`, `task`, `iteration`, `kind` (`read`, `write`, `search`, `ask`, `answer`, `run`, `lint`, `say`, `state`), the end's `outcome` (`ok`, `refused`, `failed`), `target_kind`, `target`, and a `label`: one plain sentence from `describe.DOING`. The enum-like columns are foreign keys to reference tables, so a new value is a row. `transcript`: what the agent said, what Mohamed said, and a tool's result as the chat shows it. `open_spans` holds each start with no end yet, and the process that owes it.
- ★ **File contents never go into `events`, and no path is absolute.** A target is `vault:path` or relative to the checkout, or `(outside the project)`.
- ★ **An action on a file on the secrets list has no transcript**, whichever agent it was and however it ended.
- ★ **A transcript body is at most 4,000 characters, and a cut one says so** in its last line.
- Events are kept 30 days, pruned only when a front end starts (`activity.startup`), never during a run.

★ **Recorded at the lowest shared point**: the core functions (`@activity.recorded`, or `with activity.action(...)`) and the model client (`metered_call`, for `say`), never in each tool. A recorded function called by another is part of that action. The exceptions (`through=True`) are `read_context`, which also records each file it hands over, and a free `act`, whose command's own reads show. A search records the folder searched, never its hits. A command that exits nonzero is `ok`, because it ran; its exit is in the transcript (the coding loop's own checks included, `loop._with_its_result`). **A new tool needs a row in `tests/web/test_activity_feed.py`'s tables**, which call every tool of every client and expect a start and an end.

★ **Who is acting is context** (a `contextvar`), set where a session or a loop starts: `activity.acting(agent, session, plan_run=, task=, iteration=)`. Agents today: `orchestrator` (the chat, in the browser and the REPL), the role doing the work (`backend`, `tests`, …: coder mode and the coding loop; `coder` before 18b), `claude` (while it plans, and in its own app through daedalus-mcp). Old events may say `picker`. `activity.mohamed()` is his own work (a panel, a command he typed), which isn't an agent's and isn't recorded. With neither, the event says `unknown`, and `state_root` in `tests/core/conftest.py` fails any browser or MCP test that leaves one.

★ **The feed never stops an agent.** Nothing in it raises into an action. A write that fails is kept in memory (the newest 2,000) and tried again, in order, before the next one; `activity.behind()` says why, and the page shows it. `end` is written when the action raises, too. A process that dies mid-action leaves its spans open; each process holds an OS lock on `activity-procs/<id>.lock`, so `close_dead` can end a dead one's as `failed`, at startup and every 10 seconds while a tab is open.

**Reading.** `activity.since(id, project)`, `open_spans(project)` and `snapshot(project)`. Ids are given in commit order, so reading on from the last id seen misses nothing and repeats nothing. The browser gets an `activity` message: first a snapshot (the open spans, the last 200 events, and the last id), then every later event once. The server's own events wake the watcher at once, and other processes' (daedalus-mcp, the REPL) are looked for every 500 ms. Switching projects sends a new snapshot. `daedalus activity [project] [--follow]` prints the feed as sentences; like `ui` and `lint`, `activity` as the first argument is always the command.

## The workspace (commit 17b)

`/` is the workspace: the active project's graph with its agents in the middle, a card per agent, and a window per agent.

- **`app/workspace.py`** says what's shown, read-only: `graph` (`GET /api/graph`), `agents` (the `agents` message, sent when it changes once a workspace page has opened) and `transcript` (`GET /api/transcript?agent=&event=&row=`, with cursors). Every sentence is `describe.py`'s.
- ★ **`static/seats.js` decides every position**, agents included, and nothing else does (commit 23a; `app/layout.py` did before). See "A clear graph" below. The server says which folders and files there are, and how many of each folder's files each agent's role covers.
- **What's drawn:** the project's and the shared vault's notes, the checkout's tracked files, and files agents touched lately that aren't on main yet. ★ Never a secrets-list file; an action on one points at its folder. Links are folder membership, wikilinks, `code:` paths, and since 26a what a web file uses (`core/weblinks.py`: imports between scripts, and the scripts, styles and pictures a page or a style names; never a package or an address); how they're drawn is in "A clear graph". A folder with more than 400 files is one shape with a count, and only its active files appear.
- **The arrows** (`static/turn.js`, commit 18.0) and **the slots** (`static/slots.js`) are pure functions tested with `node --test` over thousands of random frames. ★ One arrow per open action, up to 6; one action also has a full-size arrow straight across; with nothing open for 1.2 s the two turn slowly. Arrows share the space fairly, never rest smaller than 18° a side, and ★ never overlap in any frame: an arrow that starts inside another's space has no size until the older one has eased aside. An agent waiting on Mohamed points at him instead (`asking`). Each action is visible at least 1.2 s, and with more than 5 waiting the graph skips to the newest. ★ Only the graph skips: a window reads the feed's file, which has every action in its real order.
- **Who appears:** every note in `agents/` (commit 18b), working or not, `orchestrator` first (today's chat session), then `claude` while its last read is under 10 minutes old. "X of Y agents chipping away" counts the roles with an open span, never Claude. Its words change at random about every 20 seconds while something works, never the same twice in a row (`static/phrases.js`, the list to edit), and a screen reader hears only the count; the orchestrator counts only while its chat is answering, not while a plan's joins and final suite run in its name. ★ An agent waiting on Mohamed isn't working.
- ★ **Only the orchestrator takes a message.** `say` carries `to`, and the server refuses anyone else; the other windows are view only. Unanswered cards, and every open check-in (`static/questions.js`, one box per id), are the first cards in the orchestrator's Decisions panel, with the server's facts (`confirm_request`'s `heading` and `facts`). They're answered by the same `card_response` and `confirm_response` as before, so nothing here is a new way to act.
- ★ **The orchestrator's window is two panels** (commit 20.0): Decisions and Activity, each scrolling by itself, with a divider between 30% and 70% that the browser remembers (`static/split.js`; storage that throws means half and half). Below 860 px they're tabs. The message box belongs to Activity.
  - **Decisions** (`static/decisions.js`, `items.js`): a card per item, one open at a time. An open one always shows the orchestrator's summary, then the facts. ★ Facts past 6 lines are behind "Show all (N more lines)", counted by the server (`describe.short_facts`), and an agent's question is never among the hidden. ★ A card arriving or moving never closes, moves or clears the open one; a button carries its item's id, never its place.
  - **Activity** (`static/windows.js`; every agent's window): what's said is reading text; consecutive steps are one line that opens (`show`, `turn` and `part` on each entry say which, from `describe.py`). ★ Every step is there, in order, and one that failed or was refused keeps its group open and is named on its line. An event turn is one line, written from the records (`describe.turn_line`), with its steps behind it. ★ What happened has two texts: one for the orchestrator, and a plain one for this line (`wake(..., short=...)`, which can't be left out since commit 25e). Who added a plan's work is what the record says. What a running plan prints is one closed line too.
- ★ **Window contents are untrusted text**, set with `textContent`. The drawer (`static/drawer.js`) is the only place that inserts HTML, and only the server's rendering of a note.
- ★ **Every colour is a variable in `static/colors.css`**, and a test scans the workspace's CSS and JS for any other. `ui.css` still overrides them. ★ **What they mean** (commit 22.0): reading `#5ce1e6`, writing `#ff914d`, asking and idle white, the ring `#2f9e77`; on a light page white is near-black and reading is `#0b8f96`. The legend's lines are solid. The idle spin is 9.7° a second.
- ★ **One line per conversation** (`static/wires.js`, commit 22.0): while a question is open, both agents have an arrow on it, and one line runs from tip to tip, also when each asks the other. The asked agent's arrow takes a place like any other. ★ A new arrow with no room yet has no size until its neighbours have shrunk.
- ★ **No line passes through another agent or its arrows** (commit 22f, `static/routes.js`, pure functions). Each agent, with its arrows at full size and a margin, is a circle no line may enter. This matters more than anything else about a line, including how many lines cross.
  - With nothing in the way, a line is one plain curve that leaves along its arrow. With an agent in the way it tries each side of it, and takes the shortest way, a crossing with another line counting as 55 px more. It's pulled tight, then bends like a springy wire. It stays on the stage, and turns less than 30° between two of its 33 points. (The one exception known: an agent with five actions at once, right beside a neighbour, can push an arrow so far aside that its line has no room for a gentler turn.)
  - ★ **An arrow points the way its line sets off**, not straight at the target. Arrows still never overlap, by 18.0's rules.
  - ★ **A line keeps its side** for as long as it's there. When it has to change shape, it eases from the old curve to the new one over about half a second.
  - A file inside an agent's circle can still be reached: the circle shrinks for that line only. An arrow that's already on its file has only a stub.
  - The faint lines between folders go round agents too, worked out once per layout, and round other folders where there's room.
  - ★ **A way is worked out when a line appears, and a shape when an arrow's resting place changes: never on every frame.** The work is cut into small steps, about 4 ms of them a frame, and a test allows 8.
- ★ **The orchestrator is 1.4 times the size of the others** (commit 22f): ring, arrows, its label's anchor and the circle lines avoid. `seats.js` draws all agents as big as fits, so ten on a low stage are smaller than three.
- ★ **Pointing at an agent, or focusing it, quiets the rest** (commit 22f): the other agents, their lines and their files fade over about 0.3 seconds. That agent, its lines and files, and whoever it's talking to stay bright.
- ★ **An agent that isn't working says why** (commit 22a): "Waiting for you: empty list", the task it waits for, or that its plan is stopped. "Nothing to do right now" is said only when nothing holds it up.
- ★ **Two names never overlap** (commit 22d, `static/names.js`). They're placed in order: active, then folders, and none beneath the page's own panels. One that doesn't fit waits until its file is pointed at or focused. ★ What shows on hover (a whole name, an agent's label) sits on its own background, above everything, wrapped and kept on the stage.
- **The label font** is Michroma (SIL OFL), vendored with its license.

## The strip above the graph (commit 25d)

`app/strip.py` says what's in it, read-only, from the same records as Plans, Versions and Decisions. ★ No model has a part in it. It comes in the `agents` message (`strip`), and `static/strip.js` shows it.

- **One block for each plan that isn't finished**, and for a day after it's added: its name, one short sentence, and a thin bar (its finished parts out of all). What waits and belongs to no plan gets a block of its own, "Something else", and so do a finished fix or copy, a plan that's being written, and a question from version control. Plans that were set aside, taken out or turned down aren't on it.
- **What needs him is first**, in the order of his decisions, then what's at work, then what was added. At most five, then "2 more", which leads to Plans. ★ **Only what needs nothing is folded** (commit 26.0): whatever needs him is always shown and always counted, past five too, and "waiting for you" is that same count: what's in Decisions, and each plan that stopped. "Handled for you" is the last, with the same count as the card in Decisions.
- ★ **What this computer lacks is before all of it**: a DeepSeek key, or Claude signed in. The block opens Setup, which says what to do (`app/ready.py`).
- ★ **"Nothing needs you" is said only when nothing waits and nothing runs.** Whatever waits for him and is on no block yet makes "Something else", a question or a card that's open on his page included. It's then one small line.
- ★ **"Nearly done" is at least three quarters of the parts** (`strip.NEARLY`). With all of them done and the run still going, it's doing the last checks.
- ★ **A block leads to exactly what it's about**: the question, the plan's page, or the line on Versions (`go`: where, and which one). It carries the item's id, never its place. When that one was settled a moment ago, nothing opens, and never another in its place (`only` in `decisions.js`).

## A clear graph (commit 23a)

- **Folders and their files go round the edge:** a row along the top, a row along the bottom, and columns between them, in the order of their names. The agents share the clear middle, the orchestrator in its centre.
- ★ **No agent's circle (its ring, with its arrows at full size) touches a file, a folder, a folder's name, another agent's circle, or what always lies over the graph** ("Add an agent", the legend). When it's tight, agents get smaller, never closer: at least 18 px to a file's dot and 58 px between two circles, so a line fits. The orchestrator stays 1.4 times the others. `tests/web/test_seats.py` measures it as it's drawn, with 6 and 10 agents at 15 sizes, each without the strip, with the small one and with the whole one (commit 25d; `STRIPS` in `tests/web/graphs.py` has the strip's heights as Chrome draws them). A folder's name that has no room shows when it's pointed at.
- ★ **Each agent sits near the files its role covers.** Two agents change seats for as long as that brings them, together, nearer to those.
- ★ **The same input always gives the same places**, and they're worked out again only when the stage, the folders, the roster or what lies over the graph changes. A task that starts moves nobody. A folder's room grows in steps, so one more file in it moves nothing else.
- ★ **Agents and folders have separate ids.** An agent called `docs` isn't the folder `docs`.
- **Files join through their folders.** Two kinds of line are drawn at rest: a file to its folder, and one faint line between two folders when any file in one links to any file in the other. ★ The links themselves are unchanged, in the index and in `/api/graph`; this is only how they're drawn. Lines for reading, writing and asking still go straight to the file.
- ★ **Pointing at a file, or focusing it, lights exactly what the index links it to**: file, folder, folder, file, with the names at both ends. For a folder, all that's in it. A name with no room beneath its file sits above or beside it.
- From the keyboard the files and folders are one stop: left and right go along, down goes into a folder, up goes back to it.

## The agents' cards (commit 23b)

- **A card** (`static/agentcard.js`) is one button that opens the agent's window: its name, what it's doing, a line when there's something to say (what waits for Mohamed, the task and try, a problem), and a dot.
- ★ **The dot** is `--on` while a call, a tool or a command is running for that agent right now, and `--off` otherwise, waiting for an answer included; the card's text says what it waits for. It blinks slowly, not at all with reduced motion, and says "Working" or "Idle" on hover and to a screen reader. ★ With no connection there's no dot, because the page doesn't know. It follows `working`, as the count at the top does.
- ★ **Lint is on a card only when there's an error**: "1 small problem", or "Fixing 1 small problem" while that agent's Fix runs. That a check couldn't run, the errors themselves, Fix and Check now are in the agent's window.
- ★ **Three rows at most** (`static/panel.js`, `shape`): of one, two and three rows, the one whose cards come nearest to 2.9 times as wide as high, with none under 72 px while fewer rows would do.
- **The handle** on the panel's top edge takes the mouse, touch and the up and down arrows; a double click gives back the usual 200 px. The height he chose is remembered in the browser. ★ The graph keeps at least 340 px: a small window shrinks the panel, and a bigger one gives his height back.
- ★ **A card keeps its element** through every update, also when another agent joins or leaves, so hover and focus stay where they are.
- ★ **Pointing at a card, or focusing it, does what pointing at the agent does**: its nametag shows on the graph and the others go quiet.

## An agent's window (commit 25d)

- **It starts with what the agent is doing now, in one plain sentence, then the last five things it did**, the newest first (`workspace.lately`, `describe.plain_did`). The same thing several times in a row is one: "Changed 3 files". ★ They're made from the feed's records: a check that failed says so, and an agent that did nothing yet says that. The run of a new test against the code from before, where it has to fail, isn't a failed check (`describe.ran_before`, commit 25e).
- **"Every step" is closed below it**, with all there was: each step, the files, the changes and the results, in their technical words. It opens by itself when he comes from a plan's page for one try.
- The orchestrator's window has no such list, because it's the conversation. A turn's closed line is plain there too.
- ★ **A part of a plan is called by its name**, never "t1", on a card and in these lines.
- What an agent asked is on its card without names from the code (`workspace._asked`). Its own words are under "Every step".

## Adding an agent (commit 23c)

- **"Add an agent"** is on the graph, top left. The form (`static/newagent.js`) asks four things: its name, what it's good at, which folders it may change, and which commands it may run. The folders are the project's own, each with who can change it already, and he can type one that isn't there yet. The commands are the ones `daedalus.toml` allows, with the project's test and lint commands ticked.
- ★ **What would surprise him is said before he adds it** (`app/newagent.py`, `check`): another agent can already change that folder, a folder has no files yet, it can't run anything, or there will be more agents than `max_agents` lets work at once. Two agents overlap when a file that's there now, or one that either could make, would be both agents' to write.
- ★ **The server looks again when he presses Add it**, and refuses if there's something he hasn't been shown. The page sends what it showed.
- ★ **An agent with no folder is never made**, nor one whose note would be invalid: the form, the command and `roles.create` each refuse it.
- **The note is exactly what he entered**, on the vault's own template, committed alone. How the agent works is the template's text until he changes it in Obsidian. The agent is on the graph, idle, straight away, and can be added while a plan runs: that plan's tasks stay with the agents it names.
- ★ **Only his page sends it** (`agent_new`), with the token, from the tab that has the session. No act, tool or proposal can. The form's own requests only look.

## A new project (commit 26b)

"New project" in the project menu (`static/newproject.js`, `app/newproject.py`) asks for a name, where it goes and his idea; Frontend is a box to tick. ★ What will be made is said before he makes it, by the server, for exactly what he has entered. Only his own press sends it (`project_new`, `/new <name> --at <folder> [--with frontend]`, with his idea after the first line). A dropped text file goes in to the letter, not as the text box shows it. When it's made it opens, and what runs in the project he was in goes on. How it's made is in [terminal.md](terminal.md).

★ **A project with nothing in it isn't a problem, and hasn't passed anything.** The checkup's lines say "There's nothing to test yet" with "·", neither ✓ nor ✗. `beginning.nothing_yet` says whether there's only what Daedalus made. Then Claude's briefing says so too, and a plan needn't say what it leaves as it is.

## The Plans page (commit 20a)

`/plans` is every plan in the active project, and `/plans/<slug>-v<N>` is one of them. It's the workspace's own page (`/`, `/plans` and a plan's address all serve `index.html`), so the top bar, the session and the agents' windows stay. `app/planpage.py` says what's shown, read-only; `static/plans.js` shows it.
- ★ **The first card is "Your idea"** (commit 26c, `static/idea.js`), with what's still open under it: [idea.md](idea.md). A redraw never takes away what he's typing in it.
- ★ **Status, tasks, tries and costs come from the records, never from the orchestrator's summary.** `planpage.status_of` is the one place a plan's status is decided. In the page's order: Needs you, Setup needed, In progress, Ready to add, Needs revision, Waiting for approval, then In your project, Taken out but kept, Rejected and Discarded under "Finished", closed, and Set aside. ★ Work that was taken out or set aside says so here and in the records' line under the orchestrator's messages (commit 25e).
- **Where it stands** is the orchestrator's `brief` with when it was written. ★ One older than the last finished try says so. Without one, a summary is made from the records and labelled as made from them.
- A plan is one card, at its latest version. An earlier version has its own card only while its unmerged work is still there.
- **No card moves, comes or goes while the pointer is over the grid.** Its words still change.
- ★ **"Waiting for you" is the Decisions panel's own component** (`decisions.createDecisions`), fed from the same `agents` message. `createPlaces` keeps the two alike: an item answered in one can't be answered again in the other.
- ★ **An address opens a view and does nothing else.** `route.js` reads only the path; the query is never read, and the fragment only by the token's code.
- ★ Another project's plan isn't found. A changed file's diff is shown only for a file the plan changed.
- Everything is text, except a note and the whole plan, which open in the drawer as the server renders them.
- ★ **What he can do is on the plan's page** (commit 20b, `planpage._actions`): Approve and Reject, Run, Resume (with the worst case it could cost, or why it can't run), Stop all, Merge, Discard. Each is an `action`: the server checks it again and runs it through the registry. (Since 23d: Approve and start, Ask for changes, and turning a plan down under More detail. What the page shows, and in which order: [plain.md](plain.md).) **Merge is there only for a finished plan**; an unfinished one merges only through the orchestrator's card, with its question. ★ `HOMES` in `tests/web/test_plan_actions.py` lists everything the old tabs could do and where it is now.
- A prompt that follows something he did on a plan's page shows there; with the window open, it shows in the window.
- The bottom of `/plans` names every copy that belongs to no open plan and wasn't cleaned up.
- A try's record has `at`, when it finished. A try whose own checks passed but whose work didn't fit with the others' shows that as a ✗ line.

## What each agent is working from (commit 21b)

- **Hovering or focusing an agent** lights the files it's working from, and its window lists them. ★ That's exactly what its conversation has read and still holds: `Agent.held`, kept beside `history` and written to the feed's file (`activity.hold`). A read that was refused or failed isn't in it, a turn that failed takes its reads out again, and a try that ends takes everything. What the server puts in every prompt (`AGENTS.md`, `CONTEXT.md`, practices) isn't counted. For Claude, while it plans, it's what the briefing gave it and what it read itself (`planning.held`), and in its own app the latest read window: refused reads first, each file with its reason.

## Claude on the graph (commit 23f)

- ★ **Claude is there while it plans, and leaves when that ends**, however it ends (`workspace._claude_here`): a ring, a card and a nametag like any agent's, "Working with the orchestrator" in its window, which is view only. What it reads lights up, a line runs to the orchestrator while it asks and while the orchestrator reads its plan, and its window has each question with what came back.
- Its dot is green only while it works: while it waits for the orchestrator it isn't (the briefing is being chosen, or a question is open).
- In the Claude app it shows for ten minutes after its last read, as before. ★ A read it made for a plan that's over isn't one of those.
- An agent may join while another page is open: the graph keeps the size it had (`graph.redraw`), so nobody is placed nowhere.
