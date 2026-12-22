import os
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from conftest import TZ
from echoes import EchoIndex, PrivacyError
from vault import Thought


def vec(*xs):
    v = np.array(xs, dtype="float32")
    return v / np.linalg.norm(v)


class FakeEmbedder:
    def __init__(self, table):
        self.table = table
        self.calls = []

    def embed(self, texts):
        self.calls.append(list(texts))
        return np.stack([self.table[t] for t in texts])


def thought(tid, text, day, private=False):
    meta = {"id": tid, "status": "open"}
    if private:
        meta["private"] = True
    created = datetime(day.year, day.month, day.day, 12, 0, tzinfo=TZ)
    return Thought(tid, Path(f"/x/{tid}.md"), created, text, meta)


D0 = date(2026, 12, 10)
TODAY = date(2026, 12, 15)
TABLE = {
    "dutch": vec(1, 0, 0),
    "dutch again": vec(0.9, 0.436, 0),   # cosine 0.9 with "dutch"
    "half dutch": vec(0.5, 0.866, 0),    # cosine 0.5 with "dutch"
    "drone": vec(0, 0, 1),
    "dutch today": vec(1, 0.01, 0),
}


def test_sync_rejects_private_thought(tmp_path):
    idx = EchoIndex(tmp_path / "i.npz", FakeEmbedder(TABLE))
    with pytest.raises(PrivacyError):
        idx.sync([thought("p", "dutch", D0, private=True)])


def test_nearest_only_returns_earlier_days(tmp_path):
    idx = EchoIndex(tmp_path / "i.npz", FakeEmbedder(TABLE))
    ts = [thought("a", "dutch", D0), thought("b", "half dutch", D0), thought("c", "drone", D0),
          thought("t2", "dutch today", TODAY), thought("t", "dutch again", TODAY)]
    idx.sync(ts)
    out = idx.nearest(ts[-1], k=2, before=TODAY)
    assert [i for i, _ in out] == ["a", "b"]
    assert out[0][1] == pytest.approx(0.9, abs=1e-3)
    assert "t2" not in [i for i, _ in idx.nearest(ts[-1], k=5, before=TODAY)]


def test_echoes_apply_threshold(tmp_path):
    idx = EchoIndex(tmp_path / "i.npz", FakeEmbedder(TABLE))
    # Query "dutch": "dutch again" scores 0.9, "half dutch" 0.5.
    ts = [thought("a", "dutch again", D0), thought("b", "half dutch", D0), thought("t", "dutch", TODAY)]
    idx.sync(ts)
    assert [i for i, _ in idx.echoes(ts[-1], threshold=0.75, before=TODAY)] == ["a"]


def test_sync_embeds_only_new_or_changed(tmp_path):
    emb = FakeEmbedder(TABLE)
    idx = EchoIndex(tmp_path / "i.npz", emb)
    ts = [thought("a", "dutch", D0), thought("b", "drone", D0)]
    idx.sync(ts)
    assert emb.calls == [["dutch", "drone"]]
    idx.sync(ts)
    assert len(emb.calls) == 1
    idx.sync([thought("a", "half dutch", D0), ts[1]])
    assert emb.calls[-1] == ["half dutch"]


def test_sync_drops_vanished_ids(tmp_path):
    idx = EchoIndex(tmp_path / "i.npz", FakeEmbedder(TABLE))
    idx.sync([thought("a", "dutch", D0), thought("b", "dutch again", D0)])
    idx.sync([thought("b", "dutch again", D0)])
    t = thought("t", "dutch today", TODAY)
    idx.sync([thought("b", "dutch again", D0), t])
    assert [i for i, _ in idx.nearest(t, k=5, before=TODAY)] == ["b"]


def test_cache_survives_restart(tmp_path):
    ts = [thought("a", "dutch", D0), thought("t", "dutch again", TODAY)]
    EchoIndex(tmp_path / "i.npz", FakeEmbedder(TABLE)).sync(ts)
    emb = FakeEmbedder(TABLE)
    idx = EchoIndex(tmp_path / "i.npz", emb)
    idx.sync(ts)
    assert emb.calls == []
    assert [i for i, _ in idx.nearest(ts[1], k=5, before=TODAY)] == ["a"]


@pytest.mark.skipif(os.environ.get("RUN_SLOW") != "1", reason="downloads the embedding model; set RUN_SLOW=1")
def test_multilingual_model_matches_across_languages():
    from echoes import FastEmbedder

    e = FastEmbedder()
    texts = ["I want to learn Dutch", "मुझे डच सीखनी है", "Ik wil Nederlands leren", "Fix the drone battery mount"]
    v = e.embed(texts)
    sims = v @ v[0]
    assert sims[1] > sims[3] and sims[2] > sims[3]
    v2 = e.embed(["मुझे डच सीखनी है", "Ik wil Nederlands leren", "Fix the drone battery mount"])
    assert float(v2[0] @ v2[1]) > float(v2[0] @ v2[2])


class BrokenEmbedder:
    def embed(self, texts):
        raise RuntimeError("model download failed")


def test_safe_index_degrades_when_embedder_fails(tmp_path):
    from echoes import SafeIndex

    idx = SafeIndex(EchoIndex(tmp_path / "i.npz", BrokenEmbedder()))
    t = thought("t", "dutch", TODAY)
    idx.sync([thought("a", "dutch again", D0), t])
    assert idx.disabled
    assert idx.nearest(t, 5, TODAY) == [] and idx.echoes(t, 0.75, TODAY) == []


def test_safe_index_still_refuses_private(tmp_path):
    from echoes import SafeIndex

    idx = SafeIndex(EchoIndex(tmp_path / "i.npz", BrokenEmbedder()))
    with pytest.raises(PrivacyError):
        idx.sync([thought("p", "dutch", D0, private=True)])


def test_fast_embedder_keeps_model_in_given_folder(tmp_path, monkeypatch):
    import sys, types
    from echoes import FastEmbedder
    seen = {}

    class FakeTE:
        def __init__(self, name, **kw):
            seen.update(kw, name=name)

        def embed(self, texts):
            return [np.ones(3) for _ in texts]

    monkeypatch.setitem(sys.modules, "fastembed", types.SimpleNamespace(TextEmbedding=FakeTE))
    FastEmbedder(cache_dir=tmp_path / "models").embed(["x"])
    assert seen["cache_dir"] == str(tmp_path / "models") and seen["name"] == FastEmbedder.MODEL


# -- the read-only index the phone uses ---------------------------------------------------------

def _published(tmp_path, ts):
    from echoes import PublishedIndex
    full = EchoIndex(tmp_path / "i.npz", FakeEmbedder(TABLE))
    full.sync(ts)
    return full, PublishedIndex(tmp_path / "i.npz")


def test_published_index_matches_full_index_for_known(tmp_path):
    ts = [thought("a", "dutch", D0), thought("b", "half dutch", D0), thought("c", "drone", D0),
          thought("t", "dutch again", TODAY)]
    full, pub = _published(tmp_path, ts)
    assert pub.known(ts[-1])
    assert pub.nearest(ts[-1], 3, TODAY) == full.nearest(ts[-1], 3, TODAY)
    assert pub.echoes(ts[-1], 0.75, TODAY) == full.echoes(ts[-1], 0.75, TODAY)
    pub.sync(ts + [thought("new", "brand new", TODAY)])  # a no-op: never embeds
    assert pub.ids == full.ids


def test_published_index_unknown_thought_has_no_matches_and_known_false(tmp_path):
    ts = [thought("a", "dutch", D0), thought("t", "dutch again", TODAY)]
    _, pub = _published(tmp_path, ts)
    new = thought("n", "dutch today", TODAY)
    edited = thought("t", "dutch again, but edited", TODAY)
    assert not pub.known(new) and pub.nearest(new, 5, TODAY) == [] and pub.echoes(new, 0.1, TODAY) == []
    assert not pub.known(edited) and pub.echoes(edited, 0.1, TODAY) == []


def test_published_index_missing_file_knows_nothing(tmp_path):
    from echoes import PublishedIndex
    pub = PublishedIndex(tmp_path / "nothing.npz")
    t = thought("a", "dutch", D0)
    assert not pub.known(t) and pub.echoes(t, 0.1, TODAY) == []


def test_safe_index_over_published_refuses_personal(tmp_path):
    from echoes import SafeIndex
    _, pub = _published(tmp_path, [thought("a", "dutch", D0)])
    safe = SafeIndex(pub)
    with pytest.raises(PrivacyError):
        safe.echoes(thought("p", "dutch", TODAY, private=True), 0.1, TODAY)
    assert safe.known(thought("a", "dutch", D0)) is True
    assert safe.known(thought("z", "nope", D0)) is False


def test_safe_index_known_defaults_to_true_for_full_index(tmp_path):
    from echoes import SafeIndex
    safe = SafeIndex(EchoIndex(tmp_path / "i.npz", FakeEmbedder(TABLE)))
    assert safe.known(thought("a", "dutch", D0)) is True
