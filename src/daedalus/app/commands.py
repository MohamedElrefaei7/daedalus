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

from daedalus.core import accept, activity, beginning, context, freenotes, idea, items, messages, notes, planning, plans, queue, roles, titles, worktree
from daedalus.core.apply import apply, diff, is_plan_proposal, pending, reject
from daedalus.core import versions
from daedalus.core.goals import GoalError
from daedalus.core.ingest import ingest
from daedalus.core.lifecycle import LifecycleError, new_project
from daedalus.core.policy import Op, PolicyError, authorize
from daedalus.core.registry import SHARED_NAME, RegistryError, load_registry
from daedalus.core.session import Session
from daedalus.core.state import StateError, drop, pull
from daedalus.core.tools import RefError
from daedalus.sandbox.errors import SandboxError
from daedalus.terminal import ledger, obsidian, planrun, trying
from daedalus.terminal import versions as acts
from daedalus.terminal import loop as goal_loop
from daedalus.terminal.deepseek import DeepSeekError
from daedalus.toolset import refusal

from . import about, describe, frontend, ideas, newagent, panels, reading, ready, waiting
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
/again <id> [drop]     ask the orchestrator again what it couldn't finish answering, or leave it
/gotit <what>…         clear what was handled for you from its list (the page's Got it); the records keep it
/titles [save]         which saved decisions would get the question you answered as their title; save does it
/undo <id>             take back one note an agent wrote
/checked <note>        mark a note an agent wrote or changed as checked by you
/promote <note> [dir]  accept an inbox draft into the folder its type maps to (e.g. components/)
/takeback <note>       take back a lesson or practice you kept: agents aren't given it from their next call on
/wt new <slug>         a git worktree for the agent, on branch agent/<slug>, from your checkout's HEAD
/wt list               worktrees: branch, commits ahead, uncommitted changes
/wt diff <slug>        what agent/<slug> changes, against its merge base with HEAD
/wt merge <slug>       merge agent/<slug> into your checkout (--no-ff); refused if your checkout is dirty
/wt drop <slug> [--force]  remove the worktree and its branch; unmerged work needs --force
/version               what's in the project, what isn't yet, and what to call each thing
/version add|out|aside|pickup|try|stop <what>  put it in the project, take it out, set it aside, go on with it, or try it
/version copy [name]   a separate copy of the project to work in, and /version drop <what> removes one; /version back <commit> <when> goes back to how it was then
/version send|tidy     put the project on GitHub, or remove finished copies: both ask first
/version undo <id>     take one of these back; /version yes|no <id> answers what you were asked
/about <id> <words>    ask about a decision that waits for you, or say what you want instead
/settle <id>           yes, those words of yours are the answer
/rework <id> <option>  go on with a stuck plan the way that option says
/ways handle|ask       when only the way of working changes, it's handled and you're told, or you're asked first
/finished add|ask      finished work that passes its checks is added and you're told, or you're asked first
/start <command> [--no-page]  how this project is started, to try something before it's in
/code <slug> [agent]   coder mode: an agent (backend, if you don't say) edits and runs checks in that worktree
/code off              leave coder mode, offering to commit the worktree's changes
/goal <note> [agent]   an agent (backend, if you don't say) works on a goal note you wrote, in a fresh worktree
/goal resume [text]    continue a paused or stopped run; text is guidance for the next iteration
/goal list             goal runs and their state
/update <plan>         an agent settles a finished plan's conflicts with main, in a copy (at most $0.05)
/fix <agent>           the agent fixes the lint errors in the files it owns and the notes it wrote (at most $0.05)
/agent new "<name>" "<what it's good at>" --owns <folders>… [--run <commands>…]
                       add an agent: its note in agents/, from the template, with exactly that
/checkup               what a plan will need from this project, whether it's there, and what to do about what isn't
/setup lock|commands   make or update uv.lock, or make daedalus.toml, and commit it
/owns <agent> <files>… which files an agent may write, as patterns (src/**); only that line of its note changes
/review lessons        walk pending lessons in the shared inbox: approve, reject, or skip
/end                   propose a CONTEXT.md log entry for this session, review proposals, exit
/cost                  calls, tokens, and dollars for this session and today, plus the DeepSeek balance
/pending               proposals waiting for you
/plans                 Claude's plans: pending (with their versions), approved, and rejected
/diff <id>             what a proposal would change (a plan: its decisions first, then its tasks)
/approve <id> [--pick 1,2]  apply a proposal and commit it (a plan: shows its decisions and asks first;
                       --pick: which option of each of its choices)
/plan <words>          what you want built: the orchestrator and Claude plan it, and the plan waits for you (in the browser)
/planning              how that stands
/planning stop         stop planning; /planning again <id> goes on with it, /planning drop <id> leaves it
/planning chat [n]     plan what you said in your last n messages to the orchestrator (1, if you don't say)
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
    line, _, idea = a.raw.partition("\n")  # ★ his idea is everything after the first line, to the letter
    words = shlex.split(line)
    if words[1:2] == ["--at"] and len(words) in (3, 3 + 2 * words.count("--with")):  # commit 26b: from nothing
        if any(w != "--with" for w in words[3::2]):
            raise ValueError("usage: /new <name> --at <folder> [--with frontend]")
        try:
            begun = beginning.begin(words[0], words[2], idea, tuple(words[4::2]), app.registry_path, app.state_path)
        except beginning.CantBegin as e:
            raise ValueError(describe.cant_begin(e.why, **e.about)) from None
        app.say(describe.begun(begun.name, str(begun.place)), "green")
        return
    if len(words) != 3 or words[1] != "--repo" or idea:
        raise ValueError("usage: /new <name> --at <folder>, or /new <name> --repo <path> for a project that's there already")
    made = new_project(words[0], words[2], app.registry_path, app.state_path)
    app.plain(f"{len(made.files)} files committed in {made.repo} as \"init: daedalus vault from "
              f"template\" ({made.commit_sha[:7]}).")
    app.plain(made.instructions())
    app.say(describe.setup("heading"), "bold")
    app.check_setup(Session(load_registry(app.registry_path), words[0]))


@command("/idea")
def his_idea(app: App, a: Args) -> None:
    """★ His own words (commit 26c). Everything after the first line is the text, to the letter; no act runs this, so no agent can."""
    line, _, text = a.raw.partition("\n")
    words = line.split()
    try:
        if not words:
            now = idea.read(app.session)
            app.plain(now.text if now else describe.IDEA_WORDS["none"])
        elif words[0] == "--save" and len(words) <= 2:
            app.say(describe.idea_saved(idea.save(app.session, text, words[1] if len(words) == 2 else "")), "green")
        elif words[0] == "--answer" and len(words) == 2:
            p, done = ideas.answer(app.session, words[1], text)
            app.say(describe.idea_answered(p.said, p.kind == idea.PLACEHOLDER), "green")
            app.say_path("  ", done.decision_ref)
        elif words == ["--look"] and not text and app.ideas is not None:
            app.ideas.nudge(again=True)
            app.say(describe.IDEA_LOOKING)
        else:
            raise ValueError("usage: /idea, or on the Plans page")
    except idea.IdeaError as e:
        raise ValueError(describe.IDEA_REFUSED[e.why]) from None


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
        if about.is_question(app, change_id, text):  # ★ it would be saved word for word as his decision (commit 25c)
            raise ValueError(describe.asked_instead(change_id))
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


@command("/about")
def about_(app: App, a: Args) -> None:
    """★ Mohamed's alone (commit 25c): a question about a decision, or his own answer to it. A question never closes it."""
    item, _, text = a.rest.partition(" ")
    if not item or not text.strip():
        raise ValueError("usage: /about <decision-id> <what you want to ask, or your answer>")
    app.plain(about.hear(app, messages.get(item).item or item if messages.exists(item) else item, text))


@command("/settle")
def settle(app: App, a: Args) -> None:
    """★ Mohamed's alone: yes, the words he was asked about are his answer."""
    if not a.rest or " " in a.rest:
        raise ValueError("usage: /settle <decision-id>")
    app.plain(about.settle(app, a.rest))


@command("/rework")
def rework_(app: App, a: Args) -> None:
    """★ Mohamed's alone: one of the ways to go on that he was shown, by its number."""
    item, _, n = a.rest.partition(" ")
    if not item or not n.isdigit():
        raise ValueError("usage: /rework <id> <option>")
    app.another_way(item, int(n))
    app.plain(describe.CHOSEN)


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


@command("/again")
def again(app: App, a: Args) -> None:
    """★ Mohamed's (commit 24.0): a message whose answer was cut off twice, asked once more, or left."""
    item, _, rest = a.rest.strip().partition(" ")
    if not item or rest not in ("", "drop"):
        raise ValueError("usage: /again <id> [drop]")
    if items.get(item).project != app.session.active:
        raise ValueError(f"{item} isn't a message in {app.session.active}")
    if not rest:
        return app.ask_again(item)
    items.what_he_asked(item)
    items.settle(item)
    app.plain(describe.LEFT_IT)


@command("/script")
def script(app: App, a: Args) -> None:
    """★ Mohamed's alone (commit 26a): whether one package may run its own program while it's installed."""
    from daedalus.sandbox import packages

    item, _, said = a.rest.strip().partition(" ")
    if not item or said not in ("yes", "no"):
        raise ValueError("usage: /script <id> yes|no")
    i = items.get(item)
    if i.project != app.session.active or i.kind != items.SCRIPT or not i.open:
        raise ValueError(f"{item} isn't a package that waits for you in {app.session.active}")
    packages.answer(app.session.active, i.ref, said == "yes")
    items.settle(item)
    app.plain(describe.SCRIPT_SAID[said].format(name=i.ref.rsplit("@", 1)[0]))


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


@command("/gotit")
def gotit(app: App, a: Args) -> None:
    """★ Mohamed's (commit 24a): "Got it" under "Handled for you"."""
    if not a.words:
        raise ValueError("usage: /gotit answer:<id> or kept:<a shared lesson or practice>, one or more")
    app.plain(describe.got_it(waiting.got_it(app.session, a.words)))


@command("/titles")
def titles_(app: App, a: Args) -> None:
    """★ Mohamed's (commit 24a): existing decisions get the question he answered as their title. Only shown, unless he says save."""
    if a.rest not in ("", "save"):
        raise ValueError("usage: /titles [save]")
    found = titles.better(app.session)
    for b in found:
        app.plain(describe.retitled(b.rel_path, b.was, b.now))
    if not found:
        app.say(describe.TITLES_FINE)
    elif a.rest:
        app.say(describe.titles_saved(len(found), titles.save(app.session, found)), "green")
    else:
        app.say(describe.TITLES_HOW)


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


@command("/version")
def version(app: App, a: Args) -> None:
    """★ Everything that can be done to the project itself (commit 25.0). The page's buttons and the version control agent end here too."""
    words, seen = a.words, None
    if "--seen" in words[:-1]:
        at = words.index("--seen")
        seen, words = words[at + 1], words[:at] + words[at + 2:]
    sub, rest = (words[0], words[1:]) if words else ("", [])
    if not sub:
        for w in acts.works(app.session):
            app.plain(f"{w.key:24} {describe.VERSION_STATE[w.state]:22} {w.title}")
        return
    if sub in ("yes", "no") and len(rest) == 1:
        app.version_answer(rest[0], sub == "yes")
    elif sub == "undo" and len(rest) == 1:
        app.version("undo", ref=rest[0])
    elif sub == "back" and rest:
        app.version("back", ref=rest[0], title=" ".join(rest[1:]) or describe.THEN, given=seen)
    elif sub == "copy":
        app.version("copy", title=" ".join(rest))
    elif sub in ("send", "tidy") and not rest:
        app.version(sub)
    elif sub in ("add", "out", "aside", "pickup", "try", "stop", "drop") and rest:
        app.version(sub, keys=tuple(rest), given=seen)
    else:
        raise ValueError("usage: /version [add|out|aside|pickup|try|stop|drop <what> | copy [name] | back <commit> <when> | send | tidy | undo <id> | yes|no <id>]")


@command("/finished")
def finished(app: App, a: Args) -> None:
    """★ His switch, and only his: whether finished work is added by itself."""
    if a.rest not in versions.SETTINGS["finished"]:
        raise ValueError(f"usage: /finished add|ask (now: {versions.setting(app.session.active, 'finished')})")
    versions.set_setting(app.session.active, "finished", a.rest)
    app.plain(describe.FINISHED_SET[a.rest])
    if a.rest == "add":
        app.add_finished()


@command("/ways")
def ways(app: App, a: Args) -> None:
    """★ His switch, and only his (commit 25c): whether he's asked when only the way of working changes."""
    if a.rest not in versions.SETTINGS["ways"]:
        raise ValueError(f"usage: /ways handle|ask (now: {versions.setting(app.session.active, 'ways')})")
    versions.set_setting(app.session.active, "ways", a.rest)
    app.plain(describe.WAYS_SET[a.rest])


@command("/start")
def start(app: App, a: Args) -> None:
    """★ How the project is started, for trying something. Only he sets it."""
    line = a.rest.removesuffix("--no-page").strip()
    trying.check_start(line)
    versions.set_setting(app.session.active, "start", line)
    versions.set_setting(app.session.active, "start_kind", "terminal" if a.rest.endswith("--no-page") else "web")
    app.plain(describe.start_set(line))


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
    ready.look(app.ds)  # DeepSeek's key and Claude's login: his to put right, and he may just have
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


def completions(app: App, text: str, registry: dict[str, Command] | None = None) -> tuple[list[str], str]:
    """What both front ends offer for a line being typed: command names."""
    return ([n for n in names(registry) if n.startswith(text)], text) if text.startswith("/") and " " not in text else ([], text)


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
    """What Claude read to write the plan (the server's record): what it looked for itself first, highlighted, then what the briefing gave, with reasons;
    then any reads refused in that window, apart."""
    if not pv.context_used:
        app.say("Context used: none recorded (submitted before commit 13, or nothing was read)")
    outside = [u for u in pv.context_used if not u.get("in_set")]
    inside = [u for u in pv.context_used if u.get("in_set")]
    if pv.context_used:
        app.say(f"Context used ({len(pv.context_used)}: {len(inside)} given, {len(outside)} read besides)", "bold")
    for u in outside:
        app.say_path("  read     ", str(u.get("note") or u.get("path")), "bold yellow")
        app.say(f"           reason: {u.get('reason') or '(none recorded)'}", "yellow")
    for u in inside:
        app.say_path("  given    ", str(u.get("note") or u.get("path")))
        if u.get("reason"):
            app.say(f"           reason: {u['reason']}")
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
        app.say(f"{len(done.decision_refs)} new decision(s), and every agent follows them from now on. /run {done.slug} starts it.",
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
    """How the planning stands, and going on with it, stopping it, or leaving it, which are Mohamed's alone. ★ ``chat`` is how the
    orchestrator starts it when he asks in its window (commit 23f): Claude gets his messages exactly, never the orchestrator's version."""
    what, pid = (*a.words, "", "")[:2]
    if len(a.words) > 2 or what not in ("", "again", "stop", "drop", "chat") or (what != "chat" and (what in ("again", "drop")) != bool(pid)):
        raise ValueError("usage: /planning [stop | again <id> | drop <id> | chat <how many messages>]")
    if what == "chat":
        if app.planner is None:
            raise ValueError("Claude is started from the browser: daedalus ui")
        text, typed = app.his_words(int(pid) if pid.isdigit() else 1)
        app.planner.new(text, typed)
        app.said.clear()  # ★ the same words don't start another
        app.say(describe.PLANNING_STARTED, "green")
    elif what == "drop":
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
            for s, line, _full in reading.shown(planning.steps(p.id)):
                app.plain(f"    {s.who}: {line}")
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
