# Phase 5–6 Verification

## Scope and trust boundaries

Phases 5 and 6 were implemented locally from accepted commit `be08b2b`. No cloud/paid LLM was called and nothing was deployed or published. SQL generation, SQL formatting, and document generation remain provider-neutral protocols; automated tests and the API smoke use deterministic in-process fakes.

The supplied assignment file was not present at the delegated scratch path when work began; implementation followed the complete Phase 5/6 requirements supplied in the task context.

## Phase 5 — secure SQL RAG

- Source database: `data/veridian_legal_dataset/veridian_legal.db`, opened `mode=ro&immutable=1` and schema-validated before each scoped copy.
- Original tables verified: `contracts_register` (65 rows) and `litigation_cases` (47 rows).
- Source SHA-256 before and after: `9c320e65cbbaa7f1b48911c8479d4f9cb9788fd3a94798a83f7093779f3a1593`.
- Each request receives a fresh in-memory SQLite database containing only allowlisted columns and authorized rows. The hidden `matter_id` is not copied.
- Corporate counsel sees only `scoped_contracts_register`; general counsel sees it plus `scoped_litigation_cases`; all other roles fail before provider generation.
- Explicit scopes expose `NONE` plus assigned matters; empty scope exposes only `NONE`; wildcard is accepted only for general counsel.
- `sqlglot==28.0.0` validates exactly one SELECT. Raw/system tables, writes, DDL, PRAGMA, ATTACH, comments, multi-statements, CTEs, set operations, joins/cartesian products, unknown/extension functions, and excessive subqueries are rejected.
- Generated SQL is rejected before parsing above 16,384 characters or 24,576 UTF-8 bytes. Parsed trees are bounded to 500 nodes and depth 40, with separate limits for IN lists, identifiers, and literals plus projection, alias, predicate, grouping, and ordering checks on every nested `SELECT`. The pre-parser nesting guard ignores SQLite single-quoted strings and double-, backtick-, and bracket-quoted identifiers, including doubled-delimiter escapes.
- SQLite authorizer, query-only mode, deadline/progress interruption, row and column bounds, and per-request disposal provide defense in depth.
- Formatter input contains only scoped result rows/columns, the question, and `Currency values are ₹ lakh; 1 crore = 100 lakh.` It receives no connection or access context.
- The exact `sql_rag_chain(question: str, allowed_matters: list[str]) -> str` signature is preserved behind a context-bound service seam. Caller matter input must exactly match the immutable server context and cannot choose a role.

Live deterministic SQL results:

| Server identity | Visible contracts | Contract value (₹ lakh) |
|---|---:|---:|
| `adv.rao` (`NONE` + `MTR-017`) | 62 | 21,779.0 |
| `adv.nair` (`NONE` + `MTR-031`) | 59 | 38,849.0 |
| empty matter scope (`NONE`) | 58 | 17,849.0 |
| `gc.sharma` (`*`) | 65 | 45,249.0 |

General counsel also saw all 47 litigation rows totaling ₹39,397.2 lakh. This demonstrates differing same-role matter results and a wider GC wildcard result without exposing hidden rows to providers.

## Phase 6 — FastAPI

The factory exposes exactly `POST /login`, `POST /chat`, `GET /me`, `GET /collections/{role}`, and `GET /health`.

- Explicit `local-demo` mode and a secret of at least 32 bytes are required for demo login. Demo credentials outside that mode abort startup.
- Tokens use exact HS256, issuer, audience, `iat`, `nbf`, `exp`, `jti`, role, matters, and auth-version claims. Each request re-reads server data and requires exact equality.
- Login uses server-side seed data, generic errors, constant-time compare, rate limit/lockout, short TTL, and no token/password logging.
- Login failure accounting is synchronized across synchronous worker threads. Unknown usernames consume no counter state; known-user state expires, is pruned, and is strictly bounded by configurable `max_login_failure_entries`. Startup rejects a maximum below the finite known-user count so the cap cannot weaken lockout.
- Issued-token registration, pruning, and lookup use a separate lock. Valid concurrent logins are retained up to validated `max_active_tokens` and `max_active_tokens_per_user` limits; expired entries are pruned and the oldest token is revoked deterministically when either cap is exceeded.
- `/chat` forbids all fields except `question`. It uses a conservative deterministic router and returns only assignment statuses `ok`, `role_restricted`, or `no_accessible_results` and retrieval types `hybrid_rag` or `sql_rag`.
- `/collections/{role}` only allows the authenticated current role and returns 404 for all other strings.
- No CORS middleware exists. The ASGI receive boundary counts actual streamed bytes regardless of `Content-Length`, stops at the first over-limit chunk, and replays accepted chunks unchanged to FastAPI. Security headers cover normal, malformed-length, and oversized responses. `/health` reports only readiness booleans and no paths, secrets, users, or matters.
- Launcher tests prove only exact `127.0.0.1` is accepted; `0.0.0.0`, `::`, `localhost`, and LAN addresses are rejected. Uvicorn access logging is disabled.

TestClient smoke with deterministic fake providers and the real 141-point index/local reranker returned:

- `/health`: HTTP 200, `ready`, document and SQL flags true.
- `/me` for `adv.rao`: corporate counsel, `MTR-017`, collections `contracts/general/ip`.
- document `/chat`: HTTP 200 `hybrid_rag`, source `Project_Falcon_Due_Diligence_Memo.pdf`, section `Project Falcon: Legal Due Diligence Memo`, status `ok`.
- analytical `/chat`: HTTP 200 `sql_rag`, empty sources, `Accessible contract count: 62.`, status `ok`.

The smoke's text generators were deterministic local fakes; retrieval and reranking used the real local index and model. The default runtime intentionally has no answer adapters, so health returns HTTP 503 `not_ready` until trusted local composition injects them.

Independent-review smoke additionally proved:

- Explicit allowed Falcon analytics return 4 rows (only `MTR-017`, excluding `NONE`) rather than the former 62-row broad scope.
- Restricted `Project Meridian` and fabricated `MTR-999` analytics return the exact same neutral message, empty sources, `sql_rag`, and `no_accessible_results`, without constructing or calling the SQL provider.
- Known IDs and explicit labels (`MTR-017` or `Project Falcon`/`matter Falcon`, and the corresponding Harbor, Meridian, and NovaGen forms) resolve server-side. Bare aliases and arbitrary `Project <name>` text are not interpreted as matter targets; unknown `MTR-*` identifiers fail neutrally. GC wildcard remains able to target any known matter.
- `ChatResponse` assignment fields are closed `Literal` types: retrieval is `hybrid_rag|sql_rag`; access is `ok|role_restricted|no_accessible_results`.

## Verification commands

- Focused Phase 5 plus blocker regressions: `46 passed`.
- Focused Phase 6 plus blocker regressions: `39 passed`.
- Final post-fix full suite: `225 passed`, with no warnings. This includes complete SQLite quote-awareness regressions for single, double, backtick, and bracket quoting.
- `python -m pip check`: no broken requirements.
- `python -m compileall -q src tests`: clean.
- `git diff --check`: clean.
- Final fix cycle 2: focused API/SQL suites `119 passed`; full suite `221 passed in 268.96s`; source database SHA-256 remained `9c320e65cbbaa7f1b48911c8479d4f9cb9788fd3a94798a83f7093779f3a1593`.
- Final fix cycle 2 real-index TestClient smoke returned HTTP 200 for health, `/me`, Falcon document retrieval, and Falcon-only SQL count `4`; restricted `Project Meridian` and fabricated `MTR-999` responses were byte-for-byte identical and neutral.

Generated indexes/artifacts/logs remain ignored and private. No external listener was needed for smoke verification.
