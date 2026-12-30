"""daedalus: the terminal REPL. Ask a question; a DeepSeek agent answers with the vault tools.

    daedalus [project]     # set the active project (as `python -m daedalus.state set-active`), then start
    daedalus ui [project]  # the browser UI instead (commit 14a; daedalus.web)

The REPL is one front end (commit 14a): the slash commands and the chat live in ``daedalus.app`` and reach the
terminal only through the front-end interface (emit, confirm, stream) that ``Repl`` implements here with rich.
The browser is the other. The REPL stays as a fallback and as the test harness.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any, Callable

from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.table import Table
from rich.text import Text

from daedalus import secrets
from daedalus.app import commands, describe, frontend, startup
from daedalus.app.commands import HELP  # noqa: F401  (re-exported for tests and docs)
from daedalus.app.state import App, LoopView  # noqa: F401
from daedalus.core import activity, firsttime, queue
from daedalus.core.registry import RegistryError
from daedalus.core.session import Session
from daedalus.core.state import StateError, load_session, set_active

from . import obsidian, trying
from .agent import Events, ToolOutcome, tool_label
from .config import Config, ConfigError, load_config
from .deepseek import DeepSeek, Reply
from .meter import Reading, render

MORE = """also:
  daedalus new <name> [folder]          start a new project
  daedalus ui [project]                 open Daedalus in the browser
  daedalus lint [project]               look for problems in the notes, changing nothing
  daedalus activity [project]           what the agents did, as sentences
  daedalus try <project> <what>         try something before it's in the project"""
log = logging.getLogger("daedalus.terminal")

# Every slash command the REPL handles: the command layer's registry, which the browser dispatches through too.
COMMANDS = commands.COMMANDS

REASONING_TAIL = 6  # lines of reasoning shown while it streams
RUN_TAIL_LINES = 12  # lines of a run's output shown in the terminal


class LiveView(Events):
    """Streams one call at a time into a rich Live, then prints its settled form."""

    def __init__(self, console: Console) -> None:
        self.console = console
        self.live: Live | None = None
        self.reasoning = ""
        self.content = ""
        self.line = ""
        self.gone = ""  # why what was streamed doesn't count

    # One Live per model call.
    def call_start(self) -> None:
        self.end()
        self.reasoning, self.content, self.line, self.gone = "", "", "", ""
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
        if self.gone:  # ★ what was streamed doesn't count, so it isn't printed
            self.console.print(Text(f"{self.gone}.", style="yellow"))
        elif reply.content.strip():
            self.console.print(Markdown(reply.content))
        self.console.print(Text(render(reading), style="cyan"))

    def taken_back(self, why: str) -> None:
        self.gone = why

    def records(self, text: str) -> None:
        self.console.print(Text(text, style="dim"))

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


class Repl(App):
    """The terminal front end: rich output, prompt_toolkit input, and the shared app state it acts on."""

    def __init__(self, session: Session, cfg: Config, ds: DeepSeek, console: Console,
                 session_id: str | None = None, registry_path=None, state_path=None,
                 bridge: obsidian.Bridge | None = None) -> None:
        self.console = console
        self.view = LiveView(console)
        self.read_line: Callable[..., str] = lambda prompt="› ": input(prompt)
        self.registry = commands.REGISTRY  # the one registry; the browser dispatches through it too
        super().__init__(session, cfg, ds, None, session_id=session_id, registry_path=registry_path,
                         state_path=state_path, bridge=bridge)

    # The front-end interface (daedalus.app.frontend) --------------------------------------------

    def emit(self, event: frontend.Event) -> None:
        if isinstance(event, frontend.Progress):
            return  # the browser's views; everything in it is also said as text
        self.view.end()  # nothing prints over a live stream
        if isinstance(event, frontend.Say):
            self.console.print(Text(event.text, style=event.style), soft_wrap=event.soft_wrap)
        elif isinstance(event, frontend.Plain):
            self.console.print(event.text)
        elif isinstance(event, frontend.Markdown):
            self.console.print(Markdown(event.text))
        elif isinstance(event, frontend.Table):
            table = Table(title=event.title, title_justify="left")
            for col in event.columns:
                table.add_column(col)
            for cells, style in event.rows:
                table.add_row(*(Text(c) for c in cells), style=style or None)
            self.console.print(table)
        else:
            raise TypeError(f"not a front-end event: {event!r}")

    def confirm(self, prompt: str, choices: tuple[str, ...] = (), panel: str = "") -> str:
        return self.read_line(prompt)

    parallel = False  # one stream and one prompt: a plan's tasks run one after another here

    def stream(self, task: str = "") -> Events:
        return self.view

    # The loop -------------------------------------------------------------------------

    def run(self, read_line: Callable[..., str]) -> int:
        self.read_line = read_line
        self.console.print(Text(
            f"daedalus · {self.session.active} · {self.cfg.model} (reasoning {self.cfg.reasoning_effort}, "
            f"max {self.cfg.max_tokens:,} tokens) · cap ${self.cfg.cap():.2f}/day · /help", style="bold"))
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

    def command(self, line: str) -> str | None:
        return commands.dispatch(self, line, self.registry)

    def commands(self) -> tuple[str, ...]:
        """Every command this front end accepts (the parity test compares it with the browser's)."""
        return commands.names(self.registry)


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


def _completer(repl: "Repl"):
    from prompt_toolkit.completion import Completer, Completion

    class CommandCompleter(Completer):
        def get_completions(self, document, complete_event):
            try:
                found, word = commands.completions(repl, document.text_before_cursor, repl.registry)
            except Exception:  # noqa: BLE001 - completion must never break the prompt
                return
            for c in found[:200]:
                yield Completion(c, start_position=-len(word))

    return CommandCompleter()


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
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["ui"]:  # `daedalus ui [project]`: the browser front end (commit 14a)
        from daedalus.web.server import main as ui_main

        return ui_main(argv[1:], transport=transport)
    if argv[:1] == ["new"]:  # `daedalus new <name> [folder]`: the first project too, on a computer that has nothing yet
        from daedalus.new_cli import main as new_main

        return new_main(argv[1:])
    if argv[:1] == ["lint"]:  # `daedalus lint [project] [--all] [--json]` (commit 15): read-only
        from daedalus.lint_cli import main as lint_main

        return lint_main(argv[1:])
    if argv[:1] == ["try"]:  # `daedalus try <project> <what>` (commit 25.0): a program in this terminal, before it's in the project
        from daedalus.terminal.trying import main as try_main

        return try_main(argv[1:])
    if argv[:1] == ["activity"]:  # `daedalus activity [project] [--follow]` (commit 17a): the feed, as sentences
        from daedalus.activity_cli import main as activity_main

        return activity_main(argv[1:])
    parser = argparse.ArgumentParser(prog="daedalus", description="The Daedalus terminal.", epilog=MORE, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", nargs="?", help="make this the active project first")
    parser.add_argument("--registry", help=argparse.SUPPRESS)
    parser.add_argument("--state", help=argparse.SUPPRESS)
    parser.add_argument("--config", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    out = console or Console()

    def fail(message: str) -> int:
        out.print(Text(message, style="bold red"))
        return 1

    if firsttime.no_project(args.registry):
        return fail(describe.FIRST_PROJECT)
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
    activity.startup()
    startup.reconcile()
    ds = DeepSeek(key, transport=transport)
    try:
        repl = Repl(session, cfg, ds, out, registry_path=args.registry, state_path=args.state)
        repl.reconcile_plan_runs()
        repl.add_finished()
        for note in cfg.notes:
            repl.say(note, "yellow")
        log.info("session %s started: project %s, model %s", repl.session_id, session.active, cfg.model)
        code = repl.run(read_line or _prompt_reader(repl))
        log.info("session %s ended", repl.session_id)
        return code
    finally:
        trying.stop_all()
        ds.close()
        undo_logging()


if __name__ == "__main__":
    sys.exit(main())
