from __future__ import annotations

import pytest

from daedalus.terminal.config import Config, ConfigError, load_config


def test_missing_file_is_defaults(tmp_path) -> None:
    c = load_config(tmp_path / "none.toml")
    assert c == Config()
    assert (c.daily_cap, c.cap(), c.max_tokens, c.reasoning_effort) == (1.00, 1.00, 8000, "low")


def test_values_and_int_caps(tmp_path) -> None:
    p = tmp_path / "c.toml"
    p.write_text('model = "deepseek-v4-pro"\ndaily_cap = 5\nmax_tokens = 4000\n')
    c = load_config(p)
    assert (c.model, c.daily_cap, c.max_tokens, c.notes) == ("deepseek-v4-pro", 5.0, 4000, ())


@pytest.mark.parametrize("text, cap, says", [
    ("session_cap_usd = 0.0001\n", 1.00, "session_cap_usd in {p} is ignored"),
    ("daily_cap_usd = 3.00\n", 1.00, "counts as $1.00"),  # what the default was, so nobody's choice
    ("daily_cap_usd = 5.5\n", 5.50, None),
    ("daily_cap_usd = 3.00\ndaily_cap = 2\n", 2.00, None),
])
def test_the_old_caps_become_the_one_daily_cap(tmp_path, text, cap, says) -> None:
    p = tmp_path / "c.toml"
    p.write_text(text)
    c = load_config(p)
    assert c.cap() == cap
    assert [says.format(p=p) in n for n in c.notes] == ([True] if says else []), c.notes


def test_a_project_sets_its_own_cap_and_raising_it_needs_no_restart(tmp_path) -> None:
    p, repo = tmp_path / "c.toml", tmp_path / "repo"
    repo.mkdir()
    p.write_text("daily_cap = 2\n")
    c = load_config(p).at(repo)
    assert (c.cap(), c.cap_file()) == (2.0, (p, False))
    p.write_text("daily_cap = 4\n")
    assert c.cap() == 4.0, "a cap he just raised doesn't count until a restart"
    (repo / "daedalus.toml").write_text("[agents]\ndaily_cap = 0.5\n")
    assert (c.cap(), c.cap_file()) == (0.5, (repo / "daedalus.toml", True)), "the project's own cap comes first"
    (repo / "daedalus.toml").write_text("[agents]\ndaily_cap = \n")  # he's in the middle of typing it
    assert c.cap() == 4.0


@pytest.mark.parametrize("text, says", [
    ("dailly_cap = 10\n", "unknown key"),
    ('daily_cap = "lots"\n', "must be a float"),
    ('model = "gpt-9"\n', "has no price"),
    ('reasoning_effort = "medium"\n', "reasoning_effort"),
    ("max_tokens = 0\n", "max_tokens"),
    ("daily_cap = -1\n", "0 or more"),
    ("not toml", "not valid TOML"),
])
def test_bad_config(tmp_path, text, says) -> None:
    p = tmp_path / "c.toml"
    p.write_text(text)
    with pytest.raises(ConfigError) as exc:
        load_config(p)
    assert says in str(exc.value)
