from datetime import date, datetime, timedelta

import pytest

from advisor import Conflict
from checkin_flow import (
    Answers,
    apply_daily,
    apply_weekly,
    concrete_step,
    prepare_daily,
    prepare_weekly,
)
from checkins import Commitment, DailyRecord, daily_path, load_daily, write_daily
from conftest import TZ
from vault import find_thought, iter_thoughts, load_thought, save_thought, update_thought

TODAY = date(2026, 12, 15)
SUNDAY = date(2026, 12, 20)


def at(d, hh=12):
    return datetime(d.year, d.month, d.day, hh, 0, tzinfo=TZ)


def save(vault, text, d, **kw):
    return load_thought(save_thought(vault, text, now=at(d), **kw))


class FakeIndex:
    def __init__(self, echoes=None, nearest=None):
        self._echoes = echoes or {}
        self._nearest = nearest or {}
        self.received = []

    def sync(self, thoughts):
        self.received.extend(thoughts)

    def echoes(self, thought, threshold, before):
        self.received.append(thought)
        return self._echoes.get(thought.id, [])

    def nearest(self, thought, k, before):
        self.received.append(thought)
        return self._nearest.get(thought.id, [])[:k]


class FakeAdvisor:
    def __init__(self, conflicts=None):
        self.conflicts = conflicts or []
        self.received = []

    def find_conflicts(self, today, neighbours, directions):
        self.received.extend(today)
        for ns in neighbours.values():
            self.received.extend(ns)
        self.directions = directions
        return self.conflicts

    def direction_line(self, thoughts, records, lines):
        self.received.extend(thoughts)
        return "Feeds the autonomy direction."

    def concretize(self, step, linked, echoes):
        self.received.extend(([linked] if linked else []) + list(echoes))
        return f"CONCRETE: {step}"


def test_prepare_daily_on_empty_vault(vault):
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert plan.commitment is None and plan.existing is None
    assert plan.candidates == [] and plan.echoes == [] and plan.conflicts == [] and plan.personal == []


def test_prepare_daily_lists_only_echoing_today_thoughts(vault):
    e1 = save(vault, "learn dutch", date(2026, 12, 10))
    e1 = update_thought(e1, today=date(2026, 12, 11), status="let_go")
    t1 = save(vault, "dutch lessons", TODAY)
    save(vault, "battery mount", TODAY)
    plan = prepare_daily(vault, TODAY, FakeIndex(echoes={t1.id: [(e1.id, 0.9)]}), FakeAdvisor(), 0.75)
    assert [i.thought.id for i in plan.echoes] == [t1.id]
    assert [(m.id, s) for m, s in plan.echoes[0].matches] == [(e1.id, 0.9)]
    assert plan.echoes[0].let_go_dates == {e1.id: "2026-12-11"}


def test_prepare_daily_never_passes_personal_to_index_or_advisor(vault):
    save(vault, "shared today", TODAY)
    p = save(vault, "private today", TODAY, private=True)
    idx, adv = FakeIndex(), FakeAdvisor()
    plan = prepare_daily(vault, TODAY, idx, adv, 0.75)
    assert idx.received and adv.received
    assert not any(t.private for t in idx.received + adv.received)
    assert [t.id for t in plan.personal] == [p.id]


def test_prepare_daily_directions_include_started_commitment_and_weeks(vault, now):
    s = update_thought(save(vault, "geometric control", date(2026, 12, 1)), today=TODAY, status="started")
    write_daily(vault, DailyRecord(date(2026, 12, 14), now, None, Commitment("spike", "Run spike", None, date(2026, 12, 14)), []))
    save(vault, "new idea", TODAY)
    adv = FakeAdvisor()
    plan = prepare_daily(vault, TODAY, FakeIndex(), adv, 0.75)
    assert ("thought:" + s.id, "geometric control") in adv.directions
    assert ("commitment", "Run spike") in adv.directions
    assert plan.commitment.text == "spike"
    assert [t.id for t in plan.candidates] == [s.id]


def test_apply_conflict_new_supersedes_old(vault, now):
    old = save(vault, "stay at the job", date(2026, 12, 1))
    new = save(vault, "leave the job", TODAY)
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor([Conflict(new.id, "thought:" + old.id, old.text, "Lean new")]), 0.75)
    apply_daily(vault, plan, Answers(conflict={(new.id, "thought:" + old.id): ("new", "")}), now)
    assert load_thought(old.path).status == "let_go"
    n = load_thought(new.path)
    assert n.meta["supersedes"] == [old.id] and n.meta["conflicts_with"] == [old.id]


def test_apply_conflict_both_keeps_note_and_old_side(vault, now):
    old = save(vault, "stay", date(2026, 12, 1))
    new = save(vault, "leave", TODAY)
    ref = "thought:" + old.id
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor([Conflict(new.id, ref, old.text, "a")]), 0.75)
    apply_daily(vault, plan, Answers(conflict={(new.id, ref): ("both", "Part-time")}), now)
    n = load_thought(new.path)
    assert n.meta["conflict_note"] == "Part-time" and n.status == "open"
    apply_daily(vault, plan, Answers(conflict={(new.id, ref): ("old", "")}), now)
    assert load_thought(new.path).status == "let_go" and load_thought(old.path).status == "open"


def test_apply_personal_decisions_not_in_record(vault, now):
    a = save(vault, "share me", TODAY, private=True)
    b = save(vault, "drop me", TODAY, private=True)
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    apply_daily(vault, plan, Answers(personal={a.id: "share", b.id: "let_go"}), now)
    record_text = daily_path(vault, TODAY).read_text(encoding="utf-8")
    for t in (a, b):
        assert t.id not in record_text and t.text not in record_text
    assert find_thought(vault, a.id) is not None
    assert [t.status for t in iter_thoughts(vault, private=True)] == ["let_go"]


def test_apply_idea_done_marks_linked_thought(vault, now):
    t = update_thought(save(vault, "geometric control", date(2026, 12, 1)), today=TODAY, status="started")
    write_daily(vault, DailyRecord(date(2026, 12, 14), now, None, Commitment("spike", "Run spike", t.id, date(2026, 12, 14)), []))
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    rec = apply_daily(vault, plan, Answers(result="yes", idea_done=True, note="worked"), now)
    assert load_thought(t.path).status == "done"
    assert rec.yesterday["result"] == "yes" and rec.yesterday["commitment"]["text"] == "spike"


def test_apply_echo_decisions_and_next_thing(vault, now):
    e1 = save(vault, "learn dutch", date(2026, 12, 10))
    t1 = save(vault, "dutch lessons", TODAY)
    plan = prepare_daily(vault, TODAY, FakeIndex(echoes={t1.id: [(e1.id, 0.9)]}), FakeAdvisor(), 0.75)
    rec = apply_daily(vault, plan, Answers(echo={t1.id: "start"}, next_text="Book a lesson",
                                           next_step="Open the app, book Thursday 19:00", next_thought_id=e1.id), now)
    t = load_thought(t1.path)
    assert t.status == "started" and t.meta["echo_of"] == [e1.id]
    assert load_thought(e1.path).status == "started"
    assert rec.next == Commitment("Book a lesson", "Open the app, book Thursday 19:00", e1.id, TODAY)
    assert rec.decisions == [{"kind": "echo", "thought": t1.id, "decision": "start"}]


def test_redo_same_day_overwrites_record(vault, now):
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    apply_daily(vault, plan, Answers(next_text="first"), now)
    plan2 = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert plan2.existing.next.text == "first"
    apply_daily(vault, plan2, Answers(next_text="second"), now)
    assert len(list((vault / "checkins/daily").rglob("*.md"))) == 1
    assert load_daily(vault, TODAY).next.text == "second"


def test_prepare_weekly_finds_stalled_and_circling(vault, now):
    old = update_thought(save(vault, "old start", date(2026, 11, 1)), today=date(2026, 11, 30), status="started")
    fresh = update_thought(save(vault, "fresh start", date(2026, 11, 1)), today=date(2026, 12, 10), status="started")
    x = save(vault, "learn dutch", date(2026, 12, 1))
    for d in (date(2026, 12, 15), date(2026, 12, 17)):
        t = save(vault, "dutch again", d)
        update_thought(t, today=d, echo_of=[x.id])
    p = save(vault, "private", date(2026, 12, 2), private=True)
    adv = FakeAdvisor()
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), adv, 0.75)
    assert plan.week == "2026-W51"
    assert [t.id for t in plan.stalled] == [old.id]
    assert [i.thought.id for i in plan.circling] == [x.id] and len(plan.circling[0].matches) == 2
    assert [t.id for t in plan.personal] == [p.id]
    assert plan.direction == "Feeds the autonomy direction."
    assert not any(t.private for t in adv.received)
    assert fresh.id not in [t.id for t in plan.stalled]


def test_stalled_excluded_when_recently_the_next_thing(vault, now):
    old = update_thought(save(vault, "old start", date(2026, 11, 1)), today=date(2026, 11, 30), status="started")
    write_daily(vault, DailyRecord(date(2026, 12, 14), now, None, Commitment("x", "x", old.id, date(2026, 12, 14)), []))
    assert prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75).stalled == []


def test_apply_weekly_stalled_and_deferred(vault, now):
    old = update_thought(save(vault, "old start", date(2026, 11, 1)), today=date(2026, 11, 30), status="started")
    write_daily(vault, DailyRecord(date(2026, 12, 15), now, None, None, [
        {"kind": "conflict", "new": "n1", "old": "commitment", "decision": "defer", "note": ""}]))
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert [(c.new_id, c.other_ref, c.new_text) for c in plan.deferred] == [("n1", "commitment", "")]
    rec = apply_weekly(vault, plan, Answers(stalled={old.id: "let_go"}, conflict={("n1", "commitment"): ("old", "")},
                                            next_text="Plan the week"), now)
    assert load_thought(old.path).status == "let_go"
    assert {"kind": "stalled", "thought": old.id, "decision": "let_go"} in rec.decisions
    # No ideas this week, so no direction line is asked for.
    assert rec.direction is None and rec.next.text == "Plan the week"


def test_deferred_conflict_carries_new_thought_text(vault, now):
    new = save(vault, "leave the job", date(2026, 12, 15))
    write_daily(vault, DailyRecord(date(2026, 12, 15), now, None, None, [
        {"kind": "conflict", "new": new.id, "old": "commitment", "decision": "defer", "note": ""}]))
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert plan.deferred[0].new_text == "leave the job"


def test_concrete_step_falls_back_to_text(vault):
    assert concrete_step(FakeAdvisor(), vault, "Book a lesson", None) == "CONCRETE: Book a lesson"

    class Down(FakeAdvisor):
        def concretize(self, step, linked, echoes):
            return None

    assert concrete_step(Down(), vault, "Book a lesson", None) == "Book a lesson"
