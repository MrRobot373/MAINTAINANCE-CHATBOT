"""Hybrid retrieval: dense embeddings and BM25, merged with reciprocal rank fusion."""

import hashlib
import logging
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .embedder import Embedder
from .knowledge import Document

log = logging.getLogger(__name__)

RRF_K = 60
CANDIDATES = 20
# Below this cosine similarity a document is treated as unrelated to the question.
# Tuned on evals/retrieval.json: see `python -m evals.run`.
MIN_SIMILARITY = 0.22

STOPWORDS = frozenset(
    """a an and are as at be but by can do does for from has have how i in is it its my not of on or
    so that the then there this to was what when where which while why will with you your""".split()
)


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [re.sub(r"(ing|ed|s)$", "", w) if len(w) > 4 else w for w in words if w not in STOPWORDS]


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self._docs = [Counter(tokenize(t)) for t in texts]
        lengths = [sum(d.values()) for d in self._docs]
        average = sum(lengths) / len(lengths) or 1
        self._norms = [k1 * (1 - b + b * n / average) for n in lengths]
        self._k1 = k1
        seen_in = Counter(term for d in self._docs for term in d)
        total = len(texts)
        self._idf = {t: math.log(1 + (total - n + 0.5) / (n + 0.5)) for t, n in seen_in.items()}

    def scores(self, query: str) -> np.ndarray:
        terms = set(tokenize(query)) & self._idf.keys()
        return np.array(
            [
                sum(self._idf[t] * d[t] * (self._k1 + 1) / (d[t] + norm) for t in terms if t in d)
                for d, norm in zip(self._docs, self._norms, strict=True)
            ]
        )


@dataclass(frozen=True)
class Hit:
    document: Document
    similarity: float


class Retriever:
    def __init__(self, documents: list[Document], embedder: Embedder, cache_dir: Path | None = None):
        if not documents:
            raise ValueError("The knowledge base is empty")
        self.documents = documents
        self._embedder = embedder
        self._bm25 = BM25([d.search_text for d in documents])
        self._vectors = self._load_or_embed(cache_dir)

    def _load_or_embed(self, cache_dir: Path | None) -> np.ndarray:
        """Reuse saved vectors when the indexed text has not changed."""
        texts = [d.search_text for d in self.documents]
        if cache_dir is None:
            return self._embedder.encode(texts)
        digest = hashlib.sha256("\x00".join(texts).encode()).hexdigest()[:16]
        path = cache_dir / f"vectors-{digest}.npy"
        try:
            return np.load(path, allow_pickle=False)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, EOFError) as error:
            log.warning("Ignoring unreadable vector cache: %s", error)
        log.info("Embedding %d documents", len(texts))
        vectors = self._embedder.encode(texts)
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(f".{os.getpid()}.tmp")
            with partial.open("wb") as file:
                np.save(file, vectors)
            os.replace(partial, path)
        except OSError as error:  # read-only filesystem: carry on from memory
            log.warning("Could not cache vectors: %s", error)
        return vectors

    def search(self, queries: list[str], k: int) -> list[Hit]:
        """Best documents for any of the queries, dropping unrelated ones."""
        fused = np.zeros(len(self.documents))
        best = np.full(len(self.documents), -1.0)
        for query, vector in zip(queries, self._embedder.encode(queries), strict=True):
            dense = self._vectors @ vector
            best = np.maximum(best, dense)
            lexical = self._bm25.scores(query)
            for scores in (dense, lexical):
                for rank, i in enumerate(np.argsort(-scores, kind="stable")[:CANDIDATES]):
                    if scores[i] > 0:
                        fused[i] += 1 / (RRF_K + rank + 1)
        order = [i for i in np.argsort(-fused, kind="stable") if fused[i] > 0 and best[i] >= MIN_SIMILARITY]
        return [Hit(self.documents[i], float(best[i])) for i in order[:k]]
