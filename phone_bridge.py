"""The phone's way into the check-in: the only Python the Android app calls.

Every function takes and returns JSON text and never raises: on any error it returns
{"ok": false, "error": "<kind of error>"} and logs without thought text. The check-in itself is
the same code the laptop runs (checkin_flow, cards, advisor, checkins, vault, echoes); this
file only translates. Plans are kept here between prepare and apply, like the laptop keeps
them in its window.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import traceback
import uuid
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path

from advisor import Advisor
from app_files import ECHO_FILE, APP_DIR, read_settings
from checkin_flow import (
    Answers,
    DailyPlan,
    WeeklyPlan,
    apply_daily,
    apply_weekly,
    concrete_step as _concrete_step,
    prepare_daily,
    prepare_weekly,
)
from checkin_labels import (
    CARD_OPTIONS,
    CHANGE_OPTIONS,
    ECHO_OPTIONS,
    PERSONAL_OPTIONS,
    RESULT_OPTIONS,
    STALLED_OPTIONS,
    TEXTS,
    TITLES,
    UNSHOWN_OPTIONS,
    URGENCY_WORDS,
    screen_names,
)
from checkins import daily_path, is_done as _is_done, weekly_path
from claude_http import HttpClient
from echoes import PublishedIndex, SafeIndex

MAX_PLANS = 4
SKIP_DIRS = {APP_DIR, "audio"}  # never part of what the phone uploads after a check-in
_plans: "OrderedDict[str, dict]" = OrderedDict()


# -- helpers -----------------------------------------------------------------------------------

def _ok(**fields) -> str:
    return json.dumps({"ok": True, **fields}, ensure_ascii=False)


def _fail(name: str, exc: BaseException) -> str:
    # Messages can carry file names or note text; log the kind of error and where, never the message.
    logging.error("Phone bridge %s failed: %s\n%s", name, type(exc).__name__,
                  "".join(traceback.format_tb(exc.__traceback__)))
    return json.dumps({"ok": False, "error": type(exc).__name__})


def _guarded(fn):
    def wrapper(*args):
        try:
            return fn(*args)
        except Exception as exc:  # noqa: BLE001 - the phone must never see a Python exception
            return _fail(fn.__name__, exc)
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


def _thought(t) -> dict | None:
    if t is None:
        return None
    return {"id": t.id, "text": t.text, "created": t.created.isoformat(), "day": t.day.isoformat(),
            "status": t.status, "personal": bool(t.private)}


def _commitment(c) -> dict | None:
    if c is None:
        return None
    return {"text": c.text, "step": c.step, "thought_id": c.thought_id, "set_on": c.set_on.isoformat()}


def _conflict(c) -> dict:
    return {"new_id": c.new_id, "other_ref": c.other_ref, "other_text": c.other_text,
            "advice": c.advice, "new_text": c.new_text}


def _echo_item(item) -> dict:
    return {"thought": _thought(item.thought),
            "matches": [{"thought": _thought(m), "let_go_on": item.let_go_dates.get(m.id)} for m, _ in item.matches]}


def _card(c) -> dict:
    return {"thought": _thought(c.thought), "urgency": c.urgency, "reason": c.reason, "take": c.take,
            "related": [{"thought": _thought(t), "why": why} for t, why in c.related],
            "conflicts": [_conflict(x) for x in c.conflicts],
            "together": [_thought(t) for t in c.together], "together_why": c.together_why}


def _existing(rec) -> dict | None:
    if rec is None:
        return None
    return {"yesterday": rec.yesterday, "next": _commitment(rec.next), "decisions": rec.decisions}


def _plan_json(plan, weekly: bool) -> dict:
    out = {"for_date": plan.for_date.isoformat(), "commitment": _commitment(plan.commitment),
           "candidates": [_thought(t) for t in plan.candidates],
           "personal": [_thought(t) for t in plan.personal],
           "existing": _existing(plan.existing), "held_changes": []}
    if weekly:
        out.update(week=plan.week, direction=plan.direction, stalled=[_thought(t) for t in plan.stalled],
                   circling=[_echo_item(i) for i in plan.circling], deferred=[_conflict(c) for c in plan.deferred],
                   unshown=[_thought(t) for t in plan.unshown])
    else:
        out.update(brief=plan.brief, cards=[_card(c) for c in plan.cards],
                   echoes=[_echo_item(i) for i in plan.echoes],
                   commitment_thought=_thought(plan.commitment_thought))
    return out


def _labels() -> dict:
    as_lists = lambda opts: [list(o) for o in opts]  # noqa: E731
    return {"titles": TITLES, "texts": TEXTS, "urgency_words": URGENCY_WORDS,
            "card_options": as_lists(CARD_OPTIONS), "result_options": as_lists(RESULT_OPTIONS),
            "stalled_options": as_lists(STALLED_OPTIONS), "echo_options": as_lists(ECHO_OPTIONS),
            "unshown_options": as_lists(UNSHOWN_OPTIONS), "personal_options": as_lists(PERSONAL_OPTIONS),
            "change_options": as_lists(CHANGE_OPTIONS)}


def answers_from_json(d: dict) -> Answers:
    def strings(key) -> dict:
        return {str(k): str(v) for k, v in (d.get(key) or {}).items()}

    conflict = {}
    for key, value in (d.get("conflict") or {}).items():
        new_id, _, other_ref = str(key).partition("|")
        decision, note = (list(value) + ["", ""])[:2] if isinstance(value, (list, tuple)) else (value, "")
        conflict[(new_id, other_ref)] = (str(decision), str(note or ""))
    return Answers(result=d.get("result") or None, note=str(d.get("note") or ""),
                   idea_done=bool(d.get("idea_done")), next_text=str(d.get("next_text") or ""),
                   next_step=str(d.get("next_step") or d.get("next_text") or ""),
                   next_thought_id=d.get("next_thought_id") or None,
                   echo=strings("echo"), conflict=conflict, stalled=strings("stalled"),
                   personal=strings("personal"), changes={},  # held settings changes are the laptop's
                   cards=strings("cards"), unshown=strings("unshown"))


def _snapshot(root: Path) -> dict[str, str]:
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        dirnames[:] = [n for n in dirnames if not (rel_dir == Path(".") and n in SKIP_DIRS)
                       and not (rel_dir == Path("personal") and n == "audio")]
        for name in filenames:
            if name.endswith(".tmp"):
                continue
            path = Path(dirpath) / name
            out[(rel_dir / name).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


# -- the bridge ----------------------------------------------------------------------------------

@_guarded
def prepare(kind: str, vault_dir: str, today: str, api_key: str) -> str:
    """Prepare today's daily check-in or weekly review from the vault copy on the phone."""
    root = Path(vault_dir)
    if not (root / "vault.json").exists():
        raise FileNotFoundError("vault copy missing")
    weekly = kind == "weekly"
    settings = read_settings(root)
    key = (api_key or "").strip() or None
    advisor = Advisor(key, settings["daily_model"], settings["weekly_model"],
                      client=HttpClient(key) if key else None, read_model=settings["read_model"])
    index = SafeIndex(PublishedIndex(root / APP_DIR / ECHO_FILE))
    try:
        threshold = float(settings["echo_threshold"])
    except (TypeError, ValueError):
        threshold = 0.75
    day = date.fromisoformat(today)
    plan = (prepare_weekly if weekly else prepare_daily)(root, day, index, advisor, threshold)
    plan.held_changes = []
    plan_id = uuid.uuid4().hex
    _plans[plan_id] = {"plan": plan, "weekly": weekly, "root": root, "advisor": advisor}
    while len(_plans) > MAX_PLANS:
        _plans.popitem(last=False)
    return _ok(plan_id=plan_id, kind="weekly" if weekly else "daily",
               screens=screen_names(plan, weekly), plan=_plan_json(plan, weekly), labels=_labels())


@_guarded
def apply(plan_id: str, answers_json: str, now: str) -> str:
    """Save the answers into the vault copy; list what changed, for upload."""
    held = _plans.get(plan_id)
    if held is None:
        raise KeyError("unknown plan")
    root, plan = held["root"], held["plan"]
    answers = answers_from_json(json.loads(answers_json or "{}"))
    before = _snapshot(root)
    when = datetime.fromisoformat(now)
    if held["weekly"]:
        apply_weekly(root, plan, answers, when, device="phone")
        record = weekly_path(root, plan.week)
    else:
        apply_daily(root, plan, answers, when, device="phone")
        record = daily_path(root, plan.for_date)
    after = _snapshot(root)
    changed = sorted(p for p, h in after.items() if before.get(p) != h)
    deleted = sorted(p for p in before if p not in after)
    return _ok(record_path=record.relative_to(root).as_posix(), changed=changed, deleted=deleted)


@_guarded
def concrete_step(plan_id: str, text: str, thought_id: str | None) -> str:
    held = _plans.get(plan_id)
    if held is None:
        raise KeyError("unknown plan")
    return _ok(step=_concrete_step(held["advisor"], held["root"], text, thought_id or None))


@_guarded
def is_done(kind: str, vault_dir: str, today: str) -> str:
    return _ok(done=_is_done(Path(vault_dir), "weekly" if kind == "weekly" else "daily", date.fromisoformat(today)))


@_guarded
def settings(vault_dir: str) -> str:
    return _ok(settings=read_settings(Path(vault_dir)))


def setup_logging() -> None:
    """On the phone: send Python's log to Android's log under the IdeaCapture tag."""
    try:
        from java import jclass  # Chaquopy
    except ImportError:
        return
    log = jclass("android.util.Log")

    class AndroidHandler(logging.Handler):
        def emit(self, record):
            try:
                msg = self.format(record)
                if record.levelno >= logging.ERROR:
                    log.e("IdeaCapture", msg)
                elif record.levelno >= logging.WARNING:
                    log.w("IdeaCapture", msg)
                else:
                    log.i("IdeaCapture", msg)
            except Exception:  # noqa: BLE001 - logging must never break the check-in
                pass

    root = logging.getLogger()
    root.handlers[:] = [AndroidHandler()]
    root.setLevel(logging.INFO)
