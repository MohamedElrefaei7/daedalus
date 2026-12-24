"""Commit 14b A2: declining is always the safe choice.

The browser's idle shutdown and its ``cancel`` both decline an open prompt (the front end raises EOFError, as the
REPL does at end of input), so every prompt's decline must be the answer that changes nothing. Every ``confirm``
site in the source (``ask_line`` or a front end's ``confirm``) is found by scanning the code, and each one has a
row below: what declining there means, and a scenario that declines at exactly that prompt and checks that nothing
changed. A new prompt without a row fails ``test_every_confirm_site_has_a_row``.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))

from core_conftest import git, head  # noqa: E402
from fakes import reply_chunks  # noqa: E402
from test_baselines import NEW_TASK, real_test  # noqa: E402
from test_coder import calls  # noqa: E402
from test_coder import make_repl as coder_repl  # noqa: E402
from test_coder import runs  # noqa: E402, F401  (a fixture)
from test_context_repl import claude_read  # noqa: E402
from test_context_repl import make_repl as context_repl  # noqa: E402
from test_context_repl import setup as context_setup  # noqa: E402
from test_loop import ASK, Runner, plain, proj, pytest_out, turn  # noqa: E402, F401  (proj is a fixture)
from test_planrun import RED, make_plan, red_task, task  # noqa: E402
from test_plans import BODY, good, plan_world  # noqa: E402
from test_run_integrity import CONFTEST, PASSES, _stopped_with_a_commit, claim, claim_turn, repl_for  # noqa: E402

from daedalus.core import context, planruns, plans, queue, tools, worktree  # noqa: E402
from daedalus.terminal import loop  # noqa: E402

SRC = Path(__file__).parents[2] / "src" / "daedalus"
PLUMBING = {"app/state.py:App.ask_line#1"}  # ask_line itself: it hands every prompt to the front end


class Decline:
    """A REPL reader: answers from a script, and declines (EOFError, what cancel and idle shutdown do) at the first
    prompt containing ``at``."""

    def __init__(self, at: str, *lines: str) -> None:
        self.at, self.lines, self.prompts, self.declined = at, list(lines), [], False

    def __call__(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        if not self.declined and self.at in prompt:
            self.declined = True
            raise EOFError
        if not self.lines:
            raise EOFError
        return self.lines.pop(0)


def confirm_sites() -> list[str]:
    """Every call of ``ask_line`` or ``confirm`` in the package: ``<file>:<Class.function>#<n>``."""
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))

        def walk(node: ast.AST, scope: tuple[str, ...]) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    walk(child, (*scope, child.name))
                    continue
                if isinstance(child, ast.Call):
                    f = child.func
                    name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
                    if name in ("ask_line", "confirm"):
                        qual = ".".join(scope) or "<module>"
                        n = sum(1 for s in found if s.startswith(f"{rel}:{qual}#")) + 1
                        found.append(f"{rel}:{qual}#{n}")
                walk(child, scope)

        walk(tree, ())
    return [s for s in found if s not in PLUMBING]


# The scenarios: decline at one prompt, then check nothing changed -----------------------------------

def _coding_world(request, decline_at: str, *after_off: str):
    w, fake = request.getfixturevalue("gworld"), request.getfixturevalue("fake")
    request.getfixturevalue("runs")
    request.getfixturevalue("monkeypatch").setattr(worktree, "WORKTREE_ROOT", w.root / "worktrees")
    repl, buf = coder_repl(w, fake)
    fake.responses += [calls(("write_code", {"rel_path": "wip.py", "content": "x = 1\n"})), reply_chunks("ok"),
                       reply_chunks("Add wip")]  # the last: the one-shot commit message
    base = head(w.alpha_repo)
    script = Decline(decline_at, "/wt new hello", "/code hello", "start something", "/code off", *after_off)
    repl.run(script)
    assert script.declined, f"never asked {decline_at!r}: {script.prompts}"
    wt = Path(worktree.get("alpha", "hello").path)
    assert head(wt) == base, "nothing committed"
    assert git(wt, "status", "--porcelain").strip() == "?? wip.py", "the change is left in the worktree"
    assert "Left them uncommitted in the worktree" in buf.getvalue()


def decline_commit(request):
    _coding_world(request, "commit them to")


def decline_commit_message(request):
    _coding_world(request, "message [", "y")


def _review(request, decline_at: str, *lines: str):
    w, fake = request.getfixturevalue("gworld"), request.getfixturevalue("fake")
    p = tools.propose_note(w.session, "alpha", "inbox/idea.md", "# An idea\n\nPlain text.\n", "deepseek", "an idea")
    repl, _ = context_repl(w, fake)
    script = repl.read_line = Decline(decline_at, *lines)
    repl.review([p.id])
    assert script.declined
    assert queue.get(p.id).status == "pending"


def decline_review(request):
    _review(request, "[a]pprove")


def decline_review_reason(request):
    _review(request, "reason: ", "r")


def decline_merge(request):
    w, fake = request.getfixturevalue("proj"), request.getfixturevalue("fake")
    run = _stopped_with_a_commit(w, fake)
    before = head(w.alpha_repo)
    repl, buf = repl_for(w, fake)
    script = Decline("Merge an unfinished plan run?", f"/wt merge {run.wt_slug}")
    repl.run(script)
    assert script.declined
    assert head(w.alpha_repo) == before and not planruns.get(run.id).closed
    assert "not merged; agent/plan-mathx-v1 and the run are as they were." in buf.getvalue()


def _run_to_checkin(request, decline_at: str, *after: str, satisfied: bool = False):
    w, fake = request.getfixturevalue("proj"), request.getfixturevalue("fake")
    if satisfied:
        make_plan(w, task("t1", **NEW_TASK))
        fake.responses += [*claim_turn(real_test("def test_new():\n    pass\n"), claim())]
        runner = Runner(PASSES, pytest_out(passed=3), cf=lambda tmp: PASSES)
    else:
        make_plan(w, task("t1", max_iterations=2))
        fake.responses += [*turn(CONFTEST, done="tweaked conftest")]
        runner = Runner(RED, RED, RED)
    fake.responses += [*turn(done="must not run")]  # reached only if a decline wrongly carried on
    repl, _ = repl_for(w, fake, runner)
    script = Decline(decline_at, "/run mathx", *after)
    repl.run(script)
    assert script.declined, script.prompts
    t1 = planruns.task(planruns.latest("alpha").id, "t1")
    assert (t1.status, t1.stop_reason, t1.iterations) == ("stopped", "checkin", 1), t1.text
    assert t1.satisfied_sha is None, "never accepted as satisfied"
    assert len(fake.responses) == 1, "no further model call"
    assert not loop.load_state(t1.run_id).get("redirect"), "no guidance stored"


def decline_satisfied(request):
    _run_to_checkin(request, "[a]ccept as satisfied", satisfied=True)


def decline_red_passes(request):
    """Commit 18b: a red task whose new test already passes."""
    w, fake = request.getfixturevalue("proj"), request.getfixturevalue("fake")
    make_plan(w, red_task(), task("t2", protected=["tests/test_new.py"]))
    fake.responses += [*turn(real_test("def test_new():\n    pass\n")), *turn(done="must not run")]
    repl, _ = repl_for(w, fake, Runner(PASSES, pytest_out(passed=3), cf=lambda tmp: PASSES))
    script = Decline("[a]ccept as satisfied, [r]edirect", "/run mathx")
    repl.run(script)
    assert script.declined, script.prompts
    t1 = planruns.task(planruns.latest("alpha").id, "t1")
    assert (t1.status, t1.stop_reason, t1.satisfied_sha) == ("stopped", "checkin", None), t1.text
    assert len(fake.responses) == 1, "no further model call"


def decline_checkin(request):
    _run_to_checkin(request, "[c]ontinue, [r]edirect, or [s]top?")


def decline_guidance(request):
    _run_to_checkin(request, "guidance for the next iteration", "r")


def _agents_question(request, *lines: str):
    """Commit 18c: an agent's question, asked while the others go on (a front end that shows several)."""
    from contextlib import nullcontext

    from daedalus.app.state import TaskView
    from daedalus.core import accept

    w, fake = request.getfixturevalue("proj"), request.getfixturevalue("fake")
    p = accept.ask_user(plain(w), "deepseek", **ASK)
    repl, _ = repl_for(w, fake)
    before = w.snapshot()
    script = repl.read_line = Decline("your answer" if lines else p.question, *lines)
    assert TaskView(repl, "backend", "t1", nullcontext).question(accept.question(p.proposal.id)) is None
    assert script.declined
    assert queue.get(p.proposal.id).status == "pending" and w.snapshot() == before


def decline_question(request):
    _agents_question(request)


def decline_own_answer(request):
    _agents_question(request, "own")


def decline_adopt(request):
    w, fake = request.getfixturevalue("gworld"), request.getfixturevalue("fake")
    context_setup(w)
    claude_read(w, [("code", "src/app/main.py", False, "why", 26),
                    ("note", "alpha:decisions/storage-engine.md", False, "why", 20)])
    repl, buf = context_repl(w, fake)
    script = repl.read_line = Decline("context set? [y/n]")
    repl.command("/context adopt")
    assert script.declined
    assert context.active("alpha").entries == ()
    out = buf.getvalue()
    assert "left out src/app/main.py" in out and "left out alpha:decisions/storage-engine.md" in out


def decline_approve(request):
    w, fake = request.getfixturevalue("gworld"), request.getfixturevalue("fake")
    plan_world(w)
    v1 = plans.submit(w.session, "claude", "mathx", good(), BODY, session_cap_usd=1.0).proposal
    before = w.snapshot()
    repl, buf = context_repl(w, fake)
    script = repl.read_line = Decline("new decision")
    repl.command(f"/approve {v1.id}")
    assert script.declined
    assert queue.get(v1.id).status == "pending"
    after = w.snapshot()
    assert after["digests"] == before["digests"] and after["heads"] == before["heads"]
    assert f"not approved; {v1.id} stays pending. Nothing was written." in buf.getvalue()


# ★ The table: every confirm site, what declining it means, and the scenario that proves it.
TABLE: dict[str, tuple[str, object]] = {
    "app/state.py:App.leave_coding#1": ("commit the worktree's changes? → no: left uncommitted", decline_commit),
    "app/state.py:App.leave_coding#2": ("the commit message → nothing committed (Enter takes the default)",
                                        decline_commit_message),
    "app/state.py:App.review#1": ("approve, reject or skip a proposal → it and the rest stay pending",
                                  decline_review),
    "app/state.py:App.review#2": ("the rejection's reason → not rejected; it stays pending", decline_review_reason),
    "app/state.py:App.merge_worktree#1": ("merge an unfinished plan run → no: not merged, the run stays open",
                                          decline_merge),
    "app/state.py:LoopView.satisfied#2": ("a satisfied check-in → stop, held; resume asks again; never accept",
                                          decline_satisfied),
    "app/state.py:LoopView.satisfied#1": ("a red task's new test already passes → stop, held; never accept",
                                          decline_red_passes),
    "app/state.py:LoopView.checkin#1": ("a check-in (scheduled or config) → stop, held; resume asks again (config)",
                                        decline_checkin),
    "app/state.py:LoopView.guidance#1": ("a redirect's guidance → stop (held at the check-in), no guidance stored",
                                        decline_guidance),
    "app/state.py:TaskView.question#1": ("an agent's question → still open, its task waits, resumable",
                                         decline_question),
    "app/state.py:TaskView.question#2": ("the answer in his own words → the question is still open",
                                         decline_own_answer),
    "app/commands.py:context_adopt#1": ("/context adopt → no, for this path and every remaining one",
                                        decline_adopt),
    "app/commands.py:approve_plan#1": ("approve a plan / accept its new decisions → no: nothing written",
                                       decline_approve),
}


def test_every_confirm_site_has_a_row() -> None:
    """Bite target: a new prompt without a row here fails, so the table can't go stale."""
    sites = confirm_sites()
    assert sites, "the scan found no prompts at all"
    assert sorted(sites) == sorted(TABLE), (
        f"prompts without a row: {sorted(set(sites) - set(TABLE))}; rows without a prompt: "
        f"{sorted(set(TABLE) - set(sites))}")


@pytest.mark.parametrize("site", list(TABLE))
def test_declining_changes_nothing(site, request) -> None:
    _meaning, scenario = TABLE[site]
    scenario(request)  # type: ignore[operator]
