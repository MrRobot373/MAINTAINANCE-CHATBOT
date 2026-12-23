"""Measure retrieval quality: python -m evals.run"""

import json
from pathlib import Path

from maintbot.config import Config
from maintbot.embedder import Embedder
from maintbot.knowledge import fault_document, load_faults
from maintbot.retrieval import Retriever

CASES = Path(__file__).with_name("retrieval.json")


def evaluate(retriever: Retriever, k: int) -> dict:
    top1 = topk = related = rejected = unrelated = 0
    misses = []
    for case in json.loads(CASES.read_text(encoding="utf-8")):
        hits = retriever.search([case["q"]], k)
        found = [f"{h.document.fields.get('system')}/{h.document.fields.get('part')}" for h in hits]
        summary = [f"{name} {h.similarity:.2f}" for name, h in zip(found, hits, strict=True)]
        if case["expect"]:
            related += 1
            top1 += found[:1] != [] and found[0] in case["expect"]
            ok = any(name in case["expect"] for name in found)
            topk += ok
            if not ok or found[0] not in case["expect"]:
                misses.append((case["q"], summary))
        else:
            unrelated += 1
            rejected += not found
            if found:
                misses.append((case["q"], summary))
    return {
        "hit@1": top1 / related,
        f"hit@{k}": topk / related,
        "off-topic rejected": rejected / unrelated,
        "misses": misses,
    }


def bundled_retriever(config: Config) -> Retriever:
    """The fault records that ship with the app, without a database."""
    embedder = Embedder(config.model_dir)
    documents = [fault_document(n, r) for n, r in enumerate(load_faults(config.seed_dir / "faults.json"), 1)]
    return Retriever(documents, embedder.encode([d.search_text for d in documents]), embedder)


if __name__ == "__main__":
    config = Config()
    result = evaluate(bundled_retriever(config), config.top_k)
    for question, found in result.pop("misses"):
        print(f"  not first: {question!r} -> {found}")
    for name, value in result.items():
        print(f"{name}: {value:.0%}")
