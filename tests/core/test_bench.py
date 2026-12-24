"""Benchmark: indexed search and authorize() on a 10,000-note vault.

The vault is generated once per module: ~250 words per note, five folders,
one related link per note. Search includes the freshness walk.

The suite runs on every core, so other workers slow some calls down. Each
timing is the fastest warm call, sampled until one comes in under budget
or 3 seconds pass: a call measured under budget really ran that fast, so
slow code can't pass, and a busy moment only costs another sample.
"""

from __future__ import annotations

import os
import random
import shutil
import time
from pathlib import Path

import pytest
import yaml
from conftest import frontmatter, make_project, make_shared, write_registry

from daedalus.core.policy import Op, authorize
from daedalus.core.registry import load_registry
from daedalus.core.session import Session
from daedalus.core.tools import search

N_NOTES = 10_000
WORDS_PER_NOTE = 250
FOLDERS = {"decisions": "decision", "components": "component", "experiments": "experiment",
           "concepts": "concept", "goals": "goal"}
SEARCH_BUDGET_MS = 50.0
AUTHORIZE_BUDGET_MS = 1.0


@pytest.fixture(scope="module")
def big(tmp_path_factory: pytest.TempPathFactory):
    root = Path(os.path.realpath(tmp_path_factory.mktemp("bench")))
    shared = make_shared(root)
    vault = make_project(root, "big")
    rng = random.Random(2026)
    letters = "abcdefghijklmnopqrstuvwxyz"
    vocab = sorted({"".join(rng.choices(letters, k=rng.randint(4, 9))) for _ in range(3000)})
    folder_names = list(FOLDERS)
    for i in range(N_NOTES):
        folder = folder_names[i % len(folder_names)]
        fm = frontmatter(FOLDERS[folder], related=[f"[[note-{(i + 1) % N_NOTES:05d}]]"])
        body = " ".join(rng.choices(vocab, k=WORDS_PER_NOTE))
        dumped = yaml.safe_dump(fm, sort_keys=False, default_flow_style=None)
        (vault / folder / f"note-{i:05d}.md").write_text(f"---\n{dumped}---\n\n# Note {i}\n\n{body}\n")
    session = Session(load_registry(write_registry(root / "vaults.toml", shared, {"big": vault})), active="big")
    query = f"{vocab[100]} {vocab[2000]}"
    search(session, query)  # cold: builds the index
    yield session, vault, query
    shutil.rmtree(root, ignore_errors=True)


def best_ms(fn, budget_ms: float, min_runs: int = 7, window_s: float = 3.0) -> float:
    """The fastest of at least ``min_runs`` calls, sampling on (up to ``window_s``) until one is under budget."""
    best, runs, start = float("inf"), 0, time.perf_counter()
    while runs < min_runs or (best >= budget_ms and time.perf_counter() - start < window_s):
        t0 = time.perf_counter()
        fn()
        best = min(best, (time.perf_counter() - t0) * 1000)
        runs += 1
    return best


def test_bench_vault_shape(big) -> None:
    _, vault, _ = big
    assert sum(1 for f in FOLDERS for _ in (vault / f).glob("*.md")) == N_NOTES


def test_search_under_50ms(big, record_property) -> None:
    session, _, query = big
    assert search(session, query), "benchmark query should match something"
    ms = best_ms(lambda: search(session, query), SEARCH_BUDGET_MS)
    record_property("bench", f"search() on {N_NOTES} notes, warm, incl. freshness walk: best {ms:.1f} ms "
                             f"(budget {SEARCH_BUDGET_MS:.0f} ms)")
    assert ms < SEARCH_BUDGET_MS, f"search() best {ms:.1f} ms exceeds {SEARCH_BUDGET_MS} ms"


def test_authorize_under_1ms(big, record_property) -> None:
    session, vault, _ = big
    path = vault / "decisions" / "note-00042.md"
    ms = best_ms(lambda: authorize(path, Op.READ, session), AUTHORIZE_BUDGET_MS)
    record_property("bench", f"authorize(): best {ms * 1000:.1f} µs (budget {AUTHORIZE_BUDGET_MS:.0f} ms)")
    assert ms < AUTHORIZE_BUDGET_MS, f"authorize() best {ms:.3f} ms exceeds {AUTHORIZE_BUDGET_MS} ms"
