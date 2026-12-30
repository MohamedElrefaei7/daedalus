"""Live tests of a web project's commands (commit 26a): the real Node, Vitest, Vite and ESLint, sandboxed. Run with `uv run pytest -m sandbox`.

The packages are installed from ``web_fixture``'s lock into a throwaway folder; npm keeps what it downloaded once.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Iterator

import pytest

from daedalus.core import checks, codelint
from daedalus.core.registry import load_registry
from daedalus.core.session import Session
from daedalus.sandbox import packages, profile, runner, venv
from daedalus.sandbox.config import ProjectConfig

pytestmark = pytest.mark.sandbox

FIXTURE = Path(__file__).parent / "web_fixture"
ALLOW = ("node", "vitest", "eslint")
CONFIG = ProjectConfig(allow=ALLOW, timeout_s=60, more=(*checks.parse([{"name": "Node's", "kind": "test", "run": "node --test"}], ALLOW),
                                                        *checks.parse([{"name": "Vitest's", "kind": "test", "run": "vitest run"}], ALLOW)))
PAGE = "export const add = (a, b) => a + b;\n"
GOOD = """import { test, describe } from "%s";
import { add } from "./page.js";
test("adds two", () => { if (add(1, 2) !== 3) throw new Error("no"); });
describe("a group", () => { test("has one", () => {}); });
"""
FAILS = 'import { test } from "%s";\ntest("later", async () => { const { sub } = await import("./sub.js"); if (sub(2, 1) !== 1) throw new Error("no"); });\n'
BROKEN = 'import { test } from "%s";\ntest("never", () => {\n'
RUNNERS = [(["node", "--test"], "node:test"), (["vitest", "run"], "vitest")]


class Web:
    def __init__(self, session: Session, copy: Path) -> None:
        self.session, self.copy = session, copy

    def write(self, **files: str) -> None:
        for name, text in files.items():
            (self.copy / "web" / name.replace("__", ".")).write_text(text)

    def run(self, argv, config: ProjectConfig = CONFIG) -> runner.RunResult:
        return runner.run(self.session, argv, self.copy, config=config)

    def node(self, script: str, **kw) -> dict:
        self.write(probe__mjs=script)
        r = self.run(["node", "web/probe.mjs"], **kw)
        assert r.exit_code == 0, r.stderr_tail
        return json.loads(r.stdout_tail.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def installed() -> Iterator[Path]:
    """★ Under the home folder, where the real ones are: that's what the sandbox keeps unreadable."""
    base = Path(os.path.realpath(Path("~/.cache/daedalus").expanduser()))
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="live-web-", dir=base) as home, pytest.MonkeyPatch.context() as m:
        m.setattr(venv, "VENV_ROOT", Path(home) / "venvs")
        packages.ensure("scratch2", FIXTURE, runner.spawn)
        yield Path(home)


@pytest.fixture
def web(installed, monkeypatch) -> Web:
    monkeypatch.setattr(venv, "VENV_ROOT", installed / "venvs")
    copy = Path(tempfile.mkdtemp(prefix="copy-", dir=installed))
    (copy / "web").mkdir()
    subprocess.run(["git", "init", "-q", str(copy)], check=True)
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(FIXTURE / name, copy / name)
    (copy / "vault").mkdir()
    (copy / "vault" / "x.test.js").write_text("throw new Error('the vault was read')\n")
    (copy / "web" / "page.js").write_text(PAGE)
    registry = load_registry()
    registry = replace(registry, repos={**registry.repos, "scratch2": FIXTURE})  # his checkout, with the lock he approved
    return Web(Session(registry, "scratch2", worktree=copy), copy)


@pytest.mark.parametrize("argv, lib", RUNNERS, ids=["node", "vitest"])
def test_a_real_runner_names_its_tests(web, argv, lib) -> None:
    web.write(page__test__js=GOOD % lib)
    r = web.run(argv)
    assert r.exit_code == 0, r.stdout_tail
    assert "PASSED web/page.test.js::adds two\n" in r.stdout_tail and "PASSED web/page.test.js::a group > has one\n" in r.stdout_tail
    assert "=== 2 passed in" in r.stdout_tail
    web.write(sub__test__js=FAILS % lib)
    named = web.run([*argv, "web/sub.test.js::later"])
    assert named.exit_code == 1 and "FAILED web/sub.test.js::later - " in named.stdout_tail, named.stdout_tail
    assert web.run([*argv, "web/page.test.js::adds two"]).exit_code == 0
    assert web.run([*argv, "web/page.test.js::not there"]).exit_code == 4
    listed = web.run([*argv, "--collect-only", "-q"]).stdout_tail
    assert listed.split("\n\n")[0].splitlines() == ["web/page.test.js::a group > has one", "web/page.test.js::adds two", "web/sub.test.js::later"]


@pytest.mark.parametrize("argv, lib", RUNNERS, ids=["node", "vitest"])
@pytest.mark.parametrize("text", [BROKEN, 'import { test } from "%s";\nimport { sub } from "./sub.js";\ntest("later", () => {});\n'], ids=["syntax", "import"])
def test_a_file_that_cant_be_loaded_isnt_a_failing_test(web, argv, lib, text) -> None:
    """★ Break 26a/2, with the real programs."""
    web.write(page__test__js=GOOD % lib, bad__test__js=text % lib)
    named = web.run([*argv, "web/bad.test.js"])
    assert named.exit_code == checks.CANT_LOAD, named.stdout_tail
    assert "ERROR web/bad.test.js - it couldn't be loaded" in named.stdout_tail and "FAILED" not in named.stdout_tail
    whole = web.run(argv)
    assert whole.exit_code == 1 and "2 passed, 1 error" in whole.stdout_tail


def test_no_network_and_nothing_outside(web, installed) -> None:
    """★ Break 26a/5 target: an agent's web command reaches no network, no home folder, no vault, and writes nowhere but its own two folders."""
    modules = web.copy / "node_modules"
    web.run(["node", "--version"])
    got = web.node(f"""
        import fs from "node:fs"; import net from "node:net"; import dns from "node:dns/promises"; import os from "node:os";
        const tried = {{}};
        const go = async (name, fn) => {{ try {{ await fn(); tried[name] = "worked"; }} catch (e) {{ tried[name] = e.code || String(e); }} }};
        const reach = (host, port) => new Promise((ok, no) => {{ const s = net.connect(port, host, ok); s.on("error", no); s.setTimeout(3000, () => no(new Error("late"))); }});
        await go("address", () => reach("1.1.1.1", 443));
        await go("name", () => dns.lookup("example.com"));
        await go("listen", () => new Promise((ok, no) => {{ const s = net.createServer(); s.on("error", no); s.listen(0, "127.0.0.1", ok); }}));
        await go("fetch", () => fetch("https://registry.npmjs.org/"));
        await go("package", () => fs.writeFileSync({json.dumps(str(modules / "vitest" / "planted.js"))}, "x"));
        await go("shared", () => fs.writeFileSync({json.dumps(os.path.realpath(modules / "vitest") + "/package.json")}, "{{}}"));
        await go("links", () => fs.writeFileSync({json.dumps(str(modules / "planted.js"))}, "x"));
        await go("code", () => fs.writeFileSync("web/page.js", "x"));
        await go("vault", () => fs.readFileSync("vault/x.test.js"));
        await go("home", () => fs.readdirSync({json.dumps(str(profile.home()))}));
        await go("ssh", () => fs.readFileSync({json.dumps(str(profile.home() / ".ssh" / "config"))}));
        await go("tmp", () => fs.writeFileSync(os.tmpdir() + "/x", "x"));
        await go("cache", () => fs.writeFileSync({json.dumps(str(modules / ".vite" / "x"))}, "x"));
        console.log(JSON.stringify(tried)); process.exit(0);
    """)
    assert {k for k, v in got.items() if v == "worked"} == {"tmp", "cache"}, got
    assert not web.node(f"import fs from 'node:fs'; console.log(JSON.stringify({{ left: fs.existsSync({json.dumps(str(modules / '.vite' / 'x'))}) }}));")["left"], \
        "one command left something for the next"


def test_a_tool_that_caches_in_node_modules_still_works(web) -> None:
    """Vite bundles its settings file into node_modules/.vite-temp, and Vitest keeps its results in node_modules/.vite."""
    (web.copy / "vite.config.js").write_text('import { defineConfig } from "vite";\nexport default defineConfig({ test: { name: "it was read" } });\n')
    web.write(page__test__js=GOOD % "vitest")
    r = web.run(["vitest", "run"])
    assert r.exit_code == 0, r.stdout_tail
    assert any(packages.cache_of(web.copy).rglob("*.json")), "nothing was cached where it's sent"


def test_eslint_says_what_it_finds(web) -> None:
    (web.copy / "eslint.config.js").write_text('export default [{ rules: { "no-unused-vars": "error" } }];\n')
    web.write(page__js=PAGE + "const left = 1;\n")
    r = web.run(codelint.command(("eslint",), ["web/page.js"]))
    assert [(f.path, f.line, f.code) for f in codelint.parse("eslint", r.stdout_tail, str(web.copy))] == [("web/page.js", 2, "no-unused-vars")]


def test_git_doesnt_see_the_links(web) -> None:
    web.run(["node", "--version"])
    assert (web.copy / "node_modules" / "vitest").exists()
    assert "node_modules" not in subprocess.run(["git", "-C", str(web.copy), "status", "--porcelain"], capture_output=True, text=True).stdout


def test_daedalus_adds_a_package_from_the_real_site(installed, monkeypatch, tmp_path) -> None:
    """★ The one thing that uses the network: npm and uv make the locks, nothing of a package runs, and the copy is as it was if one doesn't exist."""
    from daedalus.core import needs, queue
    from daedalus.sandbox import adding
    from daedalus.sandbox.errors import PackagesError

    monkeypatch.setattr(queue, "STATE_ROOT", tmp_path / "state")
    copy = Path(tempfile.mkdtemp(prefix="adding-", dir=installed))
    git = lambda *a: subprocess.run(["git", "-C", str(copy), *a], check=True, capture_output=True, text=True).stdout  # noqa: E731
    git("init", "-q")
    (copy / "README.md").write_text("x\n")
    git("add", "README.md")
    git("commit", "-q", "-m", "start")
    registry = load_registry()
    repo = Path(tempfile.mkdtemp(prefix="repo-", dir=installed))
    subprocess.run(["git", "clone", "-q", str(copy), str(repo)], check=True, capture_output=True)
    s = Session(replace(registry, repos={**registry.repos, "scratch2": repo}), "scratch2", worktree=copy)
    with pytest.raises(PackagesError, match="couldn't be added"):
        adding.add(s, needs.Needs((needs.Package("daedalus-no-such-package-x9q", "x", "npm"),)), runner.spawn)
    assert git("status", "--porcelain") == "" and not (copy / "package.json").exists()
    want = needs.Needs((needs.Package("nanoid", "x", "npm"), needs.Package("pytest", "x", "python")), ({"name": "The page's tests", "kind": "test", "run": "node --test"},))
    assert adding.add(s, want, runner.spawn)
    assert git("status", "--porcelain") == "" and adding.add(s, want, runner.spawn) is None
    (copy / "a.test.js").write_text(GOOD.replace("./page.js", "./a.js") % "node:test")
    (copy / "a.js").write_text(PAGE)
    (copy / "test_a.py").write_text("def test_a():\n    pass\n")
    assert "2 passed" in runner.run(s, ["node", "--test"], copy).stdout_tail
    assert "1 passed" in runner.run(s, ["pytest", "-q"], copy).stdout_tail


SERVER = """import http from "node:http"; import fs from "node:fs"; import { spawn } from "node:child_process";
let wrote = "no"; try { fs.writeFileSync("page.js", "x"); wrote = "yes"; } catch {}
const s = http.createServer((q, r) => { r.setHeader("Content-Type", process.argv[2]); r.end(wrote); });
s.listen(0, "127.0.0.1", () => console.log("at http://localhost:" + s.address().port));
"""


def test_npm_start_and_a_server_beside_it_answer_and_both_end(web, monkeypatch) -> None:
    """★ npm, its shell and Node are three programs each, twice: all six are gone afterwards."""
    import urllib.error
    import urllib.request
    from contextlib import nullcontext

    from daedalus.core import versions
    from daedalus.terminal import trying
    from daedalus.terminal.versions import READY, Work

    (web.copy / "server.mjs").write_text(SERVER)
    package = json.loads((web.copy / "package.json").read_text())
    (web.copy / "package.json").write_text(json.dumps({**package, "scripts": {"start": "node server.mjs text/html", "api": "node server.mjs application/json"}}))
    monkeypatch.setattr(trying, "find", lambda s, key: Work(key, "The page", "x", "agent/x", "1" * 40, READY))
    monkeypatch.setattr(trying, "_Folder", lambda s, w: nullcontext(web.copy))
    monkeypatch.setattr(runner, "load_config", lambda repo: CONFIG)
    monkeypatch.setattr(versions, "setting", lambda project, name: {"start": "npm run api\nnpm start", "start_kind": "web", "pages": "yes"}[name])
    got = trying.start(web.session, "plan:x")
    assert got.link, got.said + got.detail
    with urllib.request.urlopen(got.link, timeout=5) as r:
        assert r.headers["Content-Type"] == "text/html" and r.read() == b"no", "it could write in the project"
    mine = lambda: [x for x in subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout.splitlines() if x.startswith(("node server.mjs", "sh -c node server.mjs"))]  # noqa: E731
    assert len(mine()) >= 2
    trying.stop_all()
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(got.link, timeout=2)
    assert mine() == []
