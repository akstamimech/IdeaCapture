"""The app's check-in wiring on real Tk. Needs a display (xvfb-run on Linux)."""
import os
import queue
import time

import pytest

pytest.importorskip("tkinter")
if os.name != "nt" and not os.environ.get("DISPLAY"):
    pytest.skip("no display", allow_module_level=True)

import checkin_flow  # noqa: E402
import echoes  # noqa: E402
import idea_capture as ic  # noqa: E402
import scheduler  # noqa: E402


# Apps are kept alive for the whole run: letting Python free a Tk interpreter from a worker
# thread aborts Tcl, and each app's worker threads hold references to it.
_KEEP = []


@pytest.fixture
def app(tmp_path, monkeypatch):
    import tkinter
    from conftest import retrying_tk_class
    monkeypatch.setattr(tkinter, "Tk", retrying_tk_class())
    monkeypatch.setattr(ic, "APP_DIR", tmp_path)
    cfg = dict(ic.DEFAULT_CONFIG, vault_path=str(tmp_path / "Idea Vault"), tray_icon=False)
    a = ic.CaptureApp(cfg, queue.Queue())
    _KEEP.append(a)
    yield a
    try:
        a.root.destroy()
    except Exception:
        pass


def pump(app, seconds, until=lambda: False):
    end = time.time() + seconds
    while time.time() < end and not until():
        app.root.update()
        time.sleep(0.02)


def boom(*args, **kwargs):
    raise ValueError("bad vault file")


def test_failed_preparation_backs_off(app, monkeypatch):
    monkeypatch.setattr(checkin_flow, "prepare_daily", boom)
    monkeypatch.setattr(scheduler, "due_kind", lambda now, sched, done: "daily")
    app.tick()
    assert app.preparing is not None
    pump(app, 5, lambda: app.preparing is None)
    assert app.preparing is None
    app.tick()
    assert app.preparing is None  # no retry for an hour


def test_on_demand_preparing_window_can_be_closed(app, monkeypatch):
    real = checkin_flow.prepare_daily

    def slow(*args, **kwargs):
        time.sleep(0.5)
        return real(*args, **kwargs)

    monkeypatch.setattr(checkin_flow, "prepare_daily", slow)
    app.checkin_now()
    win = app.preparing
    win.tk.call(win.protocol("WM_DELETE_WINDOW"))
    pump(app, 2)
    assert app.preparing is None and app.checkin_window is None


def test_forced_preparing_window_cannot_be_closed(app, monkeypatch):
    real = checkin_flow.prepare_daily

    def slow(*args, **kwargs):
        time.sleep(0.3)
        return real(*args, **kwargs)

    monkeypatch.setattr(checkin_flow, "prepare_daily", slow)
    app.start_checkin("daily", forced=True)
    win = app.preparing
    win.tk.call(win.protocol("WM_DELETE_WINDOW"))
    assert app.preparing is win
    pump(app, 5, lambda: app.checkin_window is not None)
    assert app.checkin_window is not None


def test_save_failure_keeps_checkin_open(app, monkeypatch):
    monkeypatch.setattr(checkin_flow, "apply_daily", boom)
    app.checkin_now()
    pump(app, 5, lambda: app.checkin_window is not None)
    w = app.checkin_window
    w.next_var.set("x")
    assert w.finish() is False
    assert w.winfo_exists()


def test_embedding_model_kept_in_app_models_folder(app, monkeypatch, tmp_path):
    seen = {}

    class FakeEmbedder:
        def __init__(self, cache_dir=None):
            seen["cache_dir"] = cache_dir

        def embed(self, texts):
            raise RuntimeError("offline")

    monkeypatch.setattr(echoes, "FastEmbedder", FakeEmbedder)
    app.checkin_now()
    pump(app, 5, lambda: app.checkin_window is not None)
    assert seen["cache_dir"] == tmp_path / "models"


def test_bad_threshold_setting_does_not_break_checkin(app):
    app.cfg["echo_threshold"] = "high"
    app.checkin_now()
    pump(app, 5, lambda: app.checkin_window is not None)
    assert app.checkin_window is not None


def test_hung_preparation_gives_up_and_backs_off(app, monkeypatch):
    def hang(*args, **kwargs):
        time.sleep(30)

    monkeypatch.setattr(checkin_flow, "prepare_daily", hang)
    monkeypatch.setattr(ic, "PREP_TIMEOUT_MS", 300)
    app.start_checkin("daily", forced=True)
    pump(app, 3, lambda: app.preparing is None)
    assert app.preparing is None
    assert app.retry.blocked("daily", ic.datetime.now().astimezone())


def write_config(tmp_path, **values):
    import json
    cfg = dict(ic.DEFAULT_CONFIG, vault_path=str(tmp_path / "Idea Vault"), tray_icon=False)
    cfg.update(values)
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")


def test_weakening_setting_is_held_at_startup(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(ic, "APP_DIR", tmp_path)
    monkeypatch.setattr(ic, "CONFIG_PATH", tmp_path / "config.json")
    write_config(tmp_path)
    ic.load_config()  # first run: baseline
    write_config(tmp_path, checkin_time="21:00")
    cfg = ic.load_config()
    assert cfg["checkin_time"] == "18:00"
    assert any("21:00" in n for n in ic.GUARD_NOTICES)
    assert json.loads((tmp_path / "config.json").read_text())["checkin_time"] == "21:00"  # request kept


def test_weekly_decisions_apply_or_drop(app, tmp_path, monkeypatch):
    import json
    from datetime import date, timedelta
    from guard import Guard
    monkeypatch.setattr(ic, "CONFIG_PATH", tmp_path / "config.json")
    write_config(tmp_path, checkin_time="21:00", checkin_days=["mon"])
    g = Guard(tmp_path / "guard.json")
    base = dict(ic.DEFAULT_CONFIG)
    g.check(base, date(2026, 12, 1))
    g.check(dict(base, checkin_time="21:00", checkin_days=["mon"]), date(2026, 12, 1))
    g.decide("checkin_time", "confirm", date(2026, 12, 6))
    app.guard = Guard(tmp_path / "guard.json")
    app.apply_change_decisions({"checkin_time": "confirm", "checkin_days": "drop"}, date(2026, 12, 20))
    assert app.cfg["checkin_time"] == "21:00" and app.schedule.at.hour == 21
    saved = json.loads((tmp_path / "config.json").read_text())
    assert saved["checkin_days"] == ["mon", "tue", "wed", "thu", "fri"]  # dropped: config put back


def test_saving_a_personal_thought_logs_no_words(app, caplog):
    import logging
    caplog.set_level(logging.INFO)
    app.private = True
    app.text.insert("1.0", "very private words here")
    app.save()
    assert "Saved a personal thought" in caplog.text
    assert "private-words" not in caplog.text and "very-private" not in caplog.text


# -- living with the phone ----------------------------------------------------------------------

def _today():
    return ic.datetime.now().astimezone().date()


def _phone_record(app, d, device="phone"):
    from checkins import DailyRecord, write_daily
    write_daily(app.vault, DailyRecord(d, ic.datetime.now().astimezone(), None, None, [], device=device))


def _open_daily(app, monkeypatch):
    from dataclasses import replace
    app.schedule = replace(app.schedule, weekly_day=(_today().weekday() + 1) % 7)  # today is a daily
    app.start_checkin("daily", forced=True)
    pump(app, 5, lambda: app.checkin_window is not None)
    assert app.checkin_window is not None


def test_settings_published_at_start_without_key(tmp_path, monkeypatch):
    import json
    import tkinter
    from conftest import retrying_tk_class
    monkeypatch.setattr(tkinter, "Tk", retrying_tk_class())
    monkeypatch.setattr(ic, "APP_DIR", tmp_path)
    cfg = dict(ic.DEFAULT_CONFIG, vault_path=str(tmp_path / "Idea Vault"), tray_icon=False,
               anthropic_api_key="sk-ant-should-not-leak", checkin_time="18:30")
    a = ic.CaptureApp(cfg, queue.Queue())
    _KEEP.append(a)
    try:
        path = tmp_path / "Idea Vault" / ".app" / "schedule.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["checkin_time"] == "18:30"
        assert "sk-ant-should-not-leak" not in path.read_text(encoding="utf-8")
    finally:
        a.root.destroy()


def test_echo_index_published_after_preparing(app, monkeypatch, tmp_path):
    (tmp_path / "echo_index.npz").write_bytes(b"index")
    app.checkin_now()
    pump(app, 5, lambda: app.checkin_window is not None)
    assert (app.vault / ".app" / "echo_index.npz").read_bytes() == b"index"


def test_window_closes_when_phone_record_arrives(app, monkeypatch):
    _open_daily(app, monkeypatch)
    window = app.checkin_window
    _phone_record(app, _today())
    app.tick()
    pump(app, 1, lambda: not window.winfo_exists())
    assert not window.winfo_exists() and app.checkin_window is None
    assert app.status.cget("text") == "Done on your phone today."


def test_window_does_not_close_without_record(app, monkeypatch):
    _open_daily(app, monkeypatch)
    app.tick()
    pump(app, 0.3)
    assert app.checkin_window is not None and app.checkin_window.winfo_exists()


def test_reopened_checkin_after_phone_answer_stays_open(app, monkeypatch):
    _phone_record(app, _today())
    app.checkin_now()
    pump(app, 5, lambda: app.checkin_window is not None)
    app.tick()
    pump(app, 0.3)
    assert app.checkin_window is not None and app.checkin_window.winfo_exists()


def test_conflict_copies_of_todays_record_are_moved_and_explained(app):
    from checkins import daily_path
    today = _today()
    _phone_record(app, today, device="laptop")
    copy = daily_path(app.vault, today).with_name(f"{today.isoformat()}-DESKTOP-ABC.md")
    daily_path(app.vault, today).replace(copy)
    _phone_record(app, today, device="phone")
    app.tick()
    assert not copy.exists()
    assert (app.vault / ".app" / "conflicts" / copy.relative_to(app.vault)).exists()
    assert app.status.cget("text") == "Two check-ins were saved today; the one from your phone was kept."


def test_held_changes_in_daily_after_phone_review_counted_for_that_week(app, tmp_path, monkeypatch):
    from datetime import timedelta
    from checkins import WeeklyRecord, iso_week, write_weekly
    from guard import Guard
    monkeypatch.setattr(ic, "CONFIG_PATH", tmp_path / "config.json")
    write_config(tmp_path, checkin_time="21:00")
    today = _today()
    review = today - timedelta(days=1)
    write_weekly(app.vault, WeeklyRecord(iso_week(review), review, ic.datetime.now().astimezone(),
                                         None, None, None, [], device="phone"))
    g = Guard(tmp_path / "guard.json")
    base = dict(ic.DEFAULT_CONFIG)
    g.check(base, review - timedelta(days=20))
    g.check(dict(base, checkin_time="21:00"), review - timedelta(days=20))
    app.guard = Guard(tmp_path / "guard.json")
    _open_daily(app, monkeypatch)
    w = app.checkin_window
    assert "changes" in w.screens
    w.change_vars["checkin_time"].set("confirm")
    w.next_var.set("x")
    assert w.finish() is True
    assert app.guard.pending()[0].confirmations == [review.isoformat()]


def test_finish_does_not_overwrite_a_phone_answer_that_just_arrived(app, monkeypatch):
    from checkins import load_daily
    _open_daily(app, monkeypatch)
    w = app.checkin_window
    _phone_record(app, _today())  # arrives between two ticks
    w.next_var.set("laptop answer")
    assert w.finish() is True
    rec = load_daily(app.vault, _today())
    assert rec.device == "phone"
    assert app.status.cget("text") == "Done on your phone today. Your answers here weren't saved."


def test_weekly_and_earlier_conflict_copies_are_moved(app):
    from datetime import timedelta
    from checkins import WeeklyRecord, daily_path, iso_week, weekly_path, write_weekly
    today = _today()
    earlier = today - timedelta(days=2)
    _phone_record(app, earlier, device="laptop")
    copy = daily_path(app.vault, earlier).with_name(f"{earlier.isoformat()}-DESKTOP-ABC.md")
    daily_path(app.vault, earlier).replace(copy)
    _phone_record(app, earlier, device="phone")
    week = iso_week(today)
    write_weekly(app.vault, WeeklyRecord(week, today, ic.datetime.now().astimezone(), None, None, None, [], device="laptop"))
    wcopy = weekly_path(app.vault, week).with_name(f"{week}-DESKTOP-ABC.md")
    weekly_path(app.vault, week).replace(wcopy)
    write_weekly(app.vault, WeeklyRecord(week, today, ic.datetime.now().astimezone(), None, None, None, [], device="phone"))
    app.tick()
    assert not copy.exists() and not wcopy.exists()
    assert (app.vault / ".app" / "conflicts" / wcopy.relative_to(app.vault)).exists()
