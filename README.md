# CounselBot

Private, local implementation of assignment phases 1–3.

## Phase status

- Phase 1 — foundation and internal authorization: complete
- Phase 2 — Docling ingestion: complete (19 documents / 141 chunks)
- Phase 3 — Qdrant hybrid retrieval: complete (141 indexed points)
- Phases 4+ — intentionally not implemented

All dataset content is synthetic. No data is sent to external services.

## Local setup and verification

```bash
.venv/bin/pip install -e '.[dev,ingestion,retrieval]'
.venv/bin/pytest tests -q
.venv/bin/counselbot-ingest --dataset data/veridian_legal_dataset --output artifacts/chunks.jsonl
.venv/bin/counselbot-index build --chunks artifacts/chunks.jsonl --index indexes/counselbot_qdrant
```

The shipped index CLI exposes **only** `build`. Phases 1–3 do not ship a login command, session issuer, or unauthenticated external query interface. Authentication and trusted `AccessContext` creation are deferred to the Phase 6 FastAPI server boundary. `HybridRetriever.search(query, context)` remains an internal API and requires an immutable, validated `AccessContext`; client query models continue to reject caller-supplied identity and authorization fields.

The embedded Qdrant index uses immutable generation directories. A completed generation becomes visible only when a private temporary pointer is atomically replaced over `CURRENT`. Previous completed generations are retained so readers that resolved the old pointer before a rebuild can finish safely; only abandoned staging directories are cleaned automatically. The root and generation directories are mode `0700`; `CURRENT` and `.lock` are mode `0600`. Readers validate the pointer and reject symlinks, traversal, and wrong object types before opening Qdrant.

Dense and sparse model files are downloaded once, then inference is local. Embedded Qdrant starts no server and binds no network interface.
