"""Hybrid retrieval: dense embeddings and BM25, merged with reciprocal rank fusion."""

import math
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np

from .embedder import Embedder
from .knowledge import Document

RRF_K = 60
CANDIDATES = 20
MAX_FAULTS = 3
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
    """Searches one vehicle's documents. Rows of `vectors` match `documents`."""

    def __init__(self, documents: list[Document], vectors: np.ndarray, embedder: Embedder):
        self.documents = documents
        self._vectors = vectors
        self._embedder = embedder
        self._bm25 = BM25([d.search_text for d in documents]) if documents else None

    def search(self, queries: list[str], k: int) -> list[Hit]:
        """Best documents for any of the queries, dropping unrelated ones."""
        if not self.documents:
            return []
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
        # Short fault records tend to outrank manual pages, so cap them when both match.
        if any(self.documents[i].kind == "manual" for i in order):
            faults = [i for i in order if self.documents[i].kind == "fault"][MAX_FAULTS:]
            order = [i for i in order if i not in set(faults)]
        return [Hit(self.documents[i], float(best[i])) for i in order[:k]]
