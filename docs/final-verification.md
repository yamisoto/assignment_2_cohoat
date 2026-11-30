# Final verification record

Verification scope: Phase 8 candidate based on accepted Phase 7 commit `bfee2821`, using only local synthetic data and cached local models. This record reports executed gates; it is not independent acceptance.

## Source-tree gates

| Gate | Result |
|---|---|
| Backend full suite | `255 passed` |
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

Combined automated behavior count is 279 tests (255 backend + 24 frontend). Parametrized cases exercise more attack inputs than the test-function count.

## Live loopback demo

The source-tree production API and frontend were started and observed as listeners only at IPv4 `0100007F` (`127.0.0.1`) on ports 8000 and 3000; no IPv6/public listener existed.

Executed browser flow at 1440×900:

1. Loaded the eight profile cards with no console errors.
2. Logged in as `adv.rao`; `/me` rendered Corporate Counsel, collections `contracts/general/ip`, matter `MTR-017`.
3. Keyboard Tab focused the visible skip link.
4. Asked the Falcon privacy document question; received a `Local extractive demo:` excerpt, exact `[E1]`, and the structured `Project_Falcon_Due_Diligence_Memo.pdf` source.
5. Asked `How many contracts are there?`; received structured analysis `Count: 62.` with zero document-source cards.
6. Resized to 390×844; document width equaled viewport width (390), with no horizontal overflow.
7. Logged out to the profile screen. Console/unhandled-error capture remained empty.

Direct API probes also verified ready health, role restriction for corporate-counsel litigation analytics, and the neutral response for fabricated `MTR-999`. A live `/proc/<pid>/environ` names-only probe inspected the actual API listener and Next server descendant: the API had `COUNSELBOT_TOKEN_SECRET` but no `COUNSELBOT_DEMO_PASSWORD`; Next had the password but no token secret; neither inherited provider/session secrets. `/proc/<pid>/cmdline` and logs contained neither secret. Both process groups were terminated, reaped, and `/proc/net/tcp*` showed no listeners on ports 3000/8000 afterward.

## Deterministic package and clean extraction

The builder was run twice over the same committed tree and produced byte-identical archives. The final archive contains 110 payload files; the static verifier validated every size/SHA256 plus the SQLite database hash and extracted privately under `/opt/data/cache/scratch`.

From that clean extraction, without copying `.venv` or `node_modules` into the ZIP:

- Backend: `PYTHONPATH=<extracted>/src` with the existing isolated interpreter, `255 passed`; compileall passed.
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
