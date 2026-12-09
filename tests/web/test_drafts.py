"""One-click approvals (commit 16e): when DeepSeek drafts a change in the browser chat, its card is there at once.
The click stays; the extra "approve it" message goes."""

from __future__ import annotations

from test_cards import act_call, ask, of
from test_loop import proj  # noqa: F401  (a fixture)
from web_helpers import client, make_server, tab, until

from daedalus import toolset
from daedalus.app import acts
from daedalus.core import queue
from daedalus.terminal import agent

IDEA = "# Idea\n\nKeep the CLI tiny.\n"


def draft(i: int = 0, summary: str = "keep the CLI tiny") -> dict:
    return {"name": "propose_note", "id": f"d{i}",
            "args": {"rel_path": f"inbox/idea-{i}.md", "content": IDEA, "summary": summary}}


def test_a_drafted_change_arrives_with_its_card(proj, fake) -> None:  # noqa: F811
    """Break 1 target: no "approve it" round trip. The card is apply_proposal's, written by the server, with the
    diff, bound to the proposal; the turn ends with it; only the click applies."""
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(fake, ws, "write down the idea", draft(summary="the idea, as a note"))
        cards = of(seen, "card")
        assert len(cards) == 1, "a drafted change arrives with its card, in the same turn"
        (card,) = cards
        (change_id,) = [p.id for p in queue.select(status="pending") if p.rel_path == "inbox/idea-0.md"]
        assert card["act"] == "apply_proposal" and card["rejects"] is True
        assert card["heading"] == acts.ACTS["apply_proposal"].describe({"id": change_id}, srv.app)
        assert "Keep the CLI tiny." in card["facts"], "the card shows the change"
        assert card["note"] == "the idea, as a note", "DeepSeek's summary sits below as its note, never the heading"
        assert len(fake.bodies()) == 1, "the card ended the turn: no second model call"
        assert queue.get(change_id).status == "pending", "nothing applied without the click"
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do"})
        done = until(ws, "card_done", timeout=20)
    assert done["status"] == "done" and queue.get(change_id).status == "applied"


def test_a_drafted_card_is_bound_to_the_proposal(proj, fake) -> None:  # noqa: F811
    from daedalus.core.apply import reject

    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "write it", draft()), "card")
        reject(srv.desk.cards[card["id"]].args["id"], "changed my mind in the terminal")
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do"})
        done = until(ws, "card_done", timeout=20)
    assert done["status"] == "stale", "a stale card refuses, as before"


def test_cancel_on_a_drafted_card_rejects_it_with_the_reason(proj, fake) -> None:  # noqa: F811
    """Break 3 target (the server's half; the reason step is cards.test.mjs's): Cancel rejects the draft, with
    Mohamed's reason or a plain "no reason given", and DeepSeek reads it on its next turn."""
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        cards = of(ask(fake, ws, "two ideas", draft(0), draft(1)), "card")
        assert len(cards) == 2, "two drafts in one turn: two cards, stacked"
        first, second = (srv.desk.cards[c_["id"]].args["id"] for c_ in cards)
        ws.send_json({"v": 1, "type": "card_response", "id": cards[0]["id"], "choice": "cancel",
                      "reason": "  we have one\n already  "})
        done = until(ws, "card_done", timeout=20)
        ws.send_json({"v": 1, "type": "card_response", "id": cards[1]["id"], "choice": "cancel"})
        done2 = until(ws, "card_done", timeout=20)
        ask(fake, ws, "what happened?", then="Both rejected.")
    assert done["status"] == "rejected" and done2["status"] == "rejected"
    assert queue.get(first).status == "rejected" and queue.get(first).status_reason == "we have one already"
    assert queue.get(second).status_reason == acts.NO_REASON
    sent = fake.bodies()[-1]["messages"][-1]["content"]
    assert f"rejected: rejected {first}: we have one already" in sent, sent
    assert acts.NO_REASON in sent


def test_the_fourth_draft_gets_one_card_saying_how_many_wait(proj, fake) -> None:  # noqa: F811
    """Break 4 target: three cards, then one card counting the rest; its button puts up theirs, one click each."""
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(fake, ws, "five ideas", *(draft(i) for i in range(5)))
        cards, waiting = of(seen, "card"), of(seen, "drafts_waiting")
        assert len(cards) == 3, "three cards, stacked; never a fourth"
        assert [(w["count"], w["text"]) for w in waiting] == [(2, "2 more drafts are waiting. Each still needs its "
                                                                  "own click.")]
        ws.send_json({"v": 1, "type": "show_drafts", "id": waiting[0]["id"]})
        more = [until(ws, "card", timeout=10), until(ws, "card", timeout=10)]
        ws.send_json({"v": 1, "type": "show_drafts", "id": waiting[0]["id"]})
        again = until(ws, "error")
    shown = {srv.desk.cards[m["id"]].args["id"] for m in cards + more}
    assert len(shown) == 5 and all(queue.get(i).status == "pending" for i in shown), "each still needs its click"
    assert all(m["rejects"] for m in more) and again["message"] == "Those drafts are already shown."


def test_proposals_from_elsewhere_get_no_card(proj, fake) -> None:  # noqa: F811
    """The REPL, daedalus-mcp and /add queue as before: only a draft in the browser chat gets a card by itself."""
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        toolset.propose_note(proj.session, "claude", "inbox/from-claude.md", IDEA, "from claude")  # daedalus-mcp
        seen = ask(fake, ws, "anything new?", then="One draft from Claude is waiting.")
    assert of(seen, "card") == [] and of(seen, "drafts_waiting") == []
    assert "drafted" not in vars(agent.Agent), "the REPL's agent has no actor: its drafts wait in the queue"


def test_an_act_card_still_just_cancels(proj, fake) -> None:  # noqa: F811
    srv = make_server(proj, fake)
    idea = toolset.propose_note(proj.session, "deepseek", "inbox/idea.md", IDEA, "idea")["id"]
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "apply it", act_call("apply_proposal", {"id": idea})), "card")
        assert card["rejects"] is False
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "cancel"})
        done = until(ws, "card_done", timeout=20)
    assert done["status"] == "cancelled" and queue.get(idea).status == "pending"
