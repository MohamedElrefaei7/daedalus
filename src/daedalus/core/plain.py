"""Plain words (commit 23d): what a plan's or a decision's text may say before Mohamed sees it.

★ ``problems`` is asked twice: when Claude or the orchestrator hands a text in, so it can put it right, and again when the text
is about to be shown, whatever let it through. One that fails then is never shown: ``made`` words it from the records, and the page
says so. ★ These checks catch garble: paths, code, ids, Daedalus's own words, and too much of it. They can't tell whether a sentence
is true, or clear, and nothing here says they do.

★ Every pattern and every word is in this file."""

from __future__ import annotations

import re
from contextlib import closing
from typing import Any, Callable, Iterable

# How long each may be, in characters.
LIMITS = {"headline": 90, "summary": 140, "adds": 80, "option": 60, "good": 140, "but": 140, "why": 260, "line": 140}
TRIES = 2  # a writer whose words fail this often isn't asked again: they're made from the records

# Daedalus's own words, and what to say instead. Names the project's own users see are fine.
OWN_WORDS = {"red test": "first test", "red tests": "first tests", "green task": "part", "baseline": "starting point",
             "worktree": "separate copy", "worktrees": "separate copies", "blast radius": "reach", "wikilink": "link",
             "frontmatter": "properties", "precedent": "earlier decision", "done_when": "check", "daedalus.toml": "the settings",
             "preflight": "first check", "changeset": "change"}
# How an `adds` line starts when it says what the agent will do, not what there will be.
_DOING = frozenset("add implement create build write make update fix refactor change introduce extend wire set define handle ensure remove "
                   "delete rename move replace expose parse register verify modify adjust improve enable allow integrate support "
                   "implementing refactoring".split())
_NOUN_NEXT = frozenset("for of by on in to".split())  # "Support for dark mode" is a thing

_FOLDERS = r"src|tests?|docs?|lib|app|web|static|vault|plans|decisions|logs|concepts|components|templates|scripts|bin|agents|inbox|sources|goals|practices|lessons|questions"
_FILE = r"(?:py|mjs|cjs|jsx?|tsx?|json|toml|ya?ml|md|css|html?|lock|cfg|ini|sh|sql|rs|go|java|cpp|hpp|ipynb|rb|php|swift|kt)"
_WIKI = re.compile(r"!?\[\[([^\]]*)\]\]")
_URL = re.compile(r"\bhttps?://\S+")
_CHECKS: tuple[tuple[str, re.Pattern[str], str], ...] = (  # (what it is, how it looks, what stands in for it)
    ("a wiki link", _WIKI, ""),
    ("a file path", re.compile(rf"(?<![\w/])(?:[~.]{{0,2}}/[\w.@*-]+(?:/[\w.@*-]*)*|(?:{_FOLDERS})/[\w.@*/-]*|[\w.@*-]+/[\w.@*-]+/[\w.@*/-]*"
                                rf"|[\w.@*-]+/[\w@*-]*\.\w+)(?:::\w+)*(?![\w/])"), "the code"),
    ("a file name", re.compile(rf"(?<![\w/.])(?!Node\.js|Next\.js|Vue\.js|Three\.js)[\w*-]+\.{_FILE}\b(?:::\w+)*"), "the code"),
    ("a function name", re.compile(r"\b[A-Za-z_][\w.]*\((?!s\)|es\))[^()]*\)?"), "the code"),
    ("a code name", re.compile(r"\b\w*[A-Za-z0-9]_\w+\b|\b_+\w+\b|\b[a-z]{2,}[a-z0-9]*[A-Z]\w*\b"), "the code"),
    ("a code name", re.compile(r"(?<![\w@.])(?!(?:[\w-]+\.)+(?:com|org|net|io|dev|app|edu|gov)\b)[a-z][\w]+(?:\.[a-z][\w]+)+\b"), "the code"),
    ("a task's id", re.compile(r"\bt\d+\b"), "another part"),
    ("an id", re.compile(r"\b(?=[0-9a-hjkmnp-tv-z]*\d)[0-9a-hjkmnp-tv-z]{26}\b"), "one of the records"),
    ("a commit's id", re.compile(r"\b(?:commit )?(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b"), "a change"),
    ("a plan's id", re.compile(r"\b[\w]+(?:-\w+)*-v\d+\b"), "the plan"),
    ("a code mark", re.compile(r"`+|\*\*|::|=>|->|==|!=|\$\(|\{\{|\}\}|^#+\s|(?<=\s)#(?=\s)"), ""),
)


# ★ Version control's own words (commit 25a): never on the Versions page, unless he uses one himself or asks for the technical version.
_TECHNICAL = re.compile(r"\b(?:merg(?:e[sd]?|ing)|commit(?:s|ted|ting)?|branch(?:es|ed|ing)?|rebas(?:e[sd]?|ing)|conflict(?:s|ed|ing)?|main|sha|diffs?"
                        r"|push(?:e[sd]|ing)?|worktrees?|repositor(?:y|ies)|repos?|stash(?:e[sd])?)\b", re.I)
_HEAD = re.compile(r"\bHEAD\b")


def technical(text: str, names: Iterable[str] = ()) -> list[str]:
    """The technical words in ``text``. ``names``: what his things are called, which are his own words."""
    for n in sorted(filter(None, names), key=len, reverse=True):
        text = re.sub(re.escape(n), " ", text, flags=re.I)
    return list(dict.fromkeys(m.group(0) for m in (*_TECHNICAL.finditer(text), *_HEAD.finditer(text))))


def _own(text: str) -> re.Match[str] | None:
    return re.search(r"\b(?:" + "|".join(sorted(map(re.escape, OWN_WORDS), key=len, reverse=True)) + r")\b", text, re.I)


def problems(text: Any, kind: str) -> list[str]:
    """Every reason ``text`` can't be shown as a ``kind`` of LIMITS; [] if it can."""
    if not isinstance(text, str) or not text.strip():
        return ["it's empty"]
    text, out = text.strip(), []
    if "\n" in text or "\r" in text:
        out.append("it must be one line")
    if len(text) > LIMITS[kind]:
        out.append(f"it's {len(text)} characters, and the limit is {LIMITS[kind]}")
    bare = _URL.sub("", text)
    for what, pattern, _ in _CHECKS:
        if (m := pattern.search(bare)) and m.group(0).strip():
            out.append(f"it has {what} in it ({m.group(0).strip()!r}); say what it means for whoever uses the project")
            bare = pattern.sub(" ", bare)
    if m := _own(bare):
        out.append(f"{m.group(0)!r} is one of Daedalus's own words; say it in everyday ones")
    if kind == "adds":
        words = re.findall(r"[a-z]+", text.lower())
        if words and words[0] in _DOING and not (len(words) > 1 and words[1] in _NOUN_NEXT):
            out.append(f"it says what the agent will do ({words[0]!r}); say what there will be: \"A sign-in page\", not \"Implement auth views\"")
    return out


def ok(text: Any, kind: str) -> bool:
    return not problems(text, kind)


def made(text: Any, kind: str, otherwise: str = "It has no plain words yet") -> str:
    """★ ``text`` with the garble taken out and cut to size: always one that passes, except that it may say what an agent will do."""
    limit, kind = LIMITS[kind], "line" if kind == "adds" else kind
    out = " ".join(str(text or "").split())
    out = _WIKI.sub(lambda m: m.group(1).split("|")[-1].split("#")[0].rsplit("/", 1)[-1].replace("-", " ").replace("_", " "), out)
    for _ in range(3):  # what's left once a mark is gone may be a name
        for _what, pattern, instead in _CHECKS:
            out = pattern.sub(f" {instead} " if instead else " ", out)
        while m := _own(out):
            out = out[:m.start()] + OWN_WORDS[m.group(0).lower()] + out[m.end():]
        out = re.sub(r"\s+([.,;:!?)]|['’]s\b)", r"\1", " ".join(out.split()))
        out = re.sub(r"\bthe code (?:file|files|function|module|test|tests)\b", "the code", out)
        out = re.sub(r"\bthe code(?:(?:,| and| or| in|:)? the code)+\b", "the code", out)
        out = re.sub(r"\b(?:the|a|an) (the code|the plan|another part|a change)\b", r"\1", out, flags=re.I)
        out = re.sub(r"\(\s*\)|\[\s*\]", "", out)
        out = " ".join(out.split()).strip(" ,;:-")
    if len(out) > limit:
        out = out[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:.-") + "…"
    out = out if re.match(r"[a-z][A-Z]", out) else out[:1].upper() + out[1:]  # iPhone
    return out if re.search(r"\w", out) and ok(out, kind) else otherwise


def said(text: Any, kind: str, instead: Any = None, otherwise: str = "It has no plain words yet") -> tuple[str, bool]:
    """★ (what to show, whether it had to be made here): the writer's words when they pass, else ones made from the records."""
    if ok(text, kind):
        return text.strip(), False
    return made(instead if instead is not None else text, kind, otherwise), True


# What a writer hands in ---------------------------------------------------------------------------------------------------

def _say(where: str, text: Any, kind: str) -> list[str]:
    return [f"{where}: {'; '.join(p)}"] if (p := problems(text, kind)) else []


def _options(where: str, options: Any) -> list[str]:
    out = []
    for n, o in enumerate(options, 1):
        if not isinstance(o, dict):
            out.append(f"{where}[{n}]: must be {{name, good, but}}")
            continue
        out += _say(f"{where}[{n}].name", o.get("name"), "option") + _say(f"{where}[{n}].good", o.get("good"), "good") \
            + _say(f"{where}[{n}].but", o.get("but"), "but")
        if extra := sorted(set(o) - {"name", "good", "but", "changes_tasks"}):
            out.append(f"{where}[{n}]: unknown {', '.join(extra)}; an option has name, good, but and changes_tasks")
    names = [str(o.get("name")).strip().casefold() for o in options if isinstance(o, dict)]
    return out + ([f"{where}: two options have the same name"] if len(set(names)) < len(names) else [])


def plan_problems(fm: dict[str, Any], basis: Callable[[Any], str]) -> list[str]:
    """★ Every plain field of a plan that can't be shown, at once. ``basis``: why a suggestion's basis can't be checked, or ""."""
    out = _say("title", fm.get("title"), "headline") + _say("summary", fm.get("summary"), "summary")
    tasks = [t for t in fm.get("tasks") or [] if isinstance(t, dict)] if isinstance(fm.get("tasks"), list) else []
    for t in tasks:
        out += _say(f"tasks[{t.get('id')}].adds", t.get("adds"), "adds")
    out += _say("leaves_alone", fm.get("leaves_alone"), "line")
    out += [e for n, x in enumerate(_list(fm.get("not_included")), 1) for e in _say(f"not_included[{n}]", x, "line")]
    if not isinstance(fm.get("not_included", []), list):
        out.append("not_included: must be a list of lines; [] if nothing is left for later")
    choices = fm.get("choices", [])
    if not isinstance(choices, list):
        return [*out, "choices: must be a list; [] if there's nothing for him to choose"]
    decisions = [d for d in fm.get("decisions") or [] if isinstance(d, dict)] if isinstance(fm.get("decisions"), list) else []
    new, taken = {n for n, d in enumerate(decisions, 1) if d.get("basis") == "new"}, set()
    for n, c in enumerate(choices, 1):
        where = f"choices[{n}]"
        if not isinstance(c, dict):
            out.append(f"{where}: must be {{decision, question, options, suggested?}}")
            continue
        if extra := sorted(set(c) - {"decision", "question", "options", "suggested"}):
            out.append(f"{where}: unknown {', '.join(extra)}; a choice has decision, question, options and suggested")
        which = c.get("decision")
        if which not in new or which in taken or isinstance(which, bool):
            out.append(f"{where}.decision: {which!r} must be the number of a decision whose basis is \"new\", each once "
                       f"({', '.join(map(str, sorted(new))) or 'there are none'})")
        else:
            taken.add(which)
        out += _say(f"{where}.question", c.get("question"), "headline")
        options = c.get("options")
        if not isinstance(options, list) or not 2 <= len(options) <= 4:
            out.append(f"{where}.options: 2 to 4 of them, and the first is what your tasks build")
            continue
        out += _options(f"{where}.options", options)
        for m, o in enumerate(options, 1):
            if isinstance(o, dict) and not isinstance(o.get("changes_tasks"), bool):
                out.append(f"{where}.options[{m}].changes_tasks: true or false: would your tasks have to change if he picks it?")
        if isinstance(options[0], dict) and options[0].get("changes_tasks") is True:
            out.append(f"{where}.options[1].changes_tasks: the first option is what your tasks build already, so it's false")
        if (s := c.get("suggested")) is not None:
            if not isinstance(s, dict) or set(s) != {"why", "basis"}:
                out.append(f"{where}.suggested: {{why, basis}}, or leave it out")
            else:
                out += _say(f"{where}.suggested.why", s["why"], "good")
                out += [f"{where}.suggested.basis: {why}"] if (why := basis(s["basis"])) else []
    out += [f"choices: decision {n} is new, so it's his to choose: add a choice for it" for n in sorted(new - taken)]
    return out


def decision_problems(headline: Any, why: Any, options: Any = (), suggested: Any = None) -> list[str]:
    """★ Every part of the orchestrator's words for a decision that can't be shown, at once."""
    out = _say("headline", headline, "headline") + _say("why", why, "why")
    if not isinstance(options, (list, tuple)):
        return [*out, "options: must be a list of {name, good, but}"]
    out += _options("options", options)
    if suggested is not None:
        if not isinstance(suggested, dict) or not {"option", "why", "basis"} >= set(suggested) or set(suggested) < {"option", "why", "basis"}:
            out.append("suggested: {option, why, basis}, or leave it out")
        else:
            if suggested["option"] not in range(1, len(options) + 1) or isinstance(suggested["option"], bool):
                out.append(f"suggested.option: the number of one of your options, 1 to {len(options)}")
            out += _say("suggested.why", suggested["why"], "good")
    return out


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


# How often a writer was told -------------------------------------------------------------------------------------------------

def failed(what: str, fields: int = 1) -> int:
    """★ One more text about ``what`` was sent back, with ``fields`` things wrong. How many texts that makes: at TRIES, it's taken as it
    is and worded here."""
    from . import activity, queue

    with closing(queue.connect()) as con:
        con.execute("INSERT INTO plain_tries VALUES (?, 1, ?, 0, 1, ?) ON CONFLICT (what) DO UPDATE SET n = n + 1, fields = fields + excluded.fields, "
                    "at = excluded.at", (what, fields, activity.now()))
        return con.execute("SELECT n FROM plain_tries WHERE what = ?", (what,)).fetchone()[0]


def settled(what: str, templated: int = 0) -> None:
    """Its text was taken, so the next one about it starts from nothing. ``templated``: how many fields aren't in the writer's words.
    The row stays under its own name: how often this happens is worth knowing."""
    from . import activity, queue

    with closing(queue.connect()) as con:
        con.execute("UPDATE plain_tries SET what = what || ' ' || ?, open = 0, templated = ?, at = ? WHERE what = ?", (queue.new_id(), templated, activity.now(), what))


def counts() -> dict[str, int]:
    """Texts sent back, fields sent back, and fields that were made from the records in the end."""
    from . import queue

    with closing(queue.connect()) as con:
        row = con.execute("SELECT COALESCE(SUM(n), 0), COALESCE(SUM(fields), 0), COALESCE(SUM(templated), 0) FROM plain_tries").fetchone()
    return dict(zip(("texts", "fields", "templated"), row))


__all__ = ["LIMITS", "OWN_WORDS", "TRIES", "counts", "decision_problems", "failed", "made", "ok", "plan_problems", "problems", "said", "settled", "technical"]
