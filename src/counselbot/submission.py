"""Deterministic CounselBot release archive construction and fail-closed audit."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_FIXED_TIME = (1980, 1, 1, 0, 0, 0)
_ROOT_FILES = (".gitignore", "README.md", "pyproject.toml")
_TREE_RULES = {
    "src": frozenset({".py"}),
    "tests": frozenset({".py"}),
    "docs": frozenset({".md"}),
    "scripts": frozenset({".py", ".sh"}),
    "data": frozenset({".md", ".json", ".db", ".pdf"}),
    "frontend": frozenset({".ts", ".tsx", ".mjs", ".json", ".css"}),
}
_ARTIFACTS = (
    "artifacts/chunks.jsonl",
    "artifacts/ingestion-report.json",
    "artifacts/phase-4-evaluation.json",
    "artifacts/query-report.json",
)
_EXCLUDED_PARTS = frozenset({
    ".git", ".venv", "node_modules", ".next", ".pytest_cache", ".cache",
    "__pycache__", "coverage", "htmlcov", "dist", "artifacts/final-qa",
})
_SECRET_NAME = re.compile(r"(?:^|[._-])(?:secret|token|credential|password|passwd|api[_-]?key)(?:[._-]|$)", re.IGNORECASE)
_INTENDED_SENSITIVE = frozenset({"data/veridian_legal_dataset/users_seed.json"})
_DATABASE_PATH = "data/veridian_legal_dataset/veridian_legal.db"
_MANIFEST_PATH = "SUBMISSION-MANIFEST.json"
_MAX_ENTRIES = 5_000
_MAX_ENTRY_BYTES = 20_000_000
_MAX_TOTAL_BYTES = 100_000_000
_MAX_RATIO = 200


@dataclass(frozen=True)
class SubmissionReport:
    path: Path
    sha256: str
    size: int
    file_count: int
    database_sha256: str
    extraction_path: Path | None = None


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_excluded(relative: Path) -> bool:
    parts = relative.parts
    return (
        relative.as_posix() == "artifacts/final-qa"
        or relative.as_posix().startswith("artifacts/final-qa/")
        or any(part in _EXCLUDED_PARTS or part.endswith(".egg-info") for part in parts)
    )


def _require_regular(path: Path, relative: str) -> None:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise ValueError(f"symlink is forbidden in submission input: {relative}")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"special file is forbidden in submission input: {relative}")


def collect_submission_files(root: Path) -> tuple[str, ...]:
    root = Path(root).resolve()
    selected: set[str] = set()
    for relative in _ROOT_FILES:
        path = root / relative
        _require_regular(path, relative)
        selected.add(relative)
    for tree, suffixes in _TREE_RULES.items():
        base = root / tree
        if not base.is_dir() or base.is_symlink():
            raise ValueError(f"required submission directory is unavailable: {tree}")
        for path in base.rglob("*"):
            relative_path = path.relative_to(root)
            if _is_excluded(relative_path) or path.is_dir():
                continue
            relative = relative_path.as_posix()
            _require_regular(path, relative)
            if _SECRET_NAME.search(path.name) and relative not in _INTENDED_SENSITIVE:
                raise ValueError(f"secret-looking unexpected file is forbidden: {relative}")
            if path.suffix.lower() not in suffixes:
                continue
            selected.add(relative)
    for relative in _ARTIFACTS:
        path = root / relative
        _require_regular(path, relative)
        selected.add(relative)
    index = root / "indexes/counselbot_qdrant"
    if not index.is_dir() or index.is_symlink():
        raise ValueError("required embedded index is unavailable")
    for path in index.rglob("*"):
        if path.is_dir():
            continue
        relative = path.relative_to(root).as_posix()
        _require_regular(path, relative)
        selected.add(relative)
    return tuple(sorted(selected))


def _source_commit(root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    value = result.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("source commit is not a full Git object identifier")
    return value


def _zip_info(name: str, *, executable: bool = False) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, _FIXED_TIME)
    info.create_system = 3
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
    info.flag_bits = 0
    return info


def build_submission(
    root: Path,
    output: Path,
    *,
    source_commit: str | None = None,
) -> SubmissionReport:
    root = Path(root).resolve()
    output = Path(output).resolve()
    paths = collect_submission_files(root)
    blobs = {name: (root / name).read_bytes() for name in paths}
    database_hash = _sha256(blobs[_DATABASE_PATH])
    records = [
        {"path": name, "sha256": _sha256(blobs[name]), "size": len(blobs[name])}
        for name in paths
    ]
    manifest = {
        "format": "CounselBot deterministic submission manifest v1",
        "release": {
            "phase": 8,
            "source_commit": source_commit or _source_commit(root),
            "database_path": _DATABASE_PATH,
            "database_sha256": database_hash,
            "synthetic_data": True,
            "demo_mode": "local-extractive",
        },
        "files": records,
    }
    blobs[_MANIFEST_PATH] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name in sorted(blobs):
                executable = name.startswith("scripts/") and Path(name).suffix in {".py", ".sh"}
                archive.writestr(_zip_info(name, executable=executable), blobs[name], compresslevel=9)
        os.replace(temporary, output)
    finally:
        if temporary.exists():
            temporary.unlink()
    data = output.read_bytes()
    digest = _sha256(data)
    sidecar = output.with_suffix(output.suffix + ".sha256")
    sidecar.write_text(f"{digest}  {output.name}\n", encoding="ascii")
    return SubmissionReport(output, digest, len(data), len(records), database_hash)


def _safe_name(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name or re.match(r"^[A-Za-z]:", name):
        raise ValueError(f"unsafe archive path: {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"unsafe archive path: {name!r}")
    return path


def _audit_infos(infos: list[zipfile.ZipInfo]) -> None:
    if len(infos) > _MAX_ENTRIES:
        raise ValueError("archive entry count limit exceeded")
    names: set[str] = set()
    folded: set[str] = set()
    total = 0
    for info in infos:
        _safe_name(info.filename)
        if info.filename in names:
            raise ValueError(f"duplicate archive entry: {info.filename}")
        names.add(info.filename)
        canonical = info.filename.casefold()
        if canonical in folded:
            raise ValueError(f"case collision in archive: {info.filename}")
        folded.add(canonical)
        mode = info.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        if file_type == stat.S_IFLNK:
            raise ValueError(f"symlink archive entry is forbidden: {info.filename}")
        if file_type not in {0, stat.S_IFREG} or info.is_dir():
            raise ValueError(f"special archive entry is forbidden: {info.filename}")
        if info.file_size > _MAX_ENTRY_BYTES:
            raise ValueError("archive member size limit exceeded")
        total += info.file_size
        if total > _MAX_TOTAL_BYTES:
            raise ValueError("archive total size limit exceeded")
        if info.file_size > 100_000 and info.file_size / max(info.compress_size, 1) > _MAX_RATIO:
            raise ValueError("archive member compression ratio is unsafe")
    if _MANIFEST_PATH not in names:
        raise ValueError("submission manifest is missing")


def _parse_manifest(data: bytes) -> dict:
    try:
        manifest = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("submission manifest is malformed") from exc
    if not isinstance(manifest, dict) or set(manifest) != {"format", "release", "files"}:
        raise ValueError("submission manifest schema mismatch")
    if not isinstance(manifest["files"], list) or not isinstance(manifest["release"], dict):
        raise ValueError("submission manifest schema mismatch")
    return manifest


def verify_submission(archive_path: Path, *, extract_to: Path | None = None) -> SubmissionReport:
    archive_path = Path(archive_path).resolve()
    archive_bytes = archive_path.read_bytes()
    with zipfile.ZipFile(archive_path) as archive:
        infos = archive.infolist()
        _audit_infos(infos)
        manifest = _parse_manifest(archive.read(_MANIFEST_PATH))
        records = manifest["files"]
        expected_names = {info.filename for info in infos} - {_MANIFEST_PATH}
        record_names: set[str] = set()
        for record in records:
            if not isinstance(record, dict) or set(record) != {"path", "sha256", "size"}:
                raise ValueError("submission manifest file record is malformed")
            name = record["path"]
            if not isinstance(name, str) or name in record_names:
                raise ValueError("submission manifest contains duplicate paths")
            record_names.add(name)
            data = archive.read(name) if name in expected_names else b""
            if len(data) != record["size"] or _sha256(data) != record["sha256"]:
                raise ValueError(f"manifest hash mismatch: {name}")
        if record_names != expected_names:
            raise ValueError("submission manifest entry set mismatch")
        release = manifest["release"]
        if release.get("database_path") != _DATABASE_PATH:
            raise ValueError("submission database path mismatch")
        database_hash = _sha256(archive.read(_DATABASE_PATH))
        if release.get("database_sha256") != database_hash:
            raise ValueError("submission database hash mismatch")

        if extract_to is None:
            scratch = Path(os.environ.get("TMPDIR", "/opt/data/cache/scratch"))
            extraction = Path(tempfile.mkdtemp(prefix="counselbot-submission-", dir=scratch))
        else:
            extraction = Path(extract_to).resolve()
            if extraction.exists():
                raise ValueError("private extraction target already exists")
            extraction.mkdir(parents=True, mode=0o700)
        extraction.chmod(0o700)
        root = extraction.resolve()
        for info in infos:
            relative = _safe_name(info.filename)
            target = root.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if target.resolve().parent != target.parent.resolve() or root not in target.resolve().parents:
                raise ValueError("archive extraction escaped private target")
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(target, flags, 0o600)
            try:
                with archive.open(info) as source:
                    while chunk := source.read(1024 * 1024):
                        os.write(descriptor, chunk)
            finally:
                os.close(descriptor)
        for path in root.rglob("*"):
            relative = path.relative_to(root)
            if _is_excluded(relative):
                raise ValueError(f"excluded path present after extraction: {relative.as_posix()}")

    return SubmissionReport(
        archive_path,
        _sha256(archive_bytes),
        len(archive_bytes),
        len(records),
        database_hash,
        extraction,
    )
