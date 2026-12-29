"""Commit 25b: the project drawn as a tree. Real histories, and generated ones drawn by the page's own code."""

from __future__ import annotations

import contextlib
import json
import random
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from core_conftest import git, head
from test_loop import plain
from vc_help import talking
from versions_help import commit, finished, key, proj, suite, w  # noqa: F401  (three are fixtures)
from web_helpers import auth_headers, client, tab, until

from daedalus.app import describe, versiontree
from daedalus.core import history, items, planruns, versions, worktree
from daedalus.terminal import versions as acts

SAID = describe.TREE_STATE
NAMES = ["Fares", "Rider accounts", "Stops and routes people know", "A way to find a stop by typing part of its name", "Night", "The page that shows late buses as they happen",
         "Saved trips", "Map", "Trips for groups of up to thirty people who travel together"]


def generated(seed: int, plans: int) -> dict:
    """A history of ``plans`` plans as the server gives it: overlapping, taken out and brought back, his own work and notes between."""
    r = random.Random(seed)
    points, works, open_ = [{"key": "start", "what": "start", "title": "Project started", "day": "December 1"}], [], []

    def point(what: str, title: str, k: str) -> int:
        points.append({"key": k, "what": what, "title": title, "day": "December 2"})
        return len(points) - 1

    def new() -> dict:
        n = len(works)
        w = {"key": f"plan:{n}", "title": f"{r.choice(NAMES)} {n}", "state": "building", "tone": "", "from": len(points) - 1, "to": None, "parts": [f"Part {i}" for i in range(r.randint(0, 9))]}
        works.append(w)
        return w
    while len(works) < plans or (open_ and r.random() < 0.7):
        roll = r.random()
        if len(works) < plans and (roll < 0.45 or not open_):
            open_.append(new())
        elif roll < 0.8:
            w = open_.pop(r.randrange(len(open_)))
            w["state"], w["to"] = "in", point("work", w["title"], f"did:{len(points)}")
        elif roll < 0.86 and any(x["state"] == "in" for x in works):
            w = r.choice([x for x in works if x["state"] == "in"])
            point("out", f"{w['title']} was taken out", f"did:{len(points)}")
            if r.random() < 0.5:
                w["to"] = point("work", f"{w['title']} was put back", f"did:{len(points)}")
            else:
                w["state"] = "out"
        elif roll < 0.93:
            point("own", "Your own changes, December 2", f"step:{len(points)}")
        else:
            point("notes", "Notes were saved, December 2", f"step:{len(points)}")
    for w in open_:
        w["state"] = r.choice(["building", "checks", "ready", "stuck", "aside", "yours"])
    for w in works:
        w["said"] = SAID[w["state"]]
    return {"points": points, "works": works}


def drawn(trees: dict[str, dict]) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node isn't installed, so the tree wasn't drawn")
    lines = "\n".join(json.dumps({"name": n, "tree": t}) for n, t in trees.items())
    proc = subprocess.run([node, str(Path(__file__).parent / "js/tree_check.mjs")], input=lines, capture_output=True, text=True, timeout=240)
    assert proc.returncode == 0, proc.stderr[-3000:]
    return json.loads(proc.stdout)


@pytest.mark.parametrize("plans", [1, 3, 12, 60])
def test_no_names_overlap_and_no_line_crosses_one(plans) -> None:
    """Break 25b/2 target: 40 generated histories of each size, at three widths, folded and whole."""
    got = drawn({f"history {n} of {plans}": generated(n, plans) for n in range(40)})
    assert not got["count"], f"{got['count']} wrong: " + "\n".join(got["wrong"])
    assert got["drawings"] >= 120 and got["names"] >= 120 * 4


# The same from a real project ---------------------------------------------------------------------------------------------------------------------

def shas(repo: Path) -> set[str]:
    return set(git(repo, "rev-list", "--first-parent", "HEAD").split())


def everything(w, suite) -> dict[str, object]:  # noqa: F811
    """A project with a bit of everything: two plans open at once, his own commits, one taken out, one brought back, one merged by hand, notes."""
    s = plain(w)
    runs = {n: finished(w, n, {f"src/{n}.py": "A = 1\n"}) for n in ("one", "two", "three")}
    acts.add(s, key(runs["one"]), runner=suite)
    commit(w, {"src/his.py": "H = 1\n"})
    commit(w, {"src/his.py": "H = 2\n"})
    acts.add(s, key(runs["two"]), runner=suite)
    out = acts.take_out(s, (key(runs["one"]),), runner=suite)
    commit(w, {"vault/concepts/said.md": "---\ntype: concept\nstatus: draft\n---\n# Said\n"}, "his notes")
    git(w.alpha_repo, "checkout", "-q", "-b", "by-hand", "HEAD~1")
    commit(w, {"src/hand.py": "B = 1\n"})
    git(w.alpha_repo, "checkout", "-q", "-")
    git(w.alpha_repo, "merge", "-q", "--no-ff", "-m", "by hand", "by-hand")
    return {**runs, "out": out}


def test_every_step_of_the_project_is_on_the_tree(w, suite) -> None:  # noqa: F811
    """Break 25b/1 target."""
    runs = everything(w, suite)
    s = plain(w)
    points, tree = acts.points(s), versiontree.tree(s)
    covered = [sha for p in points for sha in p.steps]
    assert set(covered) == shas(w.alpha_repo), "something that happened to the project is on no point"
    assert len(covered) == len(set(covered)), "something is on two"
    assert [p["key"] for p in tree["points"]] == [p.key for p in points]
    assert any(p["title"].startswith("Your own changes, ") for p in tree["points"])
    by = {x["title"]: x for x in tree["works"]}
    one, two, three = (by[f"{n} plan"] for n in ("one", "two", "three"))
    assert (one["state"], two["state"], three["to"]) == ("out", "in", None)
    assert one["from"] < one["to"] < two["to"] and two["from"] < one["to"], "two that were open at once don't look it"
    assert not drawn({"a real one": tree})["count"]
    acts.add(s, key(runs["one"]), runner=suite)
    again = {x["title"]: x for x in versiontree.tree(s)["works"]}["one plan"]
    assert again["state"] == "in" and again["to"] == len(acts.points(s)) - 1, "it came back, and the tree doesn't say so"


RECORDS = [("running", None, 0, "building"), ("running", None, 1, "checks"), ("stopped", "question", 0, "stuck"), ("stopped", "checkin", 0, "stuck"), ("stopped", "setup", 0, "stuck"),
           ("stopped", "daily_cap", 0, "building"), ("stopped", "interrupted", 0, "building"), ("failed", "needs_revision", 0, "stuck"), ("done", None, 1, "ready"), ("aside", None, 1, "aside"),
           ("merged", None, 1, "in"), ("out", None, 1, "out")]


@pytest.mark.parametrize(("status", "why", "done", "expected"), RECORDS, ids=[f"{a}-{b}-{c}" for a, b, c, _ in RECORDS])
def test_the_tree_says_what_the_records_say(w, suite, status, why, done, expected) -> None:  # noqa: F811
    """Break 25b/4 target."""
    s, run = plain(w), finished(w, "fares", {"src/fares.py": "PRICE = 1\n"})
    if status in ("merged", "out"):
        acts.add(s, key(run), runner=suite)
        if status == "out":
            acts.take_out(s, (key(run),), runner=suite)
    elif status == "aside":
        versions.set_aside("alpha", key(run), True)
    else:
        planruns.set_run(run.id, status, reason=why, text="x")
        planruns.set_task(run.id, "t1", status="done" if done else "running")
    with planruns.claim("alpha", run.id) if status == "running" else contextlib.nullcontext():  # a run nobody is at is only "interrupted"
        (work,) = [x for x in versiontree.tree(s)["works"] if x["key"] == key(run)]
        shown = versiontree.item(s, key(run))
    assert (work["state"], work["said"]) == (expected, SAID[expected]), "the tree and the records disagree"
    assert shown["said"] == SAID[expected], "the line and what's under it disagree"
    assert len(work["parts"]) == done


@pytest.mark.as_shipped
def test_a_finished_one_with_an_open_question_is_stuck_and_leads_to_it(w, suite) -> None:  # noqa: F811
    s, run = plain(w), finished(w, "fares", {"src/fares.py": "PRICE = 1\n"})
    where = lambda: {x["key"]: x["state"] for x in versiontree.tree(s)["works"]}[key(run)]  # noqa: E731
    assert where() == "checks", "with his setting on, a finished one is on its way in"
    asks = items.add("alpha", items.DECISION, run.id, plan_run=run.id)
    assert where() == "stuck"
    shown = versiontree.item(s, key(run))
    assert shown["notes"] == [describe.STUCK_WHY["question"]] and shown["buttons"][0] == {"label": "See the question", "do": "open", "args": {"where": "decisions", "ref": asks.id}}


# "It works together with everything" ----------------------------------------------------------------------------------------------------------------------

def says(s, run) -> bool:
    return describe.WORKS_TOGETHER in [c["text"] for c in versiontree.item(s, key(run))["checks"]]


def test_it_works_together_is_only_said_of_what_was_tested(w, suite) -> None:  # noqa: F811
    """Break 25b/3 target: the project moved after it was tested, and nobody tested again."""
    s, one = plain(w), finished(w, "one", {"src/one.py": "A = 1\n"})
    two = finished(w, "two", {"src/two.py": "B = 1\n"})
    assert says(s, one), "its last check ran on exactly this"
    acts.add(s, key(one), runner=suite)
    assert says(s, one) and not says(s, two), "the other one was never tried with this"
    commit(w, {"vault/concepts/said.md": "x\n"}, "only notes")
    assert says(s, one), "notes aren't code"
    commit(w, {"src/his.py": "H = 1\n"})
    assert not says(s, one), "the project moved, and it says it was checked"
    acts.add(s, key(two), runner=suite)
    assert says(s, one) and says(s, two), "all of it was tested together just now"


# The panel, and the page as it changes ------------------------------------------------------------------------------------------------------------------------

def test_what_a_line_and_a_point_offer(w, suite) -> None:  # noqa: F811
    s, run = plain(w), finished(w, "fares", {"src/fares.py": "PRICE = 1\n"})
    labels = lambda k: [b["label"] for b in versiontree.item(s, k)["buttons"]]  # noqa: E731
    assert labels(key(run)) == ["Add it", "Let me try it first", "Set it aside", "Open the plan"]
    commit(w, {"src/his.py": "H = 1\n"})
    acts.add(s, key(run), runner=suite)
    assert labels(key(run)) == ["Open it", "Take it out", "Open the plan"]
    his = next(p for p in acts.points(s) if p.what == acts.OWN)
    assert labels(his.key) == ["Open it as it was", "Take it out", "Go back to here"]
    assert labels(acts.points(s)[-1].key) == ["Open it as it was"], "it offers to go back to where he is"
    acts.take_out(s, (key(run),), runner=suite)
    assert labels(key(run))[0] == "Put it back in" and "Undo that" in labels(acts.points(s)[-1].key)
    assert versiontree.item(s, "plan:gone") is None


def test_every_button_of_the_panel_is_one_the_server_takes(w, suite) -> None:  # noqa: F811
    from daedalus.web.server import PRESSES, _keys, _KEY

    everything(w, suite)
    s = plain(w)
    seen = set()
    for k in [x["key"] for x in versiontree.tree(s)["works"]] + [p.key for p in acts.points(s)]:
        for b in versiontree.item(s, k)["buttons"]:
            if b["do"] in ("open", "change", "update"):
                continue
            seen.add(b["do"])
            _keys(b["args"], PRESSES[b["do"]], {"given"})
            assert all(_KEY.match(x) for x in b["args"].get("keys", [])), b
    assert {"add", "out", "back", "try"} <= seen


def test_what_someone_else_adds_shows_within_two_seconds(w, suite) -> None:  # noqa: F811
    """Break 25b/6 target, by hand in git, which only the watcher sees. What Daedalus adds itself is told at once."""
    srv, _, _ = talking(w, suite)
    assert srv.watch_interval <= 1, "it's looked at too seldom"
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.2)
        at = time.monotonic()
        sha = commit(w, {"src/his.py": "H = 1\n"})
        told = None
        with contextlib.suppress(Exception):  # whatever the waiting raises, it means one thing here
            told = until(ws, lambda m: m["type"] == "versions_changed", timeout=2)
        assert told, "nothing told the page within two seconds"
        page = c.get("/api/versions", headers=auth_headers()).json()
        took = time.monotonic() - at
        assert any(sha in p["key"] for p in page["tree"]["points"]), "it's not on the tree"
        assert took < 2, f"it took {took:.1f} s"
        got = c.get("/api/version_item", params={"key": page["tree"]["points"][-1]["key"]}, headers=auth_headers()).json()["item"]
        assert got["title"].startswith("Your own changes")
    assert history.steps(w.alpha_repo)[0].sha == sha and head(w.alpha_repo) == sha and worktree.records("alpha") == {}


def test_the_panel_under_the_tree_is_never_squeezed() -> None:
    """It once kept only the height that was left, and the list below it was drawn over its last lines."""
    import daedalus

    css = (Path(daedalus.__file__).parent / "web/static/workspace.css").read_text("utf-8")
    rule = {name: css.partition(f"\n.{name} {{")[2].partition("}")[0] for name in ("v-tree", "v-panel", "v-list")}
    assert "flex: none;" in rule["v-tree"] and "flex: 1 0 auto;" in rule["v-panel"] and "flex: none;" in rule["v-list"]
