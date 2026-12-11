"""The month-end close routes: list the months there are books for, start a close, read its status, and decide its
approval package (docs/CLOSE.md).

It owns the request bodies and the HTTP status of each refusal. It deliberately decides nothing about the close:
close/service.py does, and the approver is always the bearer token's principal, never a field in the body.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...authz import audit
from ...close import period_state, service
from ...close.books import PERIOD_PATTERN
from ...limits import ID_PATTERN, MAX_DECISIONS, MAX_ID, EntryId, Identifier, Note
from ..dependencies import Caller, rate_limited

router = APIRouter()
CloseThread = Annotated[str, Path(max_length=MAX_ID, pattern=ID_PATTERN)]
CLOSE_NOT_FOUND = "close not found"  # the same body for an unknown thread and another organization's


class CloseBody(BaseModel):
    entity: Identifier
    period: str = Field(pattern=PERIOD_PATTERN)


class DecideBody(BaseModel):
    """No approver field, and extra fields are refused: the approver is always the bearer token's principal.
    An entry approved twice, or approved and rejected at once, is refused here; close/service.py refuses ids outside
    the package and a package left partly undecided (it holds the package): 422 `invalid_decision`, nothing resumed."""

    model_config = ConfigDict(extra="forbid")
    approved: list[EntryId] = Field(default=[], max_length=MAX_DECISIONS)
    rejected: dict[EntryId, Note] = Field(default={}, max_length=MAX_DECISIONS)

    @model_validator(mode="after")
    def _one_answer_per_entry(self) -> DecideBody:
        if problem := service.decision_problem(self.approved, self.rejected):
            raise ValueError(problem)
        return self


@router.post("/close", dependencies=[Depends(rate_limited)])
async def close_start(body: CloseBody, principal: Caller) -> dict[str, Any]:
    return await service.start_close(principal, body.entity, body.period, f"close-{uuid.uuid4().hex}")


@router.get("/close/periods")  # declared before /close/{thread_id}, which would otherwise take "periods" as a thread id
async def close_periods(principal: Caller) -> dict[str, Any]:
    """Each entity (with its display name) and its months, oldest first: the committed ones and the generated ones
    somebody has run, each with where its latest close stands (close/period_state.py); and the range any other month is
    generated in. Another organization gets {"entities": [], "generate": null}: it has no books here, as POST /close
    would find, and never sees a thread id."""
    return await period_state.listing(principal)


@router.get("/close/{thread_id}")
async def close_status(thread_id: CloseThread, principal: Caller) -> dict[str, Any]:
    try:
        out = await service.status(principal, thread_id)
    except PermissionError:
        raise HTTPException(404, CLOSE_NOT_FOUND) from None
    if out["status"] == "unknown":
        raise HTTPException(404, CLOSE_NOT_FOUND)
    return out


@router.post("/close/{thread_id}/decide", dependencies=[Depends(rate_limited)])
async def close_decide(thread_id: CloseThread, body: DecideBody, principal: Caller) -> dict[str, Any]:
    try:
        out = await service.decide(principal, thread_id, body.approved, body.rejected)
    except PermissionError:
        raise HTTPException(404, CLOSE_NOT_FOUND) from None
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from None
    except service.DecisionRefused as exc:  # nothing resumed: the package still waits for a permitted decision
        raise HTTPException(
            422 if exc.code == "invalid_decision" else 403, {"code": exc.code, "message": str(exc)}
        ) from None
    await audit.record(
        "hitl", principal, {"close": thread_id, "approved": body.approved, "rejected": list(body.rejected)}, thread_id
    )
    return out
