"""Guard (deterministic): may this principal get an answer at all (graph node `policy`).

It owns the Cedar `answer` decision on the organization, failing closed. It deliberately never reads a header, a prompt
or the model gateway: identity is already a Principal when the graph runs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from ...harness import runner
from .plumbing import Kind, principal_of

if TYPE_CHECKING:
    from ..graph import TurnState


class Guard:
    """Deterministic: may this principal get an answer at all (Cedar `answer` on Org::<org>), fail closed.

    Identity is already a Principal by the time the graph runs: the API verified the token and resolved roles
    and groups before run_turn/stream_turn; the Guard never reads a header or a prompt."""

    name: ClassVar[str] = "Guard"
    kind: ClassVar[Kind] = "deterministic"

    async def decide(self, state: TurnState) -> dict[str, Any]:
        p = principal_of(state)
        d = await runner.authorizer().decide(p, "answer", f"Org::{p.org_id}", {"thread_id": state["thread_id"]})
        return d.model_dump(mode="json")
