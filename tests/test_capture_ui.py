"""The capture popup and the Preparing box, Windows 11 look. Needs a display (xvfb-run on Linux)."""
import os
import queue

import pytest

pytest.importorskip("tkinter")
if os.name != "nt" and not os.environ.get("DISPLAY"):
    pytest.skip("no display", allow_module_level=True)

import idea_capture as ic  # noqa: E402

_KEEP = []  # see test_app_checkin: Tk apps live for the whole run


@pytest.fixture
def app(tmp_path, monkeypatch):
    import tkinter
    from conftest import retrying_tk_class
    monkeypatch.setattr(tkinter, "Tk", retrying_tk_class())
    monkeypatch.setattr(ic, "APP_DIR", tmp_path)
    cfg = dict(ic.DEFAULT_CONFIG, vault_path=str(tmp_path / "Idea Vault"), tray_icon=False)
    a = ic.CaptureApp(cfg, queue.Queue())
    _KEEP.append(a)
    a.root.update()
    yield a
    try:
        a.root.withdraw()
    except Exception:
        pass


def test_personal_mode_marks_box_and_badge(app):
    p = app.palette
    assert app.private_label.cget("text") == ""
    app.toggle_private()
    assert "Personal" in app.private_label.cget("text")
    assert app.private_label.cget("fg") == p.personal
    assert app.text_box.border == p.personal
    app.toggle_private()
    assert app.private_label.cget("text") == "" and app.text_box.border == p.border


def test_mic_button_is_inside_the_text_box(app):
    app.root.deiconify()
    app.root.update()
    btn, box = app.rec_btn, app.text_box
    assert btn.winfo_width() >= 20
    assert box.winfo_rootx() < btn.winfo_rootx() < box.winfo_rootx() + box.winfo_width()
    assert app.root.winfo_width() >= 520  # room to write, as before
    app.root.withdraw()


def test_mic_button_shows_state(app):
    p = app.palette
    assert app.mic_state == "idle"
    app.set_mic("recording")
    assert app.mic_state == "recording" and app.rec_btn.fill == p.warn
    app.set_mic("transcribing")
    assert app.rec_btn.fill == p.quiet
    app.set_mic("idle")
    assert app.rec_btn.fill == p.chip


def test_hint_goes_quiet_when_typing(app):
    p = app.palette
    assert app.status.cget("text") == ic.HINT and app.status.cget("fg") == p.ink
    app.text.insert("1.0", "x")  # typed, pasted or dictated: any change counts
    app.root.update()
    assert app.status.cget("fg") == p.quiet
    app.text.delete("1.0", "end")
    app.root.update()
    assert app.status.cget("fg") == p.ink


def test_preparing_box_says_reading_notes(app, monkeypatch):
    monkeypatch.setattr(ic.CaptureApp, "_prepare_worker", lambda self, *a: None)
    app.cfg["anthropic_api_key"] = "sk-test"
    app.start_checkin("daily", forced=False)
    assert app.preparing_label.cget("text") == "Reading your notes…"
    assert app.preparing_spinner.running
    spinner = app.preparing_spinner
    app._close_preparing()
    assert not spinner.running
    app.cfg["anthropic_api_key"] = ""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    app.start_checkin("daily", forced=True)
    assert app.preparing_label.cget("text") == "Preparing your check-in…"
    app._close_preparing()
