"""Judge (model, role `verify`): checks every sentence of the draft against the evidence (graph node `verify`).

It owns the verification prompt and the fail-closed reading of its verdict. It deliberately writes no answer: an
unreadable verdict is `grounded=False`, never a pass.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from ...contracts import Citation, ModelRole, Verification
from ...gateway import format_evidence
from ...gateway.bedrock import extract_json
from ...interfaces import ModelGateway
from .plumbing import Kind

if TYPE_CHECKING:
    from ..graph import TurnState


class Judge:
    """Model (role `verify`, the second, cheaper model): checks every sentence of the draft against the evidence.
    An unreadable verdict is a failed verification, never a pass."""

    name: ClassVar[str] = "Judge"
    kind: ClassVar[Kind] = "model"
    SYSTEM = (
        "Check every sentence of ANSWER against EVIDENCE. Reply with JSON only: "
        '{"grounded": bool, "confidence": number 0..1, "unsupported_claims": [str]}'
    )

    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    async def verify(self, state: TurnState, items: list[tuple[str, Citation]]) -> tuple[Verification, int]:
        """Returns (verification, tokens used)."""
        prompt = f"ANSWER:\n{state['draft']}\n\nEVIDENCE:\n{format_evidence([t for t, _ in items])}"
        text, usage = await self.gateway.complete(
            ModelRole.verify,
            self.SYSTEM,
            [{"role": "user", "content": prompt}],
            max_tokens=400,
            json_schema=Verification.model_json_schema(),
        )
        try:
            parsed = extract_json(text)
            v = Verification(
                grounded=bool(parsed.get("grounded")),
                confidence=float(parsed.get("confidence", 0)),
                unsupported_claims=[str(c) for c in parsed.get("unsupported_claims", [])],
                verifier_model=usage.model,
            )
        except Exception as exc:
            v = Verification(
                grounded=False,
                confidence=0.0,
                unsupported_claims=[f"verifier output unreadable: {exc}"],
                verifier_model=usage.model,
            )
        return v, usage.input_tokens + usage.output_tokens
