"""Claude's part of the check-in: a few short language tasks, with bounded context.

Every method refuses personal thoughts (PrivacyError) before anything is sent, and every
method fails soft: no key, no network or a bad reply gives None or [] instead of an error.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date

from echoes import PrivacyError, guard_private  # noqa: F401  (re-exported for callers)
from vault import Thought

MAX_NEIGHBOURS = 5
MAX_FULL_WEEK = 50
MAX_OPEN = 80     # open thoughts sent in the daily read
MAX_CHARS = 300   # each cut to this many characters
READ_MAX_TOKENS = 8000  # about 60 tokens per rated note with short ids, plus brief and groups
READ_TIMEOUT = 120      # seconds; a long reply takes longer than the client's default 30
URGENCIES = ("critical", "soon", "someday", "none")
URGENT = ("critical", "soon")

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


@dataclass
class Rating:
    urgency: str
    reason: str
    take: str


@dataclass
class NotesRead:
    brief: str
    ratings: dict[str, Rating]
    groups: list[tuple[list[str], str]]
    conflicts: list[Conflict]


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


def _cut(text: str) -> str:
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS - 1] + "…"


def _last_decision(t: Thought) -> str | None:
    if t.meta.get("later_until"):
        return f"later until {t.meta['later_until']}"
    return None


def build_notes_payload(open_thoughts: list[Thought], related: dict[str, list[Thought]],
                        commitment: str | None, directions: list[tuple[str, str]],
                        today: date) -> dict:
    urgent = [t for t in open_thoughts if t.meta.get("urgency") in URGENT]
    others = sorted((t for t in open_thoughts if t.meta.get("urgency") not in URGENT),
                    key=lambda t: t.created, reverse=True)
    chosen = (urgent + others)[:MAX_OPEN]
    open_ids = {t.id for t in chosen}
    rel: list[dict] = []
    seen: set[str] = set()
    for t in chosen:
        for n in related.get(t.id, [])[:MAX_NEIGHBOURS]:
            if n.id in open_ids or n.id in seen:
                continue
            seen.add(n.id)
            rel.append({"ref": f"thought:{n.id}", "text": _cut(n.text), "status": n.status})
    return {
        "today": today.isoformat(),
        "open": [
            {"id": t.id, "text": _cut(t.text), "date": t.day.isoformat(),
             "days_open": (today - t.day).days, "status": t.status,
             "urgency": t.meta.get("urgency"), "last_decision": _last_decision(t)}
            for t in chosen
        ],
        "related": rel,
        "commitment": commitment,
        "directions": [{"ref": ref, "text": text} for ref, text in directions],
    }


READ_PROMPT = (
    "Below are one person's open notes (ideas, plans and tasks they wrote down), some earlier "
    "notes related to the newest ones, their current one next thing and their recent direction "
    "lines. Read them like a sharp friend who knows their life.\n"
    "1. brief: 2 to 4 sentences on what they have been thinking about lately, naming the notes.\n"
    "2. thoughts: for every open note, an urgency: critical (real cost within days if not "
    "done), soon (should be done within a week or two), someday, or none (not a task); a "
    "one-line reason for that urgency; and a one-line take that thinks about the note: what it "
    "would take, what it depends on, or what question it leaves open.\n"
    "3. groups: notes that could be acted on together, with one line on why.\n"
    "4. conflicts: open notes that point the opposite way from an earlier note, the next thing "
    "or a direction, with one or two sentences on which way to lean and why.\n"
    "Use the ids and refs exactly as given (n1, r1, week:…, commitment). Keep each reason and take "
    "to one short line.\n"
    "Reply with JSON only: {\"brief\": \"...\", \"thoughts\": [{\"id\": \"...\", "
    "\"urgency\": \"...\", \"reason\": \"...\", \"take\": \"...\"}], \"groups\": "
    "[{\"ids\": [\"...\"], \"why\": \"...\"}], \"conflicts\": [{\"new_id\": \"...\", "
    "\"other_ref\": \"n…, r… or a direction ref\", \"advice\": \"...\"}]}"
)


def _parse_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


def _as_items(value) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


# ---------------------------------------------------------------------------
# The client wrapper
# ---------------------------------------------------------------------------

class Advisor:
    def __init__(self, api_key: str | None, daily_model: str = "claude-haiku-5-5",
                 weekly_model: str = "claude-sonnet-5-5", client=None,
                 read_model: str = "claude-sonnet-5-5"):
        self.api_key = api_key or None
        self.daily_model = daily_model
        self.weekly_model = weekly_model
        self.read_model = read_model
        self._client = client

    @property
    def available(self) -> bool:
        return self._client is not None or self.api_key is not None

    def _get_client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(api_key=self.api_key, timeout=30, max_retries=1)
        return self._client

    def _ask(self, model: str, max_tokens: int, prompt: str, timeout: float | None = None) -> str | None:
        if not self.available:
            return None
        try:
            extra = {"timeout": timeout} if timeout is not None else {}
            reply = self._get_client().messages.create(
                model=model, max_tokens=max_tokens, system=SYSTEM,
                messages=[{"role": "user", "content": prompt}], **extra,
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

    def read_notes(self, open_thoughts: list[Thought], related: dict[str, list[Thought]],
                   commitment: str | None, directions: list[tuple[str, str]],
                   today: date) -> NotesRead | None:
        """One read of all open shared notes. None when Claude can't be reached or replies badly."""
        guard_private(list(open_thoughts) + [n for ns in related.values() for n in ns])
        if not open_thoughts:
            return None
        payload = build_notes_payload(open_thoughts, related, commitment, directions, today)
        # Short aliases instead of 36-character ids: they make up much of the reply otherwise.
        alias = {e["id"]: f"n{i}" for i, e in enumerate(payload["open"], 1)}
        rel_alias = {e["ref"]: f"r{i}" for i, e in enumerate(payload["related"], 1)}
        sent = dict(payload, open=[dict(e, id=alias[e["id"]]) for e in payload["open"]],
                    related=[dict(e, ref=rel_alias[e["ref"]]) for e in payload["related"]])
        back = {a: i for i, a in alias.items()}
        back_ref = {a: f"thought:{tid}" for tid, a in alias.items()}
        back_ref.update({a: ref for ref, a in rel_alias.items()})
        reply = self._ask(self.read_model, READ_MAX_TOKENS,
                          READ_PROMPT + "\n\n" + json.dumps(sent, ensure_ascii=False, default=str),
                          timeout=READ_TIMEOUT)
        if reply is None:
            return None
        try:
            data = _parse_json(reply)
            if not isinstance(data, dict):
                raise ValueError("reply is not an object")
        except ValueError:
            logging.warning("Unparseable notes reply: %r", reply[:200])
            return None
        by_id = {t.id: t for t in open_thoughts if t.id in {e["id"] for e in payload["open"]}}
        refs = {f"thought:{i}": t.text for i, t in by_id.items()}
        for ns in related.values():
            refs.update({f"thought:{n.id}": n.text for n in ns})
        refs.update(dict(directions))

        def real_id(value) -> str:
            return back.get(str(value), "")

        def real_ref(value) -> str:
            return back_ref.get(str(value), str(value))

        ratings: dict[str, Rating] = {}
        for item in _as_items(data.get("thoughts")):
            tid = real_id(item.get("id", ""))
            if tid in by_id:
                urgency = str(item.get("urgency", "")).strip().lower()
                ratings[tid] = Rating(urgency if urgency in URGENCIES else "none",
                                      str(item.get("reason", "") or "").strip(),
                                      str(item.get("take", "") or "").strip())
        groups: list[tuple[list[str], str]] = []
        for item in _as_items(data.get("groups")):
            raw = item.get("ids") if isinstance(item.get("ids"), list) else []
            ids = list(dict.fromkeys(real_id(i) for i in raw if real_id(i) in by_id))
            if len(ids) >= 2:
                groups.append((ids, str(item.get("why", "") or "").strip()))
        conflicts: list[Conflict] = []
        for item in _as_items(data.get("conflicts")):
            new_id, ref = real_id(item.get("new_id", "")), real_ref(item.get("other_ref", ""))
            if new_id in by_id and ref in refs and ref != f"thought:{new_id}":
                conflicts.append(Conflict(new_id, ref, refs[ref], str(item.get("advice", "") or "").strip(),
                                          by_id[new_id].text))
        return NotesRead(str(data.get("brief", "") or "").strip(), ratings, groups, conflicts)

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
