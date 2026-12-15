"""When a check-in is due, and the snooze rule (once per check-in, for one hour)."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Callable

DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SNOOZE = timedelta(hours=1)


@dataclass(frozen=True)
class Schedule:
    at: time = time(18, 0)
    daily_days: frozenset[int] = frozenset({0, 1, 2, 3, 4})
    weekly_day: int = 6


def schedule_from_config(cfg: dict) -> Schedule:
    default = Schedule()
    at = default.at
    try:
        hh, mm = str(cfg.get("checkin_time", "18:00")).split(":")
        at = time(int(hh), int(mm))
    except (ValueError, TypeError):
        logging.warning("Invalid checkin_time %r, using 18:00", cfg.get("checkin_time"))

    days = default.daily_days
    raw_days = cfg.get("checkin_days", list(DAY_NAMES[:5]))
    try:
        parsed = frozenset(DAY_NAMES.index(str(d).lower()[:3]) for d in raw_days)
        if parsed:
            days = parsed
    except (ValueError, TypeError):
        logging.warning("Invalid checkin_days %r, using weekdays", raw_days)

    weekly = default.weekly_day
    try:
        weekly = DAY_NAMES.index(str(cfg.get("weekly_day", "sun")).lower()[:3])
    except ValueError:
        logging.warning("Invalid weekly_day %r, using Sunday", cfg.get("weekly_day"))
    return Schedule(at, days, weekly)


def due_kind(now: datetime, sched: Schedule, done: Callable[[str, date], bool]) -> str | None:
    """"weekly" or "daily" when that check-in's time has passed today and it isn't done."""
    if now.time() < sched.at:
        return None
    today = now.date()
    weekday = today.weekday()
    if weekday == sched.weekly_day:
        kind = "weekly"
    elif weekday in sched.daily_days:
        kind = "daily"
    else:
        return None
    return None if done(kind, today) else kind


@dataclass
class Snooze:
    used: set = field(default_factory=set)
    until: datetime | None = None

    def can_snooze(self, kind: str, d: date) -> bool:
        return (kind, d) not in self.used

    def snooze(self, kind: str, now: datetime) -> bool:
        if not self.can_snooze(kind, now.date()):
            return False
        self.used.add((kind, now.date()))
        self.until = now + SNOOZE
        return True

    def is_snoozed(self, now: datetime) -> bool:
        return self.until is not None and now < self.until


@dataclass
class RetryGate:
    """After a check-in fails to prepare, wait an hour before trying that kind again."""

    blocked_until: dict = field(default_factory=dict)

    def fail(self, kind: str, now: datetime) -> None:
        self.blocked_until[kind] = now + timedelta(hours=1)

    def blocked(self, kind: str, now: datetime) -> bool:
        until = self.blocked_until.get(kind)
        return until is not None and now < until
