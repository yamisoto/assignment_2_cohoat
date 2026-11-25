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

## Phase 3

- **RED — hybrid contract:** `pytest tests/test_retrieval.py::test_hybrid_query_is_one_qdrant_call_with_identical_branch_filters -q` failed with `ModuleNotFoundError: No module named 'counselbot.retrieval'`.
- **GREEN — retrieval suite:** `pytest tests/test_retrieval.py -q` passed: `4 passed`, including dense-only and sparse-only unauthorized canaries.
- **GREEN — real index:** the build CLI created 141 Qdrant points with named `dense` (384 dimensions) and `bm25` sparse vectors; live queries were run for `adv.rao`, `adv.nair`, `para.sneha`, and `gc.sharma`.

## Independent-review blocker fixes

- **RED — canonical metadata:** the focused authorization run failed because a normal JSON `access_roles` array was rejected as not being a strict `frozenset`; malformed container cases already failed closed. **GREEN:** `5 passed` after canonical validation accepted serialized arrays/trusted sets and normalized to an immutable `frozenset`.
- **RED — storage and returned payload validation:** the focused retrieval run reported `10 failed, 1 passed`; malformed rows were accepted, duplicate `chunk_id` values were accepted, and malformed existing-index payloads were returned. **GREEN:** `11 passed` after strict `ChunkRecord` validation, canonical serialization, duplicate rejection, and fail-closed candidate validation.
- **RED — authenticated sessions:** `tests/test_sessions.py` failed collection because `build_parser` and the session module did not exist. **GREEN:** `13 passed`, covering generic login failures, forged role/matter/wildcard claims, changed/expired tokens, wrong secret/issuer/audience, deleted users, server-side authorization re-resolution, and removal of `--username` from the query CLI.
- **RED — non-destructive rebuild and limits:** the focused run reported `5 failed, 1 passed`; non-positive limits were accepted and an injected upsert failure changed the working index. **GREEN:** `6 passed` after validating limits and building/verifying a closed staging index before atomic promotion with backup/rollback.
- **GREEN — focused suites:** `tests/test_authorization.py tests/test_sessions.py` passed `35`; `tests/test_retrieval.py` passed `21`.
- **GREEN — full suite:** `.venv/bin/pytest tests -q` passed `77 passed in 289.60s`.
- **GREEN — environment:** `.venv/bin/python -m pip check` returned `No broken requirements found.`
- **LIVE — authenticated local retrieval:** sessions were issued by the `login` CLI using `getpass` and `COUNSELBOT_SESSION_SECRET`. `adv.rao` received two `MTR-017` Falcon hits; independently authenticated `adv.nair` received five results with no `MTR-017` hit. The rebuilt collection contained exactly 141 points and left no staging/backup directory.
