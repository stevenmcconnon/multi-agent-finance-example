"""The month-end close as an Agent-to-Agent (A2A) server: an agent card and JSON Remote Procedure Call (JSON-RPC) 2.0
`message/send` and `tasks/get`.

    uv run uvicorn --factory finance_agents.a2a.app:build_app --port 8766

Another team's agent finds this one through the agent card, gets a bearer token for THIS server (audience below), and
talks in tasks. A task is a graph thread: its id is the thread id, so `tasks/get` and an approval find the same run.
  skill close.run      data part {skill, entity, period}          -> start_close   needs scope close:run
  skill close.approve  data part {skill, taskId, approved, rejected} -> decide      needs scope close:approve
  tasks/get            params {id}                                -> status        needs scope close:read
(`tasks/get` is a method, not a skill, so the agent card lists two skills.)
Task states: `input-required` = the package waits for an approver; `completed` = the period closed; `failed` = the
close stopped (a reconciliation did not prove, a tool failed, or an entry stayed a draft).
A decision the graph refuses before resuming leaves the task `input-required` and answers an error whose message starts
with the refusal code: -32010 with HTTP 403 for `not_permitted_to_decide` (deciding needs the admin role) and
`preparer_cannot_decide`; -32602 for `invalid_decision` (an entry approved twice, approved and rejected at once, not
in the package, or a package entry left undecided: every entry is approved or rejected in one decision).

One request, five steps, all in `rpc` and `dispatch` below; the wire shapes they use are in a2a/protocol.py:
  1. authenticate: bearer token, signature, expiry, issuer and this server's audience (401 and nothing else on failure);
  2. scope: the method or skill's scope is in the token (403, `insufficient_scope`);
  3. parse and validate: body at most `limits.MAX_BODY_BYTES` (413 before it is read), JSON-RPC envelope, then the
     skill's request model with bounded ids and notes and no extra fields (-32602);
  4. ownership: the task belongs to the caller's organization (else "task not found");
  5. dispatch: `close.service` starts, decides or reads the close.
A failed token never reveals why: the response is a bare 401 with `WWW-Authenticate`, and the reason is logged.

Auth reuses the MCP server's verifier (`mcp_server.http.AudienceVerifier`: signature, expiry, issuer, `aud` bound to
this server per Request for Comments (RFC) 8707) and its principal resolution (roles and groups from the database,
never from the token).
Scope is the outer gate; `run_tool` (Cedar, approval, audit) and the ledger's separation of duties still decide inside.
The approver is always the token's own principal: the message cannot name one.

In production: Amazon Cognito issues RSA-signed (RS256) JSON Web Tokens (JWT), and the task's owner is stored with the
checkpointed thread.
In this demo: the local shared-secret (HS256) issuer, and a per-process map task id -> organization, because the close
runs offline with an in-memory checkpointer. (shortcut: the map is lost on restart and unknown tasks answer "not found";
move the organization into the checkpoint metadata when a durable checkpointer is configured.)

In production: the official A2A software development kit (SDK) generates the card and wire types.
In this demo: the wire shape is written by hand, because the SDK is not a dependency and two methods are all we serve.
This server speaks protocol 0.3.0 (`message/send`, `tasks/get`, lowercase task states, `kind` on parts). Protocol
1.0.0 renamed the methods (`SendMessage`, `GetTask`) and the enum values (`TASK_STATE_INPUT_REQUIRED`) and dropped
`kind`; a 1.0 client that sends no `A2A-Version` header is treated as 0.3 by that specification. Not served:
streaming, push notifications, `tasks/cancel`, the authenticated extended card. The insufficient-scope code -32000
and the decision-refused code -32010 are this server's own; the specification leaves authorization failures to HTTP
(403, which is also returned).
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import Response
from pydantic import ValidationError

from ..close import service
from ..contracts import Principal
from ..harness.identity import InvalidToken
from ..limits import BodyLimitMiddleware
from ..mcp_server.http import AudienceVerifier, Resolver, resolve_principal
from ..observability.langsmith_tracing import setup_langsmith
from ..observability.otel import expose_metrics, setup_tracing
from .protocol import (
    DECISION_REFUSED,
    INSUFFICIENT_SCOPE,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    SCOPE_READ,
    TASK_NOT_FOUND,
    UNSUPPORTED_OPERATION,
    ApproveInput,
    GetTaskInput,
    RpcError,
    RunInput,
    agent_card,
    data_part,
    reply,
    resource,
    skill_scope,
    task_from_outcome,
)

log = logging.getLogger(__name__)


def build_app(*, resolve: Resolver = resolve_principal) -> FastAPI:
    setup_tracing(private=True)
    setup_langsmith(private=True)
    app = FastAPI(title="Month-end close A2A endpoint")
    app.add_middleware(BodyLimitMiddleware)  # step 3: an oversized body is refused before it is read
    expose_metrics(app)  # /metrics: the close counters (observability/metrics.py)
    verifier = AudienceVerifier(audience=resource())
    owners: dict[str, Any] = {}  # task id -> organization id (see the module docstring)

    def owned(task_id: str, principal: Principal) -> None:
        if owners.get(task_id) != principal.org_id:  # unknown and another organization's look the same
            raise RpcError(TASK_NOT_FOUND, "task not found")

    async def send(principal: Principal, data: dict[str, Any]) -> dict[str, Any]:
        try:
            if data["skill"] == "close.run":
                run = RunInput(**data)
                tid = uuid.uuid4().hex
                owners[tid] = principal.org_id
                # checkpointer: this process's MemorySaver (no lifespan calls startup()); table in close/wiring.py
                # what a start does with a thread that already exists: the `start_close` state table in close/service.py
                return task_from_outcome(await service.start_close(principal, run.entity, run.period, tid))
            approval = ApproveInput(**data)
            owned(approval.taskId, principal)
            return task_from_outcome(
                await service.decide(principal, approval.taskId, approval.approved, approval.rejected)
            )
        except ValidationError as exc:
            raise RpcError(INVALID_PARAMS, exc.errors()[0]["msg"]) from None
        except PermissionError:
            raise RpcError(TASK_NOT_FOUND, "task not found") from None
        except LookupError as exc:
            raise RpcError(UNSUPPORTED_OPERATION, str(exc)) from None
        except service.DecisionRefused as exc:
            if exc.code == "invalid_decision":
                raise RpcError(INVALID_PARAMS, f"{exc.code}: {exc}") from None
            raise RpcError(DECISION_REFUSED, f"{exc.code}: {exc}", status=403) from None

    async def dispatch(principal: Principal, scopes: list[str], method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "message/send":
            data = data_part(params)
            need = skill_scope(data)
        elif method == "tasks/get":
            need = SCOPE_READ
        else:
            raise RpcError(METHOD_NOT_FOUND, f"method {method!r} is not served")
        if need not in scopes:
            raise RpcError(INSUFFICIENT_SCOPE, f"insufficient_scope: {need}", status=403, scope=need)
        if method == "message/send":
            return await send(principal, data)
        try:
            # validated before any lookup: a bad id is invalid params, never "not found"
            task_id = GetTaskInput.model_validate(params).id
        except ValidationError:
            raise RpcError(INVALID_PARAMS, "tasks/get needs params {id} and nothing else") from None
        owned(task_id, principal)
        return task_from_outcome(await service.status(principal, task_id))

    @app.get("/.well-known/agent-card.json")
    async def card() -> dict[str, Any]:
        return agent_card()  # public by design: a client reads it before it has a token

    @app.post("/a2a/rpc")
    async def rpc(request: Request) -> Response:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        presented = scheme.lower() == "bearer" and bool(token)
        access = await verifier.verify_token(token) if presented else None
        if access is None:  # RFC 6750 section 3.1: name the error only when a token was presented and failed
            bearer = 'Bearer error="invalid_token"' if request.headers.get("authorization") else "Bearer"
            return Response(status_code=401, headers={"WWW-Authenticate": bearer})
        try:
            body = json.loads(await request.body())
        except ValueError:
            return reply(None, error=(PARSE_ERROR, "parse error"))
        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0" or not isinstance(body.get("method"), str):
            return reply(None, error=(INVALID_REQUEST, "not a JSON-RPC 2.0 request"))
        rid, params = body.get("id"), body.get("params")
        if not isinstance(params, dict):
            return reply(rid, error=(INVALID_PARAMS, "params must be an object"))
        try:
            principal = await resolve(access)
            return reply(rid, result=await dispatch(principal, access.scopes, body["method"], params))
        except InvalidToken as exc:  # a validly signed token whose organization or user the directory does not know
            log.info("token refused: %s", exc)  # the reason is for the operator, never the response
            return Response(status_code=401, headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})
        except RpcError as exc:
            challenge = {"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{exc.scope}"'}
            return reply(
                rid, error=(exc.code, exc.message), status=exc.status, headers=challenge if exc.scope else None
            )

    return app
