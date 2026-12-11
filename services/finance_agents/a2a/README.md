# a2a: the month-end close as an Agent-to-Agent (A2A) server

Another team's agent finds this one at `GET /.well-known/agent-card.json` (public) and talks JSON Remote Procedure Call (JSON-RPC) 2.0 to
`POST /a2a/rpc` with a bearer token. A task is a graph thread: the task id is the thread id.

| File | What it owns |
|---|---|
| `app.py` | The trust boundary's decisions: authentication, scope checks, ownership and dispatch to `close.service`. |
| `protocol.py` | The wire shapes: agent card, request models and their bounds, error codes, the Task projection, the JSON-RPC reply. |

One request, five steps: authenticate (bearer token, this server's audience), scope (the method or skill's scope), parse and validate (body cap, envelope, bounded request model), ownership (the task is the caller's organization's), dispatch (`close.service`).

| Skill | Message data part | Scope | Runs |
|---|---|---|---|
| `close.run` | `{skill, entity, period}` | `close:run` | `close.service.start_close` |
| `close.approve` | `{skill, taskId, approved, rejected}` | `close:approve` | `close.service.decide` |
| `tasks/get` (a method, not a skill) | params `{id}` | `close:read` | `close.service.status` |

Task state: `input-required` (package attached as an artifact, waiting for a second person), `completed` (period closed),
`failed` (the close stopped or an entry stayed a draft; the report artifact says why).

A decision the service refuses before resuming (`close/service.py` `DecisionRefused`) leaves the task `input-required`, because the approval is not consumed. `close.approve` then answers error -32010 with HTTP 403 for `not_permitted_to_decide` (the caller is not an admin of the organization) and `preparer_cannot_decide`, and error -32602 for `invalid_decision` (an entry approved twice, approved and rejected at once, not in the package, or a package entry left undecided); the message starts with the code. The ledger's own `separation_of_duties` refusal remains as a second defence.

Limits (`finance_agents/limits.py`, shared with `POST /close/{thread_id}/decide`): the body is at most 64 KiB (413, by `Content-Length` before any read and by a running count for a chunked body); `entity` and `taskId` match `^[A-Za-z0-9_-]+$` up to 64 characters; `period` is `YYYY-MM`; at most 100 approved ids and 100 rejections, ids up to 80 characters, a rejection note 1 to 500 characters; an unknown field is refused. A request over a limit answers -32602 and resumes nothing (`tests/test_a2a.py`).

Auth: the MCP server's verifier, bound to this server's own audience (`<HR_MCP_RESOURCE>/a2a`), so a token for the MCP
server is refused here (Request for Comments (RFC) 8707). No token: 401 with a plain `WWW-Authenticate: Bearer`; a bad token, or one whose organization is unknown: 401 with `error="invalid_token"` (RFC 6750 section 3.1), an empty body, and the reason only in the server log. Missing scope: HTTP 403, a `WWW-Authenticate: Bearer
error="insufficient_scope", scope="close:run"` header and a JSON-RPC error. The approver is the token's principal; a
task from another organization answers "task not found". Cedar, the approval gate and audit still run in `run_tool`.

In production: the official A2A software development kit (SDK) types, Amazon Cognito RSA-signed (RS256) tokens, and the task owner
stored with a durable checkpoint.
In this demo: hand-written wire shape, the local shared-secret (HS256) issuer and an in-process task-owner map, because the SDK is not a
dependency and the close runs offline.

Protocol version: 0.3.0 (`message/send`, `tasks/get`, lowercase task states). Version 1.0.0 renamed the methods to
`SendMessage` and `GetTask` and the states to `TASK_STATE_*`; moving to it is a rename, or the SDK. Not served:
streaming, push notifications, `tasks/cancel`.

Get a token and call it (the principal's roles come from the database, so Postgres must be running):

    uv run python -m finance_agents.harness.devtoken alice --audience http://localhost:8765/a2a --scope "close:read close:run"

The agent card names `authorizationUrl` and `tokenUrl` addresses.
In production: the authorization server's authorize and token endpoints.
In this demo: placeholder addresses that nothing serves, because the local stack has no authorization server; mint a
token with `harness/devtoken.py --audience ... --scope ...` as above.

Run: `uv run uvicorn --factory finance_agents.a2a.app:build_app --port 8766`. Tests: `tests/test_a2a.py`.
