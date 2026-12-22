"""A tiny Claude Messages client on the standard library, for the phone.

The `anthropic` package doesn't install reliably on Android, so the phone uses this instead.
It offers the one call `advisor.Advisor` makes, `client.messages.create(...)`, and returns an
object shaped like the SDK's reply (`.content[i].text`). Like the SDK set up in advisor.py, it
retries once on rate limits, server errors and timeouts, and raises on anything else; Advisor
turns raised errors into "Claude couldn't be reached".
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from types import SimpleNamespace

URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
RETRY_STATUSES = {408, 409, 429, 500, 502, 503, 504, 529}


class _Messages:
    def __init__(self, client: "HttpClient"):
        self._client = client

    def create(self, *, model: str, max_tokens: int, system: str, messages: list[dict],
               timeout: float | None = None):
        body = json.dumps({"model": model, "max_tokens": max_tokens, "system": system,
                           "messages": messages}).encode("utf-8")
        wait = self._client.timeout if timeout is None else timeout
        for attempt in (1, 2):
            request = urllib.request.Request(URL, data=body, method="POST", headers={
                "x-api-key": self._client.api_key,
                "anthropic-version": API_VERSION,
                "content-type": "application/json",
            })
            try:
                opener = self._client.opener or urllib.request.urlopen
                with opener(request, timeout=wait) as response:
                    data = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as e:
                if attempt == 2 or e.code not in RETRY_STATUSES:
                    raise
            except (TimeoutError, socket.timeout, urllib.error.URLError):
                if attempt == 2:
                    raise
        blocks = [SimpleNamespace(type=b.get("type"), text=b.get("text", "")) for b in data.get("content", [])]
        return SimpleNamespace(content=blocks)


class HttpClient:
    def __init__(self, api_key: str, timeout: float = 30, opener=None):
        self.api_key = api_key
        self.timeout = timeout
        self.opener = opener
        self.messages = _Messages(self)

    def __repr__(self) -> str:  # never show the key, even in a traceback's locals
        return "HttpClient(api_key=***)"
