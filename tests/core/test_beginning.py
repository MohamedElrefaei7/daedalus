"""A project from nothing (commit 26b): what's made, where, and that nothing of his is ever touched."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from conftest import git, head

from daedalus.core import beginning, lifecycle, lint, roles, schema
from daedalus.core import registry as registry_mod
from daedalus.core.beginning import CantBegin, begin, look, name_of
from daedalus.core.registry import load_registry
from daedalus.core.session import Session

IDEA = "teh idea,  with my speling\r\n\r\n[[nowhere]] — “20 trips is enough, but…”  \n\n"


def every(root: Path) -> dict[str, bytes | None]:
    """Everything under ``root``, hidden files too."""
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() and not p.is_symlink() else None for p in sorted(root.rglob("*"))}


def make(w, name="Atlas", place=None, **kw):
    return begin(name, str(place or w.root / "code" / "Atlas"), registry_path=w.registry_path, state_path=w.root / "state.json", **kw)


def test_its_whole_start_is_one_version(gworld) -> None:
    b = make(gworld, idea=IDEA)
    assert b.place == Path(os.path.realpath(gworld.root / "code/Atlas")) and load_registry(gworld.registry_path).projects["Atlas"] == b.vault
    assert git(b.place, "log", "--format=%s").splitlines() == [lifecycle.INIT_MESSAGE] and git(b.place, "status", "--porcelain") == ""
    assert (b.vault / schema.IDEA).read_bytes() == IDEA.encode(), "his idea was changed"
    outside = {p.name for p in b.place.iterdir()} - {".git"}
    assert outside == {"vault", "daedalus.toml", ".gitignore"}, "something was chosen for him"
    s = Session(load_registry(gworld.registry_path), "Atlas")
    assert {r.slug for r in roles.load(s)} == {"orchestrator", "backend", "tests"} and (b.vault / "agents/version-control.md").is_file()
    assert not [p for r in roles.load(s) for p in (*r.problems, *r.missing)]
    assert [f for f in lint.lint(s.registry, "Atlas") if f.vault == "Atlas"] == [], "a new project starts with something wrong"


def test_frontend_only_when_he_ticks_it(gworld) -> None:
    b = make(gworld, more=("frontend",))
    s = Session(load_registry(gworld.registry_path), "Atlas")
    assert not (r := roles.get(s, "frontend")).problems and r.active and "{{" not in (b.vault / "agents/frontend.md").read_text()
    assert not (b.vault / schema.IDEA).exists()


@pytest.mark.parametrize("what", [".DS_Store", "notes.txt", ".git/", "empty/"])
def test_a_folder_with_anything_in_it_is_left_alone(gworld, what) -> None:
    """★ Break 1 target: a hidden file is something too."""
    at = gworld.root / "code" / "Atlas"
    at.mkdir(parents=True)
    (at / what).mkdir() if what.endswith("/") else (at / what).write_text("his")
    before, menu = every(at), gworld.registry_path.read_bytes()
    try:
        make(gworld)
        used = True
    except CantBegin as e:
        used = False
        assert e.why in ("something_there", "inside") and e.about["place"]
    assert not used, f"the folder had {what} in it, and it was used"
    assert every(at) == before and gworld.registry_path.read_bytes() == menu


def test_an_empty_folder_he_made_is_used_and_kept_if_it_fails(gworld, monkeypatch) -> None:
    at = gworld.root / "code" / "Atlas"
    at.mkdir(parents=True)
    monkeypatch.setattr(registry_mod, "register_project", _breaks)
    with pytest.raises(CantBegin):
        make(gworld)
    assert at.is_dir() and every(at.parent) == {"Atlas": None}
    monkeypatch.undo()
    assert make(gworld).place.is_dir()


def _breaks(*a, **kw):
    raise RuntimeError("the disk is full")


STEPS = [(lifecycle, "copy_template"), (lifecycle, "write_obsidian_types"), (beginning, "_settings"), (beginning, "commit_paths"), (registry_mod, "register_project")]


@pytest.mark.parametrize("where,step", STEPS, ids=[s for _, s in STEPS])
def test_when_a_step_fails_only_what_was_made_goes(gworld, monkeypatch, where, step) -> None:
    """★ Break 2 target. ``code/`` is his, and ``code/new`` was made on the way."""
    code = gworld.root / "code"
    code.mkdir()
    (code / "mine.txt").write_text("his")
    before, menu = every(code), gworld.registry_path.read_bytes()
    monkeypatch.setattr(where, step, _breaks)
    with pytest.raises(CantBegin) as e:
        make(gworld, place=code / "new" / "Atlas", idea=IDEA)
    assert gworld.registry_path.read_bytes() == menu, "a half-made project is in the menu"
    assert e.value.why == "failed" and "the disk is full" in e.value.about["why"]
    assert every(code) == before, "something was left behind, or something of his is gone"


def test_what_he_put_there_meanwhile_stays(gworld, monkeypatch) -> None:
    """★ Break 2 target: it wasn't made here, so it isn't removed."""
    at = gworld.root / "code" / "Atlas"

    def his_file_comes(*a, **kw):
        (at / "vault" / "mine.md").write_text("his")
        raise RuntimeError("no")

    monkeypatch.setattr(registry_mod, "register_project", his_file_comes)
    with pytest.raises(CantBegin):
        make(gworld)
    assert every(at) == {"vault": None, "vault/mine.md": b"his"}


def test_a_file_that_turns_up_at_the_last_moment_stops_it(gworld, monkeypatch) -> None:
    at, fill = gworld.root / "code" / "Atlas", beginning._fill

    def slow(making, *a):
        sha = fill(making, *a)
        at.mkdir()
        (at / ".hidden").write_text("his")
        return sha

    menu = gworld.registry_path.read_bytes()
    monkeypatch.setattr(beginning, "_fill", slow)
    with pytest.raises(CantBegin) as e:
        make(gworld)
    assert gworld.registry_path.read_bytes() == menu, "a half-made project is in the menu"
    assert e.value.why == "something_there" and every(at.parent) == {"Atlas": None, "Atlas/.hidden": b"his"}


NAMES = {"My Atlas": "My-Atlas", "🎲 atlas 🎲": "atlas", "../../etc": "etc", "-rf": "rf", "--at": "at", ".hidden": "hidden", "a/b": "a-b", "Café": "Cafe", "~": "", "🎲": "", "..": "", "$(touch x)": "touch-x", "a\nb": "a-b"}


@pytest.mark.parametrize("typed,name", NAMES.items(), ids=list(NAMES))
def test_a_name_is_one_plain_folder_in_the_place_he_chose(gworld, monkeypatch, typed, name) -> None:
    """★ Break 5 target."""
    home = gworld.root / "home"
    (home / "code").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    before = {p for p in gworld.root.rglob("*") if home / "code" not in p.parents and ".daedalus" not in p.parts}
    try:
        b = begin(typed, "", IDEA, registry_path=gworld.registry_path)
    except CantBegin as e:
        assert name == "" and e.why == "name", f"{typed!r}: {e}"
        return
    now = {p for p in gworld.root.rglob("*") if home / "code" not in p.parents and ".daedalus" not in p.parts}
    assert now == before and b.place.parent == Path(os.path.realpath(home / "code")), f"{typed!r} was made outside ~/code: {b.place}"
    assert b.name == b.place.name == name


@pytest.mark.parametrize("place,why", [("relative/x", "place"), ("/tmp/../etc/x", "place"), ("{root}/file/x", "not_a_folder"), ("{root}/file", "not_a_folder"), ("{root}/link", "not_a_folder"),
                                       ("{root}/alpha/deep/x", "inside"), ("{root}/alpha/x", "inside"), ("{root}/a\nb", "place"), ("{root}/shut/x", "cant_write")])
def test_places_that_cant_be_used_are_refused_with_nothing_made(gworld, place, why) -> None:
    (gworld.root / "file").write_text("x")
    (gworld.root / "real").mkdir()
    (gworld.root / "link").symlink_to(gworld.root / "real")
    (gworld.root / "shut").mkdir(mode=0o500)
    before = head(gworld.alpha_repo)
    with pytest.raises(CantBegin) as e:
        begin("x", place.replace("{root}", str(gworld.root)), registry_path=gworld.registry_path)
    assert e.value.why == why and head(gworld.alpha_repo) == before and "x" not in load_registry(gworld.registry_path).projects


def test_a_name_thats_taken_in_other_capitals_is_taken(gworld) -> None:
    for name in ("alpha", "ALPHA"):
        with pytest.raises(CantBegin) as e:
            look(name, str(gworld.root / "x"), gworld.registry_path)
        assert e.value.why == "taken" and e.value.about == {"name": "alpha"}
    with pytest.raises(CantBegin):
        look("Shared", str(gworld.root / "x"), gworld.registry_path)
    assert name_of(None) == ""  # type: ignore[arg-type]


def test_git_that_doesnt_know_him_is_said_and_nothing_is_left(gworld, monkeypatch) -> None:
    def git_(repo, *args):
        if args[:1] == ("var",):
            raise beginning.CommitFailed("who?", "")
        return git(repo, *args)

    monkeypatch.setattr(beginning, "git", git_)
    with pytest.raises(CantBegin) as e:
        make(gworld)
    assert e.value.why == "identity" and not (gworld.root / "code").exists()
