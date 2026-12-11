"""The filing chat routes: ask a question (streamed as server-sent events, SSE), approve a pending tool call, and
replay a thread, with the input and output guardrails around the stream.

It owns the SSE framing and the guardrail pass over the answer. It deliberately holds no agent logic (filing_assistant/)
and no close route (api/routes/close.py).
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from ...authz import audit
from ...contracts import TurnEvent
from ...filing_assistant import service
from ...guardrails import check_input, check_output
from ...guardrails.bedrock import BedrockGuardrail
from ...limits import ID_PATTERN, MAX_ID, MAX_NOTE
from ..dependencies import Caller, rate_limited

log = logging.getLogger(__name__)
router = APIRouter()
ChatThread = Annotated[str, Path(max_length=MAX_ID, pattern=ID_PATTERN)]  # the same bound the body's thread_id has

BEDROCK_GUARDRAIL = BedrockGuardrail()


class ChatBody(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(None, max_length=MAX_ID, pattern=ID_PATTERN)


class ApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: bool
    note: str | None = Field(None, max_length=MAX_NOTE)  # may be empty: approving needs no reason


async def _guard_output(events: AsyncIterator[TurnEvent], first: TurnEvent | None) -> AsyncIterator[TurnEvent]:
    """The output guardrail: redact the final answer, flag an uncited one; the `answer` event stays last."""
    if first is not None:
        yield first
    async for ev in events:
        if ev.type == "answer":
            out = check_output(
                ev.data.get("text") or "", len(ev.data.get("citations") or []), ev.data.get("reason") or "answered"
            )
            text = out.text
            if BEDROCK_GUARDRAIL.enabled:
                try:
                    text = (await BEDROCK_GUARDRAIL.apply(text, "OUTPUT")).text or text
                except Exception as exc:  # fail closed: an unfiltered answer is never sent
                    log.warning("output content filter unavailable: %s", exc)
                    yield TurnEvent(
                        type="error",
                        data={
                            "code": "content_filter_unavailable",
                            "message": "The content filter could not be reached, so the answer was withheld.",
                        },
                    )
                    return
            ev.data["text"] = text
            yield TurnEvent(
                type="guardrail", data={"stage": "output", "redactions": out.redactions, "uncited": out.uncited}
            )
        yield ev


def _sse(events: AsyncIterator[TurnEvent], first: TurnEvent | None = None) -> EventSourceResponse:
    async def gen() -> AsyncIterator[dict[str, Any]]:
        async for ev in _guard_output(events, first):
            yield {"event": ev.type, "data": json.dumps(ev.data, default=str)}

    return EventSourceResponse(gen())


@router.post("/chat", dependencies=[Depends(rate_limited)])
async def chat(body: ChatBody, principal: Caller) -> EventSourceResponse:
    thread_id = body.thread_id or str(uuid.uuid4())
    try:
        await service._assert_owner(principal, thread_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    verdict = check_input(body.question)
    await audit.record("guardrail", principal, verdict.model_dump(), thread_id)
    if not verdict.ok:
        raise HTTPException(422, {"reasons": verdict.reasons})
    question = verdict.redacted_question
    if BEDROCK_GUARDRAIL.enabled:
        try:
            outcome = await BEDROCK_GUARDRAIL.apply(question, "INPUT")
        except Exception as exc:  # fail closed, and say why instead of a bare 500
            log.warning("input content filter unavailable: %s", exc)
            raise HTTPException(
                503, "The content filter could not be reached, so the question was not processed."
            ) from None
        if outcome.blocked:
            raise HTTPException(422, {"reasons": ["bedrock_guardrail"], "message": outcome.text})
    first = TurnEvent(
        type="guardrail",
        data={"stage": "input", "injection_suspected": verdict.injection_suspected, "redactions": verdict.redactions},
    )
    return _sse(service.stream_turn(principal, question, thread_id), first)


@router.post("/chat/{thread_id}/approve", dependencies=[Depends(rate_limited)])
async def chat_approve(thread_id: ChatThread, body: ApproveBody, principal: Caller) -> EventSourceResponse:
    try:
        await service._assert_owner(principal, thread_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    return _sse(service.approve(principal, thread_id, body.approved, body.note))


@router.get("/threads/{thread_id}/replay")
async def thread_replay(thread_id: ChatThread, principal: Caller) -> list[dict]:
    try:
        return await service.replay(principal, thread_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
