# Phase 8, checkpoint C2: frontend foundation

Date: 2026-11-27. Branch `phase-8-frontend` (from `phase-7-api`, which is not yet merged).
Visual reference: the approved C1 prototype (`design/c1-prototype/`, not committed). Product
name in the interface: **NOVARA**. Technical identifiers are unchanged.

## What C2 is

C2 is the first repository change of Phase 8. It sets up the scaffold every later checkpoint
builds on. It ships no product screens: the start page is a temporary foundation page that
proves the client against the real API, and the Atlas replaces it in C4.

| Area | What exists |
|---|---|
| Toolchain | `frontend/` on Node 24.22.3 (`.nvmrc`) and npm 11. `.npmrc` sets `save-exact`, `engine-strict` and `ignore-scripts`. `package-lock.json` (lockfileVersion 3) is committed and installed with `npm ci` |
| API types | `src/api/schema.gen.ts`, generated from `docs/api/openapi.json` by `npm run gen:api`. `npm run check:api` fails when the two disagree. `src/api/types.ts` holds aliases only |
| Client | `openapi-fetch` (`src/api/client.ts`): sends no credentials, resolves `fetch` per call, and `unwrap()` turns every failure into one `ApiError` |
| Errors | `src/api/errors.ts` sorts failures into four kinds (`problem` / `http` / `network` / `malformed`). Only a problem's own `detail` is shown to a person: a fixed sentence, or for `INVALID_REQUEST` field locations plus pydantic's message templates (built by the API, never the rejected input). The runtime problem check is typed against the generated `ProblemDetail`, so a contract change to its required fields breaks the build. The retry rule retries transient failures and never retries refusals. The code lists are pinned to `ApiErrorCode` and `PipelineErrorCode` by a test that reads the backend source |
| Data | TanStack Query 5 (`src/app/queryClient.ts`, `src/api/queries.ts`). Devtools are loaded in development only and are absent from the build |
| Routing | React Router 8 (`src/app/routes.tsx`). One route table serves the browser and the tests. A route error boundary shows fixed sentences only |
| Design | `src/styles/tokens.css` holds the C1 tokens, light and dark (OS-driven, or forced by `data-theme`). Tailwind 4 `@theme` maps them to utilities and switches the default palette and fonts off. IBM Plex Sans, IBM Plex Mono and Space Grotesk are self-hosted through Fontsource |
| Security | One build-time variable, `VITE_API_BASE_URL`: an origin only, https except on loopback, read only in `src/lib/env.ts`. The production CSP is injected as a meta tag (`scripts/csp.ts`). ESLint bans `dangerouslySetInnerHTML`, `innerHTML`, `outerHTML`, `srcdoc` (property and JSX), `insertAdjacentHTML`, `document.write`, `eval`, `new Function`, the URL sinks listed below, and reading `VITE_*` outside `env.ts` (direct, computed, destructured, aliased or passed on) |
| Dev server | `npm run dev` on port 5173 proxies `/api` to `http://127.0.0.1:8000` (`make run`). It needs no CORS and spends nothing |
| Tests | Vitest + RTL + MSW 3, replaying responses recorded from the local API (`fixtures/api/`). An unhandled request is rejected, never sent, and fails the test in `afterEach`. Every recording is validated against `docs/api/openapi.json` (`src/test/contract.ts`), so a recording that no longer matches the contract fails the tests. Hand-built bodies appear only for failure modes the local API cannot produce (5xx, 429, a proxy's HTML page, an unreadable body). Playwright runs against the production build with the same recordings; any request leaving the preview origin is aborted. axe checks WCAG 2.1 A/AA in light and dark, on desktop and phone |
| CI | `.github/workflows/ci.yml` gains a `frontend` job: `npm ci`, `npm run check`, Playwright Chromium, browser tests, and the report as an artifact on failure |
| Make | `frontend-setup`, `frontend-types`, `frontend-dev`, `frontend-check`, `frontend-e2e`, `check-all` |

### The CSP of the build

```
default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self';
connect-src 'self' [API origin]; manifest-src 'self'; base-uri 'none'; form-action 'none';
object-src 'none'
```

The dev server serves no CSP, because hot reload needs inline scripts. `frame-ancestors` and the
other header-only protections belong to the host (Phase 10); `vite preview` sends
`X-Frame-Options`, `nosniff` and `Referrer-Policy` so the browser tests run under them.

## Verification (2026-11-27, local)

- The CSP is pinned exactly: a unit test compares `buildCsp` to the string above, and the bundle check requires the built page's policy to equal `buildCsp()` for the configured API origin.
- `npm run check` passes: API types match the contract; `tsc` passes on three configs (app, tests, tooling); ESLint with 0 warnings; Prettier; **70 Vitest tests**; the bundle check.
- The bundle check builds `dist/` with three planted canaries: a fake provider key, a non-VITE secret and an unused `VITE_` variable. It scans the 78 output files for those canaries, for known key formats, for backend setting names, and for the values of secret-looking variables in the shell, `.env` and `backend/.env`. Only names are printed. No canary or secret appears. `index.html` carries the strict CSP and no inline script; no source map or mock worker ships.
- The staleness check fails on purpose when the contract changes, when the generated file is edited by hand, and when the generated file is missing (`scripts/gen-api-types.test.ts`).
- The ESLint rules are proven active by linting known-bad snippets (`scripts/eslint-rules.test.ts`).
- **Playwright: 10 tests passing** (5 desktop, 5 phone).
  - Recorded Development Mode health and the stored landscapes render.
  - axe reports no violations, light and dark.
  - An unreachable API shows a fixed message, then recovers on retry.
  - The not-found page renders.
  - An injected inline script is blocked by the CSP.
  - Fonts load from the app's own origin.
- `npm audit`: 0 vulnerabilities. The install ran no scripts.
- Fixtures were recorded with GET requests from the local API in Development Mode (`API_RUN_WORKER` off, new builds refused). **No paid call, model request or build was made.**

Not verified here: the CI job itself (it runs when a pull request is opened), and the dev proxy against a live `make run` in a browser.

## Deviations from the original plan text (section 15 and the Phase 8 file list)

| Plan | C2 | Why |
|---|---|---|
| React 18 | React 19.3 | Current stable; approved 2026-11-27 |
| react-cytoscapejs, Recharts | Cytoscape wrapped directly with fcose; no chart library | Mount-once control (plan 15.3); the timeline is simple SVG |
| Overview "cited md" | Plain text with `[arXiv:ID]` markers, no Markdown renderer | The landscape contract (Phase 6) produces plain text |
| `frontend/tests/*` | Tests beside the code (`src/**/*.test.ts[x]`, `scripts/*.test.ts`), browser tests in `e2e/` | Vitest convention; keeps fixtures and code together |
| Mocked API in the smoke test | Responses recorded from the real API, replayed, and validated against the current contract | Recordings start out real, and the contract test catches them once they go stale |
| Node not stated | Node 24 LTS | Vitest 5, MSW 3, jsdom 31 and React Router 8 need it; Node 20 is end-of-life |

## Known limits and follow-ups

- **Production headers (Phase 10, must not be missed).** The meta-tag CSP cannot set `frame-ancestors` or reporting, and it does not cover anything parsed before the tag. Whatever host serves `dist/` must send a CSP header with `frame-ancestors 'none'`, plus `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. Today only `vite preview` sends these headers. Without them the app could be framed, which matters for clickjacking once build and cancel buttons exist.
- **URL sinks.** ESLint bans `window.open`, `location.assign` / `replace`, and assigning or `setAttribute`-ing `href` / `src` / `action`. JSX `href={…}` cannot be banned outright, so C5 adds a safe-link component that builds arXiv links from validated ids, plus a rule that limits `href` to it.
- **CI.** The workflow token is read-only (`permissions: contents: read`). Actions are pinned by major tag (`@v4`), like the existing backend job; pinning them by commit SHA belongs to Phase 9 or 10 CI hardening.

- **CSP and injected styles.** `style-src 'self'` forbids injected `<style>` elements. Radix's scroll lock (dialogs, from C3) injects one. C3 must either confirm it works under the policy or record a reasoned exception. The browser tests already fail on any CSP console error, so this cannot slip through unnoticed.
- **Single bundle.** About 363 KB of JS before compression, with no route splitting yet. Splitting comes with the lenses (C5 onward).
- **Theme.** The tokens follow the OS. The manual switch and a no-flash bootstrap that works under the CSP arrive with the shell (C3).
- **Job-state recordings (before C4).** The recorder is GET-only, and the Development Mode API refuses new builds, so job states (queued, running, complete, failed) cannot be recorded from it. The build flow needs a recording route that spends nothing, such as the fixture-mode scratch server of `make e2e-fixtures`, before C4.
- **Recording fixtures.** Landscape, paper and job recordings are added by the checkpoints that need them, with `npm run record:fixtures` against a local API (loopback, GET only).
