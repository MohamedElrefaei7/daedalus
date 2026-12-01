"""/context in the REPL (commit 13): the set with its sizes, add, rm, save, use, list, log, adopt, tab completion,
and context_used in a plan's /diff."""

from __future__ import annotations

import io
import json

from core_conftest import git_commit_all, write_note, write_raw
from rich.console import Console

from daedalus.core import context, plans, queue
from daedalus.core.session import Session
from daedalus.core.state import load_session
from daedalus.terminal import repl as repl_mod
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


def setup(w):
    write_raw(w.alpha_repo, "src/app/main.py", "def main():\n    return 1\n")
    write_raw(w.alpha_repo, "tests/test_main.py", "def test_main():\n    pass\n" * 10)
    write_note(w.alpha, "concepts/cli-spec.md", "concept", "# CLI spec\n", related=["[[usgs-fetcher]]"],
               code=["src/app/main.py"])
    git_commit_all(w.alpha_repo)
    return w


def test_context_shows_each_entry_its_size_tokens_and_the_total(gworld, fake) -> None:
    setup(gworld)
    r, buf = make_repl(gworld, fake)
    r.command("/context add concepts/cli-spec tests/test_main.py")
    out = buf.getvalue()
    spec = len((gworld.alpha / "concepts" / "cli-spec.md").read_text())
    test = len((gworld.alpha_repo / "tests" / "test_main.py").read_text())
    assert "added note  alpha:concepts/cli-spec.md" in out and "added code  tests/test_main.py" in out
    assert "context set · alpha · not saved · 2 entries" in out
    assert f"{spec:>9,} chars  ≈ {round(spec / 4):>7,} tokens  note  alpha:concepts/cli-spec.md" in out
    assert f"{spec + test:>9,} chars  ≈ {round((spec + test) / 4):>7,} tokens  total (≈ is characters ÷ 4)" in out
    assert "soft cap" not in out


def test_context_warns_above_the_soft_cap_from_daedalus_toml(gworld, fake) -> None:
    setup(gworld)
    write_raw(gworld.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest"]\n\n[context]\ncontext_soft_cap = 50\n')
    r, buf = make_repl(gworld, fake)
    r.command("/context add tests/test_main.py")
    assert "is above the soft cap of 50 (context_soft_cap in daedalus.toml)" in buf.getvalue()


def test_add_with_code_rm_save_use_list_clear(gworld, fake) -> None:
    setup(gworld)
    r, buf = make_repl(gworld, fake)
    for line in ("/context add cli-spec --with-code", "/context save cli", "/context rm src/app/main.py",
                 "/context list", "/context use cli", "/context clear", "/context"):
        r.command(line)
    out = buf.getvalue()
    assert "added code  src/app/main.py" in out and "saved alpha's context set as cli (2 entries)" in out
    assert "removed code  src/app/main.py" in out and "* cli  2 entries" in out
    assert "saved as cli, changed since" in out, "rm after save"
    assert "cleared alpha's context set." in out and "empty: /context add" in out


def test_a_refused_entry_is_shown_and_nothing_is_added(gworld, fake) -> None:
    setup(gworld)
    write_raw(gworld.alpha_repo, ".env", "K=1\n")
    r, buf = make_repl(gworld, fake)
    r.command("/context add tests/test_main.py .env")
    assert "error: nothing was added" in buf.getvalue() and "secrets deny list" in buf.getvalue()
    assert context.active("alpha").entries == ()


def claude_read(w, reads):
    """What daedalus-mcp would log: a window with these (kind, target, in_set, reason, chars) reads."""
    reader = context.Reader()
    s = Session(w.registry, "alpha", ("beta",))
    for kind, target, inside, reason, chars in reads:
        reader.record(s, kind, target, "read_note" if kind == "note" else "read_code", inside, reason, chars)
    return reader


def test_context_log_lists_outside_reads_first_with_reasons(gworld, fake) -> None:
    """Break 2 target (with the context_used test)."""
    setup(gworld)
    r, buf = make_repl(gworld, fake)
    r.command("/context add tests/test_main.py")
    claude_read(gworld, [("code", "tests/test_main.py", True, None, 300),
                         ("code", "src/app/main.py", False, "the spec's code: link points here", 26),
                         ("note", "alpha:decisions/storage-engine.md", False, "precedent for storage", 80)])
    r.command("/context log")
    out = buf.getvalue()
    log = out[out.index("Claude's reads in alpha"):]
    assert "outside the set: 2 paths, 106 chars (exploration budget 40,000)" in log
    assert log.index("outside the set") < log.index("src/app/main.py") < log.index("in the set: 1 paths")
    assert "reason: the spec's code: link points here" in log and "reason: precedent for storage" in log
    assert log.index("alpha:decisions/storage-engine.md") < log.index("src/app/main.py"), "most characters first"


def test_context_adopt_offers_each_outside_path(gworld, fake) -> None:
    setup(gworld)
    r, buf = make_repl(gworld, fake, answers=["y", "n"])
    claude_read(gworld, [("code", "src/app/main.py", False, "why", 26),
                         ("note", "alpha:decisions/storage-engine.md", False, "why", 20)])
    r.command("/context adopt")
    out = buf.getvalue()
    assert "added code  src/app/main.py" in out and "left out alpha:decisions/storage-engine.md" in out
    assert [e.path for e in context.active("alpha").entries] == ["src/app/main.py"]
    r.command("/context adopt")
    assert "add src/app/main.py" not in buf.getvalue().split("left out")[-1], "already in the set: not offered again"


def test_tab_completion_for_add_rm_and_use(gworld, fake) -> None:
    setup(gworld)
    r, _ = make_repl(gworld, fake)
    found, word = repl_mod.context_completions(r, "/context ad")
    assert (found, word) == (["add", "adopt"], "ad")
    found, word = repl_mod.context_completions(r, "/context add cli")
    assert "cli-spec" in found and word == "cli"
    found, _ = repl_mod.context_completions(r, "/context add src/a")
    assert "src/app/" in found and "src/app/main.py" in found
    r.command("/context add cli-spec")
    r.command("/context save cli")
    assert repl_mod.context_completions(r, "/context rm alp")[0] == ["alpha:concepts/cli-spec.md"]
    assert repl_mod.context_completions(r, "/context use c")[0] == ["cli"]
    from prompt_toolkit.document import Document

    got = [c.text for c in repl_mod._completer(r).get_completions(Document("/context add tests/"), None)]
    assert "tests/test_main.py" in got


def test_diff_on_a_plan_shows_context_used_with_outside_reads_highlighted(gworld, fake) -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
    from test_plans import BODY, CAP, good, plan_world

    plan_world(gworld)
    used = [{"note": "alpha:concepts/mathx-cli-spec.md", "in_set": True},
            {"path": "src/mathx.py", "in_set": False, "reason": "t1 changes it"}]
    p = plans.submit(Session(gworld.registry, "alpha", ("beta",)), "claude", "mathx", good(), BODY,
                     session_cap_usd=CAP, context_used=used).proposal
    r, buf = make_repl(gworld, fake)
    r.command(f"/diff {p.id}")
    out = buf.getvalue()
    assert "Context used (2: 1 in the set, 1 outside it)" in out
    assert out.index("outside  src/mathx.py") < out.index("in set   alpha:concepts/mathx-cli-spec.md")
    assert "reason: t1 changes it" in out and queue.get(p.id).status == "pending"


def test_help_lists_context() -> None:
    assert "/context" in repl_mod.COMMANDS
    assert "/context adopt" in repl_mod.HELP and "/context log" in repl_mod.HELP


def test_context_log_shows_refused_reads_first_with_no_size(gworld, fake) -> None:
    setup(gworld)
    r, buf = make_repl(gworld, fake)
    reader = claude_read(gworld, [("code", "src/app/main.py", False, "the spec links it", 26)])
    s = Session(gworld.registry, "alpha", ("beta",))
    reader.refuse(s, "code", ".env", "read_code", "the key", "Refused by rule 8: '.env' matches the secrets deny list")
    r.command("/context log")
    out = buf.getvalue()
    assert "1 reads, 1 refused" in out
    assert out.index("refused: 1 (nothing was read") < out.index("read_code  code  .env") < out.index("outside the set")
    assert "refused: Refused by rule 8: '.env' matches the secrets deny list" in out
    assert "reason given: the key" in out


def test_diff_shows_refused_reads_apart_from_context_used(gworld, fake) -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
    from test_plans import BODY, CAP, good, plan_world

    plan_world(gworld)
    refused = [{"path": ".env", "tool": "read_code", "refusal": "Refused by rule 8: '.env' matches the secrets list"}]
    p = plans.submit(Session(gworld.registry, "alpha", ("beta",)), "claude", "mathx", good(), BODY,
                     session_cap_usd=CAP, context_used=[], refused_reads=refused).proposal
    r, buf = make_repl(gworld, fake)
    r.command(f"/diff {p.id}")
    out = buf.getvalue()
    assert "Context used: none recorded" in out
    assert out.index("Refused reads in this window (1)") < out.index("read_code  .env")
    assert "refused: Refused by rule 8: '.env' matches the secrets list" in out
