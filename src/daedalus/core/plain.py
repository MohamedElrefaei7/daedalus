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
LIMITS = {"headline": 90, "summary": 140, "adds": 80, "line": 140, "said": 260,
          "question": 90, "why": 160, "option": 40, "good": 80, "but": 80, "reason": 120}  # the second row: what he's asked to choose (commit 25c)
CHOICE = frozenset({"question", "why", "option", "good", "but", "reason"})  # ★ these say what he will notice, never how it's built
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
# ★ What the pages never say besides (commit 25d): the tools' names for things, and "unmerged" or "uncommitted" too.
_INSIDE = re.compile(r"\b(?:un(?:merged|committed|pushed)|lint(?:er|ed|ing)?|(?:test )?suites?|iterations?|precedents?|proposals?|preflight|xfail(?:ed)?|exit (?:code )?\d+)\b", re.I)


# ★ What a choice of his never says (commit 25c), with what stands in for it. ``main`` only as the name of a branch: "the main screen" is fine.
_HOW: tuple[tuple[str, str], ...] = (
    (r"error codes?", "message"), (r"(?:test )?suites?", "all the checks"), (r"tests?", "check"), (r"tested", "checked"), (r"testing", "checking"),
    (r"steps?", "part"), (r"tasks?", "part"), (r"files", "documents"), (r"file", "document"), (r"functions?", "feature"))
_GIT: tuple[tuple[str, str], ...] = (
    (r"merges?", "add"), (r"merged", "added"), (r"merging", "adding"), (r"commits?", "save"), (r"committed", "saved"), (r"committing", "saving"),
    (r"branch(?:es|ed|ing)?", "version"), (r"rebas(?:e[sd]?|ing)", "bring up to date"), (r"conflict(?:s|ed|ing)?", "clash"),
    (r"(?:(?<=into )|(?<=onto )|(?<=to ))main|main(?!\s+[a-z])", "your project"), (r"sha", "one of the records"), (r"diffs?", "change"),
    (r"push(?:es)?", "send"), (r"pushed", "sent"), (r"pushing", "sending"), (r"worktrees?", "separate copy"), (r"repositor(?:y|ies)|repos?", "project"),
    (r"stash(?:e[sd])?", "set aside"))
_WHICH_CODE = "existing|current|new|old|same|shared|whole|other|original|present"
_SWAPS = tuple((re.compile(rf"\b(?:{p})\b", re.I), instead) for p, instead in _GIT) + ((_HEAD, "your project"),)
_BUILT = tuple((re.compile(rf"\b(?:{p})\b", re.I), instead) for p, instead in _HOW) + _SWAPS


def building(text: str) -> list[str]:
    """The words in ``text`` that are about how it's built."""
    return list(dict.fromkeys(m.group(0) for p, _ in _BUILT for m in p.finditer(text)))


# ★ What the orchestrator says to him in their conversation (commit 25d). It may be about anything, so what only looks like one of those words
# is fine there: "the main reason", "push notifications", and the name of a file or of something of his.
_ASKS_TECHNICAL = re.compile(r"\b(?:technical(?:ly)?|git|in the code|which (?:files?|lines?|functions?))\b", re.I)
_PUSH = re.compile(r"\bpush(?= notification)", re.I)


def _beside_names(text: str, names: Iterable[str]) -> str:
    for n in sorted(filter(None, names), key=len, reverse=True):
        text = re.sub(re.escape(n), " ", text, flags=re.I)
    for what, pattern, _ in _CHECKS:
        if what in ("a file path", "a file name"):
            text = pattern.sub(" ", text)
    return _PUSH.sub(" ", _URL.sub(" ", text))


def wants_technical(text: str, names: Iterable[str] = ()) -> bool:
    """Whether he used a technical word himself, or asked for the technical version."""
    return bool(_ASKS_TECHNICAL.search(text) or spoken(text, names))


def spoken(text: str, names: Iterable[str] = ()) -> list[str]:
    """The technical words in something said to him in a conversation."""
    text = _beside_names(text, names)
    return list(dict.fromkeys(m.group(0) for p, _ in _SWAPS for m in p.finditer(text)))


def swapped(text: str, names: Iterable[str] = ()) -> str:
    """``text`` with everyday words where the technical ones are. The names of his things and of files stay as they are."""
    if not spoken(text, names):
        return text
    keep: list[str] = []

    def hold(m: re.Match[str]) -> str:
        keep.append(m.group(0))
        return f"\x00{len(keep) - 1}\x00"
    for n in sorted(filter(None, names), key=len, reverse=True):
        text = re.sub(re.escape(n), hold, text, flags=re.I)
    for pattern in (_URL, _PUSH, *(p for what, p, _ in _CHECKS if what in ("a file path", "a file name"))):
        text = pattern.sub(hold, text)
    text = re.sub(r"\b(?:the )?(?:main branch|branch main)\b", "your project", text, flags=re.I)
    for pattern, instead in _SWAPS:
        text = pattern.sub(lambda m, i=instead: _many(i, m.group(0)), text)
    text = re.sub(r"\b(?:the|your) your project\b", "your project", text)
    while "\x00" in text:
        text = re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], text)
    return text


_RECORD = re.compile(r"\s*[(\[]?\b(?:(?:item|record|proposal|question|id)s? )?`?(?=[0-9a-hjkmnp-tv-zA-HJKMNP-TV-Z]*\d)[0-9a-hjkmnp-tv-zA-HJKMNP-TV-Z]{26}\b`?[)\]]?")
_PLACE = re.compile(rf"(?<![\w/:])(?:~?/)?(?:[\w.@-]+/)+([\w.@-]+\.{_FILE})\b(?!/)")


def inside(text: str) -> list[str]:
    """What only means something inside Daedalus or the project's folders: a record's id, and where a file is (commit 25e)."""
    text = _URL.sub(" ", text)
    return list(dict.fromkeys([m.group(0).strip() for m in _RECORD.finditer(text)] + [m.group(0) for m in _PLACE.finditer(text)]))


def without_inside(text: str) -> str:
    """The same text without the ids, and with a file's name for the way to it."""
    kept = _URL.findall(text)
    text = _URL.sub("\x01", text)
    text = _PLACE.sub(lambda m: m.group(1), _RECORD.sub("", text))
    return re.sub("\x01", lambda _m: kept.pop(0), text)


_NOTHING = re.compile(r"^\W*(?:it (?:has|costs) )?(?:nothing|none|no (?:downsides?|costs?)|n/?a)(?: (?:at all|really|much))?\W*$", re.I)


def nothing(text: Any) -> bool:
    """★ "You give up: nothing". It's allowed only where the server can see nothing more has to be done for it (``extra``)."""
    return isinstance(text, str) and _NOTHING.match(text) is not None


# ★ Words for leaving something as it is (commit 25e): they never start any work. Only when they're all he says.
_LEAVES = re.compile(r"^(?:(?:please|just|ok|okay|no|let's|we can|you can|i want to|i'd like to) )*(?:never mind|leave it|(?:i )?(?:don't|do not|no longer) (?:want|need) (?:it|this|that|(?:the|this|that) (?:whole )?(?:plan|thing))"
                     r"|(?:forget|drop|leave|stop|cancel|abandon|scrap|end|delete|remove|skip|get rid of|give up(?: on)?)(?: about)?"
                     r"(?: (?:it|this|that|(?:(?:the|this|that) )?(?:whole |entire )?(?:plan|thing|work)))?)"
                     r"(?: (?:here|there|now|please|then|alone|be|as (?:it )?is|entirely|completely|altogether|any ?more|for good|for now|at all))*$")
_AGAIN = re.compile(r"^(?:(?:please|just|ok|okay|let's|can you) )*(?:run|try|start|do|build)(?: (?:it|this|that|the plan))? (?:again|once more|one more time)(?: please)?$")
_NOTHING_MORE = re.compile(r"\bnothing (?:more|else|further) (?:is|gets|will be) (?:spent|done|built)\b(?!.*\b(?:until|before)\b)", re.I)
END = "end"  # what an option's ``work`` says when it means that nothing more is done for the plan


def bare(text: str) -> str:
    """His words without their marks, to compare them with."""
    return " ".join(re.sub(r"[^\w\s']", " ", text.replace("’", "'")).casefold().split())


def leaves(text: str) -> bool:
    return "?" not in text and _LEAVES.match(bare(text)) is not None


def again(text: str) -> bool:
    return _AGAIN.match(bare(text)) is not None


def ends(option: dict[str, Any]) -> bool:
    """Whether taking this way out of a stuck plan means that nothing more is done for it: its writer says so, or its own words do."""
    return option.get("work") == END or leaves(str(option.get("name") or "")) or any(_NOTHING_MORE.search(str(option.get(k) or "")) for k in ("name", "good", "but"))


# ★ His words that aren't, or aren't quite, his wish for right now (commit 25e): what somebody or something else says, and what only holds under a
# condition or at a later time. Nothing is done or saved on those alone: he's asked first.
_WHO = r"(?:my \w+|the \w+(?: \w+)?|a \w+|(?:he|she|they|it|someone|somebody|claude|deepseek|backend|orchestrator)|(?-i:[A-Z])\w+)"
_HEARSAY = re.compile(rf"\b{_WHO} (?:says?|said|wants?|wanted|tells?|told|thinks?|thought|asks?|asked|suggests?|suggested|recommends?|recommended|writes?|wrote)\b"
                      r"|\b(?:that|which) (?:says?|said|tells?|reads)\b|\baccording to\b|\bit says\b", re.I)
_POLITE = re.compile(r"\b(?:if|when|whenever) (?:you (?:can|could|want|like|don'?t mind|have (?:time|a moment)|get (?:a|the) chance|'?re (?:ready|free))|possible|that'?s (?:ok(?:ay)?|fine|possible|all right)|(?:it'?s )?ok(?:ay)?)\b"
                     r"|\bat once\b|\bonce (?:more|again)\b|\bnow that\b|\bif not,? why\b", re.I)
_CONDITION = re.compile(r"\b(?:if|unless|when|whenever|once|until|as soon as|as long as|only when|provided|in case|later|afterwards|tomorrow|tonight|next (?:week|month|time)|in (?:a|an|\d+) (?:minutes?|hours?|days?|weeks?|bit|while)"
                        r"|after (?!all\b))\b", re.I)


def hearsay(text: str) -> bool:
    return bool(_HEARSAY.search(text)) and not re.match(r"\W*(?:i|we)\b(?! (?:heard|read)\b)[^,.]*\b(?:said|want|think|told)\b", text, re.I)


def conditional(text: str) -> bool:
    return bool(_CONDITION.search(_POLITE.sub(" ", text)))


NONE, SMALL, BIG = EXTRA = ("none", "small", "big")


def technical(text: str, names: Iterable[str] = ()) -> list[str]:
    """The technical words in ``text``. ``names``: what his things are called, which are his own words."""
    for n in sorted(filter(None, names), key=len, reverse=True):
        text = re.sub(re.escape(n), " ", text, flags=re.I)
    return list(dict.fromkeys(m.group(0) for m in (*_TECHNICAL.finditer(text), *_HEAD.finditer(text))))


def not_for_a_page(text: str, names: Iterable[str] = ()) -> list[str]:
    """★ The words in ``text`` that no page shows outside "Every step", "More detail" and the logs (commit 25d)."""
    return technical(text, names) + [m.group(0) for m in _INSIDE.finditer(text)]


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
    if kind in CHOICE and (how := building(bare)):
        out.append(f"{', '.join(map(repr, how))} {'is' if len(how) == 1 else 'are'} about how it's built; say what he, or whoever uses the project, will notice")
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
        for pattern, instead in _BUILT if kind in CHOICE else ():
            out = pattern.sub(lambda m, i=instead: _many(i, m.group(0)), out)
        out = re.sub(r"\s+([.,;:!?)]|['’]s\b)", r"\1", " ".join(out.split()))
        out = re.sub(r"\bthe code (?:file|files|function|module|test|tests)\b", "the code", out)
        out = re.sub(r"\bthe code(?:(?:,| and| or| in|:)? the code)+\b", "the code", out)
        out = re.sub(r"\b(?:the|a|an) (the code|the plan|another part|a change)\b", r"\1", out, flags=re.I)
        # ★ And with a word for which code before it: "the existing the code" (commit 25e).
        out = re.sub(rf"\b(?:(?:the|a|an) )?({_WHICH_CODE}) the (code|plan)\b", lambda m: f"{'' if m[1].lower() == 'new' and m[2] == 'code' else 'the '}{m[1].lower()} {m[2]}", out, flags=re.I)
        out = re.sub(r"\b(?:tasks?|parts?|steps?) (another part)\b", r"\1", out, flags=re.I)
        out = re.sub(r"\s*\([\w-]+ v\d+\)", "", out)  # which plan of theirs it was
        out = re.sub(r"\(\s*\)|\[\s*\]", "", out)
        out = " ".join(out.split()).strip(" ,;:-")
    if len(out) > limit:
        out = out[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:.-") + "…"
    out = out if re.match(r"[a-z][A-Z]", out) else out[:1].upper() + out[1:]  # iPhone
    return out if re.search(r"\w", out) and ok(out, kind) else otherwise


def _many(instead: str, was: str) -> str:
    """The word that stands in, in the number and the case of the one it stands for."""
    if was[-1] in "sS" and instead in ("message", "check", "part", "feature", "version", "change", "separate copy", "project", "save", "clash"):
        instead = instead[:-1] + "ies" if instead.endswith("y") else instead + ("es" if instead.endswith("sh") else "s")
    return instead[:1].upper() + instead[1:] if was[:1].isupper() and was[1:].islower() else instead


def said(text: Any, kind: str, instead: Any = None, otherwise: str = "It has no plain words yet") -> tuple[str, bool]:
    """★ (what to show, whether it had to be made here): the writer's words when they pass, else ones made from the records."""
    if ok(text, kind):
        return text.strip(), False
    return made(instead if instead is not None else text, kind, otherwise), True


# What a writer hands in ---------------------------------------------------------------------------------------------------

def _say(where: str, text: Any, kind: str) -> list[str]:
    return [f"{where}: {'; '.join(p)}"] if (p := problems(text, kind)) else []


def _options(where: str, options: Any, more: str = "changes_tasks") -> list[str]:
    out = []
    for n, o in enumerate(options, 1):
        if not isinstance(o, dict):
            out.append(f"{where}[{n}]: must be {{name, good, but}}")
            continue
        out += _say(f"{where}[{n}].name", o.get("name"), "option") + _say(f"{where}[{n}].good", o.get("good"), "good") \
            + _say(f"{where}[{n}].but", o.get("but"), "but")
        if extra := sorted(set(o) - {"name", "good", "but", more}):
            out.append(f"{where}[{n}]: unknown {', '.join(extra)}; an option has name, good, but and {more}")
    names = [str(o.get("name")).strip().casefold() for o in options if isinstance(o, dict)]
    return out + ([f"{where}: two options have the same name"] if len(set(names)) < len(names) else [])


def plan_problems(fm: dict[str, Any], basis: Callable[[Any], str], first: bool = False) -> list[str]:
    """★ Every plain field of a plan that can't be shown, at once. ``basis``: why a suggestion's basis can't be checked, or "". ``first``: there's nothing in
    the project yet, so nothing has to be said about what stays as it is."""
    out = _say("title", fm.get("title"), "headline") + _say("summary", fm.get("summary"), "summary")
    tasks = [t for t in fm.get("tasks") or [] if isinstance(t, dict)] if isinstance(fm.get("tasks"), list) else []
    for t in tasks:
        out += _say(f"tasks[{t.get('id')}].adds", t.get("adds"), "adds")
    out += [] if first and not fm.get("leaves_alone") else _say("leaves_alone", fm.get("leaves_alone"), "line")
    out += [e for n, x in enumerate(_list(fm.get("not_included")), 1) for e in _say(f"not_included[{n}]", x, "line")]
    if not isinstance(fm.get("not_included", []), list):
        out.append("not_included: must be a list of lines; [] if nothing is left for later")
    out += [e for n, x in enumerate(_list(fm.get("ideas")), 1) for e in _say(f"ideas[{n}]", x, "line")]
    if not isinstance(fm.get("ideas", []), list):
        out.append("ideas: must be a list of lines, what you'd suggest and he didn't ask for; [] if there are none")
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
        if extra := sorted(set(c) - {"decision", "question", "options", "suggested", "settles"}):
            out.append(f"{where}: unknown {', '.join(extra)}; a choice has decision, question, options, suggested and settles")
        which = c.get("decision")
        if which not in new or which in taken or isinstance(which, bool):
            out.append(f"{where}.decision: {which!r} must be the number of a decision whose basis is \"new\", each once "
                       f"({', '.join(map(str, sorted(new))) or 'there are none'})")
        else:
            taken.add(which)
        out += _say(f"{where}.question", c.get("question"), "question")
        options = c.get("options")
        if not isinstance(options, list) or not 2 <= len(options) <= 6:
            out.append(f"{where}.options: 2 to 6 of them, and the first is what your tasks build")
            continue
        out += _options(f"{where}.options", options)
        for m, o in enumerate(options, 1):
            if isinstance(o, dict) and o.get("changes_tasks") is True and nothing(o.get("but")):
                out.append(f"{where}.options[{m}].but: {NOT_NOTHING}")
            if isinstance(o, dict) and not isinstance(o.get("changes_tasks"), bool):
                out.append(f"{where}.options[{m}].changes_tasks: true or false: would your tasks have to change if he picks it?")
        if isinstance(options[0], dict) and options[0].get("changes_tasks") is True:
            out.append(f"{where}.options[1].changes_tasks: the first option is what your tasks build already, so it's false")
        if (s := c.get("suggested")) is not None:
            if not isinstance(s, dict) or set(s) != {"why", "basis"}:
                out.append(f"{where}.suggested: {{why, basis}}, or leave it out")
            else:
                out += _say(f"{where}.suggested.why", s["why"], "reason")
                out += [f"{where}.suggested.basis: {why}"] if (why := basis(s["basis"])) else []
    out += [f"choices: decision {n} is new, so it's his to choose: add a choice for it" for n in sorted(new - taken)]
    return out


NOT_NOTHING = "more has to be built for it, so he does give something up; say what"


def decision_problems(headline: Any, why: Any, options: Any = (), suggested: Any = None, more: str = "work") -> list[str]:
    """★ Every part of the orchestrator's words for a decision that can't be shown, at once. ``more``: the key that says what an option would take."""
    out = _say("headline", headline, "question") + _say("why", why, "why")
    if not isinstance(options, (list, tuple)):
        return [*out, "options: must be a list of {name, good, but}"]
    out += _options("options", options, more)
    if suggested is not None:
        if not isinstance(suggested, dict) or not {"option", "why", "basis"} >= set(suggested) or set(suggested) < {"option", "why", "basis"}:
            out.append("suggested: {option, why, basis}, or leave it out")
        else:
            if suggested["option"] not in range(1, len(options) + 1) or isinstance(suggested["option"], bool):
                out.append(f"suggested.option: the number of one of your options, 1 to {len(options)}")
            out += _say("suggested.why", suggested["why"], "reason")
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


__all__ = ["BIG", "CHOICE", "EXTRA", "LIMITS", "NONE", "NOT_NOTHING", "OWN_WORDS", "SMALL", "TRIES", "building", "counts", "decision_problems", "failed", "made", "nothing", "ok", "plan_problems", "problems", "said", "settled", "technical"]
