"""Check the knowledge base and build its vectors ahead of time: python -m maintbot.ingest"""

import logging
from collections import Counter

from .config import Config
from .embedder import Embedder
from .knowledge import load_knowledge
from .retrieval import Retriever


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = Config.from_env()
    documents = load_knowledge(config.knowledge_dir)
    Retriever(documents, Embedder(config.model_dir), config.cache_dir)
    counts = Counter(d.kind for d in documents)
    print(f"Indexed {counts['fault']} fault records and {counts['manual']} manual extracts.")


if __name__ == "__main__":
    main()
