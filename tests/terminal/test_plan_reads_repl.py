"""What Claude read for a plan, in the plan's /diff in the terminal (commit 13)."""

from __future__ import annotations

import io
import json

from rich.console import Console

from daedalus.core import plans, queue
from daedalus.core.session import Session
from daedalus.core.state import load_session
from daedalus.terminal.config import Config
from daedalus.terminal.repl import Repl


def make_repl(w, fake, answers=()):
    state_file = w.root / "state.json"
    state_file.write_text(json.dumps({"active": "alpha", "pulled": ["beta"]}))
    buf = io.StringIO()
    r = Repl(load_session(w.registry_path, state_file), Config(), fake.client(),
             Console(file=buf, width=100, force_terminal=False, color_system=None),
             registry_path=w.registry_path, state_path=state_file)
    pending = list(answers)
    r.read_line = lambda prompt="": pending.pop(0) if pending else "n"
    return r, buf


def test_diff_on_a_plan_shows_what_claude_was_given_and_what_it_read_besides(gworld, fake) -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
    from test_plans import BODY, CAP, good, plan_world

    plan_world(gworld)
    used = [{"note": "alpha:concepts/mathx-cli-spec.md", "in_set": True},
            {"path": "src/mathx.py", "in_set": False, "reason": "t1 changes it"}]
    p = plans.submit(Session(gworld.registry, "alpha", ("beta",)), "claude", "mathx", good(), BODY,
                     daily_cap=CAP, context_used=used).proposal
    r, buf = make_repl(gworld, fake)
    r.command(f"/diff {p.id}")
    out = buf.getvalue()
    assert "Context used (2: 1 given, 1 read besides)" in out
    assert out.index("read     src/mathx.py") < out.index("given    alpha:concepts/mathx-cli-spec.md")
    assert "reason: t1 changes it" in out and queue.get(p.id).status == "pending"


def test_diff_shows_refused_reads_apart_from_context_used(gworld, fake) -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
    from test_plans import BODY, CAP, good, plan_world

    plan_world(gworld)
    refused = [{"path": ".env", "tool": "read_code", "refusal": "Refused by rule 8: '.env' matches the secrets list"}]
    p = plans.submit(Session(gworld.registry, "alpha", ("beta",)), "claude", "mathx", good(), BODY,
                     daily_cap=CAP, context_used=[], refused_reads=refused).proposal
    r, buf = make_repl(gworld, fake)
    r.command(f"/diff {p.id}")
    out = buf.getvalue()
    assert "Context used: none recorded" in out
    assert out.index("Refused reads in this window (1)") < out.index("read_code  .env")
    assert "refused: Refused by rule 8: '.env' matches the secrets list" in out
