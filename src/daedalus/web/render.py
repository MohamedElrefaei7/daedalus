"""Server-side rendering for the browser (commit 14a). ★ Model output is never live HTML.

A model's reply, a plan's body, and any other markdown are rendered here with markdown-it-py: raw HTML in the input
is never passed through (it comes out escaped), and a link or image is kept only when its URL is http, https, or
mailto (a ``javascript:`` link stays text). Every other piece of text is escaped. The browser inserts only HTML
made here; while a reply is still streaming it shows the raw text as text (``textContent``), and this HTML replaces
it when the reply ends.
"""

from __future__ import annotations

import html
import re

from markdown_it import MarkdownIt
from rich.text import Text

from daedalus.app import frontend

SAFE_SCHEMES = ("http:", "https:", "mailto:")


def _safe_link(url: str) -> bool:
    u = url.strip().lower()
    return u.startswith(SAFE_SCHEMES)


def _markdown() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False}).enable("table")
    md.validateLink = _safe_link  # type: ignore[method-assign]

    def link_open(renderer, tokens, idx, options, env):
        tokens[idx].attrSet("rel", "noopener noreferrer")
        tokens[idx].attrSet("target", "_blank")
        return renderer.renderToken(tokens, idx, options, env)

    md.add_render_rule("link_open", link_open)
    return md


_MD = _markdown()


def markdown(text: str) -> str:
    """Safe HTML for a markdown text: no raw HTML, links only to http, https, mailto."""
    return _MD.render(text or "")


_STYLE_WORD = re.compile(r"^[a-z]+$")


def _classes(style: str) -> str:
    """A rich style ("bold yellow") as CSS classes (s-bold s-yellow); anything else is dropped."""
    words = [w for w in (style or "").split() if _STYLE_WORD.match(w)]
    return " ".join(["line", *(f"s-{w}" for w in words)])


def _plain(text: str) -> str:
    try:
        return Text.from_markup(text).plain  # what the REPL shows for a console string
    except Exception:  # noqa: BLE001 - not valid markup: the text as it is
        return text


def event(ev: frontend.Event) -> str:
    """One front-end event as escaped HTML."""
    if isinstance(ev, frontend.Say):
        wrap = " nowrap" if ev.soft_wrap else ""
        return f'<div class="{_classes(ev.style)}{wrap}">{html.escape(ev.text)}</div>'
    if isinstance(ev, frontend.Plain):
        return f'<div class="line">{html.escape(_plain(ev.text))}</div>'
    if isinstance(ev, frontend.Markdown):
        return f'<div class="md">{markdown(ev.text)}</div>'
    if isinstance(ev, frontend.Table):
        head = "".join(f"<th>{html.escape(c)}</th>" for c in ev.columns)
        rows = "".join(f'<tr class="{_classes(style)}">' + "".join(f"<td>{html.escape(c)}</td>" for c in cells)
                       + "</tr>" for cells, style in ev.rows)
        return (f'<table class="tbl"><caption>{html.escape(ev.title)}</caption><thead><tr>{head}</tr></thead>'
                f"<tbody>{rows}</tbody></table>")
    raise TypeError(f"not a front-end event: {ev!r}")


def text(s: str, style: str = "") -> str:
    return event(frontend.Say(s, style))
