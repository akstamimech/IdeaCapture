from datetime import date, timedelta

import pytest

from guard import Guard, describe, is_weakening

D0 = date(2026, 12, 16)
BASE = {"checkin_time": "18:00", "checkin_days": ["mon", "tue", "wed", "thu", "fri"], "echo_threshold": 0.75,
        "hotkey": "ctrl+alt+i"}


def cfg(**kw):
    c = dict(BASE)
    c.update(kw)
    return c


# -- what counts as weakening -------------------------------------------------

@pytest.mark.parametrize("key,old,new,weak", [
    ("checkin_time", "18:00", "21:00", True),     # later
    ("checkin_time", "18:00", "17:00", False),    # earlier
    ("checkin_time", "18:00", "25:99", False),    # invalid falls back to 18:00: no change
    ("checkin_time", "07:30", "nonsense", True),  # invalid falls back to 18:00: later
    ("checkin_days", ["mon", "tue"], ["mon"], True),               # a day removed
    ("checkin_days", ["mon"], ["mon", "sat"], False),               # a day added
    ("checkin_days", ["mon", "tue"], ["mon", "sat"], True),         # swapped: one removed
    ("checkin_days", ["mon", "tue"], [], False),                    # empty falls back to weekdays: more days
    ("echo_threshold", 0.75, 0.80, False),
    ("echo_threshold", 0.75, 0.90, True),         # above 0.85 hides most echoes
    ("echo_threshold", 0.90, 0.80, False),        # lowering is always fine
    ("echo_threshold", 0.75, "high", False),      # invalid falls back to 0.75
    ("hotkey", "ctrl+alt+i", "win+alt+i", False),  # not guarded
])
def test_is_weakening(key, old, new, weak):
    assert is_weakening(key, old, new) is weak


def test_describe_is_readable():
    assert describe("checkin_time", "18:00", "21:00") == "Check-in time from 18:00 to 21:00"
    assert describe("checkin_days", ["mon", "tue"], ["mon"]) == "Check-in days from Mon, Tue to Mon"


# -- holding and applying -------------------------------------------------------

def test_first_run_accepts_current_settings(tmp_path):
    g = Guard(tmp_path / "guard.json")
    eff, notices = g.check(cfg(checkin_time="19:00"), D0)
    assert eff["checkin_time"] == "19:00" and notices == [] and g.pending() == []


def test_strengthening_change_applies_immediately(tmp_path):
    g = Guard(tmp_path / "guard.json")
    g.check(cfg(), D0)
    eff, notices = g.check(cfg(checkin_time="17:00", checkin_days=["mon", "tue", "wed", "thu", "fri", "sat"]), D0)
    assert eff["checkin_time"] == "17:00" and "sat" in eff["checkin_days"] and notices == []


def test_weakening_change_is_held_and_survives_restart(tmp_path):
    g = Guard(tmp_path / "guard.json")
    g.check(cfg(), D0)
    eff, notices = g.check(cfg(checkin_time="21:00", hotkey="win+alt+i"), D0)
    assert eff["checkin_time"] == "18:00"           # held
    assert eff["hotkey"] == "win+alt+i"             # unguarded settings pass through
    assert len(notices) == 1 and "21:00" in notices[0] and "14 days" in notices[0]
    g2 = Guard(tmp_path / "guard.json")
    eff2, notices2 = g2.check(cfg(checkin_time="21:00"), D0 + timedelta(days=1))
    assert eff2["checkin_time"] == "18:00" and notices2 == []  # still held, not re-announced
    [p] = g2.pending()
    assert (p.key, p.requested, p.requested_on) == ("checkin_time", "21:00", D0)


def test_needs_two_confirmations_and_fourteen_days(tmp_path):
    g = Guard(tmp_path / "guard.json")
    g.check(cfg(), D0)
    g.check(cfg(checkin_time="21:00"), D0)
    assert g.decide("checkin_time", "confirm", D0 + timedelta(days=4)) == "held"
    assert g.decide("checkin_time", "confirm", D0 + timedelta(days=4)) == "held"   # same review twice counts once
    assert g.decide("checkin_time", "confirm", D0 + timedelta(days=11)) == "held"  # 2 reviews, but only 11 days
    assert g.decide("checkin_time", "confirm", D0 + timedelta(days=18)) == "applied"
    eff, _ = g.check(cfg(checkin_time="21:00"), D0 + timedelta(days=18))
    assert eff["checkin_time"] == "21:00" and g.pending() == []


def test_drop_keeps_accepted_value(tmp_path):
    g = Guard(tmp_path / "guard.json")
    g.check(cfg(), D0)
    g.check(cfg(checkin_time="21:00"), D0)
    assert g.decide("checkin_time", "drop", D0 + timedelta(days=4)) == "dropped"
    assert g.pending() == [] and g.accepted("checkin_time") == "18:00"


def test_reverting_config_cancels_the_request(tmp_path):
    g = Guard(tmp_path / "guard.json")
    g.check(cfg(), D0)
    g.check(cfg(checkin_time="21:00"), D0)
    g.check(cfg(), D0 + timedelta(days=2))
    assert g.pending() == []


def test_new_weaker_request_restarts_the_clock(tmp_path):
    g = Guard(tmp_path / "guard.json")
    g.check(cfg(), D0)
    g.check(cfg(checkin_time="21:00"), D0)
    g.decide("checkin_time", "confirm", D0 + timedelta(days=4))
    _, notices = g.check(cfg(checkin_time="22:00"), D0 + timedelta(days=5))
    [p] = g.pending()
    assert p.requested == "22:00" and p.requested_on == D0 + timedelta(days=5) and p.confirmations == []
    assert len(notices) == 1


def test_unreadable_guard_file_re_baselines(tmp_path):
    path = tmp_path / "guard.json"
    path.write_text("{not json", encoding="utf-8")
    eff, notices = Guard(path).check(cfg(), D0)
    assert eff["checkin_time"] == "18:00" and notices == []
