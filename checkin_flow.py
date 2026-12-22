"""What a check-in shows (prepare_*) and what answering it changes in the vault (apply_*).

No UI here. Personal thoughts are read only from personal/ and only for the local review;
they are never handed to the echo index or the advisor.
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from advisor import URGENCIES, Advisor, Conflict, Rating
from cards import select_cards
from checkins import (
    Commitment,
    DailyRecord,
    WeeklyRecord,
    deferred_conflicts,
    iso_week,
    last_direction_lines,
    load_daily,
    load_weekly,
    open_commitment,
    records_between,
    write_daily,
    write_weekly,
)
from echoes import EchoIndex
from vault import Thought, find_thought, iter_thoughts, load_thought, share_thought, update_thought

STALLED_AFTER = timedelta(days=14)
LATER = timedelta(days=7)
CARD_DECISIONS = ("next", "done", "later", "let_go")
NEW_WINDOW = timedelta(days=7)  # unchecked thoughts this recent count as new (weekends, missed days)


def _as_list(value) -> list:
    return [str(v) for v in value] if isinstance(value, list) else []


def _as_date(value, fallback: date) -> date:
    try:
        return date.fromisoformat(str(value)) if value else fallback
    except ValueError:
        return fallback


@dataclass
class EchoItem:
    thought: Thought
    matches: list[tuple[Thought, float]]
    let_go_dates: dict[str, str] = field(default_factory=dict)


@dataclass
class Card:
    """One open note the daily check-in asks about."""
    thought: Thought
    urgency: str
    reason: str
    take: str
    related: list[tuple[Thought, str]]  # (thought, "similar" or "let go on <date>")
    conflicts: list[Conflict]
    together: list[Thought]             # the others in its group
    together_why: str = ""


@dataclass
class DailyPlan:
    for_date: date
    commitment: Commitment | None
    candidates: list[Thought]
    echoes: list[EchoItem]
    conflicts: list[Conflict]
    personal: list[Thought]
    existing: DailyRecord | None
    new: list[Thought] = field(default_factory=list)  # shared thoughts checked in this check-in
    brief: str | None = None                          # None when Claude couldn't be reached
    cards: list[Card] = field(default_factory=list)
    commitment_thought: Thought | None = None
    # Echo check: new notes the index couldn't check (the phone, before the laptop indexed them),
    # and notes marked so earlier that were checked now.
    unchecked: list[str] = field(default_factory=list)
    echo_rechecked: list[str] = field(default_factory=list)
    # Settings changes on hold, asked here because last week's review was done on the phone
    # (filled by the app, like WeeklyPlan.held_changes), and that review's ISO week.
    held_changes: list[tuple[str, str, str]] = field(default_factory=list)
    held_week: str | None = None


@dataclass
class WeeklyPlan:
    week: str
    for_date: date
    commitment: Commitment | None
    direction: str | None
    candidates: list[Thought]
    circling: list[EchoItem]
    stalled: list[Thought]
    deferred: list[Conflict]
    personal: list[Thought]
    existing: WeeklyRecord | None
    # Settings changes on hold (see guard.py): (setting, description, requested on), filled by the app.
    held_changes: list[tuple[str, str, str]] = field(default_factory=list)
    # Open notes the daily cards didn't reach this week, oldest first.
    unshown: list[Thought] = field(default_factory=list)


@dataclass
class Answers:
    result: str | None = None
    note: str = ""
    idea_done: bool = False
    next_text: str = ""
    next_step: str = ""
    next_thought_id: str | None = None
    echo: dict[str, str] = field(default_factory=dict)
    conflict: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    stalled: dict[str, str] = field(default_factory=dict)
    personal: dict[str, str] = field(default_factory=dict)
    changes: dict[str, str] = field(default_factory=dict)  # setting -> confirm, drop or later
    cards: dict[str, str] = field(default_factory=dict)    # thought id -> one of CARD_DECISIONS
    unshown: dict[str, str] = field(default_factory=dict)  # thought id -> keep, done or let_go


# ---------------------------------------------------------------------------
# Preparing
# ---------------------------------------------------------------------------

def _directions(started: list[Thought], commitment: Commitment | None,
                lines: list[tuple[str, str]]) -> list[tuple[str, str]]:
    out = [(f"thought:{t.id}", t.text) for t in started]
    if commitment is not None:
        out.append(("commitment", commitment.step or commitment.text))
    out.extend((f"week:{w}", line) for w, line in lines)
    return out


def _let_go_dates(matches: list[tuple[Thought, float]]) -> dict[str, str]:
    return {m.id: str(m.meta.get("status_changed", "")) for m, _ in matches if m.status == "let_go"}


OPEN = ("open", "started")


def _saved_rating(t: Thought) -> Rating:
    urgency = str(t.meta.get("urgency") or "none")
    return Rating(urgency if urgency in URGENCIES else "none", str(t.meta.get("urgency_reason") or ""), "")


def _save_ratings(by_id: dict[str, Thought], ratings: dict[str, Rating], today: date) -> None:
    for tid, r in ratings.items():
        t = by_id.get(tid)
        if t is None or t.private:
            continue
        if t.meta.get("urgency") == r.urgency:
            continue  # reasons are reworded every read; rewriting for that only churns OneDrive
        try:
            by_id[tid] = update_thought(t, today=today, urgency=r.urgency, urgency_reason=r.reason,
                                        urgency_rated=today.isoformat())
        except OSError as e:
            logging.warning("Could not save a rating: %s", type(e).__name__)


def prepare_daily(root: Path, today: date, index: EchoIndex, advisor: Advisor, threshold: float) -> DailyPlan:
    shared = list(iter_thoughts(root))
    index.sync(shared)
    by_id = {t.id: t for t in shared}
    # New = not yet looked at by a check-in, from the last week: covers weekends and missed days.
    # Checked today still counts, so reopening today's check-in shows the same thing.
    todays = [t for t in shared if t.meta.get("checked_on") in (None, "", today.isoformat())
              and today - NEW_WINDOW < t.day <= today]

    known = getattr(index, "known", lambda t: True)
    today_ids = {t.id for t in todays}
    # Notes checked earlier without an echo check (on the phone) get it now, if the index can.
    catch_up = [t for t in shared if t.meta.get("echo_checked") is False and t.id not in today_ids and known(t)]
    echoes = []
    for t in todays + catch_up:
        matches = [(by_id[i], s) for i, s in index.echoes(t, threshold, t.day) if i in by_id]
        if matches:
            echoes.append(EchoItem(t, matches, _let_go_dates(matches)))
    unchecked = [t.id for t in todays if not known(t)]
    echo_rechecked = [t.id for t in todays + catch_up if t.meta.get("echo_checked") is False and known(t)]

    existing = load_daily(root, today)
    again = {str(d.get("thought")) for d in (existing.decisions if existing else []) if d.get("kind") == "card"}
    commitment = open_commitment(root, before=today)
    started = [t for t in shared if t.status == "started"]
    open_thoughts = [t for t in shared if t.status in OPEN]
    related = {t.id: [by_id[i] for i, _ in index.nearest(t, 5, t.day) if i in by_id and i != t.id]
               for t in todays if t.status in OPEN}
    step = (commitment.step or commitment.text) if commitment else None
    directions = _directions([], commitment, last_direction_lines(root, 4, before=today))
    read = advisor.read_notes(open_thoughts, related, step, directions, today) if open_thoughts else None

    ratings: dict[str, Rating] = {}
    groups: list[tuple[list[str], str]] = []
    conflicts: list[Conflict] = []
    if read is not None:
        _save_ratings(by_id, read.ratings, today)
        ratings, groups = read.ratings, read.groups
        conflicts = [c for c in read.conflicts if c.other_ref != f"thought:{c.new_id}"]
    open_thoughts = [by_id[t.id] for t in open_thoughts]
    rating = {t.id: ratings.get(t.id) or _saved_rating(t) for t in open_thoughts}

    caught = {item.thought.id for item in echoes} - today_ids
    new_ids = today_ids | caught  # a caught-up echo is as new as the day it was finally checked
    # New notes that contradict something or echo an earlier idea need a decision first.
    conflict_ids = ({c.new_id for c in conflicts} | {item.thought.id for item in echoes}) & new_ids
    chosen = select_cards(open_thoughts, {i: r.urgency for i, r in rating.items()}, new_ids, conflict_ids, today,
                          again=again)
    echo_by_id = {item.thought.id: item for item in echoes}
    cards = []
    for t in chosen:
        item = echo_by_id.get(t.id)
        rel = []
        if item is not None:
            for m, _ in item.matches:
                when = item.let_go_dates.get(m.id)
                rel.append((m, f"let go on {when}" if m.id in item.let_go_dates else "similar"))
        group = next((g for g in groups if t.id in g[0]), None)
        together = [by_id[i] for i in group[0] if i != t.id and i in by_id] if group else []
        r = rating[t.id]
        cards.append(Card(t, r.urgency, r.reason, r.take, rel, [c for c in conflicts if c.new_id == t.id],
                          together, group[1] if group else ""))

    commitment_thought = by_id.get(commitment.thought_id) if commitment and commitment.thought_id else None
    personal = [t for t in iter_thoughts(root, private=True) if t.day == today]
    return DailyPlan(today, commitment, started, echoes, conflicts, personal, existing, todays,
                     read.brief if read is not None and read.brief else None, cards, commitment_thought,
                     unchecked, echo_rechecked)


def _stalled(root: Path, shared: list[Thought], today: date) -> list[Thought]:
    recent = records_between(root, today - STALLED_AFTER, today)
    recent_next = {r.next.thought_id for r in recent if r.next and r.next.thought_id}
    out = []
    for t in shared:
        if t.status != "started" or t.id in recent_next:
            continue
        if _as_date(t.meta.get("status_changed"), t.day) < today - STALLED_AFTER:
            out.append(t)
    return out


def _ref_text(ref: str, by_id: dict[str, Thought], commitment: Commitment | None,
              lines: dict[str, str]) -> str:
    kind, _, key = ref.partition(":")
    if kind == "thought" and key in by_id:
        return by_id[key].text
    if kind == "commitment" and commitment is not None:
        return commitment.step or commitment.text
    if kind == "week":
        return lines.get(key, "")
    return ""


def needs_held_changes(root: Path, today: date) -> str | None:
    """The ISO week of the latest weekly review if it was done on the phone (which can't decide
    held settings changes), is from this week or last week, and no daily check-in since asked
    about it; else None. The laptop then asks at its next daily check-in."""
    weeklies = [r for r in records_between(root, today - timedelta(days=13), today) if isinstance(r, WeeklyRecord)]
    if not weeklies:
        return None
    last = weeklies[-1]
    if last.device != "phone" or last.week not in (iso_week(today), iso_week(today - timedelta(days=7))):
        return None
    for r in records_between(root, last.for_date, today):
        if isinstance(r, DailyRecord) and r.held_asked == last.week:
            return None
    return last.week


def prepare_weekly(root: Path, today: date, index: EchoIndex, advisor: Advisor, threshold: float) -> WeeklyPlan:
    week = iso_week(today)
    start = today - timedelta(days=today.weekday())
    shared = list(iter_thoughts(root))
    index.sync(shared)
    by_id = {t.id: t for t in shared}
    week_thoughts = [t for t in shared if start <= t.day <= today]

    referenced = Counter()
    echoers: dict[str, list[Thought]] = {}
    for t in week_thoughts:
        for i in _as_list(t.meta.get("echo_of")):
            referenced[i] += 1
            echoers.setdefault(i, []).append(t)
    circling = []
    for i, count in referenced.items():
        if count >= 2 and i in by_id:
            matches = [(t, 0.0) for t in echoers[i]]
            circling.append(EchoItem(by_id[i], matches, _let_go_dates([(by_id[i], 0.0)])))

    commitment = open_commitment(root, before=today)
    lines = last_direction_lines(root, 4, before=today)
    line_by_week = dict(lines)
    # Every conflict still deferred, from any week, while its new idea is still alive.
    deferred = [Conflict(d["new"], d["old"], _ref_text(d["old"], by_id, commitment, line_by_week), "",
                         by_id[d["new"]].text)
                for d in deferred_conflicts(root, date.min, today)
                if d.get("new") in by_id and by_id[d["new"]].status not in ("let_go", "done")]

    direction = None
    if week_thoughts:
        direction = advisor.direction_line(week_thoughts, records_between(root, start, today), lines)

    existing = load_weekly(root, week)
    if existing is not None and existing.for_date != today:
        existing = None
    personal = [t for t in iter_thoughts(root, private=True) if t.status == "open"]
    started = [t for t in shared if t.status == "started"]
    stalled = _stalled(root, shared, today)
    stalled_ids = {t.id for t in stalled}
    unshown = sorted((t for t in shared if t.status in OPEN and t.day < today and t.id not in stalled_ids
                      and _as_date(t.meta.get("last_shown"), date.min) < start), key=lambda t: t.created)
    return WeeklyPlan(week, today, commitment, direction, started, circling,
                      stalled, deferred, personal, existing, unshown=unshown)


def concrete_step(advisor: Advisor, root: Path, text: str, thought_id: str | None) -> str:
    linked = find_thought(root, thought_id) if thought_id else None
    echoes = []
    if linked is not None:
        echoes = [e for e in (find_thought(root, i) for i in _as_list(linked.meta.get("echo_of"))) if e]
    return advisor.concretize(text, linked, echoes) or text


# ---------------------------------------------------------------------------
# Applying
# ---------------------------------------------------------------------------

class _Shared:
    """Fresh view of shared thoughts, kept current as fields are updated."""

    def __init__(self, root: Path, today: date):
        self.today = today
        self.by_id = {t.id: t for t in iter_thoughts(root)}

    def set(self, thought_id: str | None, **fields) -> None:
        t = self.by_id.get(thought_id) if thought_id else None
        if t is not None:
            self.by_id[t.id] = update_thought(t, today=self.today, **fields)

    def append(self, thought_id: str, key: str, value: str) -> None:
        t = self.by_id.get(thought_id)
        if t is not None:
            current = _as_list(t.meta.get(key))
            if value not in current:
                self.set(thought_id, **{key: current + [value]})

    def status(self, thought_id: str | None) -> str | None:
        t = self.by_id.get(thought_id) if thought_id else None
        return t.status if t else None


ECHO_STATUS = {"start": "started", "let_go": "let_go"}
STALLED_STATUS = {"continue": "started", "done": "done", "let_go": "let_go"}


def _apply_yesterday(shared: _Shared, commitment: Commitment | None, answers: Answers) -> dict | None:
    if commitment is None or not answers.result:
        return None
    c = asdict(commitment)
    c["set_on"] = commitment.set_on.isoformat()
    if answers.result == "yes" and answers.idea_done and commitment.thought_id:
        shared.set(commitment.thought_id, status="done")
    return {"commitment": c, "result": answers.result, "note": answers.note, "idea_done": answers.idea_done}


def _apply_echoes(shared: _Shared, items: list[EchoItem], answers: Answers, record_echo_of: bool) -> list[dict]:
    decisions = []
    for item in items:
        tid = item.thought.id
        if record_echo_of:
            shared.set(tid, echo_of=[m.id for m, _ in item.matches])
        decision = answers.echo.get(tid)
        if decision:
            if decision in ECHO_STATUS:
                shared.set(tid, status=ECHO_STATUS[decision])
            decisions.append({"kind": "echo", "thought": tid, "decision": decision})
    return decisions


def _apply_conflicts(shared: _Shared, conflicts: list[Conflict], answers: Answers) -> list[dict]:
    decisions = []
    for c in conflicts:
        key = (c.new_id, c.other_ref)
        if key not in answers.conflict:
            continue
        decision, note = answers.conflict[key]
        kind, _, old_id = c.other_ref.partition(":")
        old_id = old_id if kind == "thought" else None
        if decision == "new":
            if old_id:
                shared.set(old_id, status="let_go")
                shared.append(c.new_id, "supersedes", old_id)
                shared.append(c.new_id, "conflicts_with", old_id)
        elif decision == "old":
            shared.set(c.new_id, status="let_go")
            if old_id:
                shared.append(c.new_id, "conflicts_with", old_id)
        elif decision == "both":
            if old_id:
                shared.append(c.new_id, "conflicts_with", old_id)
            shared.set(c.new_id, conflict_note=note)
        decisions.append({"kind": "conflict", "new": c.new_id, "old": c.other_ref,
                          "decision": decision, "note": note})
    return decisions


def _apply_personal(root: Path, personal: list[Thought], answers: Answers, today: date) -> None:
    for t in personal:
        decision = answers.personal.get(t.id)
        if decision in (None, "keep") or not t.path.exists():
            continue
        fresh = load_thought(t.path)
        if decision == "share":
            share_thought(root, fresh)
        elif decision == "let_go":
            update_thought(fresh, today=today, status="let_go")


def _apply_next(shared: _Shared, answers: Answers, today: date) -> Commitment | None:
    if not answers.next_text.strip():
        return None
    if answers.next_thought_id and shared.status(answers.next_thought_id) == "open":
        shared.set(answers.next_thought_id, status="started")
    return Commitment(answers.next_text.strip(), (answers.next_step or answers.next_text).strip(),
                      answers.next_thought_id, today)


CARD_STATUS = {"done": "done", "let_go": "let_go"}


def _apply_cards(shared: _Shared, cards: list[Card], answers: Answers, today: date) -> list[dict]:
    decisions = []
    for card in cards:
        tid = card.thought.id
        if tid not in shared.by_id:
            continue
        fields: dict = {"last_shown": today.isoformat()}
        decision = answers.cards.get(tid)
        if decision not in CARD_DECISIONS:
            decision = None
        if decision in CARD_STATUS:
            fields["status"] = CARD_STATUS[decision]
        if decision == "later":
            fields["later_until"] = (today + LATER).isoformat()
        elif decision and shared.by_id[tid].meta.get("later_until"):
            fields["later_until"] = None
        shared.set(tid, **fields)
        if decision:
            decisions.append({"kind": "card", "thought": tid, "decision": decision})
    return decisions


def apply_daily(root: Path, plan: DailyPlan, answers: Answers, now: datetime,
                device: str = "laptop") -> DailyRecord:
    today = plan.for_date
    shared = _Shared(root, today)
    yesterday = _apply_yesterday(shared, plan.commitment, answers)
    decisions = _apply_echoes(shared, plan.echoes, answers, record_echo_of=True)
    # A conflict not answered (its note didn't make the cards) waits for Sunday.
    pending = {(c.new_id, c.other_ref): ("defer", "") for c in plan.conflicts}
    decisions += _apply_conflicts(shared, plan.conflicts, replace(answers, conflict={**pending, **answers.conflict}))
    # Reopened today: keep earlier conflict decisions this read didn't report again.
    current = set(pending)
    if plan.existing is not None:
        decisions += [d for d in plan.existing.decisions
                      if d.get("kind") == "conflict" and (d.get("new"), d.get("old")) not in current]
    for t in plan.new:
        shared.set(t.id, checked_on=today.isoformat())
    for tid in plan.unchecked:
        shared.set(tid, echo_checked=False)
    for tid in plan.echo_rechecked:
        shared.set(tid, echo_checked=True)
    decisions += _apply_cards(shared, plan.cards, answers, today)
    _apply_personal(root, plan.personal, answers, today)
    rec = DailyRecord(today, now, yesterday, _apply_next(shared, answers, today), decisions, plan.brief,
                      device=device, held_asked=plan.held_week if plan.held_changes else None)
    write_daily(root, rec)
    return rec


def apply_weekly(root: Path, plan: WeeklyPlan, answers: Answers, now: datetime,
                 device: str = "laptop") -> WeeklyRecord:
    today = plan.for_date
    shared = _Shared(root, today)
    yesterday = _apply_yesterday(shared, plan.commitment, answers)
    decisions = _apply_echoes(shared, plan.circling, answers, record_echo_of=False)
    decisions += _apply_conflicts(shared, plan.deferred, answers)
    for t in plan.stalled:
        decision = answers.stalled.get(t.id)
        if decision in STALLED_STATUS:
            shared.set(t.id, status=STALLED_STATUS[decision])
            decisions.append({"kind": "stalled", "thought": t.id, "decision": decision})
    for t in plan.unshown:
        decision = answers.unshown.get(t.id)
        if decision in CARD_STATUS:
            shared.set(t.id, status=CARD_STATUS[decision])
            decisions.append({"kind": "unshown", "thought": t.id, "decision": decision})
    _apply_personal(root, plan.personal, answers, today)
    rec = WeeklyRecord(plan.week, today, now, yesterday, plan.direction,
                       _apply_next(shared, answers, today), decisions, device=device)
    write_weekly(root, rec)
    return rec
