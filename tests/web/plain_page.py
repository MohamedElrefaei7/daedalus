"""What Mohamed reads, as text (commit 23d): a plan's page and a card in Decisions, in the order the page shows them. A plain module, so
that the tests' expected text can be read on its own.

``○`` is an option, ``●`` the one that's picked already, ``[ ]`` a button, ``▸`` something closed, ``▭`` a field."""

from __future__ import annotations

from typing import Any


def _option(o: dict[str, Any], mark: str, w: dict[str, str]) -> list[str]:
    out = [f"{mark} {o['name']}" + (f"   ({w['suggested']})" if o["why"] else "")]
    out += [f"    {o['why']}" + (f"  [{w['open']}]" if o["ref"] else "") + (f"  {o['basis']}" if o["basis"] else "")] if o["why"] else []
    return out + [f"    {w[k]}: {o[v]}" for k, v in (("get", "good"), ("give_up", "but"), ("extra", "extra"))]


def _options(c: dict[str, Any], w: dict[str, str], mark: Any = lambda o: "○") -> list[str]:
    return [*(ln for o in c["options"] for ln in _option(o, mark(o), w)), *filter(None, [c["none"], c["others"]])]


def plan_text(d: dict[str, Any]) -> str:
    """``d``: what /api/plan_page answers."""
    p, w = d["plain"], d["plain_words"]
    out = [d["label"].upper(), p["title"], p["one"], *filter(None, [p["now"], p["made"] and f"({p['made']})"]), "", p["adds"]]
    for g in p["groups"]:
        out += [f"  {g['name']}"] if g["name"] else []
        out += [f"    {r['who']}: {r['what']}" + (f"  ({r['state']})" if r["state"] else "") for r in g["rows"]]
    if p["choices"]:
        out += ["", w["one_choice"] if len(p["choices"]) == 1 else w["choices"].replace("{n}", str(len(p["choices"])))]
        for c in p["choices"]:
            out += [f"  {c['question']}", *(f"  {ln}" for ln in _options(c, w, lambda o: "●" if c["picked"] == o["n"] else "○"))]
    if p["follows"]:
        out += ["", w["follows"], *(f"  - {f['text']}" for f in p["follows"])]
    if p["leaves"] or p["not"]:
        out += ["", w["leaves"], *([f"  {p['leaves']}"] if p["leaves"] else []), *([f"  {w['not']}", *(f"  - {x}" for x in p["not"])] if p["not"] else [])]
    a = d["actions"]
    buttons = [*([a["run"]["label"]] if a.get("run") else []), *([a["merge"]["label"]] if a.get("merge") else []), *([a["update"]["label"]] if a.get("update") else [])]
    out += ["", *(f"[{b}]" for b in buttons), f"▸ {w['more']}", " ".join([*([f"[{w['start']}]"] if a.get("approve") else []), *([f"[{w['change']}]"] if a.get("change") else []), p["cost"]])]
    return "\n".join(out)


def item_text(i: dict[str, Any]) -> str:
    """``i``: one of the list's items, as the ``agents`` message sends it."""
    out = [i["label"].upper(), i["heading"], i["why"], *([f"({i['made']})"] if i["made"] else [])]
    out += [f"  {'✓' if c['ok'] else '!'} {c['text']}" for c in i["checks"]]
    out += [*filter(None, [i["same"]]), *_options(i, i["words"])]
    if i.get("confirm"):
        out.append(" ".join(f"[{c}]" for c in i["confirm"]["choices"]))
    out += [" ".join(f"[{b['label']}]" for b in i["buttons"])] if i["buttons"] else []
    out += [f"▭ {i['field']}"] if i["field"] else []
    return "\n".join([*out, *([i["wait"]] if i["wait"] else []), *([f"▸ {i['words']['more']}: " + ", ".join(m["title"] for m in i["more"])] if i["more"] else [])])


def need_text(n: dict[str, Any]) -> str:
    """``n``: something finished that's his to say, as the Versions page has it (commit 25a)."""
    return "\n".join([n["title"], n["text"], *(f"  {'✓' if c['ok'] else '!'} {c['text']}" for c in n["checks"]), " ".join(f"[{b['label']}]" for b in n["buttons"])])
