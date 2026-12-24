import json

import numpy as np
import pytest

from evals.run import bundled_retriever, evaluate
from maintbot.config import Config
from maintbot.embedder import Embedder
from maintbot.knowledge import CHUNK_WORDS, chunk_text, load_faults, manual_document, read_pages, render_page
from maintbot.retrieval import MAX_FAULTS, Retriever
from tests.conftest import make_pdf


@pytest.fixture(scope="module")
def retriever():
    return bundled_retriever(Config())


@pytest.fixture(scope="module")
def embedder():
    return Embedder(Config().model_dir)


def test_quality_does_not_regress(retriever):
    result = evaluate(retriever, 4)
    assert result["hit@1"] >= 0.9, result["misses"]
    assert result["hit@4"] == 1, result["misses"]
    assert result["off-topic rejected"] == 1, result["misses"]


def test_results_are_distinct(retriever):
    ids = [h.document.id for h in retriever.search(["engine overheating"], 4)]
    assert len(ids) == len(set(ids)) == 4


def test_follow_up_keeps_topic(retriever):
    hits = retriever.search(["no it isn't", "AC not cold no it isn't"], 4)
    assert "HVAC" in {h.document.fields["system"] for h in hits}


def test_faults_do_not_crowd_out_manual_pages(retriever, embedder):
    text = "Cooling system. If the engine is overheating, clean the radiator and check the coolant level."
    page = manual_document(1, 1, "Service manual", 7, text)
    vectors = np.vstack([retriever._vectors, embedder.encode([text])])
    hits = Retriever([*retriever.documents, page], vectors, embedder).search(["engine overheating"], 6)
    kinds = [h.document.kind for h in hits]
    assert "manual" in kinds and kinds.count("fault") == MAX_FAULTS


def test_empty_vehicle_finds_nothing(embedder):
    assert Retriever([], np.array([]), embedder).search(["anything"], 4) == []


def test_embeddings_are_unit_length_and_unaffected_by_padding(embedder):
    text = "bucket not moving"
    alone = embedder.encode([text])[0]
    batched = embedder.encode([text, "a much longer sentence about hydraulic oil " * 5])[0]
    assert np.linalg.norm(alone) == pytest.approx(1, abs=1e-4)
    assert alone @ batched > 0.97


def test_chunks_overlap_cover_everything_and_keep_lines():
    words = [str(n) for n in range(400)]
    chunks = chunk_text("\n".join(words))
    assert max(len(c.split()) for c in chunks) <= CHUNK_WORDS
    assert set(words) == {w for c in chunks for w in c.split()}
    assert chunks[1].split()[0] in chunks[0].split() and "\n" in chunks[0]
    assert chunk_text("  \n ") == []


def test_reads_and_draws_pdf_pages(tmp_path):
    path = tmp_path / "m.pdf"
    path.write_bytes(make_pdf("first page", "second page"))
    assert read_pages(path) == [(1, "first page"), (2, "second page")]
    assert render_page(path, 2).width > 500
    assert render_page(path, 3) is None
    path.write_bytes(b"not a pdf")
    with pytest.raises(ValueError, match="readable PDF"):
        read_pages(path)


@pytest.mark.parametrize("problem", ["duplicate", "action"])
def test_bad_fault_records_are_rejected(tmp_path, problem):
    record = json.loads((Config().seed_dir / "faults.json").read_text())[0]
    second = record if problem == "duplicate" else {**record, "action": " "}
    path = tmp_path / "faults.json"
    path.write_text(json.dumps([record, second]))
    with pytest.raises(ValueError, match=problem):
        load_faults(path)
