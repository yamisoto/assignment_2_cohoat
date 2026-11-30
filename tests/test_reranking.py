from types import SimpleNamespace

import pytest

from counselbot.retrieval import HybridRetriever, RERANK_MODEL, load_reranker
from counselbot.security import AccessContext


class DenseStub:
    def query_embed(self, query):
        return iter([[1.0, 0.0]])


class SparseStub:
    def query_embed(self, query):
        return iter([SimpleNamespace(indices=[1], values=[1.0])])


class ReturningClient:
    def __init__(self, points):
        self.points = points
        self.calls = []

    def query_points(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(points=self.points)


class ReversingCrossEncoder:
    def rerank(self, query, documents):
        assert query == "Which clause controls termination?"
        assert list(documents) == [
            "Definitions\nBoilerplate definitions.",
            "Termination\nClause 12 permits termination for material breach.",
        ]
        return iter([0.1, 0.9])


def context():
    return AccessContext(
        username="adv.rao",
        role="corporate_counsel",
        matters=frozenset({"MTR-017"}),
    )


def test_load_reranker_uses_pinned_small_fastembed_model(monkeypatch):
    calls = []

    class FakeTextCrossEncoder:
        def __init__(self, *, model_name, local_files_only=False):
            calls.append((model_name, local_files_only))

    import fastembed.rerank.cross_encoder as cross_encoder

    monkeypatch.setattr(cross_encoder, "TextCrossEncoder", FakeTextCrossEncoder)

    loaded = load_reranker()

    assert isinstance(loaded, FakeTextCrossEncoder)
    assert RERANK_MODEL == "Xenova/ms-marco-MiniLM-L-6-v2"
    assert calls == [(RERANK_MODEL, False)]


def payload(chunk_id, section_title, text):
    return {
        "source_document": "Vendor_MSA_Template.pdf",
        "collection": "contracts",
        "access_roles": ["corporate_counsel"],
        "matter_id": "NONE",
        "section_title": section_title,
        "chunk_type": "text",
        "text": text,
        "doc_id": "DOC-001",
        "chunk_id": chunk_id,
        "page": 1,
    }


def test_cross_encoder_joint_scores_change_rrf_order():
    client = ReturningClient(
        [
            SimpleNamespace(
                id=1,
                score=0.9,
                payload=payload("DOC-001:0001", "Definitions", "Definitions\nBoilerplate definitions."),
            ),
            SimpleNamespace(
                id=2,
                score=0.8,
                payload=payload(
                    "DOC-001:0002",
                    "Termination",
                    "Termination\nClause 12 permits termination for material breach.",
                ),
            ),
        ]
    )
    retriever = HybridRetriever(
        client,
        "legal",
        DenseStub(),
        SparseStub(),
        ReversingCrossEncoder(),
    )

    results = retriever.search(
        "Which clause controls termination?",
        context(),
        candidate_limit=10,
        top_n=2,
    )

    assert [result.chunk_id for result in results] == ["DOC-001:0002", "DOC-001:0001"]
    assert [result.rerank_score for result in results] == [0.9, 0.1]
    assert len(client.calls) == 1
    assert client.calls[0]["limit"] == 10
    assert client.calls[0]["prefetch"][0].limit == 10
    assert client.calls[0]["prefetch"][1].limit == 10
    assert set(results[0].model_dump()) == {
        "chunk_id",
        "text",
        "source_document",
        "section_title",
        "collection",
        "rrf_score",
        "rerank_score",
    }


def test_top_n_cannot_exceed_candidate_limit():
    retriever = HybridRetriever(
        ReturningClient([]),
        "legal",
        DenseStub(),
        SparseStub(),
        ReversingCrossEncoder(),
    )

    with pytest.raises(ValueError, match="top_n cannot exceed candidate_limit"):
        retriever.search("question", context(), candidate_limit=2, top_n=3)


def test_malformed_rrf_score_never_reaches_reranker():
    class RecordingCrossEncoder:
        def __init__(self):
            self.documents = None

        def rerank(self, query, documents):
            self.documents = list(documents)
            return iter([0.5])

    reranker = RecordingCrossEncoder()
    client = ReturningClient(
        [
            SimpleNamespace(
                id=1,
                score="not-a-score",
                payload=payload("DOC-001:0001", "Bad", "Bad\nMalformed score."),
            ),
            SimpleNamespace(
                id=2,
                score=0.8,
                payload=payload("DOC-001:0002", "Good", "Good\nPermitted evidence."),
            ),
        ]
    )
    retriever = HybridRetriever(client, "legal", DenseStub(), SparseStub(), reranker)

    results = retriever.search("question", context(), candidate_limit=10, top_n=1)

    assert reranker.documents == ["Good\nPermitted evidence."]
    assert [result.chunk_id for result in results] == ["DOC-001:0002"]


def test_duplicate_chunks_are_reranked_once_using_highest_rrf_score():
    class RecordingCrossEncoder:
        def __init__(self):
            self.documents = None

        def rerank(self, query, documents):
            self.documents = list(documents)
            return iter([0.6])

    reranker = RecordingCrossEncoder()
    duplicate = payload("DOC-001:0001", "Same", "Same\nCanonical chunk.")
    client = ReturningClient(
        [
            SimpleNamespace(id=7, score=0.7, payload=duplicate),
            SimpleNamespace(id=8, score=0.9, payload=duplicate),
        ]
    )
    retriever = HybridRetriever(client, "legal", DenseStub(), SparseStub(), reranker)

    results = retriever.search("question", context(), candidate_limit=10, top_n=1)

    assert reranker.documents == ["Same\nCanonical chunk."]
    assert len(results) == 1
    assert results[0].rrf_score == 0.9


def test_unauthorized_and_malformed_chunks_never_reach_reranker():
    class RecordingCrossEncoder:
        def __init__(self):
            self.documents = None

        def rerank(self, query, documents):
            self.documents = list(documents)
            return iter([0.7])

    reranker = RecordingCrossEncoder()
    client = ReturningClient(
        [
            SimpleNamespace(
                id=1,
                score=0.9,
                payload=payload(
                    "DOC-001:0001",
                    "Forbidden",
                    "Forbidden\nOther matter.",
                )
                | {"matter_id": "MTR-044"},
            ),
            SimpleNamespace(
                id=2,
                score=0.8,
                payload=payload("DOC-001:0002", "Malformed", "Malformed\nBad metadata.")
                | {"access_roles": "corporate_counsel"},
            ),
            SimpleNamespace(
                id=3,
                score=0.7,
                payload=payload("DOC-001:0003", "Allowed", "Allowed\nTrusted evidence."),
            ),
        ]
    )
    retriever = HybridRetriever(client, "legal", DenseStub(), SparseStub(), reranker)

    results = retriever.search("question", context(), candidate_limit=10, top_n=1)

    assert reranker.documents == ["Allowed\nTrusted evidence."]
    assert [result.chunk_id for result in results] == ["DOC-001:0003"]


def test_malformed_cross_encoder_scores_fail_closed():
    class BadCrossEncoder:
        def rerank(self, query, documents):
            return iter([float("nan") for _ in documents])

    client = ReturningClient(
        [
            SimpleNamespace(
                id=1,
                score=0.9,
                payload=payload("DOC-001:0001", "Allowed", "Allowed\nTrusted evidence."),
            )
        ]
    )
    retriever = HybridRetriever(client, "legal", DenseStub(), SparseStub(), BadCrossEncoder())

    with pytest.raises(RuntimeError, match="invalid reranker output"):
        retriever.search("question", context(), candidate_limit=10, top_n=1)
