"""The page's HTML. Everything somebody typed is escaped here."""

from html import escape

from planner.data.stops import STOPS
from planner.routing.trip import Trip
from planner.web.forms import Asked
from planner.web.style import CSS
from planner.words import legs
from planner.words.times import clock


def page(body: str) -> str:
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>Larkhaven trips</title><style>{CSS}</style><h1>Larkhaven trips</h1>{body}</html>")


def _stops(name: str, chosen: str) -> str:
    options = "".join(f'<option value="{s.id}"{" selected" if s.id == chosen else ""}>{escape(s.name)}</option>' for s in sorted(STOPS.values(), key=lambda s: s.name))
    return f'<select name="{name}">{options}</select>'


def search(start: str = "harbour", end: str = "university", after: str = "9:00") -> str:
    return (f'<form action="/trip"><label>From {_stops("from", start)}</label><label>To {_stops("to", end)}</label>'
            f'<label>Leave after <input name="after" value="{escape(after, quote=True)}"></label><button>Find a trip</button></form>')


def trip(found: Trip) -> str:
    steps = "".join(f"<li>{escape(legs.leg(leg))}</li>" for leg in found.legs)
    return (f'<section class="trip"><h2>{escape(STOPS[found.start].name)} to {escape(STOPS[found.end].name)}</h2>'
            f'<p>{escape(legs.trip(found))}</p><ol>{steps}</ol></section>')


def nothing(asked: Asked) -> str:
    return f'<p class="trip">Nothing goes from {escape(STOPS[asked.start].name)} to {escape(STOPS[asked.end].name)} after {clock(asked.after)} today.</p>'


def wrong(why: str) -> str:
    return f'<p class="trip">{escape(why)}</p>'
