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

All dataset content is synthetic; the deterministic local demo sends no data to external services. Cloud mode is explicit and synthetic-only, never a fallback. The final owner-authorized guarded **current-schema cloud UI** run passed exactly four synthetic Llama POSTs: one readiness, one document generation, one SQL generation, and one SQL explanation. Rao’s Project Falcon customer-waiver answer named Tessera Motors and Orbis Auto with `[E1]` from `Project_Falcon_Due_Diligence_Memo.pdf` §2 (Key Due Diligence Findings). The scoped Rao SQL answer reported **62 contracts** with `sources=[]` (no document source cards). The four zero-generation role/matter walls and authority boundary were observed; signed-out `/api/session/me` returned HTTP 401. Eight actual screenshots are listed below. This is a technical live UI success for synthetic data, **not** deployment, publication, independent final-tree review, human owner attestation, a clean final commit, or an exact committed-tree archive build/verification. The owner will self-upload to `https://github.com/yamisoto/assignment_2_cohoat` only after those gates; no upload is claimed. Historical failures remain documented separately. The secure core retains narrow provider-neutral document, SQL-generation and SQL-formatting seams. This is a non-production demonstration, not legal advice.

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

## Explicit Cloudflare Workers AI mode

Cloud mode is a separate composition, not a change to the deterministic local demo. It uses only Cloudflare's direct, stateless Workers AI REST endpoint and the exact model `@cf/meta/llama-3.3-70b-instruct-fp8-fast`; it has no AI Gateway, tools, streaming, state, logging, caching, or model fallback. Document generation sends the question and no more than three already-authorized reranked evidence records and requests the `GeneratedAnswer` JSON Schema. SQL generation sends the question plus only scoped table/column/rule descriptions. SQL explanation sends only the question, units rule, and the already-bounded scoped columns/rows. Practical per-field limits bound questions, evidence text and metadata, SQL schema/rules, and formatter cells; every fully serialized UTF-8 request is additionally capped at 256 KiB before transport. The current generated-answer path validates inline `[E#]` markers against authorized evidence and attaches matching sources; citation provenance does not prove that provider-authored prose is factually supported, so human review of the entire answer remains necessary. SQL parsing, read-only scoping, complexity limits, authorizer, execution timeout, and result bounds remain authoritative.

**Synthetic assignment data only. Do not configure this mode for real legal files or production data.** The previous GPT-OSS readiness failure and the old-schema four-call direct Llama adapter acceptance are historical, not the current-schema proof. Earlier guarded UI attempts included a generic Falcon failure, a rejected HTTP 200 Falcon privacy answer citing generic `Vendor_MSA_Template.pdf` §8, and a generic POST-3 scoped SQL failure. The separate one-POST direct SQL diagnostic passed envelope/schema/parser/execution only. The later owner-authorized guarded **current-schema full UI** run passed exactly four synthetic Llama POSTs: readiness, document generation, SQL generation and SQL explanation. The Falcon waiver answer names Tessera Motors and Orbis Auto with `[E1]` from `Project_Falcon_Due_Diligence_Memo.pdf` §2; scoped Rao SQL reports **62 contracts** with no document sources; signed-out UI returned HTTP 401. Eight screenshots are in `docs/evidence/screenshots/`. Technical live UI success does not establish deployment, independent final-tree review, human owner attestation, clean commit, exact committed-tree archive/verification, or owner self-upload. See `docs/cloudflare-workers-ai.md` and `docs/final-verification.md`.

Strict £0 operation is an operational prerequisite: use an already-authorized Cloudflare **free-plan** account with no payment method, do not create an account or enable paid usage, AI Gateway, persistent logs, caching, or stateful features, and stop when the free allocation/quota is exhausted. The application treats authentication, authorization, rate-limit, quota, timeout, and malformed-output failures as generic closed failures; it cannot turn a paid account into a monetary hard cap.

Required server-only environment variables are:

```bash
export COUNSELBOT_TOKEN_SECRET='replace-with-at-least-32-random-bytes'
export COUNSELBOT_CLOUDFLARE_ACCOUNT_ID='32-lowercase-hex-account-id'
export COUNSELBOT_CLOUDFLARE_API_TOKEN='dedicated-workers-ai-token'
./scripts/run_cloud_mode.sh
```

The launcher uses `env -i` and a private descriptor handoff. Only the API child receives the Cloudflare account ID and token; the frontend receives neither. Startup readiness makes one bounded synthetic structured-output generation probe against the pinned model, with no user/database data, tools, fallback, or more than 16 output tokens. A successful probe is cached until a provider HTTP/transport/envelope failure or adapter output-schema failure invalidates it. Invalidation starts a 30-second negative cache when the failure completes; `/health` returns 503 without another probe during that interval, after which concurrent checks permit exactly one new synthetic probe to restore readiness. Local validation rejected before transport does not invalidate an otherwise successful capability probe. Metadata/model-search access alone is not readiness. The probe consumes Workers AI allocation, so cloud mode must run only on a verified Workers Free account with no paid usage or payment method. Missing or malformed configuration fails before resources or HTTP generation are used.

## Existing local retrieval guarantees

The embedded Qdrant index uses immutable generation directories. A completed generation becomes visible only when a private temporary pointer is atomically replaced over `CURRENT`. Previous completed generations are retained so readers that resolved the old pointer before a rebuild can finish safely; only abandoned staging directories are cleaned automatically. The root and generation directories are mode `0700`; `CURRENT` and `.lock` are mode `0600`. Readers validate the pointer and reject symlinks, traversal, and wrong object types before opening Qdrant.

The included Qdrant index and a provisioned dense, sparse, and reranker inference-model cache make runtime demo requests network-free. Model files are intentionally not shipped in the source archive. `scripts/provision_models.py` is the explicit acquisition boundary: it refuses acquisition without `--allow-network`, rejects a symlink cache root before acquisition or verification, requests only the three pinned FastEmbed identifiers, writes a cache manifest containing the FastEmbed version, source/model-file/license expectations, and SHA-256/size of every cache file, then proves all models load offline. Cache-internal symlinks are permitted only when they resolve to regular files inside the accepted non-symlink root. `--verify-only` repeats that integrity and offline-load check without acquisition. Runtime remains fail-closed and never downloads; a fresh installation therefore needs one separately authorized provisioning run. Embedded Qdrant starts no server and binds no network interface.

Phase 4 uses the pinned local FastEmbed cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` (`fastembed==0.9.1`) to rerank ten authorized RRF candidates to three final chunks. The provider-neutral answer service sends only those final chunks as explicitly delimited, untrusted evidence. The cloud answer service validates inline cited IDs against the authorized chunks and returns provider-authored prose with matching source cards; this does not prove factual entailment. The local selector returns a verbatim excerpt and does not pretend to be an LLM.

## Deterministic submission

```bash
PYTHONPATH=src .venv/bin/python scripts/build_submission.py
PYTHONPATH=src .venv/bin/python scripts/verify_submission.py dist/CounselBot-Phase8-Submission.zip
```

The builder uses an explicit allowlist, fixed ZIP metadata, and writes `SUBMISSION-MANIFEST.json` with each file's size/SHA256 and the SQLite database hash. The verifier audits paths, types, duplicates, case collisions, sizes, compression ratios, manifest hashes, and exclusions before private extraction under `$TMPDIR`. The previously accepted Phase 8 ZIP is **local-extractive only**; current cloud integration and eight UI screenshots are not included in a verified final archive. Offline three-mode retrieval evidence at `artifacts/final-qa/three-mode-retrieval.{json,md}` is retrieval-only. The proposed local-loopback/direct-cloud-model diagram at `docs/evidence/architecture/counselbot-cloud-proposed.{html,svg}` does not show deployment. Technical UI acceptance is passed; independent final-tree review, human owner attestation, clean commit, exact committed-tree cloud-inclusive archive build/verification and owner self-upload remain pending. No publication is claimed. See `docs/cloudflare-workers-ai.md`, `docs/architecture.md`, `docs/security-model.md`, `docs/requirements-traceability.md`, `docs/final-verification.md`, and `docs/submission-checklist.md`.

The evaluation script is deliberately evaluation-only. It embeds five fixed trusted contexts and does not expose role, matter, username, or session selectors as a production authorization boundary. Its default JSON report is private (`0600`) under the ignored `artifacts/` directory.
