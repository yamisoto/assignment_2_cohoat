"""Deterministic CounselBot release archive construction and fail-closed audit."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from datetime import date
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath

from PIL import Image, UnidentifiedImageError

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
_EVIDENCE_FILES = frozenset({
    "artifacts/final-qa/three-mode-retrieval.json",
    "artifacts/final-qa/three-mode-retrieval.md",
    "docs/evidence/architecture/counselbot-cloud-proposed.html",
    "docs/evidence/architecture/counselbot-cloud-proposed.svg",
})
_SCREENSHOT_DIR = "docs/evidence/screenshots/"
_ACCEPTANCE_PATH = "artifacts/final-qa/cloud-live-acceptance.json"
_ACCEPTANCE_SCHEMA = "CounselBot cloud UI acceptance evidence v1"
_ACCEPTANCE_CHECKS = frozenset({"cloud_document", "cloud_sql", "role_matter_isolation", "signed_out"})
_MAX_ACCEPTANCE_BYTES = 20_000
_EXCLUDED_PARTS = frozenset({
    ".git", ".venv", "node_modules", ".next", ".pytest_cache", ".cache",
    "__pycache__", "coverage", "htmlcov", "dist",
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
    provenance_note: str = "Image hashes prove integrity, not live UI provenance or independent verification."


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_excluded(relative: Path) -> bool:
    parts = relative.parts
    return any(part in _EXCLUDED_PARTS or part.endswith(".egg-info") for part in parts)


def _restricted_evidence(name: str) -> bool:
    return name.startswith("artifacts/final-qa/") or name.startswith("docs/evidence/")


def _valid_screenshot(data: bytes, suffix: str) -> bool:
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format != {".png": "PNG", ".jpg": "JPEG"}[suffix]:
                return False
            image.verify()
        with Image.open(BytesIO(data)) as image:
            image.load()
        return True
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        return False


def _approved_evidence(root: Path, name: str, *, data: bytes | None = None) -> bool:
    if name in _EVIDENCE_FILES:
        return True
    if not name.startswith(_SCREENSHOT_DIR):
        return False
    filename = name[len(_SCREENSHOT_DIR):]
    if not filename or "/" in filename or _SECRET_NAME.search(filename):
        return False
    suffix = Path(filename).suffix.lower()
    if suffix not in {".png", ".jpg"}:
        return False
    if data is None:
        path = root / name
        if any(parent.is_symlink() for parent in (root / "docs", root / "docs/evidence", root / "docs/evidence/screenshots")):
            return False
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_ENTRY_BYTES:
            return False
        data = path.read_bytes()
    return len(data) <= _MAX_ENTRY_BYTES and _valid_screenshot(data, suffix)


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
            if _restricted_evidence(relative):
                if _approved_evidence(root, relative):
                    _require_regular(path, relative)
                    selected.add(relative)
                continue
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
    for relative in _EVIDENCE_FILES:
        path = root / relative
        _require_regular(path, relative)
        if path.stat().st_size > _MAX_ENTRY_BYTES:
            raise ValueError(f"evidence member size limit exceeded: {relative}")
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


def _clean_source(root: Path, blobs: dict[str, bytes] | None = None) -> str:
    """Require the actual Git worktree, not a caller-declared source snapshot."""
    root = root.resolve()
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root,
                         capture_output=True, text=True, check=True).stdout.strip()
    if Path(top).resolve() != root:
        raise ValueError("source tree must be the exact Git repository root")
    status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                            cwd=root, capture_output=True, check=True).stdout
    if status:
        raise ValueError("accepted claim requires a clean exact source tree")
    commit = _source_commit(root)
    if blobs is not None:
        _match_head_sources(root, commit, blobs)
    return commit


def _match_head_sources(root: Path, commit: str, blobs: dict[str, bytes]) -> None:
    """Compare the exact distributable path set and bytes to HEAD, not the index."""
    listing = subprocess.run(["git", "ls-tree", "-rz", "--full-tree", commit],
                             cwd=root, capture_output=True, check=True).stdout
    entries = {}
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        metadata, raw_name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.split(b" ")
        name = os.fsdecode(raw_name)
        entries[name] = (mode, kind, oid)
    expected = set(collect_submission_files(root))
    if set(blobs) != expected:
        raise ValueError("archive source tree differs from Git HEAD: unexpected or missing entries")
    for name in expected:
        if name not in entries:
            raise ValueError(f"archive source tree differs from Git HEAD: untracked or missing {name}")
        mode, kind, _ = entries[name]
        if kind != b"blob" or mode not in {b"100644", b"100755"}:
            raise ValueError(f"archive source tree differs from Git HEAD: non-regular {name}")
        path = root / name
        for parent in path.parents:
            if parent == root:
                break
            if parent.is_symlink():
                raise ValueError(f"archive source tree differs from Git HEAD: symlink parent {name}")
        _require_regular(path, name)
        if path.read_bytes() != blobs[name]:
            raise ValueError(f"archive source tree differs from Git HEAD: worktree {name}")
    names = sorted(expected)
    oids = b"".join(entries[name][2] + b"\n" for name in names)
    objects = subprocess.run(["git", "cat-file", "--batch"], cwd=root,
                             input=oids, capture_output=True, check=True).stdout
    offset = 0
    for name in names:
        header_end = objects.find(b"\n", offset)
        if header_end < 0:
            raise ValueError(f"Git HEAD blob unavailable: {name}")
        header = objects[offset:header_end].split(b" ")
        if len(header) != 3 or header[0] != entries[name][2] or header[1] != b"blob":
            raise ValueError(f"Git HEAD blob type mismatch: {name}")
        size = int(header[2])
        start = header_end + 1
        end = start + size
        if objects[start:end] != blobs[name] or objects[end:end + 1] != b"\n":
            raise ValueError(f"archive source tree differs from Git HEAD: {name}")
        offset = end + 1
    if offset != len(objects):
        raise ValueError("Git HEAD blob stream contains unexpected entries")


def _zip_info(name: str, *, executable: bool = False) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, _FIXED_TIME)
    info.create_system = 3
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
    info.flag_bits = 0
    return info


def _acceptance_evidence(data: bytes, blobs: dict[str, bytes], source_commit: str) -> None:
    """Validate only bounded, hash-bound assertions; never package provider bodies."""
    if len(data) > _MAX_ACCEPTANCE_BYTES:
        raise ValueError("acceptance evidence size limit exceeded")
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate acceptance evidence key")
            result[key] = value
        return result
    try:
        record = json.loads(data, object_pairs_hook=unique_pairs,
                            parse_constant=lambda value: (_ for _ in ()).throw(ValueError("nonfinite acceptance evidence")))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("malformed acceptance evidence") from exc
    if not isinstance(record, dict) or set(record) != {
        "schema", "accepted", "source_commit", "checks", "screenshots", "evidence", "attestation"
    } or record["schema"] != _ACCEPTANCE_SCHEMA or record["accepted"] is not True:
        raise ValueError("acceptance evidence schema, attestation or status mismatch")
    if record["source_commit"] != source_commit:
        raise ValueError("acceptance source commit mismatch")
    attestation = record["attestation"]
    if not isinstance(attestation, dict) or set(attestation) != {"human_attested", "identity", "date"} \
            or attestation["human_attested"] is not True \
            or not isinstance(attestation["identity"], str) or not attestation["identity"].strip() \
            or not isinstance(attestation["date"], str):
        raise ValueError("explicit human attestation flag, identity and date required")
    try:
        date.fromisoformat(attestation["date"])
    except ValueError as exc:
        raise ValueError("human attestation date must be ISO format") from exc
    checks = record["checks"]
    if not isinstance(checks, dict) or set(checks) != _ACCEPTANCE_CHECKS or any(value != "pass" for value in checks.values()):
        raise ValueError("acceptance checks incomplete")
    screenshots = record["screenshots"]
    if not isinstance(screenshots, dict) or len(screenshots) < 6:
        raise ValueError("acceptance requires six distinct screenshots")
    if not isinstance(record["evidence"], dict) or set(record["evidence"]) != _EVIDENCE_FILES:
        raise ValueError("acceptance retrieval/diagram evidence incomplete")
    for name, digest in {**screenshots, **record["evidence"]}.items():
        if not isinstance(name, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("acceptance evidence hash malformed")
        if name not in blobs or _sha256(blobs[name]) != digest:
            raise ValueError("acceptance evidence hash mismatch")
    if len(set(screenshots.values())) != len(screenshots):
        raise ValueError("acceptance requires six distinct screenshots")
    for name in screenshots:
        if not name.startswith(_SCREENSHOT_DIR) or not _approved_evidence(Path("."), name, data=blobs[name]):
            raise ValueError("acceptance screenshot is invalid")
        with Image.open(BytesIO(blobs[name])) as image:
            if image.width < 640 or image.height < 360:
                raise ValueError("acceptance screenshot dimensions are insufficient")


def build_submission(
    root: Path,
    output: Path,
    *,
    source_commit: str | None = None,
    acceptance_record: Path | None = None,
) -> SubmissionReport:
    root = Path(root).resolve()
    output = Path(output).resolve()
    paths = collect_submission_files(root)
    blobs = {name: (root / name).read_bytes() for name in paths}
    commit = _source_commit(root)
    if source_commit is not None and source_commit != commit:
        raise ValueError("caller source commit does not match Git HEAD")
    if acceptance_record is not None:
        if _clean_source(root, blobs) != commit:
            raise ValueError("Git HEAD changed during attested archive construction")
        record_path = Path(acceptance_record)
        _require_regular(record_path, "acceptance record")
        if record_path.stat().st_size > _MAX_ACCEPTANCE_BYTES:
            raise ValueError("acceptance evidence size limit exceeded")
        record_bytes = record_path.read_bytes()
        _acceptance_evidence(record_bytes, blobs, commit)
        blobs[_ACCEPTANCE_PATH] = record_bytes
    database_hash = _sha256(blobs[_DATABASE_PATH])
    records = [
        {"path": name, "sha256": _sha256(blobs[name]), "size": len(blobs[name])}
        for name in sorted(blobs)
    ]
    manifest = {
        "format": "CounselBot deterministic submission manifest v1",
        "release": {
            "phase": 8,
            "source_commit": commit,
            "database_path": _DATABASE_PATH,
            "database_sha256": database_hash,
            "synthetic_data": True,
            "demo_mode": "local-extractive",
            "cloud_mode": "operator-attested-live-ui" if acceptance_record is not None else "proposed-pending-live-acceptance",
            "live_acceptance": acceptance_record is not None,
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


def verify_submission(archive_path: Path, *, extract_to: Path | None = None,
                      source_root: Path | None = None) -> SubmissionReport:
    archive_path = Path(archive_path).resolve()
    archive_bytes = archive_path.read_bytes()
    with zipfile.ZipFile(archive_path) as archive:
        infos = archive.infolist()
        _audit_infos(infos)
        manifest = _parse_manifest(archive.read(_MANIFEST_PATH))
        records = manifest["files"]
        expected_names = {info.filename for info in infos} - {_MANIFEST_PATH}
        for name in expected_names:
            if name == _ACCEPTANCE_PATH:
                continue
            if _restricted_evidence(name) and not _approved_evidence(Path("."), name, data=archive.read(name)):
                raise ValueError(f"excluded path or invalid image: {name}")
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
        if _ACCEPTANCE_PATH in expected_names:
            if release.get("cloud_mode") != "operator-attested-live-ui" or release.get("live_acceptance") is not True:
                raise ValueError("cloud live acceptance status mismatch")
            if source_root is None:
                raise ValueError("accepted claim requires source_root for Git HEAD verification")
            if any(stat.S_IFMT(info.external_attr >> 16) != stat.S_IFREG for info in infos):
                raise ValueError("attested archive requires explicit regular file type")
            actual_commit = _clean_source(Path(source_root),
                                          {name: archive.read(name) for name in expected_names if name != _ACCEPTANCE_PATH})
            if release.get("source_commit") != actual_commit:
                raise ValueError("acceptance source commit differs from Git HEAD")
            _acceptance_evidence(archive.read(_ACCEPTANCE_PATH),
                                 {name: archive.read(name) for name in expected_names if name != _ACCEPTANCE_PATH},
                                 release.get("source_commit"))
        elif (release.get("live_acceptance") is True or release.get("cloud_mode") in {"accepted-live-ui", "operator-attested-live-ui"}
              or (_EVIDENCE_FILES & expected_names and (
                  release.get("cloud_mode") != "proposed-pending-live-acceptance"
                  or release.get("live_acceptance") is not False))):
            raise ValueError("cloud live acceptance is unverified")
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
