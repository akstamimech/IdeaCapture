"""Checks that thought files written by the Android app load in the desktop app unchanged.

Usage: python tests/check_android_samples.py <vault folder with the Android test samples>
Run by CI after the Android unit tests write their samples.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vault import iter_thoughts  # noqa: E402


def main(root: Path) -> None:
    shared = {t.id: t for t in iter_thoughts(root)}
    personal = {t.id: t for t in iter_thoughts(root, private=True)}
    assert set(shared) == {"sample-text", "sample-hindi", "sample-voice"}, sorted(shared)
    assert set(personal) == {"sample-private"}, sorted(personal)
    assert shared["sample-text"].text == "Plain idea from the phone"
    assert shared["sample-hindi"].text == "ड्रोन को पकड़ने वाला खेल"
    voice = shared["sample-voice"]
    assert voice.text == 'Edited "voice"\nsecond line'
    assert voice.meta["source"] == "voice" and voice.meta["raw_transcript"] == "raw"
    assert voice.meta["edited_after_transcription"] is True and voice.meta["language"] == "hi-IN"
    for t in list(shared.values()) + list(personal.values()):
        assert t.status == "open" and t.meta["schema"] == 2 and t.meta["device"] == "OnePlus 15R"
        assert t.created.utcoffset() is not None and t.day.isoformat() == "2026-12-16"
    assert personal["sample-private"].private and not any(t.private for t in shared.values())
    print(f"OK: {len(shared) + len(personal)} Android thought files load in the desktop app")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
