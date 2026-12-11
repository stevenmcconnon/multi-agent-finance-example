"""Preparer (deterministic): one draft journal entry per finding that needs one (graph node `prepare`).

It owns proposing entries through `propose_journal_entry` and sorting what comes back into drafts, history already
posted, and refusals. It deliberately cannot approve or post anything, and never imports the model gateway.
"""

from __future__ import annotations

from typing import Any, ClassVar

from ...harness.registry import ToolRegistry
from .. import memory
from ..presentation import Finding, Kind
from .plumbing import _args, _call, _principal


class Preparer:
    name: ClassVar[str] = "Preparer"
    kind: ClassVar[Kind] = "deterministic"

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    async def draft(self, state: dict[str, Any]) -> dict[str, Any]:
        """Drafts go to `entries` for approval; an entry an earlier run already posted comes back from the ledger as
        posted (its id is a hash of its content) and goes to `posted_earlier`, history that is never approved again."""
        entries: list[dict[str, Any]] = []
        posted_earlier: list[dict[str, Any]] = []
        refused: list[dict[str, Any]] = []
        for f in (x for x in state["findings"] if x["treatment"] == "entry"):
            res = await _call(
                self.registry, _principal(state), state, "propose_journal_entry", {**_args(state), **f["entry"]}
            )
            if res.ok and res.output["status"] == "posted":
                posted_earlier.append(res.output)
            elif res.ok:
                earlier = await memory.earlier_for_entry(
                    _principal(state).org_id, state["entity"], state["period"], memory.pattern_of(res.output, f)
                )
                entries.append({**res.output, **({"from_earlier_closes": earlier} if earlier else {})})
            else:
                refused.append(
                    Finding(
                        id=f"entry_refused:{f['id']}",
                        kind="entry_refused",
                        treatment="human",
                        level="confirm",
                        amount_cents=f["amount_cents"],
                        summary=f"The entry for '{f['id']}' was refused ({res.error}); a person must handle it.",
                        evidence={"source": "propose_journal_entry", "finding": f["id"]},
                    ).model_dump(mode="json")
                )
        entries.sort(key=lambda e: e["source"])
        posted_earlier.sort(key=lambda e: e["source"])
        return {
            "entries": entries,
            "posted_earlier": posted_earlier,
            "findings": refused,
        }
