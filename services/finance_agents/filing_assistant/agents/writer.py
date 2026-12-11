"""Writer (model, role `generate`): a draft from the numbered evidence only (graph node `generate`).

It owns the writing prompt and the regeneration hint. It deliberately sees nothing but the evidence it is handed and
checks nothing: the Judge verifies the draft.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from ...contracts import Citation, ModelRole
from ...gateway import ABSTAIN_TEXT, format_evidence
from ...interfaces import ModelGateway
from .plumbing import Kind

if TYPE_CHECKING:
    from ..graph import TurnState


class Writer:
    """Model (role `generate`): a draft from the numbered evidence only, every sentence cited by index."""

    name: ClassVar[str] = "Writer"
    kind: ClassVar[Kind] = "model"
    SYSTEM = (
        "Answer the question using ONLY the numbered evidence. Cite every sentence with its evidence index "
        f"like [1]. If the evidence does not answer the question, reply exactly: {ABSTAIN_TEXT}"
    )

    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    async def draft(self, state: TurnState, items: list[tuple[str, Citation]]) -> tuple[str, int]:
        """Returns (draft text, tokens used). The caller guarantees `items` is non-empty."""
        system = self.SYSTEM
        unsupported = (state.get("verification") or {}).get("unsupported_claims") or []
        if unsupported:
            system += "\nYour previous draft made claims the evidence does not support; drop them: " + " | ".join(
                unsupported
            )
        prompt = f"QUESTION: {state['question']}\n\nEVIDENCE:\n{format_evidence([t for t, _ in items])}"
        text, usage = await self.gateway.complete(ModelRole.generate, system, [{"role": "user", "content": prompt}])
        return text, usage.input_tokens + usage.output_tokens
