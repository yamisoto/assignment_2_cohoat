"""Local Qdrant indexing and one-call dense+sparse RRF retrieval."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from qdrant_client import QdrantClient, models

from .ingestion import ChunkRecord
from .security import (
    AccessContext,
    ChunkAccessMetadata,
    ROLE_COLLECTIONS,
    is_authorized,
)
from .session import AuthenticationError, authenticate_user, resolve_session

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
        if limit <= 0 or prefetch_limit <= 0:
            raise ValueError("limit and prefetch_limit must be positive")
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
        results: list[SearchResult] = []
        for point in response.points:
            try:
                payload = _canonical_chunk_payload(point.payload)
            except ValueError:
                continue
            if not is_authorized(
                context,
                {
                    "collection": payload["collection"],
                    "access_roles": payload["access_roles"],
                    "matter_id": payload["matter_id"],
                },
            ):
                continue
            results.append(SearchResult(id=point.id, score=point.score, payload=payload))
        return tuple(results)


def load_models() -> tuple[Any, Any]:
    from fastembed import SparseTextEmbedding, TextEmbedding

    return TextEmbedding(model_name=DENSE_MODEL), SparseTextEmbedding(model_name=SPARSE_MODEL)


def _canonical_chunk_payload(payload: object) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("invalid chunk record: payload must be an object")
    try:
        access = ChunkAccessMetadata.model_validate(
            {
                "collection": payload.get("collection"),
                "access_roles": payload.get("access_roles"),
                "matter_id": payload.get("matter_id"),
            }
        )
        normalized = dict(payload)
        normalized["access_roles"] = tuple(sorted(access.access_roles))
        record = ChunkRecord.model_validate(normalized, strict=True)
    except (ValidationError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid chunk record: {exc}") from exc
    return record.model_dump(mode="json")


def _read_chunks(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    chunk_ids: set[str] = set()
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL line {line_number}: {exc}") from exc
            try:
                canonical = _canonical_chunk_payload(row)
            except ValueError as exc:
                raise ValueError(f"invalid chunk record at line {line_number}: {exc}") from exc
            chunk_id = canonical["chunk_id"]
            if chunk_id in chunk_ids:
                raise ValueError(f"duplicate chunk_id at line {line_number}: {chunk_id}")
            chunk_ids.add(chunk_id)
            rows.append(canonical)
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
    index_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging_path = index_path.parent / f".{index_path.name}.staging-{uuid.uuid4().hex}"
    backup_path = index_path.parent / f".{index_path.name}.backup-{uuid.uuid4().hex}"
    staging_path.mkdir(mode=0o700)
    count = 0
    promoted = False
    try:
        client: Any | None = None
        try:
            client = QdrantClient(path=str(staging_path))
            client.create_collection(
                collection_name=collection_name,
                vectors_config={
                    DENSE_VECTOR: models.VectorParams(
                        size=len(dense_vectors[0]), distance=models.Distance.COSINE
                    )
                },
                sparse_vectors_config={SPARSE_VECTOR: models.SparseVectorParams()},
            )
            for start in range(0, len(points), 32):
                client.upsert(collection_name, points=points[start : start + 32], wait=True)
            count = client.count(collection_name, exact=True).count
            if count != len(points):
                raise RuntimeError(
                    f"staging index count mismatch: expected {len(points)}, got {count}"
                )
        finally:
            if client is not None:
                client.close()

        verifier: Any | None = None
        try:
            verifier = QdrantClient(path=str(staging_path))
            if not verifier.collection_exists(collection_name):
                raise RuntimeError("staging collection is missing")
            if verifier.count(collection_name, exact=True).count != len(points):
                raise RuntimeError("staging collection verification failed")
        finally:
            if verifier is not None:
                verifier.close()

        backed_up = False
        try:
            if index_path.exists():
                index_path.rename(backup_path)
                backed_up = True
            staging_path.rename(index_path)
            promoted = True
        except Exception:
            if backed_up and not index_path.exists():
                backup_path.rename(index_path)
            raise
        if backup_path.exists():
            shutil.rmtree(backup_path)
        index_path.chmod(0o700)
    finally:
        if staging_path.exists():
            shutil.rmtree(staging_path)
        if not promoted and backup_path.exists() and index_path.exists():
            shutil.rmtree(backup_path)
    return {
        "collection": collection_name,
        "points": count,
        "dense_model": DENSE_MODEL,
        "sparse_model": SPARSE_MODEL,
        "dense_size": len(dense_vectors[0]),
    }


def open_retriever(index_path: Path, collection_name: str = "counselbot_legal") -> HybridRetriever:
    dense, sparse = load_models()
    return HybridRetriever(QdrantClient(path=str(index_path)), collection_name, dense, sparse)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build or query the local CounselBot Qdrant index")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--chunks", type=Path, required=True)
    build.add_argument("--index", type=Path, required=True)
    login = sub.add_parser("login")
    login.add_argument("--users", type=Path, required=True)
    login.add_argument("--username", required=True)
    query = sub.add_parser("query")
    query.add_argument("--index", type=Path, required=True)
    query.add_argument("--users", type=Path, required=True)
    query.add_argument("--session-token", required=True)
    query.add_argument("--question", required=True)
    return parser


def _session_secret(parser: argparse.ArgumentParser) -> str:
    secret = os.environ.get("COUNSELBOT_SESSION_SECRET")
    if not secret:
        parser.error("COUNSELBOT_SESSION_SECRET must be set")
    return secret


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "build":
        print(json.dumps(build_index(args.chunks, args.index)))
        return
    secret = _session_secret(parser)
    try:
        if args.command == "login":
            token = authenticate_user(
                args.users,
                args.username,
                getpass.getpass("Password: "),
                secret,
            )
            print(token)
            return
        context = resolve_session(args.users, args.session_token, secret)
        retriever = open_retriever(args.index)
        try:
            results = retriever.search(args.question, context)
            print(
                json.dumps(
                    [result.model_dump(mode="json") for result in results],
                    ensure_ascii=False,
                )
            )
        finally:
            retriever.client.close()
    except AuthenticationError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
