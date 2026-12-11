"""Feature engineering and robust statistics for the attention scorer. Nothing else.

Owns the `Line` the scorer sees, the median / median-absolute-deviation (MAD) statistics fitted per account and
per vendor, and the seven features computed for each line. It deliberately does not fit or run a model (that is
`model.py`) and does not choose a history, a threshold for the controller, or any wording (`ranker.py`).
ADR 0013 is the decision record.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, timedelta

from ..books import ExpenseLine
from ..checks import months

APPROVAL_LIMIT_CENTS = 500_000  # $5,000.00; shortcut: one number for every entity, read the entity's approval matrix
NEAR_LIMIT_FRACTION = 0.95  # "just under" the limit: the top 5%
DUP_DAYS = 7
MIN_VENDOR_LINES = 5
MAD_FLOOR = 0.05  # log units: an account whose lines are all identical still needs a scale
FEATURES = ("z", "weekend", "near_limit", "new_vendor", "dup", "multi_month", "day")


@dataclass(frozen=True)
class Line:
    """One posted expense line, the unit the scorer sees."""

    account: str
    date: date
    amount_cents: int
    vendor: str | None = None
    service_months: int = 1

    @classmethod
    def from_expense(cls, x: ExpenseLine, vendors: Collection[str] = ()) -> Line:
        """shortcut: `ExpenseLine` has no vendor field, so the vendor is the longest name from the history that the
        memo contains (None if none does); read the vendor id from the accounting system when it supplies one."""
        n = months(x.service_start, x.service_end) if x.service_start and x.service_end else 1
        vendor = next((v for v in sorted(vendors, key=lambda v: (-len(v), v)) if v.lower() in x.memo.lower()), None)
        return cls(x.account, x.date, x.amount_cents, vendor, n)


# ---------- fitted statistics ----------
def robust(values: list[float]) -> tuple[float, float]:
    centre = statistics.median(values)
    return centre, max(1.4826 * statistics.median(abs(v - centre) for v in values), MAD_FLOOR)


@dataclass(frozen=True)
class Typical:
    centre: float  # median of ln(amount)
    scale: float
    median_cents: int
    of: str  # whose typical line this is: "this account's" or "Cloudhost's"


@dataclass(frozen=True)
class Month:
    centre: float  # the same, over the account's monthly totals
    scale: float
    median_cents: int
    count: int


def ln(cents: int) -> float:
    return math.log(max(abs(cents), 1))  # shortcut: a refund or credit is scored by its size, upgrade with a sign


def _typical(amounts: list[int], of: str) -> Typical:
    centre, scale = robust([ln(a) for a in amounts])
    return Typical(centre, scale, round(statistics.median(abs(a) for a in amounts)), of)


def stats(history: list[Line]) -> tuple[dict[tuple[str, str | None], Typical], dict[str, Month]]:
    """A typical line per account, and per (account, vendor) once a vendor has MIN_VENDOR_LINES: Cloudhost's regular
    $4,400.00 is not unusual for the software account, only for Cloudhost. And a typical month per account."""
    groups: dict[tuple[str, str | None], list[int]] = defaultdict(list)
    totals: dict[tuple[str, int, int], int] = defaultdict(int)
    for x in history:
        groups[x.account, None].append(x.amount_cents)
        if x.vendor:
            groups[x.account, x.vendor].append(x.amount_cents)
        totals[x.account, x.date.year, x.date.month] += x.amount_cents
    typical = {
        k: _typical(v, "this account's" if k[1] is None else f"{k[1]}'s")
        for k, v in groups.items()
        if k[1] is None or len(v) >= MIN_VENDOR_LINES
    }
    monthly: dict[str, Month] = {}
    for account in {a for a, _ in groups}:
        t = [v for (a, _, _), v in totals.items() if a == account]
        centre, scale = robust([ln(v) for v in t])
        monthly[account] = Month(centre, scale, round(statistics.median(abs(v) for v in t)), len(t))
    return typical, monthly


def typical_for(typical: dict[tuple[str, str | None], Typical], x: Line) -> Typical | None:
    return typical.get((x.account, x.vendor)) or typical.get((x.account, None))


@dataclass(frozen=True)
class Feat:
    z: float  # signed robust z of the log amount against the vendor's (else the account's) lines
    weekend: bool
    near_limit: bool
    new_vendor: bool
    dup: bool  # same account, vendor and amount as an earlier line within DUP_DAYS
    multi_month: bool  # the service period is longer than one month but it is expensed in one
    day: float  # day of the month, 0..1

    def vector(self, columns: tuple[str, ...]) -> list[float]:
        return [float(getattr(self, c)) for c in columns]


def featurise(
    lines: list[Line], typical: dict[tuple[str, str | None], Typical], prior: list[Line]
) -> list[Feat | None]:
    """Features in input order; None for an account with no history. `prior` is what was already posted: the
    vendors seen so far and the earlier lines a duplicate is looked for in. Lines are visited in date order."""
    vendors = {x.vendor for x in prior if x.vendor}
    recent: dict[tuple[str, str | None, int], list[date]] = defaultdict(list)
    for x in prior:
        recent[x.account, x.vendor, x.amount_cents].append(x.date)
    out: list[Feat | None] = [None] * len(lines)
    for i in sorted(range(len(lines)), key=lambda i: lines[i].date):
        x = lines[i]
        st = typical_for(typical, x)
        key = (x.account, x.vendor, x.amount_cents)
        if st:
            out[i] = Feat(
                z=(ln(x.amount_cents) - st.centre) / st.scale,
                weekend=x.date.weekday() >= 5,
                near_limit=NEAR_LIMIT_FRACTION * APPROVAL_LIMIT_CENTS <= x.amount_cents < APPROVAL_LIMIT_CENTS
                and x.amount_cents % 5_000 == 0,
                new_vendor=x.vendor is not None and x.vendor not in vendors,
                dup=any(timedelta(0) <= x.date - d <= timedelta(days=DUP_DAYS) for d in recent[key]),
                multi_month=x.service_months > 1,
                day=x.date.day / 31,
            )
        if x.vendor:
            vendors.add(x.vendor)
        recent[key].append(x.date)
    return out
