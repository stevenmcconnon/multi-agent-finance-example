# apps/web — Multi-Agent RAG Finance Assistant UI

Vite + React 19 SPA (TypeScript strict, Tailwind v4, Zod, react-router). Talks only to the FastAPI service in `docs/CONTRACTS.md`; every payload is Zod-validated in `src/lib/schemas.ts`. No SSR, no server routes: `dist/` is static files.

## Run

```sh
cp .env.example .env
pnpm install
pnpm dev          # http://localhost:3000, API at VITE_API_URL
```

## Build

```sh
pnpm test && pnpm lint && pnpm build && pnpm preview   # test = node --test on the SSE framer, the phase grouping and the wording helpers; build = tsc -b && vite build -> dist/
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

Pages: `/` sign in · `/auth/callback` PKCE code exchange · `/chat` streamed, color-coded turn phases with
guardrail status and human-in-the-loop (HITL) approve/deny · `/close` the controller's month-end approval screen (triage, journal entries, keyboard approve/reject, source panel; money in integer cents in `src/lib/money.ts`, decision rules in `src/lib/close.ts`) · `/threads/:id` checkpoint replay · `/documents`
what the signed-in identity may read. `src/lib/schemas.ts` mirrors every `TurnEvent`, including the input and
output `guardrail` events; `src/lib/timeline.ts` maps those events to the reader-facing phase cards.
`src/lib/present.ts` owns the wording: model ids as names (the local stub reads "offline stub"), API errors as one
sentence (never raw JSON), and the answer headline chosen from `Answer.reason`. The header shows which model backend
is running from `GET /config`; both that endpoint and `Answer.reason` are optional, so the app still works against
an API that predates them.

Session rules: a 401 clears the token and returns to sign-in with a notice; switching persona in the header starts a
new thread (a thread belongs to the person who opened it) and reloads the Documents and Replay pages.

Close screen behaviours: the "Already posted" section (`posted_earlier`) shows on the final result as well as on the
approval package; quick persona switches ignore stale responses (`src/lib/latestOnly.ts`, used by
`src/lib/useCloseReview.ts`), so only the latest load updates the page; a package with no entries shows "Confirm close
with no entries"; and the refusal codes `not_permitted_to_decide`, `preparer_cannot_decide` and `invalid_decision` are
shown in plain words (`REFUSALS` in `src/lib/close.ts`).

Choosing a month and the hints: the close form's entity and period are dropdowns fed by `GET /close/periods`
(`src/lib/useStartChoice.ts`, `src/lib/periods.ts`, `src/components/close/CloseStartForm.tsx`), with a "Generate another
month..." option limited to the range the route reports; if the route is missing, the form falls back to two text
inputs. A generated month shows a "Synthetic books" chip. Every control and term has a plain-words hint (an
`<Hint>` in `src/components/Hint.tsx`) on hover, keyboard focus and tap, tied to its control with `aria-describedby`;
a disabled control's hint says why it is disabled. All the wording lives in one typed map, `src/lib/hints.ts`, and
`src/lib/hints.test.ts` keeps each hint under 140 characters and every key in use. Not tested: with a screen reader, on
a real touch device, in Safari or Firefox, or in dark mode. The hints add keyboard tab stops on terms and disabled
controls.
