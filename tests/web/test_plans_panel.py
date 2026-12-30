"""Plans in the browser and the note drawer (commit 14b): the details and the version diff,
approve behind the acceptance tick, reject with a reason, and notes rendered safely."""

from __future__ import annotations

import sys
from pathlib import Path

from core_conftest import write_note
from web_helpers import TOKEN, action, client, make_server, spy_registry, tab, text_of

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))

from test_plans import BODY, good, plan_world  # noqa: E402

from daedalus.app import panels  # noqa: E402
from daedalus.core import plans, queue  # noqa: E402
from daedalus.web import render  # noqa: E402

BEARER = {"authorization": f"Bearer {TOKEN}"}
USED = [{"path": "src/mathx.py", "in_set": True, "reason": "it's what changes"},
        {"note": "alpha:decisions/storage-engine.md", "in_set": False, "reason": "precedent for storage"}]
REFUSED = [{"path": "config/.env", "tool": "read_code", "refusal": "refused by rule 8: secrets"}]


def submitted(w):
    plan_world(w)
    return plans.submit(w.session, "claude", "mathx", good(), BODY, daily_cap=1.0, context_used=USED,
                        refused_reads=REFUSED).proposal


def html_text(html: str) -> str:
    return text_of([{"type": "notice", "html": html}])


def test_the_details_and_the_version_diff(gworld, fake) -> None:
    submitted(gworld)
    fm = good()
    fm["tasks"][0]["max_iterations"] = 5
    fm["decisions"][1]["consequences"] = "the CLI stays argparse-free"
    v2 = plans.revise(gworld.session, "claude", "mathx", fm, BODY, daily_cap=1.0, context_used=USED).proposal
    srv = make_server(gworld, fake)
    with client(srv) as c:
        page = c.get("/api/plan_page?plan=mathx-v2", headers=BEARER).json()
    d = panels.plan_detail(gworld.session, v2.id)
    v1 = panels.plan_detail(gworld.session, plans.versions(gworld.session, "mathx")[0].id)
    assert next(v for v in page["versions"] if v["here"])["diff"] == d["diff"], "the page shows what changed line by line"
    assert d["slug"] == "mathx" and d["version"] == 2 and d["status"] == "pending"
    cited, new = d["decisions"]
    assert (cited["new"], cited["basis"], cited["consequences"]) == (False, "[[storage-engine]]", None)
    assert (new["new"], new["consequences"]) == (True, "the CLI stays argparse-free")
    assert d["new"] == 1 and d["question"] == "Accept 1 new decision as precedent? [y/N] "
    t1 = d["tasks"][0]
    assert t1["red_test"] == ["tests/test_mathx.py::test_multiply"] and t1["max_iterations"] == 5
    assert t1["done_when"] == "pytest -q tests/test_mathx.py" and t1["budget_usd"] == 0.25
    cu = d["context_used"]
    assert cu["outside"] == [{"target": "alpha:decisions/storage-engine.md", "reason": "precedent for storage"}]
    assert cu["inside"] == [{"target": "src/mathx.py"}]
    assert page["reads"]["parts"] == [{"heading": "The orchestrator gave it 1 file, and why:", "lines": ["src/mathx.py: it's what changes"]},
                                      {"heading": "It read 1 file itself, and why:", "lines": ["alpha:decisions/storage-engine.md: precedent for storage"]}]
    diff = [line["text"] for line in d["diff"] if line["kind"] in ("add", "del")]
    assert "-  max_iterations: 3" in diff and "+  max_iterations: 5" in diff
    assert "+  consequences: the CLI stays argparse-free" in diff
    assert not any("created" in x or "status" in x for x in diff), "the always-different keys aren't diffed"
    assert v1["diff"] is None and v1["status"] == "superseded"
    assert v1["context_used"]["refused"] == [{"target": "config/.env", "tool": "read_code",
                                              "refusal": "refused by rule 8: secrets", "reason": None}]


def test_approval_needs_the_acceptance_tick(gworld, fake) -> None:
    """Break 5 target: without the tick (or with a tick for another count) nothing runs and nothing is written."""
    v1 = submitted(gworld)
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    before = gworld.snapshot()
    with client(srv) as c, tab(c) as (ws, _):
        for n, args in enumerate([{"plan": v1.id, "accept": False, "new_decisions": 1},
                                  {"plan": v1.id, "accept": "yes", "new_decisions": 1},
                                  {"plan": v1.id, "accept": True, "new_decisions": 0}]):
            done = action(ws, "approve", args, aid=f"x{n}")
            assert done["ok"] is False, args
        assert "Approve needs the acceptance tick" in html_text(action(ws, "approve", {"plan": v1.id, "accept": False,
                                                                                         "new_decisions": 1}, "x9")["html"])
        assert calls == [] and queue.get(v1.id).status == "pending"
        after = gworld.snapshot()
        assert after["digests"] == before["digests"] and after["heads"] == before["heads"]
        done = action(ws, "approve", {"plan": v1.id, "accept": True, "new_decisions": 1}, aid="x8")
        assert not done["ok"] and "nothing is chosen for you" in html_text(done["html"]) and queue.get(v1.id).status == "pending"  # commit 26c
        calls.clear()
        done = action(ws, "approve", {"plan": v1.id, "picks": [1]}, aid="ok")
    assert calls[0] == ("/approve", f"{v1.id} --pick 1")
    assert done["ok"], done["html"]
    p = queue.get(v1.id)
    out = html_text(done["html"])
    assert p.status == "applied" and "approved plan" in out and "commit" not in out
    assert "alpha:decisions/interface-python-m-scratch2-mathx-add-2-3.md" in out, out


def test_a_tick_answers_only_its_own_question(gworld, fake) -> None:
    """The preset answer is for the exact approval question: any other prompt is declined."""
    srv = make_server(gworld, fake)
    import pytest

    with srv.ui.capturing(("Accept 1 new decision as precedent? [y/N] ", "y")):
        with pytest.raises(EOFError):
            srv.ui.confirm("Merge an unfinished plan run? [y/N] ", ("y", "n"))
        assert srv.ui.preset is None, "used once, whatever the question"


def test_reject_needs_a_reason_and_runs_reject(gworld, fake) -> None:
    v1 = submitted(gworld)
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "reject", {"plan": v1.id, "reason": "  "}, aid="r0")["ok"] is False
        assert action(ws, "reject", {"plan": v1.id, "reason": "two\nlines"}, aid="r1")["ok"] is False
        done = action(ws, "reject", {"plan": v1.id, "reason": "divide by zero must raise"}, aid="r2")
    assert calls == [("/reject", f"{v1.id} divide by zero must raise")]
    assert done["ok"] and f"rejected {v1.id}: divide by zero must raise" in html_text(done["html"])
    assert queue.get(v1.id).status_reason == "divide by zero must raise"


# D3: the drawer -------------------------------------------------------------------------------------------

EVIL = ("# Evil\n\n<script>alert(1)</script>\n\n<img src=x onerror=alert(2)>\n\n[click](javascript:alert(3)) "
        "[open](obsidian://open?path=/etc/passwd) [ok](https://example.com) and [[storage-engine]] or "
        "[[decisions/storage-engine|the engine]].\n")


def test_notes_are_never_live_html(gworld, fake) -> None:
    """Break 6 target: a note is untrusted (uploads, agent text): rendered like model output, HTML input off."""
    write_note(gworld.alpha, "concepts/evil.md", "concept", EVIL, related=["[[storage-engine]]"])
    srv = make_server(gworld, fake)
    with client(srv) as c:
        r = c.get("/api/note?ref=evil", headers=BEARER)
        assert c.get("/api/note?ref=evil").status_code == 401
        missing = c.get("/api/note?ref=nothing-here", headers=BEARER)
    n = r.json()
    html = n["html"]
    assert "<script" not in html and "<img" not in html and "&lt;script&gt;" in html and "&lt;img" in html
    assert 'href="javascript:' not in html and 'href="obsidian:' not in html
    assert '<a href="https://example.com"' in html
    assert '<a href="#" class="wikilink" data-link="storage-engine">storage-engine</a>' in html
    assert 'data-link="decisions/storage-engine">the engine</a>' in html
    assert '<th>related</th><td><a href="#" class="wikilink" data-link="storage-engine">' in html, "frontmatter too"
    assert n["ref"] == "alpha:concepts/evil.md"
    assert n["obsidian"].startswith("obsidian://open?path=%2F") and n["obsidian"].endswith("evil.md"), \
        "by path, never by vault name"
    assert missing.status_code == 404


def test_only_the_apps_own_button_uses_obsidian_links(gworld, fake) -> None:
    """Break 7 target: model output and rendered notes allow http, https and mailto, never obsidian:."""
    text = "[a](obsidian://open?path=/x) [b](OBSIDIAN://open) [c](mailto:x@example.com) [d](http://x.example)"
    for html in (render.markdown(text), render.note_markdown(text)):
        assert 'href="obsidian' not in html.lower() and 'href="mailto:x@example.com"' in html
        assert 'href="http://x.example"' in html
    assert render.SAFE_SCHEMES == ("http:", "https:", "mailto:")
