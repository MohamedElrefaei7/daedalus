"""Open the demo for a recording: ``scripts/record``.

★ A window without an address bar, because the address holds the page's token. Its Chrome profile is new and thrown away afterwards, so no
bookmark, extension or account of his shows. Nothing is recorded here: he does that himself.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from daedalus import places

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SIZE = (1440, 900)


def command(chrome: str, url: str, profile: str) -> list[str]:
    return [chrome, f"--app={url}", f"--window-size={SIZE[0]},{SIZE[1]}", "--window-position=0,0", f"--user-data-dir={profile}", "--force-dark-mode",
            "--disable-extensions", "--disable-sync", "--disable-notifications", "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
            "--use-mock-keychain", "--password-store=basic"]


def end(*_: object) -> None:
    raise KeyboardInterrupt


def main() -> int:
    if places.root() == Path.home() or not (places.root() / ".daedalus-demo").is_file():
        print("There's no demo yet. Make it with scripts/demo.")
        return 1
    chrome = os.environ.get("DAEDALUS_CHROME", CHROME)
    if not shutil.which(chrome):
        print("Google Chrome isn't on this computer, and the window needs it.")
        return 1
    page = subprocess.Popen([sys.executable, "-m", "daedalus.terminal.repl", "ui", "--no-browser"], stdout=subprocess.PIPE, text=True,
                            start_new_session=True)  # a Ctrl-C comes here first, so the page hears of it once, below
    window = None
    for s in (signal.SIGTERM, signal.SIGHUP):  # the terminal's window closed: the page and Chrome end too
        signal.signal(s, end)
    try:
        with tempfile.TemporaryDirectory(prefix="daedalus-record-", ignore_cleanup_errors=True) as profile:
            for line in page.stdout or ():
                if "#t=" not in line:
                    print(line, end="", flush=True)
                    continue
                window = subprocess.Popen(command(chrome, line.split()[-1], profile), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                print("The demo is open. Record its window with ⌘⇧5. Press Ctrl-C here when you're done.", flush=True)
            page.wait()
            if window is not None:
                window.terminate()
                window.wait(10)
    except KeyboardInterrupt:
        pass
    finally:
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):  # uv sends the same one again
            signal.signal(s, signal.SIG_IGN)
        for p in (window, page):
            if p is not None and p.poll() is None:
                p.send_signal(signal.SIGTERM if p is window else signal.SIGINT)
                try:
                    p.wait(20)
                except subprocess.TimeoutExpired:
                    p.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
