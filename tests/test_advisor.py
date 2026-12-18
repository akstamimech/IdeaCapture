import json
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from advisor import (
    Advisor,
    Conflict,
    NotesRead,
    Rating,
    build_conflict_payload,
    build_notes_payload,
    build_weekly_payload,
)
from conftest import TZ
from echoes import PrivacyError
from vault import Thought


def thought(tid, text, private=False, created=None, **meta_extra):
    meta = {"id": tid, "status": "open", **meta_extra}
    if private:
        meta["private"] = True
    created = created or datetime(2026, 12, 15, 12, tzinfo=TZ)
    return Thought(tid, Path(f"/x/{tid}.md"), created, text, meta)


class FakeClient:
    def __init__(self, reply="ok", error=None):
        self.reply, self.error, self.calls = reply, error, []
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.reply)])


def test_every_method_rejects_private_thoughts():
    client = FakeClient()
    a = Advisor("key", client=client)
    p, s = thought("p", "secret", private=True), thought("s", "shared")
    with pytest.raises(PrivacyError):
        a.concretize("step", p, [])
    with pytest.raises(PrivacyError):
        a.concretize("step", s, [p])
    with pytest.raises(PrivacyError):
        a.find_conflicts([p], {}, [])
    with pytest.raises(PrivacyError):
        a.find_conflicts([s], {"s": [p]}, [])
    with pytest.raises(PrivacyError):
        a.direction_line([p], [], [])
    assert client.calls == []


def test_conflict_payload_limits_neighbours_to_five():
    today = [thought("t", "today")]
    neighbours = {"t": [thought(f"n{i}", f"text {i}") for i in range(8)]}
    payload = build_conflict_payload(today, neighbours, [("commitment", "Run the spike")])
    refs = [e["ref"] for e in payload["earlier"]]
    assert refs == ["commitment"] + [f"thought:n{i}" for i in range(5)]
    assert payload["today"] == [{"id": "t", "text": "today"}]


def test_conflict_payload_deduplicates_refs():
    a = thought("a", "x")
    payload = build_conflict_payload([thought("t1", "1"), thought("t2", "2")], {"t1": [a], "t2": [a]},
                                     [("thought:a", "x")])
    assert [e["ref"] for e in payload["earlier"]] == ["thought:a"]


def test_weekly_payload_first_lines_above_50():
    many = [thought(f"t{i}", "first line\nsecond line") for i in range(51)]
    assert all("\n" not in e["text"] for e in build_weekly_payload(many, [], [])["thoughts"])
    few = [thought(f"t{i}", "first line\nsecond line") for i in range(50)]
    assert all("\n" in e["text"] for e in build_weekly_payload(few, [], [])["thoughts"])


def test_find_conflicts_parses_json_and_drops_unknown_refs():
    reply = json.dumps({"conflicts": [
        {"new_id": "n1", "other_ref": "thought:o1", "advice": "Lean new"},
        {"new_id": "n1", "other_ref": "thought:zzz", "advice": "x"},
        {"new_id": "nope", "other_ref": "thought:o1", "advice": "x"},
    ]})
    a = Advisor("key", client=FakeClient(reply))
    out = a.find_conflicts([thought("n1", "Leave the job")], {"n1": [thought("o1", "Stay at the job")]}, [])
    assert out == [Conflict("n1", "thought:o1", "Stay at the job", "Lean new", "Leave the job")]


def test_find_conflicts_accepts_json_in_code_fence():
    reply = '```json\n{"conflicts": [{"new_id": "n1", "other_ref": "commitment", "advice": "A"}]}\n```'
    a = Advisor("key", client=FakeClient(reply))
    out = a.find_conflicts([thought("n1", "x")], {}, [("commitment", "Run the spike")])
    assert out == [Conflict("n1", "commitment", "Run the spike", "A", "x")]


def test_advisor_degrades_on_bad_response():
    for client in (FakeClient(error=RuntimeError("network down")), FakeClient("not json")):
        a = Advisor("key", client=client)
        t = thought("t", "x")
        assert a.find_conflicts([t], {}, [("commitment", "c")]) == []
    broken = Advisor("key", client=FakeClient(error=RuntimeError("down")))
    assert broken.concretize("step", None, []) is None
    assert broken.direction_line([thought("t", "x")], [], []) is None


def test_unavailable_without_key():
    a = Advisor(None)
    assert a.available is False
    assert a.concretize("step", None, []) is None
    assert a.find_conflicts([thought("t", "x")], {}, []) == []
    assert a.direction_line([], [], []) is None


def test_find_conflicts_skips_call_when_nothing_to_compare():
    client = FakeClient('{"conflicts": []}')
    a = Advisor("key", client=client)
    assert a.find_conflicts([], {}, [("commitment", "c")]) == []
    assert a.find_conflicts([thought("t", "x")], {}, []) == []
    assert client.calls == []


def test_models_per_call():
    client = FakeClient('{"conflicts": []}')
    a = Advisor("key", client=client)
    a.concretize("step", None, [])
    a.find_conflicts([thought("t", "x")], {}, [("commitment", "c")])
    a.direction_line([thought("t", "x")], [], [])
    assert [c["model"] for c in client.calls] == ["claude-haiku-5-5", "claude-haiku-5-5", "claude-sonnet-5-5"]
    assert all("No praise" in c["system"] for c in client.calls)
    assert [c["max_tokens"] for c in client.calls] == [300, 800, 120]


def test_real_client_has_short_timeout_and_one_retry(monkeypatch):
    import anthropic
    seen = {}

    class Fake:
        def __init__(self, **kw):
            seen.update(kw)
            self.messages = SimpleNamespace(create=lambda **k: SimpleNamespace(content=[SimpleNamespace(text="ok")]))

    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    assert Advisor("key").concretize("step", None, []) == "ok"
    assert seen == {"api_key": "key", "timeout": 30, "max_retries": 1}


# ---------------------------------------------------------------------------
# Daily read of open notes
# ---------------------------------------------------------------------------

TODAY = date(2026, 12, 15)


def test_notes_payload_caps_at_80_keeping_urgent():
    old = datetime(2026, 10, 1, 9, tzinfo=TZ)
    urgent = [thought(f"u{i}", "urgent", created=old, urgency="soon") for i in range(3)]
    urgent.append(thought("c", "critical", created=old, urgency="critical"))
    rest = [thought(f"r{i:02d}", "x" * 400, created=datetime(2026, 11, 1, 9, tzinfo=TZ) + timedelta(hours=i))
            for i in range(86)]
    payload = build_notes_payload(urgent + rest, {}, None, [], TODAY)
    ids = [e["id"] for e in payload["open"]]
    assert len(ids) == 80
    assert {"u0", "u1", "u2", "c"} <= set(ids)
    newest = sorted(rest, key=lambda t: t.created, reverse=True)[:76]
    assert set(ids) - {"u0", "u1", "u2", "c"} == {t.id for t in newest}
    assert all(len(e["text"]) <= 300 for e in payload["open"])
    entry = next(e for e in payload["open"] if e["id"] == "c")
    assert entry["date"] == "2026-10-01" and entry["days_open"] == 75
    assert entry["urgency"] == "critical" and entry["status"] == "open"
    assert payload["today"] == "2026-12-15"


def test_notes_payload_lists_related_and_directions():
    a = thought("a", "new idea")
    n = thought("n", "old idea", status="let_go")
    payload = build_notes_payload([a], {"a": [n, a]}, "Run the spike", [("week:2026-W50", "Focus on drones")], TODAY)
    assert payload["related"] == [{"ref": "thought:n", "text": "old idea", "status": "let_go"}]
    assert payload["commitment"] == "Run the spike"
    assert payload["directions"] == [{"ref": "week:2026-W50", "text": "Focus on drones"}]


def test_read_notes_rejects_private():
    client = FakeClient("{}")
    a = Advisor("key", client=client)
    p, s = thought("p", "secret", private=True), thought("s", "shared")
    with pytest.raises(PrivacyError):
        a.read_notes([p], {}, None, [], TODAY)
    with pytest.raises(PrivacyError):
        a.read_notes([s], {"s": [p]}, None, [], TODAY)
    assert client.calls == []


def test_read_notes_parses_reply():
    reply = json.dumps({
        "brief": "B",
        "thoughts": [{"id": "n1", "urgency": "soon", "reason": "R", "take": "T"}],
        "groups": [{"ids": ["n1", "n2"], "why": "same errand"}],
        "conflicts": [{"new_id": "n1", "other_ref": "n2", "advice": "Lean a"}],
    })
    a = Advisor("key", client=FakeClient(reply))
    out = a.read_notes([thought("a", "Get a haircut"), thought("b", "Skip haircuts")], {}, None, [], TODAY)
    assert out == NotesRead("B", {"a": Rating("soon", "R", "T")}, [(["a", "b"], "same errand")],
                            [Conflict("a", "thought:b", "Skip haircuts", "Lean a", "Get a haircut")])


def test_read_notes_drops_unknown_ids_and_bad_urgency():
    reply = json.dumps({
        "brief": "B",
        "thoughts": [{"id": "n1", "urgency": "asap", "reason": "R", "take": "T"},
                     {"id": "a", "urgency": "soon", "reason": "", "take": ""},
                     {"id": "n9", "urgency": "soon", "reason": "", "take": ""}],
        "groups": [{"ids": ["n1", "n9"], "why": "x"}, {"ids": ["n1", "n2", "n9"], "why": "y"}],
        "conflicts": [{"new_id": "n9", "other_ref": "n1", "advice": "x"},
                      {"new_id": "n1", "other_ref": "r9", "advice": "x"}],
    })
    a = Advisor("key", client=FakeClient(reply))
    out = a.read_notes([thought("a", "A"), thought("b", "B")], {}, None, [], TODAY)
    assert out.ratings == {"a": Rating("none", "R", "T")}
    assert out.groups == [(["a", "b"], "y")]
    assert out.conflicts == []
    for client in (FakeClient("not json"), FakeClient(error=RuntimeError("down")), FakeClient('["list"]')):
        assert Advisor("key", client=client).read_notes([thought("a", "A")], {}, None, [], TODAY) is None


def test_read_notes_uses_read_model():
    client = FakeClient('{"brief": "", "thoughts": [], "groups": [], "conflicts": []}')
    Advisor("key", client=client).read_notes([thought("a", "A")], {}, None, [], TODAY)
    (call,) = client.calls
    assert call["model"] == "claude-sonnet-5-5"
    assert call["max_tokens"] == 8000
    assert call["timeout"] == 120
    assert "No praise" in call["system"]
    client2 = FakeClient("{}")
    Advisor("key", client=client2, read_model="claude-opus-5-5").read_notes([thought("a", "A")], {}, None, [], TODAY)
    assert client2.calls[0]["model"] == "claude-opus-5-5"


def test_read_notes_skips_call_with_nothing_open():
    client = FakeClient("{}")
    assert Advisor("key", client=client).read_notes([], {}, None, [], TODAY) is None
    assert client.calls == []


def test_read_notes_sends_short_aliases_and_maps_them_back():
    long_ids = [f"{i:08d}-aaaa-bbbb-cccc-{i:012d}" for i in range(80)]
    open_thoughts = [thought(tid, f"note {i}") for i, tid in enumerate(long_ids)]
    old = thought("ffffffff-old0-0000-0000-000000000000", "older note")
    client = FakeClient(json.dumps({
        "brief": "B",
        "thoughts": [{"id": f"n{i + 1}", "urgency": "soon", "reason": "r", "take": "t"} for i in range(80)],
        "groups": [{"ids": ["n1", "n2"], "why": "w"}],
        "conflicts": [{"new_id": "n1", "other_ref": "r1", "advice": "a"}],
    }))
    out = Advisor("key", client=client).read_notes(open_thoughts, {long_ids[0]: [old]}, None, [], TODAY)
    sent = client.calls[0]["messages"][0]["content"]
    assert not any(tid in sent for tid in long_ids) and old.id not in sent
    assert set(out.ratings) == set(long_ids)
    assert out.groups == [([long_ids[0], long_ids[1]], "w")]
    assert out.conflicts == [Conflict(long_ids[0], "thought:" + old.id, "older note", "a", "note 0")]
