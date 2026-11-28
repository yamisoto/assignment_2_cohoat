# CounselBot

Private, local implementation of assignment phases 1–7.

## Phase status

- Phase 1 — foundation and internal authorization: complete
- Phase 2 — Docling ingestion: complete (19 documents / 141 chunks)
- Phase 3 — Qdrant hybrid retrieval: complete (141 indexed points)
- Phase 4 — local cross-encoder reranking and grounded answer orchestration: complete
- Phase 5 — scoped, read-only SQL RAG: complete
- Phase 6 — authenticated loopback-only FastAPI boundary: complete
- Phase 7 — secure loopback-only Next.js legal workbench and BFF: complete

All dataset content is synthetic. No data is sent to external services. Document generation, SQL generation, and SQL answer formatting are provider-neutral seams; no cloud or paid provider is configured by default.

## Local setup and verification

```bash
.venv/bin/pip install -e '.[dev,ingestion,retrieval]'
.venv/bin/pytest tests -q
.venv/bin/python -m pip check
.venv/bin/python -m compileall -q src tests
.venv/bin/counselbot-ingest --dataset data/veridian_legal_dataset --output artifacts/chunks.jsonl
.venv/bin/counselbot-index build --chunks artifacts/chunks.jsonl --index indexes/counselbot_qdrant
.venv/bin/python scripts/evaluate_phase4.py --index indexes/counselbot_qdrant --output artifacts/phase-4-evaluation.json
```

## Secure SQL RAG

`SecureSQLRAGService` is bound to a server-owned immutable `AccessContext`. It opens the source SQLite database with `mode=ro&immutable=1`, validates its schema, and copies only authorized rows and allowlisted columns into a fresh in-memory database per request. Corporate counsel receives contracts only; general counsel receives contracts and litigation. `NONE` is always visible, explicit scopes add only those matters, and `*` is accepted only for server-resolved general counsel. Other roles are rejected before generation.

Pinned `sqlglot` accepts one constrained `SELECT` only. Raw/schema tables, comments, CTEs, set operations, joins, unlisted functions, multiple statements, and writes are rejected. A SQLite authorizer, progress/time bounds, and row/column limits add defense in depth. The exact assignment signature `sql_rag_chain(question: str, allowed_matters: list[str]) -> str` is available only within `bind_sql_rag_service(...)`; its role and true matter scope come from the bound server context, and the argument must match exactly.

## FastAPI boundary

`counselbot.api.create_app` dependency-injects document and SQL providers; neither is active by default. It exposes exactly `POST /login`, `POST /chat`, `GET /me`, `GET /collections/{role}`, and `GET /health`. `/chat` accepts only `question` and re-resolves identity from current server data on every request.

Explicit demo mode requires `COUNSELBOT_MODE=local-demo` and a `COUNSELBOT_TOKEN_SECRET` of at least 32 bytes. Run `.venv/bin/counselbot-api`; its launcher accepts exact `127.0.0.1` only. The default runtime loads demo users only in this mode but leaves answer providers unconfigured, so health remains accurately `not_ready` until trusted local composition injects them. There is no CORS middleware or access logging.

Tokens use exact HS256/issuer/audience/time/JTI claims and short TTL. Current role, matters, wildcard state, and auth version must exactly match server data. Login errors are generic with constant-time comparison and local lockout. Security headers, body limits, neutral no-result responses, and role-safe collection lookup are enforced.

## Phase 7 frontend

The `frontend/` Next.js app is a local legal workbench. Eight one-click demo cards send only an allowlisted username to the same-origin BFF. The BFF inserts `COUNSELBOT_DEMO_PASSWORD` (default `demo@123`) only when `COUNSELBOT_LOCAL_DEMO=true`, calls only the exact loopback HTTP origin in `COUNSELBOT_API_ORIGIN` (default `http://127.0.0.1:8000`), and stores the backend token only in an HttpOnly, SameSite=Strict session cookie. The browser receives role, collections, and matters from `/me`; there are no authority selectors or browser credential stores.

Start the accepted API composition first, then run the production frontend locally:

```bash
cd frontend
npm ci
npm test
npm run lint
npm run build
COUNSELBOT_LOCAL_DEMO=true COUNSELBOT_API_ORIGIN=http://127.0.0.1:8000 npm start
```

`npm start` binds exact `127.0.0.1` and disables Next telemetry. Set `COUNSELBOT_DEMO_PASSWORD` when the backend demo password differs from the seeded local default. Do not enable local demo mode outside this loopback-only demonstration. See `docs/phase-7-verification.md` for the verified commands, live fixture smoke, and limitations.

## Existing local retrieval guarantees

The embedded Qdrant index uses immutable generation directories. A completed generation becomes visible only when a private temporary pointer is atomically replaced over `CURRENT`. Previous completed generations are retained so readers that resolved the old pointer before a rebuild can finish safely; only abandoned staging directories are cleaned automatically. The root and generation directories are mode `0700`; `CURRENT` and `.lock` are mode `0600`. Readers validate the pointer and reject symlinks, traversal, and wrong object types before opening Qdrant.

Dense and sparse model files are downloaded once, then inference is local. Embedded Qdrant starts no server and binds no network interface.

Phase 4 uses the pinned local FastEmbed cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` (`fastembed==0.9.1`) to rerank ten authorized RRF candidates to three final chunks. The provider-neutral answer service sends only those final chunks as explicitly delimited, untrusted evidence and validates every returned citation against that exact set. No cloud or paid generation provider is configured; tests use deterministic fakes, and provider activation is pending explicit approval.

The evaluation script is deliberately evaluation-only. It embeds five fixed trusted contexts and does not expose role, matter, username, or session selectors as a production authorization boundary. Its default JSON report is private (`0600`) under the ignored `artifacts/` directory.
