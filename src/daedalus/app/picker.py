"""The bar on the graph (commit 16b): "What should Claude see?"

Mohamed asks in plain language; DeepSeek, in the ``picker`` profile, looks with read tools only and answers with one
action, ``propose_context(changes)``. Every tool here is the picker's own (``Picker.specs``), served through the
agent's actor hook, so the chat and coder profiles never see them.

Read tools, all as a Claude-facing session, so the secrets deny list (rule 8) applies to every one:
``where_is``, ``search_notes`` (the FTS index), ``code_links`` (a note's ``code:`` paths), ``list_files(glob)``,
``search_code(pattern)`` (literal or regex over tracked files, ``path:line`` snippets, at most 200 hits), and
``read_head(path)`` (a file's first 4,000 characters).

``propose_context`` checks every change as ``/context add`` checks an entry (``context.check_changes``). Errors go
back to DeepSeek and nothing is recorded; a clean set of changes is recorded as a pick and ends the turn. Applying it
is the command layer's: the server runs ``/context pick <id>`` through the registry, which applies it at once or,
past the soft cap, waits for Apply anyway; ``/context undo <id>`` puts the set back exactly.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from daedalus.core import activity, context, tools
from daedalus.core.policy import PolicyError, secret_match
from daedalus.core.session import Session
from daedalus.terminal import prompts
from daedalus.terminal.agent import ToolOutcome, cap_result

from . import looking, panels
from .looking import _S, _obj

if TYPE_CHECKING:
    from .state import App

PROPOSED = "proposed"

SPECS: dict[str, tuple[str, dict[str, Any]]] = {
    **looking.SPECS,
    "propose_context": (
        "Your answer: the changes to Claude's context set. changes is a list of {op: 'add' or 'remove', entry, "
        "reason}: entry is a note (a stem or vault:path) or a code path (a file, or a folder ending in /); reason is "
        "one line saying why Claude should (or needn't) see it, shown to Mohamed on hover. Every entry is checked as "
        "Mohamed's own add would be; errors come back to you to fix. Call it once, last.",
        _obj({"changes": {"type": "array", "items": _obj({"op": {"type": "string", "enum": ["add", "remove"]},
                                                          "entry": _S, "reason": _S}, ("op", "entry", "reason"))}},
             ("changes",))),
}


PREAMBLE = prompts.PICKER_PREAMBLE


class Picker:
    """One request's tools and its one action, for the picker profile (``terminal.agent.Actor``)."""

    def __init__(self, app: "App", request: str) -> None:
        self.app = app
        self.request = request
        self.pick: context.Pick | None = None
        # ★ Files he or DeepSeek asked for that Claude may not read (commit 21b): he's told, by the server.
        self.kept_out: dict[str, None] = dict.fromkeys(self._asked_for_secrets())

    @property
    def session(self) -> Session:
        return looking._claude(self.app.session)

    def _asked_for_secrets(self) -> list[str]:
        words = [w for raw in self.request.split() if secret_match(w := raw.strip("\"'`“”‘’,;:!?()[]").removesuffix("."))]
        if not words:
            return []
        repo = self.app.session.active_repo
        names = {p.rpartition("/")[2] for p in panels.checkout_files(self.app.session)}
        return [w for w in words if not w.startswith(("/", "~")) and ".." not in w.split("/")
                and (w in names or (repo / w).is_file())]

    def specs(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {"name": n, "description": d, "parameters": p}}
                for n, (d, p) in SPECS.items()]

    def names(self) -> tuple[str, ...]:
        return tuple(SPECS)

    def message(self) -> str:
        """The user message: what Mohamed asked, and the set as it is, with the soft cap."""
        s = self.app.session
        current = context.active(s.active).entries
        sizes, _ = context.sizes(s, current) if current else ([], [])
        why = context.reasons(s.active)
        total = sum(z.chars for z in sizes)
        lines = [f"- {z.entry.kind} {z.entry.path} (≈{context.tokens(z.chars):,} tokens)"
                 + (f": {why[z.entry]}" if z.entry in why else "") for z in sizes]
        return (f"Mohamed asks: {self.request}\n\n{s.active}'s context set now: {len(current)} entries, "
                f"≈{context.tokens(total):,} tokens; the soft cap is ≈{context.tokens(context.soft_cap(s)):,} tokens."
                + ("\n" + "\n".join(lines) if lines else ""))

    def run(self, name: str, raw_args: str) -> ToolOutcome:
        try:
            args = json.loads(raw_args or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
        except ValueError as e:
            return ToolOutcome(name, {}, False, f"Arguments for {name} aren't valid JSON ({e}); send a JSON object.")
        spec = SPECS.get(name)
        if spec is None:
            return ToolOutcome(name, args, False, f"Unknown tool {name!r}. Tools: {', '.join(SPECS)}.")
        props, required = spec[1]["properties"], spec[1]["required"]
        extra, missing = sorted(set(args) - set(props)), [k for k in required if k not in args]
        if extra or missing:
            return ToolOutcome(name, args, False, f"{name}: unknown {extra}, missing {missing}.")
        if name == "propose_context":
            return self._propose(args)
        try:
            result = looking.run(self.session, name, args)
        except PolicyError as e:
            if e.rule == 8:
                self.kept_out[str(args.get("path") or args.get("note"))] = None
            return ToolOutcome(name, args, False, f"refused by rule {e.rule}: {e.reason}")
        except (context.ContextError, tools.RefError, ValueError, OSError) as e:
            return ToolOutcome(name, args, False, str(e))
        return ToolOutcome(name, args, True, cap_result(json.dumps(result, ensure_ascii=False)), result=result)

    def _propose(self, args: dict[str, Any]) -> ToolOutcome:
        with activity.action(self.app.session, "propose_context") as span:
            out = self._record(args)
            span.outcome = "ok" if out.ok else "refused"
            return out

    def _record(self, args: dict[str, Any]) -> ToolOutcome:
        if self.pick is not None:
            return ToolOutcome("propose_context", args, False, "You already proposed this request's changes.")
        for c in args["changes"] if isinstance(args.get("changes"), list) else ():
            if isinstance(c, dict) and c.get("op") == "add" and isinstance(c.get("entry"), str) and secret_match(c["entry"]):
                self.kept_out[c["entry"]] = None
        changes, errors = context.check_changes(self.app.session, args.get("changes"))
        if errors:
            return ToolOutcome("propose_context", args, False,
                               "Nothing was proposed. Fix these and call propose_context again:\n- "
                               + "\n- ".join(errors))
        self.pick = context.propose_pick(self.app.session, self.request, "", changes)
        result = {"status": PROPOSED, "pick": self.pick.id, "changes": len(changes)}
        return ToolOutcome("propose_context", args, True, json.dumps(result), result=result)
