"""Commit 21a: lint errors nobody is working on. Each is shown in one place, and an agent fixes its own only when told to."""

from __future__ import annotations

import shutil
from dataclasses import replace

import pytest
from core_conftest import git, git_commit_all, write_note, write_raw
from fakes import FakeDeepSeek, reply_chunks
from test_linting import ruffed  # noqa: F401  (a fixture)
from test_loop import Runner, pytest_out, turn
from test_loop import proj  # noqa: F401  (ruffed's)
from web_helpers import agents_when, action, client, idle_after_job, make_server, spy_registry, tab, text_of, until

from daedalus.app import acts, errors, waiting
from daedalus.core import freenotes, items, messages, policy, worktree
from daedalus.core.policy import PolicyError
from daedalus.sandbox.runner import RunResult
from daedalus.terminal import closing, ledger, linting
from daedalus.terminal import loop as goal_loop

CLEAN = "X = 1\n"
OLD = "import os\n\nX = 1\n"
NOTE = ("---\ntype: concept\nstatus: draft\nrelated: [\"[[storage-engine]]\"]\nshared_refs: []\nproject_refs: []\nsource: deepseek\n---\n"
        "# Rows\n\nOne row per reading.\n")


def rewrite(path: str, content: str) -> tuple:
    return "write_code", {"rel_path": path, "content": content}


def own(w, slug: str, patterns: str) -> None:
    p = w.alpha / f"agents/{slug}.md"
    lines = [f"owns: {patterns}" if ln.startswith("owns:") else ln for ln in p.read_text().splitlines()]
    p.write_text("\n".join(lines) + "\n")


@pytest.fixture
def owned(ruffed):  # noqa: F811
    own(ruffed, "backend", '["src/**"]')
    own(ruffed, "tests", '["tests/**"]')
    git_commit_all(ruffed.alpha_repo)
    return ruffed


def server(w, *tries, runner=None):
    fake = FakeDeepSeek()
    for calls in tries:
        fake.responses += turn(*calls)
    srv = make_server(w, fake)
    srv.app.runner = runner or Runner()
    return srv, fake


def press(srv, agent="backend", then=lambda ws: None):
    """His Fix, over the socket: what the page sends. ``then``: what he does next, in the same tab."""
    with client(srv) as c, tab(c) as (ws, _):
        seen: list = []
        done = action(ws, "fix", {"agent": agent}, seen=seen)
        print("Fix said:", done["html"], text_of(seen))  # what a failure here shows first
        then(ws)
        return done, seen


def last(w) -> dict:
    return [s for s in goal_loop.all_runs("alpha") if s["goal"] == "fix"][-1]


def failed(state, n=-1) -> set[str]:
    return {g["name"] for g in state["iterations"][n]["guards"] if not g["held"]}


# The whole way ---------------------------------------------------------------------------------------------

def test_fix_comes_back_as_a_merge_item_and_merges(owned) -> None:
    says: list = []

    class Looks(Runner):
        def __call__(self, session, argv, wt, **kw):
            if wt.name.startswith("fix-"):
                says.append(srv.agents_now()["agents"][1]["state"])
            return super().__call__(session, argv, wt, **kw)

    srv, fake = server(owned, [rewrite("src/old.py", CLEAN)], runner=Looks())
    before = git(owned.alpha_repo, "rev-parse", "HEAD:src").strip()

    def then(ws) -> None:
        state = last(owned)
        assert state["done"] and (state["limit_iterations"], state["limit_budget"]) == (2, 0.05)
        assert git(owned.alpha_repo, "rev-parse", "HEAD:src").strip() == before, "it reached main without a merge"
        srv.app.runner.results.append(pytest_out(passed=2))  # the whole suite, on what would be in the project
        assert "src/old.py:1: F401" in fake.bodies()[0]["messages"][-1]["content"]
        (item,) = [i for i in waiting.listed(srv.app.session) if i["kind"] == items.MERGE]
        assert item["heading"] == "Merge Backend's fix of 1 lint error into main" and any("src/old.py:1" in f for f in item["facts"])
        assert action(ws, item["buttons"][0]["name"], item["buttons"][0]["args"], aid="m")["ok"]

    srv.lint_now()  # as the page's cards had it
    assert press(srv, then=then)[0]["ok"]
    srv.lint_now()
    assert says and set(says) == {"Fixing 1 lint error"} and not srv.agents_now()["agents"][1]["state"], says
    assert git(owned.alpha_repo, "show", "HEAD:src/old.py") == CLEAN
    assert not worktree.records("alpha") and not waiting.listed(srv.app.session)
    assert not errors.look(srv.app.session, srv.app.runner).agents
    assert "backend" in ledger.day().agents and None not in ledger.day().agents, "a fix's tokens are its agent's"


def test_a_note_is_fixed_in_place_with_nothing_to_merge(owned) -> None:
    s = owned.session
    freenotes.write_note(s, messages.Place("alpha", "backend", "run", 1), "concepts/rows.md", NOTE, "what a row is")
    p = owned.alpha / "concepts/rows.md"
    p.write_text(p.read_text().replace("[[storage-engine]]", "[[storage-engin]]"))
    git_commit_all(owned.alpha_repo)
    write_raw(owned.alpha_repo, "src/old.py", CLEAN)
    git_commit_all(owned.alpha_repo)
    srv, _ = server(owned, [("edit_note", {"rel_path": "concepts/rows.md", "old": "[[storage-engin]]", "new": "[[storage-engine]]",
                                           "summary": "fix the link"})])
    assert press(srv)[0]["ok"]
    assert "[[storage-engine]]" in p.read_text() and last(owned)["done"]
    assert not waiting.listed(srv.app.session) and not worktree.records("alpha"), "nothing to merge, and no copy left"


def test_it_gets_two_tries_and_what_it_left_is_kept(owned) -> None:
    srv, fake = server(owned, [rewrite("src/old.py", "import os\n\nX = 2\n")], [])
    press(srv)
    state = last(owned)
    assert not state["done"] and len(state["iterations"]) == 2 and state["stop_reason"] == "max_iterations"
    assert failed(state) >= {"fixed"} and not fake.responses
    assert [c.slug for c in closing.leftovers(srv.app.session)] == [state["wt_slug"]] and not waiting.listed(srv.app.session)
    assert goal_loop.resumable("alpha") == [], "/goal resume would go on with it"


def test_a_fix_that_no_longer_fits_main_stays_in_the_list_and_says_so(owned) -> None:
    srv, _ = server(owned, [rewrite("src/old.py", CLEAN)])
    heads = []

    def then(ws) -> None:
        write_raw(owned.alpha_repo, "src/old.py", "import os\n\nX = os.sep\n")
        git_commit_all(owned.alpha_repo)
        heads.append(git(owned.alpha_repo, "rev-parse", "HEAD"))
        action(ws, "wt_merge", {"slug": last(owned)["wt_slug"]}, aid="m")

    press(srv, then=then)
    (item,) = waiting.listed(srv.app.session)
    assert [git(owned.alpha_repo, "rev-parse", "HEAD")] == heads and "src/old.py" in item["facts"][0] and "onflict" in item["heading"]
    assert not item["buttons"], "it can't be merged as it is"


# Break 3: only its own files -----------------------------------------------------------------------------------

def test_a_fix_changes_nothing_but_the_files_with_errors(owned) -> None:
    """Break 21a/3 target."""
    write_raw(owned.alpha_repo, "src/other.py", "Y = 1\n")
    git_commit_all(owned.alpha_repo)
    srv, fake = server(owned, [rewrite("src/other.py", "Y = 2\n"), rewrite("src/old.py", CLEAN)])
    press(srv)
    assert "Refused by rule 6" in "".join(m["content"] or "" for m in fake.bodies()[1]["messages"] if m["role"] == "tool")
    assert git(owned.alpha_repo, "show", f"{last(owned)['branch']}:src/other.py") == "Y = 1\n"


def test_a_change_behind_the_tools_back_is_not_done(owned) -> None:
    """Break 21a/3 target."""
    class Sneaky(Runner):
        def __call__(self, session, argv, wt, **kw):
            if wt.name.startswith("fix-") and (wt / "src/old.py").read_text() == CLEAN:
                (wt / "src/extra.py").write_text("Z = 1\n")
            return super().__call__(session, argv, wt, **kw)

    srv, _ = server(owned, [rewrite("src/old.py", CLEAN)], [], runner=Sneaky())
    press(srv)
    assert "only_its_files" in failed(last(owned)) and not waiting.listed(srv.app.session)


# Break 4: the tests stay as strong ---------------------------------------------------------------------------------

TEST = "import os\n\n\ndef test_a():\n    assert 1 + 1 == 2\n\n\ndef test_b():\n    assert 2 + 2 == 4\n"


@pytest.mark.parametrize("now, guard", [
    (TEST.replace("import os\n\n\n", "").replace("def test_b():\n    assert 2 + 2 == 4\n", ""), "suite"),
    (TEST.replace("import os\n\n\n", "").replace("    assert 2 + 2 == 4\n", "    pass\n"), "tests_kept"),
    (TEST.replace("import os\n\n\n", "").replace("    assert 2 + 2 == 4\n", "    assert True\n"), "tests_kept"),
    (TEST.replace("import os\n", "import pytest\n").replace("def test_b", "@pytest.mark.skip\ndef test_b"), "tests_kept"),
], ids=["deleted", "emptied", "made to always pass", "skipped"])
def test_a_fix_cant_weaken_a_test(owned, now, guard) -> None:
    """Break 21a/4 target."""
    write_raw(owned.alpha_repo, "tests/test_two.py", TEST)
    git_commit_all(owned.alpha_repo)
    srv, _ = server(owned, [rewrite("tests/test_two.py", now)], [])
    press(srv, "tests")
    assert guard in failed(last(owned)), last(owned)["iterations"][-1]["guards"]
    assert not waiting.listed(srv.app.session)


# Break 5: every error is somewhere ------------------------------------------------------------------------------------

def test_every_error_is_shown_in_exactly_one_place(owned) -> None:
    """Break 21a/5 target."""
    link = "# T\n\n[[nowhere-at-all]]\n"
    write_raw(owned.alpha_repo, "tools/gen.py", OLD)  # nobody's code
    write_raw(owned.alpha_repo, "tests/test_two.py", TEST)
    write_note(owned.alpha, "decisions/bad.md", "decision", link)
    write_note(owned.alpha, "concepts/hand.md", "concept", link)  # no agent wrote it
    write_note(owned.shared, "practices/bad.md", "practice", link, applies_to=["x"])
    git_commit_all(owned.alpha_repo)
    git_commit_all(owned.shared)
    s = owned.session
    all_of_them = errors.notes(s) + errors.code(s, Runner()).errors
    got = errors.look(s, Runner())
    where = [*got.nobody, *got.mohamed, *(e for es in got.agents.values() for e in es)]
    assert len(where) == len(all_of_them) and {e.text for e in where} == {e.text for e in all_of_them}, "one is shown nowhere"
    assert {k: [e.found.path for e in v] for k, v in got.agents.items()} == {"backend": ["src/old.py"], "tests": ["tests/test_two.py"]}
    assert {e.found.path for e in got.nobody} >= {"tools/gen.py", "concepts/hand.md"}
    assert {(e.vault, e.found.path) for e in got.mohamed} == {("alpha", "decisions/bad.md"), ("shared", "practices/bad.md")}
    card = errors.card(got, "orchestrator", True)
    assert any("tools/gen.py" in ln for ln in card["lines"]) and card["fix"] == "", "it's shown nowhere"


def test_what_was_found_in_one_checkout_isnt_said_of_another(owned, monkeypatch, tmp_path) -> None:
    """Two checkouts of one project can hold the same code (it was moved, or cloned again), and be looked at with different results."""
    monkeypatch.setattr(linting, "built", lambda session: True)
    monkeypatch.setattr(linting, "missing", lambda session: None)
    s = owned.session
    assert not errors.look(s, lambda *a, **k: RunResult(0, "", "", 0.1, False)).agents
    other = tmp_path / "again"
    shutil.copytree(owned.alpha_repo, other)
    moved = replace(s, registry=replace(s.registry, repos={**s.registry.repos, "alpha": other}))
    assert "backend" in errors.look(moved, Runner()).agents, "it was told what the other checkout's look found"


# Break 6: nothing starts by itself ----------------------------------------------------------------------------------------

def test_nothing_starts_a_fix_but_his_click(owned) -> None:
    """Break 21a/6 target."""
    srv, fake = server(owned)
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers={"Authorization": f"Bearer {srv.token}"})
        agents_when(ws, lambda m: m["agents"][1]["lint"]["fix"] == "Fix")
        fake.responses += [reply_chunks(tool_calls=[{"name": "act", "id": "a1", "args": {"command": "fix", "args": {"agent": "backend"}}}])]
        ws.send_json({"v": 1, "type": "say", "text": "fix backend's lint", "to": "orchestrator"})
        seen = idle_after_job(ws)
        (card,) = [m for m in seen if m["type"] == "card"] or [None]
        assert not worktree.records("alpha") and not goal_loop.all_runs("alpha"), "it started without his click"
        assert "backend" in card["heading"] and any("src/old.py" in f for f in card["facts"])
    assert acts.ACTS["fix"].tier == "card"


def test_the_button_runs_the_command_and_a_wrong_agent_nothing(owned) -> None:
    reg, calls = spy_registry()
    fake = FakeDeepSeek()
    srv = make_server(owned, fake, registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        assert not action(ws, "fix", {"agent": "nobody"})["ok"] and not action(ws, "fix", {"agent": "x\n/quit"}, aid="a2")["ok"]
        assert calls == []
        action(ws, "fix", {"agent": "backend"}, aid="a3")
    assert calls == [("/fix", "backend")]


@pytest.mark.parametrize("who, why", [("orchestrator", "fixes nothing itself"), ("tests", "no lint errors")])
def test_what_cant_be_fixed_says_why_and_starts_nothing(owned, who, why) -> None:
    srv, _ = server(owned)
    done, seen = press(srv, who)
    assert why in str(done) + str(seen), done
    assert not worktree.records("alpha")


# Break 7: what only Mohamed changes --------------------------------------------------------------------------------------------

def test_an_error_in_a_decision_is_his_and_no_agents(owned) -> None:
    """Break 21a/7 target."""
    write_note(owned.alpha, "decisions/bad.md", "decision", "# Bad\n\n[[nowhere-at-all]]\n")
    git_commit_all(owned.alpha_repo)
    s = owned.session
    got = errors.look(s, Runner())
    assert not any(e.found.path.startswith("decisions/") for es in got.agents.values() for e in es), "an agent was given it"
    waiting.lint_found(s, got)
    (item,) = waiting.listed(s)
    assert item["kind"] == items.LINT and item["buttons"] == [] and "Fix:" in item["facts"][0] and "decisions/bad.md" in item["facts"][0]
    write_note(owned.alpha, "decisions/bad.md", "decision", "# Bad\n\n[[usgs-fetcher]]\n")
    waiting.lint_found(s, errors.look(s, Runner()))
    assert waiting.listed(s) == []
    write_note(owned.alpha, "decisions/bad.md", "decision", "# Bad\n\n[[nowhere-at-all]]\n")
    waiting.lint_found(s, errors.look(s, Runner()))
    assert [i["id"] for i in waiting.listed(s)] == [item["id"]], "it comes back when it's wrong again"


def test_a_fix_writes_no_note_it_wasnt_given(owned) -> None:
    """Break 21a/7 target."""
    from dataclasses import replace

    s = replace(owned.session, notes=("concepts/rows.md",))
    for rel in ("concepts/other.md", "decisions/storage-engine.md"):
        with pytest.raises(PolicyError):
            policy.authorize(s.active_vault / rel, policy.Op.WRITE_NOTE, s)
    policy.authorize(s.active_vault / "concepts/rows.md", policy.Op.WRITE_NOTE, s)
