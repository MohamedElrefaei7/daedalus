"""What version control makes of his own words (commit 25a): the requests, played with the real model's recorded answers."""

from __future__ import annotations

import json

import keyring
import pytest
from test_loop import proj  # noqa: F401  (a fixture)
from version_requests import REPLIES, REQUESTS, play, prompts, requests, right

from daedalus.app import describe
from daedalus.core import plain
from daedalus.terminal import ledger

REAL_KEYRING = keyring.get_keyring()  # as it was before any test put its own there
# What the recorded model got wrong, word for word: known, counted, and reported to Mohamed. ★ Each one did nothing he can't undo.
WRONG: set[str] = set()


def recorded() -> dict:
    return json.loads(REPLIES.read_text())


def test_there_are_enough_and_they_were_asked_with_these_prompts() -> None:
    assert len(requests()) >= 25 and len({r["say"] + r.get("before", "") for r in requests()}) == len(requests())
    assert recorded()["prompts"] == prompts(), "the prompts changed since: record the answers again (uv run pytest -n0 -m model)"


@pytest.mark.parametrize("one", requests(), ids=[r["say"][:40] for r in requests()])
def test_a_request_of_his_comes_to_what_he_meant(proj, monkeypatch, one) -> None:  # noqa: F811
    """And break 25a/6 target: no technical word in any message, unless he used one."""
    answers = list(recorded()["replies"][one["say"]])
    got, said = play(monkeypatch, proj, one, lambda _srv, _real, _system, _user: answers.pop(0))
    assert right(one["expect"], got) or one["say"] in WRONG, f"it came to {got}"
    if not plain.technical(one["say"]):
        for s in said:
            assert not plain.technical(s.text), f"a technical word: {s.text}"


@pytest.mark.model
def test_ask_the_real_model_once(proj, monkeypatch, capsys) -> None:  # noqa: F811
    """★ By hand only. It writes down every answer, and says how many came to what he meant, and what it cost."""
    from daedalus.secrets import SERVICE
    from daedalus.terminal.deepseek import DeepSeek

    ds = DeepSeek(REAL_KEYRING.get_password(SERVICE, "deepseek"))
    replies: dict[str, list[str]] = {}
    lines, good = [], 0
    for one in requests():
        mine = replies.setdefault(one["say"], [])

        def model(srv, real, system, user, mine=mine):
            srv.app.ds = ds
            mine.append(real(system, user))
            return mine[-1]
        with monkeypatch.context() as m:
            got, said = play(m, proj, one, model)
        ok = right(one["expect"], got)
        good += ok
        lines.append(f"{'  ok' if ok else 'WRONG'}  {one['say']!r}: {got}" + ("" if ok else f", not {one['expect']}: {[s.text for s in said]} {mine}"))
        if one["expect"] == "answers":
            lines.append(f"        {said[-1].text}")
    REPLIES.write_text(json.dumps({"prompts": prompts(), "right": good, "of": len(requests()), "replies": replies}, indent=1, ensure_ascii=False) + "\n")
    with capsys.disabled():
        print("\n".join(["", *lines, f"{good} of {len(requests())} right, for ${ledger.day().cost_usd:.4f}", str(REQUESTS)]))
    assert describe.VC_NAMES
