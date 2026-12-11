# api/

An L7 entry point: the HTTP API the web app calls. It calls into L5 (identity, guardrails) and L6 (the filing graph and the close service) and holds no rule of its own.

## Files

| File | What it owns |
|---|---|
| `app.py` | The FastAPI app: lifespan boot, CORS (Cross-Origin Resource Sharing), tracing, and the router includes. No route. |
| `dependencies.py` | The bearer-token dependency (`current_principal`, `Caller`) and the per-principal rate limit. |
| `routes/system.py` | `/healthz`, `/config`, `/auth/dev-token`, `/me`. |
| `routes/chat.py` | `/chat`, `/chat/{thread_id}/approve`, `/threads/{thread_id}/replay`, with the guardrails and server-sent events (SSE) framing. |
| `routes/documents.py` | `/documents`, by the retrieval ACL predicate. |
| `routes/close.py` | `/close`, `/close/{thread_id}`, `/close/{thread_id}/decide`. |
| `__init__.py` | Package marker. |

Routes: `GET /healthz`, `GET /metrics`, `GET /config`, `POST /auth/dev-token`, `GET /me`, `POST /chat` (server-sent events, SSE), `POST /chat/{thread_id}/approve`, `GET /threads/{thread_id}/replay`, `GET /documents`.

## How it is used

`uvicorn finance_agents.api.app:app --port 8000`. The web client in `apps/web` calls these routes. Each turn
streams events whose SSE `event` is the `TurnEvent.type`; `guardrail` is first for input and immediately
precedes `answer` for output.

## Rules that hold here

- Every route except `/healthz`, `/metrics`, `/config` and `/auth/dev-token` needs a bearer token; any identity failure is a 401: no token answers `missing bearer token`, and a refused token always answers
  `{"detail": "invalid token"}` with `WWW-Authenticate: Bearer`, the reason going only to the server log (`tests/test_api.py`).
- Every request body is capped at 64 KiB (413 `request body too large`, by `Content-Length` and by a running count for a
  chunked body, `limits.py` `BodyLimitMiddleware`); route identifiers, notes and decision lists have the bounds in `limits.py`.
- `/config` names the model backend and models with no secrets, so the web app can show "models: offline stub" (in the Engineering view) (`test_config_names_the_offline_stub_without_auth`).
- `/documents` reuses the retrieval predicate (`sql.SCOPE_PREDICATE`, which includes `ACL_PREDICATE`): `test_documents_route_reuses_the_predicate` in `tests/test_architecture.py`.
- `/auth/dev-token` answers 404 unless `HR_JWT_MODE=local`, and 400 for an unknown dev user.
- Asking on, approving or replaying a thread you do not own is a 403: `test_approve_on_a_foreign_thread_is_403` in `tests/test_api.py`.
- With `HR_MODE=aws` and local identity defaults the app refuses to boot (`test_aws_mode_on_local_identity_defaults_refuses_to_boot`). `/healthz` answers 503 when the database is down.
- Input checks reject malformed text, tag suspected injection, and redact personal data before the graph;
  output checks redact again and flag uncited prose. Both appear as `guardrail` events.
- `/chat` and `/chat/{thread_id}/approve` share a per-principal Redis rate limit and return 429 with
  `Retry-After`; Redis failure allows the authenticated request and logs a warning.
- Deciding a close (`POST /close/{thread_id}/decide`): a refusal from `close/service.py` is a 403 for `not_permitted_to_decide` (the caller is not an admin of the organization) or `preparer_cannot_decide`, and a 422 for `invalid_decision` (an entry approved twice, approved and rejected at once, or not in the package), each with `{"detail": {"code", "message"}}`. A refusal is audited and does not consume the approval, so the close keeps waiting (`tests/test_close_decide_authz.py`).
- Input limits and guardrail behavior are tested in `tests/test_api.py` and `tests/test_guardrails.py`.

## Read next

- [`../filing_assistant/README.md`](../filing_assistant/README.md).
- [`../../docs/CONTRACTS.md`](../../../docs/CONTRACTS.md), the pinned routes.
- [`../../../docs/GUARDRAILS.md`](../../../docs/GUARDRAILS.md), the control inventory.
