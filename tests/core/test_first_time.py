"""Where Daedalus keeps its own files, and what the first start on a computer makes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from daedalus import new_cli, places
from daedalus.app import describe
from daedalus.core import beginning, firsttime, lint, registry, state

FIND = '''
import importlib, json, pathlib, pkgutil, daedalus
found = {}
for m in pkgutil.walk_packages(daedalus.__path__, "daedalus."):
    if not m.name.endswith("__main__"):
        for k, v in vars(importlib.import_module(m.name)).items():
            if isinstance(v, pathlib.Path):
                found[f"{m.name}.{k}"] = str(v.expanduser())
print(json.dumps(found))
'''


def constants(home: Path, **env: str) -> dict[str, str]:
    done = subprocess.run([sys.executable, "-c", FIND], env={"HOME": str(home), "PATH": os.environ["PATH"], **env}, capture_output=True, text=True, check=True)
    return {k: v for k, v in json.loads(done.stdout).items() if v.startswith(f"{home}/")}


def test_every_folder_of_daedaluss_own_follows_the_setting(tmp_path) -> None:
    """★ A second Daedalus shares nothing with the first: one path that stayed would show his projects, or write among them."""
    usual, moved = constants(tmp_path), constants(tmp_path, DAEDALUS_HOME=str(tmp_path / "demo"))
    assert len({v for v in usual.values()}) >= 9 and usual.keys() == moved.keys()
    here, there = os.path.realpath(tmp_path), os.path.realpath(tmp_path / "demo")
    for name, path in usual.items():
        assert moved[name].replace(there, "") == path.replace(here, "").replace(str(tmp_path), ""), f"{name} didn't move"


@pytest.mark.parametrize("bad", ["/opt/daedalus", "~", "~/..", "demo"])
def test_the_setting_has_to_name_a_folder_the_sandbox_hides(bad) -> None:
    with pytest.raises(SystemExit, match="inside your home folder"):
        places.root(bad)


def test_unset_or_empty_its_the_home_folder() -> None:
    assert places.root("") == places.root("  ") == Path.home()


@pytest.fixture
def nothing(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(places, "root", lambda value=None: home)
    return home, home / ".config/daedalus/vaults.toml", home / ".config/daedalus/state.json"


def test_the_first_project_brings_the_list_and_the_shared_vault(nothing) -> None:
    home, file, st = nothing
    assert firsttime.no_project(file)
    said: list[str] = []
    assert new_cli.main(["Trip planner", str(home / "code/trips"), "--registry", str(file), "--state", str(st)], out=said.append) == 0, said
    s = state.load_session(file, st)
    assert s.active == "Trip-planner" and s.registry.shared == Path(os.path.realpath(home / "daedalus/shared")) and not firsttime.no_project(file)
    assert (s.registry.shared / "AGENTS.md").is_file() and said[-1] == describe.FIRST_OPEN
    assert lint.lint(s.registry, s.active) == [], "★ a mistake in what was just made, that only he could put right"
    left = subprocess.run(["git", "-C", str(s.registry.shared), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
    assert left == "" and not [p.name for p in (home / "daedalus").iterdir() if p.name != "shared"]


def test_what_he_has_already_is_never_changed(nothing) -> None:
    """★ His own list and shared vault, and a folder with something else in it."""
    home, file, _ = nothing
    shared = home / "daedalus/shared"
    shared.mkdir(parents=True)
    (shared / "mine.txt").write_text("mine")
    with pytest.raises(beginning.CantBegin):
        firsttime.prepare(file)
    assert not file.exists() and [p.name for p in shared.iterdir()] == ["mine.txt"]
    (shared / "AGENTS.md").write_text("# my own\n")
    assert firsttime.prepare(file) and (shared / "AGENTS.md").read_text() == "# my own\n" and not (shared / "practices").exists()
    before = file.read_bytes()
    assert not firsttime.prepare(file) and file.read_bytes() == before


def test_a_list_that_cant_be_read_isnt_a_first_start(nothing) -> None:
    _, file, _ = nothing
    file.parent.mkdir(parents=True)
    file.write_text("not = [toml")
    assert not firsttime.no_project(file) and not firsttime.prepare(file) and file.read_text() == "not = [toml"


def test_nothing_is_left_when_git_doesnt_know_him(nothing, monkeypatch) -> None:
    home, file, st = nothing

    def unknown(beside) -> None:
        raise beginning.CantBegin("identity")
    monkeypatch.setattr(firsttime, "who_commits", unknown)
    said: list[str] = []
    assert new_cli.main(["trips", str(home / "trips"), "--registry", str(file), "--state", str(st)], out=said.append) == 1
    assert said == [describe.cant_begin("identity")] and not file.exists() and not (home / "daedalus/shared").exists() and not (home / "trips").exists()
    assert registry.DEFAULT_REGISTRY != file


@pytest.mark.parametrize("program", ["daedalus.terminal.repl", "daedalus.web.server"])
def test_with_no_project_it_says_how_to_make_one(nothing, program, capsys) -> None:
    import importlib

    assert importlib.import_module(program).main(["--registry", str(nothing[1]), "--state", str(nothing[2])]) == 1
    assert "daedalus new my-project" in " ".join(capsys.readouterr().out.split())
