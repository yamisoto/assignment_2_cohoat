"""Local Qdrant indexing and one-call dense+sparse RRF retrieval."""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import re
import shutil
import stat
import uuid
from contextlib import contextmanager
from numbers import Real
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, FiniteFloat, ValidationError
from qdrant_client import QdrantClient, models

from .ingestion import ChunkRecord
from .security import (
    AccessContext,
    ChunkAccessMetadata,
    Collection,
    ROLE_COLLECTIONS,
    is_authorized,
)


DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
DENSE_MODEL = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL = "Qdrant/bm25"
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
ALL_MATTERS = ["NONE", "MTR-017", "MTR-023", "MTR-031", "MTR-044"]
GENERATION_PATTERN = re.compile(r"generation-[0-9a-f]{32}")


class ModelCacheUnavailable(RuntimeError):
    """Required local inference model files are absent or unusable."""


class SearchResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: int | str
    score: float
    payload: dict[str, Any]


class RetrievalCandidate(BaseModel):
    """Canonical authorized RRF candidate retained only inside retrieval."""

    model_config = ConfigDict(
        frozen=True,
        arbitrary_types_allowed=True,
        strict=True,
        extra="forbid",
    )
    id: int | str
    rrf_score: FiniteFloat
    chunk: ChunkRecord


class RerankedChunk(BaseModel):
    """Minimal public evidence record with both retrieval scores."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    chunk_id: str
    text: str
    source_document: str
    section_title: str
    collection: Collection
    rrf_score: FiniteFloat
    rerank_score: FiniteFloat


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
    def __init__(
        self,
        client: Any,
        collection_name: str,
        dense_model: Any,
        sparse_model: Any,
        reranker: Any | None = None,
    ):
        self.client = client
        self.collection_name = collection_name
        self.dense_model = dense_model
        self.sparse_model = sparse_model
        self.reranker = reranker
        self.closed = False

    def is_ready(self) -> bool:
        return (
            not self.closed
            and self.dense_model is not None
            and self.sparse_model is not None
            and self.reranker is not None
            and self.client.collection_exists(self.collection_name) is True
        )

    def close(self) -> None:
        if self.closed:
            return
        self.client.close()
        self.closed = True

    def search(
        self,
        query: str,
        context: AccessContext,
        *,
        candidate_limit: int = 10,
        top_n: int = 3,
        limit: int | None = None,
        prefetch_limit: int | None = None,
    ) -> tuple[SearchResult, ...] | tuple[RerankedChunk, ...]:
        if limit is not None:
            top_n = limit
        if prefetch_limit is not None:
            candidate_limit = prefetch_limit
        if (
            not isinstance(candidate_limit, int)
            or isinstance(candidate_limit, bool)
            or candidate_limit <= 0
            or not isinstance(top_n, int)
            or isinstance(top_n, bool)
            or top_n <= 0
        ):
            raise ValueError("candidate_limit and top_n must be positive integers")
        if top_n > candidate_limit:
            raise ValueError("top_n cannot exceed candidate_limit")
        limit = candidate_limit if self.reranker is not None else top_n
        prefetch_limit = candidate_limit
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
        candidates: list[RetrievalCandidate] = []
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
            if self.reranker is None:
                results.append(SearchResult(id=point.id, score=point.score, payload=payload))
            else:
                try:
                    candidate = RetrievalCandidate(
                        id=point.id,
                        rrf_score=point.score,
                        chunk=ChunkRecord.model_validate(payload),
                    )
                except (ValidationError, TypeError, ValueError):
                    continue
                candidates.append(candidate)
        if self.reranker is None:
            return tuple(results)
        unique: dict[str, RetrievalCandidate] = {}
        conflicts: set[str] = set()
        for candidate in candidates:
            chunk_id = candidate.chunk.chunk_id
            if chunk_id in conflicts:
                continue
            previous = unique.get(chunk_id)
            if previous is None:
                unique[chunk_id] = candidate
                continue
            if previous.chunk != candidate.chunk:
                unique.pop(chunk_id, None)
                conflicts.add(chunk_id)
                continue
            preference = (candidate.rrf_score, str(candidate.id))
            previous_preference = (previous.rrf_score, str(previous.id))
            if preference > previous_preference:
                unique[chunk_id] = candidate
        candidates = sorted(
            unique.values(),
            key=lambda item: (-item.rrf_score, item.chunk.chunk_id, str(item.id)),
        )
        if not candidates:
            return ()
        try:
            raw_scores = list(
                self.reranker.rerank(query, [item.chunk.text for item in candidates])
            )
        except Exception as exc:
            raise RuntimeError("invalid reranker output") from exc
        if len(raw_scores) != len(candidates) or any(
            isinstance(score, bool)
            or not isinstance(score, Real)
            or not math.isfinite(float(score))
            for score in raw_scores
        ):
            raise RuntimeError("invalid reranker output")
        scores = [float(score) for score in raw_scores]
        ranked = sorted(
            zip(candidates, scores, strict=True),
            key=lambda item: (-item[1], -item[0].rrf_score, item[0].chunk.chunk_id),
        )
        return tuple(
            RerankedChunk(
                chunk_id=candidate.chunk.chunk_id,
                text=candidate.chunk.text,
                source_document=candidate.chunk.source_document,
                section_title=candidate.chunk.section_title,
                collection=candidate.chunk.collection,
                rrf_score=candidate.rrf_score,
                rerank_score=score,
            )
            for candidate, score in ranked[:top_n]
        )


def load_models(*, local_files_only: bool = False) -> tuple[Any, Any]:
    from fastembed import SparseTextEmbedding, TextEmbedding

    try:
        return (
            TextEmbedding(model_name=DENSE_MODEL, local_files_only=local_files_only),
            SparseTextEmbedding(model_name=SPARSE_MODEL, local_files_only=local_files_only),
        )
    except Exception as exc:
        if local_files_only:
            raise ModelCacheUnavailable("cached dense or sparse model is unavailable") from exc
        raise


def load_reranker(*, local_files_only: bool = False) -> Any:
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    try:
        return TextCrossEncoder(model_name=RERANK_MODEL, local_files_only=local_files_only)
    except Exception as exc:
        if local_files_only:
            raise ModelCacheUnavailable("cached reranker model is unavailable") from exc
        raise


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


def _lstat(path: Path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _reject_symlink_components(path: Path) -> None:
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current /= part
        info = _lstat(current)
        if info is None:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"index path boundary must not contain a symlink: {current}")
        if current != absolute and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"index path parent must be a directory: {current}")


def _require_type(path: Path, expected: str) -> None:
    info = _lstat(path)
    if info is None:
        raise ValueError(f"required index {expected} is missing: {path}")
    if stat.S_ISLNK(info.st_mode):
        raise ValueError(f"required index {expected} must not be a symlink: {path}")
    valid = stat.S_ISDIR(info.st_mode) if expected == "directory" else stat.S_ISREG(info.st_mode)
    if not valid:
        raise ValueError(f"required index {expected} has the wrong object type: {path}")


def _prepare_index_root(index_path: Path) -> tuple[Path, Path, Path]:
    index_path = index_path.absolute()
    _reject_symlink_components(index_path.parent)
    index_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _reject_symlink_components(index_path.parent)
    info = _lstat(index_path)
    if info is None:
        index_path.mkdir(mode=0o700, exist_ok=True)
    elif stat.S_ISLNK(info.st_mode):
        raise ValueError(f"index root must not be a symlink: {index_path}")
    elif not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"index root must be a directory: {index_path}")
    index_path.chmod(0o700)

    current = index_path / "CURRENT"
    if _lstat(current) is not None:
        _require_type(current, "file")

    generations = index_path / "generations"
    generations_info = _lstat(generations)
    if generations_info is None:
        unexpected = [item.name for item in index_path.iterdir() if item.name not in {".lock"}]
        if unexpected:
            raise ValueError("index root is not a generation-layout directory")
        generations.mkdir(mode=0o700, exist_ok=True)
    else:
        _require_type(generations, "directory")
    generations.chmod(0o700)

    lock = index_path / ".lock"
    if _lstat(lock) is not None:
        _require_type(lock, "file")
    return index_path, generations, lock


@contextmanager
def _exclusive_build_lock(lock_path: Path):
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _verify_generation(path: Path, collection_name: str, expected_count: int) -> None:
    verifier: Any | None = None
    try:
        verifier = QdrantClient(path=str(path))
        if not verifier.collection_exists(collection_name):
            raise RuntimeError("staging collection is missing")
        if verifier.count(collection_name, exact=True).count != expected_count:
            raise RuntimeError("staging collection verification failed")
    finally:
        if verifier is not None:
            verifier.close()


def _write_current_pointer(path: Path, generation_name: str) -> None:
    if GENERATION_PATTERN.fullmatch(generation_name) is None:
        raise ValueError("invalid generation name")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        os.write(descriptor, generation_name.encode("ascii"))
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _replace_current_pointer(temporary: Path, current: Path) -> None:
    os.replace(temporary, current)
    current.chmod(0o600)
    descriptor = os.open(current.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _read_current_name(index_path: Path) -> str:
    current = index_path / "CURRENT"
    _require_type(current, "file")
    try:
        raw = current.read_text(encoding="ascii")
    except (OSError, UnicodeError) as exc:
        raise ValueError("CURRENT pointer is unreadable") from exc
    if GENERATION_PATTERN.fullmatch(raw) is None:
        raise ValueError("CURRENT pointer has invalid generation name")
    return raw


def _resolve_current_generation(index_path: Path) -> Path:
    index_path = index_path.absolute()
    _reject_symlink_components(index_path.parent)
    _require_type(index_path, "directory")
    generations = index_path / "generations"
    _require_type(generations, "directory")
    name = _read_current_name(index_path)
    generation = generations / name
    _require_type(generation, "directory")
    if generation.parent != generations:
        raise ValueError("CURRENT pointer escapes generations directory")
    return generation


def _cleanup_generations(generations: Path, current_name: str) -> None:
    """Remove abandoned staging only; retain completed generations for in-flight readers."""

    for candidate in generations.iterdir():
        if candidate.name == current_name:
            continue
        info = _lstat(candidate)
        if info is None or stat.S_ISLNK(info.st_mode):
            continue
        if stat.S_ISDIR(info.st_mode) and candidate.name.startswith(".staging-"):
            shutil.rmtree(candidate)


def build_index(
    chunks_path: Path,
    index_path: Path,
    collection_name: str = "counselbot_legal",
) -> dict[str, Any]:
    """Build and atomically select a private immutable Qdrant generation."""

    rows = _read_chunks(chunks_path)
    index_path, generations, lock_path = _prepare_index_root(index_path)
    with _exclusive_build_lock(lock_path):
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

        identifier = uuid.uuid4().hex
        staging_path = generations / f".staging-{identifier}"
        generation_name = f"generation-{identifier}"
        generation_path = generations / generation_name
        pointer_path = index_path / f".CURRENT-{identifier}.tmp"
        staging_path.mkdir(mode=0o700)
        count = 0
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

            _verify_generation(staging_path, collection_name, len(points))
            staging_path.rename(generation_path)
            generation_path.chmod(0o700)
            generations_fd = os.open(generations, os.O_RDONLY)
            try:
                os.fsync(generations_fd)
            finally:
                os.close(generations_fd)
            _write_current_pointer(pointer_path, generation_name)
            _replace_current_pointer(pointer_path, index_path / "CURRENT")
            try:
                _cleanup_generations(generations, generation_name)
            except Exception:
                pass
        finally:
            try:
                if staging_path.exists() and not staging_path.is_symlink():
                    shutil.rmtree(staging_path)
            except Exception:
                pass
            try:
                if pointer_path.exists() and not pointer_path.is_symlink():
                    pointer_path.unlink()
            except Exception:
                pass

    return {
        "collection": collection_name,
        "points": count,
        "dense_model": DENSE_MODEL,
        "sparse_model": SPARSE_MODEL,
        "dense_size": len(dense_vectors[0]),
    }


def open_retriever(index_path: Path, collection_name: str = "counselbot_legal", *, local_files_only: bool = False) -> HybridRetriever:
    generation = _resolve_current_generation(index_path)
    dense, sparse = load_models(local_files_only=local_files_only)
    reranker = load_reranker(local_files_only=local_files_only)
    client = QdrantClient(path=str(generation))
    return HybridRetriever(client, collection_name, dense, sparse, reranker)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build the local CounselBot Qdrant index")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--chunks", type=Path, required=True)
    build.add_argument("--index", type=Path, required=True)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    print(json.dumps(build_index(args.chunks, args.index)))


if __name__ == "__main__":
    main()
