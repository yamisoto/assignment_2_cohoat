# Phase 8 submission checklist

- [x] Synthetic dataset disclosure and non-production limitations are explicit.
- [x] Provider-neutral core remains not-ready without providers.
- [x] Explicit local composition uses embedded 141-point Qdrant, local FastEmbed reranker, extractive `[E1]` provider, and deterministic scoped SQL.
- [x] Health is fail-closed through explicit document/SQL readiness probes, including exact SQLite schema and closed/unavailable retrieval state.
- [x] Owned resources close once in reverse order; shutdown continues after failures, aggregates all errors without dropping a simultaneous application error, and leaves a failed retriever close retryable; partial composition uses the same cleanup path.
- [x] Direct Python composition forces offline/local-only model loading; missing cache makes no network attempt.
- [x] Explicit model bootstrap refuses implicit acquisition, pins the three identifiers/metadata, hashes all cache files, detects tampering, and verifies offline loading. The cache itself is not in the ZIP and still needs separately authorized acquisition on a fresh machine.
- [x] The persistent launcher is early-reexeced under `env -i`; a blocked-signal Python supervisor atomically spawns/registers separate process groups; recursive `/proc` checks cover launcher/API/npm/Next descendants with ambient sentinels, per-branch app-secret isolation, argv/log secrecy, group cleanup, and port release.
- [x] The accepted Phase 8 submission archive contains the local-extractive demo, not the later uncommitted cloud integration. Cloud results below are separate and do not accept the final cloud UI.
- [x] Backend tests, compileall, pip check, Phase 4 evaluation, DB hash/integrity/counts completed.
- [x] Frontend tests, lint, production build, and dependency audits completed.
- [x] Desktop/mobile browser flow and console/focus checks completed; services stopped afterward.
- [x] Deterministic archive built twice with identical SHA256 and sidecar.
- [x] Archive statically audited before private extraction; manifest, file hashes, DB hash, paths, types, collisions, sizes, and exclusions verified.
- [x] Extracted backend and frontend gates and a real extracted loopback demo completed.
- [x] Added-line security scan, `git diff --check`, and clean committed source tree completed.

The checked entries above describe the **historical local-only Phase 8 ZIP**, not a current cloud release. In particular, its clean committed-tree and two-build claims do not apply to the uncommitted cloud/evidence work. The cloud-inclusive final release checklist is still open:

- [x] Offline three-mode retrieval comparison measured ten synthetic queries across dense-only, hybrid RRF, and hybrid+rerank (30 results; corrected 2026-12-24); evidence: `artifacts/final-qa/three-mode-retrieval.json` and `artifacts/final-qa/three-mode-retrieval.md`. This is retrieval-only, not answer/UI acceptance.
- [x] Direct synthetic Workers AI adapter acceptance passed exactly four requests: readiness, document generation, SQL generation, SQL explanation, **under the old document-output schema**. It does not validate the current generated-answer schema or full UI.
- [x] Historical direct old-schema four-request acceptance and earlier failed UI attempts are retained as context, not current-schema proof. Prior Falcon privacy attribution to `Vendor_MSA_Template.pdf` §8 was rejected; the earlier scoped SQL UI failed generically at POST 3. Separately approved one-POST direct SQL diagnostic checked generation/parser/execution only.
- [x] Final owner-authorized guarded current-schema full UI run: **exactly four synthetic Llama POSTs** (readiness, document, SQL generation, SQL explanation). Falcon waiver answer named Tessera Motors and Orbis Auto with `[E1]` from `Project_Falcon_Due_Diligence_Memo.pdf` §2; scoped Rao SQL answer returned **62 contracts**, `sources=[]`. Four zero-generation role/matter walls and authority boundary were observed; signed-out `/api/session/me` returned HTTP 401.
- [x] Eight actual screenshots under `docs/evidence/screenshots/`:
- `docs/evidence/screenshots/01-rao-meridian-neutral.png`
- `docs/evidence/screenshots/02-rao-fabricated-neutral.png`
- `docs/evidence/screenshots/03-rao-litigation-role-wall.png`
- `docs/evidence/screenshots/04-iyer-analytics-role-wall.png`
- `docs/evidence/screenshots/05-rao-falcon-waiver-citation.png`
- `docs/evidence/screenshots/06-rao-scoped-contract-count.png`
- `docs/evidence/screenshots/07-rao-authority-boundary.png`
- `docs/evidence/screenshots/08-signed-out-session-boundary.png`
- [x] Proposed architecture HTML/SVG captions updated to distinguish current technical live success from deployment.
- [ ] Independent final cloud-inclusive tree/evidence review, including human review of answer entailment and screenshot integrity.
- [ ] Human owner attestation of real UI acceptance and release provenance.
- [ ] Clean reviewed commit, then exact cloud-inclusive archive/manifest build and verification against that commit. Historical local-extractive ZIP is not this artifact.
- [x] Source published to `https://github.com/yamisoto/assignment_2_cohoat` (2026-12-24). No deployment is claimed.
- [ ] Repository link submitted on the assignment dashboard.

Synthetic assignment data only; strict £0 requires an already-authorized Workers Free account with no payment method or paid usage, no AI Gateway/logging/caching/state, and stopping at free quota. See `docs/cloudflare-workers-ai.md`.

Historical local-extractive Phase 8 delivery files (generated, ignored by Git; **not** the cloud-inclusive final submission):

- `dist/CounselBot-Phase8-Submission.zip`
- `dist/CounselBot-Phase8-Submission.zip.sha256`

Run `PYTHONPATH=src .venv/bin/python scripts/verify_submission.py dist/CounselBot-Phase8-Submission.zip` to audit and privately extract a copy under `$TMPDIR`.
