"""What every agent shares: the `Kind` label, the status/event dicts a node streams, and reading the principal from a
turn's state.

It deliberately holds no agent and no evidence formatting (filing_assistant/evidence.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, Protocol

from ...contracts import Principal

if TYPE_CHECKING:
    from ..graph import TurnState

Kind = Literal["deterministic", "model", "human"]


class _Named(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def kind(self) -> Kind: ...


def ev(type_: str, **data: Any) -> dict[str, Any]:
    return {"type": type_, "data": data}


def status(agent: _Named, node: str, message: str) -> dict[str, Any]:
    return ev("status", node=node, agent=agent.name, kind=agent.kind, message=message)


def principal_of(state: TurnState) -> Principal:
    return Principal(**state["principal"])
