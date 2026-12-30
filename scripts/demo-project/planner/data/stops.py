"""The stops of Larkhaven, and where they are."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Stop:
    id: str
    name: str
    x: int  # metres east of the harbour
    y: int  # metres north of it


STOPS = {s.id: s for s in (
    Stop("harbour", "Harbour", 0, 0),
    Stop("fishmarket", "Fish Market", 350, 120),
    Stop("customs", "Customs House", 700, 260),
    Stop("central", "Central Station", 1400, 700),
    Stop("theatre", "Theatre Square", 1650, 1050),
    Stop("library", "City Library", 1900, 1300),
    Stop("university", "University", 2500, 2100),
    Stop("botanic", "Botanic Garden", 3100, 2600),
    Stop("mill", "Old Mill", 900, 1900),
    Stop("hospital", "St Bride's Hospital", 1300, 2400),
    Stop("stadium", "Stadium", 2900, 500),
    Stop("airfield", "Airfield", 4800, 900),
    Stop("lighthouse", "Lighthouse", -1600, -400),
    Stop("island", "Gull Island", -2300, 300),
)}


def named(text: str) -> Stop | None:
    """The stop somebody typed, by its name or its id."""
    typed = " ".join(text.split()).casefold()
    return next((s for s in STOPS.values() if typed in (s.id, s.name.casefold())), None)
