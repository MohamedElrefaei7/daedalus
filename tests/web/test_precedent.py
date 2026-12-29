"""Commit 16f: an edit to a decision is precedent, and its card says so. DeepSeek drafts the edit; the card is
there at once (16e), with the server's heading, the diff, and a precedent badge; no tick, since nothing new is
accepted; only Mohamed's click applies it."""

from __future__ import annotations

from core_conftest import git, write_note
from test_cards import ask, of
from test_loop import proj  # noqa: F401  (a fixture)
from web_helpers import client, make_server, tab, until

from daedalus.app import describe
from daedalus.core import queue

BODY = ("# CLI parses each operand as int when it is a valid int, else float\n\n## Context\n\nTwo operands.\n\n"
        "## Decision\n\nParse each operand as int when it's a valid int, else float.\n\n## Consequences\n")
DECISION = "decisions/cli-parsing.md"


def edit(content: str, i: int = 0) -> dict:
    return {"name": "propose_edit", "id": f"e{i}",
            "args": {"rel_path": DECISION, "content": content, "summary": "fill in Consequences"}}


def test_an_edit_to_a_decision_has_the_precedent_badge(proj, fake) -> None:  # noqa: F811
    """Break 6 target."""
    write_note(proj.alpha, DECISION, "decision", BODY, status="accepted", source="claude",
               related=["[[storage-engine]]"], category="interface")
    git(proj.alpha_repo, "add", "-A")
    git(proj.alpha_repo, "commit", "-q", "-m", "a decision")
    base = (proj.alpha / DECISION).read_text()
    filled = base + "\n- Whole numbers print as ints.\n"
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "Write the Consequences section", edit(filled)), "card")
        assert card["badge"] == describe.PRECEDENT_BADGE == "agents follow this", "an edit to a decision carries the precedent badge"
        assert card["heading"] == ("Edit the accepted decision “CLI parses each operand as int when it…”: "
                                   "fill in Consequences"), "the server's heading, from the diff"
        assert card["control"] is None, "no acceptance tick: nothing new is accepted"
        assert "+- Whole numbers print as ints." in card["facts"], "the diff is in the card"
        (change_id,) = [p.id for p in queue.select(status="pending")]
        assert queue.get(change_id).status == "pending"
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do"})
        done = until(ws, "card_done", timeout=20)
        assert done["status"] == "done" and (proj.alpha / DECISION).read_text() == filled

        draft = {"name": "propose_note", "id": "n1", "args": {"rel_path": "inbox/idea.md", "summary": "an idea",
                                                             "content": "# Idea\n\nKeep it tiny.\n"}}
        (plain,) = of(ask(fake, ws, "and an idea", draft), "card")
    assert plain["badge"] == "", "an inbox draft is no precedent"
