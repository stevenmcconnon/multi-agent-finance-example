"""Close memory: what a controller decided in earlier closes, kept per organization and entity, shown next time.

Memory informs and never decides: a pattern approved many times is a label, never a permission; money is approved by
a person each time (docs/adr/0015-memory-informs-never-decides.md).

Layout: `store.py` (the row, the port, the in-memory and Postgres adapters), `patterns.py` (cleaning, figure masking,
amount bands, the pattern), `service.py` (remember, recall, list, erase, permissions). This file re-exports the public
names so `memory.X` keeps working.
"""

from __future__ import annotations

from .patterns import WITHHELD, Pattern, clean, mask_figures, pattern_of
from .service import (
    APPROVAL,
    CONTROLLER_ROLE,
    EXPLANATION,
    KEEP,
    REJECTION,
    SHOWN,
    Decision,
    Explanation,
    decision_value,
    earlier_explanations,
    earlier_for_entry,
    forget,
    is_controller_decision,
    list_memory,
    remember,
)
from .store import InMemoryMemory, MemoryStore, PostgresMemory, Row, configure, current

__all__ = [
    "APPROVAL",
    "CONTROLLER_ROLE",
    "EXPLANATION",
    "KEEP",
    "REJECTION",
    "SHOWN",
    "WITHHELD",
    "Decision",
    "Explanation",
    "InMemoryMemory",
    "MemoryStore",
    "Pattern",
    "PostgresMemory",
    "Row",
    "clean",
    "configure",
    "current",
    "decision_value",
    "earlier_explanations",
    "earlier_for_entry",
    "forget",
    "is_controller_decision",
    "list_memory",
    "mask_figures",
    "pattern_of",
    "remember",
]
