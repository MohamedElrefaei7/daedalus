"""The token meter and the spend caps around every DeepSeek call.

Before sending: estimate input tokens from the request's characters (3.0
chars per token to start, then calibrated per session from the last call's
billed prompt_tokens), price the worst case (every input token a cache miss,
all of max_tokens used, at the current period's rate), and reserve it in the
ledger. If the daily cap would be crossed, ledger.reserve raises
CapExceeded and nothing leaves the machine.

While streaming: the line is an estimate (a leading "~"), with output
counted from the streamed characters and reasoning shown separately.

On the final chunk: the line snaps to the billed usage and the ledger row is
settled with estimated = false. If the stream is interrupted there is no
usage chunk, so the row is settled as an estimate instead (input all cache
miss, output from the streamed characters). It still counts toward the caps:
a stopped stream may have been billed.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable, Iterable

from daedalus.app import describe
from daedalus.core import activity

from . import ledger
from .config import Config
from .deepseek import Accumulator, DeepSeek, DeepSeekError, Reply, StreamInterrupted, request_chars
from .pricing import Usage, cost, is_peak, period, worst_case

START_CHARS_PER_TOKEN = 3.0


@dataclass(frozen=True)
class Reading:
    """What the meter line shows."""

    estimated: bool
    input_tokens: int
    cached_tokens: int | None  # None while estimating: the cache split is only known when billed
    output_tokens: int
    reasoning_tokens: int
    call_usd: float
    today_usd: float
    period: str
    agent: str = ""  # who made the call


def money(usd: float) -> str:
    """Two decimals from $0.10 up; four below, so small totals don't read as $0.00."""
    return f"${usd:.2f}" if usd >= 0.10 else f"${usd:.4f}"


def render(r: Reading) -> str:
    up = f"↑ {r.input_tokens:,}" + (f" ({r.cached_tokens:,} cached)" if r.cached_tokens is not None else "")
    down = f"↓ {r.output_tokens:,} (reasoning {r.reasoning_tokens:,})"
    line = f"{up}   {down}   ${r.call_usd:.4f} this call   {money(r.today_usd)} today   {r.period}"
    return ("~ " + line) if r.estimated else line


@dataclass(frozen=True)
class DayMeter:
    """Today, as a header shows it. ★ Computed only here, from the ledger and the running calls' Readings: no front end
    counts tokens itself, and the totals are the sums of what each agent used."""

    agents: tuple[tuple[str, int, int], ...]  # (agent, input, output); "" for calls from before the ledger said who
    approx: bool  # a call is still streaming: its output is counted from characters (≈)
    today_usd: float
    daily_cap: float
    period: str

    @property
    def input_tokens(self) -> int:
        return sum(i for _, i, _ in self.agents)

    @property
    def output_tokens(self) -> int:
        return sum(o for _, _, o in self.agents)


def day_meter(cfg: Config, base: "ledger.Day", live: Iterable[Reading] = (), when: dt.datetime | None = None) -> DayMeter:
    """``base`` is the day without the running calls (``ledger.day(settled=True)``). While a call streams, its output is the
    meter's estimate and its input isn't shown yet (only an estimate exists); once it's billed, both are the billed
    numbers, from the ledger."""
    live = list(live)
    by = {a or "": list(n) for a, n in base.agents.items()}
    for r in live:
        mine = by.setdefault(r.agent, [0, 0])
        mine[0] += 0 if r.estimated else r.input_tokens
        mine[1] += r.output_tokens
    return DayMeter(tuple((a, *n) for a, n in sorted(by.items())), any(r.estimated for r in live),
                    base.cost_usd + sum(r.call_usd for r in live), cfg.cap(), period(when or ledger.utc_now()))


def snapshot(cfg: Config, when: dt.datetime | None = None) -> DayMeter:
    """The day with nothing streaming, straight from the ledger."""
    now = when or ledger.utc_now()
    return day_meter(cfg, ledger.day(now), when=now)


def dollars(usd: float) -> str:
    """A cap as he'd write it: $1, $2.50."""
    return f"${usd:,.0f}" if usd == int(usd) else f"${usd:,.2f}"


def bar(m: DayMeter) -> dict[str, Any]:
    """The top bar (commit 17b): the same totals as ``render_day``, one piece at a time."""
    return {"up": f"↑ {m.input_tokens:,}", "down": f"↓ {'≈' if m.approx else ''}{m.output_tokens:,}",
            "share": min(1.0, m.today_usd / m.daily_cap) if m.daily_cap else 1.0,
            "today": f"{money(m.today_usd)} of {dollars(m.daily_cap)}", "period": m.period.capitalize()}


def render_day(m: DayMeter) -> str:
    """The header line: ↑ 12,480   ↓ ≈312   $0.21 of $1 today   off-peak"""
    down = f"≈{m.output_tokens:,}" if m.approx else f"{m.output_tokens:,}"
    return f"↑ {m.input_tokens:,}   ↓ {down}   {money(m.today_usd)} of {dollars(m.daily_cap)} today   {m.period}"


class Meter:
    """Per-session token estimation, calibrated from billed prompt_tokens."""

    def __init__(self, chars_per_token: float = START_CHARS_PER_TOKEN) -> None:
        self.chars_per_token = chars_per_token

    def tokens(self, chars: int) -> int:
        return math.ceil(chars / self.chars_per_token) if chars > 0 else 0

    def calibrate(self, chars: int, prompt_tokens: int | None) -> None:
        if prompt_tokens and prompt_tokens > 0 and chars > 0:
            self.chars_per_token = chars / prompt_tokens


class Interrupted(Exception):
    """A call stopped mid-stream (Ctrl-C, a dropped connection); it was recorded as an estimate."""

    def __init__(self, partial: Reply, reading: Reading, cause: BaseException) -> None:
        self.partial = partial
        self.reading = reading
        self.cause = cause
        what = "Ctrl-C" if isinstance(cause, KeyboardInterrupt) else str(cause)
        super().__init__(f"interrupted ({what}); recorded as an estimate: {render(reading)}")


def _streamed_usage(meter: Meter, input_tokens: int, reply: Reply) -> Usage:
    reasoning = meter.tokens(len(reply.reasoning))
    other = meter.tokens(len(reply.content) + sum(len(c.name) + len(c.arguments) for c in reply.tool_calls.values()))
    return Usage(prompt_cache_hit=0, prompt_cache_miss=input_tokens, completion=reasoning + other, reasoning=reasoning)


def _as_it_is(reply: Reply) -> list[tuple[str, str]]:
    return [("agent", reply.content)]


def metered_call(*args: Any, rows: Callable[[Reply], list[tuple[str, str]]] = _as_it_is, **kwargs: Any) -> tuple[Reply, Reading]:
    """``_metered_call``, recorded in the activity feed: what Mohamed said to start the turn, then what the agent
    said, or why there was no answer. ``rows``: what of a whole reply is recorded. ★ Nothing of one that was cut off ever is."""
    with activity.action(None, "say") as span:
        said = activity.take_said()
        if said:
            span.say("mohamed", said)
        try:
            reply, reading = _metered_call(*args, **kwargs)
        except Interrupted as e:
            span.say("agent", e.partial.content + "\n[interrupted]")
            raise
        except (ledger.CapExceeded, DeepSeekError) as e:
            span.say("tool", str(e))
            raise
        for role, text in [("tool", describe.CUT_OFF)] if reply.cut_off else rows(reply):
            span.say(role, text)
        return reply, reading


def _metered_call(
    ds: DeepSeek, meter: Meter, cfg: Config, session_id: str, messages: list[dict], tools: list[dict] | None,
    on_reading: Callable[[Reading], None] = lambda r: None,
    on_delta: Callable[[str, str], None] = lambda kind, text: None,
    now: Callable[[], dt.datetime] | None = None,
    run_id: str | None = None,
    run_cap: float | None = None,
    room: int | None = None,
) -> tuple[Reply, Reading]:
    """One capped, metered, ledgered streaming call. Raises CapExceeded, DeepSeekError, or Interrupted.

    ``room``: a longer reply than usual, after one that was cut off. ★ Its whole reservation has to fit under the daily cap, or it isn't
    sent (commit 24.0). Where only a task's own budget can't cover it, the call is made with the usual limit instead."""
    when, who = (now or ledger.utc_now)(), activity.who() or activity.UNKNOWN
    peak = is_peak(when)
    chars = request_chars(messages, tools)
    input_tokens = meter.tokens(chars)
    today_before = ledger.spent(since_utc=ledger.start_of_day(when))

    # The cap check and the reservation, before any network I/O.
    def reserve(max_tokens: int) -> int:
        return ledger.reserve(
            session_id=session_id, model=cfg.model, when=when, peak=peak, input_tokens=input_tokens,
            max_tokens=max_tokens, worst_case=worst_case(input_tokens, max_tokens, cfg.model, when), daily_cap=cfg.cap(),
            run_id=run_id, run_cap=run_cap,
        )

    limit = max(room or 0, cfg.max_tokens)
    try:
        row_id = reserve(limit)
    except ledger.CapExceeded as e:
        if limit == cfg.max_tokens or e.cap != "goal":
            raise
        limit = cfg.max_tokens
        row_id = reserve(limit)

    def estimate(reply: Reply) -> tuple[Usage, Decimal, Reading]:
        usage = _streamed_usage(meter, input_tokens, reply)
        c = cost(usage, cfg.model, when)
        return usage, c, Reading(True, input_tokens, None, usage.completion, usage.reasoning, float(c),
                                 today_before + float(c), period(when), who)

    try:
        ledger.sending(row_id)
        stream = ds.open_stream(model=cfg.model, messages=messages, tools=tools, max_tokens=limit,
                                reasoning_effort=cfg.reasoning_effort)
    except BaseException:
        ledger.cancel(row_id)  # never answered with a stream: nothing was billed
        raise

    acc: Accumulator

    def delta(kind: str, text: str) -> None:
        on_delta(kind, text)
        on_reading(estimate(acc.reply)[2])

    acc = Accumulator(delta)
    try:
        on_reading(estimate(acc.reply)[2])
        reply = ds.read_stream(stream, acc)
    except (StreamInterrupted, KeyboardInterrupt) as e:
        partial = e.partial if isinstance(e, StreamInterrupted) else acc.reply
        usage, c, reading = estimate(partial)
        ledger.settle(row_id, usage, c, estimated=True)
        on_reading(reading)
        raise Interrupted(partial, reading, e.cause if isinstance(e, StreamInterrupted) else e) from None

    usage = reply.usage
    assert usage is not None
    billed = cost(usage, cfg.model, when)
    ledger.settle(row_id, usage, billed, estimated=False)
    meter.calibrate(chars, reply.prompt_tokens)
    reading = Reading(False, usage.prompt, usage.prompt_cache_hit, usage.completion, usage.reasoning, float(billed),
                      ledger.spent(since_utc=ledger.start_of_day(when)), period(when), who)
    on_reading(reading)
    return reply, reading


__all__ = ["DayMeter", "DeepSeekError", "Interrupted", "Meter", "Reading", "day_meter", "metered_call", "render", "render_day",
           "snapshot"]
