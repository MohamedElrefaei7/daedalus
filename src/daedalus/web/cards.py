"""Action cards in the browser chat (commit 16a): DeepSeek prepares, Mohamed's click completes.

``Actor`` runs DeepSeek's ``act`` tool in the worker thread. A free act runs at once through the one registry and
its output goes back to DeepSeek. A card act becomes a ``Card`` here, sent to the page, and the tool's result is
``{"status": "awaiting_mohamed", "card": <id>}``, which ends DeepSeek's turn.

``Desk`` holds the cards. ★ A card is settled only by:

* ``respond``: a ``card_response`` from the tab holding the session (the socket handler refuses any other tab
  before it gets here). Do it re-checks, on the server, that the card is still open and unexpired, that what it acts
  on hasn't changed (``acts.still_bound``: else "this changed since DeepSeek suggested it — ask again"), and the
  card's control: the acceptance tick and the typed branch name go through the very same check as the panels'
  buttons (``server.action_line``). Then the command runs through the one registry, as typing it would.
* ``expire_due`` (30 minutes unanswered) and ``close_all`` (/end, idle shutdown): both are Cancel.

Nothing DeepSeek can call reaches either. Typing "yes" in the chat is a message to DeepSeek, nothing more.
Every settled card's result is posted in the chat and queued for DeepSeek's next turn (``app.card_results``).
"""

from __future__ import annotations

import json
import logging
import threading
from typing import TYPE_CHECKING, Any

from daedalus.app import acts, commands
from daedalus.app.orchestrator import NAMES, SPECS
from daedalus.core import activity, queue
from daedalus.terminal.agent import AWAITING, ToolOutcome, cap_result

from . import protocol as p
from . import render as html_render

if TYPE_CHECKING:
    from .server import Server

log = logging.getLogger("daedalus.web")

SWITCHES = ("switch_project", "pull_project", "drop_project")
RESULT_MAX = 4_000  # a card's result, as DeepSeek gets it
OPEN, RUNNING = "open", "running"
SETTLED = ("done", "failed", "cancelled", "rejected", "expired", "stale")


class Actor:
    """act, for the browser's chat agent (``terminal.agent.Actor``)."""

    def __init__(self, server: "Server") -> None:
        self.server = server

    def specs(self) -> list[dict[str, Any]]:
        return [acts.tool_spec(), *SPECS]

    def names(self) -> tuple[str, ...]:
        return ("act", *NAMES)

    def drafted(self, drafts: list[tuple[str, str]]) -> dict[str, Any]:
        """★ Commit 16e: what DeepSeek drafted this round, each with apply_proposal's card, made by the server as if
        DeepSeek had asked for it, and bound to the proposal as it is now. Up to AUTO_CARDS cards; past that, one
        card says how many more wait. Cancel on these rejects the draft. The turn ends here."""
        opened, failed = [], []
        for change_id, summary in drafts[:acts.AUTO_CARDS]:
            try:
                card = acts.prepare_card(self.server.app, acts.draft_act(change_id), {"id": change_id}, summary,
                                         queue.new_id(), self.server.clock(), rejects=True)
            except (acts.ActRefused, queue.ProposalError) as e:
                failed.append(f"{change_id}: {e}")
                continue
            self.server.desk.open(card)
            opened.append(card.id)
        rest = [change_id for change_id, _summary in drafts[acts.AUTO_CARDS:]]
        if rest:
            self.server.desk.waiting_drafts(rest)
        return {"status": AWAITING, "cards": opened, "waiting": rest, "not_carded": failed}

    def for_model(self, text: str) -> str:
        """Every tool result DeepSeek gets in the browser: slash commands become acts (``acts.for_deepseek``)."""
        return acts.for_deepseek(text)

    def run(self, name: str, raw_args: str) -> ToolOutcome:
        if name in NAMES:  # commit 19b: the orchestrator's own tools
            return self.server.orchestrator.run_tool(name, raw_args)
        try:
            data = json.loads(raw_args or "{}")
            if not isinstance(data, dict):
                raise ValueError("arguments must be a JSON object")
        except ValueError as e:
            return ToolOutcome("act", {}, False, f"Arguments for act aren't valid JSON ({e}); send a JSON object.")
        extra = sorted(set(data) - {"command", "args", "note"})
        if extra:
            return ToolOutcome("act", data, False, f"act: unknown argument(s) {', '.join(extra)}. Allowed: command, "
                                                   "args, note.")
        command, args, note = data.get("command"), data.get("args") or {}, data.get("note") or ""
        act = acts.ACTS.get(command) if isinstance(command, str) else None
        if act is None:
            return ToolOutcome("act", data, False, f"act: there's no command {command!r}; act's description lists "
                                                   "the ones you have.")
        errors = acts.check_args(act.schema, args)
        if not isinstance(note, str):
            errors.append("note: a string")
        if errors:
            return ToolOutcome("act", data, False, f"act {command}: " + "; ".join(errors) + ". Nothing ran.")
        app = self.server.app
        if act.name in SWITCHES and app.plan_runner is not None:
            return ToolOutcome("act", data, False, f"act {command}: a plan is running here, so the project can't change "
                                                   "until it stops. Nothing ran.")
        if act.tier == "free":
            with activity.action(app.session, "act", "command", command, command.replace("_", " "),
                                 through=True) as span:  # what the command reads is recorded too, as DeepSeek's
                ok, text = acts.run_free(app, act, args, self.server.registry)
                span.outcome = "ok" if ok else "refused"
            result = {"command": command, "ok": ok, "output": text}
            return ToolOutcome("act", data, ok, cap_result(json.dumps(result, ensure_ascii=False)), result=result)
        # ★ A card act: prepared and shown, never run here. Only Mohamed's click runs it (Desk.respond).
        try:
            with activity.action(app.session, "card", "agent", "mohamed", command) as span:
                span.outcome = "refused"
                card = acts.prepare_card(app, act, args, note, queue.new_id(), self.server.clock())
                span.outcome = "ok"
        except acts.ActRefused as e:
            return ToolOutcome("act", data, False, f"act {command}: {e}. No card was made.")
        self.server.desk.open(card)
        result = {"status": AWAITING, "card": card.id}
        return ToolOutcome("act", data, True, json.dumps(result), result=result)


class Desk:
    def __init__(self, server: "Server") -> None:
        self.server = server
        self.cards: dict[str, acts.Card] = {}
        self.waiting: dict[str, list[str]] = {}  # a drafts card's id → the proposals it counts (commit 16e)
        self._lock = threading.Lock()

    def open(self, card: acts.Card) -> None:
        with self._lock:
            self.cards[card.id] = card
        left = max(0, round(acts.CARD_TTL_S - (self.server.clock() - card.created)))
        self.server.ui.send(p.Card(card.id, card.act, html_render.clean(card.heading),
                                   [html_render.clean(f) for f in card.facts], html_render.clean(card.note),
                                   html_render.clean_data(card.control) if card.control else None, left,
                                   card.rejects, html_render.clean(card.badge)))

    def waiting_drafts(self, ids: list[str]) -> str:
        wid = queue.new_id()
        with self._lock:
            self.waiting[wid] = list(ids)
        n = len(ids)
        self.server.ui.send(p.DraftsWaiting(wid, n, f"{n} more draft{'s are' if n != 1 else ' is'} waiting. Each "
                                                    "still needs its own click."))
        return wid

    def show_drafts(self, wid: str) -> str | None:
        """The drafts card's button: a card for each draft it counted that is still pending, each its own click."""
        with self._lock:
            ids = self.waiting.pop(wid, None)
        if ids is None:
            return "Those drafts are already shown."
        for change_id in ids:
            if queue.get(change_id).status != "pending":
                continue
            try:
                card = acts.prepare_card(self.server.app, acts.draft_act(change_id), {"id": change_id}, "",
                                         queue.new_id(), self.server.clock(), rejects=True)
            except (acts.ActRefused, queue.ProposalError):
                continue
            self.open(card)
        return None

    def open_cards(self) -> list[acts.Card]:
        with self._lock:
            return [c for c in self.cards.values() if c.status == OPEN]

    def settle(self, card: acts.Card, status: str, text: str, html: str | None = None) -> None:
        """Close a card: the page shows ``html`` (or ``text``) on it, and DeepSeek gets ``text`` next turn."""
        assert status in SETTLED
        with self._lock:
            if card.status in SETTLED:
                return
            card.status = status
        text = text.strip() or status
        if len(text) > RESULT_MAX:
            text = text[:RESULT_MAX] + f"\n[cut: {len(text):,} characters]"
        self.server.ui.send(p.CardDone(card.id, status, html if html is not None else html_render.text(text)))
        self.server.app.card_results.append(acts.for_deepseek(f"card {card.id} ({card.act}: {card.heading}) — "
                                                              f"{status}: {text}"))

    def expire_due(self) -> list[str]:
        now = self.server.clock()
        gone = [c for c in self.open_cards() if acts.expired(c, now)]
        for c in gone:
            self.settle(c, "expired", f"It expired after {acts.CARD_TTL_S // 60} minutes unanswered. Nothing was "
                                      "done: expiring is Cancel.")
        return [c.id for c in gone]

    def close_all(self, why: str) -> list[str]:
        gone = self.open_cards()
        for c in gone:
            self.settle(c, "expired", f"It expired unanswered when {why}. Nothing was done: expiring is Cancel.")
        return [c.id for c in gone]

    # Mohamed's click -----------------------------------------------------------------------------------

    def _line(self, card: acts.Card, msg: p.CardResponse) -> tuple[str, tuple[str, str] | None]:
        """The command the click runs, with the card's control checked as the panel's button checks it."""
        from .server import action_line

        act = acts.ACTS[card.act]
        if act.panel is None:
            return act.line(card.args), None
        a = card.args
        if act.panel == "approve":
            n = (card.control or {}).get("n", 0)
            return action_line(self.server, "approve", {"plan": a["id"], "accept": msg.tick is True,
                                                        "new_decisions": n})
        if act.panel == "reject":
            return action_line(self.server, "reject", {"plan": a["id"], "reason": a["reason"]})
        if act.panel == "run":
            _rec, _fields, run = acts._run_state(self.server.app, a["plan"])
            return action_line(self.server, "resume" if run is not None else "run", {"plan": a["plan"]})
        if act.panel == "wt_merge":
            return act.line(a), None  # an unfinished run asks him once more (App.merge_worktree)
        if act.panel == "wt_drop":
            return action_line(self.server, "wt_drop", {"slug": a["slug"], "typed": msg.typed})
        raise acts.ActRefused(f"card {card.id}: no panel check {act.panel!r}")

    def respond(self, msg: p.CardResponse) -> str | None:
        """Mohamed's click, from the live tab. Returns an error for the tab (the card stays open), or None."""
        from .server import BESIDE_CARDS, ActionRefused

        with self._lock:
            card = self.cards.get(msg.id)
        if card is None or card.status != OPEN:
            return "That card isn't open any more."
        if msg.choice not in ("do", "cancel"):
            return "A card's answer is do or cancel."
        if msg.choice == "cancel" and not card.rejects:
            self.settle(card, "cancelled", "Mohamed cancelled it. Nothing was done.")
            return None
        if acts.expired(card, self.server.clock()):
            self.settle(card, "expired", f"It expired after {acts.CARD_TTL_S // 60} minutes unanswered. Nothing "
                                         "was done: expiring is Cancel.")
            return None
        if (self.server.busy or self.server.chatting) and card.act not in BESIDE_CARDS:
            return "Busy: wait for the current reply or command, or press stop. The card stays open."
        # ★ The state it was made from: refused if anything it acts on changed since.
        if not acts.still_bound(card, self.server.app):
            self.settle(card, "stale", f"Not done: {acts.STALE}.")
            return None
        if msg.choice == "cancel":
            # ★ Commit 16e: Cancel on a drafted change's card rejects the draft, with Mohamed's reason (the page
            # asks for it first), through the one registry as /reject would.
            line, preset = f"/reject {card.args['id']} {acts.reject_reason(msg.reason)}", None
        else:
            try:
                line, preset = self._line(card, msg)
            except (ActionRefused, acts.ActRefused) as e:
                return f"{e}"  # a missing tick or a mistyped branch: the card stays open for another try
        with self._lock:
            if card.status != OPEN:
                return "That card isn't open any more."
            card.status = "rejecting" if msg.choice == "cancel" else RUNNING
        if not self.server.run_card(card, line, preset):
            with self._lock:
                card.status = OPEN
            return "Busy: wait for the current reply or command, or press stop. The card stays open."
        return None

    def ran(self, card: acts.Card, result: Any, html: str, failed: bool, text: str) -> None:
        """After the command ran: the card shows what it did, and DeepSeek gets it next turn."""
        act = acts.ACTS[card.act]
        if act.live:
            html = html_render.text(("Failed" if failed else "Done") + ": its output is in the chat above.",
                                    "red" if failed else "")
        done = "rejected" if card.rejects and card.status == "rejecting" else "done"
        self.settle(card, "failed" if failed else done,
                    text or ("It failed." if failed else "Done."), html)
        if result == "quit":
            self.server.ui.notice("The session ended. The server is stopping; you can close this tab.", "ended")
            self.server.request_exit("ended")
