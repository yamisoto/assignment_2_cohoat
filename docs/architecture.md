# CounselBot architecture and trust boundaries

## Scope

CounselBot is a non-production, loopback-only demonstration over entirely synthetic legal data. The provider-neutral core stays fail-closed when no providers are injected. Phase 8 adds a separate, explicit `local-extractive` composition; it does not enable cloud generation or change the accepted authorization rules.

## Data flow

```text
Browser (untrusted)
  | same-origin requests; HttpOnly session cookie
  v
Next.js BFF :3000 (127.0.0.1 only)
  | fixed backend origin; bearer token never returned to browser JS
  v
FastAPI :8000 (127.0.0.1 only)
  |-- server-owned user record -> role + matter AccessContext
  |-- document route
  |     -> identical dense/sparse authorization filters
  |     -> embedded Qdrant generation (141 synthetic chunks)
  |     -> post-retrieval authorization validation
  |     -> local FastEmbed cross-encoder
  |     -> deterministic top-evidence excerpt + exact [E1]
  |-- analytical route
        -> narrow deterministic intent grammar
        -> per-request authorized in-memory SQLite copy
        -> constrained SQL validator + SQLite authorizer/bounds
        -> deterministic row formatter
```

No browser-provided role, matter, collection, table, column, SQL, token, backend URL, or provider endpoint is trusted. Identity is recovered from a short-lived signed token and rechecked against the current server-owned user record on every request.

## Trust boundaries

1. **Browser to BFF:** Host, Origin, method, body bytes, JSON shape, and usernames are untrusted. The BFF accepts an allowlisted demo username only, inserts the demo password server-side, fixes the upstream route/origin, and stores tokens in an HttpOnly, SameSite=Strict cookie.
2. **BFF to FastAPI:** The bearer token is untrusted until exact header, signature, claim set, issuer, audience, lifetime, JTI, auth version, role, and matter checks pass. Request bodies are bounded at the ASGI receive boundary.
3. **Identity to retrieval:** `AccessContext` is immutable and server-resolved. Dense and sparse branches receive the same Qdrant filter. Payloads are validated and authorization is checked again before reranking.
4. **Evidence to answer:** Retrieved text is untrusted data. The accepted `AnswerService` delimiters and escapes evidence, and rejects absent, mismatched, malformed, or invented citations. The local provider can only excerpt the first authorized evidence record.
5. **Question to SQL:** The local grammar selects from fixed templates only. The accepted SQL service still parses and validates generated SQL, exposes only scoped copies and allowlisted columns, installs a SQLite authorizer, and applies AST, time, VM-step, row, and column bounds. Readiness opens the source read-only and validates the exact schema.
6. **Application lifecycle:** Only explicitly owned resources are registered with the FastAPI lifespan. Shutdown deduplicates by identity, attempts every close in reverse allocation order, and aggregates failures only after all attempts. If application and cleanup failures coincide, both remain members of one exception group. Local composition uses the same cleanup path for partial allocation. A `HybridRetriever` is marked closed only after its client closes successfully, so a failed close remains retryable. Generic injected resources remain caller-owned.
7. **Files to release:** The builder reads an explicit allowlist and rejects symlinks/special files and unexpected secret-looking names. The verifier audits the ZIP before extraction, validates every manifest hash and the database hash, then extracts with private permissions under `$TMPDIR` (configured as `/opt/data/cache/scratch`).

## Runtime composition

- `counselbot.runtime:app`: provider-neutral core; not ready without injected providers.
- `counselbot.demo_runtime:app`: explicit local demo; import requires `COUNSELBOT_MODE=local-demo` and a token secret of at least 32 bytes.
- `counselbot-api`: exact `127.0.0.1` Uvicorn launcher for the explicit demo composition.
- `scripts/run_local_demo.sh`: before root resolution, secret handling, or any child/exec transition, reads its own Linux signal-disposition mask with shell builtins and refuses startup if SIGINT or SIGTERM was inherited as ignored (or if the disposition cannot be verified). Safe default-disposition startup then captures the two app secrets in a private `0700` temporary directory/`0600` handoff file, opens a private descriptor, unlinks the handoff, and exec-replaces the original shell under `env -i`. Early traps cover both shell passes; the final GNU `env` exec resets and blocks SIGINT/SIGTERM before Python initialization. `counselbot.demo_supervisor` reads the unexported descriptor, keeps termination signals blocked, creates each service as a new session with `posix_spawnp(..., setsigdef={SIGINT,SIGTERM}, setsigmask=())`, records the returned process-group ID before observing signals, and terminates/escalates/reaps only those registered groups. The supervisor exports neither app secret; only the API branch receives the token secret and only the BFF branch receives the demo password.

Embedded Qdrant starts no network listener. Before model construction, executable Python composition sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`, and passes FastEmbed `local_files_only=True` for the dense, sparse, and reranker models. Missing cache entries fail startup without a network attempt. `scripts/provision_models.py` is a separate, explicit acquisition boundary that requires `--allow-network`; it rejects a symlink cache root before acquisition or verification, pins the three model identifiers, and records FastEmbed/source/model-file/license expectations plus every acquired file's size and SHA-256 before offline verification. Internal links remain valid only when their regular-file targets stay inside the accepted non-symlink root. Model files remain excluded from the archive, so a fresh machine requires an authorized provisioning step.
