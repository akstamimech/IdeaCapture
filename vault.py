"""The Idea Vault file format: one Markdown file per thought, YAML header, plain-text body.

Shared thoughts live in thoughts/YYYY/MM/, personal ones in personal/thoughts/YYYY/MM/.
Nothing in this module mixes the two: callers ask for one or the other.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import shutil
import socket
import time
import unicodedata
import uuid
import wave
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterator

import yaml

APP_VERSION = "0.3.0"
SCHEMA_VERSION = 2
SAMPLE_RATE = 16000
STATUSES = ("open", "started", "done", "let_go")
RETRY_DELAY = 0.5  # seconds between tries when OneDrive has a file locked

SHARED_DIR = "thoughts"
SHARED_AUDIO_DIR = "audio"
PERSONAL_DIR = "personal/thoughts"
PERSONAL_AUDIO_DIR = "personal/audio"

VAULT_README = """# Idea Vault

Every thought captured with Idea Capture lives here as one Markdown file.

## Folders

- `thoughts/YYYY/MM/` holds one `.md` file per shared thought, named
  `YYYY-MM-DD_HHMMSS_first-few-words.md`; `audio/YYYY/MM/` holds voice recordings.
- `personal/thoughts/` and `personal/audio/` hold thoughts marked personal. Idea Capture
  never sends these to Claude. They still sync with OneDrive.
- `checkins/daily/` and `checkins/weekly/` hold the record of each check-in.
- `vault.json` records the schema version of this vault.
- `.app/` is written by the desktop app for the phone app: `schedule.json` (check-in times and
  models, never the API key) and `echo_index.npz` (numbers for spotting ideas that come back,
  shared thoughts only, no text). `.app/conflicts/` keeps OneDrive conflict copies after they
  were merged. Safe to delete; the desktop app writes it again.

## Thought file format

Each file starts with a YAML header between `---` lines, then the thought as plain text.
Key fields: `id`, `created` (local time with offset), `created_utc`, `device`, `source`
(`text` or `voice`), `status` (`open`, `started`, `done`, `let_go`), `status_changed`,
`echo_of`, `conflicts_with`, `supersedes`, `conflict_note`, `private` (personal only),
`schema`. Voice thoughts add `audio`, `audio_seconds`, `transcriber`, `language`,
`edited_after_transcription` and, when edited, `raw_transcript`.

The files open as-is in Obsidian and any text editor.
"""


@dataclass
class Thought:
    id: str
    path: Path
    created: datetime
    text: str
    meta: dict

    @property
    def status(self) -> str:
        return self.meta.get("status") or "open"

    @property
    def private(self) -> bool:
        return bool(self.meta.get("private"))

    @property
    def day(self) -> date:
        return self.created.date()


# ---------------------------------------------------------------------------
# Vault folders
# ---------------------------------------------------------------------------

def ensure_vault(root: Path) -> None:
    for sub in (SHARED_DIR, SHARED_AUDIO_DIR, PERSONAL_DIR, PERSONAL_AUDIO_DIR,
                "checkins/daily", "checkins/weekly"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text(VAULT_README, encoding="utf-8")
    meta_path = root / "vault.json"
    meta = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
    if meta.get("schema_version") != SCHEMA_VERSION:
        meta.setdefault("created", datetime.now().astimezone().isoformat(timespec="seconds"))
        meta["schema_version"] = SCHEMA_VERSION
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Reading and writing files
# ---------------------------------------------------------------------------

def slugify(text: str, max_words: int = 6, max_len: int = 48) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", ascii_text.lower())[:max_words]
    slug = "-".join(words)[:max_len].strip("-")
    return slug or "idea"


def write_wav(path: Path, audio) -> None:
    import numpy as np

    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())


def write_atomic(path: Path, content: str) -> None:
    """Write via a temporary file so OneDrive never syncs a half-written file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(RETRY_DELAY)


def dump_document(meta: dict, body: str) -> str:
    header = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, default_flow_style=None)
    return f"---\n{header}---\n\n{body.strip()}\n"


def parse_document(raw: str) -> tuple[dict, str]:
    raw = raw.replace("\r\n", "\n")
    if not raw.startswith("---\n"):
        raise ValueError("missing header")
    end = raw.find("\n---\n", 3)
    if end == -1:
        raise ValueError("unterminated header")
    try:
        meta = yaml.safe_load(raw[4:end + 1])
    except yaml.YAMLError as exc:
        raise ValueError(f"bad header: {exc}") from exc
    if not isinstance(meta, dict):
        raise ValueError("header is not a mapping")
    return meta, raw[end + 5:].strip()


def _parse_created(value) -> datetime:
    if isinstance(value, datetime):
        created = value
    else:
        created = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return created if created.tzinfo else created.astimezone()


def load_thought(path: Path) -> Thought:
    meta, body = parse_document(path.read_text(encoding="utf-8"))
    if not meta.get("id") or not meta.get("created"):
        raise ValueError(f"{path.name}: missing id or created")
    return Thought(str(meta["id"]), path, _parse_created(meta["created"]), body, meta)


def log_name(path: Path) -> str:
    """How a thought file appears in the log: personal ones are never named (principle 5)."""
    return "a personal thought file" if "personal" in Path(path).parts else str(path)


def iter_thoughts(root: Path, *, private: bool = False) -> Iterator[Thought]:
    """Shared thoughts, or with private=True personal ones; never both. Oldest first."""
    base = root / (PERSONAL_DIR if private else SHARED_DIR)
    by_id: dict[str, tuple[float, Thought]] = {}
    for path in sorted(base.rglob("*.md")):
        try:
            t = load_thought(path)
            mtime = path.stat().st_mtime
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            logging.warning("Skipping unreadable thought %s: %s", log_name(path),
                            type(exc).__name__ if private else exc)
            continue
        if not private and t.private:
            # Moved into thoughts/ by hand but still marked personal: never treat it as shared.
            logging.warning("Skipping a file marked personal but stored with shared thoughts")
            continue
        if t.id in by_id:
            # A OneDrive conflict copy: same thought twice. Keep the newest version.
            keep, drop = (t, by_id[t.id][1]) if mtime > by_id[t.id][0] else (by_id[t.id][1], t)
            logging.warning("Duplicate thought id %s: using %s, ignoring %s", t.id,
                            log_name(keep.path), log_name(drop.path))
            if keep is t:
                by_id[t.id] = (mtime, t)
            continue
        by_id[t.id] = (mtime, t)
    yield from sorted((t for _, t in by_id.values()), key=lambda t: t.created)


CONFLICTS_DIR = ".app/conflicts"


def _canonical(paths: list[Path]) -> Path:
    """The original of a set of OneDrive copies: the name the others extend, else the oldest."""
    shortest = min(paths, key=lambda p: (len(p.name), p.stat().st_mtime))
    if all(p.stem.startswith(shortest.stem) for p in paths):
        return shortest
    return min(paths, key=lambda p: p.stat().st_mtime)


def fold_conflict_copies(root: Path) -> int:
    """Merge OneDrive conflict copies of the same thought into one file.

    Fields present in one copy only are kept; differing values and the text come from the
    newest file. The merged result goes to the original file name; the copies move to
    `.app/conflicts/` (never deleted). Returns how many copies were folded."""
    folded = 0
    for base_dir in (root / SHARED_DIR, root / PERSONAL_DIR):
        groups: dict[str, list[tuple[Path, dict, str]]] = {}
        for path in sorted(base_dir.rglob("*.md")):
            try:
                meta, body = parse_document(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            if meta.get("id"):
                groups.setdefault(str(meta["id"]), []).append((path, meta, body))
        for items in groups.values():
            if len(items) < 2:
                continue
            items.sort(key=lambda item: item[0].stat().st_mtime)  # oldest first, newest last
            meta: dict = {}
            for _, m, _ in items:
                meta.update(m)  # newer files win on differing values
            body = items[-1][2]
            target = _canonical([p for p, _, _ in items])
            write_atomic(target, dump_document(meta, body))
            for path, _, _ in items:
                if path == target:
                    continue
                dest = root / CONFLICTS_DIR / path.relative_to(root)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, dest)
                folded += 1
    if folded:
        logging.info("Merged %d OneDrive conflict copies of thoughts", folded)
    return folded


def find_thought(root: Path, thought_id: str) -> Thought | None:
    for t in iter_thoughts(root):
        if t.id == thought_id:
            return t
    return None


# ---------------------------------------------------------------------------
# Saving and changing thoughts
# ---------------------------------------------------------------------------

def save_thought(
    root: Path,
    text: str,
    *,
    source: str = "text",
    private: bool = False,
    audio=None,
    transcript: str | None = None,
    language: str | None = None,
    model: str | None = None,
    keep_audio: bool = True,
    now: datetime | None = None,
) -> Path:
    now = now or datetime.now().astimezone()
    text = text.strip()
    rel_dir = Path(f"{now:%Y}") / f"{now:%m}"
    thought_dir = root / (PERSONAL_DIR if private else SHARED_DIR) / rel_dir
    thought_dir.mkdir(parents=True, exist_ok=True)

    stem = f"{now:%Y-%m-%d_%H%M%S}_{slugify(text)}"
    path = thought_dir / f"{stem}.md"
    n = 2
    while path.exists():
        path = thought_dir / f"{stem}-{n}.md"
        n += 1

    meta: dict = {
        "id": str(uuid.uuid4()),
        "created": now.isoformat(timespec="seconds"),
        "created_utc": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timezone": now.tzname(),
        "device": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "source": source,
        "status": "open",
    }
    if private:
        meta["private"] = True

    if source == "voice":
        audio_rel = None
        seconds = None
        if audio is not None:
            seconds = round(len(audio) / SAMPLE_RATE, 1)
            if keep_audio:
                audio_dir = root / (PERSONAL_AUDIO_DIR if private else SHARED_AUDIO_DIR) / rel_dir
                audio_dir.mkdir(parents=True, exist_ok=True)
                audio_path = audio_dir / f"{path.stem}.wav"
                write_wav(audio_path, audio)
                audio_rel = audio_path.relative_to(root).as_posix()
        edited = transcript is not None and transcript.strip() != text
        meta.update({
            "audio": audio_rel,
            "audio_seconds": seconds,
            "transcriber": f"faster-whisper {model}" if model else None,
            "language": language,
            "edited_after_transcription": edited,
        })
        if edited:
            meta["raw_transcript"] = (transcript or "").strip()

    meta["tags"] = []
    meta["app"] = f"idea-capture {APP_VERSION}"
    meta["schema"] = SCHEMA_VERSION
    write_atomic(path, dump_document(meta, text))
    return path


def update_thought(thought: Thought, *, today: date, **fields) -> Thought:
    if "status" in fields and fields["status"] not in STATUSES:
        raise ValueError(f"Unknown status: {fields['status']!r}")
    meta = dict(thought.meta)
    meta.update(fields)
    if "status" in fields:
        meta["status_changed"] = today.isoformat()
    meta["schema"] = SCHEMA_VERSION
    write_atomic(thought.path, dump_document(meta, thought.text))
    return Thought(thought.id, thought.path, thought.created, thought.text, meta)


def share_thought(root: Path, thought: Thought) -> Thought:
    """Move a personal thought (and its audio) into the shared folders."""
    rel = thought.path.relative_to(root / PERSONAL_DIR)
    new_path = root / SHARED_DIR / rel
    new_path.parent.mkdir(parents=True, exist_ok=True)
    meta = dict(thought.meta)
    meta.pop("private", None)
    old_audio = meta.get("audio")
    if old_audio:
        src = root / old_audio
        audio_rel = Path(old_audio).relative_to(PERSONAL_AUDIO_DIR)
        dst = root / SHARED_AUDIO_DIR / audio_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.exists():
            shutil.move(str(src), str(dst))
        meta["audio"] = dst.relative_to(root).as_posix()
    meta["schema"] = SCHEMA_VERSION
    write_atomic(new_path, dump_document(meta, thought.text))
    thought.path.unlink()
    return Thought(thought.id, new_path, thought.created, thought.text, meta)
