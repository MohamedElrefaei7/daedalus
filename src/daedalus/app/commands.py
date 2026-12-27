"""Every slash command, for every front end (commit 14a).

A command is a function ``(app, args)``: ``app`` is the front end's ``state.App`` (the session, the conversation,
and ``app.ui``, the front-end interface: emit, confirm, stream), ``args`` the parsed line. ``REGISTRY`` maps each
name to its command; the REPL and the browser both dispatch through ``dispatch()`` and this one registry, and a
parity test fails if either front end accepts a command the other doesn't. Nothing here reads stdin or prints (a
test greps this package for it): everything goes through ``app.ui``.

Commands are Mohamed's: text sent to Claude names one only in a sentence addressed to him
(tests/mcp/test_client_text.py).
"""

from __future__ import annotations

import datetime as dt
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

from daedalus.core import accept, activity, context, freenotes, items, messages, notes, planning, plans, queue, roles, worktree
from daedalus.core.apply import apply, diff, is_plan_proposal, pending, reject
from daedalus.core.goals import GoalError
from daedalus.core.ingest import ingest
from daedalus.core.lifecycle import LifecycleError, new_project
from daedalus.core.policy import Op, PolicyError, authorize
from daedalus.core.registry import SHARED_NAME, RegistryError, load_registry
from daedalus.core.session import Session
from daedalus.core.state import StateError, drop, pull
from daedalus.core.tools import RefError
from daedalus.sandbox.errors import SandboxError
from daedalus.terminal import ledger, obsidian, planrun
from daedalus.terminal import loop as goal_loop
from daedalus.terminal.deepseek import DeepSeekError
from daedalus.toolset import refusal

from . import describe, frontend, newagent, panels
from .state import App, LoopView

HELP = """\
/new <name> --repo <path>  create <path>/vault/ from the template, commit it, register the project
/vaults                list registered projects (* active, + pulled)
/vault <name>          switch projects: starts a fresh conversation
/pull <name>           read another project too (read-only); /drop <name> stops
/open <note>           show a note in Obsidian (vault:path/to/note.md, or a wikilink target)
/here                  attach the note open in Obsidian to your next message
/add <file>            convert a local .pdf/.docx/.pptx/.xlsx (or .md/.txt) into sources/ and commit it
/upload <file>         the same as /add (in the browser, drag files onto the chat)
/answer <id> <n|text>  answer a design question: its option number, or your own answer in quotes
/correct <id> <text>   correct an answer given without you: it becomes a decision, and the agent is told
/claude <id>           save an agent's question for Claude, who can suggest an answer
/undo <id>             take back one note an agent wrote
/checked <note>        mark a note an agent wrote or changed as checked by you
/promote <note> [dir]  accept an inbox draft into the folder its type maps to (e.g. components/)
/takeback <note>       take back a lesson or practice you kept: agents aren't given it from their next call on
/wt new <slug>         a git worktree for the agent, on branch agent/<slug>, from your checkout's HEAD
/wt list               worktrees: branch, commits ahead, uncommitted changes
/wt diff <slug>        what agent/<slug> changes, against its merge base with HEAD
/wt merge <slug>       merge agent/<slug> into your checkout (--no-ff); refused if your checkout is dirty
/wt drop <slug> [--force]  remove the worktree and its branch; unmerged work needs --force
/code <slug> [agent]   coder mode: an agent (backend, if you don't say) edits and runs checks in that worktree
/code off              leave coder mode, offering to commit the worktree's changes
/goal <note> [agent]   an agent (backend, if you don't say) works on a goal note you wrote, in a fresh worktree
/goal resume [text]    continue a paused or stopped run; text is guidance for the next iteration
/goal list             goal runs and their state
/update <plan>         an agent settles a finished plan's conflicts with main, in a copy (at most $0.05); you still merge it
/fix <agent>           the agent fixes the lint errors in the files it owns and the notes it wrote (at most $0.05)
/agent new "<name>" "<what it's good at>" --owns <folders>… [--run <commands>…]
                       add an agent: its note in agents/, from the template, with exactly that
/checkup               what a plan will need from this project, whether it's there, and what to do about what isn't
/setup lock|commands   make or update uv.lock, or make daedalus.toml, and commit it
/owns <agent> <files>… which files an agent may write, as patterns (src/**); only that line of its note changes
/review lessons        walk pending lessons in the shared inbox: approve, reject, or skip
/context               Claude's context set for this project: each entry, its size, ≈ tokens, and the total
/context add <entry>…  add notes (a stem or vault path) or code paths (a file, or a folder: its tracked files);
                       --with-code also adds a note's code: paths. Tab completes.
/context rm <entry>…   remove entries; /context clear empties the set
/context save <name>   save the set under a name; /context use <name> makes a saved set the active one
/context list          saved sets
/context log           what Claude read in its latest read window: refused reads, then outside the set, with reasons
/context adopt         offer each path Claude read outside the set for adding to it, one at a time (y/n)
/context pick <id>     apply a pick from the bar on the browser's graph (--anyway: past the soft cap)
/context undo <id>     put the set back exactly as it was before that pick
/end                   propose a CONTEXT.md log entry for this session, review proposals, exit
/cost                  calls, tokens, and dollars for this session and today, plus the DeepSeek balance
/pending               proposals waiting for you
/plans                 Claude's plans: pending (with their versions), approved, and rejected
/diff <id>             what a proposal would change (a plan: its decisions first, then its tasks)
/approve <id> [--pick 1,2]  apply a proposal and commit it (a plan: shows its decisions and asks first;
                       --pick: which option of each of its choices)
/plan <words>          what you want built: the orchestrator and Claude plan it, and the plan waits for you (in the browser)
/planning              how that stands; /planning stop, /planning again <id>, /planning drop <id>
/change <plan> <words> what should be different in a plan: it goes back to Claude, and its next version waits for you
/run <plan>            run an approved plan's tasks on agent/plan-<slug>-v<N>; again to resume a stop
/runs [plan]           how a plan run went: each task's status, iterations, cost, checks, and stop
/reject <id> <reason>  reject a proposal
/lint [project] [--all]  lint the vaults and their code: links (read-only; fixes are yours, in Obsidian)
/help                  this list
/quit                  exit without /end (Ctrl-D works too)
Ctrl-C stops a streaming answer; the call is recorded as an estimate."""

END_PROMPT = """\
The session is ending. Write its summary now, in this order:

1. Call propose_edit on the active project's CONTEXT.md (rel_path "CONTEXT.md") with the complete new file: \
the current content below, unchanged, plus one new entry at the end of its "## Log" section, headed \
"### {date} — <a short title>". The entry says what was asked, what was learned, what was proposed or \
decided (with proposal ids), and any open threads. Change "## Up Next" only if this session clearly changed \
it. Use the summary "session log: <the short title>".
2. Then, only for something that failed in this session where you learned why and how it was fixed, call \
propose_lesson (type lesson, applies_to tags, source deepseek, a link to a related practice). A lesson records \
what failed, why, and the fix; nothing else qualifies, and most sessions have none.
3. Then reply with one line saying what you proposed.

The current CONTEXT.md of {project}, between the markers:
----- begin CONTEXT.md -----
{context}----- end CONTEXT.md -----"""


# The registry --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Args:
    """A command line, split once: the command's name and the rest of the line, stripped."""

    name: str
    rest: str
    raw: str = ""  # everything after the command's name and one space, to the letter: what Mohamed asks Claude for

    @property
    def words(self) -> list[str]:
        return shlex.split(self.rest)


@dataclass(frozen=True)
class Command:
    name: str
    run: Callable[[App, Args], str | None]  # "quit" ends the front end's session


REGISTRY: dict[str, Command] = {}


def command(*names: str):
    def register(fn: Callable[[App, Args], str | None]):
        for name in names:
            if name in REGISTRY:
                raise ValueError(f"{name} is registered twice")
            REGISTRY[name] = Command(name, fn)
        return fn

    return register


ERRORS = (queue.ProposalError, StateError, RegistryError, LifecycleError, KeyError, ValueError, RefError,
          obsidian.ObsidianError, worktree.WorktreeError, SandboxError, GoalError, plans.PlanError,
          context.ContextError)


def dispatch(app: App, line: str, registry: dict[str, Command] | None = None) -> str | None:
    """Run one slash command. Returns "quit" when the front end's session should end. Errors are shown, never
    raised: a refusal is an answer, not a crash."""
    name, _, rest = line.strip().partition(" ")
    raw = line.lstrip().removeprefix(name)[1:]
    found = (REGISTRY if registry is None else registry).get(name)
    try:
        if found is None:
            app.say(f"unknown command {name}; /help lists them", "yellow")
            return None
        with activity.mohamed():  # his command, unless an agent's act is what runs it
            return found.run(app, Args(name, rest.strip(), raw))
    except PolicyError as e:
        app.say(f"error: {refusal(e)}", "red")
    except worktree.MergeConflict as e:
        app.say(f"error: {e}", "red")
        for f in e.files:
            app.say(f"  conflict: {f}", "red")
    except ERRORS as e:
        app.say(f"error: {e}", "red")
    except KeyboardInterrupt:  # Ctrl-C or Stop, while a command ran that nothing around it paused for
        app.say("stopped.", "yellow")
    return None


def names(registry: dict[str, Command] | None = None) -> tuple[str, ...]:
    """Every command, in registration order: what both front ends complete and accept."""
    return tuple(REGISTRY if registry is None else registry)


def _id(value: str, usage: str) -> str:
    if not value:
        raise ValueError(f"usage: {usage}")
    return value


# Session ---------------------------------------------------------------------------------------------

@command("/new")
def new(app: App, a: Args) -> None:
    words = a.words
    if len(words) != 3 or words[1] != "--repo":
        raise ValueError("usage: /new <name> --repo <path>")
    made = new_project(words[0], words[2], app.registry_path, app.state_path)
    app.plain(f"{len(made.files)} files committed in {made.repo} as \"init: daedalus vault from "
              f"template\" ({made.commit_sha[:7]}).")
    app.plain(made.instructions())
    app.say(describe.setup("heading"), "bold")
    app.check_setup(Session(load_registry(app.registry_path), words[0]))


@command("/vaults")
def vaults(app: App, a: Args) -> None:
    reg = load_registry(app.registry_path)
    for name in sorted(reg.projects):
        mark = "*" if name == app.session.active else ("+" if name in app.session.pulled else " ")
        note = " (active)" if mark == "*" else (" (pulled, read-only)" if mark == "+" else "")
        app.plain(f"{mark} {name:20} {reg.projects[name]}{note}")


@command("/vault")
def vault(app: App, a: Args) -> None:
    app.switch(_id(a.rest, "/vault <name>"))


@command("/pull", "/drop")
def pull_drop(app: App, a: Args) -> None:
    import dataclasses

    change = pull if a.name == "/pull" else drop
    app.session = change(_id(a.rest, f"{a.name} <name>"), app.registry_path, app.state_path)
    if app.coding is not None:  # state.json never holds the worktree; keep coding in it
        app.session = dataclasses.replace(app.session, worktree=Path(app.coding.path))
    app.agent.rebuild(app.session)
    if app.attached is not None and app.attached.vault not in {v for v, _ in app.session.scope}:
        app.plain(f"dropped the /here attachment {app.attached.ref}: its vault left the session.")
        app.attached = None
    app.plain(f"pulled: {', '.join(app.session.pulled) or 'none'} (read-only). The system "
              "prompt was rebuilt; the conversation continues.")


@command("/end")
def end(app: App, a: Args) -> str:
    """Propose this session's CONTEXT.md log entry (and any lessons), walk the proposals, then end.

    In coder mode it first leaves coder mode (offering the commit). The log entry is then written by a chat-profile
    agent, which has propose_edit, from a summary of the coding session.
    """
    if app.coding is not None:
        app.leave_coding()
    carried = app.carried_proposals
    if not app.coded and app.agent.tool_calls == 0 and not app.agent.proposals and not carried:
        app.plain("Nothing happened in this session that needs a log entry. Bye.")
        return "quit"
    path = authorize(app.session.active_vault / "CONTEXT.md", Op.READ, app.session).path
    current = path.read_text(encoding="utf-8")
    app.say(f"Writing the session summary for {app.session.active}'s CONTEXT.md …", "bold")
    prompt = END_PROMPT.format(date=dt.date.today().isoformat(), project=app.session.active,
                               context=current if current.endswith("\n") else current + "\n")
    if app.coded:
        prompt = ("This session included coder mode, which has no propose_edit, so you write its log entry: "
                  + " ".join(app.coded) + f"\n\n{prompt}")
    app.ask(prompt, attach=False)
    app.review(carried + app.agent.proposals)
    app.plans_waiting()
    return "quit"


@command("/quit", "/exit")
def quit_(app: App, a: Args) -> str:
    return "quit"


@command("/help")
def help_(app: App, a: Args) -> None:
    app.say(HELP)  # [dir], [text], [plan] aren't rich markup


# Obsidian and sources -----------------------------------------------------------------------------------

@command("/open")
def open_(app: App, a: Args) -> None:
    opened = obsidian.open_note(app.session, _id(a.rest, "/open <note>"), app.bridge)
    app.plain(f"opened {opened.vault}:{opened.rel_path} in Obsidian")


@command("/here")
def here(app: App, a: Args) -> None:
    """Attach the note open in Obsidian to the next message, replacing any earlier /here."""
    try:
        registry = load_registry(app.registry_path)  # fresh, so a vault registered since start is known
    except RegistryError:
        registry = None
    found = obsidian.active_note(app.session, app.bridge, registry)
    if isinstance(found, obsidian.Problem):
        dropped = app.attached
        app.attached = None  # a failed /here attaches nothing, not a stale note
        app.say(found.message, "yellow")
        if dropped is not None:
            app.say(f"(the earlier /here note, {dropped.ref}, was dropped too)", "yellow")
        return
    replaced = app.attached
    app.attached = found
    cut = (f", attaching the first {obsidian.MAX_ATTACH_CHARS:,}"
           if len(found.text) > obsidian.MAX_ATTACH_CHARS else "")
    app.say(f"→ here {found.ref} ({len(found.text):,} chars{cut})", "green")
    if found.schema_errors:
        app.ui.stream().schema_errors(found.ref, found.schema_errors)
    if replaced is not None:
        app.say(f"  (replaces {replaced.ref})", "dim")
    app.say("  It goes with your next message.", "dim")


@command("/add", "/upload")
def add(app: App, a: Args) -> None:
    """/add <file> (or /upload <file>): no model call. Quote or backslash-escape spaces; a dragged-in path works."""
    rest = a.rest
    if not rest:
        raise ValueError(f"usage: {a.name} <file>")
    try:
        words = shlex.split(rest)
    except ValueError:
        words = [rest]
    path = words[0] if len(words) == 1 else rest  # an unquoted path with spaces
    done = ingest(app.session, path)
    app.say(f"→ added {done.ref} ({done.chars:,} chars, from {done.original_name})", "green")
    app.say("Agents can read this, and anything they read is sent to DeepSeek.", "yellow")


# Questions and inbox drafts -----------------------------------------------------------------------------

@command("/answer")
def answer(app: App, a: Args) -> None:
    change_id, _, text = a.rest.partition(" ")
    if not change_id or not text.strip():
        raise ValueError('usage: /answer <question-id> <option-number | "free text">')
    if messages.exists(change_id) or items.exists(change_id):  # what agents asked (commit 19)
        made = accept.answer_message(app.session, change_id, text)
        app.plain(f"answered: {made.chosen}")
        app.plain(f"accepted {made.decision_ref} (source: human) in commit {made.commit_sha[:7]}; it goes to every agent "
                  "that asked")
        return
    done = accept.answer_question(app.session, change_id, text)
    if done.approved_question:
        app.plain(f"approved the question {done.question_ref} (commit {done.approved_question[:7]})")
    app.plain(f"answered {done.question_ref}: {done.chosen}")
    app.plain(f"accepted {done.decision_ref} (source: human); one commit, {done.commit_sha[:7]}, "
              "holds the decision and the answered question.")


@command("/correct")
def correct(app: App, a: Args) -> None:
    """★ Mohamed's alone (commit 19b): his correction of an answer given without him."""
    mid, _, text = a.rest.partition(" ")
    if not mid or not text.strip():
        raise ValueError("usage: /correct <question-id> <what the answer should have been>")
    made = accept.correct(app.session, mid, text)
    app.plain(f"accepted {made.decision_ref} (source: human) in commit {made.commit_sha[:7]}; the agent that asked is told")


@command("/claude")
def ask_claude(app: App, a: Args) -> None:
    """★ Mohamed's (commit 19c). Claude's answer comes back as a suggestion on the same item."""
    item = a.rest.strip()
    if not item or " " in item:
        raise ValueError("usage: /claude <question-id>")
    if messages.exists(item):
        item = messages.get(item).item or item
    if items.get(item).project != app.session.active:
        raise ValueError(f"{item} isn't a question in {app.session.active}")
    items.ask_claude(item)
    app.plain("Saved for Claude. Ask it which questions are waiting, and its suggestion comes back here.")


@command("/undo")
def undo(app: App, a: Args) -> None:
    """★ Mohamed's (commit 19c): take back one note an agent wrote."""
    if not a.rest.strip():
        raise ValueError("usage: /undo <id>")
    try:
        w, sha = freenotes.undo(app.session, a.rest.strip())
    except freenotes.NoteChanged as e:
        app.plain(e.diff)
        raise
    app.plain(f"undid {w.role}'s write to {w.rel_path} in commit {sha[:7]}")


@command("/checked")
def checked(app: App, a: Args) -> None:
    """★ Mohamed's (commit 21): the only thing that clears "not checked by Mohamed"."""
    words = a.words
    if not 1 <= len(words) <= 2:
        raise ValueError("usage: /checked <note>")
    app.plain(f"{freenotes.check(app.session, *words)} is marked as checked by you, until an agent changes it")


@command("/takeback")
def takeback(app: App, a: Args) -> None:
    """★ Mohamed's (commit 23.0): the other way round from keeping it."""
    if len(a.words) != 1:
        raise ValueError("usage: /takeback <a shared lesson or practice>")
    ref, sha = accept.take_back(app.session, a.words[0])
    app.plain(describe.taken_back(ref, sha))


@command("/promote")
def promote(app: App, a: Args) -> None:
    words = a.words
    if not 1 <= len(words) <= 2:
        raise ValueError("usage: /promote <inbox-note, or a proposal waiting to be one> [folder]")
    ref = words[0]
    if p := queue.find(ref):  # a proposed lesson (commit 19c): both steps, one click
        if p.status == "pending":
            p = apply(app.session, p.id)
            app.plain(f"applied {p.id}: {p.vault}:{p.rel_path} in commit {p.commit_sha[:7]}")
        ref = f"{p.vault}:{p.rel_path}"
    done = accept.promote(app.session, ref, words[1] if len(words) == 2 else None)
    app.plain(f"promoted {done.source_ref} → {done.target_ref} (status: accepted, source kept) "
              f"in commit {done.commit_sha[:7]}")


# Worktrees, coder mode, goals ---------------------------------------------------------------------------

@command("/wt")
def wt(app: App, a: Args) -> None:
    words = a.words
    sub, args = (words[0], words[1:]) if words else ("", [])
    registry, project = app.session.registry, app.session.active
    if sub == "new" and len(args) == 1:
        made = worktree.create(app.session, args[0])
        r = made.record
        app.plain(f"created {r.path}")
        app.plain(f"  branch {r.branch}, from {project}'s HEAD ({r.base[:7]}). Next: /code {r.slug}")
        if made.warning:
            app.say(f"  ⚠ {made.warning}", "yellow")
    elif sub == "list" and not args:
        rows = worktree.list_worktrees(registry, project)
        for w in rows:
            if w.state == "unrecorded":
                app.say(f"? {w.branch or '(detached)'}  {w.path}  (git knows this worktree; "
                        "daedalus didn't create it)", "yellow")
            elif w.state == "missing":
                app.say(f"! {w.slug:16} {w.branch}  missing: {w.path}", "yellow")
            else:
                mark = "*" if app.coding is not None and app.coding.slug == w.slug else " "
                changes = "uncommitted changes" if w.dirty else "clean"
                app.plain(f"{mark} {w.slug:16} {w.branch:24} {w.ahead} ahead  {changes:19}  {w.path}")
        if not rows:
            app.plain(f"no worktrees for {project}; /wt new <slug> makes one")
    elif sub == "diff" and len(args) == 1:
        text = worktree.diff(registry, project, args[0])
        if text.strip():
            app.say(text)
        else:
            app.plain(f"agent/{args[0]} has no committed changes yet.")
        if worktree.changes(project, args[0]):
            app.say("  (the worktree also has uncommitted changes, not shown)", "dim")
    elif sub == "merge" and len(args) == 1:
        app.merge_worktree(project, args[0])
    elif sub == "drop" and len(args) in (1, 2) and (len(args) == 1 or args[1] == "--force"):
        if app.coding is not None and app.coding.slug == args[0]:
            raise ValueError(f"you're coding in {args[0]}; /code off first")
        app.drop_worktree(project, args[0], force=len(args) == 2)
    else:
        raise ValueError("usage: /wt new <slug> | /wt list | /wt diff <slug> | /wt merge <slug> | "
                         "/wt drop <slug> [--force]")


@command("/code")
def code(app: App, a: Args) -> None:
    if a.rest == "off":
        if app.coding is None:
            raise ValueError("you're not in coder mode")
        app.leave_coding()
        app.say("Left coder mode. Fresh conversation, chat tools.", "bold")
        return
    slug, _, who = a.rest.partition(" ")
    slug = _id(slug, "/code <slug> [agent] | /code off")
    role = roles.get(app.session, who.strip() or roles.DEFAULT)
    if app.coding is not None:
        raise ValueError(f"already coding in {app.coding.slug}; /code off first")
    rec = worktree.get(app.session.active, slug)
    if not Path(rec.path).is_dir():
        raise ValueError(f"{rec.path} is missing; /wt list shows the worktrees")
    app.enter_coding(rec, role)
    app.say(f"Coding {app.session.active} on {rec.branch} in {rec.path}. Fresh conversation; "
            f"{role.name} can change {', '.join(role.owns)} and run checks there, sandboxed. "
            "/code off leaves.", "bold")


@command("/goal")
def goal(app: App, a: Args) -> None:
    if app.coding is not None:
        raise ValueError("leave coder mode (/code off) before running a goal")
    sub, _, more = a.rest.partition(" ")
    if not sub:
        raise ValueError("usage: /goal <note> [agent] | /goal resume [guidance] | /goal list")
    if sub == "list":
        runs = goal_loop.all_runs(app.session.active)
        for s in runs:
            state = s["status"] + (f" ({s['pause']})" if s.get("pause") else "") + (
                f": {s['stop_reason']}" if s.get("stop_reason") else "")
            app.plain(f"{s['run_id']:32} {s['goal_ref']:28} {len(s['iterations'])} iteration(s)  {state}")
        if not runs:
            app.plain(f"no goal runs in {app.session.active}")
        return
    run = goal_loop.Loop(app.session, app.ds, app.cfg, app.session_id, LoopView(app), meter=app.agent.meter,
                         runner=app.runner)
    try:
        state = (run.resume(guidance=more.strip() or None) if sub == "resume" else
                 run.start(sub, agent=more.strip() or None))
    finally:
        app.carried_proposals += run.proposals
    if state["status"] == "stopped":
        app.coded.append(f"Goal run {state['run_id']} ({state['goal_ref']}, {state['branch']}): "
                         f"{state['stop_reason']} after {len(state['iterations'])} iteration(s).")


@command("/fix")
def fix(app: App, a: Args) -> None:
    """★ An agent fixes its own lint errors (commit 21a). Nothing starts it but Mohamed: here, his Fix, or a card he clicked."""
    app.run_fix(_id(a.rest, "/fix <agent>"))


@command("/update")
def update(app: App, a: Args) -> None:
    """★ An agent settles a finished plan's conflicts with main (commit 22c). It ends on the plan's branch, never on main."""
    app.run_update(_id(a.rest, "/update <plan>"))


@command("/agent")
def agent(app: App, a: Args) -> None:
    """★ Mohamed's alone (commit 18b): no act runs it, so DeepSeek can't even put it on a card. The page's form sends it (23c)."""
    words = a.words
    if len(words) < 3 or words[0] != "new" or "--owns" not in words[3:]:
        raise ValueError("""usage: /agent new "<name>" "<what it's good at>" --owns <folders>… [--run <commands>…]""")
    rest = words[3:]
    at = rest.index("--run") if "--run" in rest else len(rest)
    asked, wrong, surprises = newagent.check(app.session, words[1], words[2], rest[rest.index("--owns") + 1:at], rest[at + 1:])
    if wrong:
        raise ValueError(" ".join(wrong))
    roles.create(app.session, asked.slug, asked.name, asked.good_at, asked.owns, asked.can_run)
    app.say(describe.agent_added(asked.name, asked.owns, asked.can_run), "green")
    for s in surprises:
        app.say(s, "yellow")


@command("/checkup")
def checkup_(app: App, a: Args) -> None:
    """What a plan needs from the project (commit 22e). It changes nothing in it."""
    if a.rest.strip():
        raise ValueError("usage: /checkup")
    app.check_setup()


@command("/setup")
def setup_(app: App, a: Args) -> None:
    from daedalus.terminal import checkup

    app.say(checkup.do(app.session, _id(a.rest, "/setup lock, or /setup commands")), "green")


@command("/owns")
def owns_(app: App, a: Args) -> None:
    """★ Mohamed's alone, like the rest of a role: an agent that could change its own ``owns`` could write anywhere."""
    if len(a.words) < 2:
        raise ValueError("usage: /owns <agent> <files>…, e.g. /owns backend 'src/**'")
    role = roles.set_owns(app.session, a.words[0], a.words[1:])
    app.say(describe.setup("owns_saved", name=role.name, owns=", ".join(role.owns)), "green")


@command("/review")
def review_lessons(app: App, a: Args) -> None:
    if a.rest.strip() != "lessons":
        raise ValueError("usage: /review lessons")

    def is_lesson(p) -> bool:
        if p.vault != SHARED_NAME or not p.rel_path.startswith("inbox/"):
            return False
        raw, _ = notes.split_frontmatter(p.content)
        try:
            return (yaml.safe_load(raw or "") or {}).get("type") == "lesson"
        except yaml.YAMLError:
            return False

    ids = [p.id for p in pending() if is_lesson(p)]
    if not ids:
        app.plain("No pending lessons.")
        return
    app.review(ids, after_approve=lambda p: app.say(
        f"  It's in shared:{p.rel_path} as a draft. To accept it as a lesson: /promote shared:{p.rel_path}", "dim"))


# Context sets (commit 13) -------------------------------------------------------------------------------

CONTEXT_USAGE = ("usage: /context [add <entry>… [--with-code] | rm <entry>… | clear | save <name> | use <name> | delete <name> | "
                 "list | log | adopt | pick <id> [--anyway] | undo <id>]")
CONTEXT_SUBCOMMANDS = ("add", "rm", "clear", "save", "use", "delete", "list", "log", "adopt", "pick", "undo")


@command("/context")
def context_(app: App, a: Args) -> None:
    words = a.words
    sub, args = (words[0], words[1:]) if words else ("", [])
    project = app.session.active
    if sub == "":
        show_context(app)
    elif sub == "add":
        with_code = "--with-code" in args
        entries = [x for x in args if x != "--with-code"]
        if not entries:
            raise ValueError("usage: /context add <note or code path>… [--with-code]")
        changed = context.add(app.session, entries, with_code=with_code)
        for e in changed.added:
            app.say_path(f"  added {e.kind}  ", e.path, "green")
        for e in changed.already:
            app.say_path(f"  already in the set: {e.kind}  ", e.path, "dim")
        for sk in changed.skipped:
            app.say_path("  skipped  ", f"{sk['path']}: {sk['why']}", "yellow")
        set_line(app, describe.set_changed(changed, entries))
        show_context(app)
    elif sub == "rm":
        if not args:
            raise ValueError("usage: /context rm <entry>…")
        changed = context.remove(app.session, args)
        for e in changed.removed:
            app.say_path(f"  removed {e.kind}  ", e.path)
        for e in changed.added:
            app.say_path("  kept as its own entry  ", e.path, "dim")
        for target in changed.expanded:
            app.say_path("  left out (its folder entry was expanded so everything else stays)  ", target)
        for raw in changed.missing:
            app.say(f"  not in the set: {raw}", "yellow")
        set_line(app, describe.set_changed(changed, args))
        show_context(app)
    elif sub == "clear":
        context.clear(project)
        app.plain(f"cleared {project}'s context set.")
        set_line(app, "Took everything out.")
    elif sub == "save":
        if len(args) != 1:
            raise ValueError("usage: /context save <name>")
        st, replaced = context.save(project, args[0])
        app.plain(f"saved {project}'s context set as {st.name} ({len(st.entries)} entries"
                  + (", replacing the saved set of that name)" if replaced else ")"))
        set_line(app, f"Saved as {st.name}{', replacing the one before' if replaced else ''}.")
    elif sub == "use":
        if len(args) != 1:
            raise ValueError("usage: /context use <name>")
        context.use(project, args[0])
        set_line(app, f"Using {args[0]}.")
        show_context(app)
    elif sub == "delete":
        if len(args) != 1:
            raise ValueError("usage: /context delete <name>")
        context.delete(project, args[0])
        app.plain(f"deleted the saved set {args[0]}. {project}'s set now is unchanged.")
        set_line(app, f"Deleted the saved set {args[0]}.")
    elif sub == "list":
        found = context.saved(project)
        if not found:
            app.plain(f"no saved context sets for {project}; /context save <name> saves the active one.")
        current = context.active(project)
        for name, entries, updated in found:
            mark = "*" if name == current.name else " "
            app.say(f"{mark} {name}  {len(entries)} entries  saved {updated[:16].replace('T', ' ')}")
    elif sub == "log":
        context_log(app)
    elif sub == "adopt":
        context_adopt(app)
    elif sub == "pick":  # commit 16b: the picker, applied (or Apply anyway) through the registry
        ids = [x for x in args if x != "--anyway"]
        if len(ids) != 1:
            raise ValueError("usage: /context pick <id> [--anyway]")
        done = context.apply_pick(app.session, ids[0], anyway="--anyway" in args)
        pk = done.pick
        for c in pk.changes:
            app.say_path(f"  {'added' if c['op'] == 'add' else 'removed'} {c['kind']}  ", c["path"],
                         "green" if c["op"] == "add" and done.applied else "")
        line = (f"≈{context.tokens(pk.chars_before):,} → ≈{context.tokens(pk.chars_after):,} tokens "
                f"(soft cap ≈{context.tokens(done.soft_cap):,})")
        if done.applied:
            app.plain(f"applied pick {pk.id}: {line}. /context undo {pk.id} puts the set back.")
        else:
            app.say(f"not applied: pick {pk.id} would put the set over its soft cap, {line}. "
                    f"/context pick {pk.id} --anyway applies it.", "yellow")
    elif sub == "undo":
        if len(args) != 1:
            raise ValueError("usage: /context undo <id>")
        pk = context.undo_pick(app.session, args[0])
        app.plain(f"undid pick {pk.id}: {project}'s set is back as it was before it.")
        set_line(app, "Undone: the files are as they were.")
        show_context(app)
    else:
        raise ValueError(CONTEXT_USAGE)


def set_line(app: App, text: str) -> None:
    """What changed, in one line, for a page that shows the set itself (commit 21b)."""
    app.ui.emit(frontend.Progress("context", {"line": text}))


def show_context(app: App) -> None:
    current = context.active(app.session.active)
    saved_as = f"saved as {current.name}" if current.name else "not saved"
    if current.name:
        same = [e for n, e, _ in context.saved(app.session.active) if n == current.name]
        if same and tuple(same[0]) != current.entries:
            saved_as += ", changed since"
    app.say(f"context set · {app.session.active} · {saved_as} · {len(current.entries)} "
            f"entr{'y' if len(current.entries) == 1 else 'ies'}", "bold")
    if not current.entries:
        app.plain("  empty: /context add <note or code path> puts something in it.")
        return
    sizes, skipped = context.sizes(app.session, current.entries)
    total = 0
    for sz in sizes:
        total += sz.chars
        files = f" ({sz.files} files)" if sz.entry.is_dir else ""
        # Sizes first, the path last and whole: a path is never cut, at any width.
        app.say_path(f"  {sz.chars:>9,} chars  ≈ {context.tokens(sz.chars):>7,} tokens  {sz.entry.kind}  ",
                     sz.entry.path + files)
        for problem in sz.problems:
            app.say_path("      unavailable: ", problem, "yellow")
    for sk in skipped:
        app.say_path("      skipped: ", f"{sk['path']}: {sk['why']}", "yellow")
    app.say(f"  {total:>9,} chars  ≈ {context.tokens(total):>7,} tokens  total (≈ is characters ÷ 4)", "bold")
    cap = context.soft_cap(app.session)
    if total > cap:
        app.say(f"⚠ {total:,} characters is above the soft cap of {cap:,} (context_soft_cap in "
                "daedalus.toml): every read_context call sends all of it.", "bold yellow")


def context_log(app: App) -> None:
    view = panels.reads_view(app.session)  # Claude's window shows the same groups
    project, w = view["project"], view["window"]
    if w is None:
        app.plain(f"Claude hasn't read anything in {project} through daedalus-mcp yet.")
        return
    refused = view["refused"]
    opened = "the server starting" if w["opened_by"] == "server_start" else "read_context"
    app.say(f"Claude's reads in {project} · window {w['id']} (from {opened}, "
            f"{w['opened_at'][:19].replace('T', ' ')} UTC, daedalus-mcp pid {w['pid']}) · {w['reads']} reads"
            + (f", {len(refused)} refused" if refused else ""), "bold")
    if refused:  # ★ their own group, first: nothing was read, so no sizes
        app.say(f"refused: {len(refused)} (nothing was read; they don't count toward the budget or the plan rules)",
                "bold red")
        for r in refused:
            app.say_path(f"  {r['tool']}  {r['kind']}  ", r["target"], "red")
            app.say(f"      refused: {r['refusal']}", "red")
            if r["reason"]:
                app.say(f"      reason given: {r['reason']}", "dim")
    if not w["reads"]:
        app.plain("  none yet in this window.")
        return
    for inside in (False, True):
        group = view["inside" if inside else "outside"]
        chars = sum(g["chars"] for g in group)
        title = (f"outside the set: {len(group)} paths, {chars:,} chars (exploration budget {view['budget']:,})"
                 if not inside else f"in the set: {len(group)} paths, {chars:,} chars")
        app.say(title, "bold yellow" if not inside and group else "bold")
        for g in group:
            times = f" ×{g['n']}" if g["n"] > 1 else ""
            app.say_path(f"  {g['chars']:>9,} chars  {'/'.join(g['tools'])}{times}  {g['kind']}  ", g["target"],
                         "yellow" if not inside else "")
            for reason in g["reasons"]:
                app.say(f"      reason: {reason}", "yellow" if not inside else "dim")


def context_adopt(app: App) -> None:
    project = app.session.active
    w = context.latest_window(project)
    current = context.active(project).entries
    offered = []
    if w is not None:
        for target, _chars in context.outside_totals(project, w.id):
            kind = "note" if ":" in target else "code"
            if not context.in_set(current, kind, target):
                offered.append(target)
    if not offered:
        app.plain(f"nothing to adopt: Claude's latest window in {project} has no reads outside the set.")
        return
    for n, target in enumerate(offered):
        try:
            answer = app.ask_line(f"add {target} to {project}'s context set? [y/n] ", frontend.YES_NO).strip().lower()
        except (EOFError, KeyboardInterrupt):  # declined: the rest are left out
            for rest in offered[n:]:
                app.say(f"  left out {rest}", "dim")
            break
        if answer != "y":
            app.say(f"  left out {target}", "dim")
            continue
        try:
            changed = context.add(app.session, [target])
        except context.ContextError as e:
            app.say(f"  can't add {target}: {e}", "red")
            continue
        for e in changed.added:
            app.say_path(f"  added {e.kind}  ", e.path, "green")
    show_context(app)


def context_completions(app: App, text: str) -> tuple[list[str], str]:
    """(candidates, the word being completed) for a line being typed: /context's subcommands, then note stems and
    code paths for add, the set's entries for rm, saved names for use."""
    if not text.startswith("/context "):
        return [], ""
    parts = text.split(" ")
    word = parts[-1]
    if len(parts) == 2:
        return [c for c in CONTEXT_SUBCOMMANDS if c.startswith(word)], word
    sub = parts[1]
    if sub == "add":
        pool = context.completions(app.session) + (["--with-code"] if word.startswith("-") else [])
    elif sub == "rm":
        pool = [e.path for e in context.active(app.session.active).entries]
    elif sub in ("use", "delete"):
        pool = [n for n, _, _ in context.saved(app.session.active)]
    else:
        return [], word
    return [c for c in pool if c.startswith(word)], word


def completions(app: App, text: str, registry: dict[str, Command] | None = None) -> tuple[list[str], str]:
    """What both front ends offer for a line being typed: command names, then /context's own completions."""
    if text.startswith("/") and " " not in text:
        return [n for n in names(registry) if n.startswith(text)], text
    return context_completions(app, text)


# Lint (commit 15) ---------------------------------------------------------------------------------------------

def _lint_code(app: App) -> None:
    from daedalus.sandbox import exec as sandbox_exec
    from daedalus.sandbox import runner

    from . import describe, errors

    found = errors.check_now(app.session, app.runner or runner.run, sandbox_exec.spawn)
    here = [e for errs in (*found.agents.values(), found.nobody) for e in errs if e.vault is None]
    for e in here:
        app.say(e.text, soft_wrap=True)  # not red: finding errors is what it's for, and it worked
    skipped = [s for each in found.skipped.values() for s in each]
    if found.problem:
        raise ValueError(describe.sentence(found.problem))
    app.say(describe.lint_state(len(here), False, len(skipped)), "" if here else "green")
    for s in dict.fromkeys(skipped):
        app.say(f"{s}.", "yellow", soft_wrap=True)


@command("/lint")
def lint_(app: App, a: Args) -> None:
    """/lint [project] [--all]: lint the vaults and their code links. It only reads; fixes are yours, in Obsidian.
    /lint --code (commit 22a, the cards' "Check now"): the project's own linter on its code, building its environment first if
    it isn't there."""
    from daedalus.core import lint

    words = a.words
    if words == ["--code"]:
        return _lint_code(app)
    everything = "--all" in words
    rest = [w for w in words if w != "--all"]
    if len(rest) > 1 or any(w.startswith("-") for w in rest):
        raise ValueError("usage: /lint [project] [--all], or /lint --code")
    project = rest[0] if rest else app.session.active
    if project not in app.session.registry.projects:
        raise ValueError(f"no project {project!r} in the registry")
    findings = lint.lint(app.session.registry, project, everything=everything)
    styles = {"error": "red", "warning": "yellow", "info": "dim"}
    for text, sev in lint.report(findings):
        app.say(text, styles.get(sev, "bold" if not text.startswith(" ") else ""), soft_wrap=True)


# Proposals and plans --------------------------------------------------------------------------------------

@command("/cost")
def cost(app: App, a: Args) -> None:
    now = ledger.utc_now()
    for label, t in (("this session", ledger.totals(session_id=app.session_id)),
                     ("today", ledger.totals(since_utc=ledger.start_of_day(now)))):
        est = f", {t.estimated_calls} estimated" if t.estimated_calls else ""
        app.plain(f"{label:13} {t.calls} call(s){est}   ↑ {t.prompt_cache_hit + t.prompt_cache_miss:,} "
                  f"({t.prompt_cache_hit:,} cached)   ↓ {t.completion:,} (reasoning {t.reasoning:,})   "
                  f"${t.cost_usd:.4f}")
    app.plain(f"cap           ${app.cfg.cap():.2f} a day, from midnight to midnight")
    try:
        b = app.ds.balance()
        infos = ", ".join(f"{i.get('total_balance')} {i.get('currency')}" for i in b.get("balance_infos", []))
        ok = "" if b.get("is_available", True) else " (not enough for API calls)"
        app.plain(f"balance       {infos or 'unknown'}{ok}")
    except DeepSeekError as e:
        app.say(f"balance       unavailable: {e}", "yellow")


@command("/pending")
def pending_(app: App, a: Args) -> None:
    in_scope = {name for name, _ in app.session.scope}
    rows = [p for p in pending() if p.vault in in_scope]
    for p in rows:
        app.plain(f"{p.id}  {p.kind:6}  {p.vault}:{p.rel_path}  ({p.source}) {p.summary}")
    if not rows:
        app.plain("no pending proposals")


@command("/plans")
def plans_(app: App, a: Args) -> None:
    listed = plans.list_plans(app.session)
    say = app.say  # wikilinks aren't rich markup

    def marks(entry: dict[str, Any]) -> str:
        return ", ".join(f"{d['category']} {d['marked']}" for d in entry["decisions"]) or "no decisions"

    app.say(f"Pending plans in {listed['project']}:", "bold")
    for e in listed["pending"]:
        n = e["tasks"]
        say(f"{e['id']}  {e['slug']} v{e['version']}  {n} task{'s' if n != 1 else ''}  decisions: {marks(e)}")
        for v in e["chain"][:-1]:
            why = f": {v['reason']}" if v["reason"] and v["status"] == "rejected" else ""
            say(f"    v{v['version']} {v['status']}{why}  ({v['id'] or v['rel_path']})")
    if not listed["pending"]:
        say("  none")
    if listed["rejected"]:
        app.say("Rejected, not yet revised:", "bold")
        for e in listed["rejected"]:
            say(f"{e['id']}  {e['slug']} v{e['version']}  rejected: {e['rejection_reason']}")
    app.say("Approved plans:", "bold")
    for e in listed["approved"]:
        version = f" v{e['version']}" if e["version"] else ""
        r = e.get("run")
        ran = ("  not run yet (/run " + f"{e['slug']}{'-v' + str(e['version']) if e['version'] else ''})"
               if r is None else f"  run {r['status']}" + (f" ({r['stop_reason']})" if r["stop_reason"] else "")
               + " · " + ", ".join(f"{t['id']} {t['status']}" for t in r["tasks"])
               + (f" · closed: merged at {r['merged_sha'][:7]}" if r.get("merged_sha") else ""))
        say(f"{e['id'] or '-':14}  {e['slug']}{version}  {e['rel_path']}{ran}")
    if not listed["approved"]:
        say("  none")


@command("/diff")
def diff_(app: App, a: Args) -> None:
    change_id = _id(a.rest, "/diff <id>")
    rec = queue.get(change_id)
    if is_plan_proposal(rec):
        show_plan(app, rec)
    else:
        app.say(diff(change_id))


def show_plan(app: App, rec) -> None:
    """A plan, readably: the spec, the decisions first (new ones highlighted), the tasks, then the body."""
    pv = plans.view(rec.content, rec.rel_path)
    say = app.say  # wikilinks aren't rich markup
    app.say(f"{rec.id}  plan {pv.slug} v{pv.version}  ({rec.source}, {rec.status})  {rec.vault}:{rec.rel_path}",
            "bold")
    if pv.spec:
        say(f"spec: {pv.spec}")
    for said in pv.asked:
        say("asked:")
        app.plain(said)
    if pv.supersedes:
        say(f"supersedes: {pv.supersedes}")
    decisions_table(app, pv)
    app.say(f"Tasks ({len(pv.tasks)})", "bold")
    for t in pv.tasks:
        app.say(f"{t.id}  {t.summary}", "bold")
        if t.agent:
            say(f"    agent:      {t.agent} ({t.goal or '?'})" + (f", after {', '.join(t.after)}" if t.after else ""))
        say(f"    files:      {', '.join(t.files)}")
        if t.red_test:
            say(f"    red test:   {', '.join(t.red_test)}")
        for ref, why in t.may_pass:
            say(f"    {describe.not_shown_failing(ref, why)}")
        if t.red_test_note:
            say(f"    red note:   {t.red_test_note}")
        say(f"    done when:  {t.done_when}")
        budget = f"${t.budget_usd:.2f}" if isinstance(t.budget_usd, (int, float)) else str(t.budget_usd)
        say(f"    caps:       {t.max_iterations} iterations, {budget}")
        if t.protected:
            say(f"    protected:  {', '.join(t.protected)}")
    context_used(app, pv)
    if pv.body:
        app.markdown(pv.body)


def context_used(app: App, pv: plans.PlanView) -> None:
    """What Claude read to write the plan (the server's record): outside reads first, highlighted, with reasons;
    then any reads refused in that window, apart."""
    if not pv.context_used:
        app.say("Context used: none recorded (submitted before commit 13, or nothing was read)")
    outside = [u for u in pv.context_used if not u.get("in_set")]
    inside = [u for u in pv.context_used if u.get("in_set")]
    if pv.context_used:
        app.say(f"Context used ({len(pv.context_used)}: {len(inside)} in the set, {len(outside)} outside it)", "bold")
    for u in outside:
        app.say_path("  outside  ", str(u.get("note") or u.get("path")), "bold yellow")
        app.say(f"           reason: {u.get('reason') or '(none recorded)'}", "yellow")
    for u in inside:
        app.say_path("  in set   ", str(u.get("note") or u.get("path")))
    if pv.refused_reads:  # kept apart from context_used: these were asked for and refused, never read
        app.say(f"Refused reads in this window ({len(pv.refused_reads)})", "bold red")
        for u in pv.refused_reads:
            app.say_path(f"  {u.get('tool', '?')}  ", str(u.get("note") or u.get("path")), "red")
            app.say(f"           refused: {u.get('refusal')}", "red")


def decisions_table(app: App, pv: plans.PlanView, stems: dict[int, str] | None = None) -> int:
    """The plan's decisions, NEW ones highlighted (with the note approval writes, if known). Returns the count of
    new ones."""
    new_ = sum(d.is_new for d in pv.decisions)
    if not pv.decisions:
        app.say("Decisions: none")
        return 0
    rows = []
    for d in pv.decisions:
        if d.is_new:
            rows.append(((d.category, d.choice, "NEW: binding once approved"), "bold yellow"))
        else:
            rows.append(((d.category, d.choice, f"cited {d.basis}"), ""))
    app.table(f"Decisions ({len(pv.decisions)}; {new_} new)", ("category", "choice", "basis"), rows)
    # File names never go in a table cell, where they'd be cut: each prints whole, on its own line.
    for i, d in enumerate(pv.decisions, 1):
        if d.is_new and stems and i in stems:
            app.say_path(f"  decision {i} → ", f"decisions/{stems[i]}.md", "yellow")
        if d.consequences:
            app.say(f"  decision {i} consequences: {d.consequences}")
    if new_:
        app.say(f"Approving this plan makes {new_} new decision{'s' if new_ != 1 else ''} binding.", "bold yellow")
    return new_


@command("/approve")
def approve(app: App, a: Args) -> None:
    words = a.words
    if len(words) not in (1, 3) or (len(words) == 3 and words[1] != "--pick"):
        raise ValueError("usage: /approve <id> [--pick <n>,<n>…]")
    picks = [int(n) for n in words[2].split(",")] if len(words) == 3 and re.fullmatch(r"\d+(,\d+)*", words[2]) else None
    if len(words) == 3 and picks is None:
        raise ValueError("--pick takes one number for each of the plan's choices, such as 1,2")
    if is_plan_proposal(queue.get(words[0])):
        approve_plan(app, words[0], picks)
    else:
        p = apply(app.session, words[0])
        app.plain(f"applied {p.id}: {p.vault}:{p.rel_path} in commit {p.commit_sha[:7]}")


def approve_plan(app: App, change_id: str, picks: list[int] | None = None) -> None:
    """/approve on a plan: re-check it, show the decisions again, and write nothing without an explicit y. ``picks``: what he chose on the
    page. ★ One that changes the tasks starts nothing: the plan goes back to Claude, with his choices saved as decisions."""
    rec = queue.get(change_id)
    chosen = plans.picked(app.session, plans.view(rec.content, rec.rel_path), picks)
    if any(o.changes_tasks for _, o in chosen):
        done, refs = plans.choose_otherwise(app.session, change_id, picks or [])
        app.say(describe.sent_back_to_claude(len(refs)), "green")
        for ref in refs:
            app.say_path("  ", ref)
        app.planning_wanted(planning.waiting(app.session.active, f"{done.rel_path.rpartition('/')[2].removesuffix('.md')}")[0].id)
        return
    app.check_setup()
    try:
        prep = plans.prepare_approval(app.session, change_id, daily_cap=app.cfg.cap(), picks=picks)
    except plans.PlanInvalid as e:
        app.say(f"error: {e.target}", "red")
        for err in e.errors:
            app.say(f"  {err}", "red")
        return
    n = decisions_table(app, prep.view, {d.index: d.stem for d in prep.decisions})
    question = panels.approval_question(n, prep.slug, prep.version)  # the page's own press answers this
    try:
        answer = app.ask_line(question, frontend.YES_NO).strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer != "y":
        app.plain(f"not approved; {change_id} stays pending. Nothing was written.")
        return
    done = plans.approve_plan(app.session, change_id, daily_cap=app.cfg.cap(), picks=picks)
    app.say(f"approved plan {done.slug} v{done.version} in commit {done.commit_sha[:7]}:")
    for ref in (done.plan_ref, *done.decision_refs):
        app.say_path("  ", ref)
    if done.decision_refs:
        app.say(f"{len(done.decision_refs)} new decision(s) are now precedent. /run {done.slug} runs its tasks.",
                "green")


@command("/change")
def change(app: App, a: Args) -> None:
    """★ Mohamed's alone (commit 23d): what he wants different in a plan, in his own words. It goes to Claude."""
    ref, _, words = a.raw.partition(" ")
    if not ref or not words.strip():
        raise ValueError("usage: /change <plan> <what should be different>")
    made = planning.change(app.session, ref, words, typed=words not in describe.BUTTONS_WORDS)  # ★ to the letter
    app.say(describe.sent_back_to_claude(0), "green")
    app.planning_wanted(made.id)


@command("/plan")
def plan_(app: App, a: Args) -> None:
    """★ Mohamed's alone (commit 23e): what he wants built, in his own words, to the letter. Claude and the orchestrator plan it."""
    if not a.raw.strip():
        raise ValueError("usage: /plan <what you want to build>")
    if app.planner is None:
        raise ValueError("Claude is started from the browser: daedalus ui")
    app.planner.new(a.raw)
    app.say(describe.PLANNING_STARTED, "green")


@command("/planning")
def planning_(app: App, a: Args) -> None:
    """★ Mohamed's alone: how the planning stands, and going on with it, stopping it, or leaving it."""
    what, pid = (*a.words, "", "")[:2]
    if len(a.words) > 2 or what not in ("", "again", "stop", "drop") or (what in ("again", "drop")) != bool(pid):
        raise ValueError("usage: /planning [stop | again <id> | drop <id>]")
    if what == "drop":
        if planning.get(pid).project != app.session.active:
            raise ValueError("that request is another project's")
        planning.drop(pid)
        app.say(describe.PLANNING_DROPPED)
    elif what:
        if app.planner is None:
            raise ValueError("Claude is started from the browser: daedalus ui")
        app.planner.stop() if what == "stop" else app.planner.start(pid)
        app.say(describe.PLANNING_STOPS if what == "stop" else describe.PLANNING_STARTED)
    else:
        for p in planning.waiting(app.session.active):
            app.plain(f"{p.id}  {p.status}{f' ({p.paused_for})' if p.paused_for else ''}  {p.plan or 'a new plan'}: {describe.one_line(p.words, 120)}")
            for s in planning.steps(p.id):
                app.plain(f"    {s.who}: {s.line}")
        if not planning.waiting(app.session.active):
            app.plain("nothing is being planned")


@command("/reject")
def reject_(app: App, a: Args) -> None:
    change_id, _, reason = a.rest.partition(" ")
    p = reject(_id(change_id, "/reject <id> <reason>"), reason.strip())
    app.plain(f"rejected {p.id}: {p.status_reason}")


@command("/run")
def run(app: App, a: Args) -> None:
    app.run_plan(_id(a.rest, "/run <plan>"))


@command("/runs")
def runs(app: App, a: Args) -> None:
    app.say(planrun.format_runs(planrun.read_runs(app.session, a.rest or None)))


COMMANDS = names()
