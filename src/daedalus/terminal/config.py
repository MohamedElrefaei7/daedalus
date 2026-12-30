"""~/.config/daedalus/config.toml: the agent profile and the daily cap.

Every key is optional; a missing file means all defaults. An unknown key is
an error, so a misspelled cap (dailly_cap) can't silently fall back to the
default.

★ There's one cap, per day (commit 22.0): ``daily_cap``, here or in a project's daedalus.toml ([agents]), which wins while
you work in that project. It's read again at every call (``Config.cap``), so raising it takes effect at once. A session cap
left over from before is ignored, and said (``notes``).
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

from daedalus import places

DEFAULT_CONFIG = places.at(".config/daedalus/config.toml")

REASONING_EFFORTS = ("low", "high", "max")
DAILY_CAP = 1.00
# From before commit 22.0. The old cap's name is still read as the new one's, except at what its default was: that was
# nobody's choice, and the cap is $1 now.
OLD_SESSION, OLD_DAILY, OLD_DEFAULT = "session_cap_usd", "daily_cap_usd", 3.00
SESSION_CAP_IGNORED = "There's no session cap any more, only a daily one, so session_cap_usd in {path} is ignored. You can delete it."
OLD_DAILY_IS_ONE = "The daily cap is $1.00 now, so daily_cap_usd = 3.00 in {path} counts as $1.00. For another amount, write daily_cap there."


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    model: str = "deepseek-flash"
    reasoning_effort: str = "low"  # sent on every request; DeepSeek's default is high
    max_tokens: int = 8000  # sent on every request; thinking mode would default to 64K
    daily_cap: float = DAILY_CAP
    ui_idle_minutes: int = 30  # `daedalus ui` exits after this long with no connected tab (commit 14a)
    plan_minutes: int = 10  # a planning conversation with Claude is stopped after this long (commit 23e)
    plan_turns: int = 40  # or after this many of Claude's turns
    # Not keys: the file this came from, the project's checkout, and what to say about the file once, at the start.
    path: Path | None = field(default=None, compare=False)
    repo: Path | None = field(default=None, compare=False)
    notes: tuple[str, ...] = field(default=(), compare=False)

    def at(self, repo: Path) -> "Config":
        """The same settings, working in ``repo``."""
        return self if self.repo == repo else replace(self, repo=repo)

    def cap(self) -> float:
        """★ Today's cap as the files say now: the project's daedalus.toml, else the config file. One that can't be read,
        because he's in the middle of editing it, leaves the cap as it was when daedalus started."""
        from daedalus.sandbox.config import agents_config
        from daedalus.sandbox.errors import SandboxConfigError

        if self.repo is not None:
            try:
                if (own := agents_config(self.repo).daily_cap) is not None:
                    return own
            except SandboxConfigError:
                pass
        try:
            return load_config(self.path).daily_cap if self.path is not None else self.daily_cap
        except ConfigError:
            return self.daily_cap


    def cap_file(self) -> tuple[Path, bool]:
        """Where today's cap is set, for Mohamed to change it: (the file, whether it's the project's daedalus.toml)."""
        from daedalus.sandbox.config import FILENAME, agents_config
        from daedalus.sandbox.errors import SandboxConfigError

        try:
            if self.repo is not None and agents_config(self.repo).daily_cap is not None:
                return self.repo / FILENAME, True
        except SandboxConfigError:
            pass
        return self.path or DEFAULT_CONFIG, False


KEYS = ("model", "reasoning_effort", "max_tokens", "daily_cap", "ui_idle_minutes", "plan_minutes", "plan_turns")


def load_config(path: str | os.PathLike[str] | None = None) -> Config:
    p = Path(os.path.expanduser(os.fspath(path if path is not None else DEFAULT_CONFIG)))
    try:
        with open(p, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return Config(path=p)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{p}: not valid TOML: {e}") from None
    known = {f.name: f for f in fields(Config) if f.name in KEYS}
    notes = []
    if data.pop(OLD_SESSION, None) is not None:
        notes.append(SESSION_CAP_IGNORED.format(path=p))
    old = data.pop(OLD_DAILY, None)
    if old is not None and "daily_cap" not in data:
        data["daily_cap"] = DAILY_CAP if old == OLD_DEFAULT else old
        if old == OLD_DEFAULT:
            notes.append(OLD_DAILY_IS_ONE.format(path=p))
    unknown = sorted(set(data) - set(known))
    if unknown:
        raise ConfigError(f"{p}: unknown key(s) {', '.join(unknown)}; known: {', '.join(known)}")
    values = {}
    for name, value in data.items():
        want = known[name].type
        if want == "float" and isinstance(value, int) and not isinstance(value, bool):
            value = float(value)
        ok = {"str": str, "int": int, "float": float}[want]
        if not isinstance(value, ok) or isinstance(value, bool):
            raise ConfigError(f"{p}: {name} must be a {want}, got {value!r}")
        values[name] = value
    cfg = Config(**values, path=p, notes=tuple(notes))
    from .pricing import PRICES

    if cfg.model not in PRICES["models"]:
        raise ConfigError(f"{p}: model {cfg.model!r} has no price; known: {', '.join(PRICES['models'])}")
    if cfg.reasoning_effort not in REASONING_EFFORTS:
        raise ConfigError(f"{p}: reasoning_effort must be one of {', '.join(REASONING_EFFORTS)}")
    if not 1 <= cfg.max_tokens <= 393216:
        raise ConfigError(f"{p}: max_tokens must be between 1 and 393216")
    if cfg.ui_idle_minutes < 1:
        raise ConfigError(f"{p}: ui_idle_minutes must be at least 1")
    if cfg.plan_minutes < 1 or cfg.plan_turns < 1:
        raise ConfigError(f"{p}: plan_minutes and plan_turns must be at least 1")
    if not 0 <= cfg.daily_cap < float("inf"):
        raise ConfigError(f"{p}: daily_cap must be an amount in dollars, 0 or more")
    return cfg
