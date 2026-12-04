# Phase 8 submission checklist

- [x] Synthetic dataset disclosure and non-production limitations are explicit.
- [x] Provider-neutral core remains not-ready without providers.
- [x] Explicit local composition uses embedded 141-point Qdrant, local FastEmbed reranker, extractive `[E1]` provider, and deterministic scoped SQL.
- [x] Health is fail-closed through explicit document/SQL readiness probes, including exact SQLite schema and closed/unavailable retrieval state.
- [x] Owned resources close once in reverse order; shutdown continues after failures, aggregates all errors without dropping a simultaneous application error, and leaves a failed retriever close retryable; partial composition uses the same cleanup path.
- [x] Direct Python composition forces offline/local-only model loading; missing cache makes no network attempt.
- [x] Explicit model bootstrap refuses implicit acquisition, pins the three identifiers/metadata, hashes all cache files, detects tampering, and verifies offline loading. The cache itself is not in the ZIP and still needs separately authorized acquisition on a fresh machine.
- [x] The persistent launcher is early-reexeced under `env -i`; a blocked-signal Python supervisor atomically spawns/registers separate process groups; recursive `/proc` checks cover launcher/API/npm/Next descendants with ambient sentinels, per-branch app-secret isolation, argv/log secrecy, group cleanup, and port release.
- [x] API and frontend bind exact `127.0.0.1`; no public bind, cloud provider, deployment, or push.
- [x] Backend tests, compileall, pip check, Phase 4 evaluation, DB hash/integrity/counts completed.
- [x] Frontend tests, lint, production build, and dependency audits completed.
- [x] Desktop/mobile browser flow and console/focus checks completed; services stopped afterward.
- [x] Deterministic archive built twice with identical SHA256 and sidecar.
- [x] Archive statically audited before private extraction; manifest, file hashes, DB hash, paths, types, collisions, sizes, and exclusions verified.
- [x] Extracted backend and frontend gates and a real extracted loopback demo completed.
- [x] Added-line security scan, `git diff --check`, and clean committed source tree completed.

Delivery files (generated, ignored by Git):

- `dist/CounselBot-Phase8-Submission.zip`
- `dist/CounselBot-Phase8-Submission.zip.sha256`

Run `PYTHONPATH=src .venv/bin/python scripts/verify_submission.py dist/CounselBot-Phase8-Submission.zip` to audit and privately extract a copy under `$TMPDIR`.
