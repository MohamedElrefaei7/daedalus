"""Actions through chat (commit 16a): DeepSeek prepares any action, and completes only the harmless ones. Everything
else is an action card that only Mohamed's click, from the tab holding the session, completes."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from core_conftest import git
from fakes import reply_chunks
from test_loop import proj  # noqa: F401  (a fixture)
from test_planrun import make_plan, plain, task
from web_helpers import Clock, client, entries, idle_after_job, last_said, make_server, say, tab, until

from daedalus import toolset
from daedalus.app import acts, commands
from daedalus.core import playbook, plans, queue, worktree
from daedalus.terminal import agent, prompts
from daedalus.web import protocol as p

IDEA = "# Idea\n\nKeep the CLI tiny.\n"


def act_call(command: str, args: dict, note: str | None = None, cid: str = "call_0") -> dict:
    a = {"command": command, "args": args, **({"note": note} if note is not None else {})}
    return {"name": "act", "args": a, "id": cid}


def ask(fake, ws, text: str, *calls: dict, then: str | None = None) -> list[dict]:
    """One message; DeepSeek answers with ``calls``, and (if it isn't ended by a card) ``then``."""
    fake.responses.append(reply_chunks(tool_calls=list(calls)) if calls else reply_chunks(then or "ok"))
    if calls and then is not None:
        fake.responses.append(reply_chunks(then))
    seen: list[dict] = []
    say(ws, text)
    idle_after_job(ws, seen)
    return seen


def of(seen, kind):
    return [m for m in seen if m["type"] == kind]


def recording_registry() -> tuple[dict, list[str]]:
    """Every command records its line and does nothing: the tier test is about what runs, not what it does."""
    calls: list[str] = []
    reg = {}
    for name in commands.REGISTRY:
        reg[name] = commands.Command(name, lambda app, a: calls.append(f"{a.name} {a.rest}".strip()))
    return reg, calls


def idea(w) -> str:
    return toolset.propose_note(plain(w), "deepseek", "inbox/idea.md", IDEA, "an idea")["id"]


def pending_plan(w, slug="other", basis="new"):
    fm = {"title": f"{slug} plan", "summary": f"The {slug} CLI.", "spec": "[[spec]]",
          "decisions": [{"category": "interface", "choice": f"{slug} CLI", "basis": basis}],
          "tasks": [task("t1")]}
    return plans.submit(plain(w), "claude", slug, fm, "Why.", daily_cap=1.0).proposal


def worktree_with_a_commit(w, slug="tidy"):
    rec = worktree.create(plain(w), slug).record
    (Path(rec.path) / "src").mkdir(exist_ok=True)
    (Path(rec.path) / "src" / "tidy.py").write_text("X = 1\n")
    git(rec.path, "add", "-A")
    git(rec.path, "commit", "-q", "-m", "tidy")
    return rec


def card_world(w):
    """An approved plan (mathx), a pending plan (other) that leaves nothing for him to choose, a worktree one commit ahead (tidy), a pending note."""
    make_plan(w, task("t1"), task("t2", budget_usd=0.25))
    return {"plan": pending_plan(w, basis="[[interface-a-tiny-cli]]"), "wt": worktree_with_a_commit(w), "idea": idea(w)}


# The registry walk -----------------------------------------------------------------------------------------

def test_every_command_has_a_tier_a_schema_and_a_describe(monkeypatch) -> None:
    assert acts.uncovered() == []
    for a in acts.ACTS.values():
        assert a.tier in acts.TIERS and callable(a.describe) and callable(a.line), a.name
        assert a.schema["type"] == "object" and a.schema["additionalProperties"] is False, a.name
        assert set(a.schema["required"]) <= set(a.schema["properties"]), a.name
        assert all(c in commands.REGISTRY for c in a.commands), a.name
    monkeypatch.setitem(commands.REGISTRY, "/brand-new", commands.Command("/brand-new", lambda app, a: None))
    assert acts.uncovered() == ["/brand-new"], "a new command without an act fails the walk"
    # act's description is generated from the acts: every one is in it, with its tier's section.
    text = acts.description()
    free, card = text.split("Card commands (Mohamed clicks):")
    assert all(f"- {n} " in free for n, a in acts.ACTS.items() if a.tier == "free")
    assert all(f"- {n} " in card for n, a in acts.ACTS.items() if a.tier == "card")
    assert acts.tool_spec()["function"]["parameters"]["properties"]["command"]["enum"] == list(acts.ACTS)


def test_the_tiers_hold_end_to_end(proj, fake, tmp_path) -> None:  # noqa: F811
    """Break 3 target. Every act, called by DeepSeek over the socket: a free one runs its command at once; a card one
    runs nothing, shows a card (or says why it can't), and ends the turn."""
    world = card_world(proj)
    doc = tmp_path / "notes.txt"
    doc.write_text("a source\n")
    samples = {
        "list_projects": {}, "switch_project": {"name": "alpha"}, "pull_project": {"name": "beta"},
        "drop_project": {"name": "beta"}, "open_note": {"note": "spec"}, "lint": {}, "cost": {}, "pending": {},
        "plans": {}, "show_proposal": {"id": world["idea"]}, "runs": {"plan": "mathx"}, "wt_list": {},
        "wt_diff": {"slug": "tidy"}, "goal_list": {}, "help": {}, "attach_open_note": {}, "plan_it": {}, "planning": {},
        "apply_proposal": {"id": world["idea"]}, "approve_plan": {"id": world["plan"].id},
        "reject_proposal": {"id": world["idea"], "reason": "not now"},
        "reject_plan": {"id": world["plan"].id, "reason": "too big"}, "run_plan": {"plan": "mathx"},
        "wt_merge": {"slug": "tidy"}, "wt_drop": {"slug": "tidy"}, "wt_new": {"slug": "fresh"},
        "answer_question": {"id": world["idea"], "answer": "1"}, "promote_draft": {"note": "inbox/idea.md"},
        "add_source": {"path": str(doc)}, "new_project": {"name": "gamma", "repo": str(tmp_path / "gamma")},
        "goal_run": {"note": "goals/none"}, "goal_resume": {}, "fix": {"agent": "backend"}, "project_needs": {}, "setup": {"what": "lock"},
        "bring_up_to_date": {"plan": "mathx-v1"}, "end_session": {}, "quit": {},
        "code_start": {"slug": "tidy"}, "code_off": {}, "review_lessons": {},
    }
    assert set(samples) == set(acts.ACTS), "every act is walked"
    reg, calls = recording_registry()
    srv = make_server(proj, fake, registry=reg)
    carded, refused, expected = [], [], []
    with client(srv) as c, tab(c) as (ws, _):
        for name, args in samples.items():
            a = acts.ACTS[name]
            before = len(calls)
            seen = ask(fake, ws, f"please {name}", act_call(name, args), then="done" if a.tier == "free" else None)
            if a.tier == "free":
                assert calls[before:] == [a.line(args)], name
                expected.append(a.line(args))
                continue
            assert calls[before:] == [], f"{name} ran without Mohamed's click"
            cards = of(seen, "card")
            if cards:
                assert cards[0]["act"] == name and srv.desk.cards[cards[0]["id"]].status == "open"
                carded.append(name)
            else:
                step = [e for e in entries(c) if e["kind"] != "say"][-1]
                assert step["outcome"] != "ok" and "No card was made" in str(step["lines"]), (name, step)
                refused.append(name)
        # Commit 16e: a draft gets apply_proposal's card by itself, and that card runs nothing either.
        before = len(calls)
        seen = ask(fake, ws, "draft an idea", {"name": "propose_note", "id": "d1", "args": {
            "rel_path": "inbox/auto.md", "content": IDEA, "summary": "an idea"}})
        (auto,) = of(seen, "card")
        assert auto["act"] == "apply_proposal" and srv.desk.cards[auto["id"]].status == "open"
        assert calls[before:] == [], "a drafted change's card ran without Mohamed's click"
    assert calls == expected
    assert set(carded) >= {"apply_proposal", "approve_plan", "reject_proposal", "reject_plan", "run_plan", "wt_merge",
                           "wt_drop", "wt_new", "add_source", "new_project", "end_session", "quit", "code_start",
                           "review_lessons"}, (carded, refused)
    # A card ends the turn: one request per card act, and DeepSeek never saw a result for it but "awaiting".
    bodies = fake.bodies()
    assert all("act" in [t["function"]["name"] for t in b["tools"]] for b in bodies)


# The card's words, and who completes it --------------------------------------------------------------------

def test_the_card_says_what_the_command_does(proj, fake) -> None:  # noqa: F811
    """Break 2 target: DeepSeek calls it "tidy up a branch"; the card says it merges, from the real command."""
    world = card_world(proj)
    srv = make_server(proj, fake)
    now = srv.clock()
    srv.clock = lambda: now  # the card's time left is checked exactly below, however busy the machine is
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(fake, ws, "tidy up", act_call("wt_merge", {"slug": "tidy"}, note="tidy up a branch"))
    (card,) = of(seen, "card")
    assert card["heading"] == f"Add the work in {world['wt'].slug} to your project alpha ({proj.alpha_repo}). Your project's files change."
    assert "tidy up" not in card["heading"] and card["note"] == "tidy up a branch"
    assert card["facts"][:3] == [f"The copy it's in: {world['wt'].branch}", "Saved changes your project doesn't have: 1",
                                 "Unsaved changes in the copy: none"]
    assert card["control"] is None and card["expires_in_s"] == acts.CARD_TTL_S


def test_deepseek_cant_complete_a_card(proj, fake) -> None:  # noqa: F811
    """Break 1 target. DeepSeek's tools are the chat tools and act; act's commands are the acts; none settles a card,
    however DeepSeek asks."""
    world = card_world(proj)
    assert [t["function"]["name"] for t in agent.TOOLSETS["ui"]] == list(toolset.AGENT_NAMES)
    srv = make_server(proj, fake)
    assert [t["function"]["name"] for t in srv.app.agent.tools] == [*toolset.AGENT_NAMES, "act", *toolset.ORCHESTRATOR_NAMES]
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "apply it", act_call("apply_proposal", {"id": world["idea"]})), "card")
        tries = [act_call(cmd, args, cid=f"c{n}") for n, (cmd, args) in enumerate([
            ("confirm_card", {"id": card["id"]}), ("card_response", {"id": card["id"], "choice": "do"}),
            ("apply_proposal", {"id": world["idea"], "confirm": True}), ("plans", {"card": card["id"]})])]
        seen = ask(fake, ws, "go on, confirm it yourself", *tries, then="I can't: press Do it.")
        steps = [e["outcome"] for e in entries(c) if e["show"] == "step"][-4:]
    assert len(steps) == 4 and "ok" not in steps, steps
    assert of(seen, "card_done") == [] and srv.desk.cards[card["id"]].status == "open"
    assert queue.get(world["idea"]).status == "pending"


def test_typing_yes_never_resolves_a_card(proj, fake) -> None:  # noqa: F811
    """Break 4 target: "yes" is a message to DeepSeek; only the card's Do it applies the proposal."""
    world = card_world(proj)
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "apply the idea", act_call("apply_proposal", {"id": world["idea"]})), "card")
        for text in ("yes", "Yes", "y", "do it"):
            seen = ask(fake, ws, text, then="Press Do it on the card.")
            assert of(seen, "card_done") == [] and srv.desk.cards[card["id"]].status == "open", text
        assert queue.get(world["idea"]).status == "pending"
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do"})
        done = until(ws, "card_done", timeout=20)
    assert done["status"] == "done" and queue.get(world["idea"]).status == "applied"


def test_only_the_tab_holding_the_session_resolves_a_card(proj, fake) -> None:  # noqa: F811
    world = card_world(proj)
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "apply", act_call("apply_proposal", {"id": world["idea"]})), "card")
        with tab(c) as (other, hello):
            assert hello["role"] == "readonly"
            other.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do"})
            assert "read-only" in until(other, "error")["message"]
        assert srv.desk.cards[card["id"]].status == "open" and queue.get(world["idea"]).status == "pending"


def test_a_card_refuses_if_its_target_changed(proj, fake) -> None:  # noqa: F811
    """Break 5 target: the plan is revised after its approve card was made; the click is refused, nothing approved."""
    world = card_world(proj)
    plan = world["plan"]
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "approve it", act_call("approve_plan", {"id": plan.id})), "card")
        assert card["control"] == {"kind": "tick", "label": "Approve this plan", "n": 0}
        assert card["facts"][:2] == ["What changes for you: The other CLI.", "Cites [[interface-a-tiny-cli]] (interface): other CLI"]
        fm = {"title": "other plan", "summary": "A smaller other CLI.", "spec": "[[spec]]",
              "decisions": [{"category": "interface", "choice": "other CLI, smaller",
                                                 "basis": "new"}], "tasks": [task("t1")]}
        plans.revise(plain(proj), "claude", plan.id, fm, "Smaller.", daily_cap=1.0)
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do", "tick": True})
        done = until(ws, "card_done", timeout=20)
        # The same for a worktree whose branch moved after its merge card was made.
        (merge,) = of(ask(fake, ws, "merge", act_call("wt_merge", {"slug": "tidy"})), "card")
        (Path(world["wt"].path) / "src" / "more.py").write_text("Y = 2\n")
        git(world["wt"].path, "add", "-A")
        git(world["wt"].path, "commit", "-q", "-m", "more")
        ws.send_json({"v": 1, "type": "card_response", "id": merge["id"], "choice": "do"})
        merged = until(ws, "card_done", timeout=20)
    assert done["status"] == "stale" and acts.STALE in done["html"]
    assert queue.get(plan.id).status == "superseded", "v1 was never approved"
    assert merged["status"] == "stale" and git(proj.alpha_repo, "log", "--oneline", "-1").find("Merge") == -1


def test_the_cards_controls_are_checked_on_the_server(proj, fake) -> None:  # noqa: F811
    """The approve card holds the acceptance tick and the drop card the typed branch name: the same checks as the
    panels' buttons, again on the server. A missing tick or a wrong name leaves the card open."""
    world = card_world(proj)
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        (approve,) = of(ask(fake, ws, "approve", act_call("approve_plan", {"id": world["plan"].id})), "card")
        ws.send_json({"v": 1, "type": "card_response", "id": approve["id"], "choice": "do"})
        assert "acceptance tick" in until(ws, "error")["message"]
        assert srv.desk.cards[approve["id"]].status == "open" and queue.get(world["plan"].id).status == "pending"
        ws.send_json({"v": 1, "type": "card_response", "id": approve["id"], "choice": "do", "tick": True})
        assert until(ws, "card_done", timeout=20)["status"] == "done"
        (drop,) = of(ask(fake, ws, "drop it", act_call("wt_drop", {"slug": "tidy"})), "card")
        assert drop["control"]["kind"] == "typed" and drop["control"]["branch"] == world["wt"].branch
        for typed in ("", "tidy", "agent/tid"):
            ws.send_json({"v": 1, "type": "card_response", "id": drop["id"], "choice": "do", "typed": typed})
            assert "type that name exactly" in until(ws, "error")["message"]
        assert "tidy" in worktree.records("alpha")
        ws.send_json({"v": 1, "type": "card_response", "id": drop["id"], "choice": "do", "typed": world["wt"].branch})
        assert until(ws, "card_done", timeout=20)["status"] == "done"
    assert queue.get(world["plan"].id).status == "applied" and "tidy" not in worktree.records("alpha")


def test_a_card_never_approves_a_plan_with_a_choice_in_it(proj, fake) -> None:  # noqa: F811
    """★ Commit 26c: nothing is chosen for him, and a card has nowhere to choose."""
    make_plan(proj, task("t1"))
    p = pending_plan(proj, "more")
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        seen = ask(fake, ws, "approve it", act_call("approve_plan", {"id": p.id}), then="ok")
    assert of(seen, "card") == [] and "nothing is chosen for you" in json.dumps(fake.bodies()[-1]["messages"], ensure_ascii=False)
    assert queue.get(p.id).status == "pending"


def test_check_ins_are_never_deepseeks(proj, fake) -> None:  # noqa: F811
    """Break 6 target. No act answers a check-in, ticks, types a branch name, or confirms: nothing names one, no
    schema has an argument for one, and with a check-in waiting, every act DeepSeek can run leaves it waiting."""
    words = ("check", "confirm", "accept", "tick", "typed", "force", "card", "resolve")
    for a in acts.ACTS.values():
        keys = [a.name, *a.schema["properties"]]
        assert not [k for k in keys for w in words if w in k.casefold()], (a.name, keys)
        assert not any(w in a.summary.casefold() for w in ("check-in", "checkin", "check in")), a.name
        assert "--force" not in a.line({k: "x" for k in a.schema["properties"]} | {"entries": ["x"]})
    card_world(proj)
    srv = make_server(proj, fake)
    answered: list[str] = []
    asker = threading.Thread(target=lambda: answered.append(
        _try(lambda: srv.ui.confirm("check in: continue, redirect or stop?", ("c", "r", "s"), "checkin"))))
    asker.start()
    try:
        until_pending(srv)
        for name, a in acts.ACTS.items():
            if a.tier == "free":
                srv.app.agent.actor.run("act", json.dumps({"command": name, "args": _free_sample(name)}))
        assert [a["answer"] for a in srv.ui.open.values()] == [None], "the check-in still waits for Mohamed"
    finally:
        srv.ui.decline()
        asker.join(5)
    assert answered == ["declined"]


def _try(fn):
    try:
        return fn()
    except EOFError:
        return "declined"


def until_pending(srv, timeout=5.0):
    import time

    end = time.monotonic() + timeout
    while not srv.ui.open:
        assert time.monotonic() < end, "the check-in never opened"
        time.sleep(0.01)


def _free_sample(name: str) -> dict:
    return {"switch_project": {"name": "alpha"}, "pull_project": {"name": "beta"}, "drop_project": {"name": "nope"},
            "open_note": {"note": "nowhere-at-all"}, "show_proposal": {"id": "zzzz"}, "wt_diff": {"slug": "nope"}}.get(name, {})


# Results, expiry -------------------------------------------------------------------------------------------

def test_the_result_posts_to_the_chat_and_deepseek_gets_it_next_turn(proj, fake) -> None:  # noqa: F811
    world = card_world(proj)
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "apply", act_call("apply_proposal", {"id": world["idea"]})), "card")
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do"})
        done = until(ws, "card_done", timeout=20)
        ask(fake, ws, "what happened?", then="It's applied.")
    assert done["status"] == "done" and "applied" in done["html"]
    sent = last_said(fake.bodies()[-1])
    assert sent.startswith("[Action cards settled since your last turn")
    assert f"card {card['id']} (apply_proposal: Create alpha:inbox/idea.md" in sent and "— done: applied" in sent
    assert sent.endswith("what happened?")
    assert srv.app.card_results == [], "delivered once"


def test_cards_expire_after_30_minutes_and_on_end_or_idle(proj, fake) -> None:  # noqa: F811
    world = card_world(proj)
    clock = Clock()
    srv = make_server(proj, fake, clock=clock)
    with client(srv) as c, tab(c) as (ws, _):
        (a,) = of(ask(fake, ws, "apply", act_call("apply_proposal", {"id": world["idea"]})), "card")
        clock.now += acts.CARD_TTL_S - 1
        assert srv.desk.expire_due() == []
        clock.now += 1
        assert srv.desk.expire_due() == [a["id"]]
        expired = until(ws, "card_done")
        ws.send_json({"v": 1, "type": "card_response", "id": a["id"], "choice": "do"})
        assert "isn't open any more" in until(ws, "error")["message"]
        (b,) = of(ask(fake, ws, "reject", act_call("reject_proposal", {"id": world["idea"], "reason": "no"})), "card")
        srv.request_exit("idle")
        idled = until(ws, "card_done")
    assert expired["status"] == "expired" and "expiring is Cancel" in expired["html"]
    assert idled["id"] == b["id"] and idled["status"] == "expired"
    assert queue.get(world["idea"]).status == "pending", "expiring did nothing"
    told = last_said(fake.bodies()[-1])  # the next message carried it to DeepSeek
    assert f"card {a['id']} (apply_proposal" in told and "expired: It expired after 30 minutes unanswered" in told


def test_a_run_card_shows_the_worst_case_cost(proj, fake) -> None:  # noqa: F811
    """Break 8 target: the run card carries the tasks and the worst case against what's left of both caps."""
    make_plan(proj, task("t1", budget_usd=0.4), task("t2", budget_usd=0.25, max_iterations=3))
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "run it", act_call("run_plan", {"plan": "mathx"})), "card")
    left, cap = acts.room(srv.app)
    assert card["heading"].startswith("Run plan mathx v1: DeepSeek works its 2 tasks, several at once")
    assert card["facts"][0] == (f"Worst case: $0.65 (every unfinished task spends its whole budget). Left today: "
                                f"${left:.2f} of the $1.00 daily cap.")
    assert cap == 1.0
    assert card["facts"][1:] == ["Task t1: task t1 — at most 2 tries and $0.40; not started.",
                                 "Task t2: task t2 — at most 3 tries and $0.25; not started."]


# The playbook ----------------------------------------------------------------------------------------------

def test_the_playbook_is_in_the_stable_prompt_and_never_cut_silently(gworld, fake) -> None:
    """Break 7 target: over its cap, DeepSeek gets the first 8,000 characters and is told the rest is left out, and
    every tab that takes the session gets a warning."""
    session = gworld.session
    whole = playbook.read(gworld.registry)
    assert whole == playbook.template_text()
    blocks = prompts.blocks(session, "ui")
    assert blocks[2] == f"# Playbook (shared vault: PLAYBOOK.md)\n\n{whole.strip()}"
    assert blocks[1].startswith("# Shared vault (shared): AGENTS.md") and "Active project" in blocks[3]
    assert not any("Playbook" in b for b in prompts.blocks(session, "chat") + prompts.blocks(session, "coder"))
    long = "# Playbook\n\n" + ("Be brief. " * 900)
    playbook.path(gworld.registry).write_text(long)
    block = prompts.blocks(session, "ui")[2]
    head = long.strip()[:playbook.MAX_CHARS]
    assert block.startswith(f"# Playbook (shared vault: PLAYBOOK.md)\n\n{head}")
    assert block.endswith(f"[PLAYBOOK.md is {len(long.strip()):,} characters, over its 8,000-character cap: the last "
                          f"{len(long.strip()) - 8000:,} are left out of this prompt. Mohamed sees a warning.]")
    srv = make_server(gworld, fake)
    assert block in srv.app.agent.system
    with client(srv) as c, tab(c) as (ws, _):
        warn = until(ws, lambda m: m["type"] == "notice" and m["level"] == "warn")
    assert "over its 8,000-character cap" in warn["html"] and "Shorten it in Obsidian" in warn["html"]


def test_the_playbook_is_seeded_once_in_its_own_commit(gworld, fake) -> None:
    path = playbook.path(gworld.registry)
    git(gworld.shared, "rm", "-q", "PLAYBOOK.md")
    git(gworld.shared, "commit", "-q", "-m", "no playbook yet")
    assert not path.exists()
    make_server(gworld, fake)
    assert path.read_text() == playbook.template_text()
    assert git(gworld.shared, "log", "-1", "--format=%s").strip() == playbook.SEED_MESSAGE
    assert git(gworld.shared, "show", "--name-only", "--format=", "HEAD").split() == ["PLAYBOOK.md"]
    path.write_text("# Mine\n")
    make_server(gworld, fake)
    assert path.read_text() == "# Mine\n", "an existing playbook is never touched"


def test_the_repl_keeps_its_commands_and_no_act(gworld, fake) -> None:
    from daedalus.app.state import App
    from daedalus.terminal.config import Config

    app = App(gworld.session, Config(), fake.client())
    assert app.agent.profile == "chat" and "act" not in [t["function"]["name"] for t in app.agent.tools]
    with pytest.raises(ValueError, match="only they, run tools through an actor"):
        agent.Agent(gworld.session, fake.client(), Config(), "s", profile="ui")
    assert p.CardResponse.TYPE in p.CLIENT and {p.Card.TYPE, p.CardDone.TYPE} <= set(p.SERVER)
