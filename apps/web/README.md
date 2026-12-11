# apps/web — Ledger Desk (the web app)

Vite + React 19 SPA (TypeScript strict, Tailwind v4, Zod, react-router). Talks only to the FastAPI service in `docs/CONTRACTS.md`; every payload is Zod-validated in `src/lib/schemas/` (`system.ts`, `filing.ts`, `close.ts`, re-exported by `index.ts`). No SSR, no server routes: `dist/` is static files.

## Run

```sh
cp .env.example .env
pnpm install
pnpm dev          # http://localhost:3000, API at VITE_API_URL
```

## Build

```sh
pnpm test && pnpm lint && pnpm build && pnpm preview   # test = node --test on the pure logic in src/lib (81 tests as run 2026-12-11: SSE framer, phase grouping, wording, close flow, decision rules and next-step sentence, explanation prose, schemas) then vitest + happy-dom on the component tests (14 tests in four files); build = tsc -b && vite build -> dist/
docker build -t multi-agent-finance-example-web --build-arg VITE_API_URL=http://api:8000 .   # nginx:alpine serving dist/ on :3000 with SPA fallback
```

## Deploy (S3 + CloudFront)

`VITE_*` values are inlined at build time, so build once per environment, then ship the folder:

```sh
VITE_API_URL=https://api.example.com VITE_AUTH_MODE=cognito VITE_COGNITO_DOMAIN=... VITE_COGNITO_CLIENT_ID=... pnpm build
aws s3 sync dist/ s3://<bucket>/ --delete
aws cloudfront create-invalidation --distribution-id <id> --paths "/index.html"
```

`dist/assets/*` is content-hashed and can be cached forever; only `index.html` needs invalidating. The CloudFront distribution must map 403/404 to `/index.html` (200) so client routes like `/threads/<id>` and `/auth/callback` load on a hard refresh; `nginx.conf` does the same for the container (`try_files $uri /index.html`).

## Env

| var | meaning |
|---|---|
| `VITE_API_URL` | API base, default `http://localhost:8000` |
| `VITE_AUTH_MODE` | `local` (alice/bob/carol via `POST /auth/dev-token`) or `cognito` (hosted UI, authorization code + PKCE, callback at `/auth/callback`; never the implicit flow) |
| `VITE_COGNITO_DOMAIN`, `VITE_COGNITO_CLIENT_ID`, `VITE_REDIRECT_URI` | cognito mode only; redirect URI defaults to `<origin>/auth/callback` |

Shell and pages. `src/components/AppShell.tsx` frames every page: the header (product name, navigation Home · Close · Ask ·
Documents, a one-click person switcher in local mode, an "Engineering view" switch, an account menu) and a full-width
main area; it also owns the session events (a 401 returns to sign-in with a notice). The old `Nav.tsx` is gone.

- `/` sign in (three demo people in local mode, Amazon Cognito otherwise) · `/auth/callback` PKCE code exchange
- `/home` the landing page after sign-in (`src/pages/HomePage.tsx`): one-click cards (review November's close, close the
  fiscal year, a clean month, ask about a filing, documents) and a "Who can do what" strip with the person switch
- `/chat` Ask (`src/pages/ChatPage.tsx`, `src/components/ask/`): a conversation with numbered source chips, a Sources
  panel on wide screens, one progress line while a question runs, and the human-in-the-loop (HITL) approve/deny card;
  `/chat?q=...` runs that question on arrival and then drops it from the address
- `/close` the controller's month-end approval screen: a three-pane workspace (month rail with state badges, the close
  document with approve/reject on each entry, a rail with status tiles, the next-step sentence and submit). `/close?entity=...&period=...`
  opens that month's close or starts it. Money is in integer cents (`src/lib/money.ts`), the next-step sentence is
  `src/lib/closeGate.ts`, explanations render as prose through `src/lib/closeProse.ts`, decision rules are in
  `src/lib/closeDecision.ts` and `src/lib/close.ts`, and the source panel's evidence rows are `src/lib/closeSources.ts`
- `/threads/:id` checkpoint replay (reached from the trace drawer or Home in the Engineering view) · `/documents`
  what the signed-in identity may read.

Engineering view (`src/lib/engineering.ts`, `src/components/EngineeringOnly.tsx`, `src/components/EngineeringSwitch.tsx`):
off by default and remembered in the browser's `localStorage`. On, pages add debugging detail (model names, policy
decisions, thread and entry ids, document versions), and agent traces open in a side drawer, never inline:
`src/components/TraceDrawer.tsx` ("View trace" on the Ask page) and `src/components/close/CloseEngineeringDrawer.tsx`
("How this was prepared" on the close page). Both are native modal `<dialog>` elements.

`src/lib/schemas/filing.ts` mirrors every `TurnEvent`, including the input and
output `guardrail` events; `src/lib/timeline.ts` maps those events to the reader-facing phase cards in the trace drawer.
`src/lib/present.ts` owns the wording: model ids as names (the local stub reads "offline stub"), API errors as one
sentence (never raw JSON), and the answer headline chosen from `Answer.reason`. The Engineering view shows which model backend
is running from `GET /config`; both that endpoint and `Answer.reason` are optional, so the app still works against
an API that predates them.

Session rules: a 401 clears the token and returns to sign-in with a notice; switching person starts a
new conversation on the Ask page (a thread belongs to the person who opened it) and reloads the Documents and Replay pages.

Close screen behaviours: the "Already posted" section (`posted_earlier`) shows on the final result as well as on the
approval package; every request is one generation-numbered transaction (`CloseFlow` in `src/lib/closeFlow.ts`, used by
`src/lib/useCloseReview.ts`), and the load fetches who is signed in and the package together and applies them together,
so a quick persona switch never shows the previous persona's controls and only the latest request updates the page;
an unknown signed-in identity locks approval with a reason (`separationBlock` in `src/lib/closeDecision.ts`); a package with no entries shows "Confirm close
with no entries"; and the refusal codes `not_permitted_to_decide`, `preparer_cannot_decide` and `invalid_decision` are
shown in plain words (`REFUSALS` in `src/lib/close.ts`).

Choosing a month and the hints: the entity and its months are listed in the left rail (`src/components/close/PeriodRail.tsx`),
fed by `GET /close/periods` (three entities, each month with its state), with a "Generate another month..." option limited
to the range the route reports (`src/lib/useStartChoice.ts`, `src/lib/periods.ts`, `src/components/close/CloseStartForm.tsx`); if the route is missing, the rail is
not drawn and the form falls back to two text inputs. A generated month shows a "Generated books" label. Every control and term has a plain-words hint (an
`<Hint>` in `src/components/Hint.tsx`, four named variants: term, passive, control and disabled) on hover, keyboard focus and tap, tied to its control with `aria-describedby`;
a disabled control's hint says why it is disabled and opens on tap and on focus. All the wording lives in one typed map, `src/lib/hints.ts`, and
`src/lib/hints.test.ts` keeps each hint under 140 characters and every key in use. The component tests
(`*.dom.test.tsx`, vitest with happy-dom, run by `npm test` after the node tests) cover the hint variants, the explanation card, the Home cards and the close
page's empty package, preparer lock, posted-earlier history and persona-switch races. No test covers the shell, the
Engineering switch, the drawers, the month rail or the Ask page. The redesigned screens were checked with Playwright
screenshots in Chromium at desktop and phone width, in light and dark. Not tested: with a screen reader, on real touch
hardware (happy-dom dispatches clicks, not touches), or in Safari or Firefox. The hints add keyboard tab stops on terms and disabled
controls.
