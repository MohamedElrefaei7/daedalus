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


# Notes (commit 14b): the same settings, plus wikilinks that open in the drawer ---------------------------------

def _wikilink_rule(state, silent: bool) -> bool:
    src, pos = state.src, state.pos
    if not src.startswith("[[", pos):
        return False
    end = src.find("]]", pos + 2)
    inner = src[pos + 2:end] if end >= 0 else ""
    if not inner.strip() or "\n" in inner or "[" in inner or "]" in inner:
        return False
    if not silent:
        token = state.push("wikilink", "", 0)
        token.meta = {"inner": inner}
    state.pos = end + 2
    return True


def wikilink(inner: str) -> str:
    """``[[target|label]]`` as a drawer link: an anchor the page handles itself, never a URL."""
    target = inner.split("|", 1)[0].split("#", 1)[0].strip()
    label = inner.split("|", 1)[1].strip() if "|" in inner else inner.strip()
    return (f'<a href="#" class="wikilink" data-link="{html.escape(target, quote=True)}">'
            f"{html.escape(label)}</a>")


def _note_markdown() -> MarkdownIt:
    md = _markdown()
    md.inline.ruler.before("link", "wikilink", _wikilink_rule)
    md.add_render_rule("wikilink", lambda renderer, tokens, idx, options, env: wikilink(tokens[idx].meta["inner"]))
    return md


_NOTE = _note_markdown()
_WIKILINK = re.compile(r"^\[\[([^\[\]\n]+)\]\]$")


def note_markdown(text: str) -> str:
    """A vault note's body (or a plan's): ★ the same rules as model output (notes hold uploaded and agent-written
    text, so they're untrusted too: no raw HTML, links only http, https, mailto), plus wikilinks as drawer links."""
    return _NOTE.render(text or "")


def _value(v) -> str:
    if isinstance(v, list):
        return ", ".join(_value(x) for x in v) or "[]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{html.escape(str(k))}: {_value(x)}" for k, x in v.items()) + "}"
    s = str(v)
    m = _WIKILINK.match(s.strip())
    return wikilink(m.group(1)) if m else html.escape(s)


def frontmatter(fm: dict) -> str:
    """A note's frontmatter as an escaped table; wikilink values open in the drawer."""
    rows = "".join(f"<tr><th>{html.escape(str(k))}</th><td>{_value(v)}</td></tr>" for k, v in fm.items())
    return f'<table class="fm">{rows}</table>' if rows else ""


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
    if isinstance(ev, frontend.Progress):
        return ""  # sent as its own event (run_progress), never as HTML
    if isinstance(ev, frontend.Table):
        head = "".join(f"<th>{html.escape(c)}</th>" for c in ev.columns)
        rows = "".join(f'<tr class="{_classes(style)}">' + "".join(f"<td>{html.escape(c)}</td>" for c in cells)
                       + "</tr>" for cells, style in ev.rows)
        return (f'<table class="tbl"><caption>{html.escape(ev.title)}</caption><thead><tr>{head}</tr></thead>'
                f"<tbody>{rows}</tbody></table>")
    raise TypeError(f"not a front-end event: {ev!r}")


# ★ Untrusted run text (commit 14c): run output, tool arguments, diffs. Escape sequences and control characters
# (all but newline and tab) are dropped here; the page shows the result as text, never HTML.
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]|\x9b[0-?]*[ -/]*[@-~]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def clean(s: str) -> str:
    """Plain text from untrusted run output: no ANSI escape sequences, no control characters but newline and tab."""
    return _CONTROL.sub("", _ANSI.sub("", s or ""))


def clean_data(value):
    """``clean`` on every string in a JSON-able value."""
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, list | tuple):
        return [clean_data(v) for v in value]
    if isinstance(value, dict):
        return {clean(str(k)): clean_data(v) for k, v in value.items()}
    return value


def text(s: str, style: str = "") -> str:
    return event(frontend.Say(s, style))
