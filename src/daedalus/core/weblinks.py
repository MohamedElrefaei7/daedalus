"""What a web file uses (commit 26a): the scripts a script imports, and the scripts, styles and pictures a page names.

★ Read from the text, never run. A line is only drawn to a file the project really has: a package, an address on the internet and a name
that's put together while the page runs are none of them files here, so they're no links.
"""

from __future__ import annotations

import os
import posixpath
import re
from pathlib import Path
from typing import Collection, Iterable

from .checks import SCRIPTS

PAGES = ("html", "htm", "vue", "svelte", "astro")
STYLES = ("css", "scss", "sass", "less")
PICTURES = ("svg", "png", "jpg", "jpeg", "gif", "webp", "avif", "ico", "woff", "woff2", "ttf", "otf")
MARKUP = ("jsx", "tsx")  # a script that is a part of a page
MOST = 512 * 1024  # a bigger one was made by a program, and says nothing about how the project is put together
ROOTS = ("public", "static", "")  # where "/logo.svg" may be, seen from any folder above the page
_COMMENT = re.compile(r"/\*.*?\*/|<!--.*?-->|(?<![:\"'`\w])//[^\n]*", re.S)
_IMPORT = re.compile(r"""\b(?:import|export)\b[^;"'`()]*?\bfrom\s*["']([^"'\n]+)["']|\bimport\s*["']([^"'\n]+)["']|\b(?:import|require)\s*\(\s*["'`]([^"'`$\n]+)["'`]\s*[,)]"""
                     r"""|\bnew\s+URL\(\s*["']([^"'\n]+)["']\s*,\s*import\.meta\.url""")
_STYLE = re.compile(r"""@(?:import|use|forward)\s+(?:url\(\s*)?["']?([^"')\s;]+)|\burl\(\s*["']?([^"')\s]+)""")
_PAGE = re.compile(r"""<(?:script|link|img|source|iframe|a|use|image)\b[^>]*?\s(?:src|href)\s*=\s*["']([^"'\n]+)["']""", re.I | re.S)


def ending(path: str) -> str:
    return posixpath.basename(path).rpartition(".")[2].lower() if "." in posixpath.basename(path) else ""


def is_web(path: str) -> bool:
    return ending(path) in (*SCRIPTS, *PAGES, *STYLES)


def looks(path: str) -> bool:
    """Whether a file is about how a page looks, going by its kind alone."""
    return ending(path) in (*PAGES, *STYLES, *PICTURES, *MARKUP)


def named(path: str, text: str) -> list[str]:
    """Every file ``text`` names, as it's written there."""
    kind, text = ending(path), _COMMENT.sub(" ", text)
    use = [_IMPORT] if kind in SCRIPTS else [_STYLE] if kind in STYLES else [_PAGE, _IMPORT, _STYLE] if kind in PAGES else []
    return list(dict.fromkeys(next(g for g in m.groups() if g) for r in use for m in r.finditer(text)))


def _find(raw: str, path: str, known: Collection[str]) -> str | None:
    raw = raw.split("?", 1)[0].split("#", 1)[0]
    if not raw or re.match(r"[a-zA-Z][\w+.-]*:|//", raw):
        return None
    here, kind = posixpath.dirname(path), ending(path)
    if raw.startswith("/"):
        starts, at = [], here
        while True:
            starts += [posixpath.join(at, r, raw[1:]) for r in ROOTS]
            if not at:
                break
            at = posixpath.dirname(at)
    elif raw.startswith(".") or kind in (*PAGES, *STYLES):
        starts = [posixpath.join(here, raw)]
    else:
        return None  # a package
    for s in starts:
        s = posixpath.normpath(s)
        stem, dot, ext = s.rpartition(".")
        for one in (s, *(f"{s}.{e}" for e in (*SCRIPTS, *PAGES, *STYLES)), *(f"{s}/index.{e}" for e in SCRIPTS),
                    *((f"{stem}.{e}" for e in ("ts", "tsx", "mts")) if dot and ext in ("js", "jsx", "mjs") else ()),
                    f"{posixpath.dirname(s)}/_{posixpath.basename(s)}.scss"):
            if one in known:
                return one
    return None


def of(path: str, text: str, known: Collection[str]) -> list[str]:
    """The project's own files that ``path`` uses."""
    return [f for f in dict.fromkeys(_find(raw, path, known) for raw in named(path, text)) if f is not None and f != path]


_read: dict[tuple[str, int, int], tuple[str, ...]] = {}  # what a file names; it changes only with the file


def all_of(root: Path, files: Iterable[str]) -> dict[str, list[str]]:
    """file -> what it uses, for the web files among ``files``. Never one git doesn't keep, a link, or one that's off limits: that's for
    whoever gives ``files``."""
    files = list(files)
    known, out = set(files), {}
    for f in files:
        if not is_web(f):
            continue
        at = root / f
        try:
            st = os.lstat(at)
            if at.is_symlink() or st.st_size > MOST:
                continue
            key = (str(at), st.st_mtime_ns, st.st_size)
            if key not in _read:
                if len(_read) > 20_000:
                    _read.clear()
                _read[key] = tuple(named(f, at.read_text("utf-8", errors="replace")))
        except OSError:
            continue
        if hit := [t for t in dict.fromkeys(_find(raw, f, known) for raw in _read[key]) if t is not None and t != f]:
            out[f] = hit
    return out


def of_a_page(root: Path, files: Iterable[str]) -> set[str]:
    """★ Every file a person sees something of: the pages, their styles and pictures, and every script a page reaches."""
    files = list(files)
    uses = all_of(root, files)
    seen, todo = set(), [f for f in files if looks(f)]
    while todo:
        f = todo.pop()
        if f not in seen:
            seen.add(f)
            todo += uses.get(f, ())
    return seen
