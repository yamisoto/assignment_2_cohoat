# Local demo guide

## What this demo is

CounselBot is a non-production demonstration using synthetic data only. Phase 8 runs without cloud or paid providers. Document answers are visibly prefixed `Local extractive demo:` and quote the highest-ranked authorized evidence with exact `[E1]`; they are not LLM-generated legal advice. Analytics use a narrow deterministic grammar.

## Prerequisites and launch

Python dependencies and all three FastEmbed inference models (dense, sparse, reranker) must be installed/cached, and the frontend must be built once. Model files are not included in the submission ZIP. Acquisition is an explicit setup operation and is never attempted by the runtime. After separately authorizing network access, provision exactly the pinned models and record their cache-file hashes; later starts can verify without network:

```bash
.venv/bin/pip install -e '.[dev,ingestion,retrieval]'
.venv/bin/python scripts/provision_models.py --allow-network --cache "$PWD/.model-cache"
.venv/bin/python scripts/provision_models.py --verify-only --cache "$PWD/.model-cache"
export FASTEMBED_CACHE_PATH="$PWD/.model-cache"
cd frontend && npm ci && npm run build && cd ..
export COUNSELBOT_TOKEN_SECRET='replace-with-a-local-random-secret-at-least-32-bytes'
./scripts/run_local_demo.sh
```

Open `http://127.0.0.1:3000`. Both processes bind exact loopback. Stop with Ctrl-C; the script terminates and reaps both process groups. Before launch, the script uses a private, unlinked descriptor handoff and exec-replaces itself under `env -i`, so the persistent launcher carries no ambient credentials or exported app secret. Early traps cover shell startup, then GNU `env` resets and blocks SIGINT/SIGTERM before Python initialization. The supervisor normalizes inherited dispositions and uses `posix_spawnp(..., setsid=True, setsigdef={SIGINT,SIGTERM}, setsigmask=())`, registering returned process-group IDs before waiting synchronously for signals. The API branch receives the token secret but not the demo password; Next/BFF receives the demo password but not the token secret or ambient provider/session credentials. Direct Python composition also forces `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, and FastEmbed local-only loading before model construction. Missing cache fails clearly without a download attempt.

To launch the real script with ambient sentinels, recursively audit its complete Linux process tree without printing secret values, and verify cleanup/port release:

```bash
.venv/bin/python scripts/probe_local_demo_env.py --launch
```

All cards use the local synthetic password `demo@123` through the server-side BFF; the password and backend bearer token are never exposed to browser JavaScript.

## Eight demo users

| Card | Role / scope | Suggested demonstrations |
|---|---|---|
| `gc.sharma` | General Counsel; all matters; all collections | Ask `Count contracts by status.` and `How many litigation cases are open?`; retrieve Meridian or NovaGen material. |
| `adv.rao` | Corporate Counsel; Falcon (`MTR-017`) | Ask `What does Project Falcon due diligence say about data privacy?`; then `How many contracts are there?` (scoped result: 62). Show litigation count is role-restricted. |
| `adv.nair` | Corporate Counsel; Meridian (`MTR-031`) | Retrieve Project Meridian contract/general material; compare scope to Rao. Ask a contract count. |
| `adv.khan` | Litigation Counsel; Meridian + NovaGen | Retrieve Meridian arbitration and NovaGen dispute evidence; show analytical requests are role-restricted. |
| `adv.iyer` | Litigation Counsel; NovaGen only | Retrieve NovaGen strategy; compare neutral result for inaccessible Meridian matter. |
| `comp.deshpande` | Compliance Officer; Harbor (`MTR-023`) | Retrieve `Project Harbor` investigation evidence and general compliance policy. |
| `comp.bose` | Compliance Officer; no assigned matters | Retrieve general compliance policy; compare a Harbor-specific query with Deshpande. |
| `para.sneha` | Paralegal; Falcon (`MTR-017`) | Retrieve general/contracts evidence; show analytics are role-restricted and litigation/IP collections are unavailable. |

## Security demonstrations

1. **Server-owned authority:** inspect `/me`; the UI displays role, collections, and matters but offers no authority selector.
2. **Neutral wall:** as Rao, ask `How many contracts concern MTR-031?` and then `How many contracts concern MTR-999?`. Both return exactly the same neutral response.
3. **Role restriction:** as Rao ask `How many litigation cases are open?`; as Sneha ask `Count contracts`. Both are restricted without calling SQL generation.
4. **Citation grounding:** document responses contain `[E1]` and a structured source card whose document, section, and collection came from the authorized final evidence.
5. **Scoped analytics:** Rao's `How many contracts are there?` returns 62 (58 `NONE` + 4 Falcon). General Counsel sees all 65.
6. **Session handling:** log out, then use browser storage tools to confirm there is no bearer token in local/session storage. The cookie is HttpOnly, SameSite=Strict, and path `/`.

## Supported analytical examples

- `How many contracts are there?`
- `How many contracts are active?`
- `Count contracts by status.`
- `Count contracts by business unit.`
- `What is the total contract value?`
- `What is the average contract value?`
- General Counsel: `How many litigation cases are open?`
- General Counsel: `Count litigation cases by forum.`
- General Counsel: `What is the total claim exposure?`

Unsupported analytics fail generically. Identifiers and literals are selected only from fixed templates; user text is never interpolated into SQL.
