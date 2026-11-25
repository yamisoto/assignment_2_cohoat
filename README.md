# CounselBot

Private, local implementation of assignment phases 1–3.

## Phase status

- Phase 1 — foundation and authorization: complete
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

The index is embedded Qdrant storage; no server is started and no network interface is bound. Dense and sparse model files are downloaded once, then inference is local.
