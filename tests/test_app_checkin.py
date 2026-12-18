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
