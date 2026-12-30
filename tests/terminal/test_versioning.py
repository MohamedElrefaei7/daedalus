"""When a version action is carried out at once and when he's asked first (commit 25.0), and trying something before it's in."""

from __future__ import annotations

import sys
import time

import pytest
from core_conftest import head
from test_loop import plain
from versions_help import code, commit, finished, key, proj, suite, w, write  # noqa: F401  (three are fixtures)

from daedalus.app import describe, versioning
from daedalus.core import versions, worktree
from daedalus.sandbox import runner
from daedalus.terminal import trying
from daedalus.terminal import versions as acts

FARES = {"src/fares.py": "PRICE = 1\n", "tests/test_fares.py": "# needs src/fares.py: PRICE = 1\n"}
MAPS = {"src/maps.py": "M = 1\n", "tests/test_maps.py": "# needs src/fares.py: PRICE = 1\n"}


def test_one_thing_that_can_be_undone_happens_at_once_and_says_so(w, suite) -> None:
    s, run = plain(w), finished(w, "fares", FARES)
    name = acts.find(s, key(run)).title
    got = versioning.do(s, "add", keys=(key(run),), runner=suite)
    assert got.text == f"{name} is in the project. I checked that it works together with everything already in the project." and got.undo
    out = versioning.do(s, "out", keys=(key(run),), runner=suite)
    assert out.text == f"{name} is out. I kept all of it."
    assert versioning.do(s, "undo", ref=out.undo, runner=suite).text.startswith(f"{name} is back in the project.")
    assert "src/fares.py" in code(w)
    again = versioning.do(s, "undo", ref=out.undo, runner=suite)
    assert again.what == "no" and again.text == describe.VERSION_UNDONE_ALREADY


@pytest.mark.parametrize("what", ["two at once", "going back", "tidying up", "what needs it", "his edits"])
def test_he_is_asked_once_before(w, suite, what) -> None:
    s, one, two = plain(w), finished(w, "fares", FARES), finished(w, "maps", MAPS)
    start = head(w.alpha_repo)
    if what != "two at once":
        acts.add(s, key(one), runner=suite)
        acts.add(s, key(two), runner=suite)
    if what == "his edits":
        write(w.alpha_repo, {"src/fares.py": "PRICE = 8\n"})
    before = head(w.alpha_repo)
    got = {"two at once": lambda: versioning.do(s, "add", keys=(key(one), key(two)), runner=suite),
           "going back": lambda: versioning.do(s, "back", ref=start, title="on December 18", runner=suite),
           "tidying up": lambda: versioning.do(s, "tidy", runner=suite),
           "what needs it": lambda: versioning.do(s, "out", keys=(key(one),), runner=suite),
           "his edits": lambda: versioning.do(s, "out", keys=(key(one),), runner=suite)}[what]()
    assert got.what == "ask" and got.text.endswith(("?", ".")) and "Do you want" in got.text, f"{what}: he wasn't asked: {got.text}"
    assert head(w.alpha_repo) == before and len(worktree.records("alpha")) == 2, f"{what}: it was done before he said yes"
    assert versioning.settle(s, got.asked.id, False).text == describe.VERSION_LEFT and head(w.alpha_repo) == before
    assert versioning.settle(s, got.asked.id, True, runner=suite).what == "no", "his no was taken for a yes later"
    got = versions.ask("alpha", got.asked.kind, got.asked.args, got.asked.seen, got.asked.text)
    done = versioning.settle(s, got.id, True, runner=suite)
    assert done.what == "did", done.text


def test_a_yes_to_one_question_never_answers_a_newer_one(w, suite) -> None:
    s, one, two = plain(w), finished(w, "fares", FARES), finished(w, "maps", MAPS)
    first = versioning.do(s, "add", keys=(key(one), key(two)), runner=suite)
    second = versioning.do(s, "add", keys=(key(two), key(one)), runner=suite)
    assert versioning.settle(s, first.asked.id, True, runner=suite).text == describe.VERSION_ANSWERED and not code(w).get("src/fares.py")
    assert versioning.settle(s, second.asked.id, True, runner=suite).what in ("did", "no")


def test_a_question_goes_stale_when_the_project_moves(w, suite) -> None:
    """★ Break 5 target, for a confirmation."""
    s, one, two = plain(w), finished(w, "fares", FARES), finished(w, "maps", MAPS)
    got = versioning.do(s, "add", keys=(key(one), key(two)), runner=suite)
    commit(w, {"src/his.py": "1\n"})
    at = head(w.alpha_repo)
    said = versioning.settle(s, got.asked.id, True, runner=suite)
    assert head(w.alpha_repo) == at and said.text == describe.VERSION_MOVED_ON, "a yes from before the project moved was carried out"


def test_what_nobody_could_check_is_in_the_message(w, suite) -> None:
    run = finished(w, "fares", FARES)
    a = acts.add(plain(w), key(run), runner=suite, who=versions.STANDING, detail={"unsure": ["What should fares cost?"]})
    assert describe.version_done(a).endswith("I couldn't check whether it follows this choice of yours: What should fares cost?")


# Trying -------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def bare(w, monkeypatch):
    """The start command without a sandbox: python itself, in the version's own folder. The live one is in tests/sandbox."""
    from contextlib import contextmanager

    seen = []

    @contextmanager
    def prepared(session, argv, wt, config, executor):
        seen.append((list(argv), wt, config))
        yield runner.Prepared([sys.executable, *argv[1:]], wt, {"PATH": "/usr/bin:/bin"})
    monkeypatch.setattr(runner, "prepared", prepared)
    yield seen
    trying.stop_all()


PAGE = {"src/page.py": "import time\nprint('Running on http://localhost:8123/ (Ctrl-C ends it)', flush=True)\ntime.sleep(60)\n"}


def test_a_page_is_tried_in_a_folder_of_its_own(w, suite, bare) -> None:
    s, run = plain(w), finished(w, "page", PAGE)
    assert versioning.do(s, "try", keys=(key(run),)).text == describe.TRY_NO_START
    versions.set_setting("alpha", "start", "python src/page.py")
    before = head(w.alpha_repo), sorted(p.name for p in w.alpha_repo.iterdir())
    got = versioning.do(s, "try", keys=(key(run),))
    assert got.what == "try" and got.trying.link == "http://127.0.0.1:8123", got.text + got.detail
    argv, folder, config = bare[0]
    assert argv == ["python", "src/page.py"] and folder != w.alpha_repo and (folder / "src/page.py").is_file() and "python" in config.allow
    assert (head(w.alpha_repo), sorted(p.name for p in w.alpha_repo.iterdir())) == before, "the project was touched"
    assert trying.live("alpha") == [key(run)]
    assert versioning.do(s, "stop", keys=(key(run),)).text == describe.TRY_STOPPED
    assert not trying.live("alpha") and not folder.exists(), "it was left behind"


def test_one_that_ends_at_once_says_so(w, bare) -> None:
    s, run = plain(w), finished(w, "page", {"src/page.py": "raise SystemExit('no module')\n"})
    versions.set_setting("alpha", "start", "python src/page.py")
    got = versioning.do(s, "try", keys=(key(run),))
    assert "stopped right after it started" in got.text and "no module" in got.detail


def test_a_program_for_the_terminal_gives_the_line_to_type(w, bare) -> None:
    s, run = plain(w), finished(w, "page", PAGE)
    versions.set_setting("alpha", "start", "python src/page.py")
    versions.set_setting("alpha", "start_kind", "terminal")
    got = versioning.do(s, "try", keys=(key(run),))
    assert got.trying.line == f"daedalus try alpha {key(run)}" and not bare


def test_everything_he_was_trying_ends_with_daedalus(w, bare) -> None:
    s, run = plain(w), finished(w, "page", PAGE)
    versions.set_setting("alpha", "start", "python src/page.py")
    versioning.do(s, "try", keys=(key(run),))
    trying.stop_all()
    deadline = time.monotonic() + 5
    while trying.live("alpha") and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not trying.live("alpha") and not bare[0][1].exists()


@pytest.mark.parametrize("line", ["", "/usr/bin/python app.py", "'unfinished"])
def test_a_start_command_that_cant_be_one(line) -> None:
    with pytest.raises(ValueError, match="as you would in a terminal"):
        trying.check_start(line)
