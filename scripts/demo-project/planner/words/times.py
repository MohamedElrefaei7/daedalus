"""Times of day and how long something takes."""


def clock(minute: int) -> str:
    """09:05. After midnight it goes on from 00:00."""
    return f"{minute // 60 % 24:02d}:{minute % 60:02d}"


def read_clock(text: str) -> int | None:
    """Minutes after midnight from "9:05", or None when it isn't a time."""
    hours, colon, minutes = text.strip().partition(":")
    if not (colon and hours.isdigit() and minutes.isdigit() and len(minutes) == 2):
        return None
    return int(hours) * 60 + int(minutes) if int(hours) < 24 and int(minutes) < 60 else None


def how_long(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h {rest} min" if rest else f"{hours} h"
