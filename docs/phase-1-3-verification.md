# CounselBot Phases 1–3 Verification

## Scope and environment

Implemented only foundation/security, document ingestion, and hybrid retrieval. There is no API server, frontend, SQL RAG, reranker, or LLM/provider call.

- Python: 3.13.5
- Docling: 2.153.0 (`docling-core` 2.108.0)
- Qdrant client / embedded engine: 1.20.0
- FastEmbed: 0.9.1
- ONNX Runtime: 1.32.0
- Pydantic: 2.14.4
- pytest: 8.4.2
- Dense model: `BAAI/bge-small-en-v1.5` (384 dimensions)
- Sparse model: `Qdrant/bm25`

All processing and storage are local. Embedded Qdrant opens no listening socket. Generated artifact and index directories are ignored by Git; the chunk JSONL is mode `0600` and the Qdrant directory is mode `0700`.

## Phase 1: foundation and security

- Strict src-layout package and pinned Python 3.13-compatible dependencies.
- Immutable server-side `AccessContext` with validated roles and matter assignments.
- Complete role-to-collection mapping for all five roles.
- One typed, fail-closed authorization predicate implementing collection **AND** role **AND** matter.
- Client query schema rejects role, matters, username, `access_roles`, and `matter_id` fields.
- The shipped CLI exposes only `build`; it has no `login`, `query`, `--users`, `--username`, password, or `--session-token` path. A same-user local process is not treated as a privileged authentication boundary.
- Authentication and trusted `AccessContext` issuance are deferred to the Phase 6 FastAPI boundary. Phases 1–3 ship no unauthenticated external query interface. Internal retrieval still requires an immutable validated `AccessContext`, and client query schemas reject identity and authorization fields.
- Manifest validation rejects malformed fields, unknown roles/collections/matters, absolute paths, traversal, duplicate IDs, missing files, filename mismatch, format mismatch, and extra fields.
- Tests cover `NONE`, no assignments, single assignment, multiple assignments, wildcard, and the rule that matter membership never overrides role/collection denial.

## Phase 2: ingestion evidence

Command:

```bash
.venv/bin/counselbot-ingest \
  --dataset data/veridian_legal_dataset \
  --output artifacts/chunks.jsonl
```

Observed result:

```json
{"documents": 19, "chunks": 141, "output": "artifacts/chunks.jsonl"}
```

The assignment context described 18 documents, but the supplied manifest contains **19 unique entries** and all 19 files exist; the manifest remains authoritative.

Chunk distribution:

| Dimension | Count |
|---|---:|
| Documents | 19 |
| Chunks | 141 |
| Text chunks | 96 |
| Table chunks | 33 |
| Code/fenced chunks | 12 |
| General | 35 |
| Contracts | 43 |
| Litigation | 22 |
| Compliance | 23 |
| IP | 18 |

Each chunk contains `source_document`, `collection`, `access_roles`, `matter_id`, `section_title`, `chunk_type`, internal `doc_id`, stable `chunk_id`, and page metadata when Docling provides provenance. `HybridChunker.contextualize()` supplies heading context. A narrow Markdown adapter preserves literal fenced blocks after Docling has processed the Markdown document; it does not replace Docling parsing.

## Phase 3: index and retrieval evidence

Build command:

```bash
.venv/bin/counselbot-index build \
  --chunks artifacts/chunks.jsonl \
  --index indexes/counselbot_qdrant
```

Observed result:

```json
{"collection":"counselbot_legal","points":141,"dense_model":"BAAI/bge-small-en-v1.5","sparse_model":"Qdrant/bm25","dense_size":384}
```

Collection inspection confirmed named `dense` and `bm25` vector configurations and exactly 141 points.

Every search executes one `query_points` call with two `Prefetch` branches. Dense and sparse branches each receive the same complete Qdrant filter independently; Qdrant performs server-side reciprocal-rank fusion via `FusionQuery(Fusion.RRF)`. Returned payloads are additionally validated through the canonical strict chunk/access schemas and the same authorization predicate; malformed or unauthorized candidates fail closed and are not sent downstream. This defense-in-depth check does not replace either branch filter.

Index builds validate every JSONL row before embedding or index mutation, reject malformed/extra fields and duplicate `chunk_id` values, and store canonical payloads. The index path is a private root containing `generations/`, `CURRENT`, and `.lock`. Builds hold an exclusive process lock, create a private staging generation, close and reopen Qdrant to verify the exact count, rename it to an immutable generation, fsync it, write a private temporary pointer containing only the validated generation name, and atomically `os.replace` that file over `CURRENT`. Readers reject symlink roots/children, wrong object types, malformed pointers, traversal, and generation symlinks before opening Qdrant. Failures before the pointer swap leave the old `CURRENT` unchanged. Completed prior generations are retained for in-flight readers; automatic cleanup removes abandoned staging directories only.

The live index was migrated from the legacy layout after the old 141-point collection was verified and the new generation was independently built and verified. The current selected generation `generation-6e76aa12bbc24777a849d59393dd935b` contains exactly 141 points, and the previous 141-point generation remains available for readers that resolved it before the pointer swap. Root, `generations/`, and generation directories are mode `0700`; `CURRENT` and `.lock` are mode `0600`; no staging directory remains.

### Live query outcomes

| User | Query | Outcome |
|---|---|---|
| `adv.rao` (trusted test context) | `Project Falcon due diligence findings` | Five results; top two were `Project_Falcon_Due_Diligence_Memo.pdf` (`MTR-017`). |
| `adv.nair` (trusted test context) | same Falcon query | Five results; no Falcon or `MTR-017` point appeared, only `NONE` matters. |
| `para.sneha` | `settlement approval authority limits` | No litigation point appeared; results were restricted to general/contracts despite Falcon assignment. |
| `gc.sharma` | `patent IN 512345 NovaGen strategy` | Top four hits came from the `MTR-044` NovaGen strategy note, including the claim-chart section. |

Cross-branch canary tests place an unauthorized dense-dominant point and an unauthorized sparse-dominant point in embedded Qdrant. Both are absent because the identical access filter is attached to each prefetch branch.

## Verification commands

```bash
.venv/bin/pytest tests -q
.venv/bin/pytest tests/test_retrieval.py -q
.venv/bin/pytest tests/test_cli.py -q
.venv/bin/python -m pip check
```

See `docs/tdd-evidence.md` for the recorded RED/GREEN sequence.

## Limitations

- Docling emits upstream deprecation warnings on this version; pytest suppresses only those known third-party warnings.
- Page is `null` for Markdown and for any Docling chunk without page provenance.
- The local embedding models are small and retrieval quality is not equivalent to a production legal-domain model.
- First use downloads open model files from Hugging Face; document contents are never uploaded and inference is local.
- Authentication, session issuance, and the external query transport are intentionally deferred to Phase 6. Until that server boundary exists, retrieval is an internal API used only by trusted code/test harnesses that construct `AccessContext`.
- Phases 4 and later are intentionally absent.
