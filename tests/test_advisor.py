import json
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from advisor import (
    Advisor,
    Conflict,
    build_conflict_payload,
    build_weekly_payload,
)
from conftest import TZ
from echoes import PrivacyError
from vault import Thought


def thought(tid, text, private=False):
    meta = {"id": tid, "status": "open"}
    if private:
        meta["private"] = True
    return Thought(tid, Path(f"/x/{tid}.md"), datetime(2026, 12, 15, 12, tzinfo=TZ), text, meta)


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
