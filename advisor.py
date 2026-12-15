"""Claude's part of the check-in: three short language tasks, with bounded context.

Every method refuses personal thoughts (PrivacyError) before anything is sent, and every
method fails soft: no key, no network or a bad reply gives None or [] instead of an error.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from echoes import PrivacyError, guard_private  # noqa: F401  (re-exported for callers)
from vault import Thought

MAX_NEIGHBOURS = 5
MAX_FULL_WEEK = 50

SYSTEM = (
    "You help one person act on their own ideas. Be plain and direct. No praise, no "
    "encouragement, no motivational language, no counting of ideas. Keep answers short."
)


@dataclass
class Conflict:
    new_id: str
    other_ref: str
    other_text: str
    advice: str
    new_text: str = ""


# ---------------------------------------------------------------------------
# Payloads (pure, so their limits can be tested)
# ---------------------------------------------------------------------------

def build_step_prompt(step: str, linked: Thought | None, echoes: list[Thought]) -> str:
    parts = [
        "Turn this next step into one concrete first action that can be done in under 30 "
        "minutes: either a ready-to-run prompt for an AI agent or a specific task. At most "
        "4 lines. Reply with the action only.",
        f"Next step: {step}",
    ]
    if linked is not None:
        parts.append(f"The idea it belongs to: {linked.text}")
    for e in echoes[:MAX_NEIGHBOURS]:
        parts.append(f"A related earlier idea: {e.text}")
    return "\n\n".join(parts)


def build_conflict_payload(today: list[Thought], neighbours: dict[str, list[Thought]],
                           directions: list[tuple[str, str]]) -> dict:
    earlier: list[dict] = []
    seen: set[str] = set()

    def add(ref: str, text: str) -> None:
        if ref not in seen:
            seen.add(ref)
            earlier.append({"ref": ref, "text": text})

    for ref, text in directions:
        add(ref, text)
    for t in today:
        for n in neighbours.get(t.id, [])[:MAX_NEIGHBOURS]:
            add(f"thought:{n.id}", n.text)
    return {"today": [{"id": t.id, "text": t.text} for t in today], "earlier": earlier}


def _record_summary(rec) -> dict:
    out = {"date": rec.for_date.isoformat()}
    if getattr(rec, "yesterday", None):
        out["result"] = rec.yesterday.get("result")
    if getattr(rec, "next", None):
        out["next"] = rec.next.step or rec.next.text
    if getattr(rec, "decisions", None):
        out["decisions"] = [d.get("decision") for d in rec.decisions]
    return out


def build_weekly_payload(thoughts: list[Thought], records: list,
                         direction_lines: list[tuple[str, str]]) -> dict:
    trim = len(thoughts) > MAX_FULL_WEEK
    return {
        "thoughts": [
            {"id": t.id, "status": t.status, "text": t.text.splitlines()[0] if trim and t.text else t.text}
            for t in thoughts
        ],
        "checkins": [_record_summary(r) for r in records],
        "recent_directions": [{"week": w, "line": line} for w, line in direction_lines],
    }


def _parse_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


# ---------------------------------------------------------------------------
# The client wrapper
# ---------------------------------------------------------------------------

class Advisor:
    def __init__(self, api_key: str | None, daily_model: str = "claude-haiku-5-5",
                 weekly_model: str = "claude-sonnet-5-5", client=None):
        self.api_key = api_key or None
        self.daily_model = daily_model
        self.weekly_model = weekly_model
        self._client = client

    @property
    def available(self) -> bool:
        return self._client is not None or self.api_key is not None

    def _get_client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(api_key=self.api_key, timeout=30, max_retries=1)
        return self._client

    def _ask(self, model: str, max_tokens: int, prompt: str) -> str | None:
        if not self.available:
            return None
        try:
            reply = self._get_client().messages.create(
                model=model, max_tokens=max_tokens, system=SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(getattr(b, "text", "") for b in reply.content).strip()
            return text or None
        except Exception:
            logging.exception("Claude call failed")
            return None

    def concretize(self, step: str, linked: Thought | None, echoes: list[Thought]) -> str | None:
        guard_private(([linked] if linked else []) + list(echoes))
        return self._ask(self.daily_model, 300, build_step_prompt(step, linked, echoes))

    def find_conflicts(self, today: list[Thought], neighbours: dict[str, list[Thought]],
                       directions: list[tuple[str, str]]) -> list[Conflict]:
        guard_private(list(today) + [n for ns in neighbours.values() for n in ns])
        payload = build_conflict_payload(today, neighbours, directions)
        if not payload["today"] or not payload["earlier"]:
            return []
        prompt = (
            "Below are ideas from today and earlier items (earlier ideas, current "
            "commitments and recent direction lines). Find each today idea that points the "
            "opposite way from an earlier item, not ones that merely differ. For each, give one "
            "or two sentences on which way to lean and why, or how both could hold. Reply with "
            'JSON only: {"conflicts": [{"new_id": "...", "other_ref": "...", "advice": "..."}]}. '
            'Use {"conflicts": []} when there are none.\n\n'
            + json.dumps(payload, ensure_ascii=False)
        )
        reply = self._ask(self.daily_model, 800, prompt)
        if reply is None:
            return []
        try:
            items = _parse_json(reply).get("conflicts") or []
        except (ValueError, AttributeError):
            logging.warning("Unparseable conflicts reply: %r", reply[:200])
            return []
        today_text = {t["id"]: t["text"] for t in payload["today"]}
        earlier = {e["ref"]: e["text"] for e in payload["earlier"]}
        out = []
        for item in items:
            if not isinstance(item, dict):
                continue
            new_id, ref = str(item.get("new_id", "")), str(item.get("other_ref", ""))
            if new_id in today_text and ref in earlier:
                out.append(Conflict(new_id, ref, earlier[ref], str(item.get("advice", "")).strip(),
                                    today_text[new_id]))
        return out

    def direction_line(self, thoughts: list[Thought], records: list,
                       direction_lines: list[tuple[str, str]]) -> str | None:
        guard_private(thoughts)
        payload = build_weekly_payload(thoughts, records, direction_lines)
        prompt = (
            "Here is one person's week: their ideas with status, their check-ins and their "
            "recent direction lines. In one sentence, say whether this week's ideas feed the "
            "recent direction or pull in new ones. Reply with the sentence only.\n\n"
            + json.dumps(payload, ensure_ascii=False)
        )
        return self._ask(self.weekly_model, 120, prompt)
