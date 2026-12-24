# Final verification record

## Cloud checkpoint (separate from historical Phase 8 gates)

The earlier direct four-request Llama adapter acceptance passed under the **old document-output schema**; it is not the current-schema UI proof. Historical guarded attempts included a generic Falcon document failure at counter 2, a rejected HTTP 200 Falcon privacy answer wrongly attributed to `Project_Falcon_Due_Diligence_Memo.pdf` although its `[E3]` cited generic `Vendor_MSA_Template.pdf` §8, and a generic scoped SQL UI failure at POST 3. The separately approved one-POST direct SQL generation diagnostic checked HTTP envelope/schema/parser/execution only. These failures and diagnostic were not erased by the later run.

The final owner-authorized guarded **current-schema cloud UI** run passed exactly four synthetic Llama POSTs: one readiness, one document generation, one SQL generation, and one SQL explanation. Rao’s Project Falcon customer-waiver answer named Tessera Motors and Orbis Auto with `[E1]` from `Project_Falcon_Due_Diligence_Memo.pdf` §2 (Key Due Diligence Findings). The scoped Rao SQL answer reported **62 contracts** with `sources=[]` (no document source cards). The four zero-generation role/matter walls and authority boundary were observed; signed-out `/api/session/me` returned HTTP 401. Eight actual screenshots are listed below. This is a technical live UI success for synthetic data, **not** deployment, publication, independent final-tree review, human owner attestation, a clean final commit, or an exact committed-tree archive build/verification. The owner will self-upload to `https://github.com/yamisoto/assignment_2_cohoat` only after those gates; no upload is claimed. Historical failures remain documented separately. Strict £0/free-plan/no-payment-method and synthetic-only restrictions in `docs/cloudflare-workers-ai.md` remain applicable.

Offline retrieval measurement for ten synthetic queries and three modes (30 results) is recorded in `artifacts/final-qa/three-mode-retrieval.json` and `artifacts/final-qa/three-mode-retrieval.md`: expected document+section was ranked first dense-only 3/10, hybrid RRF 5/10, hybrid+rerank 7/10, and was in the top three 9/10, 10/10, 10/10. An earlier five-query version of this report was wrong: its hybrid RRF rows had also been reranked. That was corrected on 2026-12-24. This measures retrieval only. Proposed `docs/evidence/architecture/counselbot-cloud-proposed.html` and `.svg` depict the local-loopback/direct-cloud-model composition, not deployment. Final screenshots:

- `docs/evidence/screenshots/01-rao-meridian-neutral.png`
- `docs/evidence/screenshots/02-rao-fabricated-neutral.png`
- `docs/evidence/screenshots/03-rao-litigation-role-wall.png`
- `docs/evidence/screenshots/04-iyer-analytics-role-wall.png`
- `docs/evidence/screenshots/05-rao-falcon-waiver-citation.png`
- `docs/evidence/screenshots/06-rao-scoped-contract-count.png`
- `docs/evidence/screenshots/07-rao-authority-boundary.png`
- `docs/evidence/screenshots/08-signed-out-session-boundary.png`

The earlier misattributed privacy screenshot and generic-failure capture were moved/kept in private scratch; they are not final success evidence and must not be packaged. Case 05 now cites the Falcon memo §2, not the generic vendor MSA. Case 06 contains scoped 62 with no document source cards; case 08 captures signed-out HTTP 401.

The previously accepted `dist/CounselBot-Phase8-Submission.zip` and sidecar contain the **local-extractive Phase 8 build only**. Historical local tests, clean extraction, and clean-tree statements below refer to that earlier checkpoint, not this cloud-inclusive source tree. Technical guarded UI acceptance passed, while independent final-tree review, human owner attestation, clean commit, exact new archive build/manifest verification against that commit, and owner self-upload remain open. No deployment, publication or final archive is claimed.

## Current checkpoint correction (2026-12-04)

This correction closes the final POSIX lost-signal boundary by refusing startup when the first shell inherited SIGINT or SIGTERM as ignored; it does not claim to catch a signal already discarded under `SIG_IGN`. The check runs with shell builtins before root resolution, secret handling, or any child/exec transition. Safe default-disposition startup still blocks both signals before Python initialization and uses the signal-safe `posix_spawnp` supervisor. Model-cache verification and provisioning now reject a symlink root before trust, acquisition, or cache-content creation while preserving contained cache-internal links. Separate deterministic inherited-ignored SIGINT/SIGTERM regressions pass, and three consecutive 50-attempt startup stress runs passed after the correction.

The authorized non-symlink `.model-cache` verified offline and enabled every real-model/live-launcher case. The complete backend passed `275`; frontend passed `24`, lint, production build, and both offline audits with zero vulnerabilities. Compileall, pip check, shell syntax, model-cache verification, `git diff --check`, and the added-line security scan passed. No network acquisition/download, paid API, cloud LLM, publish, or push was performed. Model assets remain excluded from Git and the submission archive.

Verification scope: final Phase 8 runtime-blocker correction based on rejected checkpoint `e1d8c97`, using only local synthetic data and cached local models. This record reports executed gates; it is not independent acceptance.

## Source-tree gates

| Gate | Result |
|---|---|
| Backend full suite | `275 passed` |
| Python dependency consistency | `pip check`: `No broken requirements found.` |
| Python byte compilation | `python -m compileall -q src tests scripts`: pass |
| Frontend suite | 4 files, `24 passed` |
| Frontend lint | ESLint, zero warnings/errors |
| Frontend production build | Next.js build pass; `/`, four BFF routes, and not-found route emitted |
| Frontend dependency audit | `npm audit --audit-level=high`: 0 vulnerabilities |
| Phase 4 fixed evaluation | 141 index points; 5 queries; expected source in reranked top 3 for 5/5; reranker changed order for 3/5 |
| SQLite integrity | `ok`; 65 contract rows; 47 litigation rows |
| SQLite SHA256 | `9c320e65cbbaa7f1b48911c8479d4f9cb9788fd3a94798a83f7093779f3a1593` |
| Whitespace/diff gate | `git diff --check`: pass |

Combined automated behavior count is 299 tests (275 backend + 24 frontend). Parametrized cases exercise more attack inputs than the test-function count.

## Live loopback demo

The source-tree production API and frontend were started and observed as listeners only at IPv4 `0100007F` (`127.0.0.1`) on ports 8000 and 3000; no IPv6/public listener existed.

Executed browser flow at 1440×900 and 390×844:

1. Loaded the eight profile cards.
2. Logged in as `adv.rao`; `/me` rendered Corporate Counsel, collections `contracts/general/ip`, matter `MTR-017`.
3. Asked the Falcon privacy document question; received a `Local extractive demo:` excerpt, exact `[E1]`, and the structured `Project_Falcon_Due_Diligence_Memo.pdf` source.
4. Asked `How many contracts are there?`; received structured analysis `Count: 62.` with zero document-source cards.
5. Resized to 390×844; document and client widths were exactly 390, with no horizontal overflow and 1948 pixels of vertically reachable content.
6. Logged out to the eight-card profile screen.

Direct API probes also verified ready health, role restriction for corporate-counsel litigation analytics, and the neutral response for fabricated `MTR-999`. The real launcher-tree probe supplied ambient `OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY`, `SESSION_SECRET`, and `DATABASE_URL` sentinels, then sampled every recursive descendant after authenticated readiness. Five launcher/API/npm/Next processes were observed: no process retained an ambient sentinel or both app secrets; the launcher exported neither app secret; API-branch processes had only `COUNSELBOT_TOKEN_SECRET`; BFF-branch processes had only `COUNSELBOT_DEMO_PASSWORD`; secret values appeared in neither argv nor logs. The private handoff was absent before readiness. Both process groups were terminated/reaped and ports 3000/8000 were empty before and after. A separate desktop/mobile browser flow completed document and SQL chats plus logout, and final listener inspection returned `{3000: [], 8000: []}`.

## Deterministic package and clean extraction

The builder was run twice over the same committed tree and produced byte-identical archives. The final archive contains 115 payload files; the static verifier validated every size/SHA256 plus the SQLite database hash and extracted privately under `/opt/data/cache/scratch`.

From that clean extraction, without copying `.venv` or `node_modules` into the ZIP:

- Backend: `PYTHONPATH=<extracted>/src` with the existing isolated interpreter, `260 passed`; compileall passed.
- Frontend: fresh `npm ci` installed 438 packages; `24 passed`; lint passed; production build passed; audit found 0 vulnerabilities.
- Extracted production BFF/API: login → `/me` → document chat with `[E1]` and source → SQL chat `Count: 62.` → logout all returned HTTP 200.
- Session cookie attributes observed: `Path=/`, `Max-Age=300`, `Secure`, `HttpOnly`, `SameSite=strict`.
- Extracted listeners were exact `127.0.0.1:3000` and `127.0.0.1:8000`, then both were stopped and port release verified.

The first clean-package attempt exposed two release defects: the explicit allowlist omitted `frontend/app/globals.css`, and one accepted CLI test assumed a repository-local `.venv`. The CSS build failed and the backend suite failed exactly at that portability assumption. Regression coverage was added, CSS was allowlisted, the CLI test now uses its active isolated interpreter, and all clean-extraction gates passed on the rebuilt candidate.

## Release audit boundaries

The archive verifier statically rejects absolute paths, drive paths, `..`, backslashes, duplicate names, case collisions, symlinks, special files, oversized entries/totals, suspicious compression ratios, missing/malformed manifests, hash changes, database-hash changes, and excluded paths before or during private extraction. The builder rejects symlinks/special inputs and secret-looking unexpected files, uses sorted names plus fixed timestamps/modes, and excludes `.git`, `.venv`, `node_modules`, `.next`, caches, coverage, runtime state, and `dist`.

## Residual limitations

- Synthetic dataset and seeded plaintext demo credentials only; not production authentication or legal advice.
- The local extractive provider quotes one highest-ranked permitted passage and does not perform multi-document legal reasoning.
- The local SQL grammar supports narrow allowlisted counts and safe aggregates only; unsupported questions fail generically.
- The included index plus required cached dense/sparse/reranker inference models makes runtime requests network-free. Model caches are intentionally excluded; direct Python composition fails before any network attempt when cache entries are missing. Fresh ingestion/indexing and deliberate model acquisition are separate setup operations.
- Loopback does not isolate the app from other processes running under the same local OS account.
