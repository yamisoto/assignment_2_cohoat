from pathlib import Path
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient, models

from counselbot.retrieval import HybridRetriever, build_access_filter
from counselbot.security import AccessContext


class DenseStub:
    def embed(self, texts):
        return iter([[1.0, 0.0] for _ in texts])

    def query_embed(self, query):
        return iter([[1.0, 0.0]])


class SparseStub:
    def embed(self, texts):
        return iter([SimpleNamespace(indices=[1], values=[1.0]) for _ in texts])

    def query_embed(self, query):
        return iter([SimpleNamespace(indices=[1], values=[1.0])])


class CapturingClient:
    def __init__(self):
        self.calls = []

    def query_points(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(points=[])


def context(username="adv.rao", role="corporate_counsel", matters=frozenset({"MTR-017"})):
    return AccessContext(username=username, role=role, matters=matters)


def test_hybrid_query_is_one_qdrant_call_with_identical_branch_filters():
    client = CapturingClient()
    retriever = HybridRetriever(client, "legal", DenseStub(), SparseStub())
    retriever.search("Clause 12.1", context(), limit=3, prefetch_limit=10)

    assert len(client.calls) == 1
    call = client.calls[0]
    assert len(call["prefetch"]) == 2
    assert call["prefetch"][0].using == "dense"
    assert call["prefetch"][1].using == "bm25"
    assert call["prefetch"][0].filter == call["prefetch"][1].filter
    assert call["query"] == models.FusionQuery(fusion=models.Fusion.RRF)
    assert "query_filter" not in call


def test_access_filter_contains_role_collection_and_matter_constraints():
    query_filter = build_access_filter(context())
    rendered = query_filter.model_dump(mode="json", exclude_none=True)
    text = str(rendered)
    assert "collection" in text
    assert "access_roles" in text
    assert "matter_id" in text
    assert "MTR-017" in text and "NONE" in text


def test_dense_only_unauthorized_canary_never_survives_branch_filter(tmp_path):
    client = _canary_client(tmp_path)
    retriever = HybridRetriever(client, "legal", DenseStub(), SparseStub())
    results = retriever.search("canary", context(), limit=10, prefetch_limit=10)
    ids = {item.id for item in results}
    assert 1 in ids
    assert 2 not in ids


def test_sparse_only_unauthorized_canary_never_survives_branch_filter(tmp_path):
    client = _canary_client(tmp_path)
    retriever = HybridRetriever(client, "legal", DenseStub(), SparseStub())
    results = retriever.search("canary", context(), limit=10, prefetch_limit=10)
    ids = {item.id for item in results}
    assert 1 in ids
    assert 3 not in ids


def _canary_client(tmp_path: Path) -> QdrantClient:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    client.create_collection(
        "legal",
        vectors_config={"dense": models.VectorParams(size=2, distance=models.Distance.COSINE)},
        sparse_vectors_config={"bm25": models.SparseVectorParams()},
    )
    base = {
        "source_document": "x.pdf",
        "collection": "contracts",
        "access_roles": ["corporate_counsel"],
        "matter_id": "NONE",
        "section_title": "x",
        "chunk_type": "text",
        "text": "x",
    }
    client.upsert(
        "legal",
        points=[
            models.PointStruct(
                id=1,
                vector={"dense": [0.8, 0.2], "bm25": models.SparseVector(indices=[1], values=[0.8])},
                payload=base,
            ),
            models.PointStruct(
                id=2,
                vector={"dense": [1.0, 0.0], "bm25": models.SparseVector(indices=[9], values=[0.1])},
                payload={**base, "matter_id": "MTR-023"},
            ),
            models.PointStruct(
                id=3,
                vector={"dense": [0.1, 0.9], "bm25": models.SparseVector(indices=[1], values=[2.0])},
                payload={**base, "access_roles": ["general_counsel"]},
            ),
        ],
    )
    return client
