"""Offline comparison contract, including identical authorization on dense and hybrid."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from evaluate_three_modes import compare_cases, dense_search, hybrid_search, render_markdown, verify_index_source  # noqa: E402
from counselbot.evaluation import EVALUATION_CASES
from counselbot.retrieval import build_access_filter


def test_dense_search_filters_in_qdrant_and_rechecks_canonical_payload():
    case = EVALUATION_CASES[0]
    authorized = {
        "chunk_id": "VLH-MTR-017:0003", "doc_id": "VLH-MTR-017",
        "chunk_type": "text", "page": 2,
        "text": case.expected_section_title + "\nDue diligence findings", "source_document": case.expected_source_document,
        "section_title": case.expected_section_title, "collection": "contracts",
        "access_roles": ["corporate_counsel"], "matter_id": "MTR-017",
    }
    # The live payload schema is checked by the production validator; a bad point is dropped.
    class Client:
        def query_points(self, **kwargs):
            assert kwargs["query_filter"] == build_access_filter(case.context)
            assert kwargs["using"] == "dense"
            assert kwargs["limit"] == 10
            assert kwargs["with_payload"] is True
            return SimpleNamespace(points=[
                SimpleNamespace(id="bad", score=2.0, payload={**authorized, "matter_id": "MTR-031"}),
                SimpleNamespace(id="valid", score=1.0, payload=authorized),
            ])

    class Dense:
        def query_embed(self, query):
            assert query == case.question
            yield [0.1, 0.2]

    retriever = SimpleNamespace(client=Client(), collection_name="counselbot_legal", dense_model=Dense())
    results = dense_search(retriever, case.question, case.context, limit=10)
    assert [r.payload["chunk_id"] for r in results] == ["VLH-MTR-017:0003"]


def test_index_source_verification_rejects_mismatched_index(tmp_path):
    import json
    source = tmp_path / "chunks.jsonl"
    source.write_text(json.dumps({"chunk_id": "one", "text": "source"}) + "\n")
    class Client:
        def scroll(self, **kwargs):
            return ([SimpleNamespace(payload={"chunk_id": "one", "text": "tampered"})], None)
    with pytest.raises(ValueError, match="index payloads differ"):
        verify_index_source(Client(), "collection", source)


def test_comparison_records_all_three_modes_ranks_and_top_three():
    case = EVALUATION_CASES[0]
    def point(chunk_id, section):
        return SimpleNamespace(payload={"chunk_id": chunk_id, "collection": "contracts",
            "source_document": case.expected_source_document, "section_title": section})

    expected = point("expected", case.expected_section_title)
    other = point("other", "Different section")
    class Retriever:
        def search(self, question, context, **kwargs):
            assert question == case.question and context == case.context
            assert kwargs == {"candidate_limit": 10, "top_n": 3}
            return (expected, other)

    rows = compare_cases(Retriever(), (case,), dense_search_fn=lambda *args, **kwargs: (other,),
                         hybrid_search_fn=lambda *args, **kwargs: (other, expected))
    assert [mode["expected_rank"] for mode in rows[0]["modes"].values()] == [None, 2, 1]
    assert [mode["top_three_hit"] for mode in rows[0]["modes"].values()] == [False, True, True]
    assert rows[0]["modes"]["dense_only"]["citations"][0]["rank"] == 1
    assert len(rows[0]["modes"]) == 3
    assert "falcon-due-diligence" in render_markdown({"queries": rows, "metadata": {"source_sha256": "abc"}})


def test_hybrid_mode_never_calls_the_reranker():
    case = EVALUATION_CASES[0]
    class Reranker:
        def rerank(self, query, texts):
            raise AssertionError("the hybrid-only mode must not rerank")
    class Client:
        def query_points(self, **kwargs):
            assert [branch.filter for branch in kwargs["prefetch"]] == [build_access_filter(case.context)] * 2
            return SimpleNamespace(points=[])
    class Embedder:
        def __init__(self, vector):
            self.vector = vector
        def query_embed(self, query):
            yield self.vector
    retriever = SimpleNamespace(client=Client(), collection_name="counselbot_legal", reranker=Reranker(),
                                dense_model=Embedder([0.1]),
                                sparse_model=Embedder(SimpleNamespace(indices=[1], values=[1.0])))
    assert hybrid_search(retriever, case.question, case.context) == ()
