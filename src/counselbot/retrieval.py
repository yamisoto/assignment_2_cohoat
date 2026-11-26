"""Local Qdrant indexing and one-call dense+sparse RRF retrieval."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import stat
import uuid
from contextlib import contextmanager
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


DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
DENSE_MODEL = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL = "Qdrant/bm25"
ALL_MATTERS = ["NONE", "MTR-017", "MTR-023", "MTR-031", "MTR-044"]
GENERATION_PATTERN = re.compile(r"generation-[0-9a-f]{32}")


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


def open_retriever(index_path: Path, collection_name: str = "counselbot_legal") -> HybridRetriever:
    generation = _resolve_current_generation(index_path)
    dense, sparse = load_models()
    return HybridRetriever(QdrantClient(path=str(generation)), collection_name, dense, sparse)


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
