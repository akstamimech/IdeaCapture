from datetime import date, datetime, timedelta

import pytest

from advisor import Conflict, NotesRead, Rating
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
    """read_notes returns `read` if given, else a read carrying `conflicts`; offline=True gives None."""

    def __init__(self, conflicts=None, read=None, offline=False):
        self.conflicts = conflicts or []
        self.read, self.offline = read, offline
        self.received = []
        self.read_calls = []

    def read_notes(self, open_thoughts, related, commitment, directions, today):
        self.received.extend(open_thoughts)
        for ns in related.values():
            self.received.extend(ns)
        self.directions, self.commitment_step = directions, commitment
        self.read_calls.append([t.id for t in open_thoughts])
        if self.offline:
            return None
        return self.read or NotesRead("", {}, [], self.conflicts)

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
    assert s.id in adv.read_calls[0]
    assert ("commitment", "Run spike") in adv.directions
    assert adv.commitment_step == "Run spike"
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


def test_prepare_daily_builds_cards_with_brief_and_ratings(vault):
    a = save(vault, "get a haircut", date(2026, 12, 1))
    b = save(vault, "learn dutch", date(2026, 12, 2))
    c = save(vault, "drone tag", date(2026, 12, 3))
    read = NotesRead("You have been circling errands.", {a.id: Rating("soon", "Interview Friday", "Book Thursday")},
                     [], [])
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(read=read), 0.75)
    assert plan.brief == "You have been circling errands."
    first = plan.cards[0]
    assert first.thought.id == a.id
    assert (first.urgency, first.reason, first.take) == ("soon", "Interview Friday", "Book Thursday")
    assert {card.thought.id for card in plan.cards} == {a.id, b.id, c.id}
    saved = load_thought(a.path).meta
    assert saved["urgency"] == "soon" and saved["urgency_reason"] == "Interview Friday"
    assert saved["urgency_rated"] == "2026-12-15"
    assert "urgency" not in load_thought(b.path).meta


def test_prepare_daily_offline_uses_saved_ratings(vault):
    save(vault, "learn dutch", date(2026, 12, 2))
    crit = update_thought(save(vault, "renew passport", date(2026, 12, 1)), today=date(2026, 12, 10),
                          urgency="critical", urgency_reason="Flight on the 20th")
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(offline=True), 0.75)
    assert plan.brief is None
    assert plan.cards[0].thought.id == crit.id
    assert (plan.cards[0].urgency, plan.cards[0].reason, plan.cards[0].take) == ("critical", "Flight on the 20th", "")
    assert len(plan.cards) == 2


def test_prepare_daily_never_sends_personal_to_read_notes(vault):
    save(vault, "shared idea", date(2026, 12, 10))
    save(vault, "shared today", TODAY)
    p = save(vault, "private today", TODAY, private=True)
    idx, adv = FakeIndex(nearest={}), FakeAdvisor()
    plan = prepare_daily(vault, TODAY, idx, adv, 0.75)
    assert adv.received and not any(t.private for t in adv.received + idx.received)
    assert p.id not in {i for call in adv.read_calls for i in call}
    assert [t.id for t in plan.personal] == [p.id]
    assert p.id not in {card.thought.id for card in plan.cards}
    assert "urgency" not in load_thought(p.path).meta


def test_cards_carry_related_conflicts_and_groups(vault):
    old = update_thought(save(vault, "quit drones", date(2026, 11, 20)), today=date(2026, 12, 1), status="let_go")
    new = save(vault, "drone startup", TODAY)
    other = save(vault, "call the notary", date(2026, 12, 5))
    errand = save(vault, "buy stamps", date(2026, 12, 6))
    conflict = Conflict(new.id, "thought:" + other.id, other.text, "Lean the startup", new.text)
    read = NotesRead("B", {}, [([other.id, errand.id], "both at the post office")], [conflict])
    idx = FakeIndex(echoes={new.id: [(old.id, 0.9)]}, nearest={new.id: [(old.id, 0.9)]})
    adv = FakeAdvisor(read=read)
    plan = prepare_daily(vault, TODAY, idx, adv, 0.75)
    cards = {card.thought.id: card for card in plan.cards}
    assert [(t.id, label) for t, label in cards[new.id].related] == [(old.id, "let go on 2026-12-01")]
    assert cards[new.id].conflicts == [conflict]
    assert [t.id for t in cards[other.id].together] == [errand.id]
    assert [t.id for t in cards[errand.id].together] == [other.id]
    assert cards[other.id].together_why == "both at the post office"
    assert plan.cards[0].thought.id == new.id  # a new thought that contradicts something counts as soon
    assert plan.conflicts == [conflict]


def test_done_and_let_go_are_not_read_or_shown(vault):
    update_thought(save(vault, "done one", date(2026, 12, 1)), today=TODAY, status="done")
    update_thought(save(vault, "dropped", date(2026, 12, 1)), today=TODAY, status="let_go")
    s = update_thought(save(vault, "started", date(2026, 12, 1)), today=TODAY, status="started")
    adv = FakeAdvisor()
    plan = prepare_daily(vault, TODAY, FakeIndex(), adv, 0.75)
    assert adv.read_calls == [[s.id]]
    assert [card.thought.id for card in plan.cards] == [s.id]


def test_commitment_thought_is_found(vault, now):
    t = update_thought(save(vault, "geometric control", date(2026, 12, 1)), today=TODAY, status="started")
    write_daily(vault, DailyRecord(date(2026, 12, 14), now, None, Commitment("spike", "Run spike", t.id, date(2026, 12, 14)), []))
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert plan.commitment_thought.id == t.id

    write_daily(vault, DailyRecord(date(2026, 12, 14), now, None, Commitment("x", "x", None, date(2026, 12, 14)), []))
    assert prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75).commitment_thought is None


def test_card_decisions_update_thoughts(vault, now):
    ts = {k: save(vault, k, date(2026, 12, 1)) for k in ("done", "let_go", "later", "next")}
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    rec = apply_daily(vault, plan, Answers(cards={t.id: k for k, t in ts.items()}), now)
    fresh = {k: load_thought(t.path) for k, t in ts.items()}
    assert fresh["done"].status == "done"
    assert fresh["let_go"].status == "let_go"
    assert fresh["later"].meta["later_until"] == "2026-12-22" and fresh["later"].status == "open"
    assert fresh["next"].status == "open"
    assert all(t.meta["last_shown"] == "2026-12-15" for t in fresh.values())
    assert sorted((d["thought"], d["decision"]) for d in rec.decisions if d["kind"] == "card") == \
        sorted((t.id, k) for k, t in ts.items())


def test_redo_daily_keeps_one_record_with_latest_card_decisions(vault, now):
    a = save(vault, "renew passport", date(2026, 12, 1))
    b = save(vault, "learn dutch", date(2026, 12, 2))
    others = [save(vault, f"old idea {i}", date(2026, 11, 1 + i)) for i in range(6)]
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    first = [c.thought.id for c in plan.cards]
    answers = {i: "later" for i in first}
    answers[first[0]] = "done"
    apply_daily(vault, plan, Answers(cards=answers), now)

    plan2 = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert [c.thought.id for c in plan2.cards][:4] == first[1:]  # still-open cards come back first
    assert {d["thought"]: d["decision"] for d in plan2.existing.decisions if d["kind"] == "card"} == answers
    apply_daily(vault, plan2, Answers(cards={first[1]: "next"}), now)
    assert len(list((vault / "checkins/daily").rglob("*.md"))) == 1
    rec = load_daily(vault, TODAY)
    assert [(d["thought"], d["decision"]) for d in rec.decisions if d["kind"] == "card"] == [(first[1], "next")]
    assert not load_thought(find_thought(vault, first[1]).path).meta.get("later_until")


def test_brief_is_saved_in_record(vault, now):
    save(vault, "learn dutch", date(2026, 12, 2))
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(read=NotesRead("Mostly Dutch.", {}, [], [])), 0.75)
    assert apply_daily(vault, plan, Answers(), now).brief == "Mostly Dutch."
    assert load_daily(vault, TODAY).brief == "Mostly Dutch."


def test_card_answer_for_unknown_id_is_ignored(vault, now):
    a = save(vault, "learn dutch", date(2026, 12, 2))
    other = save(vault, "not on a card", date(2026, 12, 2))
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    plan.cards = [c for c in plan.cards if c.thought.id == a.id]
    rec = apply_daily(vault, plan, Answers(cards={"ghost": "done", other.id: "done", a.id: "bogus"}), now)
    assert load_thought(other.path).status == "open" and "last_shown" not in load_thought(other.path).meta
    assert load_thought(a.path).status == "open" and load_thought(a.path).meta["last_shown"] == "2026-12-15"
    assert [d for d in rec.decisions if d["kind"] == "card"] == []


def test_ratings_rewritten_only_when_urgency_changes(vault):
    a = update_thought(save(vault, "renew passport", date(2026, 12, 1)), today=date(2026, 12, 10),
                       urgency="soon", urgency_reason="Old wording", urgency_rated="2026-12-10")
    before = a.path.read_text(encoding="utf-8")
    read = NotesRead("", {a.id: Rating("soon", "Same point, new words", "t")}, [], [])
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(read=read), 0.75)
    assert a.path.read_text(encoding="utf-8") == before
    assert plan.cards[0].reason == "Same point, new words"
    read = NotesRead("", {a.id: Rating("critical", "Flight moved up", "t")}, [], [])
    prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(read=read), 0.75)
    meta = load_thought(a.path).meta
    assert (meta["urgency"], meta["urgency_reason"], meta["urgency_rated"]) == ("critical", "Flight moved up", "2026-12-15")


def test_unanswered_conflict_off_the_cards_is_deferred_to_sunday(vault, now):
    old = save(vault, "stay at the job", date(2026, 11, 1))
    off = save(vault, "leave the job", date(2026, 11, 2))
    soon = [save(vault, f"urgent {i}", date(2026, 12, 1)) for i in range(5)]
    conflict = Conflict(off.id, "thought:" + old.id, old.text, "Lean", off.text)
    read = NotesRead("", {t.id: Rating("soon", "r", "t") for t in soon}, [], [conflict])
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(read=read), 0.75)
    assert off.id not in [c.thought.id for c in plan.cards]
    rec = apply_daily(vault, plan, Answers(), now)
    assert {"kind": "conflict", "new": off.id, "old": "thought:" + old.id, "decision": "defer", "note": ""} in rec.decisions
    weekly = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert [(c.new_id, c.other_ref) for c in weekly.deferred] == [(off.id, "thought:" + old.id)]


def test_reopen_keeps_earlier_conflict_decisions_claude_did_not_repeat(vault, now):
    old = save(vault, "stay at the job", date(2026, 11, 1))
    new = save(vault, "leave the job", TODAY)
    conflict = Conflict(new.id, "thought:" + old.id, old.text, "Lean", new.text)
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor([conflict]), 0.75)
    apply_daily(vault, plan, Answers(), now)
    plan2 = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)  # second read finds no conflict
    rec = apply_daily(vault, plan2, Answers(), now)
    assert [d["decision"] for d in rec.decisions if d["kind"] == "conflict"] == ["defer"]


def test_new_thought_that_echoes_gets_a_card_ahead_of_soon(vault):
    let_go = update_thought(save(vault, "learn dutch", date(2026, 11, 1)), today=date(2026, 11, 5), status="let_go")
    soon = [save(vault, f"urgent {i}", date(2026, 12, 1)) for i in range(5)]
    echo = save(vault, "dutch lessons", TODAY)
    read = NotesRead("", {t.id: Rating("soon", "r", "t") for t in soon}, [], [])
    plan = prepare_daily(vault, TODAY, FakeIndex(echoes={echo.id: [(let_go.id, 0.9)]}), FakeAdvisor(read=read), 0.75)
    assert plan.cards[0].thought.id == echo.id
    assert plan.cards[0].related[0][1] == "let go on 2026-11-05"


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
    n1 = save(vault, "leave the job", date(2026, 12, 15))
    write_daily(vault, DailyRecord(date(2026, 12, 15), now, None, None, [
        {"kind": "conflict", "new": n1.id, "old": "commitment", "decision": "defer", "note": ""}]))
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert [(c.new_id, c.other_ref, c.new_text) for c in plan.deferred] == [(n1.id, "commitment", "leave the job")]
    rec = apply_weekly(vault, plan, Answers(stalled={old.id: "let_go"}, conflict={(n1.id, "commitment"): ("old", "")},
                                            next_text="Plan the week"), now)
    assert load_thought(old.path).status == "let_go"
    assert {"kind": "stalled", "thought": old.id, "decision": "let_go"} in rec.decisions
    assert rec.direction == "Feeds the autonomy direction." and rec.next.text == "Plan the week"
    assert load_thought(n1.path).status == "let_go"


def test_weekly_lists_thoughts_not_shown_this_week(vault, now):
    shown_tue = update_thought(save(vault, "shown tuesday", date(2026, 12, 1)), today=TODAY, last_shown="2026-12-15")
    shown_last_week = update_thought(save(vault, "shown last week", date(2026, 11, 20)), today=TODAY,
                                     last_shown="2026-12-10")
    never = save(vault, "never shown", date(2026, 11, 1))
    update_thought(save(vault, "finished", date(2026, 11, 1)), today=TODAY, status="done")
    save(vault, "captured sunday", SUNDAY)
    save(vault, "private", date(2026, 11, 1), private=True)
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert [t.id for t in plan.unshown] == [never.id, shown_last_week.id]
    assert shown_tue.id not in [t.id for t in plan.unshown]


def test_apply_weekly_unshown_decisions(vault, now):
    a, b, c = (save(vault, x, date(2026, 11, 1)) for x in ("a", "b", "c"))
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    rec = apply_weekly(vault, plan, Answers(unshown={a.id: "done", b.id: "let_go", c.id: "keep", "ghost": "done"}), now)
    assert [load_thought(t.path).status for t in (a, b, c)] == ["done", "let_go", "open"]
    assert [d for d in rec.decisions if d["kind"] == "unshown"] == [
        {"kind": "unshown", "thought": a.id, "decision": "done"},
        {"kind": "unshown", "thought": b.id, "decision": "let_go"},
    ]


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


def test_prepare_daily_includes_unchecked_thoughts_from_recent_days(vault, now):
    sat = save(vault, "weekend idea", date(2026, 12, 12))
    old = save(vault, "ancient idea", date(2026, 12, 1))  # more than 7 days ago
    e1 = save(vault, "earlier idea", date(2026, 12, 5))
    idx = FakeIndex(echoes={sat.id: [(e1.id, 0.9)]})
    adv = FakeAdvisor()
    plan = prepare_daily(vault, TODAY, idx, adv, 0.75)
    assert [i.thought.id for i in plan.echoes] == [sat.id]
    sent = {t.id for t in adv.received}
    assert sat.id in sent and old.id not in {t.id for t in plan_new(plan)}


def plan_new(plan):
    return plan.new


def test_apply_marks_new_thoughts_checked_so_they_are_not_shown_again(vault, now):
    sat = save(vault, "weekend idea", date(2026, 12, 12))
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert [t.id for t in plan.new] == [sat.id]
    apply_daily(vault, plan, Answers(next_text="x"), now)
    assert load_thought(sat.path).meta["checked_on"] == "2026-12-15"
    assert prepare_daily(vault, date(2026, 12, 16), FakeIndex(), FakeAdvisor(), 0.75).new == []


def test_prepare_tolerates_bad_hand_edited_fields(vault, now):
    t = update_thought(save(vault, "started idea", date(2026, 11, 1)), today=date(2026, 11, 2), status="started")
    update_thought(t, today=date(2026, 11, 2), status_changed="last week", echo_of="not a list")
    x = save(vault, "this week", date(2026, 12, 15))
    update_thought(x, today=date(2026, 12, 15), echo_of=12)
    prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert [s.id for s in plan.stalled] == [t.id]  # bad date falls back to the capture day


def test_weekly_stalled_later_leaves_thought_alone(vault, now):
    old = update_thought(save(vault, "old start", date(2026, 11, 1)), today=date(2026, 11, 30), status="started")
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    rec = apply_weekly(vault, plan, Answers(stalled={old.id: "later"}, next_text="x"), now)
    assert load_thought(old.path).meta["status_changed"] == "2026-11-30"
    assert not [d for d in rec.decisions if d["kind"] == "stalled"]


def test_deferred_conflict_carries_to_next_week_until_decided(vault, now):
    new = save(vault, "leave the job", date(2026, 12, 15))
    write_daily(vault, DailyRecord(date(2026, 12, 15), now, None, None, [
        {"kind": "conflict", "new": new.id, "old": "commitment", "decision": "defer", "note": ""}]))
    plan = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    apply_weekly(vault, plan, Answers(conflict={(new.id, "commitment"): ("defer", "")}, next_text="x"), now)
    nxt = prepare_weekly(vault, date(2026, 12, 27), FakeIndex(), FakeAdvisor(), 0.75)
    assert [c.new_id for c in nxt.deferred] == [new.id]
    update_thought(load_thought(new.path), today=date(2026, 12, 26), status="let_go")
    assert prepare_weekly(vault, date(2027, 1, 3), FakeIndex(), FakeAdvisor(), 0.75).deferred == []


# -- echo catch-up for notes the phone couldn't check ------------------------------------------

class KnownIndex(FakeIndex):
    """A FakeIndex that, like the phone's published index, can't check some thoughts."""

    def __init__(self, unknown=(), **kw):
        super().__init__(**kw)
        self.unknown = set(unknown)

    def known(self, thought):
        return thought.id not in self.unknown


def test_unknown_new_notes_marked_echo_unchecked(vault, now):
    a = save(vault, "phone idea", TODAY)
    b = save(vault, "laptop idea", TODAY)
    plan = prepare_daily(vault, TODAY, KnownIndex(unknown={a.id}), FakeAdvisor(), 0.75)
    assert plan.unchecked == [a.id]
    apply_daily(vault, plan, Answers(next_text="x"), now)
    assert load_thought(a.path).meta.get("echo_checked") is False
    assert "echo_checked" not in load_thought(b.path).meta


def test_laptop_catches_up_echo_unchecked_note(vault, now):
    earlier = save(vault, "learn dutch", date(2026, 11, 20))
    phone = update_thought(save(vault, "dutch lessons", date(2026, 12, 5)), today=date(2026, 12, 5),
                           checked_on="2026-12-05", echo_checked=False)
    index = KnownIndex(echoes={phone.id: [(earlier.id, 0.9)]})
    plan = prepare_daily(vault, TODAY, index, FakeAdvisor(), 0.75)
    card = next(c for c in plan.cards if c.thought.id == phone.id)
    assert [m.id for m, _ in card.related] == [earlier.id]
    assert phone.id not in {t.id for t in plan.new}
    apply_daily(vault, plan, Answers(cards={phone.id: "later"}, next_text="x"), now)
    t = load_thought(phone.path)
    assert t.meta["echo_of"] == [earlier.id] and t.meta["echo_checked"] is True
    assert t.meta["checked_on"] == "2026-12-05"


def test_echo_unchecked_without_match_gets_no_card_and_is_cleared(vault, now):
    phone = update_thought(save(vault, "a lonely idea", date(2026, 12, 5)), today=date(2026, 12, 5),
                           checked_on="2026-12-05", echo_checked=False)
    plan = prepare_daily(vault, TODAY, KnownIndex(), FakeAdvisor(), 0.75)
    assert phone.id not in {item.thought.id for item in plan.echoes}
    apply_daily(vault, plan, Answers(next_text="x"), now)
    t = load_thought(phone.path)
    assert t.meta["echo_checked"] is True and "echo_of" not in t.meta


def test_echo_unchecked_stays_marked_while_still_unknown(vault, now):
    phone = update_thought(save(vault, "a phone idea", date(2026, 12, 5)), today=date(2026, 12, 5),
                           checked_on="2026-12-05", echo_checked=False)
    plan = prepare_daily(vault, TODAY, KnownIndex(unknown={phone.id}), FakeAdvisor(), 0.75)
    apply_daily(vault, plan, Answers(next_text="x"), now)
    assert load_thought(phone.path).meta["echo_checked"] is False


def test_weekly_circling_sees_caught_up_echo(vault, now):
    idea = save(vault, "learn dutch", date(2026, 11, 20))
    echoes = {}
    for n, d in enumerate((date(2026, 12, 15), date(2026, 12, 16))):
        t = update_thought(save(vault, f"dutch again {n}", d), today=d, checked_on=d.isoformat(), echo_checked=False)
        echoes[t.id] = [(idea.id, 0.9)]
    day = date(2026, 12, 18)
    plan = prepare_daily(vault, day, KnownIndex(echoes=echoes), FakeAdvisor(), 0.75)
    apply_daily(vault, plan, Answers(next_text="x"), at(day))
    weekly = prepare_weekly(vault, SUNDAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert idea.id in {item.thought.id for item in weekly.circling}


# -- held settings changes after a review done on the phone ------------------------------------

def _weekly(vault, now, d, device):
    from checkins import WeeklyRecord, iso_week, write_weekly
    write_weekly(vault, WeeklyRecord(iso_week(d), d, now, None, None, None, [], device=device))


def test_needs_held_changes_after_phone_review(vault, now):
    from checkin_flow import needs_held_changes
    _weekly(vault, now, SUNDAY, "phone")
    assert needs_held_changes(vault, date(2026, 12, 21)) == "2026-W51"


def test_no_held_changes_after_laptop_review(vault, now):
    from checkin_flow import needs_held_changes
    _weekly(vault, now, SUNDAY, "laptop")
    assert needs_held_changes(vault, date(2026, 12, 21)) is None


def test_held_changes_too_old_are_left_for_the_next_review(vault, now):
    from checkin_flow import needs_held_changes
    _weekly(vault, now, SUNDAY, "phone")
    assert needs_held_changes(vault, date(2027, 1, 5)) is None


def test_held_changes_asked_once(vault, now):
    from checkin_flow import needs_held_changes
    _weekly(vault, now, SUNDAY, "phone")
    monday = date(2026, 12, 21)
    plan = prepare_daily(vault, monday, FakeIndex(), FakeAdvisor(), 0.75)
    plan.held_changes = [("checkin_time", "Check-in at 21:00 instead of 18:00", "2026-12-14")]
    plan.held_week = needs_held_changes(vault, monday)
    rec = apply_daily(vault, plan, Answers(next_text="x", changes={"checkin_time": "later"}), at(monday, 18))
    assert rec.held_asked == "2026-W51" and load_daily(vault, monday).held_asked == "2026-W51"
    assert needs_held_changes(vault, date(2026, 12, 22)) is None


def test_daily_without_held_changes_records_none(vault, now):
    plan = prepare_daily(vault, TODAY, FakeIndex(), FakeAdvisor(), 0.75)
    assert plan.held_changes == [] and plan.held_week is None
    assert apply_daily(vault, plan, Answers(next_text="x"), now).held_asked is None
