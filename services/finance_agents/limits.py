"""The size and shape limits on what a client may send, in one place: the identifier pattern, the bounded decision
and note types the close route and the Agent-to-Agent (A2A) endpoint share, and the request-body cap.

It owns the numbers and the cap middleware. It deliberately decides nothing about a close or a filing thread: the
routes that import these types do, and a request that breaks a limit is refused before anything is resumed or stored.

In production: the same limits again at the edge (an Application Load Balancer or Web Application Firewall (WAF)
rule), so an oversized body never reaches a task.
In this demo: the application enforces them alone, because the local stack has no edge in front of it.
(shortcut: one body cap for every route; give a route that must take a larger upload its own limit.)
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field
from starlette.types import ASGIApp, Message, Receive, Scope, Send

ID_PATTERN = r"^[A-Za-z0-9_-]+$"  # entities, thread ids, task ids
MAX_ID = 64
MAX_ENTRY_ID = 80
MAX_DECISIONS = 100  # entries approved, or rejected, in one decision
MAX_NOTE = 500  # a rejection reason or an approval note
MAX_BODY_BYTES = 64 * 1024  # every route takes JSON; none takes an upload

Identifier = Annotated[str, Field(min_length=1, max_length=MAX_ID, pattern=ID_PATTERN)]
EntryId = Annotated[str, Field(max_length=MAX_ENTRY_ID)]
Note = Annotated[str, Field(min_length=1, max_length=MAX_NOTE)]


class BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    """413 when the request body is over `limit` bytes: by `Content-Length` before any byte is read, and by a running
    count while reading, so a chunked body without a length cannot get past it.

    One request:
      1. a declared `Content-Length` over the limit, or not a number, is refused before the application is called and
         before a byte of body is read;
      2. otherwise the application gets a `receive` that counts bytes as it hands them over (a chunked body has no
         length to check up front, and a client may declare a small one and send more);
      3. the chunk that takes the count over the limit writes the 413 from inside that wrapper and raises
         `BodyTooLarge`, because a framework reading the body would turn the exception into a 400 before this class
         could answer; `send` is then muted so the application's own response cannot follow the 413 on the wire.
    If the application had already started its response, the 413 is not written (the status is on the wire) and the
    exception ends the request.

    Tests: the chunked-body path (no `Content-Length`, so the running count must catch it) is exercised by
    `tests/test_api.py::test_an_oversized_body_is_413_declared_or_streamed` (the `/chat` route) and
    `tests/test_a2a.py::test_an_oversized_body_is_413_before_it_is_parsed` (the `/a2a/rpc` route, which then
    checks the waiting task is untouched)."""

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_BYTES) -> None:
        self.app, self.limit = app, limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        if not declared.isdigit() or int(declared) > self.limit:  # a malformed length is refused like an oversized one
            return await self._refuse(send)
        seen, started, refused = 0, False, False

        async def counted() -> Message:
            nonlocal seen, refused
            message = await receive()
            seen += len(message.get("body", b"")) if message["type"] == "http.request" else 0
            if seen > self.limit:
                if not started:  # answer here: a framework reading the body would turn the exception into a 400
                    refused = True
                    await self._refuse(send)
                raise BodyTooLarge
            return message

        async def watched(message: Message) -> None:
            nonlocal started
            if refused:  # the 413 is on the wire; drop whatever the application says next
                return
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, counted, watched)
        except BodyTooLarge:
            if not refused:
                raise

    @staticmethod
    async def _refuse(send: Send) -> None:
        body = b'{"detail":"request body too large"}'
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": 413, "headers": headers})
        await send({"type": "http.response.body", "body": body})
