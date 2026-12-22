"""The phone's entry point into the check-in. Pure Python; runs with the desktop tests."""
import io
import json
import shutil
from pathlib import Path

import pytest

import claude_http
import phone_bridge
from checkin_labels import CARD_OPTIONS, TEXTS, TITLES

SAMPLE = Path(__file__).parent / "samples" / "vault"
TODAY = "2026-12-22"
NOW = "2026-12-22T18:10:00+01:00"
PERSONAL_TEXT = "call mum about the trip"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(SAMPLE, root)
    return root


def call(fn, *args):
    out = json.loads(fn(*args))
    assert isinstance(out, dict)
    return out


class Opener:
    """Fake HTTPS for the Claude client: records every request body, replies with `reply`."""

    def __init__(self, reply):
        self.reply, self.bodies = reply, []

    def __call__(self, request, timeout=None):
        self.bodies.append(request.data.decode("utf-8"))
        return io.BytesIO(json.dumps({"content": [{"type": "text", "text": json.dumps(self.reply)}]}).encode())


def test_prepare_daily_returns_screens_and_cards(vault):
    out = call(phone_bridge.prepare, "daily", str(vault), TODAY, "")
    assert out["ok"] is True and out["kind"] == "daily" and out["plan_id"]
    assert out["screens"][0] == "yesterday"
    assert "cards" in out["screens"] and "changes" not in out["screens"]
    assert out["screens"][-2:] == ["cards", "next"]  # no personal thought from today
    plan = out["plan"]
    assert plan["brief"] is None and plan["cards"]
    card = plan["cards"][0]
    assert set(card) >= {"thought", "urgency", "reason", "take", "related", "conflicts", "together", "together_why"}
    assert set(card["thought"]) >= {"id", "text", "created", "status", "personal"}
    assert plan["commitment"]["text"] == "Run the spike"
    assert plan["commitment_thought"]["text"] == "run a geometric control spike"
    assert [t["text"] for t in plan["personal"]] == []  # personal from today only; sample's is yesterday's


def test_prepare_with_fake_claude_has_brief(vault, monkeypatch):
    opener = Opener({"brief": "Mostly Dutch and control theory.", "thoughts": [], "groups": [], "conflicts": []})
    monkeypatch.setattr(claude_http.urllib.request, "urlopen", opener)
    out = call(phone_bridge.prepare, "daily", str(vault), TODAY, "sk-ant-test")
    assert out["plan"]["brief"] == "Mostly Dutch and control theory."
    assert out["screens"][0] == "brief"
    assert opener.bodies


def test_personal_text_never_sent(vault, monkeypatch):
    opener = Opener({"brief": "b", "thoughts": [], "groups": [], "conflicts": []})
    monkeypatch.setattr(claude_http.urllib.request, "urlopen", opener)
    personal = next((vault / "personal").rglob("*.md"))
    personal_id = personal.read_text(encoding="utf-8").split("id: ", 1)[1].split("\n", 1)[0].strip()
    out = call(phone_bridge.prepare, "daily", str(vault), "2026-12-21", "sk-ant-test")
    assert [t["text"] for t in out["plan"]["personal"]] == [PERSONAL_TEXT]
    assert opener.bodies
    for body in opener.bodies:
        assert PERSONAL_TEXT not in body and personal_id not in body


def test_apply_daily_writes_phone_record_and_lists_changes(vault):
    out = call(phone_bridge.prepare, "daily", str(vault), "2026-12-21", "")
    plan = out["plan"]
    first = plan["cards"][0]["thought"]["id"]
    personal_id = plan["personal"][0]["id"]
    answers = {"result": "yes", "next_text": "Book a Dutch lesson", "next_step": "Book Thursday 19:00",
               "cards": {first: "done"}, "personal": {personal_id: "share"}}
    res = call(phone_bridge.apply, out["plan_id"], json.dumps(answers), "2026-12-21T18:10:00+01:00")
    assert res["ok"] is True
    assert res["record_path"] == "checkins/daily/2026/12/2026-12-21.md"
    record = (vault / res["record_path"]).read_text(encoding="utf-8")
    assert "device: phone" in record and "Book a Dutch lesson" in record
    assert res["record_path"] in res["changed"]
    card_file = [p for p in res["changed"] if p.startswith("thoughts/")]
    assert any("status: done" in (vault / p).read_text(encoding="utf-8") for p in card_file)
    assert any(p.startswith("personal/thoughts/") for p in res["deleted"])
    assert any(p.endswith("call-mum-about-the-trip.md") and p.startswith("thoughts/") for p in res["changed"])
    assert all(not p.startswith(".app/") for p in res["changed"])


def test_apply_marks_unknown_notes_echo_unchecked(vault):
    out = call(phone_bridge.prepare, "daily", str(vault), TODAY, "")
    res = call(phone_bridge.apply, out["plan_id"], json.dumps({"result": "no", "next_text": "x"}), NOW)
    assert res["ok"] is True
    new_files = [p for p in vault.joinpath("thoughts").rglob("*.md") if "checked_on: '2026-12-22'" in p.read_text(encoding="utf-8")]
    assert new_files
    assert all("echo_checked: false" in p.read_text(encoding="utf-8") for p in new_files)


def test_prepare_error_is_json_not_exception(tmp_path):
    out = call(phone_bridge.prepare, "daily", str(tmp_path / "missing"), TODAY, "")
    assert out["ok"] is False and out["error"]
    assert "dutch" not in out["error"].lower()
    bad = call(phone_bridge.apply, "no-such-plan", "{}", NOW)
    assert bad["ok"] is False


def test_unreadable_thought_does_not_break_prepare(vault):
    (vault / "thoughts" / "2026" / "12" / "2026-12-20_120000_broken.md").write_text("no header", encoding="utf-8")
    assert call(phone_bridge.prepare, "daily", str(vault), TODAY, "")["ok"] is True


def test_weekly_has_no_changes_screen_and_ignores_change_answers(vault):
    out = call(phone_bridge.prepare, "weekly", str(vault), "2026-12-27", "")
    assert out["ok"] is True and out["kind"] == "weekly" and "changes" not in out["screens"]
    assert out["plan"]["held_changes"] == []
    res = call(phone_bridge.apply, out["plan_id"],
               json.dumps({"next_text": "x", "changes": {"checkin_time": "confirm"}}), "2026-12-27T18:10:00+01:00")
    assert res["ok"] is True
    record = (vault / res["record_path"]).read_text(encoding="utf-8")
    assert "device: phone" in record and "checkin_time" not in record


def test_conflict_answers_use_joined_keys(vault):
    out = call(phone_bridge.prepare, "daily", str(vault), TODAY, "")
    answers = phone_bridge.answers_from_json({"conflict": {"n1|thought:o1": ["both", "fits"]}, "next_text": "x"})
    assert answers.conflict == {("n1", "thought:o1"): ("both", "fits")}


def test_is_done_and_settings(vault):
    assert call(phone_bridge.is_done, "daily", str(vault), "2026-12-21")["done"] is True
    assert call(phone_bridge.is_done, "daily", str(vault), TODAY)["done"] is False
    assert call(phone_bridge.is_done, "weekly", str(vault), "2026-12-20")["done"] is True
    s = call(phone_bridge.settings, str(vault))
    assert s["ok"] is True and s["settings"]["checkin_time"] == "18:00"


def test_concrete_step_without_key_returns_text(vault):
    out = call(phone_bridge.prepare, "daily", str(vault), TODAY, "")
    res = call(phone_bridge.concrete_step, out["plan_id"], "book a lesson", None)
    assert res == {"ok": True, "step": "book a lesson"}


def test_labels_match_window_constants(vault):
    out = call(phone_bridge.prepare, "daily", str(vault), TODAY, "")
    labels = out["labels"]
    assert labels["titles"] == TITLES and labels["texts"] == TEXTS
    assert labels["card_options"] == [list(o) for o in CARD_OPTIONS]


def test_setup_logging_is_harmless_off_the_phone():
    import logging
    handlers = list(logging.getLogger().handlers)
    phone_bridge.setup_logging()  # no Chaquopy here: changes nothing
    assert logging.getLogger().handlers == handlers
