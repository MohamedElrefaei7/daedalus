"""Uploads (commit 14b): POST /api/upload streams one file to a private temp folder, counting bytes, and runs /add
on it through the registry. The client's filename is only ever a basename."""

from __future__ import annotations

import asyncio
import shlex

import pytest
from web_helpers import HOST, ORIGIN, PORT, TOKEN, client, make_server, spy_registry, tab, text_of, until

from daedalus.web import server as web
from daedalus.web.server import UploadRefused, create_app, upload_name

TEXT = "# Field notes\n\nThe quake catalogue is fetched nightly; magnitudes are stored as given by USGS.\n"


def post(c, name: str, data: bytes, **headers):
    return c.post("/api/upload", files={"file": (name, data, "text/markdown")},
                  headers={"authorization": f"Bearer {TOKEN}", "origin": ORIGIN, **headers})


def sources(w) -> dict[str, str]:
    folder = w.alpha / "sources"
    return {p.name: p.read_text() for p in folder.glob("*.md")} if folder.is_dir() else {}


def test_an_upload_runs_add_through_the_registry(gworld, fake) -> None:
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        r = post(c, "field-notes.md", TEXT.encode())
        added = until(ws, lambda m: m["type"] == "notice" and "added" in m["html"])
    assert r.status_code == 200 and r.json() == {"ok": True, "name": "field-notes.md"}
    ((name, rest),) = calls
    path = shlex.split(rest)[0]
    assert name == "/add" and path.endswith("/field-notes.md") and path.startswith(str(gworld.root / "uploads"))
    assert "→ added alpha:sources/field-notes.md" in text_of([added]) and "from field-notes.md" in text_of([added])
    (note,) = sources(gworld).values()
    assert "original_name: \"field-notes.md\"" in note and "USGS" in note
    assert list((gworld.root / "uploads").iterdir()) == [], "the temp folder is gone"


def test_the_upload_filename_is_never_a_path(gworld, fake) -> None:
    """Break 3 target: `../../escape.md` lands as escape.md inside the temp folder, never two levels up."""
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c):
        r = post(c, "../../escape.md", TEXT.encode())
        assert r.status_code == 200 and r.json()["name"] == "escape.md"
        for bad in ("..", "...", "a/..", "./"):
            refused = post(c, bad, TEXT.encode())
            assert refused.status_code == 400, bad
    assert not (gworld.root / "escape.md").exists() and not (gworld.root.parent / "escape.md").exists()
    (note,) = sources(gworld).values()
    assert "original_name: \"escape.md\"" in note
    for bad in ("", " ", ".", "..", "....", "a\x00b.md", "tab\there.md", "x\x7f.md", "é" * 200 + ".md"):
        with pytest.raises(UploadRefused):
            upload_name(bad)
    assert upload_name("C:\\Users\\me\\report.pdf") == "report.pdf"
    assert upload_name("/etc/passwd") == "passwd" and upload_name("notes v2.md") == "notes v2.md"


def _multipart(boundary: str, name: str, chunks: int, size: int):
    yield (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
           "Content-Type: application/octet-stream\r\n\r\n").encode()
    for _ in range(chunks):
        yield b"x" * size
    yield f"\r\n--{boundary}--\r\n".encode()


def _drive(srv, body, content_length: int | None = None) -> tuple[int, int]:
    """Call the ASGI app directly with a body that arrives chunk by chunk; returns (status, bytes the app pulled)."""
    app = create_app(srv)
    chunks = iter(body)
    pulled = 0
    messages: list[dict] = []

    async def receive():
        nonlocal pulled
        try:
            chunk = next(chunks)
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}
        pulled += len(chunk)
        return {"type": "http.request", "body": chunk, "more_body": True}

    async def send(message):
        messages.append(message)

    headers = [(b"host", HOST.encode()), (b"origin", ORIGIN.encode()), (b"authorization", f"Bearer {TOKEN}".encode()),
               (b"content-type", b"multipart/form-data; boundary=BOUNDARY")]
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": "/api/upload", "raw_path": b"/api/upload", "query_string": b"", "root_path": "",
             "headers": headers, "server": ("127.0.0.1", PORT), "client": ("127.0.0.1", 50000)}
    asyncio.run(app(scope, receive, send))
    start = next(m for m in messages if m["type"] == "http.response.start")
    return start["status"], pulled


def test_oversize_uploads_are_refused_while_streaming(gworld, fake) -> None:
    """Break 4 target: a 4 MB body against a 256 KB limit is refused after about the limit, not after all of it."""
    limit, chunk, n = 256 * 1024, 64 * 1024, 64
    srv = make_server(gworld, fake, upload_max_bytes=limit)
    status, pulled = _drive(srv, _multipart("BOUNDARY", "big.md", n, chunk))
    assert status == 413
    assert pulled <= limit + web.UPLOAD_OVERHEAD + chunk, f"read {pulled:,} bytes of {n * chunk:,} before refusing"
    assert pulled < n * chunk // 4
    # A declared length over the limit is refused before a byte is read.
    status, pulled = _drive(srv, _multipart("BOUNDARY", "big.md", n, chunk), content_length=n * chunk + 300)
    assert (status, pulled) == (413, 0)
    assert list((gworld.root / "uploads").iterdir()) == [], "nothing is left behind"
    assert srv.upload_max_bytes == limit and web.MAX_INPUT_BYTES == 25 * 1024 * 1024, "commit 9's limit by default"


def test_uploads_need_the_token_and_the_origin(gworld, fake) -> None:
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    with client(srv) as c:
        files = {"file": ("x.md", TEXT.encode(), "text/markdown")}
        assert c.post("/api/upload", files=files, headers={"origin": ORIGIN}).status_code == 401
        assert c.post("/api/upload", files=files, headers={"authorization": f"Bearer {TOKEN}"}).status_code == 403
        assert c.post("/api/upload", files=files, headers={"authorization": f"Bearer {TOKEN}",
                                                            "origin": "https://evil.example"}).status_code == 403
        bad = c.post("/api/upload", content=b"x", headers={"authorization": f"Bearer {TOKEN}", "origin": ORIGIN,
                                                            "content-type": "text/plain"})
        assert bad.status_code == 400
        garbled = c.post("/api/upload", content=b"--B\r\nnot a header line at all\r\n\r\n\x00" * 3,
                         headers={"authorization": f"Bearer {TOKEN}", "origin": ORIGIN,
                                  "content-type": "multipart/form-data; boundary=B"})
        assert garbled.status_code == 400
    assert calls == [] and sources(gworld) == {}
