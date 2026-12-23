import json

import numpy as np
import pytest

from evals.run import evaluate
from maintbot.embedder import Embedder
from maintbot.knowledge import CHUNK_WORDS, chunk_words, load_faults, load_knowledge
from maintbot.retrieval import Retriever


def test_quality_does_not_regress(retriever, config):
    result = evaluate(retriever, config.top_k)
    assert result["hit@1"] >= 0.9, result["misses"]
    assert result[f"hit@{config.top_k}"] == 1, result["misses"]
    assert result["off-topic rejected"] == 1, result["misses"]


def test_results_are_distinct(retriever):
    ids = [h.document.id for h in retriever.search(["engine overheating"], 4)]
    assert len(ids) == len(set(ids)) == 4


def test_follow_up_keeps_topic(retriever):
    hits = retriever.search(["no it isn't", "AC not cold no it isn't"], 4)
    assert "HVAC" in {h.document.fields["system"] for h in hits}


def test_embeddings_are_unit_length_and_unaffected_by_padding(config):
    embedder = Embedder(config.model_dir)
    text = "bucket not moving"
    alone = embedder.encode([text])[0]
    batched = embedder.encode([text, "a much longer sentence about hydraulic oil " * 5])[0]
    assert np.linalg.norm(alone) == pytest.approx(1, abs=1e-4)
    assert alone @ batched > 0.97


def test_vectors_are_cached(retriever, config):
    class Unused:
        def encode(self, texts):
            raise AssertionError("cached vectors were not used")

    again = Retriever(retriever.documents, Unused(), config.cache_dir)
    assert np.array_equal(again._vectors, retriever._vectors)


def test_cache_is_shareable_and_damage_is_survivable(retriever, config, tmp_path):
    embedder = Embedder(config.model_dir)
    Retriever(retriever.documents, embedder, tmp_path)
    (saved,) = tmp_path.iterdir()
    assert saved.stat().st_mode & 0o044  # another user, as in Docker, can read it
    saved.write_bytes(b"broken")
    again = Retriever(retriever.documents, embedder, tmp_path)
    assert np.allclose(again._vectors, retriever._vectors, atol=1e-4)


def test_manuals_are_chunked_and_searchable(tmp_path, config):
    (tmp_path / "manuals").mkdir()
    (tmp_path / "faults.json").write_text((config.knowledge_dir / "faults.json").read_text())
    (tmp_path / "manuals" / "track_guide.md").write_text("Measure track sag at the middle roller. " * 60)
    (tmp_path / "manuals" / "README.md").write_text("ignored")
    docs = load_knowledge(tmp_path)
    manual = [d for d in docs if d.kind == "manual"]
    assert len(manual) > 1 and manual[0].title == "track guide"
    top = Retriever(docs, Embedder(config.model_dir)).search(["how do I measure track sag"], 1)
    assert top[0].document.kind == "manual"


def test_chunks_overlap_and_cover_everything():
    words = [str(n) for n in range(400)]
    chunks = [c.split() for c in chunk_words(" ".join(words))]
    assert max(map(len, chunks)) <= CHUNK_WORDS
    assert set(words) == {w for c in chunks for w in c}
    assert chunks[1][0] in chunks[0]
    assert chunk_words("  \n ") == []


@pytest.mark.parametrize("problem", ["duplicate", "missing"])
def test_bad_fault_records_are_rejected(tmp_path, config, problem):
    record = json.loads((config.knowledge_dir / "faults.json").read_text())[0]
    broken = {**record, "id": "FR-99"} if problem == "duplicate" else {**record, "action": " "}
    path = tmp_path / "faults.json"
    path.write_text(json.dumps([record, broken]))
    with pytest.raises(ValueError, match=problem):
        load_faults(path)
