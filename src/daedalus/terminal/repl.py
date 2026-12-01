"""daedalus: the terminal REPL. Ask a question; a DeepSeek agent answers with the vault tools.

    daedalus [project]     # set the active project (as `python -m daedalus.state set-active`), then start

Commands: /new, /vaults, /vault, /pull, /drop, /open, /here, /add, /answer, /promote, /wt, /code, /goal, /review,
/context, /end, /cost, /pending, /plans, /diff, /approve, /reject, /run, /runs, /help, /quit.
The Textual interface comes in commit 14; this is the plain REPL.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import logging
import secrets as _stdlib_secrets
import shlex
import sys
from pathlib import Path
from typing import Any, Callable

from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.table import Table
from rich.text import Text

from daedalus import secrets
import yaml

from daedalus.core import accept, context, notes, plans, queue, worktree
from daedalus.core.goals import GoalError
from daedalus.core.registry import SHARED_NAME
from daedalus.core.apply import apply, diff, is_plan_proposal, pending, reject
from daedalus.core.ingest import ingest
from daedalus.core.lifecycle import LifecycleError, new_project
from daedalus.core.policy import Op, PolicyError, authorize
from daedalus.core.registry import RegistryError, load_registry
from daedalus.core.session import Session
from daedalus.core.state import StateError, drop, load_session, pull, set_active
from daedalus.core.tools import RefError
from daedalus.sandbox.errors import SandboxError

from . import ledger, obsidian
from daedalus.toolset import refusal

from daedalus.core import planruns

from . import loop as goal_loop
from . import planrun
from .agent import Agent, Events, ToolOutcome, tool_label
from .config import Config, ConfigError, load_config
from .deepseek import DeepSeek, DeepSeekError, Reply
from .ledger import CapExceeded
from .meter import Interrupted, Reading, render

log = logging.getLogger("daedalus.terminal")

# Every slash command the REPL handles. Commands are Mohamed's: text sent to Claude names one only in a
# sentence addressed to him (tests/mcp/test_client_text.py).
COMMANDS = ("/new", "/vaults", "/vault", "/pull", "/drop", "/end", "/open", "/here", "/add", "/answer", "/promote",
            "/wt", "/code", "/goal", "/review", "/context", "/cost", "/pending", "/plans", "/diff", "/approve", "/reject",
            "/run", "/runs", "/help",
            "/quit", "/exit")

HELP = """\
/new <name> --repo <path>  create <path>/vault/ from the template, commit it, register the project
/vaults                list registered projects (* active, + pulled)
/vault <name>          switch projects: starts a fresh conversation
/pull <name>           read another project too (read-only); /drop <name> stops
/open <note>           show a note in Obsidian (vault:path/to/note.md, or a wikilink target)
/here                  attach the note open in Obsidian to your next message
/add <file>            convert a local .pdf/.docx/.pptx/.xlsx (or .md/.txt) into sources/ and commit it
/answer <id> <n|text>  answer a design question: its option number, or your own answer in quotes
/promote <note> [dir]  accept an inbox draft into the folder its type maps to (e.g. components/)
/wt new <slug>         a git worktree for the agent, on branch agent/<slug>, from your checkout's HEAD
/wt list               worktrees: branch, commits ahead, uncommitted changes
/wt diff <slug>        what agent/<slug> changes, against its merge base with HEAD
/wt merge <slug>       merge agent/<slug> into your checkout (--no-ff); refused if your checkout is dirty
/wt drop <slug> [--force]  remove the worktree and its branch; unmerged work needs --force
/code <slug>           coder mode: the agent edits and runs checks in that worktree (fresh conversation)
/code off              leave coder mode, offering to commit the worktree's changes
/goal <note>           run the coding loop on a goal note you wrote (goals/<note>.md) in a fresh worktree
/goal resume [text]    continue a paused or stopped run; text is guidance for the next iteration
/goal list             goal runs and their state
/review lessons        walk pending lessons in the shared inbox: approve, reject, or skip
/context               Claude's context set for this project: each entry, its size, ≈ tokens, and the total
/context add <entry>…  add notes (a stem or vault path) or code paths (a file, or a folder: its tracked files);
                       --with-code also adds a note's code: paths. Tab completes.
/context rm <entry>…   remove entries; /context clear empties the set
/context save <name>   save the set under a name; /context use <name> makes a saved set the active one
/context list          saved sets
/context log           what Claude read in its latest read window: outside the set first, with its reasons
/context adopt         offer each path Claude read outside the set for adding to it, one at a time (y/n)
/end                   propose a CONTEXT.md log entry for this session, review proposals, exit
/cost                  calls, tokens, and dollars for this session and today, plus the DeepSeek balance
/pending               proposals waiting for you
/plans                 Claude's plans: pending (with their versions), approved, and rejected
/diff <id>             what a proposal would change (a plan: its decisions first, then its tasks)
/approve <id>          apply a proposal and commit it (a plan: shows its decisions and asks first)
/run <plan>            run an approved plan's tasks in order on agent/plan-<slug>-v<N>; again to resume a stop
/runs [plan]           how a plan run went: each task's status, iterations, cost, checks, and stop
/reject <id> <reason>  reject a proposal
/help                  this list
/quit                  exit without /end (Ctrl-D works too)
Ctrl-C stops a streaming answer; the call is recorded as an estimate."""

REASONING_TAIL = 6  # lines of reasoning shown while it streams
RUN_TAIL_LINES = 12  # lines of a run's output shown in the terminal

COMMIT_SYSTEM = ("You write git commit messages. Reply with exactly one line: imperative mood, at most 72 "
                 "characters, no quotes, no trailing period.")


class LiveView(Events):
    """Streams one call at a time into a rich Live, then prints its settled form."""

    def __init__(self, console: Console) -> None:
        self.console = console
        self.live: Live | None = None
        self.reasoning = ""
        self.content = ""
        self.line = ""

    # One Live per model call.
    def call_start(self) -> None:
        self.end()
        self.reasoning, self.content, self.line = "", "", ""
        self.live = Live(self._render(), console=self.console, transient=True, refresh_per_second=12)
        self.live.start()

    def end(self) -> None:
        if self.live is not None:
            self.live.stop()
            self.live = None

    def _rows(self, text: str) -> list[str]:
        """``text`` as the terminal rows rich would wrap it into."""
        return [line.plain for line in Text(text.rstrip("\n")).wrap(self.console, max(20, self.console.width))]

    def _tail(self, text: str, rows: int) -> str:
        """The last ``rows`` terminal rows of ``text``."""
        return "\n".join(self._rows(text)[-rows:]) if rows > 0 else ""

    def _render(self) -> Group:
        """The streaming view, never taller than the terminal.

        A transient Live can only erase what's still on screen: anything that
        scrolled off the top stays behind once the call settles. So while a
        call streams, it shows the tail that fits (the settled answer is
        printed in full by call_done).
        """
        budget = max(3, self.console.height - 2)  # room for the meter line and the prompt
        meter_rows = max(1, len(self._rows(self.line)))
        rows = max(1, budget - meter_rows)
        parts: list[Any] = []
        if self.reasoning:
            r_rows = min(REASONING_TAIL, rows - 1 if self.content else rows)
            if r_rows > 0:
                parts.append(Text(self._tail(self.reasoning, r_rows), style="dim italic"))
                rows -= r_rows
        if self.content and rows > 0:
            parts.append(Text(self._tail(self.content, rows)))
        parts.append(Text(self.line, style="cyan"))
        return Group(*parts)

    def delta(self, kind: str, text: str) -> None:
        if kind == "reasoning":
            self.reasoning += text
        elif kind == "content":
            self.content += text

    def reading(self, reading: Reading) -> None:
        self.line = render(reading)
        if self.live is not None:
            self.live.update(self._render())

    def call_done(self, reply: Reply, reading: Reading) -> None:
        self.end()
        if reply.reasoning:
            self.console.print(Text(f"▸ reasoning, {reading.reasoning_tokens:,} tokens (collapsed)", style="dim"))
        if reply.content.strip():
            self.console.print(Markdown(reply.content))
        self.console.print(Text(render(reading), style="cyan"))

    def tool(self, outcome: ToolOutcome) -> None:
        label = tool_label(outcome.name, outcome.args)
        if outcome.ok and outcome.name == "run" and outcome.result:
            r = outcome.result
            state = "timed out" if r.get("timed_out") else f"exit {r.get('exit_code')}"
            style = "green" if r.get("exit_code") == 0 and not r.get("timed_out") else "yellow"
            self.console.print(Text(f"{label}  · sandboxed · {state} in {r.get('duration_s', 0):.2f} s", style=style))
            lines = (r.get("stdout_tail") or "").rstrip("\n").splitlines()[-RUN_TAIL_LINES:]
            for line in lines:
                self.console.print(Text(f"  │ {line}", style="dim"))
        elif outcome.ok:
            self.console.print(Text(label, style="green"))
        else:
            first = outcome.text.splitlines()[0] if outcome.text else "refused"
            self.console.print(Text(f"{label}  ✗ {first}", style="yellow"))

    def schema_errors(self, ref: str, errors: list[str]) -> None:
        self.console.print(Text(f"  ⚠ {ref} breaks the schema:", style="bold yellow"))
        for e in errors:
            self.console.print(Text(f"    - {e}", style="yellow"))

    def stopped(self, message: str) -> None:
        self.end()
        self.console.print(Text(message, style="bold yellow"))

    def asked(self, result: dict[str, Any]) -> None:
        """ask_user ended the turn: show the question and its numbered options now."""
        self.end()
        self.console.print(Text(f"\n? {result.get('question', '')}", style="bold magenta"))
        self.console.print(Text(f"  {result['category']} · {result['vault']}:{result['rel_path']} · proposal "
                                f"{result['id']}", style="dim"))
        for n, option in enumerate(result.get("options", []), 1):
            self.console.print(f"  {n}. {option}")
        self.console.print(Text(f"  Answer with /answer {result['id']} <number>, or /answer {result['id']} "
                                "\"your own answer\". The agent waits.", style="magenta"))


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


class Repl:
    def __init__(self, session: Session, cfg: Config, ds: DeepSeek, console: Console,
                 session_id: str | None = None, registry_path=None, state_path=None,
                 bridge: obsidian.Bridge | None = None) -> None:
        self.session = session
        self.cfg = cfg
        self.ds = ds
        self.console = console
        self.session_id = session_id or _stdlib_secrets.token_hex(8)
        self.registry_path = registry_path
        self.state_path = state_path
        self.agent = Agent(session, ds, cfg, self.session_id)
        self.view = LiveView(console)
        self.bridge = bridge or obsidian.Bridge()
        # /here's note, waiting for your next message. Never the system prompt: that would break the stable
        # prefix DeepSeek caches. One at a time: a second /here replaces it.
        self.attached: obsidian.Here | None = None
        self.read_line: Callable[..., str] = lambda prompt="› ": input(prompt)
        self.coding: worktree.Record | None = None  # set in coder mode (/code <slug>)
        # What coder mode did this terminal session, for /end: each stint's summary, and its proposals.
        self.coded: list[str] = []
        self.carried_proposals: list[str] = []
        self.runner = None  # the goal loop's check runner; None is the real sandbox (tests inject a fake)

    def prompt(self) -> str:
        if self.coding is not None:
            return f"[coding {self.session.active} · {self.coding.branch}] › "
        return "› "

    # The loop -------------------------------------------------------------------------

    def run(self, read_line: Callable[..., str]) -> int:
        self.read_line = read_line
        self.console.print(Text(
            f"daedalus · {self.session.active} · {self.cfg.model} (reasoning {self.cfg.reasoning_effort}, "
            f"max {self.cfg.max_tokens:,} tokens) · caps ${self.cfg.session_cap_usd:.2f}/session "
            f"${self.cfg.daily_cap_usd:.2f}/day · /help", style="bold"))
        while True:
            try:
                line = read_line(self.prompt())
            except KeyboardInterrupt:
                continue
            except EOFError:
                return 0
            line = line.strip()
            if not line:
                continue
            if line.startswith("/"):
                if self.command(line) == "quit":
                    return 0
                continue
            self.ask(line)

    def ask(self, text: str, attach: bool = True) -> None:
        sent = self.attached if attach else None
        if sent is not None:
            text = f"{obsidian.attachment(sent)}\n\n{text}"
        try:
            self.agent.turn(text, self.view)
            if sent is not None and self.attached is sent:
                self.attached = None  # delivered; a failed turn keeps it for the retry
        except CapExceeded as e:
            self.view.end()
            self.console.print(Text(str(e), style="bold red"))
        except DeepSeekError as e:
            self.view.end()
            self.console.print(Text(str(e), style="bold red"))
        except Interrupted as e:
            self.view.end()
            self.console.print(Text(f"~ {e}", style="yellow"))
        except KeyboardInterrupt:
            self.view.end()
            self.console.print(Text("stopped.", style="yellow"))
        finally:
            self.view.end()

    # Commands -------------------------------------------------------------------------

    def command(self, line: str) -> str | None:
        name, _, rest = line.partition(" ")
        rest = rest.strip()
        try:
            if name in ("/quit", "/exit"):
                return "quit"
            if name == "/end":
                self.end()
                return "quit"
            if name == "/wt":
                self.wt(rest)
            elif name == "/code":
                self.code(rest)
            elif name == "/goal":
                self.goal(rest)
            elif name == "/review":
                self.review_lessons(rest)
            elif name == "/context":
                self.context(rest)
            elif name == "/new":
                self.new(rest)
            elif name == "/vaults":
                self.vaults()
            elif name == "/vault":
                self.switch(self._id(rest, "/vault <name>"))
            elif name in ("/pull", "/drop"):
                change = pull if name == "/pull" else drop
                self.session = change(self._id(rest, f"{name} <name>"), self.registry_path, self.state_path)
                if self.coding is not None:  # state.json never holds the worktree; keep coding in it
                    self.session = dataclasses.replace(self.session, worktree=Path(self.coding.path))
                self.agent.rebuild(self.session)
                if self.attached is not None and self.attached.vault not in {v for v, _ in self.session.scope}:
                    self.console.print(f"dropped the /here attachment {self.attached.ref}: its vault left the session.")
                    self.attached = None
                self.console.print(f"pulled: {', '.join(self.session.pulled) or 'none'} (read-only). The system "
                                   "prompt was rebuilt; the conversation continues.")
            elif name == "/open":
                opened = obsidian.open_note(self.session, self._id(rest, "/open <note>"), self.bridge)
                self.console.print(f"opened {opened.vault}:{opened.rel_path} in Obsidian")
            elif name == "/here":
                self.here()
            elif name == "/add":
                self.add(rest)
            elif name == "/answer":
                change_id, _, answer = rest.partition(" ")
                if not change_id or not answer.strip():
                    raise ValueError('usage: /answer <question-id> <option-number | "free text">')
                done = accept.answer_question(self.session, change_id, answer)
                if done.approved_question:
                    self.console.print(f"approved the question {done.question_ref} "
                                       f"(commit {done.approved_question[:7]})")
                self.console.print(f"answered {done.question_ref}: {done.chosen}")
                self.console.print(f"accepted {done.decision_ref} (source: human); one commit, {done.commit_sha[:7]}, "
                                   "holds the decision and the answered question.")
            elif name == "/promote":
                words = shlex.split(rest)
                if not 1 <= len(words) <= 2:
                    raise ValueError("usage: /promote <inbox-note> [folder]")
                done = accept.promote(self.session, words[0], words[1] if len(words) == 2 else None)
                self.console.print(f"promoted {done.source_ref} → {done.target_ref} (status: accepted, source kept) "
                                   f"in commit {done.commit_sha[:7]}")
            elif name == "/help":
                self.console.print(Text(HELP))  # [dir], [text], [plan] aren't rich markup
            elif name == "/cost":
                self.cost()
            elif name == "/pending":
                self.pending()
            elif name == "/plans":
                self.plans()
            elif name == "/diff":
                change_id = self._id(rest, "/diff <id>")
                rec = queue.get(change_id)
                if is_plan_proposal(rec):
                    self.show_plan(rec)
                else:
                    self.console.print(Text(diff(change_id)))
            elif name == "/approve":
                change_id = self._id(rest, "/approve <id>")
                if is_plan_proposal(queue.get(change_id)):
                    self.approve_plan(change_id)
                else:
                    p = apply(self.session, change_id)
                    self.console.print(f"applied {p.id}: {p.vault}:{p.rel_path} in commit {p.commit_sha[:7]}")
            elif name == "/run":
                self.run_plan(self._id(rest, "/run <plan>"))
            elif name == "/runs":
                self.console.print(Text(planrun.format_runs(planrun.read_runs(self.session, rest or None))))
            elif name == "/reject":
                change_id, _, reason = rest.partition(" ")
                p = reject(self._id(change_id, "/reject <id> <reason>"), reason.strip())
                self.console.print(f"rejected {p.id}: {p.status_reason}")
            else:
                self.console.print(Text(f"unknown command {name}; /help lists them", style="yellow"))
        except PolicyError as e:
            self.console.print(Text(f"error: {refusal(e)}", style="red"))
        except worktree.MergeConflict as e:
            self.console.print(Text(f"error: {e}", style="red"))
            for f in e.files:
                self.console.print(Text(f"  conflict: {f}", style="red"))
        except (queue.ProposalError, StateError, RegistryError, LifecycleError, KeyError, ValueError, RefError,
                obsidian.ObsidianError, worktree.WorktreeError, SandboxError, GoalError, plans.PlanError,
                context.ContextError) as e:
            self.console.print(Text(f"error: {e}", style="red"))
        return None

    # Context sets (commit 13) ------------------------------------------------------------

    CONTEXT_USAGE = ("usage: /context [add <entry>… [--with-code] | rm <entry>… | clear | save <name> | use <name> | "
                     "list | log | adopt]")

    def context(self, rest: str) -> None:
        words = shlex.split(rest)
        sub, args = (words[0], words[1:]) if words else ("", [])
        project = self.session.active
        if sub == "":
            self.show_context()
        elif sub == "add":
            with_code = "--with-code" in args
            names = [a for a in args if a != "--with-code"]
            if not names:
                raise ValueError("usage: /context add <note or code path>… [--with-code]")
            changed = context.add(self.session, names, with_code=with_code)
            for e in changed.added:
                self.say_path(f"  added {e.kind}  ", e.path, "green")
            for e in changed.already:
                self.say_path(f"  already in the set: {e.kind}  ", e.path, "dim")
            for sk in changed.skipped:
                self.say_path("  skipped  ", f"{sk['path']}: {sk['why']}", "yellow")
            self.show_context()
        elif sub == "rm":
            if not args:
                raise ValueError("usage: /context rm <entry>…")
            changed = context.remove(self.session, args)
            for e in changed.removed:
                self.say_path(f"  removed {e.kind}  ", e.path)
            for raw in changed.missing:
                self.console.print(Text(f"  not in the set: {raw}", style="yellow"))
            self.show_context()
        elif sub == "clear":
            context.clear(project)
            self.console.print(f"cleared {project}'s context set.")
        elif sub == "save":
            if len(args) != 1:
                raise ValueError("usage: /context save <name>")
            st, replaced = context.save(project, args[0])
            self.console.print(f"saved {project}'s context set as {st.name} ({len(st.entries)} entries"
                               + (", replacing the saved set of that name)" if replaced else ")"))
        elif sub == "use":
            if len(args) != 1:
                raise ValueError("usage: /context use <name>")
            context.use(project, args[0])
            self.show_context()
        elif sub == "list":
            found = context.saved(project)
            if not found:
                self.console.print(f"no saved context sets for {project}; /context save <name> saves the active one.")
            current = context.active(project)
            for name, entries, updated in found:
                mark = "*" if name == current.name else " "
                self.console.print(Text(f"{mark} {name}  {len(entries)} entries  saved {updated[:16].replace('T', ' ')}"))
        elif sub == "log":
            self.context_log()
        elif sub == "adopt":
            self.context_adopt()
        else:
            raise ValueError(self.CONTEXT_USAGE)

    def show_context(self) -> None:
        current = context.active(self.session.active)
        saved_as = f"saved as {current.name}" if current.name else "not saved"
        if current.name:
            same = [e for n, e, _ in context.saved(self.session.active) if n == current.name]
            if same and tuple(same[0]) != current.entries:
                saved_as += ", changed since"
        self.console.print(Text(f"context set · {self.session.active} · {saved_as} · {len(current.entries)} "
                                f"entr{'y' if len(current.entries) == 1 else 'ies'}", style="bold"))
        if not current.entries:
            self.console.print("  empty: /context add <note or code path> puts something in it.")
            return
        sizes, skipped = context.sizes(self.session, current.entries)
        total = 0
        for sz in sizes:
            total += sz.chars
            files = f" ({sz.files} files)" if sz.entry.is_dir else ""
            # Sizes first, the path last and whole: a path is never cut, at any width.
            self.say_path(f"  {sz.chars:>9,} chars  ≈ {context.tokens(sz.chars):>7,} tokens  {sz.entry.kind}  ",
                          sz.entry.path + files)
            for problem in sz.problems:
                self.say_path("      unavailable: ", problem, "yellow")
        for sk in skipped:
            self.say_path("      skipped: ", f"{sk['path']}: {sk['why']}", "yellow")
        self.console.print(Text(f"  {total:>9,} chars  ≈ {context.tokens(total):>7,} tokens  total "
                                "(≈ is characters ÷ 4)", style="bold"))
        cap = context.soft_cap(self.session)
        if total > cap:
            self.console.print(Text(f"⚠ {total:,} characters is above the soft cap of {cap:,} (context_soft_cap in "
                                    "daedalus.toml): every read_context call sends all of it.", style="bold yellow"))

    def context_log(self) -> None:
        project = self.session.active
        w = context.latest_window(project)
        if w is None:
            self.console.print(f"Claude hasn't read anything in {project} through daedalus-mcp yet.")
            return
        rows = context.reads(project, w.id)
        refused = context.reads(project, w.id, refused=True)
        opened = "the server starting" if w.opened_by == "server_start" else "read_context"
        self.console.print(Text(f"Claude's reads in {project} · window {w.id} (from {opened}, "
                                f"{w.opened_at[:19].replace('T', ' ')} UTC, daedalus-mcp pid {w.pid}) · "
                                f"{len(rows)} reads" + (f", {len(refused)} refused" if refused else ""),
                                style="bold"))
        if refused:  # ★ their own group, first: nothing was read, so no sizes
            self.console.print(Text(f"refused: {len(refused)} (nothing was read; they don't count toward the "
                                    "budget or the plan rules)", style="bold red"))
            for r in refused:
                self.say_path(f"  {r.tool}  {r.kind}  ", r.target, "red")
                self.console.print(Text(f"      refused: {r.refusal}", style="red"))
                if r.reason:
                    self.console.print(Text(f"      reason given: {r.reason}", style="dim"))
        if not rows:
            self.console.print("  none yet in this window.")
            return
        budget = context._budget(self.session)
        for inside in (False, True):
            group: dict[tuple[str, str], dict[str, Any]] = {}
            for r in rows:
                if r.in_set != inside:
                    continue
                g = group.setdefault((r.kind, r.target), {"chars": 0, "n": 0, "tools": [], "reasons": []})
                g["chars"] += r.chars
                g["n"] += 1
                if r.tool not in g["tools"]:
                    g["tools"].append(r.tool)
                if r.reason and r.reason not in g["reasons"]:
                    g["reasons"].append(r.reason)
            chars = sum(g["chars"] for g in group.values())
            title = (f"outside the set: {len(group)} paths, {chars:,} chars (exploration budget {budget:,})"
                     if not inside else f"in the set: {len(group)} paths, {chars:,} chars")
            self.console.print(Text(title, style="bold yellow" if not inside and group else "bold"))
            for (kind, target), g in sorted(group.items(), key=lambda kv: (-kv[1]["chars"], kv[0][1])):
                times = f" ×{g['n']}" if g["n"] > 1 else ""
                self.say_path(f"  {g['chars']:>9,} chars  {'/'.join(g['tools'])}{times}  {kind}  ", target,
                              "yellow" if not inside else "")
                for reason in g["reasons"]:
                    self.console.print(Text(f"      reason: {reason}", style="yellow" if not inside else "dim"))

    def context_adopt(self) -> None:
        project = self.session.active
        w = context.latest_window(project)
        current = context.active(project).entries
        offered = []
        if w is not None:
            for target, _chars in context.outside_totals(project, w.id):
                kind = "note" if ":" in target else "code"
                if not context.in_set(current, kind, target):
                    offered.append(target)
        if not offered:
            self.console.print(f"nothing to adopt: Claude's latest window in {project} has no reads outside the set.")
            return
        for target in offered:
            answer = self.read_line(f"add {target} to {project}'s context set? [y/n] ").strip().lower()
            if answer != "y":
                self.console.print(Text(f"  left out {target}", style="dim"))
                continue
            try:
                changed = context.add(self.session, [target])
            except context.ContextError as e:
                self.console.print(Text(f"  can't add {target}: {e}", style="red"))
                continue
            for e in changed.added:
                self.say_path(f"  added {e.kind}  ", e.path, "green")
        self.show_context()

    # Projects ---------------------------------------------------------------------------

    def new(self, rest: str) -> None:
        words = shlex.split(rest)
        if len(words) != 3 or words[1] != "--repo":
            raise ValueError("usage: /new <name> --repo <path>")
        made = new_project(words[0], words[2], self.registry_path, self.state_path)
        self.console.print(f"{len(made.files)} files committed in {made.repo} as \"init: daedalus vault from "
                           f"template\" ({made.commit_sha[:7]}).")
        self.console.print(made.instructions())

    def vaults(self) -> None:
        reg = load_registry(self.registry_path)
        for name in sorted(reg.projects):
            mark = "*" if name == self.session.active else ("+" if name in self.session.pulled else " ")
            note = " (active)" if mark == "*" else (" (pulled, read-only)" if mark == "+" else "")
            self.console.print(f"{mark} {name:20} {reg.projects[name]}{note}")

    def switch(self, name: str) -> None:
        if name == self.session.active:
            self.console.print(f"{name} is already the active project.")
            return
        if self.coding is not None:
            self.leave_coding()
        self.session = set_active(name, self.registry_path, self.state_path)
        # A fresh conversation: history about the old project mustn't carry into this one. Same session id,
        # so the session spend cap carries over: it belongs to this terminal, not to a project.
        self.agent = Agent(self.session, self.ds, self.cfg, self.session_id, meter=self.agent.meter)
        self.attached = None  # a fresh conversation starts with nothing attached
        self.console.print(Text(f"Switched to {name}. Fresh conversation: history cleared, system prompt rebuilt "
                                f"from {name}'s AGENTS.md and CONTEXT.md.", style="bold"))

    # Worktrees and coder mode ---------------------------------------------------------

    def wt(self, rest: str) -> None:
        words = shlex.split(rest)
        sub, args = (words[0], words[1:]) if words else ("", [])
        registry, project = self.session.registry, self.session.active
        if sub == "new" and len(args) == 1:
            made = worktree.create(self.session, args[0])
            r = made.record
            self.console.print(f"created {r.path}")
            self.console.print(f"  branch {r.branch}, from {project}'s HEAD ({r.base[:7]}). Next: /code {r.slug}")
            if made.warning:
                self.console.print(Text(f"  ⚠ {made.warning}", style="yellow"))
        elif sub == "list" and not args:
            rows = worktree.list_worktrees(registry, project)
            for w in rows:
                if w.state == "unrecorded":
                    self.console.print(Text(f"? {w.branch or '(detached)'}  {w.path}  (git knows this worktree; "
                                            "daedalus didn't create it)", style="yellow"))
                elif w.state == "missing":
                    self.console.print(Text(f"! {w.slug:16} {w.branch}  missing: {w.path}", style="yellow"))
                else:
                    mark = "*" if self.coding is not None and self.coding.slug == w.slug else " "
                    changes = "uncommitted changes" if w.dirty else "clean"
                    self.console.print(f"{mark} {w.slug:16} {w.branch:24} {w.ahead} ahead  {changes:19}  {w.path}")
            if not rows:
                self.console.print(f"no worktrees for {project}; /wt new <slug> makes one")
        elif sub == "diff" and len(args) == 1:
            text = worktree.diff(registry, project, args[0])
            self.console.print(Text(text) if text.strip() else f"agent/{args[0]} has no committed changes yet.")
            if worktree.changes(project, args[0]):
                self.console.print(Text("  (the worktree also has uncommitted changes, not shown)", style="dim"))
        elif sub == "merge" and len(args) == 1:
            run = planruns.for_worktree(project, args[0])
            if run is not None and not run.closed and run.status != "done":
                # ★ An unfinished plan run merges only on an explicit y, after showing what isn't finished.
                for line in planrun.merge_summary(run):
                    self.console.print(Text(line), soft_wrap=True)
                try:
                    answer = self.read_line("Merge an unfinished plan run? [y/N] ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    answer = ""
                if answer != "y":
                    self.console.print(f"not merged; agent/{args[0]} and the run are as they were.")
                    return
            sha = worktree.merge(registry, project, args[0])
            self.console.print(f"merged agent/{args[0]} into {self.session.active_repo} as {sha[:7]} (--no-ff)")
            if run is not None:
                planruns.close(run.id, sha)
                self.console.print(Text(f"  plan run {run.id} is closed: /run {run.slug}-v{run.version} now refuses; "
                                        "revise the plan for further work.", style="dim"))
            self.console.print(Text(f"  /wt drop {args[0]} removes the worktree and its branch.", style="dim"))
        elif sub == "drop" and len(args) in (1, 2) and (len(args) == 1 or args[1] == "--force"):
            if self.coding is not None and self.coding.slug == args[0]:
                raise ValueError(f"you're coding in {args[0]}; /code off first")
            r = worktree.drop(registry, project, args[0], force=len(args) == 2)
            self.console.print(f"dropped {r.path} and {r.branch}")
        else:
            raise ValueError("usage: /wt new <slug> | /wt list | /wt diff <slug> | /wt merge <slug> | "
                             "/wt drop <slug> [--force]")

    def code(self, rest: str) -> None:
        if rest == "off":
            if self.coding is None:
                raise ValueError("you're not in coder mode")
            self.leave_coding()
            self.console.print(Text("Left coder mode. Fresh conversation, chat tools.", style="bold"))
            return
        slug = self._id(rest, "/code <slug> | /code off")
        if self.coding is not None:
            raise ValueError(f"already coding in {self.coding.slug}; /code off first")
        rec = worktree.get(self.session.active, slug)
        if not Path(rec.path).is_dir():
            raise ValueError(f"{rec.path} is missing; /wt list shows the worktrees")
        self.session = dataclasses.replace(self.session, worktree=Path(rec.path))
        self.agent = Agent(self.session, self.ds, self.cfg, self.session_id, meter=self.agent.meter, profile="coder")
        self.attached = None
        self.coding = rec
        self.console.print(Text(f"Coding {self.session.active} on {rec.branch} in {rec.path}. Fresh conversation; "
                                "the agent can edit_code, write_code, delete_code, and run checks there, sandboxed. "
                                "/code off leaves.", style="bold"))

    def commit_message(self, changes: list[str]) -> str:
        """An agent-written one-line message for the worktree's changes; the edit log's paths if that fails."""
        edits = self.agent.edit_log.edits
        fallback = "agent: " + (", ".join(f"{e.op} {e.rel_path}" for e in edits[-4:]) or "update worktree")
        asks = [m["content"] for m in self.agent.history if m.get("role") == "user"][:3]
        runs = [f"{' '.join(r['argv'] or [])} → exit {r['exit_code']}" for r in self.agent.runs[-3:]]
        user = ("What the user asked:\n" + "\n".join(f"- {a[:300]}" for a in asks) +
                "\n\nChanged paths (git status --porcelain):\n" + "\n".join(changes[:40]) +
                "\n\nEdits:\n" + "\n".join(f"- {e.op} {e.rel_path}" for e in edits[-40:]) +
                ("\n\nLast runs:\n" + "\n".join(runs) if runs else ""))
        try:
            line = self.agent.one_shot(COMMIT_SYSTEM, user).splitlines()
        except (CapExceeded, DeepSeekError, Interrupted, KeyboardInterrupt):
            return fallback[:72]
        message = (line[0] if line else "").strip().strip("\"'`").rstrip(".")
        return message[:72] or fallback[:72]

    def leave_coding(self) -> str:
        """Offer to commit the worktree's changes, then go back to the chat profile with a fresh conversation.

        Returns a summary of the coding session, for /end's log entry.
        """
        rec, coder = self.coding, self.agent
        assert rec is not None
        changes = worktree.uncommitted(self.session)
        committed = None
        if changes:
            self.console.print(f"The {rec.slug} worktree has {len(changes)} uncommitted change(s):")
            for line in changes[:20]:
                self.console.print(Text(f"  {line}", style="dim"))
            try:
                yes = self.read_line(f"commit them to {rec.branch}? [Y/n] ").strip().lower() in ("", "y", "yes")
            except (EOFError, KeyboardInterrupt):
                yes = False
            if yes:
                default = self.commit_message(changes)
                try:
                    message = self.read_line(f"message [{default}]: ").strip() or default
                except (EOFError, KeyboardInterrupt):
                    message = default
                sha = worktree.commit(self.session, message)
                committed = (sha, message)
                self.console.print(Text(f"committed {sha[:7]} on {rec.branch}: {message}", style="green"))
            else:
                self.console.print(f"Left them uncommitted in the worktree; /code {rec.slug} picks them up again.")
        self.session = dataclasses.replace(self.session, worktree=None)
        self.agent = Agent(self.session, self.ds, self.cfg, self.session_id, meter=coder.meter)
        self.coding = None
        self.carried_proposals += coder.proposals
        runs = "; ".join(f"{' '.join(r['argv'] or [])} → exit {r['exit_code']}" for r in coder.runs) or "none"
        edits = ", ".join(f"{e.op} {e.rel_path}" for e in coder.edit_log.edits) or "none"
        outcome = (f"committed {committed[0][:7]} \"{committed[1]}\"" if committed else
                   "uncommitted changes left in the worktree" if changes else "nothing to commit")
        summary = (f"Coder mode on {rec.branch} ({rec.path}): edits: {edits}. Runs: {runs}. Then: {outcome}. "
                   "Merging is the user's action (/wt merge).")
        self.coded.append(summary)
        return summary

    # Goals ------------------------------------------------------------------------------

    def goal(self, rest: str) -> None:
        if self.coding is not None:
            raise ValueError("leave coder mode (/code off) before running a goal")
        sub, _, more = rest.partition(" ")
        if not sub:
            raise ValueError("usage: /goal <note> | /goal resume [guidance] | /goal list")
        if sub == "list":
            runs = goal_loop.all_runs(self.session.active)
            for s in runs:
                state = s["status"] + (f" ({s['pause']})" if s.get("pause") else "") + (
                    f": {s['stop_reason']}" if s.get("stop_reason") else "")
                self.console.print(f"{s['run_id']:32} {s['goal_ref']:28} {len(s['iterations'])} iteration(s)  {state}")
            if not runs:
                self.console.print(f"no goal runs in {self.session.active}")
            return
        run = goal_loop.Loop(self.session, self.ds, self.cfg, self.session_id, LoopView(self), meter=self.agent.meter,
                             runner=self.runner)
        try:
            state = run.resume(guidance=more.strip() or None) if sub == "resume" else run.start(rest.strip())
        finally:
            self.carried_proposals += run.proposals
        if state["status"] == "stopped":
            self.coded.append(f"Goal run {state['run_id']} ({state['goal_ref']}, {state['branch']}): "
                              f"{state['stop_reason']} after {len(state['iterations'])} iteration(s).")

    def reconcile_plan_runs(self) -> None:
        """At startup: close every plan run whose branch is already merged into your checkout."""
        try:
            closed = planrun.reconcile_merged(self.session)
        except Exception as e:  # never block startup on it; /run and /runs reconcile again
            log.warning("plan run reconciliation failed: %s", e)
            return
        for run, sha in closed:
            self.console.print(Text(f"closed plan run {run.id} ({run.slug} v{run.version}): its branch {run.branch} "
                                    f"was merged at {sha[:7]}", style="dim"))

    def run_plan(self, plan_ref: str) -> None:
        if self.coding is not None:
            raise ValueError("leave coder mode (/code off) before running a plan")
        runner = planrun.PlanRunner(self.session, self.ds, self.cfg, self.session_id, LoopView(self),
                                    meter=self.agent.meter, runner=self.runner)
        try:
            done = runner.run(plan_ref)
        finally:
            self.carried_proposals += runner.proposals
        self.coded.append(f"Plan run {done.id} ({done.slug} v{done.version}, {done.branch}): {done.status}"
                          + (f" ({done.stop_reason})" if done.stop_reason else "") + ".")

    def review_lessons(self, rest: str) -> None:
        if rest.strip() != "lessons":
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
            self.console.print("No pending lessons.")
            return
        self.review(ids, after_approve=lambda p: self.console.print(Text(
            f"  It's in shared:{p.rel_path} as a draft. To accept it as a lesson: /promote shared:{p.rel_path}",
            style="dim")))

    # Sources ----------------------------------------------------------------------------

    def add(self, rest: str) -> None:
        """/add <file>: no model call. Quote or backslash-escape spaces; a dragged-in path works as is."""
        if not rest:
            raise ValueError("usage: /add <file>")
        try:
            words = shlex.split(rest)
        except ValueError:
            words = [rest]
        path = words[0] if len(words) == 1 else rest  # an unquoted path with spaces
        done = ingest(self.session, path)
        self.console.print(Text(f"→ added {done.ref} ({done.chars:,} chars, from {done.original_name})",
                                style="green"))
        self.console.print(Text("Agents can read this, and anything they read is sent to DeepSeek.", style="yellow"))

    # Obsidian ---------------------------------------------------------------------------

    def here(self) -> None:
        """Attach the note open in Obsidian to the next message, replacing any earlier /here."""
        try:
            registry = load_registry(self.registry_path)  # fresh, so a vault registered since start is known
        except RegistryError:
            registry = None
        found = obsidian.active_note(self.session, self.bridge, registry)
        if isinstance(found, obsidian.Problem):
            dropped = self.attached
            self.attached = None  # a failed /here attaches nothing, not a stale note
            self.console.print(Text(found.message, style="yellow"))
            if dropped is not None:
                self.console.print(Text(f"(the earlier /here note, {dropped.ref}, was dropped too)", style="yellow"))
            return
        replaced = self.attached
        self.attached = found
        cut = (f", attaching the first {obsidian.MAX_ATTACH_CHARS:,}"
               if len(found.text) > obsidian.MAX_ATTACH_CHARS else "")
        self.console.print(Text(f"→ here {found.ref} ({len(found.text):,} chars{cut})", style="green"))
        if found.schema_errors:
            self.view.schema_errors(found.ref, found.schema_errors)
        if replaced is not None:
            self.console.print(Text(f"  (replaces {replaced.ref})", style="dim"))
        self.console.print(Text("  It goes with your next message.", style="dim"))

    # /end -------------------------------------------------------------------------------

    def end(self) -> None:
        """Propose this session's CONTEXT.md log entry (and any lessons), walk the proposals, then exit.

        In coder mode it first leaves coder mode (offering the commit). The log entry is then written by a
        chat-profile agent, which has propose_edit, from a summary of the coding session.
        """
        if self.coding is not None:
            self.leave_coding()
        carried = self.carried_proposals
        if not self.coded and self.agent.tool_calls == 0 and not self.agent.proposals and not carried:
            self.console.print("Nothing happened in this session that needs a log entry. Bye.")
            return
        context = authorize(self.session.active_vault / "CONTEXT.md", Op.READ, self.session).path
        current = context.read_text(encoding="utf-8")
        self.console.print(Text(f"Writing the session summary for {self.session.active}'s CONTEXT.md …", style="bold"))
        prompt = END_PROMPT.format(date=dt.date.today().isoformat(), project=self.session.active,
                                   context=current if current.endswith("\n") else current + "\n")
        if self.coded:
            prompt = ("This session included coder mode, which has no propose_edit, so you write its log entry: "
                      + " ".join(self.coded) + f"\n\n{prompt}")
        self.ask(prompt, attach=False)
        self.review(carried + self.agent.proposals)
        self.plans_waiting()

    def plans_waiting(self) -> None:
        """/end never approves plans: approving one makes its new decisions binding, so it's /approve's job."""
        waiting = plans.list_plans(self.session)["pending"]
        if waiting:
            self.console.print(Text(f"plans waiting — use /approve <id>:", style="bold yellow"))
            for e in waiting:
                self.console.print(Text(f"  {e['id']}  {e['slug']} v{e['version']}"))

    def review(self, ids: list[str], after_approve: Callable[[Any], None] | None = None) -> None:
        """Walk proposals one at a time: approve, reject with a reason, or skip (leave pending)."""
        waiting = [i for i in dict.fromkeys(ids) if queue.get(i).status == "pending"
                   and not is_plan_proposal(queue.get(i))]  # plans are approved only with /approve
        if not waiting:
            self.console.print("No proposals to review.")
            return
        for n, change_id in enumerate(waiting, 1):
            p = queue.get(change_id)
            self.console.print(Text(f"\n[{n}/{len(waiting)}] {p.id}  {p.kind}  {p.vault}:{p.rel_path}  ({p.source}) "
                                    f"{p.summary}", style="bold"))
            self.console.print(Text(diff(p.id)))
            while True:
                try:
                    choice = self.read_line("[a]pprove, [r]eject, or [s]kip? ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    self.console.print("Left the rest pending.")
                    return
                try:
                    if choice in ("a", "approve"):
                        done = apply(self.session, p.id)
                        self.console.print(f"applied {done.id} in commit {done.commit_sha[:7]}")
                        if after_approve is not None:
                            after_approve(done)
                    elif choice in ("r", "reject"):
                        reason = ""
                        while not reason:
                            reason = self.read_line("reason: ").strip()
                        self.console.print(f"rejected {reject(p.id, reason).id}: {reason}")
                    elif choice in ("s", "skip", ""):
                        self.console.print(f"skipped {p.id}; it stays pending (/pending lists it).")
                    else:
                        continue
                except (PolicyError, queue.ProposalError) as e:
                    self.console.print(Text(f"error: {e}", style="red"))
                break

    @staticmethod
    def _id(value: str, usage: str) -> str:
        if not value:
            raise ValueError(f"usage: {usage}")
        return value

    def pending(self) -> None:
        in_scope = {name for name, _ in self.session.scope}
        rows = [p for p in pending() if p.vault in in_scope]
        for p in rows:
            self.console.print(f"{p.id}  {p.kind:6}  {p.vault}:{p.rel_path}  ({p.source}) {p.summary}")
        if not rows:
            self.console.print("no pending proposals")

    def plans(self) -> None:
        listed = plans.list_plans(self.session)

        say = lambda text: self.console.print(Text(text))  # noqa: E731  (wikilinks aren't rich markup)

        def marks(entry: dict[str, Any]) -> str:
            return ", ".join(f"{d['category']} {d['marked']}" for d in entry["decisions"]) or "no decisions"

        self.console.print(Text(f"Pending plans in {listed['project']}:", style="bold"))
        for e in listed["pending"]:
            n = e["tasks"]
            say(f"{e['id']}  {e['slug']} v{e['version']}  {n} task{'s' if n != 1 else ''}  "
                               f"decisions: {marks(e)}")
            for v in e["chain"][:-1]:
                why = f": {v['reason']}" if v["reason"] and v["status"] == "rejected" else ""
                say(f"    v{v['version']} {v['status']}{why}  ({v['id'] or v['rel_path']})")
        if not listed["pending"]:
            say("  none")
        if listed["rejected"]:
            self.console.print(Text("Rejected, not yet revised:", style="bold"))
            for e in listed["rejected"]:
                say(f"{e['id']}  {e['slug']} v{e['version']}  rejected: {e['rejection_reason']}")
        self.console.print(Text("Approved plans:", style="bold"))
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

    def show_plan(self, rec) -> None:
        """A plan, readably: the spec, the decisions first (new ones highlighted), the tasks, then the body."""
        pv = plans.view(rec.content, rec.rel_path)
        say = lambda text: self.console.print(Text(text))  # noqa: E731  (wikilinks aren't rich markup)
        self.console.print(Text(f"{rec.id}  plan {pv.slug} v{pv.version}  ({rec.source}, {rec.status})  "
                                f"{rec.vault}:{rec.rel_path}", style="bold"))
        say(f"spec: {pv.spec}")
        if pv.supersedes:
            say(f"supersedes: {pv.supersedes}")
        self.decisions_table(pv)
        self.console.print(Text(f"Tasks ({len(pv.tasks)})", style="bold"))
        for t in pv.tasks:
            self.console.print(Text(f"{t.id}  {t.summary}", style="bold"))
            say(f"    files:      {', '.join(t.files)}")
            say(f"    red test:   {', '.join(t.red_test)}")
            if t.red_test_note:
                say(f"    red note:   {t.red_test_note}")
            say(f"    done when:  {t.done_when}")
            budget = f"${t.budget_usd:.2f}" if isinstance(t.budget_usd, (int, float)) else str(t.budget_usd)
            say(f"    caps:       {t.max_iterations} iterations, {budget}")
            if t.protected:
                say(f"    protected:  {', '.join(t.protected)}")
        self.context_used(pv)
        if pv.body:
            self.console.print(Markdown(pv.body))

    def context_used(self, pv: plans.PlanView) -> None:
        """What Claude read to write the plan (the server's record): outside reads first, highlighted, with reasons."""
        if not pv.context_used:
            self.console.print(Text("Context used: none recorded (submitted before commit 13, or nothing was read)"))
        outside = [u for u in pv.context_used if not u.get("in_set")]
        inside = [u for u in pv.context_used if u.get("in_set")]
        if pv.context_used:
            self.console.print(Text(f"Context used ({len(pv.context_used)}: {len(inside)} in the set, "
                                    f"{len(outside)} outside it)", style="bold"))
        for u in outside:
            self.say_path("  outside  ", str(u.get("note") or u.get("path")), "bold yellow")
            self.console.print(Text(f"           reason: {u.get('reason') or '(none recorded)'}", style="yellow"))
        for u in inside:
            self.say_path("  in set   ", str(u.get("note") or u.get("path")))
        if pv.refused_reads:  # kept apart from context_used: these were asked for and refused, never read
            self.console.print(Text(f"Refused reads in this window ({len(pv.refused_reads)})", style="bold red"))
            for u in pv.refused_reads:
                self.say_path(f"  {u.get('tool', '?')}  ", str(u.get("note") or u.get("path")), "red")
                self.console.print(Text(f"           refused: {u.get('refusal')}", style="red"))

    def decisions_table(self, pv: plans.PlanView, stems: dict[int, str] | None = None) -> int:
        """The plan's decisions, NEW ones highlighted (with the note approval writes, if known). Returns the count
        of new ones."""
        new = sum(d.is_new for d in pv.decisions)
        if not pv.decisions:
            self.console.print(Text("Decisions: none"))
            return 0
        table = Table(title=f"Decisions ({len(pv.decisions)}; {new} new)", title_justify="left")
        for col in ("category", "choice", "basis"):
            table.add_column(col)
        for i, d in enumerate(pv.decisions, 1):
            if d.is_new:
                table.add_row(Text(d.category), Text(d.choice), Text("NEW: binding once approved"), style="bold yellow")
            else:
                table.add_row(Text(d.category), Text(d.choice), Text(f"cited {d.basis}"))
        self.console.print(table)
        # File names never go in a table cell, where they'd be cut: each prints whole, on its own line.
        for i, d in enumerate(pv.decisions, 1):
            if d.is_new and stems and i in stems:
                self.say_path(f"  decision {i} → ", f"decisions/{stems[i]}.md", "yellow")
            if d.consequences:
                self.console.print(Text(f"  decision {i} consequences: {d.consequences}"))
        if new:
            self.console.print(Text(f"Approving this plan makes {new} new decision{'s' if new != 1 else ''} "
                                    "binding.", style="bold yellow"))
        return new

    def say_path(self, prefix: str, path: str, style: str = "") -> None:
        """A line naming a file: never wrapped or cut, so the name can be copied whole at any width."""
        self.console.print(Text(prefix + path, style=style), soft_wrap=True)

    def approve_plan(self, change_id: str) -> None:
        """/approve on a plan: re-check it, show the decisions again, and write nothing without an explicit y."""
        try:
            prep = plans.prepare_approval(self.session, change_id, session_cap_usd=self.cfg.session_cap_usd)
        except plans.PlanInvalid as e:
            self.console.print(Text(f"error: {e.target}", style="red"))
            for err in e.errors:
                self.console.print(Text(f"  {err}", style="red"))
            return
        n = self.decisions_table(prep.view, {d.index: d.stem for d in prep.decisions})
        question = (f"Accept {n} new decision{'s' if n != 1 else ''} as precedent? [y/N] " if n else
                    f"Approve plan {prep.slug}-v{prep.version}? [y/N] ")
        try:
            answer = self.read_line(question).strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer != "y":
            self.console.print(f"not approved; {change_id} stays pending. Nothing was written.")
            return
        done = plans.approve_plan(self.session, change_id, session_cap_usd=self.cfg.session_cap_usd)
        self.console.print(Text(f"approved plan {done.slug} v{done.version} in commit {done.commit_sha[:7]}:"))
        for ref in (done.plan_ref, *done.decision_refs):
            self.say_path("  ", ref)
        if done.decision_refs:
            self.console.print(Text(f"{len(done.decision_refs)} new decision(s) are now precedent. /run "
                                    f"{done.slug} runs its tasks.", style="green"))

    def cost(self) -> None:
        now = ledger.utc_now()
        for label, t in (("this session", ledger.totals(session_id=self.session_id)),
                         ("today (UTC)", ledger.totals(since_utc=ledger.start_of_day(now)))):
            est = f", {t.estimated_calls} estimated" if t.estimated_calls else ""
            self.console.print(
                f"{label:13} {t.calls} call(s){est}   ↑ {t.prompt_cache_hit + t.prompt_cache_miss:,} "
                f"({t.prompt_cache_hit:,} cached)   ↓ {t.completion:,} (reasoning {t.reasoning:,})   ${t.cost_usd:.4f}"
            )
        self.console.print(f"caps          ${self.cfg.session_cap_usd:.2f} per session, "
                           f"${self.cfg.daily_cap_usd:.2f} per UTC day")
        try:
            b = self.ds.balance()
            infos = ", ".join(f"{i.get('total_balance')} {i.get('currency')}" for i in b.get("balance_infos", []))
            ok = "" if b.get("is_available", True) else " (not enough for API calls)"
            self.console.print(f"balance       {infos or 'unknown'}{ok}")
        except DeepSeekError as e:
            self.console.print(Text(f"balance       unavailable: {e}", style="yellow"))


class LoopView:
    """The goal loop's face in the REPL: its messages, the agent's stream, and check-ins."""

    def __init__(self, repl: "Repl") -> None:
        self.repl = repl
        self.events = repl.view

    def say(self, text: str, style: str | None = None) -> None:
        self.repl.view.end()
        self.repl.console.print(Text(text, style=style or ""))

    def satisfied(self, info: goal_loop.Satisfied) -> str:
        out = self.repl.console
        self.repl.view.end()
        out.print(Text(f"\n── check-in ── {info.task} says the goal already holds at {info.sha12}: {info.evidence} "
                       "The red test passes there.", style="bold magenta"))
        out.print(Text(info.diff_stat, style="dim"))
        while True:
            choice = self.repl.read_line("[a]ccept as satisfied / [s]top? ").strip().lower()
            if choice in ("a", "accept"):
                return "accept"
            if choice in ("s", "stop"):
                return "stop"

    def checkin(self, info: goal_loop.CheckIn) -> tuple[str, str | None]:
        out = self.repl.console
        self.repl.view.end()
        why = ((f"config edited and restored: {', '.join(info.config_changed)}" if not info.config_diff.strip() else
                f"config changed: {', '.join(info.config_changed)}") if info.config_changed else "scheduled")
        total = f"; ${info.total_spent:.4f} in total across {info.batches} batches" if info.batches > 1 else ""
        out.print(Text(f"\n── check-in ({why}) ── iteration {info.iteration} of {info.max_iterations} · spent "
                       f"${info.spent:.4f} of ${info.budget:.2f}{' this batch' if total else ''}{total}",
                       style="bold magenta"))
        out.print(f"last: {info.last_summary}")
        out.print(Text(info.diff_stat, style="dim"))
        if info.config_diff:
            out.print(Text(info.config_diff.rstrip(), style="yellow"))
        if info.lockfile_note:
            out.print(Text(info.lockfile_note, style="yellow"))
        if info.tests_modified:
            out.print(Text(f"existing tests modified: {', '.join(info.tests_modified)}", style="bold yellow"))
            out.print(Text(info.tests_diff.rstrip(), style="yellow"))
        while True:
            choice = self.repl.read_line("[c]ontinue, [r]edirect, or [s]top? ").strip().lower()
            if choice in ("c", "continue", ""):
                return "continue", None
            if choice in ("s", "stop"):
                return "stop", None
            if choice in ("r", "redirect"):
                text = ""
                while not text:
                    text = self.repl.read_line("guidance for the next iteration: ").strip()
                return "redirect", text


# Entry point ------------------------------------------------------------------------------

def setup_logging() -> Callable[[], None]:
    """The daedalus loggers only, to repl.log; the SDK's loggers stay off (they can echo request options).

    Returns the undo, so main() leaves logging as it found it.
    """
    path = queue.STATE_ROOT / "repl.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger("daedalus")
    before = (logger.level, logger.propagate)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    def undo() -> None:
        logger.removeHandler(handler)
        handler.close()
        logger.setLevel(before[0])
        logger.propagate = before[1]

    return undo


CONTEXT_SUBCOMMANDS = ("add", "rm", "clear", "save", "use", "list", "log", "adopt")


def context_completions(repl: "Repl", text: str) -> tuple[list[str], str]:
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
        pool = context.completions(repl.session) + (["--with-code"] if word.startswith("-") else [])
    elif sub == "rm":
        pool = [e.path for e in context.active(repl.session.active).entries]
    elif sub == "use":
        pool = [n for n, _, _ in context.saved(repl.session.active)]
    else:
        return [], word
    return [c for c in pool if c.startswith(word)], word


def _completer(repl: "Repl"):
    from prompt_toolkit.completion import Completer, Completion

    class ContextCompleter(Completer):
        def get_completions(self, document, complete_event):
            try:
                found, word = context_completions(repl, document.text_before_cursor)
            except Exception:  # noqa: BLE001 - completion must never break the prompt
                return
            for c in found[:200]:
                yield Completion(c, start_position=-len(word))

    return ContextCompleter()


def _prompt_reader(repl: "Repl | None" = None) -> Callable[[], str]:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import FileHistory

    if not sys.stdin.isatty():  # piped input: no line editor
        return lambda prompt="› ": input(prompt)
    history = queue.STATE_ROOT / "repl_history"
    history.parent.mkdir(parents=True, exist_ok=True)
    ps: PromptSession = PromptSession(history=FileHistory(str(history)),
                                      completer=_completer(repl) if repl is not None else None)
    return lambda prompt="› ": ps.prompt(prompt)


def main(argv: list[str] | None = None, *, transport=None, read_line: Callable[..., str] | None = None,
         console: Console | None = None) -> int:
    parser = argparse.ArgumentParser(prog="daedalus", description="The Daedalus terminal.")
    parser.add_argument("project", nargs="?", help="make this the active project first")
    parser.add_argument("--registry", help=argparse.SUPPRESS)
    parser.add_argument("--state", help=argparse.SUPPRESS)
    parser.add_argument("--config", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    out = console or Console()

    def fail(message: str) -> int:
        out.print(Text(message, style="bold red"))
        return 1

    try:
        if args.project:
            set_active(args.project, args.registry, args.state)
        session = load_session(args.registry, args.state)
        cfg = load_config(args.config)
    except (StateError, RegistryError, ConfigError) as e:
        return fail(f"error: {e}")

    key = secrets.get_key("deepseek")
    if key is None:
        return fail(secrets.missing_key_message("deepseek"))  # before any client exists: nothing is sent

    undo_logging = setup_logging()
    ds = DeepSeek(key, transport=transport)
    try:
        repl = Repl(session, cfg, ds, out, registry_path=args.registry, state_path=args.state)
        repl.reconcile_plan_runs()
        log.info("session %s started: project %s, model %s", repl.session_id, session.active, cfg.model)
        code = repl.run(read_line or _prompt_reader(repl))
        log.info("session %s ended", repl.session_id)
        return code
    finally:
        ds.close()
        undo_logging()


if __name__ == "__main__":
    sys.exit(main())
