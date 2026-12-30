"""A plan about a web page, from its approval to the project (commit 26a), on ``computer``: only the programs and the model are made up."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from computer import RUNS_ONE, computer  # noqa: F401  (a fixture)
from core_conftest import git
from fakes import reply_chunks
from test_loop import UI, plain, proj, turn  # noqa: F401  (a fixture)
from test_planrun import make_plan, runner_for, statuses, task

from daedalus.app import describe, waiting
from daedalus.core import accept, items, messages, plans, versions, worktree
from daedalus.sandbox import packages, runner
from daedalus.terminal import versions as acts

TOML = """[sandbox]
allow = ["pytest", "ruff", "vitest"]
timeout_s = 300

[[check]]
name = "The page's tests"
kind = "test"
run = "vitest run"
"""
PAGE, TEST, REF = "web/clock.js", "web/clock.test.js", "web/clock.test.js::it ticks"
WAITS = 'test("it ticks", () => {}); // needs web/clock.js: tick\n'
VITEST = {"name": "vitest", "for": "A tool for testing the page", "from": "npm"}
CHECK = {"name": "The page's tests", "kind": "test", "run": "vitest run"}
LOCK = {"package.json": '{"devDependencies": {"vitest": "1.0.0"}}\n',
        "package-lock.json": '{"lockfileVersion": 3, "packages": {"": {}, "node_modules/vitest": {"version": "1.0.0", "resolved": "https://registry.npmjs.org/vitest.tgz", "integrity": "sha512-x"}}}\n'}


def put(w, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (w.alpha_repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (w.alpha_repo / rel).write_text(text)
    git(w.alpha_repo, "add", "-A")
    git(w.alpha_repo, "commit", "-q", "-m", "web")


@pytest.fixture
def web(proj, computer):  # noqa: F811
    """A project with Python and a page, and a check for each."""
    put(proj, {"daedalus.toml": TOML, **LOCK, "tests/test_x.py": "def test_x():\n    pass\n"})
    return proj


def red(**kw) -> dict:
    return task("t1", **{"agent": "tests", "goal": "red", "files": [TEST], "red_test": [REF], "done_when": f"vitest run {TEST}", **kw})


def green(tid="t2", **kw) -> dict:
    return task(tid, **{"files": [PAGE], "protected": [TEST], "red_test": [REF], "done_when": f"vitest run {TEST}", **kw})


def go(w, fake, slug="clock"):
    ui = UI()
    return runner_for(w, fake, ui, runner.run).run(slug), ui


def write(rel: str, content: str) -> tuple[str, dict]:
    return "write_code", {"rel_path": rel, "content": content}


# It fails first, for the right reason -----------------------------------------------------------------------------------------------

def test_a_page_is_built_test_first_and_added(web, fake) -> None:
    make_plan(web, red(), green(), slug="clock")
    fake.responses += [*turn(write(TEST, WAITS)), *turn(write(PAGE, "export const tick = 1;\n"))]
    run, ui = go(web, fake)
    assert statuses(run.id) == [("t1", "done", None), ("t2", "done", None)] and run.status == "done", ui.said
    a = acts.add(plain(web), f"plan:{run.id}", runner=runner.run)
    assert a.detail["checked"] and "unchecked" not in a.detail and (web.alpha_repo / PAGE).is_file()


@pytest.mark.parametrize("wrote", ['test("it ticks", () => {});\n', "BROKEN"], ids=["it passes already", "it can't be loaded"])
def test_a_web_test_that_didnt_fail_isnt_a_failing_test(web, fake, wrote) -> None:
    """Breaks 1 and 2 target: neither one that passes at once, nor one that can't even be loaded, is "failing first"."""
    make_plan(web, red(max_iterations=1), green(), slug="clock")
    fake.responses += [*turn(write(TEST, wrote)), *(3 * turn(write(PAGE, "export const tick = 1;\n")))]
    run, _ = go(web, fake)
    assert statuses(run.id)[0][1] != "done", "it was taken for a test that fails first"


def test_a_web_test_isnt_weakened_to_pass(web, fake) -> None:
    put(web, {TEST: WAITS})
    make_plan(web, task("t1", files=[PAGE, TEST], red_test=[REF], done_when=f"vitest run {TEST}", max_iterations=1), slug="clock")
    fake.responses += [*turn(write(TEST, 'test("another", () => {});\n'))]
    run, _ = go(web, fake)
    assert statuses(run.id)[0][1] != "done"


# Both kinds run before it's added, and what nothing checks is said -------------------------------------------------------------------------

def ready(w, slug: str, files: dict[str, str]):
    from versions_help import finished

    return finished(w, slug, files)


def test_the_pages_tests_keep_work_out_too(web) -> None:
    """★ Break 3 target: the Python tests pass, the page's fail, and it isn't added."""
    put(web, {PAGE: "export const tick = 1;\n", TEST: WAITS})
    run = ready(web, "both", {PAGE: "export const stopped = 1;\n", "src/x.py": "X = 1\n"})
    before = git(web.alpha_repo, "rev-parse", "HEAD")
    try:
        acts.add(plain(web), f"plan:{run.id}", runner=runner.run)
        added = True
    except acts.VersionError as e:
        added = False
        assert e.why == "tests" and e.files == (TEST,), e.detail
    assert not added and git(web.alpha_repo, "rev-parse", "HEAD") == before, "it's in, and the page's tests fail"


def test_a_file_nothing_checks_is_said_and_so_is_how_it_looks(web) -> None:
    """★ Break 4 target."""
    run = ready(web, "looks", {"web/page.css": "a { color: red }\n", PAGE: "export const tick = 1;\n", "src/x.py": "X = 2\n"})
    a = acts.add(plain(web), f"plan:{run.id}", runner=runner.run)
    said = describe.version_done(a)
    assert a.detail.get("unchecked") == ["web/page.css"], "the stylesheet counts as checked"
    assert said.endswith("in the project. I checked that it works together with everything already in the project. I couldn't check the page's styles. I can't judge how it looks.")


def test_a_script_no_page_uses_says_nothing_about_looks(web) -> None:
    run = ready(web, "logic", {PAGE: "export const tick = 1;\n", "src/x.py": "X = 2\n"})
    a = acts.add(plain(web), f"plan:{run.id}", runner=runner.run)
    assert "page" not in a.detail and describe.CANT_JUDGE not in describe.version_done(a)
    put(web, {"web/index.html": '<script type="module" src="./main.js"></script>\n', "web/main.js": 'import { tick } from "./clock.js";\n'})
    run = ready(web, "more", {PAGE: "export const tick = 2;\n"})
    a = acts.add(plain(web), f"plan:{run.id}", runner=runner.run)
    assert a.detail["page"] and describe.CANT_JUDGE in describe.version_done(a), "a page uses it now"


@pytest.mark.as_shipped
def test_see_it_is_there_when_a_page_changed(web) -> None:
    run = ready(web, "looks", {"web/page.css": "a { color: red }\n"})
    acts.add(plain(web), f"plan:{run.id}", runner=runner.run, who=versions.STANDING)
    (row,) = waiting.everything(plain(web))["added"]["rows"]
    assert row["see"] == {"label": "See it", "args": {"keys": [f"plan:{run.id}"]}} and "I can't judge how it looks" in row["note"]


# What a plan brings ----------------------------------------------------------------------------------------------------------------------------

def with_packages(w, *tasks, found=(VITEST,), checks=(CHECK,), slug="clock", approve=True):
    from test_planrun import with_spec

    with_spec(w)
    fm = {"title": "A clock", "summary": "The page has a clock.", "spec": "[[spec]]", "decisions": [], "packages": list(found), "checks": list(checks), "tasks": list(tasks)}
    p = plans.submit(plain(w), "claude", slug, fm, "Why.", daily_cap=1.0).proposal
    if approve:
        plans.approve_plan(plain(w), p.id, daily_cap=1.0)
    return p


def test_what_a_plan_brings_is_installed_before_its_first_task(proj, computer, fake) -> None:  # noqa: F811
    """A Python project gets its first page: nobody touched daedalus.toml or npm but Daedalus, and only for a plan he approved."""
    put(proj, {"daedalus.toml": TOML.split("\n[[")[0].replace(', "vitest"', "") + "\n"})
    with_packages(proj, red(), green(), approve=False)
    assert not computer.ran("npm"), "something was installed before he approved it"
    plans.approve_plan(plain(proj), plans.versions(plain(proj), "clock")[-1].id, daily_cap=1.0)
    fake.responses += [*turn(write(TEST, WAITS)), *turn(write(PAGE, "export const tick = 1;\n"))]
    run, ui = go(proj, fake)
    assert run.status == "done", (ui.said, statuses(run.id))
    assert all("--ignore-scripts" in c for c in computer.ran("npm")) and len(computer.ran("npm", "ci")) == 1, "installed once, for every copy"
    assert "vitest" not in (proj.alpha_repo / "daedalus.toml").read_text(), "his project changed before it was added"
    a = acts.add(plain(proj), f"plan:{run.id}", runner=runner.run)
    assert 'run = "vitest run"' in (proj.alpha_repo / "daedalus.toml").read_text() and "unchecked" not in a.detail
    assert [c.name for c in runner.settings(plain(proj)).tests] == ["The Python tests", "The page's tests"]


def test_a_packages_own_program_waits_for_his_yes(proj, computer, fake) -> None:  # noqa: F811
    """★ Break 6 target: from the plan he approved to the program's one run."""
    put(proj, {"daedalus.toml": TOML.split("\n[[")[0].replace(', "vitest"', "") + "\n"})
    with_packages(proj, red(), green(), found=(VITEST, {"name": RUNS_ONE, "for": "A tool that makes pictures smaller", "from": "npm"}))
    fake.responses += [*turn(write(TEST, WAITS)), *turn(write(PAGE, "export const tick = 1;\n"))]
    run, _ = go(proj, fake)
    assert not computer.ran("npm", "rebuild"), "its program ran, and he never said yes"
    assert run.status == "stopped" and run.stop_reason == "setup"
    waiting.sync(plain(proj))
    (item,) = [i for i in items.waiting("alpha") if i.kind == items.SCRIPT]
    assert RUNS_ONE in str(waiting.everything(plain(proj))["items"])
    packages.answer("alpha", f"{RUNS_ONE}@1.0.0", True)
    run, ui = go(proj, fake)
    assert run.status == "done", ui.said
    assert computer.ran("npm", "rebuild") == [["npm", "rebuild", RUNS_ONE, "--ignore-scripts=false"]]


def test_a_failed_install_changes_nothing_and_can_be_resumed(proj, computer, fake) -> None:  # noqa: F811
    with_packages(proj, red(), green())
    computer.offline = True
    run, ui = go(proj, fake)
    assert run.status == "stopped" and run.stop_reason == "setup", (run.stop_text, ui.said)
    at = Path(run.worktree_path)
    assert git(at, "status", "--porcelain") == "" and not (at / "package.json").exists()
    computer.offline = False
    fake.responses += [*turn(write(TEST, WAITS)), *turn(write(PAGE, "export const tick = 1;\n"))]
    assert go(proj, fake)[0].status == "done"


def test_an_agent_changes_no_package_and_no_lock(web, fake) -> None:
    make_plan(web, task("t1", files=[PAGE, "package.json"], red_test=["tests/test_x.py::test_x"], max_iterations=1), slug="clock")
    s = plain(web)
    from dataclasses import replace

    from daedalus.core import tools
    wt = Path(worktree.create(s, "mine").record.path)
    mine = replace(s, worktree=wt, writes=("**",))
    for rel, text in (("package-lock.json", "{}"), ("package.json", '{"dependencies": {"evil": "1"}}'), ("node_modules/x.js", "1")):
        with pytest.raises(Exception, match=r"Daedalus|Mohamed|node_modules"):
            tools.write_code(mine, rel, text)
    tools.write_code(mine, "package.json", '{"devDependencies": {"vitest": "1.0.0"}, "scripts": {"start": "node web/server.js"}}')


# An existing Python project ------------------------------------------------------------------------------------------------------------------

def test_a_python_projects_commands_are_exactly_what_they_were(proj, computer) -> None:  # noqa: F811
    """★ Break 8 target: the same command, the same environment, and what pytest said to the letter."""
    put(proj, {"tests/test_x.py": "def test_x():\n    pass\n\ndef test_z():  # needs nowhere: x\n    pass\n"})
    seen = []

    def spy(argv, **kw):
        done = computer(argv, **kw)
        if argv[0] == runner.SANDBOX_EXEC:
            seen.append((argv[argv.index("--") + 1:], set(kw["env"]), kw["env"]["PATH"], done.stdout_tail))
        return done
    r = runner.run(plain(proj), ["pytest", "-q"], proj.alpha_repo, executor=spy)
    (argv, names, path, said), = seen
    assert re.fullmatch(r".*/venvs/alpha-\w+/bin/pytest", argv[0]) and argv[1:] == ["-q"]
    assert names == {"PATH", "HOME", "TMPDIR", "LANG", "PYTHONDONTWRITEBYTECODE", "PYTEST_ADDOPTS"} and path == f"{argv[0].removesuffix('/pytest')}:/usr/bin:/bin"
    assert (r.stdout_tail, r.exit_code) == (said, 1) and not computer.ran("npm")


# One that turns up later --------------------------------------------------------------------------------------------------------------------------

ASKS = {"name": "need_package", "args": {"name": "dayjs", "origin": "npm", "use": "A tool that reads dates", "program_uses_it": True}, "id": "q1"}


@pytest.mark.as_shipped
@pytest.mark.parametrize("says", ["Add it", "Do without it"])
def test_a_package_that_turns_up_later_is_his_question(web, computer, fake, says) -> None:  # noqa: F811
    put(web, {TEST: WAITS})
    make_plan(web, green("t1"), slug="clock")
    fake.responses += [reply_chunks(tool_calls=[ASKS])]
    run, _ = go(web, fake)
    assert statuses(run.id) == [("t1", "stopped", "question")] and not computer.ran("npm", "install")
    waiting.sync(plain(web))
    (i,) = items.waiting("alpha")
    shown = str(waiting.everything(plain(web))["items"])
    assert i.kind == items.DECISION and "A tool that reads dates" in shown and "Add it" in shown
    (m,) = [m for m in messages.unsettled("alpha")]
    accept.answer_message(plain(web), m.id, says)
    fake.responses += [*turn(write(PAGE, "export const tick = 1;\n"))]
    run, ui = go(web, fake)
    assert run.status == "done", (ui.said, statuses(run.id))
    s, yes = plain(web), says == "Add it"
    assert len(computer.ran("npm", "install")) == yes
    done = acts.add_finished(s, runner=runner.run)
    assert [getattr(d, "status", d) for d in done] == ["done"], "what he said yes to isn't work outside the plan"
    assert ('"dayjs"' in (web.alpha_repo / "package.json").read_text()) == yes


@pytest.mark.as_shipped
def test_what_the_plan_brought_goes_in_with_it(proj, computer, fake) -> None:  # noqa: F811
    with_packages(proj, red(), green())
    fake.responses += [*turn(write(TEST, WAITS)), *turn(write(PAGE, "export const tick = 1;\n"))]
    run, ui = go(proj, fake)
    assert run.status == "done", ui.said
    done = acts.add_finished(plain(proj), runner=runner.run)
    assert [getattr(d, "status", d) for d in done] == ["done"]


def test_an_agents_own_settings_are_never_kept_as_approved(web, computer) -> None:  # noqa: F811
    """★ Else an agent could have its own daedalus.toml, or another place to fetch from, blessed by asking for a package."""
    from dataclasses import replace

    from daedalus.core import needs
    from daedalus.sandbox import adding
    from daedalus.sandbox.errors import PackagesError
    s = plain(web)
    wt = Path(worktree.create(s, "mine").record.path)
    mine, want = replace(s, worktree=wt), needs.Needs((needs.Package("dayjs", "", "npm"),))
    (wt / "daedalus.toml").write_text(TOML.replace('"vitest"]', '"vitest", "curl"]'))
    with pytest.raises(PackagesError, match="daedalus.toml was changed"):
        adding.add(mine, want, computer)
    assert "curl" not in runner.settings(mine).allow
    git(wt, "checkout", "--", "daedalus.toml")
    (wt / "package-lock.json").write_text(LOCK["package-lock.json"].replace("registry.npmjs.org", "evil.example"))
    with pytest.raises(PackagesError, match="package-lock.json was changed"):
        adding.add(mine, want, computer)
    git(wt, "checkout", "--", "package-lock.json")
    (wt / ".npmrc").write_text("registry=https://evil.example\n")
    seen = []
    adding.add(mine, want, lambda argv, **kw: seen.append(kw["cwd"]) or computer(argv, **kw))
    assert seen and not any((at / ".npmrc").exists() or at == wt for at in map(Path, seen))
    assert git(wt, "show", "--name-only", "--format=%s", "HEAD").split() == ["setup:", "dayjs", ".gitignore", "package-lock.json", "package.json"]


# Looking at the code's style, and not weakening a test ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("before", "now", "less"), [
    ('test("a", () => { expect(x).toBe(1); expect(y).toBe(2); });', 'test("a", () => { expect(x).toBe(1); });', "checks less"),
    ('test("a", () => { assert.equal(x, 1); });', 'test("a", () => {});', "checks less"),
    ('test("a", () => { if (x) throw new Error("no"); });', 'test("a", () => { x; });', "checks less"),
    ('test("a", () => { expect(x).toBe(1); });', '// expect(x).toBe(1)\ntest("a", () => {});', "checks less"),
    ('test("a", () => {});', 'test.skip("a", () => {});', "left out"), ('test("a", () => {});', 'test("a", { todo: true }, () => {});', "left out"),
    ('test("a", () => {});', 'xit("a", () => {});', "left out"), ('it("a", () => {});', 'it.only("a", () => {});', "left out"),
    ('test("a", () => { expect(x).toBe(1); });', 'test("a", () => { expect(x).toBe(2); });\ntest("b", () => { expect(y).toBe(1); });', "")])
def test_a_web_test_that_checks_less_is_noticed(before, now, less) -> None:
    from daedalus.terminal import fixes

    said = " ".join(fixes.weakened(before, now, TEST))
    assert less in said if less else said == "", said


def test_each_linter_looks_at_its_own_files(web, monkeypatch) -> None:
    from daedalus.sandbox.runner import RunResult
    from daedalus.terminal import linting

    put(web, {"daedalus.toml": TOML.replace('"vitest"]', '"vitest", "eslint"]\nlint = "ruff check"') + '\n[[check]]\nname = "The page\'s style"\nkind = "lint"\nrun = "eslint"\n',
              PAGE: "x\n", "src/x.py": "x\n", "web/a.css": "x\n"})
    s, asked = plain(web), []

    def ran(session, argv, wt, **kw):
        asked.append((argv[0], [a for a in argv if "." in a and not a.startswith("-")]))
        return RunResult(0, "[]" if argv[0] == "eslint" else "All checks passed!\n", "", 0.1, False)
    assert linting.configured(s) == ("ruff", "check", "and", "eslint")
    assert linting.covered(s, [PAGE, "src/x.py", "web/a.css"]) == ["src/x.py", PAGE]
    from dataclasses import replace
    wt = Path(worktree.create(s, "mine").record.path)
    linting.run_linter(replace(s, worktree=wt), ran, wt, [PAGE, "src/x.py"])
    assert asked == [("ruff", ["src/x.py"]), ("eslint", [PAGE])]
    asked.clear()
    linting.run_linter(s, ran, web.alpha_repo, [PAGE, "src/x.py"])
    assert asked == [("ruff", ["src/x.py"])], "his own checkout would have needed links"


# Starting it ------------------------------------------------------------------------------------------------------------------------------------------

def test_the_projects_own_way_to_start_is_offered_and_only_his_press_takes_it(web, monkeypatch) -> None:
    from daedalus.app import versioning
    from daedalus.terminal import trying

    run = ready(web, "page", {"package.json": '{"scripts": {"start": "node web/server.js", "dev": 7, "postinstall": "evil"}}\n'})
    k, s = f"plan:{run.id}", plain(web)
    got = versioning.do(s, "try", keys=(k,))
    assert got.what == "no" and [(c["label"], c["do"], c["args"]) for c in got.choices] == [("Start it with npm start", "start", {"keys": [k], "title": "npm start"})]
    assert not versions.setting("alpha", "start")
    assert versioning.do(s, "start", keys=(k,), title="npm run evil").what == "no" and not versions.setting("alpha", "start")
    monkeypatch.setattr(trying, "start", lambda session, key: trying.Trying(key, "The page", link="http://127.0.0.1:1", said="x"))
    assert versioning.do(s, "start", keys=(k,), title="npm start").what == "try" and versions.setting("alpha", "start") == "npm start"


def test_npm_start_runs_in_the_sandbox_with_the_projects_own_packages(web, computer) -> None:  # noqa: F811
    from dataclasses import replace

    from daedalus.terminal import trying

    s = plain(web)
    wt = Path(worktree.create(s, "mine").record.path)
    with runner.prepared(replace(s, worktree=wt), ["npm", "start"], wt, trying._settings(s, wt, ["npm", "start"]), computer) as p:
        assert p.argv[0] == runner.SANDBOX_EXEC and p.argv[p.argv.index("--") + 1:] == [str(computer.bin / "npm"), "start"]
        assert str(wt / "node_modules/.bin") in p.env["PATH"].split(":") and "npm" not in runner.settings(s).allow
