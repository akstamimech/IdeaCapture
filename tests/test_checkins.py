from datetime import date, timedelta

from checkins import (
    Commitment,
    DailyRecord,
    WeeklyRecord,
    deferred_conflicts,
    is_done,
    iso_week,
    last_direction_lines,
    load_daily,
    load_weekly,
    open_commitment,
    records_between,
    write_daily,
    write_weekly,
)


def daily(d, now, nxt=None, decisions=None, yesterday=None):
    return DailyRecord(d, now, yesterday, nxt, decisions or [])


def test_daily_record_round_trip(vault, now):
    rec = DailyRecord(
        date(2026, 12, 15), now,
        {"commitment": {"text": "old", "step": "old", "thought_id": None, "set_on": "2026-12-14"},
         "result": "partly", "note": "half", "idea_done": False},
        Commitment("spike", "Run prompt X", "abc", date(2026, 12, 15)),
        [{"kind": "echo", "thought": "t1", "decision": "start"}],
    )
    write_daily(vault, rec)
    assert load_daily(vault, date(2026, 12, 15)) == rec
    assert (vault / "checkins/daily/2026/12/2026-12-15.md").exists()
    assert is_done(vault, "daily", date(2026, 12, 15))
    assert not is_done(vault, "daily", date(2026, 12, 16))


def test_daily_record_keeps_brief(vault, now):
    rec = DailyRecord(date(2026, 12, 15), now, None, None, [], brief="You keep coming back to drones.")
    write_daily(vault, rec)
    assert load_daily(vault, date(2026, 12, 15)) == rec


def test_old_daily_record_without_brief_loads(vault, now):
    write_daily(vault, daily(date(2026, 12, 15), now))
    path = vault / "checkins/daily/2026/12/2026-12-15.md"
    path.write_text(path.read_text(encoding="utf-8").replace("brief: null\n", ""), encoding="utf-8")
    assert "brief" not in path.read_text(encoding="utf-8")
    assert load_daily(vault, date(2026, 12, 15)).brief is None


def test_load_daily_missing_is_none(vault):
    assert load_daily(vault, date(2026, 1, 1)) is None


def test_open_commitment_uses_newest_earlier_record(vault, now):
    write_daily(vault, daily(date(2026, 12, 14), now, Commitment("a", "a", None, date(2026, 12, 14))))
    write_daily(vault, daily(date(2026, 12, 15), now, Commitment("b", "b", None, date(2026, 12, 15))))
    assert open_commitment(vault, before=date(2026, 12, 15)).text == "a"
    assert open_commitment(vault, before=date(2026, 12, 16)).text == "b"


def test_open_commitment_across_gap(vault, now):
    write_daily(vault, daily(date(2026, 12, 11), now, Commitment("friday", "f", None, date(2026, 12, 11))))
    assert open_commitment(vault, before=date(2026, 12, 22)).text == "friday"


def test_open_commitment_none_when_no_records(vault):
    assert open_commitment(vault, before=date(2026, 12, 22)) is None


def test_newest_record_without_next_means_no_commitment(vault, now):
    write_daily(vault, daily(date(2026, 12, 14), now, Commitment("kept", "k", None, date(2026, 12, 14))))
    write_daily(vault, daily(date(2026, 12, 15), now, None))
    assert open_commitment(vault, before=date(2026, 12, 16)) is None


def test_weekly_next_counts_as_commitment(vault, now):
    write_weekly(vault, WeeklyRecord("2026-W51", date(2026, 12, 20), now, None, "Focus on autonomy",
                                     Commitment("w", "w", None, date(2026, 12, 20)), []))
    assert open_commitment(vault, before=date(2026, 12, 21)).text == "w"
    assert load_weekly(vault, "2026-W51").direction == "Focus on autonomy"
    assert is_done(vault, "weekly", date(2026, 12, 20))


def test_iso_week():
    assert iso_week(date(2026, 12, 20)) == "2026-W51"
    assert iso_week(date(2027, 1, 3)) == "2026-W53"


def test_last_direction_lines_keeps_last_four_oldest_first(vault, now):
    sunday = date(2026, 11, 8)  # 2026-W45
    for i in range(7):
        d = sunday + timedelta(weeks=i)
        write_weekly(vault, WeeklyRecord(iso_week(d), d, now, None, f"L{45 + i}", None, []))
    result = last_direction_lines(vault, 4)
    assert [w for w, _ in result] == ["2026-W48", "2026-W49", "2026-W50", "2026-W51"]
    assert result[-1][1] == "L51"
    before = last_direction_lines(vault, 4, before=date(2026, 12, 20))
    assert [w for w, _ in before] == ["2026-W47", "2026-W48", "2026-W49", "2026-W50"]


def test_last_direction_lines_skips_empty(vault, now):
    write_weekly(vault, WeeklyRecord("2026-W50", date(2026, 12, 13), now, None, None, None, []))
    assert last_direction_lines(vault, 4) == []


def test_deferred_conflict_resolved_later_is_not_returned(vault, now):
    write_daily(vault, daily(date(2026, 12, 14), now, decisions=[
        {"kind": "conflict", "new": "n1", "old": "thought:o1", "decision": "defer", "note": ""}]))
    write_daily(vault, daily(date(2026, 12, 15), now, decisions=[
        {"kind": "conflict", "new": "n1", "old": "thought:o1", "decision": "new", "note": ""}]))
    assert deferred_conflicts(vault, date(2026, 12, 14), date(2026, 12, 20)) == []


def test_deferred_conflict_still_open_is_returned(vault, now):
    write_daily(vault, daily(date(2026, 12, 14), now, decisions=[
        {"kind": "conflict", "new": "n1", "old": "week:2026-W50", "decision": "defer", "note": ""}]))
    out = deferred_conflicts(vault, date(2026, 12, 14), date(2026, 12, 20))
    assert [(c["new"], c["old"]) for c in out] == [("n1", "week:2026-W50")]


def test_records_between_mixes_daily_and_weekly_in_order(vault, now):
    write_daily(vault, daily(date(2026, 12, 18), now))
    write_weekly(vault, WeeklyRecord("2026-W51", date(2026, 12, 20), now, None, None, None, []))
    write_daily(vault, daily(date(2026, 12, 14), now))
    out = records_between(vault, date(2026, 12, 14), date(2026, 12, 20))
    assert [r.for_date for r in out] == [date(2026, 12, 14), date(2026, 12, 18), date(2026, 12, 20)]


def test_malformed_records_are_ignored(vault, now):
    write_daily(vault, daily(date(2026, 12, 14), now, Commitment("kept", "k", None, date(2026, 12, 14))))
    bad = vault / "checkins/daily/2026/12/2026-12-15.md"
    bad.write_text("---\nkind: daily\nanswered_at: soon\n---\n\nx\n", encoding="utf-8")
    (vault / "checkins/weekly/2026-W50.md").write_text(
        "---\nkind: weekly\nweek: 2026-W50\nfor_date: someday\ndirection: Good line\n---\n\nx\n", encoding="utf-8")
    assert load_daily(vault, date(2026, 12, 15)) is None
    assert is_done(vault, "daily", date(2026, 12, 15)) is False
    assert open_commitment(vault, before=date(2026, 12, 16)).text == "kept"
    assert last_direction_lines(vault, 4) == []
    assert load_weekly(vault, "2026-W50") is None


# -- records from two devices -------------------------------------------------------------------

def test_record_device_and_held_asked_round_trip(vault, now):
    from checkins import daily_path
    d = date(2026, 12, 15)
    write_daily(vault, DailyRecord(d, now, None, None, [], device="phone", held_asked="2026-W51"))
    rec = load_daily(vault, d)
    assert rec.device == "phone" and rec.held_asked == "2026-W51"
    week = iso_week(date(2026, 12, 20))
    write_weekly(vault, WeeklyRecord(week, date(2026, 12, 20), now, None, None, None, [], device="phone"))
    assert load_weekly(vault, week).device == "phone"


def test_old_record_without_device_reads_as_laptop(vault, now):
    from checkins import daily_path
    d = date(2026, 12, 15)
    path = daily_path(vault, d)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\nkind: daily\nfor_date: '2026-12-15'\nanswered_at: '2026-12-15T18:05:00+01:00'\n"
                    "yesterday: null\nnext: null\ndecisions: []\n---\n\nold\n", encoding="utf-8")
    rec = load_daily(vault, d)
    assert rec.device == "laptop" and rec.held_asked is None


def test_conflict_copy_of_record_is_ignored(vault, now):
    from checkins import conflict_copies, daily_path
    d = date(2026, 12, 22)
    write_daily(vault, DailyRecord(d, now, None, Commitment("real", "real", None, d), [], device="phone"))
    copy = daily_path(vault, d).with_name("2026-12-22-DESKTOP-ABC.md")
    write_daily(vault, DailyRecord(d, now, None, Commitment("copy", "copy", None, d), []))
    daily_path(vault, d).replace(copy)
    write_daily(vault, DailyRecord(d, now, None, Commitment("real", "real", None, d), [], device="phone"))
    assert load_daily(vault, d).next.text == "real"
    assert conflict_copies(vault, d) == [copy]
    assert [r.next.text for r in records_between(vault, d, d)] == ["real"]
    assert open_commitment(vault, d + timedelta(days=1)).text == "real"
