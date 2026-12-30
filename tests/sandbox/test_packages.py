"""A page's packages (commit 26a): how they're installed, whose settings count, and the links every copy gets. Nothing is downloaded."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from sandbox_fakes import FakeExecutor

from daedalus.core import needs, queue
from daedalus.sandbox import adding, approved, packages, runner, venv
from daedalus.sandbox.errors import NodeMissing, PackagesError
from daedalus.sandbox.exec import Completed

GOOD = {"version": "1.0.0", "resolved": "https://registry.npmjs.org/x.tgz", "integrity": "sha512-x"}


def lock(at: Path, **found: dict) -> Path:
    at.mkdir(parents=True, exist_ok=True)
    (at / "package.json").write_text("{}")
    (at / "package-lock.json").write_text(json.dumps({"packages": {"": {}, **{f"node_modules/{k}": {**GOOD, **v} for k, v in found.items()}}}))
    return at


class Npm(FakeExecutor):
    def __call__(self, argv, *, cwd, env, timeout_s, limits):
        super().__call__(argv, cwd=cwd, env=env, timeout_s=timeout_s, limits=limits)
        if "ci" in argv:
            (Path(cwd) / "node_modules/.bin").mkdir(parents=True)
            (Path(cwd) / "node_modules/vitest").mkdir()
        return Completed(0, "", "", 0.1, False)


@pytest.fixture
def at(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(venv, "VENV_ROOT", tmp_path / "cache" / "venvs")
    monkeypatch.setattr(queue, "STATE_ROOT", tmp_path / "state")
    for n in ("node", "npm"):
        (tmp_path / n).write_text("#!/bin/sh\n")
        (tmp_path / n).chmod(0o755)
    monkeypatch.setattr(packages, "find", lambda n: tmp_path / n if (tmp_path / n).is_file() else None)
    return tmp_path


def rebuilds(e: FakeExecutor) -> list[list[str]]:
    return [c.argv[c.argv.index("rebuild"):] for c in e.calls if "rebuild" in c.argv]


def test_no_packages_own_program_runs_without_his_yes(at) -> None:
    """★ Break 26a/6 target."""
    src, npm = lock(at / "repo", vitest={}, sharp={"hasInstallScript": True}, fsevents={"hasInstallScript": True, "optional": True}), Npm()
    assert packages.unanswered("alpha", src) == ["sharp@1.0.0"], "npm goes on without an optional one, so nobody is asked"
    packages.ensure("alpha", src, npm)
    (ci,) = [c for c in npm.calls if "ci" in c.argv]
    assert "--ignore-scripts" in ci.argv and ci.env["npm_config_ignore_scripts"] == "true"
    assert rebuilds(npm) == [], "a package's own program ran, and he never said yes"
    packages.answer("alpha", "sharp@1.0.0", False)
    packages.ensure("alpha", src, npm)
    assert rebuilds(npm) == [] and packages.unanswered("alpha", src) == []
    packages.answer("alpha", "sharp@1.0.0", True)
    packages.ensure("alpha", src, npm)
    assert rebuilds(npm) == [["rebuild", "sharp", "--ignore-scripts=false"]]
    (run,) = [c for c in npm.calls if "rebuild" in c.argv]
    assert run.argv[0] == runner.SANDBOX_EXEC, "it ran outside the sandbox"
    lock(at / "repo", vitest={}, sharp={"hasInstallScript": True, "version": "1.0.1"})
    assert packages.unanswered("alpha", src) == ["sharp@1.0.1"], "his yes was about the version he was asked about"


@pytest.mark.parametrize("bad", [{"resolved": "http://x/y.tgz"}, {"resolved": "git+ssh://git@github.com/a/b.git"}, {"resolved": "file:../x"}, {"integrity": ""}, {"link": True}])
def test_a_lock_with_anything_but_the_package_site_isnt_installed(at, bad) -> None:
    src, npm = lock(at / "repo", odd=bad), Npm()
    with pytest.raises(PackagesError, match="odd"):
        packages.ensure("alpha", src, npm)
    assert npm.calls == []


def test_a_failed_install_leaves_nothing_behind(at) -> None:
    src = lock(at / "repo", vitest={})
    with pytest.raises(PackagesError, match="failed"):
        packages.ensure("alpha", src, lambda *a, **k: Completed(1, "", "npm error network", 0.1, False))
    assert [p.name for p in packages.root().iterdir()] == [".alpha.lock"]


def test_without_node_he_is_told_what_to_do(at) -> None:
    (at / "node").unlink()
    with pytest.raises(NodeMissing, match="nodejs.org"):
        packages.node()


def test_every_copy_gets_links_and_its_own_caches(at) -> None:
    src = lock(at / "repo", vitest={})
    modules = packages.ensure("alpha", src, Npm())
    one, two = at / "one", at / "two"
    caches = [packages.link(lock(c, vitest={}), [packages.Installed("", modules)]) for c in (one, two)]
    for copy, cache in zip((one, two), caches):
        assert os.path.realpath(copy / "node_modules/vitest") == os.path.realpath(modules / "vitest")
        assert os.path.realpath(copy / "node_modules/.vite") == os.path.realpath(cache / "top/.vite")
    assert caches[0] != caches[1]
    (caches[0] / "top/.vite/left").write_text("x")
    packages.link(one, [packages.Installed("", modules)])
    assert not (caches[0] / "top/.vite/left").exists(), "one command left something for the next"


def test_packages_he_installed_himself_are_never_removed(at) -> None:
    src = lock(at / "repo", vitest={})
    modules, copy = packages.ensure("alpha", src, Npm()), lock(at / "his", vitest={})
    (copy / "node_modules/mine").mkdir(parents=True)
    with pytest.raises(PackagesError, match="Move it away"):
        packages.link(copy, [packages.Installed("", modules)])
    assert (copy / "node_modules/mine").is_dir()


def test_only_what_daedalus_wrote_counts_in_a_copy(at) -> None:
    repo, copy = lock(at / "repo", vitest={}), lock(at / "copy", vitest={}, dayjs={})
    assert approved.place("alpha", repo, copy, "package-lock.json") == repo, "an agent's own lock counted"
    approved.keep("alpha", copy, ["package.json", "package-lock.json"])
    assert approved.place("alpha", repo, copy, "package-lock.json") != repo and approved.place("beta", repo, copy, "package-lock.json") == repo
    text = (copy / "package-lock.json").read_text()
    assert approved.is_kept("alpha", "package-lock.json", text.encode()) and not approved.is_kept("alpha", "package-lock.json", text.encode() + b" ")
    (copy / "package-lock.json").write_text(text + " ")
    assert approved.place("alpha", repo, copy, "package-lock.json") == repo, "with one byte changed it's an agent's again"


def test_the_settings_file_keeps_every_line_it_had() -> None:
    had = '# mine\n[sandbox]\nallow = ["pytest"]  # only this\ntimeout_s = 60\n'
    want = needs.Needs((needs.Package("vitest", "x", "npm"),), ({"name": "The page's \"tests\"", "kind": "test", "run": "vitest run"},))
    from daedalus.sandbox.config import ProjectConfig
    text = adding._toml(had, ProjectConfig(("pytest",)), want)
    assert text.startswith('# mine\n[sandbox]\nallow = ["pytest", "vitest"]  # only this\ntimeout_s = 60\n') and "[[check]]" in text
    import tomllib
    assert tomllib.loads(text)["check"][0]["name"] == 'The page\'s "tests"'
