# Phase 7 verification

Verified from `/opt/data/projects/counselbot` on 2026-11-28 through 23:14:59 UTC.

## Delivered boundary

- `frontend/` is a Next.js 16.4.6 App Router application with eight one-click seeded identities, authenticated chat, suggested questions, `/me`-derived role/collection/matter context, retrieval and access badges, source document/section cards, and loading/error/empty/logout/access-neutral states.
- The browser login payload is exactly `{username}`. It has no role, matter, collection, password, token, local-storage, or session-storage authority path.
- The BFF requires explicit local demo mode, maps only the eight exact usernames, inserts the demo password server-side, and permits only `POST /login`, `GET /me`, and `POST /chat` at an exact `http://127.0.0.1[:port]` upstream origin.
- Requests reject cross-site mutation metadata, non-JSON bodies, bodies above 8 KiB, extra fields, unsupported methods/paths/options/headers, redirects, responses above 1 MiB, and requests exceeding five seconds.
- Backend tokens are accepted only in bounded upstream responses and stored in `counselbot_session` with HttpOnly, SameSite=Strict, path `/`, a maximum 900-second lifetime, and `Secure` in production. Upstream 401 responses clear the cookie.
- Next emits CSP, no-referrer, nosniff, frame denial, permissions, opener, and no-store headers; all assets are local. Next telemetry is disabled in dev/build/start scripts.

## Automated verification

From `frontend/`:

```text
npm test
  Test Files  4 passed (4)
  Tests       23 passed (23)

npm run lint
  exit 0, no warnings

npm run build
  compiled successfully; TypeScript passed; 7 static pages generated
  dynamic routes: /api/chat, /api/session/login, /api/session/logout, /api/session/me

npm audit --omit=dev
  found 0 vulnerabilities
npm audit
  found 0 vulnerabilities
```

The test suite exercises rendered production components and imported production handlers/helpers. It covers all eight cards, username-only login, exact chat payloads, `/me` authority display without selectors, loading/error/empty states, inert XSS text, retrieval/access/source rendering, automatic accessibility checks, cookie flags, logout and 401 clearing, generic errors, CSRF checks, strict schemas/body limits, exact proxy paths/methods/headers, loopback-origin validation, redirect refusal, timeout normalization, and declared/streamed response bounds.

Repository regression verification:

```text
.venv/bin/pytest tests -q
  225 passed in 306.28s

.venv/bin/python -m pip check
  No broken requirements found.

.venv/bin/python -m compileall -q src tests
  exit 0

git diff --check
  exit 0

sha256sum data/veridian_legal_dataset/veridian_legal.db
  9c320e65cbbaa7f1b48911c8479d4f9cb9788fd3a94798a83f7093779f3a1593
```

`frontend/node_modules/`, `frontend/.next/`, coverage output, and TypeScript build info are ignored. `frontend/package-lock.json` is tracked.

## Real production smoke

Built Next output was started with:

```text
PORT=13000 \
COUNSELBOT_LOCAL_DEMO=true \
COUNSELBOT_DEMO_PASSWORD=fixture-password \
COUNSELBOT_API_ORIGIN=http://127.0.0.1:18080 \
npm start
```

`frontend/test/fixture-api.mjs` supplied deterministic loopback `/login`, `/me`, and `/chat` responses. `/proc/net/tcp` showed only `0100007F` (`127.0.0.1`) listeners on ports 13000 and 18080.

The HTTP smoke completed:

1. `GET /` returned 200 and the configured security headers.
2. `POST /api/session/login` with only `{"username":"adv.rao"}` returned `{"ok":true}` and a redacted HttpOnly/Strict/Secure bounded cookie.
3. `GET /api/session/me` returned Corporate Counsel, `contracts`/`general`, and `MTR-017`.
4. `POST /api/chat` with exactly `{"question":"What is the retention period?"}` returned document retrieval, access `ok`, the deterministic answer, and its source document/section.
5. `POST /api/session/logout` returned `{"ok":true}` and expired the cookie.

A real browser repeated login → `/me` workbench → exact-question chat → logout. It rendered eight cards, the API-derived authority badges, answer, retrieval/access badges, and `Records Retention Policy.pdf` / `Contract records` source card. `document.cookie` remained empty, confirming the session cookie was not script-readable. Logout returned to eight login cards with no workbench. Both processes were stopped; `/proc/net/tcp` then reported no listeners on either port.

## TDD and limitations

- The interrupted agent wrote the initial tests before production files but ran the first recorded RED only after implementing the initial horizontal slice. That inherited evidence is weaker than a focused observed RED for every initial behavior. Subsequent timeout, proxy-surface, and media-type defects were each reproduced RED before their narrow fixes; exact evidence is in `docs/tdd-evidence.md`.
- The live smoke used a deterministic loopback API fixture because the accepted default FastAPI launcher intentionally has no answer providers configured. Backend compatibility is additionally protected by all 225 accepted backend tests; this is not a claim of independently accepted end-to-end answer quality.
- Axe checks run in jsdom with color-contrast disabled because jsdom has no canvas renderer. Semantic/accessibility rules passed, and the responsive UI was exercised in a real browser, but color contrast was not independently instrumented.
- The CSP blocks external origins but retains `'unsafe-inline'` for Next framework bootstrap/style compatibility. No external assets, user HTML injection, or `dangerouslySetInnerHTML` are used.
- No deployment, public bind, cloud/paid provider, or push was performed. This verification is implementation evidence, not independent acceptance.
