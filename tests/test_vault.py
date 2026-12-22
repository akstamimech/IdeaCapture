from datetime import date

import numpy as np
import pytest
import yaml

from vault import (
    find_thought,
    iter_thoughts,
    load_thought,
    save_thought,
    share_thought,
    slugify,
    update_thought,
)


def test_save_shared_thought_has_schema2_header(vault, now):
    t = load_thought(save_thought(vault, "Drone tag idea", now=now))
    assert t.path.parent == vault / "thoughts" / "2026" / "12"
    assert t.status == "open" and not t.private
    assert t.meta["schema"] == 2 and t.text == "Drone tag idea"


def test_save_private_goes_to_personal(vault, now):
    t = load_thought(save_thought(vault, "secret", private=True, now=now))
    assert t.path.parent == vault / "personal" / "thoughts" / "2026" / "12"
    assert t.private and t.meta["private"] is True


def test_iter_thoughts_never_mixes_shared_and_personal(vault, now):
    save_thought(vault, "shared", now=now)
    save_thought(vault, "mine", private=True, now=now)
    assert [t.text for t in iter_thoughts(vault)] == ["shared"]
    assert [t.text for t in iter_thoughts(vault, private=True)] == ["mine"]


def test_schema1_file_loads_as_open(vault):
    p = vault / "thoughts" / "2026" / "12" / "2026-12-15_224233_old.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        '---\nid: "abc"\ncreated: "2026-12-15T22:42:33+01:00"\nsource: "text"\ntags: []\nschema: 1\n---\n\nOld idea\n',
        encoding="utf-8",
    )
    t = load_thought(p)
    assert (t.id, t.status, t.private, t.text) == ("abc", "open", False, "Old idea")
    assert t.day == date(2026, 12, 15)


def test_update_status_sets_status_changed(vault, now):
    t = load_thought(save_thought(vault, "x", now=now))
    t2 = update_thought(t, today=date(2026, 12, 16), status="started")
    assert load_thought(t.path).meta["status_changed"] == "2026-12-16"
    assert t2.status == "started"


def test_update_rejects_unknown_status(vault, now):
    t = load_thought(save_thought(vault, "x", now=now))
    with pytest.raises(ValueError):
        update_thought(t, today=now.date(), status="maybe")


def test_share_moves_file_and_audio_and_drops_private(vault, now):
    audio = np.zeros(16000, dtype="float32")
    t = load_thought(
        save_thought(vault, "mine", private=True, source="voice", audio=audio, model="small", now=now)
    )
    assert t.meta["audio"].startswith("personal/audio/")
    s = share_thought(vault, t)
    assert not t.path.exists() and s.path.parent == vault / "thoughts" / "2026" / "12"
    assert "private" not in s.meta and (vault / s.meta["audio"]).exists()
    assert s.meta["audio"].startswith("audio/")
    assert not (vault / t.meta["audio"]).exists()


def test_iter_thoughts_skips_malformed_files(vault, now):
    save_thought(vault, "good", now=now)
    d = vault / "thoughts" / "2026" / "12"
    (d / "empty.md").write_text("", encoding="utf-8")
    (d / "broken.md").write_text("---\nid: [unclosed\n---\n\nx", encoding="utf-8")
    assert [t.text for t in iter_thoughts(vault)] == ["good"]


def test_hindi_thought_round_trip(vault, now):
    text = "ड्रोन को पकड़ने वाला खेल"
    p = save_thought(vault, text, now=now)
    assert p.name.endswith("_idea.md")
    t = update_thought(load_thought(p), today=now.date(), status="started")
    assert load_thought(p).text == text and t.status == "started"


def test_slugify():
    assert slugify("Drone tag, but with LED trails & café vibes: what if?!") == "drone-tag-but-with-led-trails"
    assert slugify("!!!") == "idea"


def test_filename_collision_gets_suffix(vault, now):
    p1 = save_thought(vault, "Same words", now=now)
    p2 = save_thought(vault, "Same words", now=now)
    assert p1 != p2 and p2.stem.endswith("-2")


def test_voice_thought_records_raw_transcript_when_edited(vault, now):
    audio = np.zeros(32000, dtype="float32")
    t = load_thought(
        save_thought(vault, "Edited text", source="voice", audio=audio, transcript="Raw text",
                     language="en", model="small", now=now)
    )
    assert t.meta["edited_after_transcription"] is True
    assert t.meta["raw_transcript"] == "Raw text"
    assert t.meta["audio_seconds"] == 2.0 and (vault / t.meta["audio"]).exists()


def test_header_is_valid_yaml_and_ids_found(vault, now):
    p = save_thought(vault, "Find me", now=now)
    header = p.read_text(encoding="utf-8").split("---\n")[1]
    meta = yaml.safe_load(header)
    assert find_thought(vault, meta["id"]).text == "Find me"
    assert find_thought(vault, "missing") is None


def test_onedrive_conflict_copy_is_loaded_once(vault, now):
    import os, shutil, time as _t
    p = save_thought(vault, "Duplicate me", now=now)
    copy = p.with_name(p.stem + "-DESKTOP-ABC.md")
    shutil.copy(p, copy)
    later = _t.time() + 10
    os.utime(copy, (later, later))
    found = [t for t in iter_thoughts(vault) if t.text == "Duplicate me"]
    assert len(found) == 1 and found[0].path == copy  # the newest version wins


def test_shared_scan_skips_file_still_marked_private(vault, now):
    import shutil
    p = save_thought(vault, "dragged across by hand", private=True, now=now)
    dest = vault / "thoughts" / "2026" / "12" / p.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(p), str(dest))
    assert [t.text for t in iter_thoughts(vault)] == []


def test_write_atomic_retries_when_file_is_locked(tmp_path, monkeypatch):
    import os
    import vault as v
    calls = {"n": 0}
    real = os.replace

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("locked by OneDrive")
        return real(a, b)

    monkeypatch.setattr(v.os, "replace", flaky)
    monkeypatch.setattr(v, "RETRY_DELAY", 0)
    target = tmp_path / "x.md"
    v.write_atomic(target, "hello")
    assert target.read_text(encoding="utf-8") == "hello" and calls["n"] == 3


def test_logs_never_name_personal_thoughts(vault, now, caplog):
    import logging
    import shutil
    caplog.set_level(logging.INFO)
    d = vault / "personal" / "thoughts" / "2026" / "12"
    d.mkdir(parents=True, exist_ok=True)
    (d / "2026-12-16_010000_secret-words-here.md").write_text("", encoding="utf-8")  # unreadable
    p = save_thought(vault, "other secret words", private=True, now=now)
    shutil.copy(p, p.with_name(p.stem + "-DESKTOP.md"))  # duplicate id
    list(iter_thoughts(vault, private=True))
    moved = save_thought(vault, "hidden personal words", private=True, now=now)
    dest = vault / "thoughts" / "2026" / "12" / moved.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(moved), str(dest))  # marked personal, but in the shared folder
    list(iter_thoughts(vault))
    assert caplog.records, "expected warnings to be logged"
    for word in ("secret", "other-secret", "hidden", "personal-words"):
        assert word not in caplog.text


# -- OneDrive conflict copies -------------------------------------------------------------------

def _copy_with(path, suffix, mtime, **fields):
    from vault import dump_document, parse_document
    import os
    meta, body = parse_document(path.read_text(encoding="utf-8"))
    meta.update(fields)
    copy = path.with_name(path.stem + suffix + ".md")
    copy.write_text(dump_document(meta, body), encoding="utf-8")
    os.utime(copy, (mtime, mtime))
    return copy


def test_fold_conflict_copies_merges_fields_newer_wins(vault, now):
    import os
    from vault import fold_conflict_copies, load_thought
    p = save_thought(vault, "learn dutch", now=now)
    original = _copy_with(p, "", 1000, later_until="2026-12-29", status="open")  # rewrites p itself
    os.utime(p, (1000, 1000))
    copy = _copy_with(p, "-DESKTOP-ABC", 2000, status="done")
    meta_before = load_thought(copy).meta
    assert "later_until" in meta_before  # the copy started from the same file
    from vault import dump_document, parse_document
    m, body = parse_document(copy.read_text(encoding="utf-8"))
    m.pop("later_until")
    copy.write_text(dump_document(m, body), encoding="utf-8")
    os.utime(copy, (2000, 2000))
    assert fold_conflict_copies(vault) == 1
    ts = list(iter_thoughts(vault))
    assert len(ts) == 1 and ts[0].path == p
    assert ts[0].status == "done" and ts[0].meta["later_until"] == "2026-12-29"
    assert not copy.exists()
    moved = vault / ".app" / "conflicts" / copy.relative_to(vault)
    assert moved.exists()
    assert fold_conflict_copies(vault) == 0


def test_fold_conflict_copies_personal_stays_personal_and_logs_no_words(vault, now, caplog):
    import logging
    from vault import fold_conflict_copies
    caplog.set_level(logging.INFO)
    p = save_thought(vault, "secret plan words", private=True, now=now)
    import time
    _copy_with(p, "-PHONE", time.time() + 100, status="let_go")  # the newer copy
    assert fold_conflict_copies(vault) == 1
    ts = list(iter_thoughts(vault, private=True))
    assert len(ts) == 1 and ts[0].status == "let_go" and "personal" in ts[0].path.parts
    assert list(iter_thoughts(vault)) == []
    assert "secret" not in caplog.text and "plan-words" not in caplog.text
