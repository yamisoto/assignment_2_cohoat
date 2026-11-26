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

## Review fix cycles

### First review

- **RED — canonical metadata:** focused authorization tests exposed rejection of normal serialized `access_roles` arrays. **GREEN:** canonical validation normalizes serialized arrays/trusted sets to immutable `frozenset` values.
- **RED — storage and returned payload validation:** focused retrieval tests exposed malformed rows, duplicate `chunk_id` values, and malformed stored payloads. **GREEN:** strict `ChunkRecord` validation, canonical serialization, duplicate rejection, and fail-closed candidate validation.
- **RED — search limits:** focused retrieval tests showed non-positive limits were accepted. **GREEN:** both limits must be positive.

### Second review: trust boundary and atomic generations

- **RED — CLI boundary:** `tests/test_cli.py` reported `2 failed, 2 passed` because `login`, `query`, `--users`, `--username`, and `--session-token` were exposed. **GREEN:** `4 passed`; the CLI exposes only `build`. The HMAC session module and its authentication tests were removed because no Phase 1–3 production path uses them.
- **RED — generation promotion:** the retrieval suite initially failed collection because `_resolve_current_generation` did not exist. Subsequent focused failures drove exact pointer content and required-child symlink rejection. **GREEN:** `30 passed` with fault injection for upsert/build failure, verification failure, pointer-write failure, pointer-replace failure, cleanup failure, symlink roots/children, regular-file roots, and malicious pointer traversal.
- **GREEN — full suite:** `.venv/bin/pytest tests -q` passed `77 passed in 326.53s`.
- **GREEN — environment:** `.venv/bin/python -m pip check` returned `No broken requirements found.`
- **LIVE — migration:** the generation-layout index was rebuilt after the reader-retention fix. Both the previously selected generation and the new `generation-6e76aa12bbc24777a849d59393dd935b` were verified at exactly 141 points; `CURRENT` selects the new generation and no staging directory remains.
- **LIVE — trusted internal retrieval:** an internal test harness constructed immutable contexts. `adv.rao` received five results with two leading `MTR-017` Falcon hits; `adv.nair` received five results with no Falcon or `MTR-017` hit.

### Final reader/rebuild race regression

- **RED:** `pytest tests/test_retrieval.py::test_successful_rebuild_retains_previous_generation_for_inflight_reader -q` failed because successful cleanup deleted the generation previously resolved by a reader.
- **GREEN:** completed generations are now retained and only abandoned `.staging-*` directories are cleaned automatically; the old generation remains readable after `CURRENT` moves to the new generation.
