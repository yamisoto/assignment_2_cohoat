# TDD Evidence

Commands were run from `/opt/data/projects/counselbot` with `.venv/bin/pytest`.

## Phase 1

- **RED — authorization:** `pytest tests/test_authorization.py -q` failed during collection with `ModuleNotFoundError: No module named 'counselbot'`.
- **GREEN — authorization:** the same test file passed: `17 passed`.
- **RED — manifest:** `pytest tests/test_manifest.py::test_supplied_manifest_validates_all_documents -q` failed with `ModuleNotFoundError: No module named 'counselbot.manifest'`.
- **GREEN — phase suite:** `pytest tests -q` passed: `35 passed`.

Phase 2 and Phase 3 cycles are appended below as implemented.

## Phase 2

- **RED — ingestion contract:** `pytest tests/test_ingestion.py::test_chunk_record_requires_assignment_metadata_and_parent_context -q` failed with `ModuleNotFoundError: No module named 'counselbot.ingestion'`.
- **GREEN — unit slices:** manifest-first failure and chunk metadata/context tests passed: `2 passed`.
- **GREEN — real dataset:** `pytest tests/test_ingestion.py -q` passed: `3 passed`; the CLI processed 19 manifest documents into 141 chunks.
