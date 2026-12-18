"""Which open notes the daily check-in asks about.

Pure: takes thoughts and urgencies, returns the day's cards in order.

- Critical thoughts are always shown, oldest first, at most `max_extra_critical` on top of
  the regular cards.
- The regular cards (at most `max_cards`) fill three slots in order: soon thoughts (a new
  thought that contradicts something or echoes an earlier idea comes first), then new thoughts
  since the last check-in, then the thoughts gone longest without being shown.
- Later (`later_until` after today) holds back someday and unrated thoughts, never soon or
  critical ones.
- `again`: thoughts already on today's cards (a reopened check-in) come back first.
"""
from __future__ import annotations

from datetime import date

from vault import Thought

URGENT = ("critical", "soon")


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _ignored_since(t: Thought) -> date:
    return _date(t.meta.get("last_shown")) or t.day


def select_cards(open_thoughts: list[Thought], urgency: dict[str, str], new_ids: set[str],
                 conflict_ids: set[str], today: date, max_cards: int = 5,
                 max_extra_critical: int = 3, again: set[str] = frozenset()) -> list[Thought]:
    def level(t: Thought) -> str:
        return urgency.get(t.id) or "none"

    def held(t: Thought) -> bool:
        until = _date(t.meta.get("later_until"))
        return level(t) not in URGENT and until is not None and until > today

    by_age = sorted(open_thoughts, key=lambda t: (_ignored_since(t), t.created))
    critical = [t for t in by_age if level(t) == "critical"][:max_extra_critical]
    chosen = {t.id for t in critical}
    regular: list[Thought] = []

    def take(candidates) -> None:
        for t in candidates:
            if len(regular) >= max_cards:
                return
            if t.id not in chosen and level(t) != "critical" and not held(t):
                chosen.add(t.id)
                regular.append(t)

    take_again = [t for t in by_age if t.id in again and level(t) != "critical"]
    for t in take_again[:max_cards]:
        chosen.add(t.id)
        regular.append(t)
    take(t for t in by_age if t.id in new_ids and t.id in conflict_ids)
    take(t for t in by_age if level(t) == "soon")
    take(sorted((t for t in open_thoughts if t.id in new_ids), key=lambda t: t.created))
    take(by_age)
    return critical + regular
