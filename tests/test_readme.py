"""The README's commands, links and pictures work for somebody who has never run Daedalus.

★ The commands are the README's own, run word for word in an empty home folder with none of Mohamed's settings, in a clone of what git keeps.
DeepSeek's key goes into a pretend Keychain, ``claude`` is a pretend program, the browser is one that writes down the address, and everything
the finished program would send goes to a dead address. No model is called.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
README = REPO / "README.md"
KEYRING = '''import json, os
from keyring.backend import KeyringBackend
AT = os.path.expanduser("~/pretend-keychain.json")
class Pretend(KeyringBackend):
    priority = 1
    def _all(self): return json.load(open(AT)) if os.path.exists(AT) else {}
    def get_password(self, s, u): return self._all().get(f"{s}/{u}")
    def set_password(self, s, u, p): json.dump({**self._all(), f"{s}/{u}": p}, open(AT, "w"))
    def delete_password(self, s, u): raise NotImplementedError
'''


def commands(text: str) -> list[str]:
    part = re.search(r"(?msi)^## Run it$(.*?)(?=^## |\Z)", text)
    block = part and re.search(r"(?ms)^```sh\n(.*?)^```$", part[1])
    return [ln for ln in block[1].splitlines() if ln.strip() and not ln.startswith("#")] if block else []


def git(at: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(at), "-c", "user.name=Test", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


@pytest.fixture
def stranger(tmp_path):
    """An empty home folder, and GitHub's address leading to a copy of what git keeps here, as it is now."""
    home, github, bin_ = tmp_path / "home", tmp_path / "github", tmp_path / "bin"
    for d in (home, github, bin_, tmp_path / "py"):
        d.mkdir()
    for rel in subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], check=True, capture_output=True, text=True).stdout.split("\0"):
        if rel and (REPO / rel).is_file():
            (github / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / rel, github / rel)
    git(github, "init", "-q", "-b", "master")
    git(github, "add", "-A", "-f")
    git(github, "commit", "-q", "-m", "all of it")
    (home / ".gitconfig").write_text(f'[user]\n\tname = A Stranger\n\temail = stranger@example.com\n[url "file://{github}"]\n'
                                     "\tinsteadOf = https://github.com/MohamedElrefaei7/daedalus.git\n[init]\n\tdefaultBranch = main\n")
    (tmp_path / "py/pretend.py").write_text(KEYRING)
    (bin_ / "open-page").write_text(f'#!/bin/sh\nprintf %s "$1" > "{tmp_path}/opened"\n')
    (bin_ / "claude").write_text('#!/bin/sh\necho \'{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "firstParty"}\'\n')
    for f in bin_.iterdir():
        f.chmod(0o755)

    def real(*argv: str) -> str:
        return subprocess.run(argv, check=True, capture_output=True, text=True).stdout.strip()

    nowhere = "http://127.0.0.1:9"  # nothing listens there: whatever would be sent stays here
    env = {"HOME": str(home), "PATH": f"{bin_}:{Path(shutil.which('uv')).parent}:/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
           "UV_CACHE_DIR": real("uv", "cache", "dir"), "UV_PYTHON_INSTALL_DIR": real("uv", "python", "dir"), "PYTHONPATH": str(tmp_path / "py"),
           "PYTHON_KEYRING_BACKEND": "pretend.Pretend", "BROWSER": str(bin_ / "open-page")}
    return tmp_path, home, env, {"HTTPS_PROXY": nowhere, "HTTP_PROXY": nowhere, "NO_PROXY": "127.0.0.1"}


def look(tmp: Path, proc: subprocess.Popen) -> dict:
    """The page as it opens, and the list behind Setup."""
    until = time.monotonic() + 60
    while not (tmp / "opened").exists() or not (tmp / "opened").read_text():
        assert proc.poll() is None and time.monotonic() < until, f"the page didn't open:\n{(tmp / 'said').read_text()}"
        time.sleep(0.1)
    link, token = (tmp / "opened").read_text().split("#t=")
    straight = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    assert b"/static/workspace.js" in straight.open(link, timeout=10).read()

    def ask() -> dict:
        return json.load(straight.open(urllib.request.Request(f"{link}api/checkup", headers={"Authorization": f"Bearer {token}"}), timeout=30))

    found = ask()
    while time.monotonic() < until and "claude" in tmp.name and not any(r["key"] == "claude" for r in found["rows"]):
        time.sleep(0.2)  # it's asked in the background
        found = ask()
    return found


def follow(stranger, lines: list[str]) -> dict:
    """Each command as it's written. The last one is the page, which stays open until Ctrl-C."""
    tmp, home, env, sends_nowhere = stranger
    at = tmp
    for line in lines[:-1]:
        if line.startswith("cd "):
            at = at / line[3:].strip()
            assert at.is_dir(), f"{line}: there's no such folder"
            continue
        # No terminal of its own, so the key is typed on standard input instead of at the hidden prompt.
        done = subprocess.run(["/bin/sh", "-c", line], cwd=at, env=env, input="sk-not-a-real-key-0000\n", capture_output=True, text=True, timeout=300, start_new_session=True)
        assert done.returncode == 0, f"{line}\n{done.stdout}\n{done.stderr}"
    with open(tmp / "said", "w") as said:
        proc = subprocess.Popen(["/bin/sh", "-c", f"exec {lines[-1]}"], cwd=at, env={**env, **sends_nowhere}, stdin=subprocess.DEVNULL, stdout=said, stderr=said, start_new_session=True)
    try:
        return look(tmp, proc)
    finally:
        for how in (signal.SIGINT, signal.SIGKILL):
            try:
                os.killpg(proc.pid, how)
                proc.wait(20)
                break
            except (ProcessLookupError, subprocess.TimeoutExpired):
                continue


def test_a_stranger_can_run_the_readmes_commands(stranger) -> None:
    lines = commands(README.read_text("utf-8"))
    assert lines, "the README has no commands under “Run it”"
    found = follow(stranger, lines)
    tmp, home, *_ = stranger
    assert not {"key", "claude"} & {r["key"] for r in found["rows"]}, found["rows"]
    assert (home / "daedalus/shared/AGENTS.md").is_file() and (home / ".config/daedalus/vaults.toml").is_file()
    assert "daedalus ui · my-project" in (tmp / "said").read_text()


def test_without_a_key_and_without_claude_the_page_opens_and_says_so(stranger, tmp_path) -> None:
    tmp, home, env, nowhere = stranger
    (tmp / "bin/claude").write_text("#!/bin/sh\necho '{\"loggedIn\": false}'\n")
    env["DEEPSEEK_API_KEY"] = ""
    lines = [ln for ln in commands(README.read_text("utf-8")) if "daedalus.secrets" not in ln]
    renamed = tmp.with_name("claude-signed-out")  # look() waits for Claude's row
    renamed.symlink_to(tmp)
    found = follow((renamed, home, env, nowhere), lines)
    rows = {r["key"]: r for r in found["rows"]}
    assert "daedalus.secrets set deepseek" in rows["key"]["how"] and "claude auth login" in rows["claude"]["how"]
    assert [r["key"] for r in found["rows"]][:2] == ["key", "claude"], "what's missing comes first"
    assert "daedalus.secrets set deepseek" in (tmp / "said").read_text()


def test_every_link_and_picture_in_the_readme_is_there() -> None:
    text = README.read_text("utf-8")
    kept = set(subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], check=True, capture_output=True, text=True).stdout.split("\0"))
    prose = re.sub(r"(?ms)^```.*?^```$", "", text)
    sections = {re.sub(r"[^\w\- ]", "", h.lower()).strip().replace(" ", "-") for h in re.findall(r"(?m)^#{1,6} (.+)$", prose)}
    for target in [*re.findall(r"\]\(\s*<?([^)\s>]+)", prose), *re.findall(r"""(?:src|href|srcset|poster)=["']([^"' ]+)""", prose)]:
        file, _, name = target.partition("#")
        if re.match(r"[a-z]+:", target):
            assert target.startswith(("https://", "mailto:")), f"{target}: not a link a visitor can follow"
        elif file:
            rel = os.path.normpath(file)
            assert rel in kept or any(k.startswith(rel + "/") for k in kept), f"{target} isn't in the repo"
        else:
            assert name in sections, f"#{name}: there's no such heading"


def test_nothing_is_left_for_mohamed_to_write() -> None:
    assert "WRITE:" not in README.read_text("utf-8"), "the README still has parts to write"
