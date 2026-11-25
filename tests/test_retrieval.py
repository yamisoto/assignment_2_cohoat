import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient, models

import counselbot.retrieval as retrieval_module
from counselbot.retrieval import HybridRetriever, _read_chunks, build_access_filter, build_index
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


class ReturningClient:
    def __init__(self, payloads):
        self.payloads = payloads

    def query_points(self, **kwargs):
        return SimpleNamespace(
            points=[
                SimpleNamespace(id=index, score=1.0, payload=payload)
                for index, payload in enumerate(self.payloads, start=1)
            ]
        )


def context(username="adv.rao", role="corporate_counsel", matters=frozenset({"MTR-017"})):
    return AccessContext(username=username, role=role, matters=matters)


def valid_payload(**overrides):
    payload = {
        "source_document": "x.pdf",
        "collection": "contracts",
        "access_roles": ["corporate_counsel"],
        "matter_id": "NONE",
        "section_title": "x",
        "chunk_type": "text",
        "text": "x\nbody",
        "doc_id": "DOC-001",
        "chunk_id": "DOC-001:0001",
        "page": 1,
    }
    payload.update(overrides)
    return payload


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


@pytest.mark.parametrize(("limit", "prefetch_limit"), [(0, 10), (-1, 10), (5, 0), (5, -1)])
def test_search_rejects_non_positive_limits(limit, prefetch_limit):
    retriever = HybridRetriever(CapturingClient(), "legal", DenseStub(), SparseStub())

    with pytest.raises(ValueError, match="positive"):
        retriever.search("Clause 12.1", context(), limit=limit, prefetch_limit=prefetch_limit)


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


@pytest.mark.parametrize(
    "payload",
    [
        valid_payload(access_roles="corporate_counsel"),
        valid_payload(collection=["contracts"]),
        valid_payload(matter_id=["NONE"]),
    ],
)
def test_malformed_index_payloads_fail_closed(payload):
    client = ReturningClient([valid_payload(), payload])
    retriever = HybridRetriever(client, "legal", DenseStub(), SparseStub())

    results = retriever.search("canary", context(), limit=10, prefetch_limit=10)

    assert [result.id for result in results] == [1]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda row: row.pop("access_roles"),
        lambda row: row.update(extra="forbidden"),
        lambda row: row.update(access_roles="corporate_counsel"),
        lambda row: row.update(collection=["contracts"]),
        lambda row: row.update(matter_id=["NONE"]),
        lambda row: row.update(page="1"),
    ],
)
def test_read_chunks_rejects_malformed_storage_rows(tmp_path, mutation):
    row = valid_payload()
    mutation(row)
    chunks = tmp_path / "chunks.jsonl"
    chunks.write_text(json.dumps(row) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="invalid chunk record"):
        _read_chunks(chunks)


def test_read_chunks_rejects_duplicate_chunk_ids(tmp_path):
    row = valid_payload()
    chunks = tmp_path / "chunks.jsonl"
    chunks.write_text(
        json.dumps(row) + "\n" + json.dumps(row) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate chunk_id"):
        _read_chunks(chunks)


def test_read_chunks_returns_canonical_json_payload(tmp_path):
    row = valid_payload(access_roles=["general_counsel", "corporate_counsel"])
    chunks = tmp_path / "chunks.jsonl"
    chunks.write_text(json.dumps(row) + "\n", encoding="utf-8")

    assert _read_chunks(chunks) == [
        valid_payload(access_roles=["corporate_counsel", "general_counsel"])
    ]


def _write_chunk_rows(path, count):
    rows = [valid_payload(doc_id=f"DOC-{i:03d}", chunk_id=f"DOC-{i:03d}:0001") for i in range(count)]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _seed_index(path, count=1):
    client = QdrantClient(path=str(path))
    try:
        client.create_collection(
            "counselbot_legal",
            vectors_config={"dense": models.VectorParams(size=2, distance=models.Distance.COSINE)},
            sparse_vectors_config={"bm25": models.SparseVectorParams()},
        )
        client.upsert(
            "counselbot_legal",
            points=[
                models.PointStruct(
                    id=i + 1,
                    vector={
                        "dense": [1.0, 0.0],
                        "bm25": models.SparseVector(indices=[1], values=[1.0]),
                    },
                    payload=valid_payload(doc_id=f"OLD-{i}", chunk_id=f"OLD-{i}:0001"),
                )
                for i in range(count)
            ],
            wait=True,
        )
    finally:
        client.close()


def _tree_digest(path):
    digest = hashlib.sha256()
    for item in sorted(candidate for candidate in path.rglob("*") if candidate.is_file()):
        digest.update(str(item.relative_to(path)).encode())
        digest.update(item.read_bytes())
    return digest.hexdigest()


def test_failed_staging_upsert_preserves_existing_index_and_closes_client(tmp_path, monkeypatch):
    index = tmp_path / "index"
    chunks = tmp_path / "chunks.jsonl"
    _seed_index(index)
    _write_chunk_rows(chunks, 2)
    before = _tree_digest(index)
    real_client = QdrantClient
    instances = []

    class FailingClient:
        def __init__(self, *args, **kwargs):
            self.inner = real_client(*args, **kwargs)
            self.closed = False
            instances.append(self)

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def upsert(self, *args, **kwargs):
            raise RuntimeError("injected upsert failure")

        def close(self):
            self.closed = True
            self.inner.close()

    monkeypatch.setattr(retrieval_module, "QdrantClient", FailingClient)
    monkeypatch.setattr(retrieval_module, "load_models", lambda: (DenseStub(), SparseStub()))

    with pytest.raises(RuntimeError, match="injected upsert failure"):
        build_index(chunks, index)

    assert _tree_digest(index) == before
    assert instances and all(instance.closed for instance in instances)
    check = real_client(path=str(index))
    try:
        assert check.count("counselbot_legal", exact=True).count == 1
    finally:
        check.close()


def test_successful_staging_build_atomically_replaces_existing_index(tmp_path, monkeypatch):
    index = tmp_path / "index"
    chunks = tmp_path / "chunks.jsonl"
    _seed_index(index)
    _write_chunk_rows(chunks, 2)
    monkeypatch.setattr(retrieval_module, "load_models", lambda: (DenseStub(), SparseStub()))

    report = build_index(chunks, index)

    assert report["points"] == 2
    client = QdrantClient(path=str(index))
    try:
        assert client.count("counselbot_legal", exact=True).count == 2
    finally:
        client.close()
    assert not list(tmp_path.glob(".index.staging-*"))
    assert not list(tmp_path.glob(".index.backup-*"))


def _canary_client(tmp_path: Path) -> QdrantClient:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    client.create_collection(
        "legal",
        vectors_config={"dense": models.VectorParams(size=2, distance=models.Distance.COSINE)},
        sparse_vectors_config={"bm25": models.SparseVectorParams()},
    )
    base = valid_payload()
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
