"""Roles (commit 18b): an agent is a note only Mohamed writes, and a plan gives its tasks to them."""

from __future__ import annotations

import re

import pytest
from conftest import git, git_commit_all, head, own, write_raw
from test_plans import BODY, CAP, edit, only_error, pw, submit_errors  # noqa: F401  (pw is a fixture)

from daedalus.core import accept, plans, policy, queue, roles, tools
from daedalus.core.apply import apply
from daedalus.core.errors import ProposalError
from daedalus.core.policy import Op, PolicyError, authorize

HOW = "## How this agent works\n\n"


def role_note(w, slug: str, how: str = "Write docs.", **fm) -> str:
    keys = {"type": "agent", "status": "active", "name": slug.title(), "specialty": f"the {slug}", "owns": '["docs/**"]',
            "can_run": "[]", "created": "2026-12-24", "source": "human", "related": "[]", **fm}
    text = "---\n" + "".join(f"{k}: {v}\n" for k, v in keys.items()) + f"---\n\n# {slug}\n\n{HOW}{how}\n\n## Hand-offs\n"
    write_raw(w.alpha, f"agents/{slug}.md", text)
    return text


# The notes --------------------------------------------------------------------------------------------

def test_a_new_project_has_three_and_the_orchestrator_is_first(gworld) -> None:
    found = roles.load(gworld.session)
    assert [r.slug for r in found] == ["orchestrator", "backend", "tests"]
    assert all(r.active for r in found), [(r.slug, r.problems) for r in found]
    assert found[0].owns == () and set(roles.workers(gworld.session)) == {"backend", "tests"}


def test_a_role_is_only_a_note(gworld) -> None:
    """Break 7 target: a note is all it takes to add one, change one, or take one away."""
    role_note(gworld, "docs")
    assert roles.get(gworld.session, "docs").owns == ("docs/**",)
    assert "docs" in [r["agent"] for r in roles.summary(gworld.session)]
    role_note(gworld, "docs", status="paused")
    assert str(roles.why_not(gworld.session, "docs")).startswith("docs is paused; the agents that can take work: backend, tests")
    (gworld.alpha / "agents/docs.md").unlink()
    with pytest.raises(roles.RoleError, match="there's no agent 'docs'"):
        roles.get(gworld.session, "docs")


def test_a_long_body_is_refused_whole(gworld) -> None:
    """Break 8 target: exactly at the limit is fine; one more and the note is invalid. Nothing is ever cut."""
    role_note(gworld, "docs", how="x" * roles.HOW_MAX)
    assert roles.get(gworld.session, "docs").how == "x" * roles.HOW_MAX
    role_note(gworld, "docs", how="x" * (roles.HOW_MAX + 1))
    (r,) = [r for r in roles.load(gworld.session) if r.slug == "docs"]
    assert not r.active and "is 4,001 characters, and the limit is 4,000" in "; ".join(r.problems)
    with pytest.raises(roles.RoleError, match="note is invalid"):
        roles.get(gworld.session, "docs")


@pytest.mark.parametrize("fm, words", [
    ({"owns": '["/etc/**"]'}, "inside the project"), ({"owns": '["../x/**"]'}, "inside the project"),
    ({"owns": '["README.md, docs/**"]'}, "several in one"), ({"owns": '["docs/{a,b}/**"]'}, "several in one"),
    ({"owns": '["docs/[ab].md"]'}, "only *, ** and ?"), ({"owns": '["./docs/**"]'}, "write it as docs/**"),
    ({"owns": '["vault/**"]'}, "no agent writes code there"), ({"owns": '["src/.git/*"]'}, "no agent writes code there"),
    ({"owns": "[]"}, "owns is empty"), ({"owns": "src"}, "must be a YAML list"),
    ({"can_run": '["rm"]'}, "daedalus.toml doesn't allow"), ({"status": "accepted"}, "expected one of"),
    ({"source": "deepseek"}, "expected one of"), ({"name": '""'}, "name is empty")])
def test_an_invalid_note_says_why_and_does_no_work(gworld, fm, words) -> None:
    write_raw(gworld.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest", "ruff"]\n')
    role_note(gworld, "docs", **fm)
    (r,) = [r for r in roles.load(gworld.session) if r.slug == "docs"]
    assert not r.active and words in "; ".join(r.problems), r.problems
    assert "docs" not in roles.workers(gworld.session)


def test_the_orchestrator_must_be_there_and_owns_nothing(gworld) -> None:
    own(gworld, "orchestrator", ["src/**"])
    assert "owns no files" in roles.load(gworld.session)[0].problems[0]
    (gworld.alpha / "agents/orchestrator.md").unlink()
    first = roles.load(gworld.session)[0]
    assert (first.slug, first.problems) == ("orchestrator", ("agents/orchestrator.md is missing",))
    assert "hands work out" in roles.why_not(gworld.session, "orchestrator")


# Only Mohamed changes one ----------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["agents/backend.md", "agents/new.md", "Agents/backend.md", "agents/sub/x.md"])
@pytest.mark.parametrize("source", ["deepseek", "claude"])
def test_no_proposal_reaches_agents(gworld, path, source) -> None:
    """Break 1 target, when it's proposed."""
    before, waiting = gworld.snapshot(), queue.statuses()
    text = (gworld.alpha / "agents/backend.md").read_text().replace("src/**", "**")
    with pytest.raises((PolicyError, ProposalError)):
        tools.propose_note(gworld.session, "alpha", path, text, source, "more files for me")
    if (gworld.alpha / path).exists():
        with pytest.raises(PolicyError, match="roles are Mohamed's"):
            tools.propose_edit(gworld.session, "alpha", path, text, source, "more files for me")
    assert gworld.snapshot() == before and queue.statuses() == waiting


def test_a_queue_row_for_agents_is_refused_at_apply(gworld) -> None:
    """Break 1 target, when it's applied: the row was put there some other way."""
    note = gworld.alpha / "agents/backend.md"
    text = note.read_text()
    import hashlib
    row = queue.insert(vault="alpha", rel_path="agents/backend.md", kind="edit", content=text.replace("src/**", "**"),
                       source="deepseek", summary="x", base_sha256=hashlib.sha256(text.encode()).hexdigest(),
                       base_content=text)
    with pytest.raises(PolicyError, match="roles are Mohamed's"):
        apply(gworld.session, row.id)
    assert note.read_text() == text and queue.get(row.id).status == "pending"


def test_every_op_but_reading_and_adding_is_refused(gworld) -> None:
    note, new = gworld.alpha / "agents/backend.md", gworld.alpha / "agents/new.md"
    for op in Op:
        for path in (note, new):
            if op is Op.READ or (op is Op.CREATE_ROLE and path is new) or (op is Op.SET_OWNS and path is note):  # both his
                authorize(path, op, gworld.session)
            else:
                with pytest.raises(PolicyError):
                    authorize(path, op, gworld.session)
    with pytest.raises(PolicyError):
        authorize(gworld.alpha / "decisions/x.md", Op.CREATE_ROLE, gworld.session)


def test_a_draft_that_says_its_an_agent_is_refused_and_never_promoted(gworld) -> None:
    text = (gworld.alpha / "agents/backend.md").read_text()
    with pytest.raises(ProposalError, match="roles are Mohamed's"):
        tools.propose_note(gworld.session, "alpha", "inbox/backend2.md", text, "human", "an agent")
    write_raw(gworld.alpha, "inbox/docs.md", text)
    with pytest.raises(ProposalError):
        accept.promote(gworld.session, "inbox/docs.md")


def test_adding_an_agent_makes_one_committed_note_with_what_he_entered(gworld) -> None:
    git(gworld.alpha_repo, "commit", "-q", "--allow-empty", "-m", "x")
    before = head(gworld.alpha_repo)
    entered = ("Docs writer", 'Guides: "how" and why', ["docs/**", "README.md"], ["pytest"])
    assert roles.create(gworld.session, "docs-writer", *entered) == "agents/docs-writer.md"
    assert git(gworld.alpha_repo, "diff", "--name-only", before, "HEAD").split() == ["vault/agents/docs-writer.md"]
    (r,) = [r for r in roles.load(gworld.session) if r.slug == "docs-writer"]
    assert (r.name, r.specialty, list(r.owns), [*r.can_run, *r.missing]) == entered and r.active and r.how
    assert "{{" not in (gworld.alpha / "agents/docs-writer.md").read_text()
    for bad in ("docs-writer", "claude", "Bad Name", "../x"):
        with pytest.raises((ProposalError, PolicyError)):
            roles.create(gworld.session, bad, *entered)
    with pytest.raises(roles.RoleError):
        roles.create(gworld.session, "other", "Other", "x", ["../y"])


# What an agent may write and run -----------------------------------------------------------------------------

def test_an_agent_writes_only_its_files_and_runs_only_its_programs(gworld) -> None:
    from dataclasses import replace

    s = replace(gworld.session, worktree=gworld.worktree, writes=("src/a.py", "docs/**"))
    authorize(gworld.worktree / "src/a.py", Op.WRITE_CODE, s)
    authorize(gworld.worktree / "docs/deep/x.md", Op.WRITE_CODE, s)
    with pytest.raises(PolicyError, match=r"src/a.py, docs/\*\*"):
        authorize(gworld.worktree / "src/b.py", Op.WRITE_CODE, s)
    policy.check_role_program(["pytest", "-q"], ("pytest",))
    with pytest.raises(PolicyError, match="ruff"):
        policy.check_role_program(["ruff", "check"], ("pytest",))


# Plans give tasks to them ---------------------------------------------------------------------------------------

def t(tid: str, **kw) -> dict:
    return {"id": tid, "agent": "backend", "after": [], "goal": "green", "summary": f"task {tid}",
            "files": [f"src/{tid}.py"], "red_test": ["tests/test_mathx.py::test_add"],
            "done_when": "pytest -q tests/test_mathx.py", "max_iterations": 2, "budget_usd": 0.1, **kw}


def red(tid: str, **kw) -> dict:
    return t(tid, **{"agent": "tests", "goal": "red", "files": ["tests/test_power.py"],
                     "red_test": ["tests/test_power.py::test_power"], "done_when": "pytest -q tests/test_power.py", **kw})


def with_tasks(*tasks) -> dict:
    return edit(lambda fm: fm.update(tasks=list(tasks)))


def test_the_plan_part_e_asks_for_is_accepted(pw) -> None:  # noqa: F811
    fm = with_tasks(red("t1"), t("t2", after=["t1"], files=["src/power.py"], protected=["tests/test_power.py"],
                                 red_test=["tests/test_power.py::test_power"], done_when="pytest -q tests/test_power.py"),
                    t("t3", files=["src/mod.py", "tests/test_mod.py"], red_test=["tests/test_mod.py"],
                      done_when="pytest -q tests/test_mod.py"))
    plans.submit(pw.session, "claude", "mathx", fm, BODY, daily_cap=CAP)


@pytest.mark.parametrize("change, words", [
    ({"agent": "docs"}, "there's no agent 'docs'"), ({"agent": "orchestrator"}, "hands work out"),
    ({"after": ["t9"]}, "'t9' isn't a task in this plan"), ({"after": ["t1"]}, "t1 waits for itself"),
    ({"goal": "blue"}, "tasks[t1].goal"), ({"after": "t2"}, "must be a list of the task ids")])
def test_role_keys_are_checked(pw, change, words) -> None:  # noqa: F811
    assert words in only_error(pw, with_tasks(t("t1", **change), t("t2")))


def test_a_red_task_writes_at_least_one_test_that_fails(pw) -> None:  # noqa: F811
    marked = {"test": "tests/test_power.py::test_power", "expect": "pass", "reason": "it's there already"}
    e = only_error(pw, with_tasks(red("t1", red_test=[marked]), t("t2", after=["t1"], protected=["tests/test_power.py"])))
    assert "every one here is marked expect: pass" in e


def test_a_paused_role_takes_no_task(pw) -> None:  # noqa: F811
    note = pw.alpha / "agents/backend.md"
    note.write_text(note.read_text().replace("status: active", "status: paused"))
    assert "backend is paused" in only_error(pw, with_tasks(t("t1")))


def test_a_file_outside_what_the_role_owns_is_refused(pw) -> None:  # noqa: F811
    """Break 2 target. The one exception is a green task's own red test."""
    e = only_error(pw, with_tasks(t("t1", files=["src/a.py", "docs/a.md"])))
    assert e.startswith("tasks[t1].files: 'docs/a.md' isn't backend's to write (backend owns src/**)")
    e = only_error(pw, with_tasks(t("t1", files=["src/a.py", "tests/test_other.py"])))
    assert "'tests/test_other.py' isn't backend's" in e
    plans.submit(pw.session, "claude", "mathx", with_tasks(t("t1", files=["src/a.py", "tests/test_mathx.py"])), BODY,
                 daily_cap=CAP)


def test_a_program_the_role_cant_run_is_refused(pw) -> None:  # noqa: F811
    e = only_error(pw, with_tasks(red("t1", done_when="ruff check ."),
                                  t("t2", after=["t1"], protected=["tests/test_power.py"])))
    assert e.startswith("tasks[t1].done_when: tests can't run ruff")


def test_two_tasks_that_could_run_at_once_never_share_a_file(pw) -> None:  # noqa: F811
    """Break 3 target, both ways: neither waits for the other, so no; t3 waits for t1 through t2, so yes."""
    shared = {"files": ["src/a.py"]}
    e = only_error(pw, with_tasks(t("t1", **shared), t("t2"), t("t3", after=["t2"], **shared)))
    assert e.startswith("tasks[t3].files: src/a.py is also in t1's files, and the two could run at the same time")
    e = only_error(pw, with_tasks(t("t1", files=["src/pkg/"]), t("t2", files=["src/pkg/deep/a.py"])))
    assert "is also in t1's files" in e, "a folder holds the files below it"
    plans.submit(pw.session, "claude", "mathx", with_tasks(t("t1", **shared), t("t2", after=["t1"]),
                                                             t("t3", after=["t2"], **shared)), BODY, daily_cap=CAP)


def test_a_cycle_is_refused(pw) -> None:  # noqa: F811
    errors = submit_errors(pw, with_tasks(t("t1", after=["t3"]), t("t2", after=["t1"]), t("t3", after=["t2"])))
    assert len(errors) == 3 and all("waits for itself, through" in e for e in errors), errors


def test_a_path_counts_as_created_only_by_a_task_this_one_waits_for(pw) -> None:  # noqa: F811
    maker = t("t1", files=["src/a.py", "tests/test_new.py"], red_test=["tests/test_new.py"],
              done_when="pytest -q tests/test_new.py")
    e = only_error(pw, with_tasks(maker, t("t2", protected=["tests/test_new.py"])))
    assert e.startswith("tasks[t2].protected:") and "no task this one waits for" in e
    plans.submit(pw.session, "claude", "mathx", with_tasks(maker, t("t2", after=["t1"], protected=["tests/test_new.py"])),
                 BODY, daily_cap=CAP)


def test_a_red_task_needs_a_green_one_after_it_that_protects_its_tests(pw) -> None:  # noqa: F811
    """Break 4 target."""
    alone = only_error(pw, with_tasks(red("t1")))
    assert alone.startswith("tasks[t1].goal: nothing makes this red test pass")
    green = t("t2", red_test=["tests/test_mathx.py"])
    for wrong in ({**green, "protected": ["tests/test_mathx.py"], "after": ["t1"]}, {**green, "after": ["t1"]}):
        assert "nothing makes this red test pass" in only_error(pw, with_tasks(red("t1"), wrong))


def test_a_red_task_lists_only_tests(pw) -> None:  # noqa: F811
    own(pw, "tests", ["**"])
    e = only_error(pw, with_tasks(red("t1", files=["tests/test_power.py", "src/power.py"]),
                                  t("t2", after=["t1"], protected=["tests/test_power.py"])))
    assert "a red task writes only tests, and src/power.py isn't a test file" in e


def test_a_green_task_doesnt_wait_on_a_red_test_nobody_has_fixed(pw) -> None:  # noqa: F811
    e = only_error(pw, with_tasks(red("t1"), t("t2", after=["t1"], protected=["tests/test_power.py"]),
                                  t("t3", done_when="pytest -q")))
    assert e.startswith("tasks[t3].done_when:") and "also runs t1's red test" in e


def test_claude_is_told_who_there_is(pw) -> None:  # noqa: F811
    role_note(pw, "docs")
    p = plans.submit(pw.session, "claude", "mathx", with_tasks(t("t1")), BODY, daily_cap=CAP).proposal
    who = {r["agent"]: r for r in plans.status(pw.session, p.id)["agents"]}
    assert set(who) == {"backend", "docs", "tests"} and who["docs"]["owns"] == ["docs/**"]
    assert who["backend"] == {"agent": "backend", "name": "Backend", "specialty": "API and storage", "owns": ["src/**"],
                              "can_run": ["pytest", "ruff"]}


def test_nothing_in_the_code_lists_the_roles() -> None:
    """Break 7's other half: backend is a default and orchestrator is the one Mohamed talks to; no other role is named."""
    from pathlib import Path

    src = Path(roles.__file__).parents[1]
    named = [f"{p.relative_to(src)}: {ln.strip()}" for p in src.rglob("*.py") for ln in p.read_text().splitlines()
             if re.search(r"""["']backend["']""", ln)]
    assert named == ['core/roles.py: DEFAULT = "backend"  # who takes a /goal or /code that names nobody']


def test_only_owns_changes_and_only_for_one_that_exists(gworld) -> None:
    """Commit 22e: his field on the checkup. Every other byte of the note stays."""
    note = gworld.alpha / "agents/backend.md"
    was = note.read_text()
    assert roles.set_owns(gworld.session, "backend", ["app/**", "lib/**"]).owns == ("app/**", "lib/**")
    now = note.read_text()
    assert [ln for ln in now.splitlines() if ln not in was.splitlines()] == ['owns: ["app/**", "lib/**"]']
    assert len(now.splitlines()) == len(was.splitlines())
    block = now.replace('owns: ["app/**", "lib/**"]', "owns:\n  - app/**\n  - lib/**")
    note.write_text(block)
    with pytest.raises(roles.RoleError, match="aren't committed"):  # he's editing it
        roles.set_owns(gworld.session, "backend", ["src/**"])
    git_commit_all(gworld.alpha_repo)
    roles.set_owns(gworld.session, "backend", ["src/**"])
    assert note.read_text() == was, "a list written the way Obsidian writes one is changed whole"
    for slug, owns in (("orchestrator", ["src/**"]), ("nobody", ["src/**"]), ("backend", ["/etc/**"]), ("backend", ["../x"]), ("backend", [])):
        with pytest.raises((roles.RoleError, PolicyError)):
            roles.set_owns(gworld.session, slug, owns)
    assert note.read_text() == was
