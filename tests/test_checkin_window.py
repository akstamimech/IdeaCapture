"""Check-in window tests on real Tk. Need a display: run with `xvfb-run python -m pytest` on Linux."""
import os
import time
from datetime import date, datetime
from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")
if os.name != "nt" and not os.environ.get("DISPLAY"):
    pytest.skip("no display", allow_module_level=True)

from advisor import Conflict  # noqa: E402
from checkin_flow import Card, DailyPlan, EchoItem, WeeklyPlan  # noqa: E402
from checkin_window import CheckinWindow  # noqa: E402
from checkins import Commitment, DailyRecord  # noqa: E402
from conftest import TZ  # noqa: E402
from vault import Thought  # noqa: E402

TODAY = date(2026, 12, 15)


def thought(tid, text, status="open", day=15):
    return Thought(tid, Path(f"/x/{tid}.md"), datetime(2026, 12, day, 12, tzinfo=TZ), text,
                   {"id": tid, "status": status})


def card(t, urgency="none", reason="", take="", related=(), conflicts=(), together=(), why=""):
    return Card(t, urgency, reason, take, list(related), list(conflicts), list(together), why)


def empty_daily(**kw):
    base = dict(for_date=TODAY, commitment=None, candidates=[], echoes=[], conflicts=[], personal=[], existing=None)
    base.update(kw)
    return DailyPlan(**base)


def full_daily():
    e = thought("e1", "learn dutch", status="let_go")
    e.meta["status_changed"] = "2026-12-01"
    t1, t2 = thought("t1", "dutch lessons"), thought("t2", "leave the job")
    conflict = Conflict("t2", "thought:o1", "stay at the job", "Lean towards the new one.", "leave the job")
    g1 = thought("g1", "geometric control", "started", day=8)
    return empty_daily(
        commitment=Commitment("spike", "Run the spike prompt", "g1", date(2026, 12, 14)),
        candidates=[g1],
        echoes=[EchoItem(t1, [(e, 0.9)], {"e1": "2026-12-01"})],
        conflicts=[conflict],
        personal=[thought("p1", "private note")],
        brief="You keep returning to Dutch and to your job.",
        cards=[card(t1, "soon", "Course starts in January", "Book a trial lesson first",
                    related=[(e, "let go on 2026-12-01")], together=[t2], why="both change your evenings"),
               card(t2, conflicts=[conflict])],
        commitment_thought=g1,
    )


@pytest.fixture
def root():
    from conftest import new_tk
    r = new_tk()
    r.withdraw()
    yield r
    r.destroy()


def make(root, plan, forced=True, can_snooze=True, make_step=lambda text, tid: f"CONCRETE: {text}"):
    got = {"done": [], "snoozed": 0}
    w = CheckinWindow(root, plan, forced=forced, can_snooze=can_snooze,
                      on_done=got["done"].append, on_snooze=lambda: got.__setitem__("snoozed", got["snoozed"] + 1),
                      make_step=make_step)
    root.update()
    return w, got


def test_screens_for_empty_daily_plan(root):
    w, _ = make(root, empty_daily())
    assert w.screens == ["next"]


def test_screens_for_full_daily_plan(root):
    w, _ = make(root, full_daily())
    assert w.screens == ["brief", "yesterday", "cards", "next", "personal"]


def test_weekly_screens_include_direction_and_stalled(root):
    plan = WeeklyPlan("2026-W51", date(2026, 12, 20), None, "Feeds autonomy.", [], [],
                      [thought("s1", "old start", "started")], [], [], None)
    w, _ = make(root, plan)
    assert w.screens == ["direction", "stalled", "next"]


def test_finish_requires_result_and_next(root):
    w, got = make(root, full_daily())
    assert w.finish() is False and got["done"] == []
    assert "Did you" in w.message.cget("text")
    w.result_var.set("partly")
    assert w.finish() is False and "next one thing" in w.message.cget("text")
    w.next_var.set("Book a Dutch lesson")
    assert w.finish() is True
    a = got["done"][0]
    assert a.result == "partly" and a.next_text == "Book a Dutch lesson" and a.next_step == "Book a Dutch lesson"


def test_answers_collect_every_decision(root):
    w, got = make(root, full_daily())
    w.result_var.set("yes")
    w.idea_done_var.set(True)
    w.card_vars["t1"].set("done")
    w.conflict_vars[("t2", "thought:o1")].set("both")
    w.conflict_notes[("t2", "thought:o1")].set("Part-time")
    w.personal_vars["p1"].set("share")
    w.pick_candidate("g1")
    assert w.next_var.get() == "geometric control"
    assert w.finish() is True
    a = got["done"][0]
    assert a.idea_done is True and a.cards == {"t1": "done", "t2": "later"} and a.next_thought_id == "g1"
    assert a.conflict == {("t2", "thought:o1"): ("both", "Part-time")} and a.personal == {"p1": "share"}


def test_defaults_are_later_defer_keep(root):
    w, got = make(root, full_daily())
    w.result_var.set("no")
    w.next_var.set("x")
    w.finish()
    a = got["done"][0]
    assert a.cards == {"t1": "later", "t2": "later"} and a.conflict == {("t2", "thought:o1"): ("defer", "")}
    assert a.personal == {"p1": "keep"}


def test_forced_window_ignores_close(root):
    w, got = make(root, empty_daily(), forced=True)
    w.close_request()
    root.update()
    assert w.winfo_exists() and "Answer" in w.message.cget("text")


def test_unforced_window_closes_without_saving(root):
    w, got = make(root, empty_daily(), forced=False)
    w.close_request()
    root.update()
    assert got["done"] == []
    assert not w.winfo_exists()


def test_snooze_button_only_when_allowed(root):
    w, got = make(root, empty_daily(), forced=True, can_snooze=True)
    assert w.snooze_button is not None
    w.snooze_button.invoke()
    root.update()
    assert got["snoozed"] == 1 and not w.winfo_exists()
    w2, _ = make(root, empty_daily(), forced=True, can_snooze=False)
    assert w2.snooze_button is None
    w3, _ = make(root, empty_daily(), forced=False, can_snooze=True)
    assert w3.snooze_button is None


def test_make_concrete_fills_step(root):
    w, got = make(root, empty_daily())
    w.next_var.set("Book a Dutch lesson")
    w.make_concrete()
    deadline = time.time() + 5
    while time.time() < deadline and w.get_step() != "CONCRETE: Book a Dutch lesson":
        root.update()
        time.sleep(0.02)
    assert w.get_step() == "CONCRETE: Book a Dutch lesson"
    w.finish()
    assert got["done"][0].next_step == "CONCRETE: Book a Dutch lesson"


def test_existing_record_prefills(root):
    existing = DailyRecord(TODAY, datetime(2026, 12, 15, 18, 10, tzinfo=TZ),
                           {"commitment": {}, "result": "partly", "note": "half", "idea_done": False},
                           Commitment("Book lesson", "Book Thursday 19:00", None, TODAY), [])
    plan = full_daily()
    plan.existing = existing
    w, _ = make(root, plan, forced=False)
    assert (w.result_var.get(), w.note_var.get(), w.next_var.get(), w.get_step()) == (
        "partly", "half", "Book lesson", "Book Thursday 19:00")


def test_navigation_moves_between_screens(root):
    w, _ = make(root, full_daily())
    assert w.current == "brief"
    w.go(1)
    assert w.current == "yesterday"
    w.go(1)
    assert w.current == "cards"
    w.go(1)  # second note
    w.go(1)
    w.go(1)
    assert w.current == "personal"
    w.go(-1)
    assert w.current == "next"
    w.go(1)
    w.go(1)  # Next on the last screen is Finish; unanswered, it jumps to the missing answer
    assert w.current == "yesterday" and "Did you" in w.message.cget("text")


def test_failed_save_keeps_window_open_with_message(root):
    w = CheckinWindow(root, empty_daily(), forced=True, can_snooze=False, on_done=lambda a: False,
                      on_snooze=lambda: None, make_step=lambda t, i: t)
    root.update()
    w.next_var.set("x")
    assert w.finish() is False
    root.update()
    assert w.winfo_exists() and "save" in w.message.cget("text").lower()


def test_weekly_stalled_defaults_to_decide_later(root):
    plan = WeeklyPlan("2026-W51", date(2026, 12, 20), None, None, [], [],
                      [thought("s1", "old start", "started")], [], [], None)
    w, got = make(root, plan)
    w.next_var.set("x")
    w.finish()
    assert got["done"][0].stalled == {"s1": "later"}


def test_personal_screen_does_not_claim_local_only():
    from checkin_window import TITLES
    assert "never sent to Claude" in TITLES["personal"] and "PC" not in TITLES["personal"]


def test_next_screen_fits_at_high_dpi_scaling(root):
    root.tk.call("tk", "scaling", 2.0)
    plan = empty_daily(candidates=[thought(f"c{i}", f"started idea number {i} with a longer title") for i in range(5)])
    w, _ = make(root, plan)
    for _ in range(5):
        root.update()
    box = w.step_box
    bottom = box.winfo_rooty() + box.winfo_height()
    assert box.winfo_height() > 60
    assert bottom <= w.message.winfo_rooty()


def weekly_with_changes():
    plan = WeeklyPlan("2026-W51", date(2026, 12, 20), None, None, [], [], [], [], [], None)
    plan.held_changes = [("checkin_time", "Check-in time from 18:00 to 21:00", "2026-12-16")]
    return plan


def test_weekly_shows_held_changes_before_next(root):
    w, _ = make(root, weekly_with_changes())
    assert w.screens == ["changes", "next"]


def test_held_change_defaults_to_decide_later_and_collects_answers(root):
    w, got = make(root, weekly_with_changes())
    w.next_var.set("x")
    w.finish()
    assert got["done"][0].changes == {"checkin_time": "later"}
    w2, got2 = make(root, weekly_with_changes())
    w2.change_vars["checkin_time"].set("confirm")
    w2.next_var.set("x")
    w2.finish()
    assert got2["done"][0].changes == {"checkin_time": "confirm"}


def all_text(widget):
    out = []
    for child in widget.winfo_children():
        try:
            out.append(child.cget("text"))
        except tk.TclError:
            out.append(getattr(child, "label", "") or "")  # chips draw their label on a canvas
        out.extend(all_text(child))
    return [t for t in out if t]


def test_daily_screens_with_brief_and_cards(root):
    w, _ = make(root, full_daily())
    assert "You keep returning to Dutch" in " ".join(all_text(w.body))
    w.go(2)
    assert w.current == "cards"
    text = " ".join(all_text(w.body))
    for expected in ("Note 1 of 2", "dutch lessons", "Tuesday 15 December", "Soon: Course starts in January",
                     "Book a trial lesson first", "learn dutch", "2026-12-01", "Could go together with",
                     "both change your evenings", "Make it my next thing", "Done already", "Later", "Let go"):
        assert expected in text, expected
    assert "None:" not in text and "stay at the job" not in text
    w.go(1)
    text = " ".join(all_text(w.body))
    for expected in ("Note 2 of 2", "leave the job", "stay at the job", "Lean towards the new one."):
        assert expected in text, expected


def test_daily_without_brief_or_cards_skips_those_screens(root):
    plan = full_daily()
    plan.brief, plan.cards = None, []
    w, _ = make(root, plan)
    assert w.screens == ["yesterday", "next", "personal"]


def test_card_decisions_collected_with_later_default(root):
    w, got = make(root, full_daily())
    w.result_var.set("yes")
    w.card_vars["t2"].set("let_go")
    w.next_var.set("x")
    assert w.finish() is True
    assert got["done"][0].cards == {"t1": "later", "t2": "let_go"}
    assert got["done"][0].echo == {}


def test_card_decisions_prefilled_from_existing_record(root):
    plan = full_daily()
    plan.existing = DailyRecord(TODAY, datetime(2026, 12, 15, 18, 10, tzinfo=TZ), None, None,
                                [{"kind": "card", "thought": "t1", "decision": "done"},
                                 {"kind": "card", "thought": "gone", "decision": "done"}])
    w, _ = make(root, plan, forced=False)
    assert w.card_vars["t1"].get() == "done" and w.card_vars["t2"].get() == "later"


def test_make_it_next_picks_candidate(root):
    w, got = make(root, full_daily())
    w.result_var.set("no")
    w.card_vars["t1"].set("next")
    assert w.next_var.get() == "dutch lessons"
    w.index = w.screens.index("next")
    w._show()
    buttons = [b.cget("text") for b in w.body.winfo_children()[1].winfo_children()]
    assert buttons[:2] == ["dutch lessons", "geometric control"]
    assert w.finish() is True
    a = got["done"][0]
    assert a.next_text == "dutch lessons" and a.next_thought_id == "t1" and a.cards["t1"] == "next"


def test_did_you_names_the_source_thought(root):
    w, _ = make(root, full_daily())
    w.go(1)
    assert w.current == "yesterday"
    assert "from: 'geometric control', Tuesday" in " ".join(all_text(w.body))
    plan = full_daily()
    plan.commitment_thought = None
    w2, _ = make(root, plan)
    w2.go(1)
    assert "from:" not in " ".join(all_text(w2.body))


def test_weekly_unshown_screen_and_answers(root):
    plan = WeeklyPlan("2026-W51", date(2026, 12, 20), None, None, [], [], [], [], [], None)
    plan.held_changes = [("checkin_time", "Check-in time from 18:00 to 21:00", "2026-12-16")]
    plan.unshown = [thought("u1", "old idea", day=1), thought("u2", "older idea", day=2)]
    w, got = make(root, plan)
    assert w.screens == ["changes", "unshown", "next"]
    w.go(1)
    assert "old idea" in " ".join(all_text(w.body))
    w.unshown_vars["u2"].set("done")
    w.next_var.set("x")
    w.finish()
    assert got["done"][0].unshown == {"u1": "keep", "u2": "done"}


def test_next_card_moved_to_done_is_no_longer_the_next_thing(root):
    w, got = make(root, full_daily())
    w.result_var.set("no")
    w.card_vars["t1"].set("next")
    w.card_vars["t1"].set("done")
    assert w.next_var.get() == ""
    w.next_var.set("Something else")
    w.finish()
    a = got["done"][0]
    assert a.cards["t1"] == "done" and a.next_thought_id is None


def test_only_one_card_can_be_next(root):
    w, got = make(root, full_daily())
    w.result_var.set("no")
    w.card_vars["t1"].set("next")
    w.card_vars["t2"].set("next")
    assert w.card_vars["t1"].get() == "later"
    w.finish()
    a = got["done"][0]
    assert a.cards == {"t1": "later", "t2": "next"} and a.next_thought_id == "t2"


def test_picking_a_cards_note_on_next_screen_marks_the_card(root):
    w, got = make(root, full_daily())
    w.result_var.set("no")
    w.pick_candidate("t1")
    assert w.card_vars["t1"].get() == "next"
    w.next_var.set("my own words")
    assert w.card_vars["t1"].get() == "later"
    w.finish()
    a = got["done"][0]
    assert a.cards["t1"] == "later" and a.next_thought_id is None


# -- the Windows 11 look ----------------------------------------------------------------------

def full_weekly():
    from advisor import Conflict as C
    s1 = thought("s1", "stalled idea", "started", day=1)
    s1.meta["status_changed"] = "2026-12-01"
    plan = WeeklyPlan("2026-W51", date(2026, 12, 20), Commitment("spike", "Run the spike", None, date(2026, 12, 19)),
                      "Drones first", [thought("g1", "geometric control", "started")],
                      [EchoItem(thought("c1", "circling idea"), [(thought("e1", "earlier"), 0.9)], {})],
                      [s1], [C("n1", "thought:o1", "old way", "Lean new", "new way")],
                      [thought("p1", "private note")], None)
    plan.held_changes = [("checkin_time", "Check-in time from 18:00 to 21:00", "2026-12-16")]
    plan.unshown = [thought(f"u{i}", f"unshown note {i}", day=1 + i) for i in range(6)]
    return plan


def test_did_you_has_no_answer_preselected(root):
    w, _ = make(root, full_daily())
    w.go(1)
    assert w.current == "yesterday"
    row = w.chip_rows["result"]
    assert not any(c.selected for c in row.chips.values())
    row.pick("yes")
    assert w.result_var.get() == "yes" and row.chips["yes"].selected


def test_progress_dots_follow_screens(root):
    w, _ = make(root, full_daily())
    assert (w.dots.count, w.dots.index) == (len(w.screens), 0)
    w.go(1)
    assert w.dots.index == 1


def test_dark_mode_applies_dark_palette(root, monkeypatch):
    import theme
    monkeypatch.setattr(theme, "detect_dark", lambda: True)
    w, _ = make(root, full_daily())
    assert w.palette is theme.DARK
    assert w.cget("background") == theme.DARK.bg


def test_weekly_lists_use_chips(root):
    w, _ = make(root, full_weekly())
    w.index = w.screens.index("stalled")
    w._show()
    assert w.chip_rows["stalled:s1"].is_selected("later")
    w.index = w.screens.index("unshown")
    w._show()
    assert w.chip_rows["unshown:u0"].is_selected("keep")
    w.index = w.screens.index("personal")
    w._show()
    assert w.chip_rows["personal:p1"].is_selected("keep")
    w.index = w.screens.index("decisions")
    w._show()
    assert w.chip_rows["echo:c1"].is_selected("later")
    assert w.chip_rows["conflict:n1|thought:o1"].is_selected("defer")


@pytest.mark.parametrize("plan_name", ["daily", "weekly"])
def test_every_screen_fits_at_150_percent(root, plan_name):
    root.tk.call("tk", "scaling", 2.0)
    plan = full_daily() if plan_name == "daily" else full_weekly()
    w, _ = make(root, plan)
    widths = {}
    for i in range(len(w.screens)):
        w.index = i
        w._show()
        for _ in range(3):
            root.update()
        widths[w.current] = w.winfo_width()
        assert w.winfo_height() <= 720, w.current
        assert w.next_button.winfo_rooty() + w.next_button.winfo_height() <= w.winfo_rooty() + w.winfo_height()
    assert len(set(widths.values())) == 1, widths  # the window keeps its width between screens


# -- one note card at a time ------------------------------------------------------------------

def to_cards(w):
    w.index = w.screens.index("cards")
    w.card_index = 0
    w._show()


def test_cards_one_at_a_time(root):
    w, _ = make(root, full_daily())
    to_cards(w)
    assert w.card_label.cget("text") == "Note 1 of 2"
    w.go(1)
    assert w.current == "cards" and w.card_label.cget("text") == "Note 2 of 2"
    w.go(1)
    assert w.current == "next"
    w.go(-1)
    assert w.current == "cards" and w.card_label.cget("text") == "Note 2 of 2"


def test_decision_chip_click_advances(root):
    w, _ = make(root, full_daily())
    to_cards(w)
    w.chip_rows["card:t1"].pick("done")
    root.update()
    assert w.card_label.cget("text") == "Note 2 of 2"
    assert w.card_vars["t1"].get() == "done"


def test_card_with_conflict_does_not_auto_advance(root):
    w, _ = make(root, full_daily())
    to_cards(w)
    w.go(1)
    w.chip_rows["card:t2"].pick("let_go")
    root.update()
    assert w.current == "cards" and w.card_label.cget("text") == "Note 2 of 2"
    assert w.conflict_vars[("t2", "thought:o1")].get() == "defer"


def test_back_from_first_note_goes_to_previous_screen(root):
    w, _ = make(root, full_daily())
    to_cards(w)
    w.go(-1)
    assert w.current == "yesterday"
    w.go(1)
    assert w.current == "cards" and w.card_label.cget("text") == "Note 1 of 2"


def test_prefilled_answers_show_and_do_not_advance(root):
    plan = full_daily()
    plan.existing = DailyRecord(TODAY, datetime(2026, 12, 15, 18, 10, tzinfo=TZ), {"result": "yes"}, None,
                                [{"kind": "card", "thought": "t1", "decision": "done"}])
    w, _ = make(root, plan, forced=False)
    to_cards(w)
    root.update()
    assert w.chip_rows["card:t1"].is_selected("done")
    assert w.card_label.cget("text") == "Note 1 of 2"


def test_long_card_fits_at_150_percent(root):
    root.tk.call("tk", "scaling", 2.0)
    others = [thought(f"r{i}", f"related idea {i} " * 6) for i in range(3)]
    conflict = Conflict("big", "thought:o1", "the opposite plan " * 8, "Some advice " * 10, "x")
    big = card(thought("big", "word " * 120), "critical", "Because " * 12, "A take " * 15,
               related=[(o, "similar") for o in others], conflicts=[conflict], together=others[:2], why="why " * 8)
    w, _ = make(root, empty_daily(cards=[big]))
    for _ in range(5):
        root.update()
    assert w.current == "cards"
    assert w.winfo_height() <= 720
    assert w.next_button.winfo_rooty() + w.next_button.winfo_height() <= w.winfo_rooty() + w.winfo_height()
    chips = w.chip_rows["card:big"]
    assert chips.winfo_rooty() + chips.winfo_height() <= w.next_button.winfo_rooty()
    area = w.card_area
    region = [int(float(v)) for v in area.canvas.cget("scrollregion").split()]
    assert region[3] > area.canvas.winfo_height()


# -- final review fixes ------------------------------------------------------------------------

def three_cards():
    return empty_daily(cards=[card(thought(f"c{i}", f"note {i}")) for i in range(3)])


def test_double_click_does_not_decide_the_next_note(root):
    w, _ = make(root, three_cards())
    w.chip_rows["card:c0"].pick("let_go")
    root.update()
    assert w.card_label.cget("text") == "Note 2 of 3"
    w.chip_rows["card:c1"].pick("let_go")  # the second click of a double-click lands on the new note
    root.update()
    assert w.card_vars["c1"].get() == "later" and w.card_label.cget("text") == "Note 2 of 3"


def test_a_deliberate_click_on_the_next_note_still_counts(root, monkeypatch):
    import widgets
    w, _ = make(root, three_cards())
    w.chip_rows["card:c0"].pick("done")
    root.update()
    clock = widgets.time.monotonic() + 1.0
    monkeypatch.setattr(widgets.time, "monotonic", lambda: clock)
    w.chip_rows["card:c1"].pick("done")
    root.update()
    assert w.card_vars["c1"].get() == "done" and w.card_label.cget("text") == "Note 3 of 3"


@pytest.mark.parametrize("plan_name", ["daily", "weekly"])
def test_fits_a_1366x768_screen_at_150_percent(root, monkeypatch, plan_name):
    root.tk.call("tk", "scaling", 2.0)
    monkeypatch.setattr(CheckinWindow, "_screen_height", lambda self: 768)
    from widgets import scaled
    plan = full_daily() if plan_name == "daily" else full_weekly()
    w, _ = make(root, plan)
    bottom = 768 - scaled(w, 48)  # taskbar
    for i in range(len(w.screens)):
        w.index = i
        w._show()
        for _ in range(3):
            root.update()
        top = w.winfo_y()
        assert top >= 0, w.current
        assert top + scaled(w, 32) + w.winfo_reqheight() <= bottom, w.current  # title bar + window


def test_conflict_comes_first_and_a_blocked_decision_says_why(root):
    others = [thought(f"r{i}", f"related idea {i} " * 6) for i in range(3)]
    conflict = Conflict("big", "thought:o1", "the opposite plan", "Lean one way", "x")
    big = card(thought("big", "word " * 120), "critical", "Because " * 12, "A take " * 15,
               related=[(o, "similar") for o in others], conflicts=[conflict], together=others[:2], why="why")
    w, _ = make(root, empty_daily(cards=[big, card(thought("n2", "next note"))]))
    for _ in range(3):
        root.update()
    texts = all_text(w.card_area.inner)
    joined = " ".join(texts)
    assert joined.index("Points a different way from") < joined.index("Claude: A take")
    w.chip_rows["card:big"].pick("done")
    for _ in range(3):
        root.update()
    assert w.card_label.cget("text") == "Note 1 of 2"
    assert "different way" in w.message.cget("text")
    row, area = w.chip_rows["conflict:big|thought:o1"], w.card_area.canvas
    assert area.winfo_rooty() <= row.winfo_rooty() < area.winfo_rooty() + area.winfo_height()


def test_daily_shows_changes_screen_when_held_changes(root):
    plan = full_daily()
    plan.held_changes = [("checkin_time", "Check-in at 21:00 instead of 18:00", "2026-12-14")]
    plan.held_week = "2026-W51"
    w, got = make(root, plan)
    assert "changes" in w.screens
    assert w.screens.index("changes") > w.screens.index("cards")
    assert w.answers().changes == {"checkin_time": "later"}
    w.change_vars["checkin_time"].set("confirm")
    assert w.answers().changes == {"checkin_time": "confirm"}


def test_width_stays_steady_when_a_title_is_wider_than_the_content(root, monkeypatch):
    import checkin_window
    monkeypatch.setitem(checkin_window.TITLES, "personal",
                        "Personal thoughts (never sent to Claude) with a much longer title than any screen's content")
    w, _ = make(root, full_weekly())
    widths = set()
    for i in range(len(w.screens)):
        w.index = i
        w._show()
        root.update()
        widths.add(w.winfo_width())
    assert len(widths) == 1, widths
