"""The front-end interface (commit 14a): what a command or the chat may do to the person in front of it.

Three methods, and nothing else reaches a screen or a keyboard:

* ``emit(event)`` shows something: one of the event types below.
* ``confirm(prompt, choices, panel)`` asks and returns the answer as typed. ``panel`` (commit 14c) says which
  view a front end may show it in ("checkin", "satisfied", "guidance", "merge"; empty for the generic prompt). ``choices`` are the answers the prompt offers
  (the browser shows them as buttons); an empty tuple means free text (a reason, a commit message). The caller
  interprets the answer exactly as the REPL always has: ``"y"`` and nothing else is a yes, an empty answer takes the
  prompt's default, and anything unrecognised asks again. A front end with nobody to ask raises EOFError, which
  every caller treats as "no".
* ``stream(task)`` returns the ``Events`` the agent and the coding loop report a model call to: the live tokens, the
  meter readings, tool calls, and the settled reply.

The REPL (``daedalus.terminal.repl.Repl``) and the browser (``daedalus.web.server``) are the two implementations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, Union

from daedalus.terminal.agent import Events


@dataclass(frozen=True)
class Say:
    """A line of plain text, never markup. ``wrap=False`` (soft wrap) for a line naming a file: never cut."""

    text: str
    style: str = ""
    soft_wrap: bool = False


@dataclass(frozen=True)
class Plain:
    """Text the REPL prints as rich console text (its markup and highlighting); the browser shows its plain form."""

    text: str


@dataclass(frozen=True)
class Markdown:
    """Markdown (a plan's body, a model's answer): rich renders it in the terminal; the server renders it to safe
    HTML for the browser."""

    text: str


@dataclass(frozen=True)
class Table:
    """A small table: columns, then rows of cells, each row with its style."""

    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[tuple[str, ...], str], ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Progress:
    """Structured progress for a front end that shows it as a view (commit 14c: the browser's live run view and
    check-in panels). ``kind`` names it ("run", "task", "iteration_start", "iteration", "checkin", "satisfied",
    "merge"); ``data`` is plain JSON-able values. Everything in it is also said as text, so the REPL ignores it."""

    kind: str
    data: dict = field(default_factory=dict)


Event = Union[Say, Plain, Markdown, Table, Progress]


def plain_text(event: "Event") -> str:
    """An event as plain text: what a capture hands DeepSeek (an act's output, an action card's result)."""
    if isinstance(event, Progress):
        return ""
    if isinstance(event, Table):
        return "\n".join([event.title, "  ".join(event.columns), *("  ".join(cells) for cells, _ in event.rows)])
    return getattr(event, "text", "")


class Cancelled(Exception):
    """The person cancelled the reply that was streaming (the browser's stop button). Raised from inside the stream,
    so the call is metered and recorded as an estimate like any interrupted one."""

    def __init__(self) -> None:
        super().__init__("cancelled")


class Frontend(Protocol):
    def emit(self, event: Event) -> None: ...

    def confirm(self, prompt: str, choices: tuple[str, ...] = (), panel: str = "") -> str: ...

    def stream(self, task: str = "") -> Events: ...

    # Whether it can show several agents at once (commit 18c). One that can't runs a plan's tasks one after another.
    parallel: bool


# The standard prompts' choices, so both front ends offer the same answers.
YES_NO = ("y", "n")
APPROVE_REJECT_SKIP = ("a", "r", "s")
CONTINUE_REDIRECT_STOP = ("c", "r", "s")
ACCEPT_STOP = ("a", "s")
ACCEPT_REDIRECT_STOP = ("a", "r", "s")  # a red task's test that already passes (commit 18b)
FREE_TEXT: tuple[str, ...] = ()
