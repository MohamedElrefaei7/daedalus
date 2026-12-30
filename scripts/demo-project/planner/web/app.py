"""Answers the browser: which page, and what's on it."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from planner.data import shelf
from planner.routing.search import find
from planner.web import forms, pages


def answer(path: str, query: str = "") -> tuple[HTTPStatus, str]:
    """The status and the whole page for an address."""
    if path == "/":
        return HTTPStatus.OK, pages.page(pages.search(**shelf.get("last_search", {})))
    if path == "/trip":
        return _trip(forms.fields(query))
    return HTTPStatus.NOT_FOUND, pages.page(pages.wrong("There's no such page."))


def _trip(typed: dict[str, str]) -> tuple[HTTPStatus, str]:
    try:
        asked = forms.read(typed)
    except forms.Wrong as e:
        return HTTPStatus.BAD_REQUEST, pages.page(pages.search() + pages.wrong(str(e)))
    again = {"start": asked.start, "end": asked.end, "after": typed["after"].strip()}
    shelf.put("last_search", again)
    found = find(asked.start, asked.end, asked.after)
    return HTTPStatus.OK, pages.page(pages.search(**again) + (pages.trip(found) if found else pages.nothing(asked)))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        at = urlsplit(self.path)
        status, body = answer(at.path, at.query)
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


def serve(port: int = 0) -> ThreadingHTTPServer:
    """★ On this computer only. Port 0 is any that's free."""
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
