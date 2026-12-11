"""Controller (human): approves or rejects each drafted entry through a LangGraph `interrupt()` (graph node `approve`).

It owns suspending the run with the approval package. It deliberately decides nothing: the resume value comes from
`service.decide`, which has already checked who may decide.
"""

from __future__ import annotations

from typing import Any, ClassVar

from langgraph.types import interrupt

from ..presentation import Kind


class Controller:
    name: ClassVar[str] = "Controller"
    kind: ClassVar[Kind] = "human"

    def ask(self, package: dict[str, Any]) -> dict[str, Any]:
        """Suspends the run. The resume value is {"approved": [entry ids], "rejected": {entry id: note}}."""
        return interrupt(package)
