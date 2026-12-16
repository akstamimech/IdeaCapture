"""The cooling-off: settings changes that weaken the app are held, not applied.

See PRINCIPLES.md. A change that makes the check-in easier to avoid (fewer days, a later
time, a threshold that hides echoes) is held for at least 14 days and must be confirmed
in two weekly reviews before it takes effect. Changes that strengthen the app, and every
setting this module doesn't guard, apply at once.

State lives in guard.json next to config.json. Deleting it re-baselines on the current
settings: this is a speed bump against a bad evening, not a lock against yourself.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from scheduler import Schedule, schedule_from_config

COOLING_OFF = timedelta(days=14)
CONFIRMATIONS_NEEDED = 2
ECHO_THRESHOLD_LIMIT = 0.85
DEFAULT_THRESHOLD = 0.75

LABELS = {
    "checkin_time": "Check-in time",
    "checkin_days": "Check-in days",
    "echo_threshold": "Echo threshold",
}
GUARDED = tuple(LABELS)


# ---------------------------------------------------------------------------
# What counts as weakening (pure)
# ---------------------------------------------------------------------------

def _schedule(key: str, value) -> Schedule:
    return schedule_from_config({key: value})


def _threshold(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return DEFAULT_THRESHOLD


def is_weakening(key: str, old, new) -> bool:
    if key == "checkin_time":
        return _schedule(key, new).at > _schedule(key, old).at
    if key == "checkin_days":
        return not _schedule(key, old).daily_days <= _schedule(key, new).daily_days
    if key == "echo_threshold":
        o, n = _threshold(old), _threshold(new)
        return n > o and n > ECHO_THRESHOLD_LIMIT
    return False


def _show(key: str, value) -> str:
    if key == "checkin_days" and isinstance(value, list):
        return ", ".join(str(d)[:3].capitalize() for d in value) or "none"
    return str(value)


def describe(key: str, old, new) -> str:
    return f"{LABELS.get(key, key)} from {_show(key, old)} to {_show(key, new)}"


# ---------------------------------------------------------------------------
# Holding and applying (state in guard.json)
# ---------------------------------------------------------------------------

@dataclass
class Pending:
    key: str
    requested: object
    requested_on: date
    confirmations: list[str] = field(default_factory=list)  # ISO dates of weekly reviews


class Guard:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._accepted: dict | None = None
        self._pending: dict[str, Pending] = {}
        self._load()

    # -- storage ----------------------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._accepted = dict(data["accepted"])
            for key, p in (data.get("pending") or {}).items():
                self._pending[key] = Pending(key, p["requested"], date.fromisoformat(p["requested_on"]),
                                             list(p.get("confirmations") or []))
        except (OSError, ValueError, KeyError, TypeError):
            logging.exception("guard.json unreadable; taking current settings as the baseline")
            self._accepted, self._pending = None, {}

    def _save(self) -> None:
        data = {
            "accepted": self._accepted,
            "pending": {k: {"requested": p.requested, "requested_on": p.requested_on.isoformat(),
                            "confirmations": p.confirmations} for k, p in self._pending.items()},
        }
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    # -- public -----------------------------------------------------------------
    def accepted(self, key: str):
        return (self._accepted or {}).get(key)

    def pending(self) -> list[Pending]:
        return list(self._pending.values())

    def describe_pending(self, p: Pending) -> str:
        return describe(p.key, self.accepted(p.key), p.requested)

    def check(self, cfg: dict, today: date) -> tuple[dict, list[str]]:
        """Settings to actually use, plus notices for changes held just now."""
        if self._accepted is None:
            self._accepted = {k: cfg.get(k) for k in GUARDED}
            self._save()
            return dict(cfg), []

        effective = dict(cfg)
        notices = []
        changed = False
        for key in GUARDED:
            old, new = self._accepted.get(key), cfg.get(key)
            if new == old:
                if self._pending.pop(key, None) is not None:
                    changed = True  # config reverted: the request is withdrawn
                continue
            if not is_weakening(key, old, new):
                self._accepted[key] = new
                self._pending.pop(key, None)
                changed = True
                continue
            effective[key] = old
            held = self._pending.get(key)
            if held is None or held.requested != new:
                self._pending[key] = Pending(key, new, today)
                changed = True
                notices.append(
                    f"{describe(key, old, new)} is on hold: it makes check-ins easier to avoid, so it "
                    f"needs 14 days and a yes in two Sunday reviews before it applies."
                )
        if changed:
            self._save()
        return effective, notices

    def decide(self, key: str, decision: str, today: date) -> str:
        """'confirm' or 'drop' a held change at a weekly review: 'applied', 'held' or 'dropped'."""
        held = self._pending.get(key)
        if held is None:
            return "dropped"
        if decision == "drop":
            del self._pending[key]
            self._save()
            return "dropped"
        if today.isoformat() not in held.confirmations:
            held.confirmations.append(today.isoformat())
        if len(held.confirmations) >= CONFIRMATIONS_NEEDED and today - held.requested_on >= COOLING_OFF:
            self._accepted[key] = held.requested
            del self._pending[key]
            self._save()
            return "applied"
        self._save()
        return "held"

