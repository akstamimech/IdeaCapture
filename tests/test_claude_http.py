import io
import json
import logging
import urllib.error
from datetime import date, datetime
from pathlib import Path

import pytest

from advisor import Advisor
from claude_http import HttpClient
from conftest import TZ
from echoes import PrivacyError
from vault import Thought

KEY = "sk-ant-test-secret-1234"


class FakeOpener:
    """Stands in for urllib.request.urlopen: records requests, replays responses or errors."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes) or [{"content": [{"type": "text", "text": "hi"}]}]
        self.calls = []

    def __call__(self, request, timeout=None):
        self.calls.append((request, timeout))
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return io.BytesIO(json.dumps(outcome).encode("utf-8"))


def http_error(code):
    return urllib.error.HTTPError("https://api.anthropic.com/v1/messages", code, "err", {}, io.BytesIO(b"{}"))


def ask(client, **kw):
    args = dict(model="claude-haiku-5-5", max_tokens=50, system="sys",
                messages=[{"role": "user", "content": "hello"}])
    args.update(kw)
    return client.messages.create(**args)


def test_create_posts_messages_request():
    opener = FakeOpener()
    reply = ask(HttpClient(KEY, opener=opener))
    request, _ = opener.calls[0]
    assert request.full_url == "https://api.anthropic.com/v1/messages"
    assert request.get_method() == "POST"
    headers = {k.lower(): v for k, v in request.header_items()}
    assert headers["x-api-key"] == KEY
    assert headers["anthropic-version"] == "2023-06-01"
    assert headers["content-type"] == "application/json"
    body = json.loads(request.data.decode("utf-8"))
    assert body == {"model": "claude-haiku-5-5", "max_tokens": 50, "system": "sys",
                    "messages": [{"role": "user", "content": "hello"}]}
    assert reply.content[0].text == "hi"


def test_timeout_argument_is_used():
    opener = FakeOpener()
    client = HttpClient(KEY, opener=opener)
    ask(client)
    ask(client, timeout=120)
    assert [t for _, t in opener.calls] == [30, 120]


def test_retries_once_then_raises():
    opener = FakeOpener(http_error(503), http_error(503))
    with pytest.raises(urllib.error.HTTPError):
        ask(HttpClient(KEY, opener=opener))
    assert len(opener.calls) == 2


def test_retry_succeeds_after_one_failure():
    opener = FakeOpener(http_error(429), {"content": [{"type": "text", "text": "ok"}]})
    assert ask(HttpClient(KEY, opener=opener)).content[0].text == "ok"
    assert len(opener.calls) == 2


def test_client_error_is_not_retried():
    opener = FakeOpener(http_error(400))
    with pytest.raises(urllib.error.HTTPError):
        ask(HttpClient(KEY, opener=opener))
    assert len(opener.calls) == 1


def test_advisor_with_http_client_refuses_personal():
    opener = FakeOpener()
    personal = Thought("p1", Path("/x/p1.md"), datetime(2026, 12, 15, 12, tzinfo=TZ), "a private note",
                       {"id": "p1", "status": "open", "private": True})
    advisor = Advisor(KEY, client=HttpClient(KEY, opener=opener))
    with pytest.raises(PrivacyError):
        advisor.read_notes([personal], {}, None, [], date(2026, 12, 15))
    assert opener.calls == []


def test_key_never_logged(caplog):
    caplog.set_level(logging.DEBUG)
    advisor = Advisor(KEY, client=HttpClient(KEY, opener=FakeOpener(http_error(401))))
    assert advisor.concretize("book a lesson", None, []) is None
    assert caplog.records, "expected the failure to be logged"
    assert KEY not in caplog.text
