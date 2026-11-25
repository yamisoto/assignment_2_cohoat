"""Local Qdrant indexing and one-call dense+sparse RRF retrieval."""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict
from qdrant_client import QdrantClient, models

from .security import AccessContext, ROLE_COLLECTIONS

DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
DENSE_MODEL = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL = "Qdrant/bm25"
ALL_MATTERS = ["NONE", "MTR-017", "MTR-023", "MTR-031", "MTR-044"]


class SearchResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: int | str
    score: float
    payload: dict[str, Any]


def build_access_filter(context: AccessContext) -> models.Filter:
    """Translate the single authorization rule into a Qdrant branch filter."""

    allowed_matters = ALL_MATTERS if "*" in context.matters else ["NONE", *sorted(context.matters)]
    return models.Filter(
        must=[
            models.FieldCondition(
                key="collection",
                match=models.MatchAny(any=sorted(ROLE_COLLECTIONS[context.role])),
            ),
            models.FieldCondition(
                key="access_roles",
                match=models.MatchValue(value=context.role),
            ),
            models.FieldCondition(
                key="matter_id",
                match=models.MatchAny(any=allowed_matters),
            ),
        ]
    )


class HybridRetriever:
    def __init__(self, client: Any, collection_name: str, dense_model: Any, sparse_model: Any):
        self.client = client
        self.collection_name = collection_name
        self.dense_model = dense_model
        self.sparse_model = sparse_model

    def search(
        self,
        query: str,
        context: AccessContext,
        *,
        limit: int = 5,
        prefetch_limit: int = 10,
    ) -> tuple[SearchResult, ...]:
        dense = list(self.dense_model.query_embed(query))[0]
        sparse = list(self.sparse_model.query_embed(query))[0]
        access_filter = build_access_filter(context)
        response = self.client.query_points(
            collection_name=self.collection_name,
            prefetch=[
                models.Prefetch(
                    query=list(dense),
                    using=DENSE_VECTOR,
                    filter=access_filter,
                    limit=prefetch_limit,
                ),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=list(sparse.indices), values=list(sparse.values)
                    ),
                    using=SPARSE_VECTOR,
                    filter=access_filter,
                    limit=prefetch_limit,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            with_payload=True,
        )
        return tuple(
            SearchResult(id=point.id, score=point.score, payload=point.payload or {})
            for point in response.points
        )


def load_models() -> tuple[Any, Any]:
    from fastembed import SparseTextEmbedding, TextEmbedding

    return TextEmbedding(model_name=DENSE_MODEL), SparseTextEmbedding(model_name=SPARSE_MODEL)


def _read_chunks(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL line {line_number}: {exc}") from exc
            rows.append(row)
    if not rows:
        raise ValueError("chunk artifact is empty")
    return rows


def build_index(
    chunks_path: Path,
    index_path: Path,
    collection_name: str = "counselbot_legal",
) -> dict[str, Any]:
    """Create a private local embedded Qdrant collection with named vectors."""

    rows = _read_chunks(chunks_path)
    dense_model, sparse_model = load_models()
    texts = [row["text"] for row in rows]
    dense_vectors = list(dense_model.embed(texts))
    sparse_vectors = list(sparse_model.embed(texts))
    if len(dense_vectors) != len(rows) or len(sparse_vectors) != len(rows):
        raise RuntimeError("embedding count mismatch")

    index_path.mkdir(parents=True, exist_ok=True, mode=0o700)
    index_path.chmod(0o700)
    client = QdrantClient(path=str(index_path))
    if client.collection_exists(collection_name):
        client.delete_collection(collection_name)
    client.create_collection(
        collection_name=collection_name,
        vectors_config={
            DENSE_VECTOR: models.VectorParams(
                size=len(dense_vectors[0]), distance=models.Distance.COSINE
            )
        },
        sparse_vectors_config={SPARSE_VECTOR: models.SparseVectorParams()},
    )

    points: list[models.PointStruct] = []
    for row, dense, sparse in zip(rows, dense_vectors, sparse_vectors, strict=True):
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"counselbot:{row['chunk_id']}"))
        points.append(
            models.PointStruct(
                id=point_id,
                vector={
                    DENSE_VECTOR: list(dense),
                    SPARSE_VECTOR: models.SparseVector(
                        indices=list(sparse.indices), values=list(sparse.values)
                    ),
                },
                payload=row,
            )
        )
    for start in range(0, len(points), 32):
        client.upsert(collection_name, points=points[start : start + 32], wait=True)
    count = client.count(collection_name, exact=True).count
    client.close()
    return {
        "collection": collection_name,
        "points": count,
        "dense_model": DENSE_MODEL,
        "sparse_model": SPARSE_MODEL,
        "dense_size": len(dense_vectors[0]),
    }


def load_users(users_path: Path) -> dict[str, AccessContext]:
    raw = json.loads(users_path.read_text(encoding="utf-8"))
    return {
        item["username"]: AccessContext(
            username=item["username"], role=item["role"], matters=frozenset(item["matters"])
        )
        for item in raw
    }


def open_retriever(index_path: Path, collection_name: str = "counselbot_legal") -> HybridRetriever:
    dense, sparse = load_models()
    return HybridRetriever(QdrantClient(path=str(index_path)), collection_name, dense, sparse)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build or query the local CounselBot Qdrant index")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--chunks", type=Path, required=True)
    build.add_argument("--index", type=Path, required=True)
    query = sub.add_parser("query")
    query.add_argument("--index", type=Path, required=True)
    query.add_argument("--users", type=Path, required=True)
    query.add_argument("--username", required=True)
    query.add_argument("--question", required=True)
    args = parser.parse_args()

    if args.command == "build":
        print(json.dumps(build_index(args.chunks, args.index)))
        return
    users = load_users(args.users)
    retriever = open_retriever(args.index)
    results = retriever.search(args.question, users[args.username])
    print(json.dumps([result.model_dump(mode="json") for result in results], ensure_ascii=False))
    retriever.client.close()


if __name__ == "__main__":
    main()
