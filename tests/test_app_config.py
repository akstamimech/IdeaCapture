import json

import idea_capture


def test_load_config_adds_missing_settings_and_keeps_user_values(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"hotkey": "win+alt+i", "whisper_model": "base"}), encoding="utf-8")
    monkeypatch.setattr(idea_capture, "CONFIG_PATH", path)
    cfg = idea_capture.load_config()
    assert cfg["hotkey"] == "win+alt+i" and cfg["whisper_model"] == "base"
    assert cfg["checkin_hotkey"] == "win+alt+c" and cfg["anthropic_api_key"] == ""
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["hotkey"] == "win+alt+i" and "anthropic_api_key" in saved and "checkin_time" in saved
    assert saved["read_model"] == "claude-sonnet-5-5"


def test_new_install_defaults():
    d = idea_capture.DEFAULT_CONFIG
    assert d["hotkey"] == "win+alt+i"
    assert (d["checkin_time"], d["checkin_days"], d["weekly_day"]) == ("18:00", ["mon", "tue", "wed", "thu", "fri"], "sun")
    assert (d["daily_model"], d["weekly_model"], d["echo_threshold"]) == ("claude-haiku-5-5", "claude-sonnet-5-5", 0.75)
    assert d["read_model"] == "claude-sonnet-5-5"


def test_hotkey_bindings_parse_both_hotkeys():
    cfg = dict(idea_capture.DEFAULT_CONFIG)
    bindings, errors = idea_capture.hotkey_bindings(cfg, show=lambda: None, checkin=lambda: None)
    assert [(m, v) for m, v, _ in bindings] == [(0x8 | 0x1, ord("I")), (0x8 | 0x1, ord("C"))]
    assert errors == []
    cfg["checkin_hotkey"] = "nonsense"
    bindings, errors = idea_capture.hotkey_bindings(cfg, show=lambda: None, checkin=lambda: None)
    assert len(bindings) == 1 and "checkin_hotkey" in errors[0]


def test_config_float_falls_back_on_bad_value():
    assert idea_capture.config_float({"echo_threshold": "high"}, "echo_threshold", 0.75) == 0.75
    assert idea_capture.config_float({"echo_threshold": "0.8"}, "echo_threshold", 0.75) == 0.8
    assert idea_capture.config_float({}, "echo_threshold", 0.75) == 0.75


def test_streams_exist_when_running_without_console(monkeypatch):
    import sys
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.delenv("HF_HUB_DISABLE_PROGRESS_BARS", raising=False)
    idea_capture.prepare_background_process()
    sys.stderr.write("progress bar\r")  # must not raise, as under pythonw
    sys.stdout.write("x")
    import os
    assert os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] == "1"
