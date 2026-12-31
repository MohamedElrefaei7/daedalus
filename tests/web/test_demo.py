"""The demo project for the recordings, from ``scripts/demo`` to a saved trip that opens (Part C of getting ready for GitHub).

The scripts, the server, the sandbox and the project's own tests are the real ones. Only DeepSeek and Claude are made up (``demo_server``).
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from demo_server import TASKS, WORDS, WORK, claude_plays
from fake_claude import FakeClaude

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def home(tmp_path) -> tuple[Path, dict[str, str]]:
    """A home folder with only git's settings in it, and the demo's folder inside it."""
    at = tmp_path / "home"
    at.mkdir()
    (at / ".gitconfig").write_text("[user]\n\tname = Somebody\n\temail = somebody@example.com\n[init]\n\tdefaultBranch = main\n")

    def real(*argv: str) -> str:
        return subprocess.run(argv, check=True, capture_output=True, text=True).stdout.strip()
    env = {"HOME": str(at), "PATH": f"{Path(shutil.which('uv')).parent}:/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
           "UV_CACHE_DIR": real("uv", "cache", "dir"), "UV_PYTHON_INSTALL_DIR": real("uv", "python", "dir"), "DEEPSEEK_API_KEY": "sk-not-a-real-key",
           "DAEDALUS_HOME": str(at / "daedalus-demo")}
    return at, env


def run(env: dict[str, str], *argv: str, ok: bool = True) -> str:
    done = subprocess.run(argv, env=env, cwd=REPO, capture_output=True, text=True, timeout=300)
    assert (done.returncode == 0) == ok, f"{argv}\n{done.stdout}\n{done.stderr}"
    return done.stdout + done.stderr


def tree(repo: Path) -> dict[str, str]:
    return {str(p.relative_to(repo)): p.read_text("utf-8") for p in sorted(repo.rglob("*")) if p.is_file() and not {".git", "__pycache__"} & set(p.parts)}


class Page:
    """What the browser does: its messages, and its reads."""

    def __init__(self, url: str) -> None:
        from websockets.sync.client import connect

        self.base, self.token = url.split("/#t=")
        self.ws = connect(self.base.replace("http", "ws") + "/ws", origin=self.base, proxy=None, max_size=None)
        self.ws.send(json.dumps({"v": 1, "type": "auth", "token": self.token, "take_over": False}))
        self.agents: dict = {}
        self.at_once = 0
        self.n = 0

    def next(self, timeout: float) -> dict:
        m = json.loads(self.ws.recv(timeout))
        if m["type"] == "agents":
            self.agents = m
            self.at_once = max(self.at_once, int(m["count"].split()[0]))
        return m

    def until(self, what: str, pred, timeout: float = 120.0) -> dict:
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            try:
                if pred(m := self.next(left)):
                    return m
            except TimeoutError:
                break
        pytest.fail(f"{what}: it never came. The strip: {[(b['name'], b['says']) for b in self.agents.get('strip', {}).get('blocks', [])]}")

    def act(self, name: str, args: dict) -> dict:
        self.n += 1
        aid = f"a{self.n}"
        self.ws.send(json.dumps({"v": 1, "type": "action", "id": aid, "name": name, "args": args}))
        done = self.until(name, lambda m: m["type"] == "action_done" and m["id"] == aid)
        assert done["ok"], done
        return done

    def read(self, path: str, **query: str) -> dict:
        ask = urllib.request.Request(f"{self.base}{path}?{urllib.parse.urlencode(query)}", headers={"Authorization": f"Bearer {self.token}"})
        return json.load(urllib.request.urlopen(ask, timeout=30))


def test_it_starts_from_the_same_point_each_time_and_holds_no_activity(home) -> None:
    """★ Nothing in it was made up to look like work: what the recording shows comes from what he does in it."""
    at, env = home
    demo = Path(env["DAEDALUS_HOME"])
    run(env, "scripts/demo")
    first = tree(demo / "trip-planner")
    assert sum(f.endswith(".py") for f in first) == 26 and len({f.split("/")[0] if f.startswith(("tests", "docs")) else str(Path(f).parent) for f in first if not f.startswith("vault") and "/" in f}) == 7
    assert "nothing recorded" in run(env, sys.executable, "-m", "daedalus.terminal.repl", "activity")
    assert "0 errors, 0 warnings, 0 info" in run(env, sys.executable, "-m", "daedalus.terminal.repl", "lint")
    import sqlite3

    state = demo / ".local/state/daedalus"
    with sqlite3.connect(state / "queue.sqlite") as con:
        for table in ("proposals", "plan_runs", "plannings", "messages", "items"):
            assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,), table
    (demo / "trip-planner/planner/data/new.py").write_text("x = 1\n")
    with sqlite3.connect(state / "queue.sqlite") as con:
        con.execute("INSERT OR REPLACE INTO version_settings VALUES ('trip-planner', 'finished', 'ask', '2026')")
    run(env, sys.executable, "-c", "from daedalus.terminal import ledger; ledger.connect().close()")
    spent = (state / "ledger.sqlite").read_bytes()
    run(env, "scripts/demo")
    assert tree(demo / "trip-planner") == first and (state / "ledger.sqlite").read_bytes() == spent, "★ what was spent today stays"
    with sqlite3.connect(state / "queue.sqlite") as con:
        assert con.execute("SELECT name FROM version_settings WHERE name = 'finished'").fetchall() == []
    assert sorted(p.name for p in at.iterdir() if p.name not in ("daedalus-demo", ".gitconfig", ".cache", ".local")) == [], "everything of it is in one folder"
    assert not (at / ".local/state/daedalus").exists() and not (at / ".cache/daedalus").exists() and not (at / ".config").exists()


@pytest.mark.parametrize("what", ["his files", "his home"])
def test_only_a_folder_it_made_is_ever_emptied(home, what) -> None:
    """★ One wrong name would throw away his work."""
    at, env = home
    mine = at / "work/mine.txt"
    mine.parent.mkdir()
    mine.write_text("mine")
    if what == "his files":
        env["DAEDALUS_HOME"] = str(at / "work")
    else:
        del env["DAEDALUS_HOME"]
    said = run(env, sys.executable, "scripts/demo.py", ok=False)
    assert ("isn't the demo" if what == "his files" else "your own Daedalus") in said
    assert mine.read_text() == "mine" and sorted(p.name for p in at.iterdir() if p.name not in (".cache", ".local")) == [".gitconfig", "work"]


def test_his_own_projects_arent_in_it(home) -> None:
    """★ The menu in the recording has the demo and nothing else, and his own list is as it was."""
    at, env = home
    own = at / ".config/daedalus/vaults.toml"
    own.parent.mkdir(parents=True)
    own.write_text(f'shared = "{at}/shared/vault"\n\n[projects]\nsecret-thing = "{at}/secret-thing/vault"\n')
    was = own.read_text()
    del env["DAEDALUS_HOME"]  # as he runs it: the script has a folder of its own
    run(env, "scripts/demo")
    env["DAEDALUS_HOME"] = str(at / "daedalus-demo")
    listed = run(env, sys.executable, "-c", "from daedalus.core.registry import load_registry; print(sorted(load_registry().repos))")
    assert "trip-planner" in listed and "secret-thing" not in listed and own.read_text() == was


def test_it_isnt_made_again_while_its_open(home) -> None:
    at, env = home
    run(env, "scripts/demo")
    held = subprocess.Popen([sys.executable, "-c", "from daedalus.web import server; import time; fd, _ = server.take_lock(); print(fd, flush=True); time.sleep(60)"],
                            env=env, stdout=subprocess.PIPE, text=True)
    try:
        held.stdout.readline()
        (at / "daedalus-demo/trip-planner/left.txt").write_text("a run is using this")
        assert "The demo is open" in run(env, "scripts/demo", ok=False) and (at / "daedalus-demo/trip-planner/left.txt").is_file()
    finally:
        held.kill()
        held.wait()


def test_the_window_for_the_recording_shows_only_the_demo(home, tmp_path) -> None:
    """★ No address bar, because the address holds the page's token, and a profile with nothing of his in it."""
    _, env = home
    chrome, seen = tmp_path / "chrome", tmp_path / "seen"
    chrome.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {seen}.part\nmv {seen}.part {seen}\nexec sleep 60\n')
    chrome.chmod(0o755)
    env["DAEDALUS_CHROME"] = str(chrome)
    assert "Make it with scripts/demo" in run(env, "scripts/record", ok=False) and not seen.exists()
    run(env, "scripts/demo")
    proc = subprocess.Popen(["scripts/record"], env=env, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        end = time.monotonic() + 60
        while not seen.exists():
            assert proc.poll() is None and time.monotonic() < end
            time.sleep(0.05)
        given = seen.read_text().splitlines()
        profile = Path(next(a for a in given if a.startswith("--user-data-dir=")).partition("=")[2])
        assert profile.is_dir() and list(profile.iterdir()) == [], "a new profile each time"
    finally:
        os.killpg(proc.pid, signal.SIGINT)  # Ctrl-C
        said, _ = proc.communicate(timeout=30)
    (app,) = [a for a in given if "#t=" in a]
    assert app.startswith("--app=http://127.0.0.1:") and {"--window-size=1440,900", "--force-dark-mode", "--disable-extensions"} <= set(given)
    assert "#t=" not in said and app.partition("#t=")[2] not in said and "Ctrl-C" in said and "Traceback" not in said, "★ the token isn't in the terminal either: it could be on the screen"
    assert not profile.exists() and not (Path(env["DAEDALUS_HOME"]) / ".local/state/daedalus/ui.url").exists()


def test_one_thing_is_open_and_claude_is_told_which(home) -> None:
    """★ In the first rehearsal six were, and the note that named the real one wasn't given to Claude: five questions, three plans, and
    eight minutes before there was one to approve. The decisions are what it always gets, each up to a limit."""
    _, env = home
    run(env, "scripts/demo")
    told = run(env, sys.executable, "-c", "from daedalus.app import briefing; from daedalus.core.state import load_session as s; print(briefing.decided(s()))")
    assert told.count("still open") == 1 and "the trip as it was, or the next one that goes from there" in told
    for settled in ('a verb and "this trip"', "leads to the first page, and no message", "two words for what's in it", "pushes out the oldest, and nothing is removed by hand",
                    "Keeping one that's there already changes nothing", "No test starts a server"):
        assert settled in told, settled
    assert "…" not in told and "more: list_decisions" not in told, "★ whole, or it isn't told"


@pytest.mark.sandbox
def test_a_trip_can_be_saved_and_opened_from_the_request_to_try_it(home, tmp_path) -> None:
    """★ The whole recording, once, before he spends anything on it."""
    at, env = home
    demo = Path(env["DAEDALUS_HOME"])
    run(env, "scripts/demo")
    claude = FakeClaude(tmp_path)
    claude.plays(*claude_plays())
    env["PATH"] = f"{claude.root}:{env['PATH']}"
    said = open(tmp_path / "said", "w+")
    proc = subprocess.Popen([sys.executable, str(REPO / "tests/web/demo_server.py")], env=env, cwd=REPO, stdout=said, stderr=said, start_new_session=True)
    try:
        end = time.monotonic() + 60
        while "#t=" not in (text := (tmp_path / "said").read_text()):
            assert proc.poll() is None and time.monotonic() < end, text
            time.sleep(0.1)
        page = Page(next(w for w in text.split() if "#t=" in w))
        page.read("/api/graph")  # as the page does first: the cards are sent from then on
        page.until("the project", lambda m: m["type"] == "agents")
        assert page.agents["strip"]["quiet"] and page.agents["count"] == "0 of 6 agents" and page.read("/api/hello")["project"] == "trip-planner"

        page.act("plan", {"text": WORDS})
        page.until("the plan", lambda m: m["type"] == "agents" and any(i["kind"] == "planned" for i in m["items"]))
        d = page.read("/api/plan_page", plan="saved-trips-v1")
        page.act("approve", {"plan": d["id"], "picks": [1]})
        page.until("the finished work", lambda m: m["type"] == "agents" and any(b["says"] == "Finished and in the project" for b in m["strip"]["blocks"]), 240)
        assert len({agent for _, agent, *_ in TASKS}) == 5 and page.at_once >= 3, "★ at least three at work at the same time, for the graph"

        repo = demo / "trip-planner"
        for files in WORK.values():
            assert all((repo / f).is_file() for f in files)
        assert subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True).stdout == ""
        assert "Asking routing" in run(env, sys.executable, "-m", "daedalus.terminal.repl", "activity"), "★ one agent asks another, for the graph"

        (line,) = page.read("/api/versions")["tree"]["works"]
        assert (line["title"], line["state"]) == ("Saved trips", "in"), line
        press = next(b for b in page.read("/api/version_item", key=line["key"])["item"]["buttons"] if b["do"] == "try")
        page.ws.send(json.dumps({"v": 1, "type": "versions_press", "do": press["do"], "args": press["args"]}))
        end, link = time.monotonic() + 60, ""
        while not link and time.monotonic() < end:
            time.sleep(0.5)
            link = next((c["link"] for c in page.read("/api/versions")["said"] if c.get("link")), "")
        assert link, page.read("/api/versions")
        trip = b"from=harbour&to=university&after=9%3A00"
        assert b"Save this trip" in urllib.request.urlopen(f"{link}/trip?{trip.decode()}", timeout=10).read()
        assert b"Harbour to University, 09:00" in urllib.request.urlopen(f"{link}/save", data=trip, timeout=10).read()
        opened = urllib.request.urlopen(f"{link}/saved?name=Harbour+to+University%2C+09%3A00", timeout=10).read()
        assert b"Tram 1 to University, arrives 09:17" in opened, "★ saved, and opened as it was"
        proc.send_signal(signal.SIGINT)
        proc.wait(30)
        assert "Traceback" not in (tmp_path / "said").read_text(), "★ Ctrl-C ends it quietly"
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        said.close()
