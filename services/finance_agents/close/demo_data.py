"""Which books the demo serves, to whom, and where they came from: `demo_source` (the books source every close tool
reads by default), `books_source` (the package's and report's `books_source` field) and `listing` (GET /close/periods).

Only the `acme` organization's entity `acme-us` has books. Inside the stated range a committed month
(demo_months.py) wins; any other month in the range is generated (generated_months.py); anything else is not found,
exactly as another organization's request is. It deliberately builds no month and runs no check.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from ..contracts import Principal
from . import generated_months as generated
from .books import Books
from .demo_months import CATALOGUE, ENTITY

DEMO_ORG = "acme"
ENTITIES = (ENTITY,)


def _served(principal: Principal, entity: str, period: str) -> str | None:
    """The kind of books the demo serves this caller for this entity and period (demo or generated), or None."""
    if principal.org_slug != DEMO_ORG or entity not in ENTITIES:
        return None
    return "demo" if period in CATALOGUE else "generated" if generated.in_range(period) else None


def demo_source(principal: Principal, entity: str, period: str) -> Books:
    """In production: the accounting system's API, scoped by the caller's tenant.
    In this demo: committed months plus seeded synthetic months for the `acme` organization only, because the close must
        run offline and reproducibly."""
    kind = _served(principal, entity, period)
    if kind == "demo":
        return CATALOGUE[period].build()
    if kind == "generated":
        return generated.generate_books(entity, period, principal.org_slug)
    raise KeyError(f"{entity} {period}")


def books_source(principal: Principal, entity: str, period: str) -> dict[str, Any] | None:
    """Where `demo_source`'s books for this request come from; None when it serves none."""
    kind = _served(principal, entity, period)
    if kind == "demo":
        return {"kind": "demo", "seed": None, "note": CATALOGUE[period].note}
    if kind == "generated":
        seed = generated.seed_for(principal.org_slug, entity, period)
        items = ", ".join(i.replace("_", " ") for i in generated.planted_items(entity, period, principal.org_slug))
        note = f"Synthetic books generated from seed {seed}; planted: {items or 'nothing, a clean month'}."
        return {"kind": "generated", "seed": seed, "note": note}
    return None


def listing(principal: Principal) -> dict[str, Any]:
    """The committed months each entity may close, oldest first, and the range any other month is generated in."""
    if principal.org_slug != DEMO_ORG:
        return {"entities": [], "generate": None}
    periods = [
        {
            "period": p,
            "label": dt.date(int(p[:4]), int(p[5:7]), 1).strftime("%B %Y"),
            "source": "demo",
            "note": CATALOGUE[p].note,
        }
        for p in sorted(CATALOGUE)
    ]
    return {
        "entities": [{"entity": e, "periods": periods} for e in ENTITIES],
        "generate": {"from": generated.FIRST_PERIOD, "to": generated.LAST_PERIOD},
    }
