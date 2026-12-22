"""The vault's `.app/` folder: what the laptop shares with the phone.

- `.app/schedule.json`: the laptop's check-in settings after `guard.py`, so the phone reminds you
  at the same times and uses the same models. Only the keys below; never the API key.
- `.app/echo_index.npz`: the laptop's echo index (ids, hashes and vectors of shared thoughts; no
  text), so the phone can spot ideas that come back without the embedding model.

The phone only reads these. Both are safe to delete; the laptop writes them again.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

from vault import write_atomic

APP_DIR = ".app"
SETTINGS_FILE = "schedule.json"
ECHO_FILE = "echo_index.npz"

SETTING_KEYS = ("checkin_time", "checkin_days", "weekly_day", "echo_threshold",
                "daily_model", "weekly_model", "read_model")
# The laptop's shipped defaults for these (idea_capture.DEFAULT_CONFIG; a test keeps them equal).
DEFAULTS = {
    "checkin_time": "18:00",
    "checkin_days": ["mon", "tue", "wed", "thu", "fri"],
    "weekly_day": "sun",
    "echo_threshold": 0.75,
    "daily_model": "claude-haiku-5-5",
    "weekly_model": "claude-sonnet-5-5",
    "read_model": "claude-sonnet-5-5",
}


def _settings_path(root: Path) -> Path:
    return Path(root) / APP_DIR / SETTINGS_FILE


def _read_raw(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logging.warning("Shared settings file unreadable; using defaults")
        return None


def write_settings(root: Path, cfg: dict) -> bool:
    """Write the check-in settings for the phone. False (and nothing written) if unchanged."""
    path = _settings_path(root)
    values = {k: cfg.get(k, DEFAULTS[k]) for k in SETTING_KEYS}
    old = _read_raw(path)
    if old is not None and {k: old.get(k) for k in SETTING_KEYS} == values:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps({**values, "written": datetime.now().astimezone().isoformat()}, indent=2))
    return True


def read_settings(root: Path) -> dict:
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    data = _read_raw(_settings_path(root))
    if data:
        out.update({k: data[k] for k in SETTING_KEYS if k in data})
    return out


def publish_echo_index(root: Path, src: Path) -> None:
    """Copy the laptop's echo index into the vault if it changed (atomically)."""
    src = Path(src)
    if not src.exists():
        return
    target = Path(root) / APP_DIR / ECHO_FILE
    data = src.read_bytes()  # compared byte for byte: filecmp caches by size and time
    if target.exists() and target.read_bytes() == data:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)
