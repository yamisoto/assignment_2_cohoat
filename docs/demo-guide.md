# Local demo guide

## What this demo is

CounselBot is a non-production demonstration using synthetic data only. Phase 8 runs without cloud or paid providers. Document answers are visibly prefixed `Local extractive demo:` and quote the highest-ranked authorized evidence with exact `[E1]`; they are not LLM-generated legal advice. Analytics use a narrow deterministic grammar.

## Prerequisites and launch

Python dependencies and FastEmbed models must already be installed/cached, and the frontend must be built once:

```bash
.venv/bin/pip install -e '.[dev,ingestion,retrieval]'
cd frontend && npm ci && npm run build && cd ..
export COUNSELBOT_TOKEN_SECRET='replace-with-a-local-random-secret-at-least-32-bytes'
./scripts/run_local_demo.sh
```

Open `http://127.0.0.1:3000`. Both processes bind exact loopback. Stop with Ctrl-C; the script traps exit and stops both. For separate terminals, use the same environment and run `.venv/bin/counselbot-api`, then `cd frontend && npm start`.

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
