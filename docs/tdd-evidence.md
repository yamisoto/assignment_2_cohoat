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

## Phase 4

### Cross-encoder reranking

- **RED — joint scoring changes order:** `.venv/bin/pytest tests/test_reranking.py::test_cross_encoder_joint_scores_change_rrf_order -q` failed with `TypeError: HybridRetriever.__init__() takes 5 positional arguments but 6 were given`.
- **GREEN — joint scoring changes order:** the same test passed: `1 passed in 2.37s`; the final order follows cross-encoder scores rather than the original RRF order.
- **RED — bounded limits:** `.venv/bin/pytest tests/test_reranking.py::test_top_n_cannot_exceed_candidate_limit -q` reached the reranker and failed with an assertion instead of rejecting the invalid limits.
- **GREEN — bounded limits:** the same test passed: `1 passed in 2.68s`; candidate and final limits must be positive integers and `top_n` cannot exceed `candidate_limit`.
- **RED — malformed RRF score:** `.venv/bin/pytest tests/test_reranking.py::test_malformed_rrf_score_never_reaches_reranker -q` failed with an uncaught Pydantic validation error.
- **GREEN — malformed RRF score:** the same test passed: `1 passed in 2.87s`; malformed/non-finite candidate scores are discarded before reranking.
- **RED — duplicate chunks:** `.venv/bin/pytest tests/test_reranking.py::test_duplicate_chunks_are_reranked_once_using_highest_rrf_score -q` failed because both duplicate points reached the reranker and caused a strict score-count mismatch.
- **GREEN — duplicate chunks:** the same test passed: `1 passed in 2.51s`; exact duplicates are scored once using the highest deterministic RRF candidate and conflicting duplicate payloads fail closed.
- **RED — malformed reranker output:** `.venv/bin/pytest tests/test_reranking.py::test_malformed_cross_encoder_scores_fail_closed -q` failed with a raw Pydantic validation error for a non-finite score.
- **GREEN — malformed reranker output:** the same test passed: `1 passed in 2.99s`; count mismatches, exceptions, non-numeric, boolean, and non-finite reranker scores now fail closed with `RuntimeError`.
- **GREEN — reranking security regression:** `.venv/bin/pytest tests/test_reranking.py -q` passed `6 passed in 3.03s`, including proof that unauthorized/malformed chunks never reach the reranker, the one filtered RRF query uses ten broad candidates, and final result models omit authorization metadata and candidate IDs.
- **RED — pinned local model loader:** `.venv/bin/pytest tests/test_reranking.py::test_load_reranker_uses_pinned_small_fastembed_model -q` failed during collection because `RERANK_MODEL` and `load_reranker` did not exist.
- **GREEN — pinned local model loader:** the same test passed: `1 passed in 2.67s`; the loader uses FastEmbed `TextCrossEncoder` with `Xenova/ms-marco-MiniLM-L-6-v2`, and `fastembed==0.9.1` is pinned.
- **GREEN — retrieval regression:** `.venv/bin/pytest tests/test_retrieval.py tests/test_reranking.py -q` passed `38 passed in 4.19s`.

### Grounded answers and citations

- **RED — grounded orchestration:** `.venv/bin/pytest tests/test_answers.py::test_answer_uses_only_final_ranked_chunks_and_validated_sources -q` failed during collection with `ModuleNotFoundError: No module named 'counselbot.answers'`.
- **GREEN — grounded orchestration:** the same test passed: `1 passed in 2.81s`; the provider receives only the final three evidence chunks, an explicit untrusted-evidence instruction and delimiters, and cited sources are deduplicated in ranked order.
- **RED — neutral empty result:** `.venv/bin/pytest tests/test_answers.py::test_empty_results_return_neutral_message_without_generation -q` failed because the generation provider was called with empty evidence.
- **GREEN — neutral empty result:** the same test passed: `1 passed in 2.56s`; empty retrieval returns the exact neutral message and empty sources without calling generation.
- **RED — invented citation:** `.venv/bin/pytest tests/test_answers.py::test_provider_cannot_invent_a_source_citation -q` first failed because provider citation `E99` was silently ignored; a follow-up RED proved an invented `[E99]` answer marker could bypass an allowed structured citation.
- **GREEN — invented citation:** the final focused test passed: `1 passed in 2.66s`; both structured citation IDs and answer citation markers must belong to the exact final evidence set.
- **RED — citation mapping:** `.venv/bin/pytest tests/test_answers.py::test_answer_markers_must_match_structured_citations -q` failed because answer marker `[E2]` could disagree with structured citation `E1`.
- **GREEN — citation mapping:** the same test passed: `1 passed in 2.47s`; answer markers and structured citations must match exactly before sources are returned.
- **RED — hidden final metadata:** `.venv/bin/pytest tests/test_answers.py::test_hidden_metadata_from_retriever_fails_closed_before_generation -q` failed because an extra `matter_id` field was silently ignored and generation was called.
- **GREEN — hidden final metadata:** the same test passed: `1 passed in 2.87s`; final evidence models are strict and forbid extra fields before provider construction.
- **RED — evidence delimiter injection:** `.venv/bin/pytest tests/test_answers.py::test_document_text_cannot_break_untrusted_evidence_delimiters -q` failed because document text could inject a closing evidence tag.
- **GREEN — evidence delimiter injection:** the same test passed: `1 passed in 2.64s`; evidence text is escaped before prompt rendering while the structured request retains the canonical text.
- **RED — final evidence bound:** `.venv/bin/pytest tests/test_answers.py::test_more_than_configured_final_chunks_fail_closed_before_generation -q` failed because four chunks reached a service configured for a top three.
- **GREEN — final evidence bound:** the same test passed: `1 passed in 2.82s`; orchestration independently rejects retriever output larger than `top_n` before generation.
- **RED — uncited generated answer:** `.venv/bin/pytest tests/test_answers.py::test_generated_answer_requires_at_least_one_final_evidence_citation -q` failed because an answer with no citations was accepted.
- **GREEN — uncited generated answer:** the same test passed: `1 passed in 2.51s`; non-empty final evidence requires at least one exact final-set citation.
- **GREEN — answer security regression:** `.venv/bin/pytest tests/test_answers.py -q` passed `8 passed in 2.92s`; provider input contains no chunk IDs, role names, matter names, tools, or extra retrieval authority.

### Fixed-query evaluation

- **RED — private fixed benchmark:** `.venv/bin/pytest tests/test_evaluation.py::test_evaluation_report_has_five_fixed_queries_and_private_mode -q` failed during collection because `counselbot.evaluation` did not exist.
- **GREEN — private fixed benchmark:** the same test passed: `1 passed in 0.34s`; five fixed queries include expected source and section, and reports are created mode `0600`.
- **RED — order comparison:** `.venv/bin/pytest tests/test_evaluation.py::test_evaluate_cases_compares_rrf_and_reranked_order -q` failed because `evaluate_cases` did not exist.
- **GREEN — order comparison:** the same test passed: `1 passed in 2.38s`; reports capture RRF order, reranked order, expected ranks, and top-three relevance.
- **RED — evaluation CLI:** `.venv/bin/pytest tests/test_evaluation.py::test_evaluation_only_cli_is_available -q` failed because `scripts/evaluate_phase4.py` did not exist.
- **GREEN — evaluation CLI:** the same test passed: `1 passed in 7.02s`; the CLI exposes only index/output paths and uses fixed trusted contexts embedded in evaluation code.
- **LIVE — local cross-encoder:** `.venv/bin/python scripts/evaluate_phase4.py --index indexes/counselbot_qdrant --output artifacts/phase-4-evaluation.json` downloaded/loaded the local ONNX model and wrote five outcomes against the 141-point index. All five expected source/section pairs were in the reranked top three; order changed for three of five queries. The report is mode `0600` and ignored through `artifacts/`.
- **GREEN — final full suite:** `.venv/bin/pytest tests -q` passed `96 passed in 373.16s`; `.venv/bin/python -m pip check` returned `No broken requirements found.` and `git diff --check` was clean.
- **RED — complete citation grammar:** six malformed marker variants (`[ E99 ]`, `[e99]`, `[E 99]`, `[Source 99]`, `[[E99]]`, and an unmatched `[E99`) were accepted or produced the wrong failure; the focused parametrized test failed `6` cases.
- **GREEN — complete citation grammar:** every square bracket in provider output must now belong to an exact allowed `[E<number>]` marker. The focused regression passed `6 passed`, and the complete answer suite passed `14 passed`.

## Phase 5

- **RED — secure SQL service:** `.venv/bin/pytest tests/test_sql_rag.py -q` failed `28` tests because `counselbot.sql_rag` did not exist.
- **GREEN — scoped analytics:** the same suite passed `28 passed in 0.51s`. It covers count/sum/date/group/list analysis, same-role matter differences, empty matters, GC wildcard, role/table denial, source immutability, malformed provider output, result bounds, formatter minimization, and write/bypass/DoS payloads.
- **RED→GREEN — explicit VM-step bound:** the focused column/step-limit test initially failed because a small aggregate completed before the progress callback; adaptive callback intervals now enforce even very small configured limits and the SQL suite passes `29 passed in 0.47s`.
- **LIVE — source integrity and access differences:** source SHA-256 remained `9c320e65cbbaa7f1b48911c8479d4f9cb9788fd3a94798a83f7093779f3a1593` with 65 contract and 47 litigation rows. Scoped count/value results were Rao `62 / 21779.0`, Nair `59 / 38849.0`, empty `58 / 17849.0`, GC contracts `65 / 45249.0`, and GC litigation `47 / 39397.2`.

## Phase 6

- **RED — HTTP boundary:** `.venv/bin/pytest tests/test_api.py -q` failed collection with `ModuleNotFoundError: No module named 'counselbot.api'`.
- **GREEN — endpoint and auth security:** the same suite passed `22 passed in 5.82s`, covering all five endpoints, generic login failures/lockout, identity-field rejection, SQL routing/restrictions, current-user re-resolution, collection enumeration resistance, token attacks, deletion/auth-version revocation, explicit demo mode, health secrecy/readiness, body limits, CORS absence, and loopback-only launch.
- **RED→GREEN — signed JTI mutation:** a correctly signed replacement JTI was initially accepted (`1 failed`); issued-JTI server state now requires the exact live token ID and the complete API suite passes `22 passed in 3.52s`.
- **RED→GREEN — security headers on early rejection:** the oversized-body regression failed with missing `X-Content-Type-Options`; all middleware exits now apply the security header set and the focused test passes.
- **LIVE — real-index TestClient smoke:** deterministic fake answer providers plus the real 141-point index/local reranker returned HTTP 200 for health, `/me`, document chat, and SQL chat. Document chat cited the Falcon due-diligence memo; SQL chat returned 62 accessible contracts and empty sources. No network listener or cloud call was used.
- **GREEN — integrated suite:** `.venv/bin/pytest tests -q` passed `152 passed in 305.12s` before final documentation/refinement.
- **GREEN — final suite:** `.venv/bin/pytest tests -q` passed `153 passed in 279.08s` with no warnings after security refinements.

## Independent-review blocker fixes

- **RED — streamed request bodies:** the new raw-ASGI cases returned HTTP 422 for oversized bodies without `Content-Length`, across multiple chunks, and behind a false small `Content-Length`; only the declared-length check existed. **GREEN:** `tests/test_api.py` passes with receive-boundary accounting, immediate 413 at byte 1025, no consumption of a following chunk, exact-1024-byte replay into FastAPI, malformed-length 400, and security headers on every tested exit.
- **RED — SQL parse complexity:** adversarial IN lists, 200 projections/aliases, 300 boolean terms, deep parentheses, long identifiers/literals, and a 25,000-character parser sentinel were accepted or reached execution/result limits. **GREEN:** conservative character/UTF-8 byte checks run before `sqlglot`; bounded iterative AST validation covers nodes, depth, IN items, projections, aliases, predicates, GROUP BY, ORDER BY, identifiers, and literals. The focused SQL suite passes `46 passed`, including thousand-term/projection cases and four normal analytical query shapes.
- **RED — concurrent login/state bounds:** the store had no synchronization, expiry pruning, strict configured state maximum, or deterministic state inspection seam. A compare barrier now forces concurrent synchronous `/login` requests through the old lost-update window. **GREEN:** one lock serializes failure-state decisions; 12 simultaneous failures lock the valid credential, unknown usernames allocate no state, known failure state is bounded by `max_login_failure_entries`, and expired entries are pruned.
- **RED — matter-specific analytics:** restricted, fabricated, and unknown project/matter labels reached SQL generation; permitted Falcon analytics used `NONE + MTR-017` instead of Falcon alone. **GREEN:** known IDs and explicit `Project <known>`/`matter <known>` labels are resolved conservatively before SQL service construction. Restricted and fabricated `MTR-*` requests return the same exact neutral schema/message with no provider call. Trusted target scopes are subset-validated and the real DB smoke returns 4 Falcon-only contracts, while GC wildcard behavior remains intact.
- **RED — response assignment types:** `ChatResponse.retrieval_type` and `access_status` were unconstrained strings. **GREEN:** both are exact `Literal` unions, proved by type-introspection regression tests.
- **RED→GREEN — canonical token encoding:** the full suite exposed a final-character JWT mutation that could decode to the same signature bytes. Canonical base64url re-encoding is now required, and all token-attack cases pass.
- **RED→GREEN — strict state/header review:** a configuration could set the failure-state maximum below the number of known users, weakening lockout for users that could not receive an entry; response routes could also retain weaker values for security-header names. Startup now rejects an impossible state cap, and the middleware replaces all four controlled headers with hardened values.
- **GREEN — focused verification:** `.venv/bin/pytest tests/test_api.py -q` passed `39 passed`; `.venv/bin/pytest tests/test_sql_rag.py -q` passed `46 passed`; pip check, compileall, and `git diff --check` were clean.
- **GREEN — final full suite:** `.venv/bin/pytest tests -q` passed `187 passed in 287.80s` with no warnings.
- **LIVE — real-index TestClient:** the existing 141-point local index and deterministic providers returned the Falcon due-diligence memo for document RAG, Falcon-only SQL count `4`, and byte-for-byte identical neutral responses for restricted Meridian and fabricated `MTR-999` requests. No cloud provider was called.

## Final review blocker fix cycle 2

- **RED — issued-token state:** focused API tests failed because active-token settings did not exist, JTI methods were unsynchronized, and successful logins had no global or per-user bound. **GREEN:** a dedicated JTI lock now serializes registration, expiry pruning, lookup, and oldest-first eviction under validated global/per-user caps; concurrent under-cap and over-cap regressions preserve updates and enforce both bounds without acquiring the login-failure lock.
- **RED — nested SQL and quote-aware depth:** a 33-projection nested `SELECT` reached execution, while more than 40 parentheses inside quoted SQLite strings were rejected by the pre-parser guard. **GREEN:** every nested `SELECT` receives projection/alias/group/order/predicate checks, and the scan now handles single/double quotes and doubled escapes while leaving unmatched quotes to normal parser rejection.
- **RED — routing and matter syntax:** bare Falcon/Harbor aliases, arbitrary `Project-*` text, and substring markers such as `count` in `counterparty` or `case` in `showcase` changed routing or scope. **GREEN:** compiled word/phrase patterns require clear analytical intent, litigation checks use whole words, and matter narrowing recognizes only exact `MTR-*` identifiers or explicit known `Project`/`matter` phrases. Fabricated neutrality uses `MTR-999` without turning unknown project names into an existence oracle.
- **GREEN — final fix cycle 2 verification:** focused API/SQL suites passed `119 passed`; the complete suite passed `221 passed in 268.96s`; pip check, compileall, diff checks, and the added-line security scan were clean. The source database SHA-256 remained `9c320e65cbbaa7f1b48911c8479d4f9cb9788fd3a94798a83f7093779f3a1593`.
- **LIVE — final fix cycle 2 real-index TestClient:** the existing local index returned the Falcon due-diligence memo and Falcon-only SQL count `4`; restricted `Project Meridian` and fabricated `MTR-999` returned byte-for-byte identical neutral responses. Health and `/me` also returned HTTP 200, with no cloud call or network listener.
- **RED — complete SQLite quoted-identifier scan:** focused tests proved backtick-quoted and bracket-quoted identifiers containing 41 parentheses were incorrectly rejected by the pre-parser nesting guard.
- **GREEN — complete SQLite quoted-identifier scan:** the scanner now ignores parentheses inside single-, double-, backtick-, and bracket-quoted SQLite text/identifiers while malformed unmatched forms still fail parsing. The focused regression passed `10 passed`.

## Phase 7

- **Inherited RED — frontend contract:** the interrupted implementation retained tests written before production files; its first recorded `npm test` run failed, and two test-harness corrections were started before interruption. Because that agent implemented the initial horizontal slice before running the suite, this is weaker evidence than one observed RED per vertical slice. Subsequent corrections below use focused observed RED→GREEN cycles.
- **GREEN — inherited implementation:** after correcting the inherited test harness, `npm test` passed `11 tests`; the UI and BFF behavior were then expanded with production-handler tests rather than source-string assertions.
- **RED→GREEN — timeout normalization:** the deterministic abort regression failed because a cross-realm `DOMException` surfaced as `aborted` instead of the generic timeout. Structural `AbortError` recognition now normalizes it to `upstream timeout`; the focused security suite passed.
- **RED→GREEN — exact proxy surface:** a new regression showed `/health`, wrong methods, and arbitrary forwarded headers were accepted by the generic upstream helper. The helper now permits only `POST /login`, `GET /me`, and `POST /chat`, exact methods/body presence, and only a bounded Bearer authorization header where required.
- **RED→GREEN — strict media type:** a `text/plain` login body parsed as JSON. The BFF now requires exact `application/json` in addition to declared and streamed 8 KiB limits and exact object schemas.
- **RED→GREEN — empty access context:** the rendered empty-matters state was neutral, but an empty collections list left a blank region. The focused UI regression now passes with explicit `No accessible collections` and `No assigned matters` states.
- **GREEN — final frontend suite:** `npm test` passed `23 tests` across four files with no warnings; `npm run lint`, TypeScript during `npm run build`, and the optimized Next.js production build passed. `npm audit --omit=dev` and full `npm audit` both reported `0 vulnerabilities`.
- **LIVE — production BFF and browser:** a real `next start` listener on exact `127.0.0.1:13000` called a deterministic fixture on exact `127.0.0.1:18080`. HTTP and browser smokes completed login → `/me` → exact-question `/chat` → logout. The browser displayed API-supplied role, collections, matter, retrieval/access badges, answer, document, section, and collection; `document.cookie` remained empty before and after logout. `/proc/net/tcp` showed loopback-only listeners and no listeners after both processes were stopped.
- **GREEN — repository regression:** the accepted backend remained `225 passed`; pip check, compileall, and `git diff --check` passed. The database SHA-256 remained `9c320e65cbbaa7f1b48911c8479d4f9cb9788fd3a94798a83f7093779f3a1593`.

## Phase 8

- **RED — startup signal race:** the launcher installed traps and cleanup after spawning children; adversarial SIGTERM during the startup window left orphan listeners. **GREEN:** traps and cleanup are installed before any child is created; pre-assigned empty PID variables skip missing children. Focused startup-signal race test passes `4 passed` across 50 adversarial SIGTERM/SIGINT attempts plus real launcher tree isolation.
- **RED — residual fork-to-registration and inherited-disposition races:** fresh stress against `dc864f5` found surviving Next listeners at attempts 3 and 15. The shell still had non-atomic `command &` then `pid=$!` sequences. After introducing the supervisor, the deterministic inherited-`SIG_IGN` regression failed exactly because both spawned groups reported `ignored` instead of `default`. Resetting supervisor dispositions and adding `setsigdef` made that regression green, but stress still found listeners at attempt 23 and at attempt 7 of the third repeated run, proving a pre-interpreter shell/Python startup gap remained. A deterministic copied-launcher probe then failed with an empty signal mask instead of `{SIGINT,SIGTERM}`. **GREEN:** early traps cover both shell passes; GNU `env` resets and blocks both signals before Python initialization; the supervisor keeps them blocked across `posix_spawnp` registration, gives children default dispositions, consumes termination synchronously, and reaps only registered groups. Three fresh 50-attempt runs passed (`150` attempts), with ports 3000/8000 empty afterward.
- **RED — clean-install model provisioning:** an explicitly empty cache failed the real composition at `BAAI/bge-small-en-v1.5` with `RuntimeError: cached local inference models are unavailable`; invoking the acquisition command without authority failed with `PermissionError: model acquisition requires explicit --allow-network authorization`. Initial provisioning tests failed collection with `ModuleNotFoundError: counselbot.model_cache`. **GREEN:** `scripts/provision_models.py` requests exactly the pinned dense/sparse/reranker identifiers only after `--allow-network`, records identity/license/file hashes, detects tampering/escape, and verifies all three models with local-only loading. The authorized cache later verified offline and passed the real composition and launcher probes.
- **RED — provisioning environment leakage:** the complete cache-backed suite passed model-cache tests but the later real launcher inherited a deleted pytest cache path and exited before readiness; a focused regression showed all three caller variables overwritten. **GREEN:** acquisition and verification now scope and restore `FASTEMBED_CACHE_PATH`, `HF_HUB_OFFLINE`, and `TRANSFORMERS_OFFLINE` even on exit. The complete backend passed `271`; frontend passed `24`, lint, build, and both zero-vulnerability audits; compileall, pip check, shell syntax, offline cache verification, `git diff --check`, and the added-line security scan passed.
- **RED — inherited ignored INT/TERM at the shell boundary:** separate deterministic SIGINT and SIGTERM cases inherited `SIG_IGN`, delivered the early signal, then observed root resolution and supervisor execution complete with status zero. Shell traps cannot recover a signal already discarded under an inherited ignored disposition. **GREEN:** before root resolution, secret handling, or any child/exec transition, the launcher now reads its own `SigIgn` mask using only shell builtins and refuses startup with status `125` when either termination signal is unsafe or the mask cannot be verified. Both cases exit nonzero without root-resolution/supervisor markers or listeners; ordinary startup, runtime cleanup, exact loopback, and recursive secret isolation remain green. Three fresh 50-attempt stress runs passed.
- **RED — symlink model-cache root:** verification resolved the root before validation and reported only a missing manifest, while authorized provisioning followed the root and entered acquisition. **GREEN:** both operations validate the lexical root with `lstat` before resolving, loading, trusting, or creating cache content; root symlinks fail closed, while the existing contained Hugging Face-style internal-symlink regression remains green.

## Phase 7 fail-closed review correction

- **RED→GREEN — canonical mutation metadata:** the focused mutation-origin test failed `expected false to be true` against the prior protocol/origin behavior. The completed regression table covers exact canonical HTTP/HTTPS success plus userinfo, password, path, serialized slash, query, fragment, malformed/comma Origin, and non-canonical/comma/whitespace/userinfo/path Host rejection. After strict Host parsing and exact URL-component/serialization checks, the focused test passed `1 passed`.
- **RED→GREEN — raw upstream origin syntax:** the focused table failed because `http://127.0.0.1/` was WHATWG-normalized and reached request validation (`upstream headers`) instead of failing configuration. A raw regex now permits only `http://127.0.0.1` plus an optional canonical decimal port `1`–`65535`, followed by URL consistency checks. The table rejects localhost/HTTPS, trailing slash/dot, paths, query/fragment, userinfo, whitespace/control, slash variants, IPv6/mapped addresses, integer/octal/hex/short IPv4, zero/out-of-range/leading-zero ports; five canonical forms succeed. A follow-up RED caught canonical port 80 being rejected because WHATWG omits the default port; the consistency check now handles that normalization without relaxing raw syntax. The focused test passed `1 passed`.
- **RED→GREEN — login 401 cookie expiry:** with an existing `counselbot_session`, the focused route test failed because the response had no `Set-Cookie` deletion (`expected '' to contain 'counselbot_session='`). Login now expires the session on every upstream 401 with the same bounded HttpOnly/Strict cookie policy used elsewhere; the focused test passed `1 passed`.
- **GREEN — focused and full frontend:** combined security/route suites passed `15 passed`; the full frontend suite passed `24 passed` across four files. Lint, TypeScript, production build, `npm audit --omit=dev`, and full `npm audit` passed with zero vulnerabilities.
- **GREEN — backend and immutable data regression:** `.venv/bin/pytest tests -q` passed `225 passed in 268.18s`; pip check, compileall, and `git diff --check` passed. The database SHA-256 remained `9c320e65cbbaa7f1b48911c8479d4f9cb9788fd3a94798a83f7093779f3a1593`.
- **LIVE — corrected production boundary:** canonical origin login returned 200. Userinfo, query, fragment, path, comma/duplicate Origin, malformed URL, and comma Host probes each returned 403. Both loopback processes were stopped and `/proc/net/tcp*` showed no remaining listener on ports 13000 or 18080.

## Phase 8 runtime review correction

- **RED — honest readiness:** focused health regressions returned HTTP 200 for false/raising readiness probes and arbitrary non-`None` objects; `SQLServiceFactory` had no readiness method. **GREEN:** an explicit runtime-checkable probe contract now requires exact `True`, catches exceptions as unavailable, and validates the SQLite source/schema read-only. Missing and wrong-schema databases return not-ready; the composed real demo returns ready.
- **RED — resource ownership:** `create_app` rejected owned resources and composition failure left the allocated retriever open. **GREEN:** explicit caller-declared ownership is wired to FastAPI lifespan, deduplicated by identity, and closed once in reverse order; local composition closes partial allocation. Generic injected services are never implicitly closed.
- **RED — Python offline enforcement:** with an empty FastEmbed cache and socket/HTTP denial, direct composition attempted `huggingface.co`. **GREEN:** composition now sets both offline flags before model construction and all three FastEmbed constructors use `local_files_only=True`; the missing-cache regression records zero network attempts and a clear startup error.
- **RED — launcher isolation:** the accepted launcher globally exported both secrets. **GREEN:** separate scrubbed process environments now isolate the API token secret and BFF password, retain only required cache/runtime/app names, use separate process groups, and terminate/reap both groups. The `/proc` probe inspects the actual API and Next listener descendants and reports names only; secrets are absent from argv.

## Final Phase 8 runtime blocker correction

- **RED — complete launcher tree:** the recursive live probe found the accepted background shell-function wrappers retained the launcher's ambient environment and both input secrets. The replacement regression requires an early `env -i` exec, no background shell function/subshell, and launches the real script with `OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY`, `SESSION_SECRET`, and `DATABASE_URL` sentinels. **GREEN:** a private `0700` directory/`0600` NUL-delimited handoff is opened on a descriptor and unlinked before exec/readiness; the persistent launcher exports no app secret; direct `setsid env -i` branches isolate token/password. Twenty-five recursive `/proc` snapshots covered five live launcher/API/npm/Next processes, found no ambient sentinel or dual-secret process and no secret in argv/logs, then verified handoff absence, descendant reaping, and ports 3000/8000 released.
- **RED — best-effort shutdown:** focused API tests stopped at the first failing close, so earlier resources were skipped; a failing `HybridRetriever.client.close()` left the retriever falsely marked closed. **GREEN:** reverse-order identity-deduplicated cleanup attempts every resource, aggregates multiple failures, groups a simultaneous application/composition error without dropping it, and marks the retriever closed only after client success. Focused lifecycle/retriever/composition regressions pass.
- **GREEN — complete corrected backend:** the suite was split below the timeout boundary: `63 passed in 278.40s` plus `197 passed in 15.33s`, for `260 passed` total. Frontend remained 4 files / `24 passed`; lint, production build, both dependency audits, compileall, pip check, evaluation, and database checks passed.
- **RED→GREEN — private extraction launcher mode:** the first corrected clean-extraction backend run reached 62 passes but the real-launch probe could not execute the privately extracted `0600` shell file directly. The probe now invokes the exact extracted script through `bash`, matching a private verifier extraction without weakening the script or archive modes.
