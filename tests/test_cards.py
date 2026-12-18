from datetime import date, datetime, timedelta
from pathlib import Path

from cards import select_cards
from conftest import TZ
from vault import Thought

TODAY = date(2026, 12, 15)


def t(tid, days_ago=30, **meta):
    created = datetime(2026, 12, 15, 9, tzinfo=TZ) - timedelta(days=days_ago)
    return Thought(tid, Path(f"/x/{tid}.md"), created, f"text {tid}", {"id": tid, "status": "open", **meta})


def ids(cards):
    return [c.id for c in cards]


def test_critical_always_shown_up_to_three_extra():
    crit = [t(f"c{i}", days_ago=50 - i) for i in range(5)]
    soon = [t(f"s{i}", days_ago=20 - i) for i in range(6)]
    urgency = {**{c.id: "critical" for c in crit}, **{s.id: "soon" for s in soon}}
    out = ids(select_cards(crit + soon, urgency, set(), set(), TODAY))
    assert out == ["c0", "c1", "c2", "s0", "s1", "s2", "s3", "s4"]


def test_slot_order_soon_then_new_then_longest_ignored():
    soon = [t("s1", 10), t("s2", 12)]
    new = [t("n1", 1), t("n2", 0)]
    old = [t("o1", 40), t("o2", 60), t("o3", 50)]
    urgency = {"s1": "soon", "s2": "soon"}
    out = ids(select_cards(old + new + soon, urgency, {"n1", "n2"}, set(), TODAY))
    assert out[:2] == ["s2", "s1"]
    assert set(out[2:4]) == {"n1", "n2"}
    assert out[4] == "o2"
    assert len(out) == 5


def test_conflicting_new_thought_counts_as_soon():
    soon = [t("s1", 10)]
    new = [t("n1", 1), t("n2", 1), t("n3", 0)]
    out = ids(select_cards(soon + new, {"s1": "soon"}, {"n1", "n2", "n3"}, {"n3"}, TODAY))
    assert out.index("n3") < out.index("n1") and out.index("n3") < out.index("n2")
    assert set(out[:2]) == {"s1", "n3"}


def test_later_holds_someday_but_not_soon():
    some = t("x", 90, later_until="2026-12-20")
    soon = t("y", 90, later_until="2026-12-20")
    urgency = {"x": "someday", "y": "soon"}
    assert ids(select_cards([some, soon], urgency, set(), set(), TODAY)) == ["y"]
    assert set(ids(select_cards([some, soon], urgency, set(), set(), date(2026, 12, 20)))) == {"x", "y"}


def test_longest_ignored_uses_last_shown_then_created():
    a = t("a", 100, last_shown="2026-12-05")
    b = t("b", 100, last_shown="2026-12-13")
    c = t("c", 8)  # never shown, created 2026-12-07
    out = ids(select_cards([b, c, a], {}, set(), set(), TODAY, max_cards=2))
    assert out == ["a", "c"]


def test_bad_dates_are_ignored():
    a = t("a", 5, last_shown="garbage", later_until="not a date")
    assert ids(select_cards([a], {}, set(), set(), TODAY)) == ["a"]


def test_no_duplicates_and_empty_input():
    a = t("a", 0)
    assert ids(select_cards([a], {"a": "soon"}, {"a"}, {"a"}, TODAY)) == ["a"]
    assert select_cards([], {}, set(), set(), TODAY) == []


def test_again_cards_come_first_and_ignore_later():
    a = t("a", 1, later_until="2026-12-22", last_shown="2026-12-15")
    old = [t(f"o{i}", 60 + i) for i in range(5)]
    out = ids(select_cards(old + [a], {}, set(), set(), TODAY, again={"a"}))
    assert out[0] == "a" and len(out) == 5
