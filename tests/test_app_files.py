import json

import pytest

import app_files
from app_files import DEFAULTS, SETTING_KEYS, publish_echo_index, read_settings, write_settings


def test_defaults_match_the_laptop_defaults():
    import idea_capture
    assert set(DEFAULTS) == set(SETTING_KEYS)
    for key in SETTING_KEYS:
        assert DEFAULTS[key] == idea_capture.DEFAULT_CONFIG[key], key


def test_write_settings_only_setting_keys(tmp_path):
    cfg = dict(DEFAULTS, checkin_time="19:30", anthropic_api_key="sk-ant-secret", hotkey="win+alt+i")
    assert write_settings(tmp_path, cfg) is True
    data = json.loads((tmp_path / ".app" / "schedule.json").read_text(encoding="utf-8"))
    assert set(data) == set(SETTING_KEYS) | {"written"}
    assert data["checkin_time"] == "19:30"
    assert "sk-ant-secret" not in (tmp_path / ".app" / "schedule.json").read_text(encoding="utf-8")


def test_write_settings_unchanged_returns_false(tmp_path):
    assert write_settings(tmp_path, dict(DEFAULTS)) is True
    before = (tmp_path / ".app" / "schedule.json").read_text(encoding="utf-8")
    assert write_settings(tmp_path, dict(DEFAULTS, hotkey="other")) is False
    assert (tmp_path / ".app" / "schedule.json").read_text(encoding="utf-8") == before


def test_read_settings_defaults_when_missing_or_corrupt(tmp_path):
    assert read_settings(tmp_path) == DEFAULTS
    (tmp_path / ".app").mkdir()
    (tmp_path / ".app" / "schedule.json").write_text("{not json", encoding="utf-8")
    assert read_settings(tmp_path) == DEFAULTS


def test_read_settings_overlays_known_keys_only(tmp_path):
    (tmp_path / ".app").mkdir()
    (tmp_path / ".app" / "schedule.json").write_text(
        json.dumps({"checkin_time": "20:00", "weekly_day": "sat", "evil": 1}), encoding="utf-8")
    out = read_settings(tmp_path)
    assert out["checkin_time"] == "20:00" and out["weekly_day"] == "sat"
    assert "evil" not in out and out["checkin_days"] == DEFAULTS["checkin_days"]


def test_publish_echo_index_copies_atomically(tmp_path):
    src = tmp_path / "echo_index.npz"
    src.write_bytes(b"vectors-1")
    vault = tmp_path / "vault"
    vault.mkdir()
    publish_echo_index(vault, src)
    target = vault / ".app" / "echo_index.npz"
    assert target.read_bytes() == b"vectors-1"
    mtime = target.stat().st_mtime_ns
    publish_echo_index(vault, src)  # unchanged: not rewritten
    assert target.stat().st_mtime_ns == mtime
    src.write_bytes(b"vectors-2")
    publish_echo_index(vault, src)
    assert target.read_bytes() == b"vectors-2"
    assert not list((vault / ".app").glob("*.tmp"))
    publish_echo_index(vault, tmp_path / "missing.npz")  # no index yet: nothing happens
