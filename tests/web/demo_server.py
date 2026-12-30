"""``daedalus ui`` on the demo, with a DeepSeek and a Claude that are made up: ``python demo_server.py``, with ``DAEDALUS_HOME`` set.

Everything else is real: the page's server, the plan, the sandbox, the project's tests, joining and adding. Each made-up agent writes the
piece below that's its own, so the finished feature really works.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import httpx2

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1] / "terminal")]

from fakes import FakeDeepSeek, reply_chunks, sse, usage  # noqa: E402

ROOT = Path(__file__).parents[2] / "scripts/demo-project"
WORDS = "Let riders save a trip and open it later."

WORK = {  # task: the files it writes
    "t1": {
        "tests/test_saved_data.py": '''from planner.data import saved

ONE = {"name": "Harbour to University, 09:00", "trip": [1]}


def test_what_is_saved_is_listed_newest_first():
    saved.add(ONE["name"], ONE["trip"])
    saved.add("Old Mill to Stadium, 10:06", [2])
    assert [s["name"] for s in saved.all()] == ["Old Mill to Stadium, 10:06", ONE["name"]]
    assert saved.get(ONE["name"]) == [1]


def test_the_same_trip_is_there_once_and_at_most_ten_are_listed():
    for n in range(12):
        saved.add(f"trip {n % 11}", n)
    assert len(saved.all()) == 10
    assert saved.get("trip 0") == 11 or saved.get("trip 0") == 0


def test_what_isnt_there_is_none():
    assert saved.get("nowhere") is None
''',
    },
    "t2": {
        "tests/test_saved_trip.py": '''from planner.routing.search import find
from planner.routing.trip import from_values, to_values


def test_a_trip_comes_back_the_same():
    trip = find("harbour", "airfield", 540)
    assert from_values(to_values(trip)) == trip
''',
    },
    "t3": {
        "tests/test_saved_guide.py": '''from pathlib import Path

GUIDE = (Path(__file__).parents[1] / "docs/using.md").read_text("utf-8")


def test_the_guide_says_how_to_save_a_trip():
    assert "## Save a trip\\n" in GUIDE and "**Save this trip**" in GUIDE
''',
    },
    "t4": {
        "tests/test_saved_page.py": '''from planner.web.app import answer

ASKED = "from=harbour&to=university&after=9:00"


def test_a_saved_trip_is_on_the_first_page_and_opens_as_it_was():
    assert "Save this trip" in answer("/trip", ASKED)[1]
    answer("/save", ASKED)
    _, first = answer("/")
    assert "Harbour to University, 09:00" in first
    status, page = answer("/saved", "name=Harbour+to+University%2C+09%3A00")
    assert status == 200 and "Tram 1 to University, arrives 09:17" in page


def test_an_empty_list_isnt_shown():
    assert "Saved trips" not in answer("/")[1]


def test_one_that_isnt_there_says_so():
    assert answer("/saved", "name=nowhere")[0] == 404
''',
    },
    "t5": {"planner/data/saved.py": '''"""The trips somebody saved, by name. What's in one isn't looked at here."""

from typing import Any

from planner.data import shelf

MOST = 10


def all() -> list[dict[str, Any]]:
    """The newest first."""
    return shelf.get("saved", [])


def add(name: str, trip: Any) -> None:
    """One that's there already stays as it is."""
    there = all()
    if name not in [s["name"] for s in there]:
        shelf.put("saved", [{"name": name, "trip": trip}, *there][:MOST])


def get(name: str) -> Any:
    return next((s["trip"] for s in all() if s["name"] == name), None)
'''},
    "t6": {"planner/routing/trip.py": lambda old: old.replace("from dataclasses import dataclass\n", "from dataclasses import asdict, dataclass\nfrom typing import Any\n") + '''

def to_values(trip: Trip) -> list[dict[str, Any]]:
    """Plain values, for keeping. Only ``from_values`` reads them."""
    return [asdict(leg) for leg in trip.legs]


def from_values(values: list[dict[str, Any]]) -> Trip:
    return Trip(tuple(Leg(**leg) for leg in values))
'''},
    "t7": {"docs/using.md": lambda old: old + '''
## Save a trip

Under a trip, press **Save this trip**. It's on the first page from then on, called after where it starts, where it ends and when it leaves. Press it there to see it as it was when you saved it.
'''},
    "t8": {
        "planner/web/pages.py": lambda old: old.replace("from planner.web.forms import Asked\n", "from planner.web.forms import Asked\n").replace("from html import escape\n", "from html import escape\nfrom urllib.parse import urlencode\n") + '''

def save(asked: Asked) -> str:
    hidden = "".join(f'<input type="hidden" name="{k}" value="{escape(v, quote=True)}">' for k, v in (("from", asked.start), ("to", asked.end), ("after", clock(asked.after))))
    return f'<form action="/save" method="post">{hidden}<button>Save this trip</button></form>'


def name(found: Trip) -> str:
    return f"{STOPS[found.start].name} to {STOPS[found.end].name}, {clock(found.leaves)}"


def saved(names: list[str]) -> str:
    if not names:
        return ""
    rows = "".join(f'<li><a href="/saved?{urlencode({"name": n})}">{escape(n)}</a></li>' for n in names)
    return f'<section class="trip"><h2>Saved trips</h2><ul>{rows}</ul></section>'
''',
        "planner/web/app.py": lambda old: old.replace("from planner.data import shelf\n", "from planner.data import saved, shelf\n").replace(
            "from planner.routing.search import find\n", "from planner.routing.search import find\nfrom planner.routing.trip import from_values, to_values\n").replace(
            'pages.page(pages.search(**shelf.get("last_search", {})))\n', 'pages.page(pages.search(**shelf.get("last_search", {})) + pages.saved([s["name"] for s in saved.all()]))\n').replace(
            '    return HTTPStatus.NOT_FOUND, pages.page(pages.wrong("There', '    if path == "/save":\n        return _save(forms.fields(query))\n    if path == "/saved":\n        return _saved(forms.fields(query))\n    return HTTPStatus.NOT_FOUND, pages.page(pages.wrong("There').replace(
            "(pages.trip(found) if found else", "(pages.trip(found) + pages.save(asked) if found else").replace("\n\nclass Handler(", '''


def _save(typed: dict[str, str]) -> tuple[HTTPStatus, str]:
    try:
        asked = forms.read(typed)
    except forms.Wrong as e:
        return HTTPStatus.BAD_REQUEST, pages.page(pages.search() + pages.wrong(str(e)))
    if found := find(asked.start, asked.end, asked.after):
        saved.add(pages.name(found), to_values(found))
    return answer("/")


def _saved(typed: dict[str, str]) -> tuple[HTTPStatus, str]:
    values = saved.get(typed.get("name", ""))
    if values is None:
        return HTTPStatus.NOT_FOUND, pages.page(pages.wrong("That trip isn't saved here any more."))
    return HTTPStatus.OK, pages.page(pages.trip(from_values(values)) + '<p><a href="/">Back to the first page</a></p>')


class Handler(''').replace("    def do_GET(self) -> None:\n        at = urlsplit(self.path)\n        status, body = answer(at.path, at.query)\n", '''    def do_GET(self) -> None:
        at = urlsplit(self.path)
        self._answer(*answer(at.path, at.query))

    def do_POST(self) -> None:
        sent = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10_000)).decode("utf-8", "replace")
        self._answer(*answer(urlsplit(self.path).path, sent))

    def _answer(self, status: HTTPStatus, body: str) -> None:
'''),
    },
}
DATA, TRIP, GUIDE, PAGE = (f"tests/test_saved_{n}.py" for n in ("data", "trip", "guide", "page"))
TASKS = (  # task, agent, what it waits for, its red test, what it adds. ★ One green task for each red one: the plan's own rule
    ("t1", "tests", [], DATA, "A check that a saved trip is kept"),
    ("t2", "tests", [], TRIP, "A check that a trip comes back the same"),
    ("t3", "tests", [], GUIDE, "A check that the guide explains it"),
    ("t4", "tests", [], PAGE, "A check that the page saves a trip and opens it"),
    ("t5", "data", ["t1"], DATA, "A place where saved trips are kept"),
    ("t6", "routing", ["t2"], TRIP, "A trip that comes back exactly as it was"),
    ("t7", "docs", ["t3"], GUIDE, "A part of the guide about saving a trip"),
    ("t8", "backend", ["t4", "t5", "t6"], PAGE, "A button that saves a trip, and a list of saved trips to open"),
)


def plan() -> dict:
    tasks = [{"id": tid, "agent": agent, "goal": "red" if agent == "tests" else "green", "after": after, "summary": adds, "adds": adds, "files": list(WORK[tid]),
              "source": ["choice: 1"] if tid in ("t2", "t6") else [f"asked: {WORDS}"], "red_test": [red], "done_when": f"pytest -q {red}", "max_iterations": 3, "budget_usd": 0.1,
              **({} if agent == "tests" else {"protected": [red]})} for tid, agent, after, red, adds in TASKS]
    return {"title": "Saved trips", "summary": "A trip can be saved with one press and opened again from the first page.", "tasks": tasks,
            "decisions": [{"category": "product", "choice": "a saved trip opens as it was when it was saved", "basis": "new"}],
            "choices": [{"decision": 1, "question": "What do you see when you open a saved trip?", "options": [
                {"name": "The trip as it was", "good": "It's exactly what you saved.", "but": "Its time may have passed.", "changes_tasks": False},
                {"name": "The next one that goes", "good": "You can leave at once.", "but": "It may be another way than the one you saved.", "changes_tasks": True}]}],
            "leaves_alone": "Searching for a trip works as it did.", "not_included": ["Sending a trip to somebody"]}


def claude_plays() -> list[dict]:
    reads = [{"call": "read_file", "args": {"path": f, "reason": "the plan changes it"}} for a in WORK for f in WORK[a] if (ROOT / f).is_file()]
    return [{"steps": [*reads, {"call": "submit_plan", "args": {"slug": "saved-trips", "frontmatter": plan(), "body": "Each part stays in its own folder."}}]}]


class Demo(FakeDeepSeek):
    """★ It answers by who asks and how far they are, so agents that work at once get their own piece in any order."""

    lock = threading.Lock()
    unknown: list[str] = []
    steps: dict[str, int] = {}

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if (answered := self.event_turn(request) or self.planning_turn(request)) is not None:
            return answered
        body = json.loads(request.content)
        said = [str(m.get("content") or "") for m in body["messages"]]
        tools = {t["function"]["name"] for t in body.get("tools") or []}
        time.sleep(0.15)  # long enough to be seen together
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(self.reply(body["messages"], said, tools)))

    def reply(self, messages: list[dict], said: list[str], tools: set[str]) -> list[dict]:
        if said[0].startswith("You check whether a finished change"):
            return reply_chunks(json.dumps({"decisions": []}))
        if "write_code" not in tools:
            with self.lock:
                self.unknown.append(said[0][:200] + " … " + said[-1][:300])
            return reply_chunks("Look at the function's own description: it says what it gives.")
        text = "\n".join(said)
        task = re.findall(r"^# Task (t\d) of plan ", text, re.M)[-1]
        with self.lock:
            step = self.steps[task] = self.steps.get(task, -1) + 1
        old = [f for f in WORK[task] if (ROOT / f).is_file()]
        steps: list[list[tuple[str, dict]]] = [[("read_code", {"rel_path": f}) for f in old] or [("list_files", {})]]
        if task == "t8":
            steps.append([("ask", {"to": "routing", "question": "How do I turn a saved trip back into one I can show?"})])
        steps += [[("write_code", {"rel_path": f, "content": c if isinstance(c, str) else c((ROOT / f).read_text("utf-8"))}) for f, c in WORK[task].items()], []]
        calls = steps[step] if step < len(steps) else steps[len(steps) - 2 + (step - len(steps)) % 2]  # another try: the same again
        if not calls:
            return reply_chunks("Done.\nPLAN: write my part\nDONE: wrote it\nNEXT: nothing", use=usage(completion=20))
        return reply_chunks(reasoning="One step at a time.", tool_calls=[{"name": n, "args": a, "id": f"c{step}{k}"} for k, (n, a) in enumerate(calls)], use=usage(prompt_miss=1500, completion=60))


if __name__ == "__main__":
    from daedalus.web import server

    fake = Demo()
    try:
        code = server.main(["--no-browser"], transport=fake.transport)
    finally:
        Path(os.environ["DAEDALUS_HOME"], "unknown.json").write_text(json.dumps(fake.unknown, indent=1))
    sys.exit(code)
