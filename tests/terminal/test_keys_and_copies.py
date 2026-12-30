"""Commit 25e: what looks like a key is found before it's in, there's a way on that's his, and a thousand files are no reason to wait."""

from __future__ import annotations

import base64
import json

import pytest
from core_conftest import git, head
from test_loop import plain
from test_sending import FAKE, at, hub  # noqa: F401  (hub is a fixture)
from versions_help import code, commit, finished, key, proj, spy_git, suite, w, write  # noqa: F401  (three are fixtures)

from daedalus.app import describe, versioning
from daedalus.core import versions
from daedalus.sandbox import runner
from daedalus.terminal import sending, trying
from daedalus.terminal import versions as acts

PASS = "h4ndsOff" + "This1now"  # made up here, like everything below, and in pieces so that nothing in this file looks like one
_part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
SIGN_IN = f"{_part({'alg': 'HS256', 'typ': 'JWT'})}.{_part({'sub': '1234567890', 'name': 'x'})}.{'aB3-' * 10}"


@pytest.mark.parametrize(("name", "text", "what"), [
    ("src/db.py", f'URL = "postgres://rider:{PASS}@db.trips.net:5432/x"\n', "a password"),
    ("config.yml", f"database:\n  password: {PASS}\n", "a password"),
    ("settings.ini", f"[db]\npassword = {PASS}\n", "a password"),
    ("deploy.sh", f"export DB_PASSWORD={PASS}\n", "a password"),
    ("app.json", f'{{\n  "api_key": "{PASS}"\n}}\n', "a password"),
    ("upload.sh", f"export AWS_SECRET_ACCESS_KEY={'wJalr7UtnFEMI/K7MDENG' + 'bPxRfiCYzzzzzzzzzzz'}\n", "an Amazon key"),
    ("src/pay.py", f'K = "sk_test_{"4eC39HqLyjWDarj" * 2}"\n', "an API key"),
    ("src/call.py", f'T = "{SIGN_IN}"\n', "a sign-in key"),
])
def test_more_kinds_of_key_are_found(w, name, text, what) -> None:  # noqa: F811
    """Break 16 target: each of these went to GitHub without a word."""
    before = head(w.alpha_repo)
    commit(w, {name: text})
    assert [(f.path, f.what) for f in sending.keys_in(w.alpha_repo, head(w.alpha_repo), before)] == [(name, what)]


def test_a_key_in_a_file_another_program_wrote_its_own_way_is_found(w) -> None:  # noqa: F811
    before = head(w.alpha_repo)
    (w.alpha_repo / "keys.txt").write_bytes(f'KEY = "{FAKE}"\n'.encode("utf-16"))
    git(w.alpha_repo, "add", "-A")
    git(w.alpha_repo, "commit", "-qm", "x")
    assert [f.what for f in sending.keys_in(w.alpha_repo, head(w.alpha_repo), before)] == ["an API key"]


@pytest.mark.parametrize(("name", "text"), [
    ("compose.yml", "password: ${DB_PASSWORD}\ntoken: changeme\nsecret: your-secret-here\n"),
    ("src/db.py", 'URL = "postgres://postgres:postgres@localhost:5432/x"\nU = f"postgres://{user}:{password}@{host}/x"\n'),
    ("README.md", "Connect to postgres://user:secretword9@db.example.com/x\n"),
    ("app.ini", "password =\ntoken_limit = 4000\npassword_hint = none\n"),
    ("package.json", '{"tokenizer": "simple-tokenizer-2"}\n'),
    ("run.sh", 'export TOKEN="$(cat ~/.token)"\n'),
])
def test_what_only_stands_in_for_a_password_is_let_through(w, name, text) -> None:  # noqa: F811
    before = head(w.alpha_repo)
    commit(w, {name: text})
    assert sending.keys_in(w.alpha_repo, head(w.alpha_repo), before) == []


def test_the_same_content_in_a_second_file_is_looked_at_there_too(w) -> None:  # noqa: F811
    """Break 17 target: git names one of them, and it may be the harmless one."""
    before = head(w.alpha_repo)
    commit(w, {"a.txt": "A=1\n", "z/.env": "A=1\n"})
    assert [f.path for f in sending.keys_in(w.alpha_repo, head(w.alpha_repo), before)] == ["z/.env"]


def test_work_with_a_key_in_it_waits_for_his_word(w, suite) -> None:  # noqa: F811
    """★ Break 18 target. Once it's in, taking it out again doesn't take it out of the older versions, and the project could never be sent."""
    s, run = plain(w), finished(w, "fares", {"src/fares.py": "F = 1\n", "conf.yml": f"password: {PASS}\n"})
    before = head(w.alpha_repo)
    assert versioning.finish(s, suite) == [] and head(w.alpha_repo) == before, "his standing setting let a password in"
    got = versioning.do(s, "add", keys=(key(run),), runner=suite)
    assert got.what == "ask" and "conf.yml looks like it holds a password" in got.text and PASS not in got.text + got.detail and head(w.alpha_repo) == before
    assert versioning.settle(s, got.asked.id, False).what != "did" and head(w.alpha_repo) == before and not versions.said_safe("alpha")
    again = versioning.do(s, "add", keys=(key(run),), runner=suite)
    assert versioning.settle(s, again.asked.id, True, runner=suite).what == "did" and "conf.yml" in code(w)


def test_he_can_say_its_safe_and_then_hes_still_asked_about_sending(w, hub, suite) -> None:  # noqa: F811
    """★ Break 19 target: a made-up password in a test blocked GitHub for good. And his word is about that content alone."""
    s = plain(w)
    commit(w, {"tests/test_login.py": f'password = "{PASS}"\n'})
    got = versioning.do(s, "send", runner=suite)
    assert got.asked.kind == versioning.SAFE and "taking it out of your project isn't enough" in got.text and got.text.endswith("?") and at(hub, w) == ""
    then = versioning.settle(s, got.asked.id, True, runner=suite)
    assert then.what == "ask" and then.asked.kind == "send" and at(hub, w) == "", "his yes about a password sent the project"
    assert versioning.settle(s, then.asked.id, True, runner=suite).what == "did" and at(hub, w) == head(w.alpha_repo)
    commit(w, {"tests/test_login.py": f'password = "{PASS}2"\n'})
    assert versioning.do(s, "send", runner=suite).asked.kind == versioning.SAFE, "another password went along on the same word"


def test_what_he_said_before_the_project_moved_covers_nothing(w, hub, suite) -> None:  # noqa: F811
    s = plain(w)
    commit(w, {"a.yml": f"password: {PASS}\n"})
    got = versioning.do(s, "send", runner=suite)
    commit(w, {"b.yml": f"password: {PASS}x\n"})
    assert versioning.settle(s, got.asked.id, True, runner=suite).text == describe.VERSION_MOVED_ON and not versions.said_safe("alpha")


def test_putting_back_many_files_asks_git_a_few_times_not_once_a_file(w, suite, monkeypatch) -> None:  # noqa: F811
    """Break 20 target: 1,000 files took 39 seconds. Counted, not timed."""
    s, run = plain(w), finished(w, "many", {f"src/f{n}.py": f"N = {n}\n" for n in range(120)})
    acts.add(s, key(run), runner=suite)
    acts.take_out(s, [key(run)], runner=suite)
    calls = spy_git(monkeypatch)
    acts.add(s, key(run), runner=suite)
    n = len(calls)
    assert "src/f119.py" in code(w) and n < 60, f"{n} calls to git for 120 files"


# Trying ---------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line", ["PORT=80 npm start", "cd web && npm start", "npm start | cat", "npm run build; npm start", "npm start > out.txt"])
def test_a_start_line_that_needs_a_shell_is_refused_with_why(line) -> None:
    """Break 21 target: it was kept, and then never started."""
    with pytest.raises(ValueError) as e:
        trying.check_start(line)
    assert str(e.value) == describe.TRY_ONE_PROGRAM
    assert trying.check_start("python -m app --port 80") == [["python", "-m", "app", "--port", "80"]]


def test_a_program_that_isnt_there_is_named(w, monkeypatch) -> None:  # noqa: F811
    from daedalus.core.policy import PolicyError
    from daedalus.sandbox import runner

    s, run = plain(w), finished(w, "page", {"src/page.py": "1\n"})
    versions.set_setting("alpha", "start", "npm start")

    def prepared(*_a):
        raise PolicyError(7, "npm", "not in the venv")
    monkeypatch.setattr(runner, "prepared", prepared)
    got = versioning.do(s, "try", keys=(key(run),))
    assert got.what == "no" and "npm isn't one of the programs this project has installed" in got.text


def test_a_page_is_let_through_only_by_his_yes(w, monkeypatch) -> None:  # noqa: F811
    """★ Break 22 target: it's asked for what it is, his yes is for what he tries, and the agents' own commands stay as they were."""
    from daedalus.sandbox.config import ProjectConfig

    s, run, seen = plain(w), finished(w, "page", {"src/page.py": "1\n"}), []
    monkeypatch.setattr(runner, "load_config", lambda repo: ProjectConfig(allow=("pytest",)))
    versions.set_setting("alpha", "start", "python page.py")

    def start(session, k):
        allowed = trying._settings(session, session.active_repo, ["python"]).allow_localhost
        seen.append(allowed)
        return trying.Trying(k, "The page", link="http://127.0.0.1:1" if allowed else "", said="x", wants_page=not allowed)
    monkeypatch.setattr(trying, "start", start)
    got = versioning.do(s, "try", keys=(key(run),))
    assert got.what == "ask" and got.asked.kind == versioning.PAGES and "other programs that run on this computer" in got.text
    assert versioning.settle(s, got.asked.id, False).what != "try" and versions.setting("alpha", "pages") != "yes"
    got = versioning.do(s, "try", keys=(key(run),))
    assert versioning.settle(s, got.asked.id, True).trying.link and seen == [False, False, True]
    assert runner.settings(plain(w)).allow_localhost is False


def test_why_it_stopped_is_its_own_last_line_and_only_text() -> None:
    assert trying._last_line("one\n\x1b[31mModuleNotFoundError: No module\x1b[0m named 'x'\n\n") == "ModuleNotFoundError: No module named 'x'"
    assert len(trying._last_line("y" * 5_000)) <= 160 and trying._last_line("\n \n") == ""
