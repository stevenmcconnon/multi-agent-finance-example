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
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError

from ..close import service
from ..config import settings
from ..contracts import Principal
from ..harness.identity import InvalidToken
from ..mcp_server.http import AudienceVerifier, Resolver, resolve_principal
from ..observability.langsmith_tracing import setup_langsmith
from ..observability.otel import expose_metrics, setup_tracing

PROTOCOL_VERSION = "0.3.0"
SCOPE_RUN, SCOPE_APPROVE, SCOPE_READ = "close:run", "close:approve", "close:read"

# JSON-RPC 2.0 errors, plus the A2A task-not-found code and one implementation-defined code.
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602
TASK_NOT_FOUND, UNSUPPORTED_OPERATION, INSUFFICIENT_SCOPE, DECISION_REFUSED = -32001, -32004, -32000, -32010

SKILLS = [
    ("close.run", "Run month-end close", "Reconcile bank and payables, analyze variances, draft entries.", SCOPE_RUN),
    (
        "close.approve",
        "Approve close package",
        "Approve or reject the drafted entries; a second person.",
        SCOPE_APPROVE,
    ),
]


def resource() -> str:
    """This server's Open Authorization (OAuth) audience: not the MCP server's, so each refuses the other's token."""
    return f"{settings.hr_mcp_resource.rstrip('/')}/a2a"


def agent_card() -> dict[str, Any]:
    scopes = {SCOPE_READ: "Read close status", SCOPE_RUN: "Start a close", SCOPE_APPROVE: "Approve a close package"}
    return {
        "protocolVersion": PROTOCOL_VERSION,
        "name": "Month-end close agent",
        "description": "Reconciles the books, drafts adjusting entries and waits for a second person to approve them.",
        "url": f"{resource()}/rpc",
        "preferredTransport": "JSONRPC",
        "version": "0.1.0",
        "capabilities": {"streaming": False, "pushNotifications": False, "stateTransitionHistory": False},
        "defaultInputModes": ["application/json"],
        "defaultOutputModes": ["application/json"],
        "securitySchemes": {
            "oauth2": {
                "type": "oauth2",
                "flows": {
                    "authorizationCode": {
                        # In production: the authorization server's authorize and token endpoints.
                        # In this demo: placeholder addresses that nothing serves, because the local stack has no
                        # authorization server; mint a token with harness/devtoken.py --audience ... --scope ...
                        "authorizationUrl": "http://localhost:8000/oauth/authorize",
                        "tokenUrl": "http://localhost:8000/oauth/token",
                        "scopes": scopes,
                    }
                },
            }
        },
        "security": [{"oauth2": [SCOPE_READ]}],
        "skills": [
            {
                "id": sid,
                "name": name,
                "description": text,
                "tags": ["finance", "close"],
                "inputModes": ["application/json"],
                "outputModes": ["application/json"],
                "security": [{"oauth2": [scope]}],
            }
            for sid, name, text, scope in SKILLS
        ],
    }


class RunInput(BaseModel):
    skill: Literal["close.run"]
    entity: str = Field(min_length=1)
    period: str = Field(min_length=1)


class ApproveInput(BaseModel):
    skill: Literal["close.approve"]
    taskId: str = Field(min_length=1)  # noqa: N815  # the wire name
    approved: list[str] = Field(default_factory=list)
    rejected: dict[str, str] = Field(default_factory=dict)


class RpcError(Exception):
    def __init__(self, code: int, message: str, status: int = 200, scope: str | None = None) -> None:
        self.code, self.message, self.status, self.scope = code, message, status, scope


def _task(outcome: dict[str, Any]) -> dict[str, Any]:
    """A graph outcome as an A2A Task."""
    status, tid = outcome["status"], outcome["thread_id"]
    if status == "awaiting_approval":
        state, text, name, body = (
            "input-required",
            "Approval pending for the close package.",
            "package",
            outcome["package"],
        )
    elif status == "closed":
        state, text, name, body = "completed", "The period is closed.", "report", outcome["report"]
    elif "report" in outcome:  # open, blocked or failed: nothing closed
        state, name, body = "failed", "report", outcome["report"]
        text = body.get("reason") or f"The period is {status}."
    else:
        state, text, name, body = "unknown", "No state is recorded for this task.", "", None
    task: dict[str, Any] = {
        "kind": "task",
        "id": tid,
        "contextId": tid,
        "status": {
            "state": state,
            "message": {
                "kind": "message",
                "role": "agent",
                "messageId": uuid.uuid4().hex,
                "parts": [{"kind": "text", "text": text}],
            },
            "timestamp": datetime.now(UTC).isoformat(),
        },
        "artifacts": [],
    }
    if body is not None:
        task["artifacts"].append(
            {"artifactId": f"{tid}-{name}", "name": name, "parts": [{"kind": "data", "data": body}]}
        )
    return task


def _data_part(params: dict[str, Any]) -> dict[str, Any]:
    message = params.get("message")
    parts = message.get("parts") if isinstance(message, dict) else None
    if not isinstance(parts, list):
        raise RpcError(INVALID_PARAMS, "message.parts is required")
    for part in parts:
        if isinstance(part, dict) and part.get("kind") == "data" and isinstance(part.get("data"), dict):
            return part["data"]
    raise RpcError(INVALID_PARAMS, "message needs a data part with a skill")


def _skill_scope(data: dict[str, Any]) -> str:
    scope = {"close.run": SCOPE_RUN, "close.approve": SCOPE_APPROVE}.get(str(data.get("skill")))
    if scope is None:
        raise RpcError(INVALID_PARAMS, f"unknown skill {data.get('skill')!r}")
    return scope


def build_app(*, resolve: Resolver = resolve_principal) -> FastAPI:
    setup_tracing(private=True)
    setup_langsmith(private=True)
    app = FastAPI(title="Month-end close A2A endpoint")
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
                return _task(await service.start_close(principal, run.entity, run.period, tid))
            approval = ApproveInput(**data)
            owned(approval.taskId, principal)
            return _task(await service.decide(principal, approval.taskId, approval.approved, approval.rejected))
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
            data = _data_part(params)
            need = _skill_scope(data)
        elif method == "tasks/get":
            need = SCOPE_READ
        else:
            raise RpcError(METHOD_NOT_FOUND, f"method {method!r} is not served")
        if need not in scopes:
            raise RpcError(INSUFFICIENT_SCOPE, f"insufficient_scope: {need}", status=403, scope=need)
        if method == "message/send":
            return await send(principal, data)
        task_id = str(params.get("id", ""))
        owned(task_id, principal)
        return _task(await service.status(principal, task_id))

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
            return _reply(None, error=(PARSE_ERROR, "parse error"))
        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0" or not isinstance(body.get("method"), str):
            return _reply(None, error=(INVALID_REQUEST, "not a JSON-RPC 2.0 request"))
        rid, params = body.get("id"), body.get("params")
        if not isinstance(params, dict):
            return _reply(rid, error=(INVALID_PARAMS, "params must be an object"))
        try:
            principal = await resolve(access)
            return _reply(rid, result=await dispatch(principal, access.scopes, body["method"], params))
        except InvalidToken:  # a validly signed token whose organization or user the directory does not know
            return Response(status_code=401, headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})
        except RpcError as exc:
            challenge = {"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{exc.scope}"'}
            return _reply(
                rid, error=(exc.code, exc.message), status=exc.status, headers=challenge if exc.scope else None
            )

    return app


def _reply(
    rid: Any,
    *,
    result: Any = None,
    error: tuple[int, str] | None = None,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": rid}
    if error:
        body["error"] = {"code": error[0], "message": error[1]}
    else:
        body["result"] = result
    return JSONResponse(body, status_code=status, headers=headers)
