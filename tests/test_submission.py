from __future__ import annotations

import hashlib
import json
import stat
import warnings
import zipfile
from pathlib import Path

import pytest

from counselbot.submission import build_submission, collect_submission_files, verify_submission

ROOT = Path(__file__).resolve().parents[1]


def test_submission_build_is_byte_identical_allowlisted_and_verified(tmp_path):
    first = tmp_path / "first.zip"
    second = tmp_path / "second.zip"
    first_result = build_submission(ROOT, first, source_commit="test-commit")
    second_result = build_submission(ROOT, second, source_commit="test-commit")
    assert first.read_bytes() == second.read_bytes()
    assert first_result.sha256 == second_result.sha256 == hashlib.sha256(first.read_bytes()).hexdigest()

    report = verify_submission(first, extract_to=tmp_path / "extract")
    assert report.sha256 == first_result.sha256
    assert report.file_count > 80
    assert report.database_sha256
    with zipfile.ZipFile(first) as archive:
        names = archive.namelist()
        assert names == sorted(names)
        assert "SUBMISSION-MANIFEST.json" in names
        assert "src/counselbot/local_demo.py" in names
        assert "frontend/package-lock.json" in names
        assert "frontend/app/globals.css" in names
        assert "artifacts/chunks.jsonl" in names
        assert "indexes/counselbot_qdrant/CURRENT" in names
        assert any(name.endswith("storage.sqlite") for name in names)
        assert not any(part in {".git", ".venv", "node_modules", ".next", "dist", "__pycache__"} for name in names for part in Path(name).parts)
        assert not any(name.endswith((".pyc", ".log")) for name in names)
        manifest = json.loads(archive.read("SUBMISSION-MANIFEST.json"))
        assert manifest["release"]["source_commit"] == "test-commit"
        assert manifest["release"]["database_sha256"] == report.database_sha256
        assert len(manifest["files"]) == report.file_count


def test_builder_rejects_secret_looking_unexpected_file_even_with_unlisted_suffix():
    unexpected = ROOT / "frontend/.env.phase8-secret"
    unexpected.write_text("DO_NOT_PACKAGE=1\n", encoding="utf-8")
    try:
        with pytest.raises(ValueError, match="secret-looking unexpected file"):
            collect_submission_files(ROOT)
    finally:
        unexpected.unlink()


def write_zip(path: Path, entries: list[tuple[str, bytes, int | None]], *, compression=zipfile.ZIP_STORED):
    with zipfile.ZipFile(path, "w", compression=compression) as archive:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.compress_type = compression
            if mode is not None:
                info.external_attr = mode << 16
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr(info, data)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "C:/windows", "safe/../../escape"])
def test_verifier_rejects_traversal_and_absolute_entries(tmp_path, name):
    archive = tmp_path / "bad.zip"
    write_zip(archive, [(name, b"x", stat.S_IFREG | 0o644)])
    with pytest.raises(ValueError, match="unsafe archive path"):
        verify_submission(archive, extract_to=tmp_path / "extract")


def test_verifier_rejects_symlinks_duplicates_case_collisions_and_special_files(tmp_path):
    cases = {
        "symlink": [("link", b"target", stat.S_IFLNK | 0o777)],
        "duplicate": [("same", b"1", stat.S_IFREG | 0o644), ("same", b"2", stat.S_IFREG | 0o644)],
        "case collision": [("Readme.md", b"1", stat.S_IFREG | 0o644), ("README.md", b"2", stat.S_IFREG | 0o644)],
        "special": [("fifo", b"x", stat.S_IFIFO | 0o644)],
    }
    for expected, entries in cases.items():
        archive = tmp_path / f"{expected}.zip"
        write_zip(archive, entries)
        with pytest.raises(ValueError, match=expected):
            verify_submission(archive, extract_to=tmp_path / expected)


def test_verifier_rejects_missing_manifest_and_high_ratio_member(tmp_path):
    missing = tmp_path / "missing.zip"
    write_zip(missing, [("README.md", b"x", stat.S_IFREG | 0o644)])
    with pytest.raises(ValueError, match="manifest"):
        verify_submission(missing, extract_to=tmp_path / "missing")

    bomb = tmp_path / "bomb.zip"
    write_zip(
        bomb,
        [("huge.txt", b"0" * 1_000_000, stat.S_IFREG | 0o644)],
        compression=zipfile.ZIP_DEFLATED,
    )
    with pytest.raises(ValueError, match="compression ratio"):
        verify_submission(bomb, extract_to=tmp_path / "bomb")


def test_verifier_rejects_manifest_hash_tampering(tmp_path):
    good = tmp_path / "good.zip"
    build_submission(ROOT, good, source_commit="test-commit")
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(good) as source, zipfile.ZipFile(tampered, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename == "README.md":
                data += b"tampered"
            target.writestr(info, data)
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_submission(tampered, extract_to=tmp_path / "tampered")


def test_verifier_rejects_final_qa_runtime_artifacts_even_with_valid_manifest(tmp_path):
    database_name = "data/veridian_legal_dataset/veridian_legal.db"
    excluded_name = "artifacts/final-qa/browser.png"
    database = b"synthetic-db"
    excluded = b"runtime screenshot"
    records = [
        {"path": database_name, "size": len(database), "sha256": hashlib.sha256(database).hexdigest()},
        {"path": excluded_name, "size": len(excluded), "sha256": hashlib.sha256(excluded).hexdigest()},
    ]
    manifest = json.dumps({
        "format": "CounselBot deterministic submission manifest v1",
        "release": {"database_path": database_name, "database_sha256": hashlib.sha256(database).hexdigest()},
        "files": records,
    }).encode()
    archive = tmp_path / "excluded.zip"
    write_zip(archive, [
        ("SUBMISSION-MANIFEST.json", manifest, stat.S_IFREG | 0o644),
        (excluded_name, excluded, stat.S_IFREG | 0o644),
        (database_name, database, stat.S_IFREG | 0o644),
    ])
    with pytest.raises(ValueError, match="excluded path"):
        verify_submission(archive, extract_to=tmp_path / "excluded")
