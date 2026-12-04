# CounselBot

Private, local implementation of assignment phases 1–8.

## Phase status

- Phase 1 — foundation and internal authorization: complete
- Phase 2 — Docling ingestion: complete (19 documents / 141 chunks)
- Phase 3 — Qdrant hybrid retrieval: complete (141 indexed points)
- Phase 4 — local cross-encoder reranking and grounded answer orchestration: complete
- Phase 5 — scoped, read-only SQL RAG: complete
- Phase 6 — authenticated loopback-only FastAPI boundary: complete
- Phase 7 — secure loopback-only Next.js legal workbench and BFF: complete
- Phase 8 — explicit local demo, adversarial traceability, and deterministic submission: complete

All dataset content is synthetic. No data is sent to external services. The secure core keeps document generation, SQL generation, and SQL formatting as provider-neutral seams and remains not-ready by default. Phase 8 adds a separate explicit local composition with no cloud or paid provider: a deterministic top-evidence excerpt and a narrow allowlisted analytical grammar. This is a non-production demonstration, not legal advice.

## Local setup and verification

```bash
.venv/bin/pip install -e '.[dev,ingestion,retrieval]'
.venv/bin/python scripts/provision_models.py --allow-network --cache "$PWD/.model-cache"
export FASTEMBED_CACHE_PATH="$PWD/.model-cache"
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

`counselbot.api.create_app` dependency-injects document and SQL providers; neither is active by default. Readiness requires an explicit `is_ready() -> True` contract from both dependencies, treats probe exceptions as unavailable, and returns HTTP 503 otherwise. It exposes exactly `POST /login`, `POST /chat`, `GET /me`, `GET /collections/{role}`, and `GET /health`. `/chat` accepts only `question` and re-resolves identity from current server data on every request.

Explicit demo mode requires `COUNSELBOT_MODE=local-demo` and a `COUNSELBOT_TOKEN_SECRET` of at least 32 bytes. Run `.venv/bin/counselbot-api`; its launcher accepts exact `127.0.0.1` only and loads `counselbot.demo_runtime`. The separate `counselbot.runtime` provider-neutral core remains accurately `not_ready`. There is no CORS middleware or access logging.

Tokens use exact HS256/issuer/audience/time/JTI claims and short TTL. Current role, matters, wildcard state, and auth version must exactly match server data. Login errors are generic with constant-time comparison and local lockout. Security headers, body limits, neutral no-result responses, and role-safe collection lookup are enforced.

## Phase 7 frontend

The `frontend/` Next.js app is a local legal workbench. Eight one-click demo cards send only an allowlisted username to the same-origin BFF. The BFF inserts `COUNSELBOT_DEMO_PASSWORD` (default `demo@123`) only when `COUNSELBOT_LOCAL_DEMO=true`, calls only the exact loopback HTTP origin in `COUNSELBOT_API_ORIGIN` (default `http://127.0.0.1:8000`), and stores the backend token only in an HttpOnly, SameSite=Strict session cookie. The browser receives role, collections, and matters from `/me`; there are no authority selectors or browser credential stores.

Build the frontend once, then launch both exact-loopback services with one command:

```bash
cd frontend && npm ci && npm test && npm run lint && npm run build && cd ..
export COUNSELBOT_TOKEN_SECRET='replace-with-at-least-32-random-local-bytes'
./scripts/run_local_demo.sh
```

The script starts the API at `127.0.0.1:8000` and Next.js at `127.0.0.1:3000` in separate process groups and stops both on exit. Early shell traps cover both launcher passes, GNU `env` resets and blocks SIGINT/SIGTERM before Python initialization, and a purpose-built Python supervisor normalizes inherited dispositions, registers each new session atomically from `posix_spawnp`, and synchronously consumes termination signals. Spawned children receive default termination dispositions, so neither the shell fork-to-`$!` window nor an inherited-ignore window remains. Each child also receives a scrubbed allowlisted environment: only the API receives `COUNSELBOT_TOKEN_SECRET`, and only Next/BFF receives `COUNSELBOT_DEMO_PASSWORD`. Direct Python composition independently forces Hugging Face/Transformers offline mode and FastEmbed `local_files_only`; it does not rely on the supervisor for network denial. See `docs/demo-guide.md`; do not enable demo mode outside this loopback-only demonstration.

## Existing local retrieval guarantees

The embedded Qdrant index uses immutable generation directories. A completed generation becomes visible only when a private temporary pointer is atomically replaced over `CURRENT`. Previous completed generations are retained so readers that resolved the old pointer before a rebuild can finish safely; only abandoned staging directories are cleaned automatically. The root and generation directories are mode `0700`; `CURRENT` and `.lock` are mode `0600`. Readers validate the pointer and reject symlinks, traversal, and wrong object types before opening Qdrant.

The included Qdrant index and a provisioned dense, sparse, and reranker inference-model cache make runtime demo requests network-free. Model files are intentionally not shipped in the source archive. `scripts/provision_models.py` is the explicit acquisition boundary: it refuses acquisition without `--allow-network`, rejects a symlink cache root before acquisition or verification, requests only the three pinned FastEmbed identifiers, writes a cache manifest containing the FastEmbed version, source/model-file/license expectations, and SHA-256/size of every cache file, then proves all models load offline. Cache-internal symlinks are permitted only when they resolve to regular files inside the accepted non-symlink root. `--verify-only` repeats that integrity and offline-load check without acquisition. Runtime remains fail-closed and never downloads; a fresh installation therefore needs one separately authorized provisioning run. Embedded Qdrant starts no server and binds no network interface.

Phase 4 uses the pinned local FastEmbed cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` (`fastembed==0.9.1`) to rerank ten authorized RRF candidates to three final chunks. The provider-neutral answer service sends only those final chunks as explicitly delimited, untrusted evidence and validates every returned citation against that exact set. Phase 8's explicitly composed provider returns a concise excerpt from the highest-ranked permitted evidence with exact `[E1]` and labels it `Local extractive demo`; it does not pretend to be an LLM.

## Deterministic submission

```bash
PYTHONPATH=src .venv/bin/python scripts/build_submission.py
PYTHONPATH=src .venv/bin/python scripts/verify_submission.py dist/CounselBot-Phase8-Submission.zip
```

The builder uses an explicit allowlist, fixed ZIP metadata, and writes `SUBMISSION-MANIFEST.json` with each file's size/SHA256 and the SQLite database hash. The verifier audits paths, types, duplicates, case collisions, sizes, compression ratios, manifest hashes, and exclusions before private extraction under `$TMPDIR`. See `docs/architecture.md`, `docs/security-model.md`, `docs/requirements-traceability.md`, `docs/final-verification.md`, and `docs/submission-checklist.md`.

The evaluation script is deliberately evaluation-only. It embeds five fixed trusted contexts and does not expose role, matter, username, or session selectors as a production authorization boundary. Its default JSON report is private (`0600`) under the ignored `artifacts/` directory.
