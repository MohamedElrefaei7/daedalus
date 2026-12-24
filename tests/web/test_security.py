"""The browser server's security (commit 14a, C2). Every page Mohamed visits can send requests to localhost, and this
server approves plans, writes the vault, and spends money."""

from __future__ import annotations

import json
import os
import socket
import stat

import pytest
from fakes import TEST_KEY, reply_chunks
from starlette.websockets import WebSocketDisconnect
from web_helpers import HOST, ORIGIN, PORT, TOKEN, client, idle_after_job, make_server, recv, say, tab

from daedalus.web import render, server as srv_mod

BEARER = {"authorization": f"Bearer {TOKEN}"}


def test_the_server_listens_on_loopback_only(gworld, fake, memory_keyring, state_root) -> None:
    """Break 1 target."""
    sock = srv_mod.loopback_socket()
    try:
        assert sock.getsockname()[0] == "127.0.0.1" and sock.family == socket.AF_INET
    finally:
        sock.close()
    memory_keyring.set_password("daedalus", "deepseek", TEST_KEY)
    served, printed = [], []
    (gworld.root / "state.json").write_text(json.dumps({"active": "alpha"}))

    def serve(asgi, sock, server):
        served.append((sock.getsockname(), server.port, server.hosts()))

    code = srv_mod.main(["--no-browser", "--registry", str(gworld.registry_path), "--state",
                         str(gworld.root / "state.json"), "--config", str(gworld.root / "none.toml")],
                        transport=fake.transport, out=printed.append, serve=serve)
    assert code == 0
    ((addr, port), _, hosts), = served
    assert addr == "127.0.0.1" and hosts == {f"127.0.0.1:{port}", f"localhost:{port}"}
    url = next(line for line in printed if "#t=" in line).split()[-1]
    assert url.startswith(f"http://127.0.0.1:{port}/#t=") and len(url.split("#t=")[1]) == 43, "32 bytes, once"


def test_one_server_per_user_a_second_launch_opens_the_first(gworld, fake, memory_keyring, state_root) -> None:
    memory_keyring.set_password("daedalus", "deepseek", TEST_KEY)
    (gworld.root / "state.json").write_text(json.dumps({"active": "alpha"}))
    argv = ["--registry", str(gworld.registry_path), "--state", str(gworld.root / "state.json"), "--config",
            str(gworld.root / "none.toml")]
    opened, second = [], {}

    def serve(asgi, sock, server):
        mode = stat.S_IMODE(os.stat(srv_mod.lock_path()).st_mode)
        printed: list[str] = []
        second["code"] = srv_mod.main(argv, transport=fake.transport, open_browser=opened.append,
                                      out=printed.append, serve=lambda *a: pytest.fail("a second server started"))
        second["printed"], second["mode"], second["port"] = printed, mode, server.port

    assert srv_mod.main(["--no-browser", *argv], transport=fake.transport, out=lambda s: None, serve=serve) == 0
    assert second["code"] == 0 and second["mode"] == 0o600
    assert "already running" in second["printed"][0]
    assert opened == [second["printed"][0].split()[-1]] and f"127.0.0.1:{second['port']}/#t=" in opened[0]
    fd, running = srv_mod.take_lock()
    assert fd is not None and running is None, "the first server released the lock when it stopped"
    srv_mod.release_lock(fd)


def test_a_socket_without_the_token_is_closed(gworld, fake) -> None:
    """Break 2 target: no token in the first message within the timeout, a wrong one, or another message first."""
    srv = make_server(gworld, fake, auth_timeout=0.3)
    with client(srv) as c:
        for first in (None, {"v": 1, "type": "auth", "token": "x" * 43}, {"v": 1, "type": "say", "text": "hi"},
                      {"v": 1, "type": "auth", "token": TOKEN[:-1] + "u"}):
            with c.websocket_connect(f"ws://{HOST}/ws", headers={"origin": ORIGIN}) as ws:
                if first is not None:
                    ws.send_json(first)
                with pytest.raises(WebSocketDisconnect) as e:
                    recv(ws, timeout=3)
                assert e.value.code == 4401
        assert srv.live is None and not srv.tabs


def test_a_wrong_origin_is_refused(gworld, fake) -> None:
    """Break 3 target: a POST from https://evil.example (or with no Origin) does nothing; the WebSocket too."""
    srv = make_server(gworld, fake)
    with client(srv) as c:
        for headers in ({"origin": "https://evil.example"}, {}, {"origin": "http://localhost:1"},
                        {"origin": f"https://{HOST}"}):
            r = c.post("/api/shutdown", headers={**BEARER, **headers})
            assert r.status_code == 403, headers
        assert srv.exit_reason is None
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect(f"ws://{HOST}/ws", headers={"origin": "https://evil.example"}):
                pass
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect(f"ws://{HOST}/ws"):
                pass
        assert c.post("/api/shutdown", headers={**BEARER, "origin": ORIGIN}).status_code == 200
        assert srv.exit_reason == "shutdown"


def test_a_wrong_host_is_refused(gworld, fake) -> None:
    """Break 4 target: DNS rebinding. Only 127.0.0.1:<port> and localhost:<port>."""
    srv = make_server(gworld, fake)
    with client(srv) as c:
        for host in (f"attacker.example:{PORT}", "127.0.0.1", f"127.0.0.1:{PORT + 1}", f"localhost.evil:{PORT}"):
            assert c.get("/", headers={"host": host}).status_code == 403, host
            assert c.get("/api/hello", headers={**BEARER, "host": host}).status_code == 403, host
        assert c.get("/", headers={"host": f"localhost:{PORT}"}).status_code == 200
        assert c.get("/api/hello", headers=BEARER).status_code == 200


def test_api_requests_need_the_bearer_token(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    with client(srv) as c:
        assert c.get("/api/hello").status_code == 401
        assert c.get("/api/hello", headers={"authorization": f"Bearer {TOKEN}x"}).status_code == 401
        assert c.post("/api/shutdown", headers={"origin": ORIGIN}).status_code == 401
        assert srv.exit_reason is None
        assert c.get("/api/hello", headers=BEARER).json()["project"] == "alpha"


CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'")


def test_every_response_has_the_csp_and_no_cors_headers(gworld, fake) -> None:
    """Break 6 target."""
    srv = make_server(gworld, fake)
    with client(srv) as c:
        responses = [c.get("/"), c.get("/classic"), c.get("/static/michroma.woff2"), c.get("/static/app.js"), c.get("/static/style.css"), c.get("/user.css"),
                     c.get("/api/hello"), c.get("/api/hello", headers=BEARER), c.get("/nope"),
                     c.get("/static/../server.py"), c.get("/", headers={"host": "evil.example"}),
                     c.post("/api/shutdown", headers={"origin": "https://evil.example"}),
                     c.options("/api/shutdown", headers={"origin": "https://evil.example",
                                                         "access-control-request-method": "POST"}),
                     c.get("/api/hello", headers={**BEARER, "origin": "https://evil.example"})]
    for r in responses:
        assert r.headers.get("content-security-policy") == CSP, (r.url, r.status_code)
        assert r.headers.get("x-content-type-options") == "nosniff" and r.headers.get("x-frame-options") == "DENY"
        assert not [h for h in r.headers if h.lower().startswith("access-control-")], (r.url, r.headers)


def test_the_page_has_no_inline_script_or_style(gworld, fake) -> None:
    import re

    for name in ("index.html", "classic.html"):
        page = (srv_mod.STATIC / name).read_text()
        assert not re.search(r"<script(?![^>]*\bsrc=)", page), "every script is a file"
        assert "<style" not in page and " style=" not in page and "javascript:" not in page
        assert not re.search(r"\bon[a-z]+=", page), "no inline event handlers"
    for js in srv_mod.STATIC.glob("*.js"):
        text = js.read_text()
        assert "eval(" not in text and "new Function" not in text and ".style." not in text, js.name
    app = (srv_mod.STATIC / "app.js").read_text()
    assert [line.strip() for line in app.splitlines() if "innerHTML =" in line] == [
        "div.innerHTML = html;", "c.content.innerHTML = m.html; // server-rendered: escaped, links limited to http, "
        "https, mailto"], "the page inserts HTML only from the server's renderer"


ATTACK = 'Look: <img src=x onerror=alert(1)> and [click me](javascript:alert(1)) <script>alert(2)</script>'


def test_model_output_is_never_live_html(gworld, fake) -> None:
    """Break 5 target: the reply's HTML is rendered on the server, escaped, with only http/https/mailto links."""
    fake.responses.append(reply_chunks(ATTACK + " [ok](https://example.com)"))
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        say(ws, "hi")
        msgs = idle_after_job(ws)
    (done,) = [m for m in msgs if m["type"] == "message_done"]
    out = done["html"]
    assert "<img" not in out and "<script" not in out and "javascript:" not in out.replace(
        "[click me](javascript:alert(1))", "")
    assert "&lt;img src=x onerror=alert(1)&gt;" in out and "&lt;script&gt;" in out
    assert '<a href="https://example.com" rel="noopener noreferrer" target="_blank">ok</a>' in out
    for bad in ("<img src=x onerror=alert(1)>", "[x](javascript:alert(1))", "[x](JAVASCRIPT:alert(1))",
                "[x](data:text/html,<script>alert(1)</script>)", "[x](vbscript:msgbox)", "![i](x.png)"):
        html = render.markdown(bad)
        assert "<img" not in html and "href=" not in html, (bad, html)
