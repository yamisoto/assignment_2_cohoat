import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from counselbot.manifest import ManifestError, load_manifest


DATASET = Path(__file__).parents[1] / "data" / "veridian_legal_dataset"


def test_supplied_manifest_validates_all_documents():
    entries = load_manifest(DATASET / "manifest.json", DATASET)
    assert len(entries) == 19
    assert len({entry.doc_id for entry in entries}) == 19
    assert all(entry.resolved_path.is_file() for entry in entries)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda item: item.update(collection="unknown"),
        lambda item: item.update(access_roles=["unknown"]),
        lambda item: item.update(matter_id="MTR-999"),
        lambda item: item.pop("access_roles"),
        lambda item: item.update(format="docx"),
        lambda item: item.update(extra="forbidden"),
    ],
)
def test_malformed_manifest_entries_are_rejected(tmp_path, mutation):
    source = json.loads((DATASET / "manifest.json").read_text())
    mutation(source[0])
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(source))
    with pytest.raises(ManifestError):
        load_manifest(manifest, DATASET)


@pytest.mark.parametrize("bad_path", ["../manifest.json", "/etc/passwd", "documents/../../manifest.json"])
def test_manifest_rejects_path_traversal_and_absolute_paths(tmp_path, bad_path):
    source = json.loads((DATASET / "manifest.json").read_text())
    source[0]["path"] = bad_path
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(source))
    with pytest.raises(ManifestError):
        load_manifest(manifest, DATASET)


def test_manifest_rejects_duplicate_document_ids(tmp_path):
    source = json.loads((DATASET / "manifest.json").read_text())
    source[1]["doc_id"] = source[0]["doc_id"]
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(source))
    with pytest.raises(ManifestError, match="duplicate doc_id"):
        load_manifest(manifest, DATASET)


def test_manifest_rejects_missing_files(tmp_path):
    source = json.loads((DATASET / "manifest.json").read_text())
    source[0]["path"] = "documents/general/not-there.pdf"
    source[0]["source_document"] = "not-there.pdf"
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(source))
    with pytest.raises(ManifestError, match="missing file"):
        load_manifest(manifest, DATASET)


def test_manifest_rejects_filename_or_format_mismatch(tmp_path):
    source = json.loads((DATASET / "manifest.json").read_text())
    source[0]["source_document"] = "wrong.pdf"
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(source))
    with pytest.raises(ManifestError, match="source_document"):
        load_manifest(manifest, DATASET)
