from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import stat
import tempfile
import warnings
import zipfile
from pathlib import Path

import pytest

from counselbot.submission import build_submission, collect_submission_files, verify_submission, _approved_evidence

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = {
    "artifacts/final-qa/three-mode-retrieval.json",
    "artifacts/final-qa/three-mode-retrieval.md",
    "docs/evidence/architecture/counselbot-cloud-proposed.html",
    "docs/evidence/architecture/counselbot-cloud-proposed.svg",
}


ACCEPTANCE = "artifacts/final-qa/cloud-live-acceptance.json"


def acceptance_fixture(tmp_path, *, count=6):
    from PIL import Image
    import shutil

    fixture = tmp_path / "source"
    for name in (".gitignore", "README.md", "pyproject.toml"):
        (fixture / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, fixture / name)
    for tree in ("src", "tests", "docs", "scripts", "data", "frontend", "indexes", "artifacts"):
        shutil.copytree(ROOT / tree, fixture / tree, ignore=shutil.ignore_patterns(
            "node_modules", ".venv", "__pycache__", ".next", ".pytest_cache", "dist", "*.egg-info"))
    screenshots = {}
    target = fixture / "docs/evidence/screenshots"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        name = f"docs/evidence/screenshots/acceptance-{index}.png"
        Image.new("RGB", (640 + index, 360), (index * 20, 10, 20)).save(fixture / name)
        screenshots[name] = hashlib.sha256((fixture / name).read_bytes()).hexdigest()
    record = {
        "schema": "CounselBot cloud UI acceptance evidence v1",
        "accepted": True,
        "source_commit": "test-commit",
        "checks": {key: "pass" for key in ("cloud_document", "cloud_sql", "role_matter_isolation", "signed_out")},
        "screenshots": screenshots,
        "evidence": {name: hashlib.sha256((fixture / name).read_bytes()).hexdigest() for name in EVIDENCE},
        "attestation": {"human_attested": True, "identity": "Offline Test Operator", "date": "2026-12-23"},
    }
    evidence_path = tmp_path / "private-acceptance.json"
    evidence_path.write_text(json.dumps(record))
    return fixture, evidence_path, record


def commit_fixture(fixture, record_path):
    subprocess.run(["git", "init", "-q"], cwd=fixture, check=True)
    subprocess.run(["git", "add", "-A", "-f"], cwd=fixture, check=True)
    subprocess.run(["git", "-c", "user.name=Offline Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "fixture"], cwd=fixture, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=fixture, text=True).strip()
    record = json.loads(record_path.read_text())
    record["source_commit"] = head
    record_path.write_text(json.dumps(record))
    return head


def test_builder_rejects_fake_caller_commit(tmp_path):
    with pytest.raises(ValueError, match="commit"):
        build_submission(ROOT, tmp_path / "fake.zip", source_commit="fake-commit")
    assert not (tmp_path / "fake.zip").exists()


def test_attested_build_rejects_dirty_source_tree(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    (fixture / "README.md").write_text("dirty")
    with pytest.raises(ValueError, match="clean|source tree"):
        build_submission(fixture, tmp_path / "dirty.zip", acceptance_record=record_path)


def test_attested_build_rejects_clean_status_with_bytes_different_from_head(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    subprocess.run(["git", "update-index", "--assume-unchanged", "README.md"], cwd=fixture, check=True)
    (fixture / "README.md").write_bytes(b"not the committed README\n")
    assert not subprocess.check_output(["git", "status", "--porcelain"], cwd=fixture)
    with pytest.raises(ValueError, match="Git HEAD"):
        build_submission(fixture, tmp_path / "not-head.zip", acceptance_record=record_path)
    assert not (tmp_path / "not-head.zip").exists()


def test_attested_verifier_rejects_archive_matching_disguised_worktree_not_head(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    original = tmp_path / "original.zip"
    build_submission(fixture, original, acceptance_record=record_path)
    subprocess.run(["git", "update-index", "--assume-unchanged", "README.md"], cwd=fixture, check=True)
    forged_readme = b"disguised worktree\n"
    (fixture / "README.md").write_bytes(forged_readme)
    assert not subprocess.check_output(["git", "status", "--porcelain"], cwd=fixture)
    forged = tmp_path / "forged.zip"
    with zipfile.ZipFile(original) as source, zipfile.ZipFile(forged, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename == "README.md":
                data = forged_readme
            elif info.filename == "SUBMISSION-MANIFEST.json":
                manifest = json.loads(data)
                for record in manifest["files"]:
                    if record["path"] == "README.md":
                        record.update(size=len(forged_readme), sha256=hashlib.sha256(forged_readme).hexdigest())
                data = json.dumps(manifest).encode()
            target.writestr(info, data)
    with pytest.raises(ValueError, match="Git HEAD"):
        verify_submission(forged, source_root=fixture, extract_to=tmp_path / "extract")
    assert not (tmp_path / "extract").exists()


def test_attested_verifier_rejects_unspecified_archive_file_type(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    original = tmp_path / "original.zip"
    build_submission(fixture, original, acceptance_record=record_path)
    forged = tmp_path / "typeless.zip"
    with zipfile.ZipFile(original) as source, zipfile.ZipFile(forged, "w") as target:
        for info in source.infolist():
            if info.filename == "README.md":
                info.external_attr = 0o644 << 16
            target.writestr(info, source.read(info))
    with pytest.raises(ValueError, match="type|regular"):
        verify_submission(forged, source_root=fixture, extract_to=tmp_path / "extract")


def test_attested_build_rejects_ignored_untracked_source(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    (fixture / ".git/info/exclude").write_text("src/ignored_extra.py\n")
    (fixture / "src/ignored_extra.py").write_text("print('untracked')\n")
    assert not subprocess.check_output(["git", "status", "--porcelain"], cwd=fixture)
    with pytest.raises(ValueError, match="Git HEAD"):
        build_submission(fixture, tmp_path / "ignored.zip", acceptance_record=record_path)


def test_attested_build_requires_human_identity_date_and_flag(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    record = json.loads(record_path.read_text())
    del record["attestation"]
    record_path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="attestation"):
        build_submission(fixture, tmp_path / "unattested.zip", acceptance_record=record_path)


def test_synthetic_attestation_is_not_independent_live_verification(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    record = json.loads(record_path.read_text())
    record["attestation"] = {"human_attested": True, "identity": "Offline Test Operator",
                             "date": "2026-12-23"}
    record_path.write_text(json.dumps(record))
    candidate = tmp_path / "synthetic.zip"
    build_submission(fixture, candidate, acceptance_record=record_path)
    with zipfile.ZipFile(candidate) as archive:
        release = json.loads(archive.read("SUBMISSION-MANIFEST.json"))["release"]
        assert release["cloud_mode"] == "operator-attested-live-ui"
        assert release["live_acceptance"] is True
    report = verify_submission(candidate, source_root=fixture)
    assert "integrity" in report.provenance_note.lower()
    assert "not" in report.provenance_note.lower()
    assert "provenance" in report.provenance_note.lower()


def test_verifier_requires_live_git_source_for_attested_archive(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    candidate = tmp_path / "attested.zip"
    build_submission(fixture, candidate, acceptance_record=record_path)
    with pytest.raises(ValueError, match="source_root"):
        verify_submission(candidate, extract_to=tmp_path / "no-source")
    assert not (tmp_path / "no-source").exists()
    (fixture / "README.md").write_text("dirty")
    with pytest.raises(ValueError, match="clean"):
        verify_submission(candidate, source_root=fixture, extract_to=tmp_path / "dirty-source")
    assert not (tmp_path / "dirty-source").exists()


def test_generated_dist_does_not_dirty_attested_source(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    (fixture / "dist").mkdir()
    (fixture / "dist/previous.zip").write_bytes(b"not a source file")
    candidate = tmp_path / "attested.zip"
    build_submission(fixture, candidate, acceptance_record=record_path)
    verify_submission(candidate, source_root=fixture, extract_to=tmp_path / "extract")


def test_verification_cli_discloses_integrity_not_live_provenance(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    candidate = tmp_path / "attested.zip"
    build_submission(fixture, candidate, acceptance_record=record_path)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/verify_submission.py"), str(candidate),
         "--source-root", str(fixture), "--extract-to", str(tmp_path / "cli-extract")],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    output = result.stdout.lower()
    assert "integrity" in output and "not live ui provenance" in output
    assert (tmp_path / "cli-extract").is_dir()


def test_cloud_release_requires_explicit_record_and_six_screenshots(tmp_path):
    fixture, record_path, record = acceptance_fixture(tmp_path, count=5)
    record["source_commit"] = commit_fixture(fixture, record_path)
    with pytest.raises(ValueError, match="six|screenshots"):
        build_submission(fixture, tmp_path / "reject.zip", acceptance_record=record_path)
    assert not (tmp_path / "reject.zip").exists()
    record["accepted"] = False
    record_path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="acceptance"):
        build_submission(fixture, tmp_path / "reject.zip", acceptance_record=record_path)


def test_cloud_release_synthetic_private_evidence_round_trip(tmp_path):
    fixture, record_path, record = acceptance_fixture(tmp_path)
    record["source_commit"] = commit_fixture(fixture, record_path)
    candidate = tmp_path / "synthetic.zip"
    build_submission(fixture, candidate, acceptance_record=record_path)
    verify_submission(candidate, extract_to=tmp_path / "extract", source_root=fixture)
    with zipfile.ZipFile(candidate) as archive:
        manifest = json.loads(archive.read("SUBMISSION-MANIFEST.json"))
        assert manifest["release"]["cloud_mode"] == "operator-attested-live-ui"
        assert manifest["release"]["live_acceptance"] is True
        assert json.loads(archive.read(ACCEPTANCE)) == record


def test_valid_private_attestation_sets_live_acceptance_true(tmp_path):
    fixture, record_path, record = acceptance_fixture(tmp_path)
    commit = commit_fixture(fixture, record_path)
    candidate = tmp_path / "private-synthetic.zip"
    build_submission(fixture, candidate, acceptance_record=record_path)
    with zipfile.ZipFile(candidate) as archive:
        assert json.loads(archive.read(ACCEPTANCE))["source_commit"] == commit
        release = json.loads(archive.read("SUBMISSION-MANIFEST.json"))["release"]
        assert release["cloud_mode"] == "operator-attested-live-ui"
        assert release["live_acceptance"] is True
    assert record["attestation"]["human_attested"] is True
    assert len(set(record["screenshots"].values())) == 6
    verify_submission(candidate, source_root=fixture, extract_to=tmp_path / "verified")


@pytest.mark.parametrize("spoofed", [False, None, "true"])
def test_verifier_rejects_spoofed_false_or_nontyped_attested_flag(tmp_path, spoofed):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    valid = tmp_path / "valid.zip"
    build_submission(fixture, valid, acceptance_record=record_path)
    forged = tmp_path / "forged.zip"
    with zipfile.ZipFile(valid) as source, zipfile.ZipFile(forged, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename == "SUBMISSION-MANIFEST.json":
                manifest = json.loads(data)
                manifest["release"]["live_acceptance"] = spoofed
                data = json.dumps(manifest).encode()
            target.writestr(info, data)
    with pytest.raises(ValueError, match="cloud live acceptance status mismatch"):
        verify_submission(forged, source_root=fixture, extract_to=tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


def test_cloud_release_rejects_spoofed_or_tampered_evidence(tmp_path):
    fixture, record_path, record = acceptance_fixture(tmp_path)
    record["source_commit"] = commit_fixture(fixture, record_path)
    candidate = tmp_path / "spoof.zip"
    for alteration in (
        lambda r: r["checks"].update(cloud_document="fail"),
        lambda r: r["screenshots"].update({next(iter(r["screenshots"])): "0" * 64}),
        lambda r: r["evidence"].update({next(iter(r["evidence"])): "0" * 64}),
        lambda r: r.update(provider_response={"secret": "forbidden"}),
        lambda r: r.update(source_commit="other-commit"),
    ):
        spoof = json.loads(json.dumps(record))
        alteration(spoof)
        record_path.write_text(json.dumps(spoof))
        with pytest.raises(ValueError, match="acceptance|evidence|hash|commit"):
            build_submission(fixture, candidate, acceptance_record=record_path)
        assert not candidate.exists()


def test_cloud_release_rejects_repeated_screenshot_bytes(tmp_path):
    fixture, record_path, record = acceptance_fixture(tmp_path)
    names = list(record["screenshots"])
    (fixture / names[1]).write_bytes((fixture / names[0]).read_bytes())
    record["screenshots"][names[1]] = record["screenshots"][names[0]]
    record["source_commit"] = commit_fixture(fixture, record_path)
    record_path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="distinct|screenshots"):
        build_submission(fixture, tmp_path / "duplicate.zip", acceptance_record=record_path)


def test_cloud_release_rejects_tiny_decoded_images_as_ui_screenshots(tmp_path):
    from PIL import Image

    fixture, record_path, record = acceptance_fixture(tmp_path)
    name = next(iter(record["screenshots"]))
    Image.new("RGB", (2, 3), "red").save(fixture / name)
    record["screenshots"][name] = hashlib.sha256((fixture / name).read_bytes()).hexdigest()
    record["source_commit"] = commit_fixture(fixture, record_path)
    record_path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="screenshot"):
        build_submission(fixture, tmp_path / "tiny.zip", acceptance_record=record_path)


def test_verifier_rejects_manifest_claim_without_acceptance_member(tmp_path):
    good = tmp_path / "pending.zip"
    build_submission(ROOT, good)
    bad = tmp_path / "false-claim.zip"
    with zipfile.ZipFile(good) as source, zipfile.ZipFile(bad, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename == "SUBMISSION-MANIFEST.json":
                manifest = json.loads(data)
                manifest["release"].update(cloud_mode="accepted-live-ui", live_acceptance=True)
                data = json.dumps(manifest).encode()
            target.writestr(info, data)
    with pytest.raises(ValueError, match="live acceptance"):
        verify_submission(bad, extract_to=tmp_path / "extract")


def test_verifier_rejects_bare_true_claim_without_evidence(tmp_path):
    database_name = "data/veridian_legal_dataset/veridian_legal.db"
    database = b"synthetic-db"
    manifest = json.dumps({
        "format": "CounselBot deterministic submission manifest v1",
        "release": {"database_path": database_name, "database_sha256": hashlib.sha256(database).hexdigest(),
                    "cloud_mode": "accepted-live-ui", "live_acceptance": True},
        "files": [{"path": database_name, "size": len(database), "sha256": hashlib.sha256(database).hexdigest()}],
    }).encode()
    candidate = tmp_path / "bare.zip"
    write_zip(candidate, [("SUBMISSION-MANIFEST.json", manifest, stat.S_IFREG | 0o644),
                          (database_name, database, stat.S_IFREG | 0o644)])
    with pytest.raises(ValueError, match="live acceptance"):
        verify_submission(candidate, extract_to=tmp_path / "extract")


def test_historical_local_archive_remains_immutable():
    historical = ROOT / "dist/CounselBot-Phase8-Submission.zip"
    assert hashlib.sha256(historical.read_bytes()).hexdigest() == "9dd29339f0ce3071cbedbc797892238125e2321bcce1fe2680a4db24050e817e"


def test_private_candidate_includes_only_approved_evidence_and_pending_cloud_status():
    with tempfile.TemporaryDirectory(dir="/opt/data/cache/scratch") as private:
        candidate = Path(private) / "candidate.zip"
        build_submission(ROOT, candidate)
        report = verify_submission(candidate, extract_to=Path(private) / "extract")
        with zipfile.ZipFile(candidate) as archive:
            names = set(archive.namelist())
            assert EVIDENCE <= names
            assert not any(name.startswith("artifacts/final-qa/") for name in names - EVIDENCE)
            assert not any(name.startswith("docs/evidence/architecture/") for name in names - EVIDENCE)
            for name in EVIDENCE:
                assert archive.read(name) == (ROOT / name).read_bytes()
            manifest = json.loads(archive.read("SUBMISSION-MANIFEST.json"))
            assert EVIDENCE <= {entry["path"] for entry in manifest["files"]}
            assert manifest["release"]["cloud_mode"] == "proposed-pending-live-acceptance"
            assert manifest["release"]["live_acceptance"] is False
        assert report.file_count == len(names) - 1


def test_unapproved_evidence_cannot_be_extracted_even_with_correct_hashes(tmp_path):
    database_name = "data/veridian_legal_dataset/veridian_legal.db"
    for excluded_name in (
        "artifacts/final-qa/private-secret.json",
        "docs/evidence/architecture/unapproved.svg",
        "docs/evidence/screenshots/token.png",
    ):
        database, excluded = b"synthetic-db", b"not an image"
        records = [
            {"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in ((database_name, database), (excluded_name, excluded))
        ]
        manifest = json.dumps({"format": "CounselBot deterministic submission manifest v1",
                               "release": {"database_path": database_name, "database_sha256": hashlib.sha256(database).hexdigest()},
                               "files": records}).encode()
        candidate = tmp_path / (excluded_name.replace("/", "-") + ".zip")
        write_zip(candidate, [("SUBMISSION-MANIFEST.json", manifest, stat.S_IFREG | 0o644),
                              (excluded_name, excluded, stat.S_IFREG | 0o644),
                              (database_name, database, stat.S_IFREG | 0o644)])
        with pytest.raises(ValueError, match="excluded|image|allowlist"):
            verify_submission(candidate, extract_to=tmp_path / (candidate.stem + "-extract"))


def test_screenshot_allowlist_checks_extension_size_symlinks_and_decoded_contents(tmp_path):
    from PIL import Image

    folder = tmp_path / "docs/evidence/screenshots"
    folder.mkdir(parents=True)
    for extension, fmt in (("png", "PNG"), ("jpg", "JPEG")):
        path = folder / f"approved.{extension}"
        Image.new("RGB", (2, 2), "red").save(path, format=fmt)
        assert _approved_evidence(tmp_path, path.relative_to(tmp_path).as_posix())
    fake = folder / "fake.png"
    fake.write_bytes(b"\x89PNG\r\n\x1a\nnot a real PNG")
    assert not _approved_evidence(tmp_path, "docs/evidence/screenshots/fake.png")
    wrong_extension = folder / "fake.gif"
    wrong_extension.write_bytes((folder / "approved.png").read_bytes())
    assert not _approved_evidence(tmp_path, "docs/evidence/screenshots/fake.gif")
    secret = folder / "api_key.jpg"
    secret.write_bytes((folder / "approved.jpg").read_bytes())
    assert not _approved_evidence(tmp_path, "docs/evidence/screenshots/api_key.jpg")
    link = folder / "link.png"
    link.symlink_to(folder / "approved.png")
    assert not _approved_evidence(tmp_path, "docs/evidence/screenshots/link.png")
    oversized = folder / "oversized.png"
    with oversized.open("wb") as stream:
        stream.truncate(20_000_001)
    assert not _approved_evidence(tmp_path, "docs/evidence/screenshots/oversized.png")
    assert not _approved_evidence(tmp_path, "docs/evidence/screenshots/nested/approved.png")


def test_verifier_rejects_false_cloud_live_acceptance(tmp_path):
    good = tmp_path / "good.zip"
    build_submission(ROOT, good)
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(good) as source, zipfile.ZipFile(bad, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename == "SUBMISSION-MANIFEST.json":
                manifest = json.loads(data)
                manifest["release"]["live_acceptance"] = True
                data = json.dumps(manifest).encode()
            target.writestr(info, data)
    with pytest.raises(ValueError, match="live acceptance"):
        verify_submission(bad, extract_to=tmp_path / "bad-extract")


def test_submission_build_is_byte_identical_allowlisted_and_verified(tmp_path):
    fixture, record_path, _ = acceptance_fixture(tmp_path)
    commit_fixture(fixture, record_path)
    first = tmp_path / "first.zip"
    second = tmp_path / "second.zip"
    first_result = build_submission(fixture, first)
    second_result = build_submission(fixture, second)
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
        assert manifest["release"]["source_commit"] == subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=fixture, text=True).strip()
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
    build_submission(ROOT, good)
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
