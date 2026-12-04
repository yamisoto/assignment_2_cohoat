# Security model

## Assets and assumptions

Protected assets are synthetic legal documents, scoped analytical rows, server-resolved role/matter assignments, bearer tokens, and release integrity. The demo assumes a trusted local operator and one OS account. Loopback binding is network containment, not isolation from other processes running as that OS user. Seeded passwords and data are demonstrative, not production credentials or records.

## Threats and controls

| Threat | Primary controls | Evidence |
|---|---|---|
| Token forgery, claim escalation, replay, stale identity | Exact HS256 header/claims; issuer/audience/time bounds; current JTI registry; per-user/global caps; current user, auth-version, role and matters recheck | `tests/test_api.py` token/JTI/concurrency/revocation tests |
| Login abuse and account enumeration | Generic failures, constant-time comparison, lockout, bounded atomic failure state, unknown users do not consume state | `tests/test_api.py` login tests |
| Client-selected authority | Closed request models; immutable server-owned `AccessContext`; BFF username allowlist; no role/matter selectors | `tests/test_client_identity.py`, `tests/test_api.py`, frontend route tests |
| Cross-matter or cross-role document disclosure | One role/collection/matter rule; identical dense/sparse filters; payload validation; post-query authorization before reranking | authorization, retrieval and reranking tests |
| Prompt injection and citation invention | Evidence escaped and delimited as untrusted; provider has no tools; exact structured citation allowlist; local mode excerpts only top authorized evidence | `tests/test_answers.py`, `tests/test_local_demo.py` |
| SQL injection, raw-table reads, writes, parser abuse | Fixed local templates; scoped in-memory copies; `sqlglot` single-SELECT allowlist; no joins/CTEs/set operations/comments; nested complexity limits; SQLite authorizer/progress/result limits | `tests/test_sql_rag.py`, `tests/test_local_demo.py` |
| Existence inference | Restricted and fabricated explicit matters return identical neutral response; inaccessible document searches return one neutral message | API and answer tests |
| Oversized or smuggled request bodies | ASGI receive-boundary byte counting; duplicate/malformed Content-Length refusal; frontend streaming limits | backend and frontend handler tests |
| BFF SSRF / Host / Origin / URL tricks | Exact loopback HTTP origin; URL parser validation; fixed upstream paths; Host and Origin enforcement; no caller-supplied target | frontend security/routes tests |
| XSS and token theft | React text rendering, contract validation, no raw HTML, HttpOnly/SameSite=Strict/Path cookies, no browser token storage | frontend UI/security tests |
| Local network exposure | API and frontend launchers bind exact `127.0.0.1`; non-loopback API hosts rejected; no CORS | launcher/API tests and live listener verification |
| False readiness / dead dependencies | Explicit readiness protocol; exceptions fail closed; exact SQLite schema/read-only probe; retriever/client/provider state probe | API/local-demo readiness regressions and live HTTP 503/200 checks |
| Resource leaks or masked failures on shutdown/startup failure | Explicit ownership tuple; identity deduplication; reverse-order best-effort close; exception-group preservation of application plus all cleanup failures; retryable retriever close; composition uses the same cleanup helper; generic injection remains caller-owned | API lifecycle, retriever fail-once, and composition-failure regressions |
| Runtime model download/cache substitution | Python composition sets both offline flags before model construction and passes FastEmbed `local_files_only=True`; missing cache fails startup clearly. Separate provisioning requires `--allow-network`, rejects a symlink cache root before acquisition or verification, allows cache-internal symlinks only to regular files contained by a non-symlink root, pins identities/metadata, hashes every acquired file, and verifies offline loading. | socket/HTTP-denial missing-cache regression; `tests/test_model_cache.py` |
| Startup signal orphan / cross-process secret inheritance | Before any startup transition, the first shell fails closed if INT/TERM was inherited ignored or cannot be verified. An early private-FD handoff and `exec env -i` scrub the persistent launcher itself. Early shell traps plus a final reset-and-block exec cover safe-disposition pre-interpreter startup. The Python supervisor blocks across `posix_spawnp` registration, gives children default termination dispositions, synchronously consumes signals, and kills only registered groups. Separate child environments give only the token secret to API and only the demo password to BFF. | `tests/test_demo_supervisor.py`; inherited-ignored refusal, startup stress, pre-interpreter mask, and recursive `/proc` regressions in `tests/test_runtime_security.py`; `scripts/probe_local_demo_env.py --launch` |
| Release traversal, symlink, collision, bomb, tamper | Explicit allowlist; fixed ZIP metadata; static pre-extraction audit; duplicate/case/path/type/ratio/size checks; per-file and DB SHA256 | `tests/test_submission.py` and clean-extraction gate |

## Fail-closed behavior

The provider-neutral app reports `503 not_ready`. A non-`None` object is never sufficient: both document and SQL dependencies must implement the readiness contract and return exactly `True`; missing methods, false values, exceptions, unavailable/closed retrieval, and missing/unreadable/wrong-schema SQLite all fail closed. Demo users cannot be loaded outside explicit local-demo mode. Unsupported local analytical questions produce the existing generic `422` API response. Unauthorized analytical roles are rejected before generation. Malformed retrieval payloads, reranker scores, provider outputs, SQL, manifests, and archives are rejected rather than repaired.

## Residual risks and limitations

- This is not production software. Seeded plaintext demo passwords, in-memory token/lockout state, and a single process are unsuitable for production.
- The deterministic extractive provider does not synthesize, reason across passages, or guarantee a semantically complete legal answer. It returns a concise excerpt from the highest-ranked permitted evidence and labels itself as local extractive demo mode.
- The SQL intent grammar is deliberately narrow: safe counts and grouped/single aggregates for allowlisted assignment concepts. It is not natural-language SQL generation.
- The included index and a separately provisioned FastEmbed dense/sparse/reranker cache provide a network-free runtime demo. Model caches are intentionally excluded from the archive; missing cache fails startup. A fresh machine still requires explicit authorization to run the documented acquisition command.
- Loopback services can be reached by other local processes and potentially by browser-based localhost attacks; BFF Host/Origin checks and authentication reduce but do not eliminate same-host risk.
- Synthetic content, evaluation cases, and small sample sizes do not establish legal accuracy, fairness, production security, or performance.
- Dependency audit findings, if any, must be interpreted against actual reachable code; this project does not claim zero future vulnerabilities.
