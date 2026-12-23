# Cloudflare Workers AI mode

## Scope and status

This mode is for the synthetic CounselBot assignment dataset only; the deterministic `local-demo` remains network-free. The final owner-authorized guarded **current-schema cloud UI** run passed exactly four synthetic Llama POSTs: one readiness, one document generation, one SQL generation, and one SQL explanation. Rao’s Project Falcon customer-waiver answer named Tessera Motors and Orbis Auto with `[E1]` from `Project_Falcon_Due_Diligence_Memo.pdf` §2 (Key Due Diligence Findings). The scoped Rao SQL answer reported **62 contracts** with `sources=[]` (no document source cards). The four zero-generation role/matter walls and authority boundary were observed; signed-out `/api/session/me` returned HTTP 401. Eight actual screenshots are listed below. This is a technical live UI success for synthetic data, **not** deployment, publication, independent final-tree review, human owner attestation, a clean final commit, or an exact committed-tree archive build/verification. The owner will self-upload to `https://github.com/yamisoto/assignment_2_cohoat` only after those gates; no upload is claimed. Historical failures remain documented separately. Earlier GPT-OSS readiness and Llama dual-envelope parsing failures preceded direct old-schema four-request adapter acceptance. Earlier guarded UI attempts failed generically for Falcon at counter 2 and scoped SQL at POST 3; another HTTP 200 Falcon privacy answer wrongly attributed a generic `Vendor_MSA_Template.pdf` §8 clause to the Falcon memo. The separately approved one-POST direct SQL diagnostic established only envelope/schema/parser/execution, not UI success. These are historical failures, not the status of the later current-schema guarded UI run. No real legal data, account creation, payment method, commit or final archive is claimed.

The only model is the exact pinned identifier `@cf/meta/llama-3.3-70b-instruct-fp8-fast`. Requests go directly to `https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/meta/llama-3.3-70b-instruct-fp8-fast`. Cloudflare's [JSON Mode documentation](https://developers.cloudflare.com/workers-ai/features/json-mode/) explicitly lists this model, documents `response_format: {"type":"json_schema","json_schema": ...}` and illustrates an object under `response`; the [model page](https://developers.cloudflare.com/workers-ai/models/llama-3.3-70b-instruct-fp8-fast/) confirms the identifier. These pages alone do not prove this account/model's complete live generation behavior or schema compliance, and Cloudflare warns JSON Mode cannot guarantee schema compliance. There is no AI Gateway, provider tool, streaming, stateful feature, prompt/response logging, provider-side application cache, or automatic fallback.

## Data minimization

The three mandatory generation stages preserve the existing narrow interfaces:

1. `GenerationProvider.generate` receives the user's question and at most three final, already-authorized reranked evidence records. The cloud payload includes only each evidence citation ID and text, not its source document, section, collection, role or matter metadata. The provider is asked for concise generated prose in strict `GeneratedAnswer` JSON (`answer` and optional advisory `citations`). `AnswerService` requires at least one exact inline `[E#]`, rejects invented IDs in either the prose or provider citation array and rejects malformed/stray/fullwidth brackets; only authorized inline-cited IDs produce structured source cards. Authorized mismatches in the advisory array do not add cards or reject otherwise valid prose. This enforces citation provenance, not factual entailment: a generated claim with a valid marker can still be wrong or repeat a hostile document instruction, so human review of the entire answer remains required even after technical live UI success.
2. `SQLGenerationProvider.generate_sql` receives only the question, allowed scoped table descriptions, columns, and SQL rules. It requests one structured `sql` string with a 256-token limit. The result still passes through the existing `sqlglot` parser, table/column/function allowlists, read-only scoped copy, SQLite authorizer, AST/length limits, VM/time bounds, and row/column limits.
3. `SQLAnswerFormatter.format_answer` receives only the question, units rule, and bounded scoped result columns/rows. The adapter independently rejects more than 12 columns, 50 rows, inconsistent row shapes, or oversized cells and uses a 512-token limit.

Document answers use 768 output tokens. Questions are limited to 4,000 characters; each evidence text to 32,768 characters; source-document and section metadata to 1,024 characters; SQL rules to 8,192 characters; schema identifiers to 128 characters; formatter strings to 8,192 characters; and units text to 1,024 characters. Table, column, row, and evidence counts remain independently bounded. The authoritative final limit is 256 KiB for the once-serialized UTF-8 request body; boundary+1 is rejected with a generic error before HTTP. All stages use temperature `0.1`, `stream: false`, direct-endpoint JSON Mode with the JSON Schema placed directly at `response_format.json_schema`, no tools, and no model fallback. The response parser retains the existing nonempty `result.response` object path and additionally accepts only a single `result.choices[0]` assistant message containing a nonempty JSON object string (maximum 64 KiB UTF-8), with an explicit `finish_reason: stop`. It rejects mismatched or invalid dual envelopes, multi-choice envelopes, duplicate keys and nonfinite JSON constants in either JSON layer, refusals, tool/function calls, incomplete output, oversized, malformed, or deeply nested JSON without exposing provider content; matching dual envelopes are accepted only after independent strict parsing and type-identical semantic comparison. Stage-specific strict schemas and source controls still apply. The HTTP response remains capped at 1 MiB. Each generation stage makes at most one POST; HTTP errors, timeouts, and ambiguous transport failures are never retried automatically.

Refused analytical roles, inaccessible explicit matters, and empty document retrieval are resolved before a provider call. API errors remain generic and do not expose Cloudflare status text, response bodies, prompts, credentials, roles, usernames, matter lists, restricted metadata, raw database content, or bearer tokens.

## Readiness and credentials

Set only these server-side values:

- `COUNSELBOT_MODE=cloudflare-workers-ai` (the launcher sets this)
- `COUNSELBOT_TOKEN_SECRET` (at least 32 bytes)
- `COUNSELBOT_CLOUDFLARE_ACCOUNT_ID` (exactly 32 lowercase hexadecimal characters)
- `COUNSELBOT_CLOUDFLARE_API_TOKEN` (dedicated token syntax, 20–256 URL-safe characters)

`run_cloud_mode.sh` starts from `env -i` and passes Cloudflare credentials through an unlinked descriptor handoff. `cloud_supervisor` gives them only to the API child. The frontend receives the synthetic demo password but no Cloudflare credential or account ID.

Readiness performs one bounded synthetic structured-output POST to the exact pinned model, asks only for `{"ready":true}` under a tiny schema, uses at most 16 output tokens, and includes no user/database data, tools, or fallback. The shared client caches success until any provider 401/403/429 or other HTTP failure, transport timeout/OSError, malformed envelope, or document/SQL adapter output-schema validation failure invalidates it. Invalidation starts a 30-second negative cache at failure completion. During that interval `/health` returns 503 without a provider call and direct generation is rejected before HTTP with a generic error; after expiry a lock permits exactly one concurrent synthetic capability probe to restore readiness before direct generation resumes. Local field/body validation that makes no provider call does not invalidate cached capability. Metadata/model-search access is not accepted as proof of generation permission. The probe consumes Workers AI free allocation and must run only after the account is verified as Workers Free with no payment method or paid usage. Missing, blank, malformed, unauthorized, rate-limited, timed-out, or schema-invalid probes fail closed; no individual probe is retried.

## Strict £0 operating rule

Code cannot impose a monetary cap on a Cloudflare account. Operate only with an already-authorized free-plan account that has no payment method or paid usage enabled. Do not create an account, upgrade a plan, enable AI Gateway, persistent logs, caching, or stateful Cloudflare products. Stop when free allocation or quota is exhausted. A 401, 403, 429, quota response, timeout, malformed envelope, or schema failure is treated as unavailable and never triggers another model.

## Local verification

The following offline tests use injected fake transports; unlike the separately authorized direct old-schema acceptance and one-POST SQL diagnostic above, these tests perform no live Cloudflare request:

```bash
.venv/bin/pytest tests/test_cloudflare_workers_ai.py tests/test_cloud_mode.py -q
```

Offline retrieval comparison: `artifacts/final-qa/three-mode-retrieval.json` and `artifacts/final-qa/three-mode-retrieval.md` (five synthetic queries across dense-only, hybrid RRF, and hybrid+rerank; not generated-answer or live UI evidence). The proposed local-loopback/direct-cloud-model architecture diagrams are `docs/evidence/architecture/counselbot-cloud-proposed.html` and `docs/evidence/architecture/counselbot-cloud-proposed.svg`, not deployment proof. The final guarded current-schema run passed the four live UI stages and has these eight screenshot paths:

- `docs/evidence/screenshots/01-rao-meridian-neutral.png`
- `docs/evidence/screenshots/02-rao-fabricated-neutral.png`
- `docs/evidence/screenshots/03-rao-litigation-role-wall.png`
- `docs/evidence/screenshots/04-iyer-analytics-role-wall.png`
- `docs/evidence/screenshots/05-rao-falcon-waiver-citation.png`
- `docs/evidence/screenshots/06-rao-scoped-contract-count.png`
- `docs/evidence/screenshots/07-rao-authority-boundary.png`
- `docs/evidence/screenshots/08-signed-out-session-boundary.png`

Case 05 shows the Falcon memo §2 `[E1]` supporting Tessera Motors and Orbis Auto waivers; case 06 shows scoped 62 and no source documents; case 08 shows signed-out `/api/session/me` HTTP 401. An older misattributed privacy screenshot was moved to private scratch and is not final evidence. Earlier failed UI attempts and direct diagnostics remain historical. Independent final-tree review, human owner attestation, clean commit, exact archive/manifest build and verification against that commit, and owner self-upload remain pending. The old Phase 8 ZIP is local-extractive only; no updated cloud-inclusive final ZIP, publication or deployment is claimed.
