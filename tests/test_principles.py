"""Pins the principles. If one of these fails, read AGENTS.md before changing anything."""
from pathlib import Path

import guard
import scheduler

ROOT = Path(__file__).resolve().parents[1]


def test_principles_and_agent_rules_exist():
    principles = (ROOT / "PRINCIPLES.md").read_text(encoding="utf-8")
    for phrase in ("check-in is forced", "Exactly one next thing", "get a decision",
                   "Conflicts with your direction", "never reach Claude", "No praise, streaks"):
        assert phrase in principles
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "Do not make it in this session" in agents and "14 days" in agents
    for pointer in ("CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"):
        assert "AGENTS.md" in (ROOT / pointer).read_text(encoding="utf-8")


def test_cooling_off_is_not_loosened():
    assert guard.COOLING_OFF.days >= 14
    assert guard.CONFIRMATIONS_NEEDED >= 2
    assert set(guard.GUARDED) >= {"checkin_time", "checkin_days", "echo_threshold"}
    assert guard.ECHO_THRESHOLD_LIMIT <= 0.85


def test_snooze_is_once_for_an_hour():
    assert scheduler.SNOOZE.total_seconds() <= 3600
