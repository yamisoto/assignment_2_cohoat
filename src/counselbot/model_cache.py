"""Explicit, integrity-recorded provisioning for offline FastEmbed runtime models."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from .retrieval import DENSE_MODEL, RERANK_MODEL, SPARSE_MODEL

_MANIFEST_NAME = "counselbot-model-cache-manifest.json"
_MANIFEST_FORMAT = "CounselBot FastEmbed cache manifest v1"


@dataclass(frozen=True)
class ModelSpec:
    purpose: str
    identifier: str
    source_repository: str
    model_file: str
    license: str

    def as_manifest_record(self) -> dict[str, str]:
        return asdict(self)


MODEL_SPECS = (
    ModelSpec("dense", DENSE_MODEL, "Qdrant/bge-small-en-v1.5-onnx-Q", "model_optimized.onnx", "mit"),
    ModelSpec("sparse", SPARSE_MODEL, "Qdrant/bm25", "config.json", "apache-2.0"),
    ModelSpec("reranker", RERANK_MODEL, "Xenova/ms-marco-MiniLM-L-6-v2", "onnx/model.onnx", "apache-2.0"),
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _load_model(spec: ModelSpec, *, local_files_only: bool) -> object:
    if spec.purpose == "dense":
        from fastembed import TextEmbedding

        return TextEmbedding(model_name=spec.identifier, local_files_only=local_files_only)
    if spec.purpose == "sparse":
        from fastembed import SparseTextEmbedding

        return SparseTextEmbedding(model_name=spec.identifier, local_files_only=local_files_only)
    if spec.purpose == "reranker":
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        return TextCrossEncoder(model_name=spec.identifier, local_files_only=local_files_only)
    raise RuntimeError(f"unsupported model purpose: {spec.purpose}")


def _validated_cache_root(cache: Path, *, create: bool) -> Path:
    cache = Path(cache).absolute()
    try:
        info = cache.lstat()
    except FileNotFoundError:
        if not create:
            return cache
        cache.mkdir(parents=True, mode=0o700)
        info = cache.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise RuntimeError("model cache root must not be a symlink")
    if not stat.S_ISDIR(info.st_mode):
        raise RuntimeError("model cache root must be a directory")
    return cache.resolve()


def _regular_cache_files(cache: Path) -> list[Path]:
    files: list[Path] = []
    cache_root = cache.resolve()
    for path in cache.rglob("*"):
        relative = path.relative_to(cache)
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            try:
                target = path.resolve(strict=True)
            except OSError as exc:
                raise RuntimeError(f"model cache symlink is broken: {relative.as_posix()}") from exc
            if cache_root not in target.parents or not target.is_file():
                raise RuntimeError(f"model cache symlink escape is forbidden: {relative.as_posix()}")
            files.append(path)
            continue
        if stat.S_ISREG(info.st_mode) and relative.as_posix() == _MANIFEST_NAME:
            continue
        if stat.S_ISREG(info.st_mode):
            files.append(path)
        elif not stat.S_ISDIR(info.st_mode):
            raise RuntimeError(f"model cache contains a special file: {relative.as_posix()}")
    return sorted(files, key=lambda path: path.relative_to(cache).as_posix())


@contextmanager
def _cache_environment(cache: Path, *, offline: bool) -> Iterator[None]:
    names = ("FASTEMBED_CACHE_PATH", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
    previous = {name: os.environ.get(name) for name in names}
    try:
        os.environ["FASTEMBED_CACHE_PATH"] = str(cache)
        if offline:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
        else:
            os.environ.pop("HF_HUB_OFFLINE", None)
            os.environ.pop("TRANSFORMERS_OFFLINE", None)
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def provision_model_cache(cache: Path, *, allow_network: bool) -> Path:
    """Acquire exactly the pinned models after explicit network authorization."""
    if not allow_network:
        raise PermissionError("model acquisition requires explicit --allow-network authorization")
    cache = _validated_cache_root(cache, create=True)
    cache.chmod(0o700)
    with _cache_environment(cache, offline=False):
        for spec in MODEL_SPECS:
            _load_model(spec, local_files_only=False)

    records = [
        {
            "path": path.relative_to(cache).as_posix(),
            "size": path.stat().st_size,
            "sha256": _sha256(path),
        }
        for path in _regular_cache_files(cache)
    ]
    if not records:
        raise RuntimeError("model acquisition produced an empty cache")
    manifest = {
        "format": _MANIFEST_FORMAT,
        "fastembed_version": importlib.metadata.version("fastembed"),
        "models": [spec.as_manifest_record() for spec in MODEL_SPECS],
        "files": records,
    }
    target = cache / _MANIFEST_NAME
    temporary = cache / f".{_MANIFEST_NAME}.tmp"
    temporary.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    os.replace(temporary, target)
    verify_model_cache(cache)
    return target


def verify_model_cache(cache: Path) -> None:
    """Fail closed on identity/hash drift, then prove all models load offline."""
    cache = _validated_cache_root(cache, create=False)
    manifest_path = cache / _MANIFEST_NAME
    try:
        manifest_info = manifest_path.lstat()
        if not stat.S_ISREG(manifest_info.st_mode):
            raise RuntimeError("model cache manifest must be a regular file")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except RuntimeError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("model cache manifest is missing or malformed") from exc
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {"format", "fastembed_version", "models", "files"}
        or manifest["format"] != _MANIFEST_FORMAT
        or manifest["fastembed_version"] != importlib.metadata.version("fastembed")
        or manifest["models"] != [spec.as_manifest_record() for spec in MODEL_SPECS]
        or not isinstance(manifest["files"], list)
    ):
        raise RuntimeError("model cache manifest identity check failed")

    expected_paths: set[str] = set()
    for record in manifest["files"]:
        if not isinstance(record, dict) or set(record) != {"path", "size", "sha256"}:
            raise RuntimeError("model cache manifest file record is malformed")
        relative = PurePosixPath(record["path"] if isinstance(record["path"], str) else "")
        if relative.is_absolute() or not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
            raise RuntimeError("model cache manifest path is unsafe")
        name = relative.as_posix()
        if name in expected_paths:
            raise RuntimeError("model cache manifest contains duplicate paths")
        expected_paths.add(name)
        path = cache.joinpath(*relative.parts)
        try:
            info = path.lstat()
        except OSError as exc:
            raise RuntimeError(f"model cache integrity check failed: {name}") from exc
        safe_file = stat.S_ISREG(info.st_mode)
        if stat.S_ISLNK(info.st_mode):
            try:
                target = path.resolve(strict=True)
                safe_file = cache in target.parents and target.is_file()
            except OSError:
                safe_file = False
        if (
            not safe_file
            or path.stat().st_size != record["size"]
            or _sha256(path) != record["sha256"]
        ):
            raise RuntimeError(f"model cache integrity check failed: {name}")
    actual_paths = {path.relative_to(cache).as_posix() for path in _regular_cache_files(cache)}
    if actual_paths != expected_paths:
        raise RuntimeError("model cache integrity check failed: file set differs")

    with _cache_environment(cache, offline=True):
        for spec in MODEL_SPECS:
            _load_model(spec, local_files_only=True)
