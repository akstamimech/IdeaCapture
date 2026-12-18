"""Check-in records: one file per daily check-in and per weekly review, in the vault.

Records never hold personal thoughts' text or ids; decisions on those live on the thoughts.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path

from vault import dump_document, parse_document, write_atomic

DAILY_DIR = "checkins/daily"
WEEKLY_DIR = "checkins/weekly"


@dataclass
class Commitment:
    text: str
    step: str
    thought_id: str | None
    set_on: date


@dataclass
class DailyRecord:
    for_date: date
    answered_at: datetime
    yesterday: dict | None
    next: Commitment | None
    decisions: list[dict] = field(default_factory=list)
    brief: str | None = None  # what Claude said you had been thinking about


@dataclass
class WeeklyRecord:
    week: str
    for_date: date
    answered_at: datetime
    yesterday: dict | None
    direction: str | None
    next: Commitment | None
    decisions: list[dict] = field(default_factory=list)


def iso_week(d: date) -> str:
    year, week, _ = d.isocalendar()
    return f"{year}-W{week:02d}"


# ---------------------------------------------------------------------------
# Serialising
# ---------------------------------------------------------------------------

def _commitment_to_dict(c: Commitment | None) -> dict | None:
    if c is None:
        return None
    d = asdict(c)
    d["set_on"] = c.set_on.isoformat()
    return d


def _commitment_from_dict(d: dict | None) -> Commitment | None:
    if not d:
        return None
    return Commitment(d.get("text", ""), d.get("step", ""), d.get("thought_id"),
                      date.fromisoformat(str(d["set_on"])))


def _summary(yesterday: dict | None, nxt: Commitment | None, decisions: list[dict],
             direction: str | None = None) -> str:
    lines = []
    if direction:
        lines.append(f"Direction: {direction}")
    if yesterday:
        c = yesterday.get("commitment") or {}
        note = f" ({yesterday['note']})" if yesterday.get("note") else ""
        lines.append(f"Last one thing: {c.get('text', '')}: {yesterday.get('result')}{note}")
    if nxt:
        lines.append(f"Next one thing: {nxt.step or nxt.text}")
    for d in decisions:
        subject = d.get("thought") or f"{d.get('new')} vs {d.get('old')}"
        lines.append(f"{d.get('kind')}: {subject}: {d.get('decision')}")
    return "\n".join(lines) or "No answers."


def daily_path(root: Path, d: date) -> Path:
    return root / DAILY_DIR / f"{d:%Y}" / f"{d:%m}" / f"{d.isoformat()}.md"


def weekly_path(root: Path, week: str) -> Path:
    return root / WEEKLY_DIR / f"{week}.md"


def write_daily(root: Path, rec: DailyRecord) -> Path:
    path = daily_path(root, rec.for_date)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "kind": "daily",
        "for_date": rec.for_date.isoformat(),
        "answered_at": rec.answered_at.isoformat(timespec="seconds"),
        "yesterday": rec.yesterday,
        "next": _commitment_to_dict(rec.next),
        "decisions": rec.decisions,
        "brief": rec.brief,
    }
    write_atomic(path, dump_document(meta, _summary(rec.yesterday, rec.next, rec.decisions)))
    return path


def write_weekly(root: Path, rec: WeeklyRecord) -> Path:
    path = weekly_path(root, rec.week)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "kind": "weekly",
        "week": rec.week,
        "for_date": rec.for_date.isoformat(),
        "answered_at": rec.answered_at.isoformat(timespec="seconds"),
        "yesterday": rec.yesterday,
        "direction": rec.direction,
        "next": _commitment_to_dict(rec.next),
        "decisions": rec.decisions,
    }
    write_atomic(path, dump_document(meta, _summary(rec.yesterday, rec.next, rec.decisions, rec.direction)))
    return path


def _read_meta(path: Path) -> dict | None:
    try:
        meta, _ = parse_document(path.read_text(encoding="utf-8"))
        return meta
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _daily_from_meta(meta: dict) -> DailyRecord:
    return DailyRecord(
        date.fromisoformat(str(meta["for_date"])),
        datetime.fromisoformat(str(meta["answered_at"])),
        meta.get("yesterday"),
        _commitment_from_dict(meta.get("next")),
        list(meta.get("decisions") or []),
        meta.get("brief") or None,
    )


def _weekly_from_meta(meta: dict) -> WeeklyRecord:
    return WeeklyRecord(
        str(meta["week"]),
        date.fromisoformat(str(meta["for_date"])),
        datetime.fromisoformat(str(meta["answered_at"])),
        meta.get("yesterday"),
        meta.get("direction"),
        _commitment_from_dict(meta.get("next")),
        list(meta.get("decisions") or []),
    )


BAD_RECORD = (KeyError, ValueError, TypeError, AttributeError)


def load_daily(root: Path, d: date) -> DailyRecord | None:
    meta = _read_meta(daily_path(root, d))
    try:
        return _daily_from_meta(meta) if meta else None
    except BAD_RECORD:
        return None


def load_weekly(root: Path, week: str) -> WeeklyRecord | None:
    meta = _read_meta(weekly_path(root, week))
    try:
        return _weekly_from_meta(meta) if meta else None
    except BAD_RECORD:
        return None


def is_done(root: Path, kind: str, d: date) -> bool:
    if kind == "daily":
        return load_daily(root, d) is not None
    rec = load_weekly(root, iso_week(d))
    return rec is not None and rec.for_date == d


def _all_records(root: Path) -> list[DailyRecord | WeeklyRecord]:
    records: list = []
    for path in (root / DAILY_DIR).rglob("*.md"):
        meta = _read_meta(path)
        if meta:
            try:
                records.append(_daily_from_meta(meta))
            except BAD_RECORD:
                continue
    for path in (root / WEEKLY_DIR).glob("*.md"):
        meta = _read_meta(path)
        if meta:
            try:
                records.append(_weekly_from_meta(meta))
            except BAD_RECORD:
                continue
    # Same date: a weekly review counts as later than a daily check-in.
    records.sort(key=lambda r: (r.for_date, isinstance(r, WeeklyRecord), r.answered_at))
    return records


def records_between(root: Path, start: date, end: date) -> list[DailyRecord | WeeklyRecord]:
    return [r for r in _all_records(root) if start <= r.for_date <= end]


def open_commitment(root: Path, before: date) -> Commitment | None:
    """The next one thing set by the newest record before that date."""
    earlier = [r for r in _all_records(root) if r.for_date < before]
    return earlier[-1].next if earlier else None


def last_direction_lines(root: Path, n: int = 4, before: date | None = None) -> list[tuple[str, str]]:
    lines = []
    for path in (root / WEEKLY_DIR).glob("*.md"):
        meta = _read_meta(path)
        if not meta or not meta.get("direction"):
            continue
        try:
            rec = _weekly_from_meta(meta)
        except BAD_RECORD:
            continue
        if before is None or rec.for_date < before:
            lines.append((rec.for_date, rec.week, rec.direction))
    lines.sort()
    return [(week, line) for _, week, line in lines[-n:]] if n > 0 else []


def deferred_conflicts(root: Path, start: date, end: date) -> list[dict]:
    latest: dict[tuple[str, str], dict] = {}
    for rec in records_between(root, start, end):
        for d in rec.decisions:
            if d.get("kind") == "conflict":
                latest[(d.get("new"), d.get("old"))] = d
    return [d for d in latest.values() if d.get("decision") == "defer"]
