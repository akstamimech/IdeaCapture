from datetime import datetime, time, timedelta

from conftest import TZ
from scheduler import Schedule, Snooze, due_kind, schedule_from_config

SCHED = Schedule()
NOT_DONE = lambda kind, d: False  # noqa: E731
DONE = lambda kind, d: True  # noqa: E731


def at(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=TZ)


def test_daily_due_after_1800_on_weekday():
    assert due_kind(at(2026, 12, 15, 18, 0), SCHED, NOT_DONE) == "daily"  # Tuesday
    assert due_kind(at(2026, 12, 15, 17, 59), SCHED, NOT_DONE) is None


def test_not_due_when_done():
    assert due_kind(at(2026, 12, 15, 18, 30), SCHED, DONE) is None


def test_done_checks_the_right_kind_and_date():
    seen = []
    due_kind(at(2026, 12, 20, 18, 30), SCHED, lambda kind, d: seen.append((kind, d)) or False)
    assert seen == [("weekly", at(2026, 12, 20, 0, 0).date())]


def test_sunday_is_weekly_saturday_nothing():
    assert due_kind(at(2026, 12, 20, 18, 30), SCHED, NOT_DONE) == "weekly"
    assert due_kind(at(2026, 12, 19, 18, 30), SCHED, NOT_DONE) is None


def test_missed_checkin_still_due_later_same_day():
    assert due_kind(at(2026, 12, 15, 23, 30), SCHED, NOT_DONE) == "daily"


def test_not_due_next_morning():
    assert due_kind(at(2026, 12, 16, 9, 0), SCHED, NOT_DONE) is None


def test_snooze_once_per_day():
    s = Snooze()
    t0 = at(2026, 12, 15, 18, 0)
    assert s.can_snooze("daily", t0.date())
    assert s.snooze("daily", t0) is True
    assert s.is_snoozed(t0 + timedelta(minutes=59))
    assert not s.is_snoozed(t0 + timedelta(minutes=61))
    assert s.snooze("daily", t0 + timedelta(minutes=61)) is False
    assert not s.can_snooze("daily", t0.date())
    assert s.can_snooze("daily", t0.date() + timedelta(days=1))


def test_schedule_from_config():
    s = schedule_from_config({"checkin_time": "07:30", "checkin_days": ["mon", "wed"], "weekly_day": "sat"})
    assert s == Schedule(time(7, 30), frozenset({0, 2}), 5)


def test_bad_config_falls_back():
    s = schedule_from_config({"checkin_time": "25:99", "checkin_days": ["funday"], "weekly_day": "never"})
    assert s == Schedule()


def test_retry_gate_blocks_for_an_hour_after_failure():
    from scheduler import RetryGate
    g = RetryGate()
    t0 = at(2026, 12, 15, 18, 0)
    assert not g.blocked("daily", t0)
    g.fail("daily", t0)
    assert g.blocked("daily", t0 + timedelta(minutes=59))
    assert not g.blocked("weekly", t0 + timedelta(minutes=1))
    assert not g.blocked("daily", t0 + timedelta(minutes=61))
