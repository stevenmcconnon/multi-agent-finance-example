"""The A2A wire protocol in one reviewable place: the agent card, the request models and their bounds, the error
codes, the projection of a close outcome as a Task, and the construction of a JSON-RPC reply.

It owns the shapes that cross the trust boundary and nothing that decides: authentication, scope checks, ownership
and dispatch are in a2a/app.py, and what a decision means is in close/service.py.

In production: the official A2A software development kit (SDK) generates the card and wire types.
In this demo: the wire shape is written by hand, because the SDK is not a dependency and two methods are all we serve.
This server speaks protocol 0.3.0 (see a2a/app.py for what is and is not served).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..close.books import PERIOD_PATTERN
from ..config import settings
from ..limits import MAX_DECISIONS, EntryId, Identifier, Note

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
    model_config = ConfigDict(extra="forbid")
    skill: Literal["close.run"]
    entity: Identifier
    period: str = Field(pattern=PERIOD_PATTERN)


class ApproveInput(BaseModel):
    """The same bounds as the HTTP route's decision (limits.py): an oversized id list or note is refused here, before
    the close service sees it."""

    model_config = ConfigDict(extra="forbid")
    skill: Literal["close.approve"]
    taskId: Identifier  # noqa: N815  # the wire name
    approved: list[EntryId] = Field(default_factory=list, max_length=MAX_DECISIONS)
    rejected: dict[EntryId, Note] = Field(default_factory=dict, max_length=MAX_DECISIONS)


class GetTaskInput(BaseModel):
    """`tasks/get` params: one bounded id and nothing else, so it is refused like the run and approval inputs are."""

    model_config = ConfigDict(extra="forbid")
    id: Identifier


class RpcError(Exception):
    def __init__(self, code: int, message: str, status: int = 200, scope: str | None = None) -> None:
        self.code, self.message, self.status, self.scope = code, message, status, scope


def task_from_outcome(outcome: dict[str, Any]) -> dict[str, Any]:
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


def data_part(params: dict[str, Any]) -> dict[str, Any]:
    message = params.get("message")
    parts = message.get("parts") if isinstance(message, dict) else None
    if not isinstance(parts, list):
        raise RpcError(INVALID_PARAMS, "message.parts is required")
    for part in parts:
        if isinstance(part, dict) and part.get("kind") == "data" and isinstance(part.get("data"), dict):
            return part["data"]
    raise RpcError(INVALID_PARAMS, "message needs a data part with a skill")


def skill_scope(data: dict[str, Any]) -> str:
    scope = {"close.run": SCOPE_RUN, "close.approve": SCOPE_APPROVE}.get(str(data.get("skill")))
    if scope is None:
        raise RpcError(INVALID_PARAMS, f"unknown skill {data.get('skill')!r}")
    return scope


def reply(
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
