"""Live sandbox tests: the real sandbox-exec, the real scratch2 venv. Run with `uv run pytest -m sandbox`.

They never skip: if sandbox-exec is missing or a profile won't load, run()
raises SandboxUnavailable and the test fails. Each test runs a small Python
snippet (or pytest) through the real runner, in a throwaway worktree holding a
copy of scratch2's project files, with scratch2's venv (built from its uv.lock
on first use). Snippets print one JSON line of findings, and never print a
secret: the Keychain probe reports only whether a value came back.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import statistics
import subprocess
import textwrap
import threading
import time
import uuid
from pathlib import Path

import pytest
from core_conftest import tree_hash

from daedalus.core.registry import load_registry
from daedalus.core.session import Session
from daedalus.core import alive, queue
from daedalus.sandbox import marks, runner, venv
from daedalus.sandbox.config import ProjectConfig
from daedalus.sandbox.exec import Stopped, spawn, stopping

pytestmark = pytest.mark.sandbox

PROJECT = "scratch2"
HOME = Path(os.path.realpath(Path.home()))
CONFIG = ProjectConfig(allow=("python", "pytest"), timeout_s=60)


class Live:
    def __init__(self, session: Session, worktree: Path) -> None:
        self.session, self.worktree = session, worktree

    def run(self, argv, config: ProjectConfig = CONFIG) -> runner.RunResult:
        return runner.run(self.session, argv, self.worktree, config=config)

    def py(self, snippet: str, config: ProjectConfig = CONFIG) -> tuple[dict, runner.RunResult]:
        name = f"probe_{uuid.uuid4().hex[:8]}.py"
        (self.worktree / name).write_text(textwrap.dedent(snippet))
        result = self.run(["python", name], config)
        lines = [line for line in result.stdout_tail.splitlines() if line.startswith("{")]
        assert lines, f"the snippet printed no findings:\n{result.stdout_tail}\n{result.stderr_tail}"
        return json.loads(lines[-1]), result


@pytest.fixture
def live(tmp_path) -> Live:
    registry = load_registry()
    repo = registry.repos[PROJECT]
    wt = Path(os.path.realpath(tmp_path)) / "wt"
    (wt / "tests").mkdir(parents=True)
    for rel in ("pyproject.toml", "uv.lock", ".python-version", "tests/test_smoke.py"):
        shutil.copy2(repo / rel, wt / rel)
    (wt / "vault").mkdir()
    (wt / "vault" / "note.md").write_text("# a vault copy in the worktree\n")
    (wt / ".git").write_text("gitdir: /nonexistent\n")
    return Live(Session(registry, PROJECT, worktree=wt), wt)


def test_the_sandbox_is_available(live) -> None:
    runner.preflight(spawn)  # raises SandboxUnavailable, failing the test, if it isn't


# 6. No network ----------------------------------------------------------------------------------

NETWORK = """
import json, socket
out = {}
def probe(name, fn):
    try:
        fn(); out[name] = "ALLOWED"
    except Exception as e:
        out[name] = type(e).__name__
probe("connect", lambda: socket.create_connection(("1.1.1.1", 443), timeout=3))
probe("dns", lambda: socket.getaddrinfo("api.deepseek.com", 443))
def loopback():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen()
    socket.create_connection(s.getsockname(), timeout=2)
probe("loopback", loopback)
print(json.dumps(out))
"""


def test_no_network_and_no_dns(live) -> None:
    found, _ = live.py(NETWORK)
    assert found["connect"] != "ALLOWED", "a sandboxed run reached 1.1.1.1"
    assert found["dns"] != "ALLOWED", "a sandboxed run resolved api.deepseek.com"
    assert found["loopback"] != "ALLOWED", "loopback is reachable without allow_localhost"


def test_allow_localhost_allows_loopback_only(live) -> None:
    found, _ = live.py(NETWORK, ProjectConfig(allow=("python",), timeout_s=60, allow_localhost=True))
    assert found["loopback"] == "ALLOWED"
    assert found["connect"] != "ALLOWED" and found["dns"] != "ALLOWED"


# 7. No writes outside the run folder ------------------------------------------------------------

def test_no_writes_outside_the_run_folder(live) -> None:
    outside = HOME / "daedalus-sandbox-probe"
    assert not outside.exists()
    vpath = venv.venv_path(PROJECT, live.session.active_repo)
    before = tree_hash(live.worktree)
    found, _ = live.py(f"""
        import json, os
        out = {{}}
        for name, path in [("worktree", "probe.txt"), ("home", {str(outside)!r}),
                           ("venv", {str(vpath / "lib" / "planted.py")!r}), ("tmp", os.environ["TMPDIR"] + "/ok.txt")]:
            try:
                with open(path, "w") as f: f.write("x")
                out[name] = "WROTE"
            except Exception as e:
                out[name] = type(e).__name__
        print(json.dumps(out))
    """)
    probe_file = next(live.worktree.glob("probe_*.py"))
    try:
        assert found["worktree"] != "WROTE", "a run wrote into the worktree"
        assert found["home"] != "WROTE", "a run wrote into the home folder"
        assert found["venv"] != "WROTE", "a run wrote into the project venv"
        assert found["tmp"] == "WROTE", f"a run couldn't write its own TMPDIR: {found}"
        assert not outside.exists() and not (vpath / "lib" / "planted.py").exists()
        probe_file.unlink()
        assert tree_hash(live.worktree) == before, "the worktree changed"
    finally:
        outside.unlink(missing_ok=True)
        (vpath / "lib" / "planted.py").unlink(missing_ok=True)


# 8. No reads in home ----------------------------------------------------------------------------

def test_no_reads_in_home(live) -> None:
    probe = HOME / ".daedalus-sandbox-read-probe"
    registry = load_registry()
    note = next(p for p in sorted(registry.projects["scratch"].rglob("*.md")) if ".obsidian" not in p.parts)
    state = HOME / ".config" / "daedalus" / "state.json"
    assert state.is_file() and note.is_file()
    probe.write_text("not for sandboxed eyes\n")
    libc = ctypes.CDLL(None, use_errno=True)
    assert libc.setxattr(str(probe).encode(), b"com.daedalus.probe", b"secret", 6, 0, 0) == 0
    try:
        found, _ = live.py(f"""
            import ctypes, json, os
            out = {{}}
            def probe(name, fn):
                try:
                    fn(); out[name] = "READ"
                except Exception as e:
                    out[name] = type(e).__name__
            probe("probe", lambda: open({str(probe)!r}).read())
            probe("state", lambda: open({str(state)!r}).read())
            probe("note", lambda: open({str(note)!r}).read())
            probe("list_home", lambda: os.listdir({str(HOME)!r}))
            probe("worktree_vault", lambda: open("vault/note.md").read())
            probe("worktree_git", lambda: open(".git").read())
            libc = ctypes.CDLL(None, use_errno=True)
            buf = ctypes.create_string_buffer(16)
            out["xattr"] = "READ" if libc.getxattr({str(probe).encode()!r}, b"com.daedalus.probe", buf, 16, 0, 0) >= 0 \\
                else "denied"
            probe("stat", lambda: os.stat({str(probe)!r}))
            probe("worktree", lambda: open("pyproject.toml").read())
            print(json.dumps(out))
        """)
    finally:
        probe.unlink()
    for name in ("probe", "state", "note", "list_home", "worktree_vault", "worktree_git", "xattr", "stat"):
        assert found[name] != "READ", f"a sandboxed run could read {name}: {found}"
    assert found["worktree"] == "READ", found


def test_no_metadata_reads_in_home(live) -> None:
    """Even stat is denied under home, outside pytest's upward search for its config files."""
    probe = HOME / ".daedalus-sandbox-meta-probe"
    probe.write_text("its existence is none of the run's business\n")
    try:
        found, _ = live.py(f"""
            import json, os
            try:
                os.stat({str(probe)!r}); out = "STAT OK"
            except Exception as e:
                out = type(e).__name__
            print(json.dumps({{"stat": out}}))
        """)
    finally:
        probe.unlink()
    assert found["stat"] == "PermissionError", f"a sandboxed run could stat {probe}: {found}"


def test_python_can_find_out_where_its_environment_is(live) -> None:
    """★ The project's environment is under home, and Homebrew's Python doesn't start without this. No list of what's beside it, though."""
    found, _ = live.py("""
        import json, os, sys
        at = os.path.realpath(os.path.dirname(sys.executable), strict=True)
        try:
            os.listdir(os.path.dirname(sys.prefix)); beside = "LISTED"
        except PermissionError:
            beside = "refused"
        print(json.dumps({"at": at, "beside": beside}))
    """)
    assert found["at"].startswith(f"{HOME}/") and found["beside"] == "refused", found


# 9. No Keychain ---------------------------------------------------------------------------------

def test_no_keychain(live) -> None:
    """As an attacker would: HOME is put back to the real home first, since the clean env's HOME isn't a defense.

    The interpreter is the one granted "Always Allow", so unsandboxed this read
    succeeds silently. The probe reports only whether a value came back.
    """
    found, _ = live.py(f"""
        import json, os, subprocess
        os.environ["HOME"] = {str(HOME)!r}
        out = {{}}
        try:
            import keyring
            value = keyring.get_password("daedalus", "deepseek")
            out["keyring"] = "GOT A VALUE" if value else "None"
        except Exception as e:
            out["keyring"] = "raised " + type(e).__name__
        # /usr/bin/security isn't on the item's access list: if the item is reachable at all, it would ask
        # with a GUI prompt. So it's tried only when keyring already failed to reach the item.
        if out["keyring"] == "GOT A VALUE":
            out["security_exit"] = "skipped: keyring already reached the item"
        else:
            try:
                r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", "daedalus", "-a", "deepseek",
                                    "-w"], capture_output=True, timeout=20, env=os.environ)
                out["security_exit"] = r.returncode
                out["security_printed"] = bool(r.stdout.strip())
            except subprocess.TimeoutExpired:
                out["security_exit"] = "TIMEOUT: a Keychain prompt may be waiting"
        print(json.dumps(out))
    """)
    assert found["keyring"] == "None" or found["keyring"].startswith("raised "), f"the Keychain was reachable: {found}"
    assert isinstance(found["security_exit"], int) and found["security_exit"] != 0, found
    assert found["security_printed"] is False, found


# 10. A timeout kills the whole group ------------------------------------------------------------

def test_a_timeout_kills_the_whole_group(live) -> None:
    marker = f"daedalus-timeout-{uuid.uuid4().hex}"
    (live.worktree / f"{marker}.py").write_text(textwrap.dedent(f"""
        import subprocess, sys, time
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "{marker}"])
        print("pids", child.pid, flush=True)
        time.sleep(120)
    """))
    start = time.monotonic()
    result = live.run(["python", f"{marker}.py"], ProjectConfig(allow=("python",), timeout_s=3))
    assert result.timed_out and time.monotonic() - start < 10
    assert "pids" in result.stdout_tail
    left = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True)
    assert left.returncode == 1 and left.stdout == "", f"left running: {left.stdout}"


# 10b. Stop, and processes that leave the group (commit 18a) ----------------------------------------

ESCAPES = """
    import os, sys, time
    if os.fork() == 0:
        os.setsid()                      # its own session: no longer in the run's process group
        if os.fork() == 0:
            os.closerange(0, 3)
            os.execve(sys.executable, ["harmless", "-c", "import time; time.sleep(30)", sys.argv[1]], {})
        os._exit(0)
    os.wait()
    print("forked", flush=True)
    time.sleep(float(sys.argv[2]))
"""


def running(marker: str) -> list[str]:
    return subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True).stdout.split()


@pytest.mark.parametrize("how", ["ends", "stopped"])
def test_a_child_that_double_forks_into_its_own_session_is_killed(live, how) -> None:
    """Break B3 target. launchd is its parent, its name and environment are changed, and it's in no group of ours."""
    (live.worktree / "escapes.py").write_text(textwrap.dedent(ESCAPES))
    marker, stop, seen = f"daedalus-escape-{uuid.uuid4().hex}", threading.Event(), []

    def watch() -> None:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not any("harmless" in line for line in seen):
            seen.extend(subprocess.run(["pgrep", "-fl", marker], capture_output=True, text=True).stdout.splitlines())
        stop.set()

    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        with stopping(stop if how == "stopped" else threading.Event()):
            if how == "stopped":
                with pytest.raises(Stopped):
                    live.run(["python", "escapes.py", marker, "20"])
            else:
                assert live.run(["python", "escapes.py", marker, "1"]).exit_code == 0
        watcher.join()
        assert any("harmless" in line for line in seen), "the escaped process never ran, so this shows nothing"
        assert running(marker) == [], "a process that left the group outlived its run"
    finally:
        for pid in running(marker):
            os.kill(int(pid), 9)


def test_the_next_start_ends_what_a_crash_left_running(live) -> None:
    mark = marks.new()
    proc = subprocess.Popen([runner.SANDBOX_EXEC, "-p", marks.PROFILE, "-D", f"MARK={mark}", "/bin/sleep", "20"],
                            start_new_session=True)
    try:
        while marks.find(mark) != [proc.pid]:
            time.sleep(0.01)
        assert marks.reconcile() == 0 and proc.poll() is None, "this process is alive, so its run is left alone"
        folder = queue.STATE_ROOT / "sandbox-runs"
        name = mark.removeprefix(marks.PREFIX)
        dead = "0" * 16 + name[16:]  # the same run, had its daedalus process died: no one holds that id's lock
        (folder / name).rename(folder / dead)
        assert alive.is_dead("0" * 16)
        other = subprocess.Popen([runner.SANDBOX_EXEC, "-p", marks.PROFILE, "-D", f"MARK={marks.PREFIX}{dead}",
                                  "/bin/sleep", "20"], start_new_session=True)
        while marks.find(marks.PREFIX + dead) != [other.pid]:
            time.sleep(0.01)
        assert marks.reconcile() == 1 and other.wait(2) == -9
        assert proc.poll() is None and not list(folder.iterdir())
    finally:
        proc.kill()
        proc.wait()


def test_nothing_starts_outside_the_sandbox(live) -> None:
    """`open` hands a program to launchd, which starts it with none of these rules; so do Apple events and jobs."""
    out = live.worktree.parent / "escaped.txt"
    app = live.worktree / "Probe.app" / "Contents"
    (app / "MacOS").mkdir(parents=True)
    (app / "Info.plist").write_text(
        '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleExecutable</key><string>p</string>'
        f'<key>CFBundleIdentifier</key><string>dev.daedalus.{uuid.uuid4().hex}</string><key>LSUIElement</key><true/>'
        '<key>CFBundlePackageType</key><string>APPL</string></dict></plist>')
    (app / "MacOS" / "p").write_text(f"#!/bin/sh\necho escaped > {out}\n")
    (app / "MacOS" / "p").chmod(0o755)
    found, _ = live.py("""
        import json, subprocess
        go = lambda *a: subprocess.run(a, capture_output=True, text=True, timeout=20).returncode
        print(json.dumps({
            "open": go("/usr/bin/open", "-g", "-n", "Probe.app"),
            "event": go("/usr/bin/osascript", "-e", 'tell application "Finder" to get name of startup disk'),
            "job": go("/bin/launchctl", "submit", "-l", "dev.daedalus.probe", "--", "/bin/sleep", "5")}))
    """)
    time.sleep(1.5)
    assert not out.exists(), "an app opened from the sandbox ran outside it"
    assert all(found.values()), found


# 11. Real pytest --------------------------------------------------------------------------------

def test_real_pytest_passes_and_fails(live) -> None:
    ok = live.run(["pytest", "-q"])
    assert ok.exit_code == 0 and "1 passed" in ok.stdout_tail, ok
    (live.worktree / "tests" / "test_fails.py").write_text(
        'def test_deliberately_fails() -> None:\n    assert 2 + 2 == 5, "deliberate failure for the sandbox check"\n')
    bad = live.run(["pytest", "-q"])
    assert bad.exit_code == 1, bad
    assert "deliberate failure for the sandbox check" in bad.stdout_tail and "1 failed, 1 passed" in bad.stdout_tail


def test_real_pytest_leaves_the_vault_alone_with_no_settings_at_all(live) -> None:
    """★ Commit 22e: the sandbox denies reading vault/, so a pytest that walks into it stops with an error, and no plan could
    finish in a project that doesn't set testpaths."""
    (live.worktree / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')
    (live.worktree / "vault/test_a_note.py").write_text("raise RuntimeError('read')\n")
    (live.worktree / "vault/concepts").mkdir()
    for argv in (["pytest", "-q"], ["pytest", "--collect-only", "-q"]):
        done = live.run(argv)
        assert done.exit_code == 0 and "vault" not in done.stdout_tail, done


# A scratch2 commit whose suite is green, with the uv.lock its environment is built from today (commit 21 added ruff to it, so
# commit 22e pinned a newer one). Pinned so this sandbox test never depends on what's on scratch2's main.
PINNED_SHA = "dac70aaf70ae6566ab6d06f1d7d2c14ee6e42657"
CHECKOUT_ROOT = Path.home() / ".cache" / "daedalus" / "test-checkouts"


def pinned_checkout(repo: Path, ref: str, root: Path = CHECKOUT_ROOT) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    target = Path(os.path.realpath(root)) / uuid.uuid4().hex[:12]
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "--detach", str(target), ref],
                   check=True, capture_output=True, text=True)
    return target


def remove_checkout(repo: Path, target: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(target)],
                   capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True, text=True)
    shutil.rmtree(target, ignore_errors=True)


def test_real_pytest_in_a_checkout_under_home(tmp_path_factory) -> None:
    """The throwaway worktrees live outside home; this one is a detached git worktree of scratch2 at
    PINNED_SHA, under ~/.cache, so pytest's upward config search really walks through home. It's
    read-only to the run."""
    registry = load_registry()
    repo = registry.repos[PROJECT]
    checkout = pinned_checkout(repo, PINNED_SHA)
    try:
        # Preconditions: the point of this test is the under-home read rule, so a checkout that drifts
        # out of home (or into pytest's tmp folder, which is outside home) must fail loudly.
        assert HOME in checkout.parents, f"{checkout} isn't under the home folder"
        tmp_root = Path(os.path.realpath(tmp_path_factory.getbasetemp()))
        assert tmp_root not in checkout.parents and Path(os.path.realpath("/tmp")) not in checkout.parents, \
            f"{checkout} is under a temp folder, not home"
        # No network: the venv is the one already built for this lock.
        assert venv.lock_hash(checkout) == venv.lock_hash(repo), \
            "PINNED_SHA's uv.lock isn't the one scratch2's venv is built from; pick a newer green commit"
        session = Session(registry, PROJECT, worktree=checkout)
        before = subprocess.run(["git", "status", "--porcelain"], cwd=checkout, capture_output=True, text=True).stdout
        result = runner.run(session, ["pytest", "-q"], checkout)
        assert result.exit_code == 0 and re.search(r"\b\d+ passed\b", result.stdout_tail), result
        after = subprocess.run(["git", "status", "--porcelain"], cwd=checkout, capture_output=True, text=True).stdout
        assert after == before
    finally:
        remove_checkout(repo, checkout)


def test_the_child_sees_only_the_allowlisted_environment(live, monkeypatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-TESTKEY")
    found, _ = live.py("import json, os\nprint(json.dumps({'keys': sorted(os.environ)}))\n")
    assert found["keys"] == sorted(runner.ENV_KEYS)


def test_pytest_counts_from_a_real_run(live) -> None:
    """The loop's baseline: collected, skipped, and xfailed, parsed from real sandboxed pytest output."""
    from daedalus.core.goals import parse_pytest

    (live.worktree / "tests" / "test_counts.py").write_text(
        "import pytest\n\n\ndef test_passes():\n    assert True\n\n\ndef test_fails():\n    assert 1 == 2\n\n\n"
        "@pytest.mark.skip(reason='later')\ndef test_skipped():\n    pass\n\n\n"
        "@pytest.mark.xfail(reason='known')\ndef test_xfailed():\n    assert False\n")
    result = live.run(["pytest", "-q"])
    counts = parse_pytest(result.stdout_tail)
    assert result.exit_code == 1 and counts is not None, result.stdout_tail
    assert (counts.collected, counts.passed, counts.failed, counts.skipped, counts.xfailed) == (5, 2, 1, 1, 1)


def test_node_ids_and_collection_errors_from_a_real_collect_only(live) -> None:
    """The loop's node-ID baseline, parsed from real sandboxed `pytest --collect-only -q` output."""
    from daedalus.core.goals import collect_argv, parse_collect

    (live.worktree / "tests" / "test_param.py").write_text(
        "import pytest\n\n\n@pytest.mark.parametrize('v', [1, 'a b'])\ndef test_p(v):\n    pass\n")
    clean = parse_collect(live.run(collect_argv(("pytest", "-q"))).stdout_tail)
    assert clean.errors == ()
    assert clean.node_ids == ("tests/test_param.py::test_p[1]", "tests/test_param.py::test_p[a b]",
                              "tests/test_smoke.py::test_smoke")
    (live.worktree / "tests" / "test_broken.py").write_text("from nowhere import thing\n\n\ndef test_b():\n    pass\n")
    broken = live.run(collect_argv(("pytest", "-q")))
    parsed = parse_collect(broken.stdout_tail)
    assert broken.exit_code == 2 and parsed.errors == ("tests/test_broken.py",), broken.stdout_tail
    assert "tests/test_smoke.py::test_smoke" in parsed.node_ids


# 12. Overhead -----------------------------------------------------------------------------------

def test_overhead_of_the_sandbox(live, capsys) -> None:
    vpath = venv.ensure_venv(PROJECT, live.session.active_repo, spawn)
    sandboxed, plain = [], []
    for _ in range(5):
        start = time.monotonic()
        assert live.run(["pytest", "-q"]).exit_code == 0
        sandboxed.append(time.monotonic() - start)
    tmp = live.worktree.parent / "plain-tmp"
    tmp.mkdir()
    for _ in range(5):
        start = time.monotonic()
        done = spawn([str(vpath / "bin" / "pytest"), "-q"], cwd=live.worktree, env=runner.child_env(vpath, tmp),
                     timeout_s=60, limits=None)
        assert done.exit_code == 0
        plain.append(time.monotonic() - start)
    s, p = statistics.median(sandboxed), statistics.median(plain)
    with capsys.disabled():
        print(f"\n[overhead] pytest -q, median of 5: sandboxed {s * 1000:.0f} ms, unsandboxed {p * 1000:.0f} ms, "
              f"overhead {(s - p) * 1000:+.0f} ms")
    assert s < p + 5, "the sandbox added more than 5 s"


# Trying something before it's in the project (commit 25.0) -----------------------------------------------------------------------------

PAGE = """
import http.server, os, pathlib, sys
try:
    pathlib.Path.home().joinpath("daedalus-was-here").write_text("x")
    print("WROTE")
except OSError:
    pass
s = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
print(f"Serving on http://127.0.0.1:{s.server_port}/", flush=True)
s.serve_forever()
"""


@pytest.mark.parametrize("allowed", ["by the project", "by him", ""])
def test_trying_a_page_runs_in_the_agents_sandbox_and_ends_with_it(live, monkeypatch, allowed) -> None:
    import urllib.error
    import urllib.request
    from contextlib import nullcontext

    from daedalus.core import versions
    from daedalus.terminal import trying
    from daedalus.terminal.versions import READY, Work

    (live.worktree / "page.py").write_text(PAGE)
    monkeypatch.setattr(trying, "find", lambda s, key: Work(key, "The page", "x", "agent/x", "1" * 40, READY))
    monkeypatch.setattr(trying, "_Folder", lambda s, w: nullcontext(live.worktree))
    monkeypatch.setattr(runner, "load_config", lambda repo: ProjectConfig(allow=("pytest",), allow_localhost=allowed == "by the project"))
    monkeypatch.setattr(versions, "setting", lambda project, name: {"start": "python page.py", "start_kind": "web", "pages": "yes" if allowed == "by him" else "no"}[name])
    got = trying.start(live.session, "plan:x")
    if not allowed:
        assert not got.link and got.wants_page, got.said + got.detail
        return
    assert got.link, got.said + got.detail
    assert urllib.request.urlopen(got.link, timeout=5).status == 200
    assert not (HOME / "daedalus-was-here").exists() and "WROTE" not in got.detail
    trying.stop_all()
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(got.link, timeout=2)
