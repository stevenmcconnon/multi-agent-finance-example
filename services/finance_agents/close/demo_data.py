"""Which books the demo serves, to whom, and where they came from: `demo_source` (the books source every close tool
reads by default), `books_source` (the package's and report's `books_source` field), `label` and `listing` (the books
half of GET /close/periods; close/period_state.py adds where each close stands).

Only the `acme` organization has books, for three entities (`ENTITIES`: acme-us in demo_months.py, acme-retail in
demo_retail.py, acme-labs in demo_labs.py). Inside the stated range an entity's committed month wins; any other month
in the range is generated (generated_months.py); anything else is not found, exactly as another organization's request
is. It deliberately builds no month and runs no check.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, NamedTuple

from ..contracts import Principal
from . import demo_labs, demo_months, demo_retail
from . import generated_months as generated
from .books import Books
from .demo_months import Month

DEMO_ORG = "acme"


class Entity(NamedTuple):
    name: str  # the display name the entity list shows
    months: dict[str, Month]  # its committed months


ENTITIES: dict[str, Entity] = {  # in the order the entity list shows them
    m.ENTITY: Entity(m.NAME, m.CATALOGUE) for m in (demo_months, demo_retail, demo_labs)
}


def _served(principal: Principal, entity: str, period: str) -> str | None:
    """The kind of books the demo serves this caller for this entity and period (demo or generated), or None."""
    if principal.org_slug != DEMO_ORG or entity not in ENTITIES:
        return None
    return "demo" if period in ENTITIES[entity].months else "generated" if generated.in_range(period) else None


def demo_source(principal: Principal, entity: str, period: str) -> Books:
    """In production: the accounting system's API, scoped by the caller's tenant.
    In this demo: committed months for three invented entities plus seeded synthetic months, for the `acme` organization
        only, because the close must run offline and reproducibly."""
    kind = _served(principal, entity, period)
    if kind == "demo":
        return ENTITIES[entity].months[period].build()
    if kind == "generated":
        return generated.generate_books(entity, period, principal.org_slug)
    raise KeyError(f"{entity} {period}")


def books_source(principal: Principal, entity: str, period: str) -> dict[str, Any] | None:
    """Where `demo_source`'s books for this request come from; None when it serves none."""
    kind = _served(principal, entity, period)
    if kind == "demo":
        return {"kind": "demo", "seed": None, "note": ENTITIES[entity].months[period].note}
    if kind == "generated":
        seed = generated.seed_for(principal.org_slug, entity, period)
        items = ", ".join(i.replace("_", " ") for i in generated.planted_items(entity, period, principal.org_slug))
        note = f"Synthetic books generated from seed {seed}; planted: {items or 'nothing, a clean month'}."
        return {"kind": "generated", "seed": seed, "note": note}
    return None


def label(period: str) -> str:
    """The month's name and year, for example "August 2026" for 2026-08."""
    return dt.date(int(period[:4]), int(period[5:7]), 1).strftime("%B %Y")


def listing(principal: Principal) -> dict[str, Any]:
    """Each entity with its display name and committed months, oldest first, and the range any other month is
    generated in. Another organization gets no entity and no range."""
    if principal.org_slug != DEMO_ORG:
        return {"entities": [], "generate": None}
    return {
        "entities": [
            {
                "entity": entity,
                "name": e.name,
                "periods": [
                    {"period": p, "label": label(p), "source": "demo", "note": e.months[p].note}
                    for p in sorted(e.months)
                ],
            }
            for entity, e in ENTITIES.items()
        ],
        "generate": {"from": generated.FIRST_PERIOD, "to": generated.LAST_PERIOD},
    }
