"""Echo index: embeddings of shared thoughts, cached locally, for finding related earlier ideas.

Personal thoughts are refused outright: the index (and anything built on it) never sees them.
"""
from __future__ import annotations

import hashlib
import logging
import os
from datetime import date
from pathlib import Path
from typing import Iterable, Protocol

import numpy as np

from vault import Thought


class PrivacyError(Exception):
    """A personal thought was about to be indexed or sent to Claude."""


def guard_private(thoughts: Iterable[Thought]) -> list[Thought]:
    items = list(thoughts)
    for t in items:
        if t.private:
            raise PrivacyError(f"personal thought {t.id} must never be indexed or sent to Claude")
    return items


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> np.ndarray: ...


class FastEmbedder:
    """Multilingual sentence embeddings on CPU via fastembed (ONNX, no PyTorch)."""

    MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    def __init__(self, cache_dir: Path | None = None):
        self.cache_dir = cache_dir
        self._model = None

    def embed(self, texts: list[str]) -> np.ndarray:
        if self._model is None:
            from fastembed import TextEmbedding

            kwargs = {"cache_dir": str(self.cache_dir)} if self.cache_dir else {}
            self._model = TextEmbedding(self.MODEL, **kwargs)
            logging.info("Embedding model %s loaded", self.MODEL)
        vectors = np.array(list(self._model.embed(list(texts))), dtype="float32")
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.where(norms == 0, 1, norms)


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


class EchoIndex:
    def __init__(self, cache_path: Path, embedder: Embedder):
        self.cache_path = Path(cache_path)
        self.embedder = embedder
        self.ids: list[str] = []
        self.hashes: list[str] = []
        self.days: list[str] = []
        self.vectors = np.zeros((0, 0), dtype="float32")
        self._load()

    # -- cache ----------------------------------------------------------------
    def _load(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            with np.load(self.cache_path, allow_pickle=False) as data:
                self.ids = [str(x) for x in data["ids"]]
                self.hashes = [str(x) for x in data["hashes"]]
                self.days = [str(x) for x in data["days"]]
                self.vectors = data["vectors"].astype("float32")
        except Exception:
            logging.exception("Echo index cache unreadable, rebuilding")
            self.ids, self.hashes, self.days = [], [], []
            self.vectors = np.zeros((0, 0), dtype="float32")

    def _save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_name(self.cache_path.name + ".tmp")
        with open(tmp, "wb") as fh:
            np.savez(fh, ids=np.array(self.ids, dtype=str), hashes=np.array(self.hashes, dtype=str),
                     days=np.array(self.days, dtype=str), vectors=self.vectors)
        os.replace(tmp, self.cache_path)

    # -- public ---------------------------------------------------------------
    def sync(self, thoughts: Iterable[Thought]) -> None:
        items = guard_private(thoughts)
        known = {i: n for n, i in enumerate(self.ids)}
        ids, hashes, days, rows, to_embed = [], [], [], [], []
        for t in items:
            h = _hash(t.text)
            n = known.get(t.id)
            ids.append(t.id)
            hashes.append(h)
            days.append(t.day.isoformat())
            if n is not None and self.hashes[n] == h:
                rows.append(self.vectors[n])
            else:
                rows.append(None)
                to_embed.append((len(rows) - 1, t.text))
        if to_embed:
            fresh = self.embedder.embed([text for _, text in to_embed])
            for (pos, _), v in zip(to_embed, fresh):
                rows[pos] = v
        changed = bool(to_embed) or ids != self.ids
        self.ids, self.hashes, self.days = ids, hashes, days
        self.vectors = np.stack(rows).astype("float32") if rows else np.zeros((0, 0), dtype="float32")
        if changed:
            self._save()

    def nearest(self, thought: Thought, k: int, before: date) -> list[tuple[str, float]]:
        guard_private([thought])
        if thought.id not in self.ids or not self.ids:
            return []
        q = self.vectors[self.ids.index(thought.id)]
        cutoff = before.isoformat()
        scores = self.vectors @ q
        candidates = [(self.ids[n], float(scores[n])) for n in range(len(self.ids))
                      if self.days[n] < cutoff and self.ids[n] != thought.id]
        candidates.sort(key=lambda x: x[1], reverse=True)
        return candidates[:k]

    def echoes(self, thought: Thought, threshold: float, before: date) -> list[tuple[str, float]]:
        return [(i, s) for i, s in self.nearest(thought, 5, before) if s >= threshold]


class PublishedIndex(EchoIndex):
    """The laptop's echo index as published in the vault (`.app/echo_index.npz`), read-only.

    Used on the phone, which has no embedding model: thoughts the laptop has indexed (same id,
    same text) get the same matches as on the laptop; anything else gets none, and `known` says
    so, so the laptop can run the echo check later."""

    def __init__(self, path: Path):
        super().__init__(path, embedder=None)

    def _save(self) -> None:  # never writes
        pass

    def known(self, thought: Thought) -> bool:
        if thought.id not in self.ids:
            return False
        return self.hashes[self.ids.index(thought.id)] == _hash(thought.text)

    def sync(self, thoughts: Iterable[Thought]) -> None:
        guard_private(thoughts)

    def nearest(self, thought: Thought, k: int, before: date) -> list[tuple[str, float]]:
        guard_private([thought])
        if not self.known(thought):
            return []
        return super().nearest(thought, k, before)


class SafeIndex:
    """Wraps an EchoIndex so a failing model (offline first run, broken cache) never stops a
    check-in: it switches itself off and finds no echoes. Privacy errors still propagate."""

    def __init__(self, index: EchoIndex):
        self.index = index
        self.disabled = False

    def sync(self, thoughts: Iterable[Thought]) -> None:
        items = guard_private(thoughts)
        if self.disabled:
            return
        try:
            self.index.sync(items)
        except PrivacyError:
            raise
        except Exception:
            logging.exception("Echo index unavailable; continuing without echoes")
            self.disabled = True

    def known(self, thought: Thought) -> bool:
        """False when the wrapped index can't check this thought (see PublishedIndex)."""
        check = getattr(self.index, "known", None)
        return True if check is None else bool(check(thought))

    def nearest(self, thought: Thought, k: int, before: date) -> list[tuple[str, float]]:
        guard_private([thought])
        return [] if self.disabled else self.index.nearest(thought, k, before)

    def echoes(self, thought: Thought, threshold: float, before: date) -> list[tuple[str, float]]:
        guard_private([thought])
        return [] if self.disabled else self.index.echoes(thought, threshold, before)
