from pathlib import Path

import pytest

from counselbot.ingestion import ChunkRecord, IngestionError, ingest_dataset


DATASET = Path(__file__).parents[1] / "data" / "veridian_legal_dataset"


def test_ingestion_requires_valid_manifest_before_processing(tmp_path):
    bad_manifest = tmp_path / "manifest.json"
    bad_manifest.write_text("[]")
    with pytest.raises(IngestionError):
        ingest_dataset(DATASET, bad_manifest, tmp_path / "chunks.jsonl")


def test_chunk_record_requires_assignment_metadata_and_parent_context():
    chunk = ChunkRecord.model_validate(
        {
            "text": "12. Liability\n12.1 The cap applies.",
            "source_document": "Vendor_MSA_Template.pdf",
            "collection": "contracts",
            "access_roles": ["corporate_counsel", "paralegal", "general_counsel"],
            "matter_id": "NONE",
            "section_title": "12. Liability",
            "chunk_type": "text",
            "doc_id": "VLH-CON-002",
            "chunk_id": "VLH-CON-002:0001",
            "page": 3,
        }
    )
    assert chunk.text.startswith(chunk.section_title)


def test_full_dataset_ingestion_writes_private_jsonl(tmp_path):
    output = tmp_path / "chunks.jsonl"
    report = ingest_dataset(DATASET, DATASET / "manifest.json", output)
    assert report.document_count == 19
    assert report.chunk_count > report.document_count
    assert report.failed_documents == ()
    assert output.is_file()
    assert output.stat().st_mode & 0o077 == 0
    assert {chunk.chunk_type for chunk in report.chunks} >= {"text", "table"}
    assert all(chunk.text.startswith(chunk.section_title) for chunk in report.chunks)
    assert all(chunk.source_document and chunk.collection and chunk.access_roles for chunk in report.chunks)
    assert any("```" in chunk.text for chunk in report.chunks if chunk.source_document.endswith(".md"))
