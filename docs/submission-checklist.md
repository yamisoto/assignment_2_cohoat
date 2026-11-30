# Phase 8 submission checklist

- [x] Synthetic dataset disclosure and non-production limitations are explicit.
- [x] Provider-neutral core remains not-ready without providers.
- [x] Explicit local composition uses embedded 141-point Qdrant, local FastEmbed reranker, extractive `[E1]` provider, and deterministic scoped SQL.
- [x] Health is fail-closed through explicit document/SQL readiness probes, including exact SQLite schema and closed/unavailable retrieval state.
- [x] Owned Qdrant resources close once through ASGI lifespan and partial composition failure cleanup.
- [x] Direct Python composition forces offline/local-only model loading; missing cache makes no network attempt.
- [x] API/BFF child environments isolate token secret and demo password; live listener descendants were checked through `/proc` without printing values.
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
