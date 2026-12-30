"""A computer with uv, Node and npm on it, without any of them (commit 26a): what each would have made and said, from the files as they are.

Everything above the executor is real: the sandbox's own arguments, the environments, a check's report, the plan's run and what's added.

- A Python test file passes while every ``# needs <path>: <text>`` in it holds; every ``def test_…`` in it is a test.
- A web test is ``test("its name", …)``, and passes while every ``// needs <path>: <text>`` on its line holds. A file with BROKEN in it can't be loaded.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest

from daedalus.sandbox import packages, runner, venv
from daedalus.sandbox.exec import Completed

OK = Completed(0, "", "", 0.01, False)
RUNS_ONE = "sharp"  # the package here that wants to run a program of its own


def needs(text: str, root: Path) -> bool:
    return all((root / p).is_file() and want.strip() in (root / p).read_text() for p, want in re.findall(r"(?:#|//) needs (\S+): ([^\n]*)", text))


class Computer:
    def __init__(self, bin_: Path) -> None:
        self.bin, self.calls, self.offline = bin_, [], False

    def ran(self, *start: str) -> list[list[str]]:
        return [c for c in self.calls if c[:len(start)] == list(start)]

    def __call__(self, argv, *, cwd, env, timeout_s, limits) -> Completed:
        argv, cwd = [str(a) for a in argv], Path(cwd)
        if argv == runner.PREFLIGHT:
            return OK
        if argv[0] == runner.SANDBOX_EXEC:
            at = 3
            while argv[at] == "-D":
                at += 2
            argv = argv[at + 1:]  # after "--"
        name = os.path.basename(argv[0])
        self.calls.append([name, *argv[1:]])
        return getattr(self, name.replace("-", "_"))(argv[1:], cwd, env)

    def uv(self, args, cwd, env) -> Completed:
        if args[:2] == ["python", "dir"]:
            return Completed(0, "/nonexistent/uv/python\n", "", 0.01, False)
        if self.offline:
            return Completed(1, "", "error: no network", 0.1, False)
        if args[0] == "add":
            names = args[args.index("--") + 1:]
            path = cwd / "pyproject.toml"
            path.write_text(path.read_text() + (f"\n[dependency-groups]\ndev = {json.dumps(names)}\n" if "--dev" in args else ""))
            have = (cwd / "uv.lock").read_text() if (cwd / "uv.lock").is_file() else "version = 1\n"
            (cwd / "uv.lock").write_text(have + "".join(f'\n[[package]]\nname = "{n}"\n' for n in names))
            return OK
        if args[0] == "sync":
            at = Path(env["UV_PROJECT_ENVIRONMENT"])
            (at / "bin").mkdir(parents=True, exist_ok=True)
            for n in ("python", "pytest", "ruff"):
                if n == "python" or n in (cwd / "uv.lock").read_text():
                    (at / "bin" / n).write_text("#!/bin/sh\n")
                    (at / "bin" / n).chmod(0o755)
            (at / "pyvenv.cfg").write_text("home = /opt/fakepython/bin\nversion_info = 3.13.5\n")
            return OK
        if args[0] == "lock":
            return OK
        raise AssertionError(f"uv {args}")

    def npm(self, args, cwd, env) -> Completed:
        if self.offline:
            return Completed(1, "", "npm error network", 0.1, False)
        if args[0] == "install":
            assert "--package-lock-only" in args and "--ignore-scripts" in args
            names = args[args.index("--") + 1:]
            data = json.loads((cwd / "package.json").read_text())
            data.setdefault("devDependencies" if "--save-dev" in args else "dependencies", {}).update({n: "1.0.0" for n in names})
            (cwd / "package.json").write_text(json.dumps(data, indent=2) + "\n")
            every = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
            lock = {"lockfileVersion": 3, "packages": {"": {}, **{f"node_modules/{n}": {"version": v, "resolved": f"https://registry.npmjs.org/{n}.tgz", "integrity": "sha512-x",
                                                                                      **({"hasInstallScript": True} if n == RUNS_ONE else {})} for n, v in every.items()}}}
            (cwd / "package-lock.json").write_text(json.dumps(lock, indent=2) + "\n")
            return OK
        if args[0] == "ci":
            for path in json.loads((cwd / "package-lock.json").read_text())["packages"]:
                if path:
                    name = path.split("/")[-1]
                    (cwd / path).mkdir(parents=True)
                    (cwd / "node_modules/.bin").mkdir(exist_ok=True)
                    (cwd / "node_modules/.bin" / name).write_text("#!/bin/sh\n")
                    (cwd / "node_modules/.bin" / name).chmod(0o755)
            return OK
        if args[0] == "rebuild":
            return OK
        raise AssertionError(f"npm {args}")

    def pytest(self, args, cwd, env) -> Completed:
        named = [a for a in args if ".py" in a]
        files = sorted({n.split("::")[0] for n in named}) or sorted(str(p.relative_to(cwd)) for p in cwd.glob("tests/test_*.py"))
        if gone := [f for f in files if not (cwd / f).is_file()]:
            return Completed(4, f"ERROR: file or directory not found: {gone[0]}\n\nno tests ran in 0.00s\n", "", 0.1, False)
        good, bad = [], []
        for f in files:
            text = (cwd / f).read_text()
            for t in re.findall(r"^def (test_\w+)", text, re.M):
                if not any("::" in n for n in named) or f"{f}::{t}" in named:
                    (good if needs(text, cwd) else bad).append(f"{f}::{t}")
        if "--collect-only" in args:
            return Completed(0 if good + bad else 5, "\n".join(sorted(good + bad)) + f"\n\n{len(good + bad)} tests collected in 0.01s\n", "", 0.1, False)
        counts = ", ".join(f"{len(x)} {w}" for x, w in ((bad, "failed"), (good, "passed")) if x)
        out = "".join(f"PASSED {t}\n" for t in good) + "".join(f"FAILED {t} - nope\n" for t in bad) + f"{counts or 'no tests ran'} in 0.01s\n"
        return Completed(1 if bad else 0 if good else 5, out, "", 0.1, False)

    def vitest(self, args, cwd, env) -> Completed:
        report = next(a.split("=", 1)[1] for a in args if a.startswith("--outputFile="))
        rows, bad = [], False
        for f in [a for a in args if ".test." in a]:
            text = (cwd / f).read_text()
            if "BROKEN" in text:
                bad = True
                rows.append(f"<testsuite name={quoteattr(f)}><testcase classname={quoteattr(f)} name={quoteattr(f)}><failure message=\"Unexpected end of input\"/></testcase></testsuite>")
                continue
            cases = []
            for line in text.splitlines():
                if m := re.search(r'test\("([^"]+)"', line):
                    ok = needs(line, cwd)
                    bad |= not ok
                    cases.append(f"<testcase classname={quoteattr(f)} name={quoteattr(m[1])}>{'' if ok else '<failure message=\"nope\"/>'}</testcase>")
            rows.append(f"<testsuite name={quoteattr(f)}>{''.join(cases)}</testsuite>")
        Path(report).write_text(f"<testsuites>{''.join(rows)}</testsuites>")
        return Completed(int(bad), "", "", 0.1, False)


@pytest.fixture
def computer(tmp_path, monkeypatch) -> Computer:
    bin_ = tmp_path / "computer"
    bin_.mkdir()
    for n in ("node", "npm"):
        (bin_ / n).write_text("#!/bin/sh\n")
        (bin_ / n).chmod(0o755)
    c = Computer(bin_)
    monkeypatch.setattr(runner, "spawn", c)
    monkeypatch.setattr(runner, "_preflight", "")
    monkeypatch.setattr(runner, "_uv_python_dir", None)
    monkeypatch.setattr(venv, "VENV_ROOT", tmp_path / "venvs")
    monkeypatch.setattr(packages, "find", lambda name: p if (p := bin_ / name).is_file() else None)
    return c
