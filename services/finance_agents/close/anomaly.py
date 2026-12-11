"""Where to look first: a ranking of expense lines and account-months by how unusual they are. Nothing else.

This module never creates, changes or blocks an entry, a finding, a figure or a status. The fixed threshold in
`checks.flux` still decides what is flagged; a score only orders the controller's attention and lists a few lines
nobody flagged. Every number in a reason is computed here from the books and the entity's history, never written
by a language model. ADR 0013 is the decision record.

Two scorers behind one function (`fit`):
  baseline          pure Python: median / median absolute deviation (MAD) of the log amount, per account.
  isolation_forest  scikit-learn, optional (`uv sync --extra ml`), over the features below.
Which is the default is a measurement (`anomaly_synthetic.py`), not a preference. With the default selected and
scikit-learn missing, there is no score and a note saying so; the close runs the same.

In production: fit on the entity's own posted history (the general ledger, the last 24 months), refit each close.
In this demo: fit on SYNTHETIC history from a seeded generator, because there is one real month. Every figure
    here that comes from that history says so.

The model is never loaded from disk: a pickled model is code that runs when it is loaded. It is fitted at start-up
from the history, and `ScorerInfo.history_hash` names exactly what it was fitted on. Quantization or compression
is not applicable to a model this small (under a thousand rows, 200 shallow trees).
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ..config import settings
from . import versions
from .books import ExpenseLine
from .checks import months

VERSION = "1"
# It beat the baseline on every one of ten synthetic seeds (anomaly_synthetic.py; table in ADR 0013).
DEFAULT_SCORER = "isolation_forest"
WORTH_A_LOOK_N = 5  # the controller's budget: a short list, never a second review queue
MIN_HISTORY_LINES = 50
APPROVAL_LIMIT_CENTS = 500_000  # $5,000.00; shortcut: one number for every entity, read the entity's approval matrix
NEAR_LIMIT_FRACTION = 0.95  # "just under" the limit: the top 5%
DUP_DAYS = 7
Z_REASON = 3.0  # a line is called out as large or small at three robust standard deviations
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


def usd(cents: int) -> str:
    from .team import usd as team_usd  # late: team.py imports this module; the close has one money formatter

    return team_usd(cents)


# ---------- fitted statistics ----------
def _robust(values: list[float]) -> tuple[float, float]:
    centre = statistics.median(values)
    return centre, max(1.4826 * statistics.median(abs(v - centre) for v in values), MAD_FLOOR)


@dataclass(frozen=True)
class _Typical:
    centre: float  # median of ln(amount)
    scale: float
    median_cents: int
    of: str  # whose typical line this is: "this account's" or "Cloudhost's"


@dataclass(frozen=True)
class _Month:
    centre: float  # the same, over the account's monthly totals
    scale: float
    median_cents: int
    count: int


def _ln(cents: int) -> float:
    return math.log(max(abs(cents), 1))  # shortcut: a refund or credit is scored by its size, upgrade with a sign


def _typical(amounts: list[int], of: str) -> _Typical:
    centre, scale = _robust([_ln(a) for a in amounts])
    return _Typical(centre, scale, round(statistics.median(abs(a) for a in amounts)), of)


def _stats(history: list[Line]) -> tuple[dict[tuple[str, str | None], _Typical], dict[str, _Month]]:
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
    monthly: dict[str, _Month] = {}
    for account in {a for a, _ in groups}:
        t = [v for (a, _, _), v in totals.items() if a == account]
        centre, scale = _robust([_ln(v) for v in t])
        monthly[account] = _Month(centre, scale, round(statistics.median(abs(v) for v in t)), len(t))
    return typical, monthly


def _for(typical: dict[tuple[str, str | None], _Typical], x: Line) -> _Typical | None:
    return typical.get((x.account, x.vendor)) or typical.get((x.account, None))


@dataclass(frozen=True)
class _Feat:
    z: float  # signed robust z of the log amount against the vendor's (else the account's) lines
    weekend: bool
    near_limit: bool
    new_vendor: bool
    dup: bool  # same account, vendor and amount as an earlier line within DUP_DAYS
    multi_month: bool  # the service period is longer than one month but it is expensed in one
    day: float  # day of the month, 0..1

    def vector(self, columns: tuple[str, ...]) -> list[float]:
        return [float(getattr(self, c)) for c in columns]


def _featurise(
    lines: list[Line], typical: dict[tuple[str, str | None], _Typical], prior: list[Line]
) -> list[_Feat | None]:
    """Features in input order; None for an account with no history. `prior` is what was already posted: the
    vendors seen so far and the earlier lines a duplicate is looked for in. Lines are visited in date order."""
    vendors = {x.vendor for x in prior if x.vendor}
    recent: dict[tuple[str, str | None, int], list[date]] = defaultdict(list)
    for x in prior:
        recent[x.account, x.vendor, x.amount_cents].append(x.date)
    out: list[_Feat | None] = [None] * len(lines)
    for i in sorted(range(len(lines)), key=lambda i: lines[i].date):
        x = lines[i]
        st = _for(typical, x)
        key = (x.account, x.vendor, x.amount_cents)
        if st:
            out[i] = _Feat(
                z=(_ln(x.amount_cents) - st.centre) / st.scale,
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


# ---------- the answer ----------
@dataclass(frozen=True)
class ScorerInfo:
    """What a run needs to be reproduced: which scorer, which version, fitted on exactly which history."""

    name: str
    version: str
    history_lines: int
    history_hash: str
    history_source: str  # "synthetic: ..." or "ledger"


def _hash(history: list[Line]) -> str:
    rows = sorted([x.account, x.date.isoformat(), x.amount_cents, x.vendor or "", x.service_months] for x in history)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def _isolation_forest() -> Any:
    """The scikit-learn class, or None when the optional `ml` extra is not installed."""
    try:
        from sklearn.ensemble import IsolationForest
    except ImportError:
        return None
    return IsolationForest


class Model:
    def __init__(
        self, history: list[Line], scorer: str, source: str, columns: tuple[str, ...] = FEATURES, seed: int = 0
    ) -> None:
        self.history, self.scorer, self.columns = history, scorer, columns
        self.typical, self.monthly = _stats(history)
        self.vendors = {x.vendor for x in history if x.vendor}
        feats = _featurise(history, self.typical, [])
        self._forest: Any = None
        version = VERSION
        if scorer == "isolation_forest":
            forest_class = _isolation_forest()
            if forest_class is None:
                raise ImportError("scikit-learn is not installed (uv sync --extra ml)")
            import sklearn

            rows = [f.vector(columns) for f in feats if f]
            self._forest = forest_class(n_estimators=200, random_state=seed).fit(rows)
            version = f"{VERSION}+scikit-learn-{sklearn.__version__}"
        elif scorer != "baseline":
            raise ValueError(f"unknown scorer {scorer!r}")
        self.info = ScorerInfo(scorer, version, len(history), _hash(history), source)
        self._ref = sorted(self._raw([f for f in feats if f]))
        totals: dict[tuple[str, int, int], int] = defaultdict(int)
        for x in history:
            totals[x.account, x.date.year, x.date.month] += x.amount_cents
        self._month_ref = sorted(self._month_z(a, t) for (a, _, _), t in totals.items())

    def _month_z(self, account: str, total_cents: int) -> float:
        m = self.monthly[account]
        return abs(_ln(total_cents) - m.centre) / m.scale

    def line_of(self, x: ExpenseLine) -> Line:
        return Line.from_expense(x, self.vendors)

    def _raw(self, feats: list[_Feat]) -> list[float]:
        """The score of each row: |z| for the baseline, how easily the forest isolates the row for the forest."""
        if self._forest is None or not feats:
            return [abs(f.z) for f in feats]
        return [float(v) for v in -self._forest.score_samples([f.vector(self.columns) for f in feats])]

    def _reasons(self, x: Line, f: _Feat) -> list[str]:
        """Plain words from the features that are individually unusual, most telling first. The same words for both
        scorers. shortcut: for the forest these are the unusual inputs, not its own attribution of the score."""
        st, out = _for(self.typical, x), []
        assert st  # a feature row exists only for an account with a typical line
        ratio = max(abs(x.amount_cents), 1) / max(st.median_cents, 1)
        if f.z >= Z_REASON:
            out.append(f"{ratio:.1f}x {st.of} typical line ({usd(st.median_cents)})")
        elif f.z <= -Z_REASON:
            out.append(f"{1 / ratio:.1f}x smaller than {st.of} typical line ({usd(st.median_cents)})")
        if f.new_vendor and x.vendor:
            out.append(f"first payment to {x.vendor}")
        if f.dup:
            out.append(f"same amount to the same payee as another line within {DUP_DAYS} days")
        if f.multi_month:
            out.append(f"covers {x.service_months} months but is expensed in one")
        if f.near_limit:
            out.append(f"just under the {usd(APPROVAL_LIMIT_CENTS)} approval limit")
        if f.weekend:
            out.append(f"posted on a {x.date.strftime('%A')}")
        return out[:3]

    def lines(self, lines: list[Line], prior: list[Line] | None = None) -> list[dict[str, Any] | None]:
        """Raw score, percentile against the fitted history, and reasons, per line; None for an unknown account."""
        feats = _featurise(lines, self.typical, self.history if prior is None else prior)
        raws = iter(self._raw([f for f in feats if f]))
        out: list[dict[str, Any] | None] = []
        for x, f in zip(lines, feats, strict=True):
            if f is None:
                out.append(None)
                continue
            raw = next(raws)
            out.append(
                {
                    "score": round(raw, 3),
                    "percentile": 100 * bisect_right(self._ref, raw) // len(self._ref),
                    "reasons": self._reasons(x, f),
                }
            )
        return out

    def month(self, account: str, total_cents: int, detail: list[Line]) -> dict[str, Any] | None:
        """The account's month total against its own monthly history, plus the most unusual line inside it."""
        st = self.monthly.get(account)
        if st is None or total_cents == 0:
            return None
        ratio = abs(total_cents) / max(st.median_cents, 1)
        reasons = [
            f"{usd(abs(total_cents))} is {ratio:.1f}x this account's typical month "
            f"({usd(st.median_cents)}, median of {st.count} history months)"
        ]
        scored = [(s, x) for x, s in zip(detail, self.lines(detail), strict=True) if s and s["reasons"]]
        if scored:
            s, x = max(scored, key=lambda p: p[0]["score"])
            reasons.append(f"includes {usd(x.amount_cents)} posted {x.date}: {s['reasons'][0]}")
        raw = self._month_z(account, total_cents)
        return {
            "score": round(raw, 3),
            "percentile": 100 * bisect_right(self._month_ref, raw) // len(self._month_ref),
            "reasons": reasons,
        }


def fit(
    history: list[Line], scorer: str = DEFAULT_SCORER, source: str = "ledger", columns: tuple[str, ...] = FEATURES
) -> Model:
    return Model(history, scorer, source, columns)


# ---------- the close's hook ----------
HistorySource = Callable[[str, str], tuple[list[Line], str]]  # (entity, period) -> (lines before the period, source)


def _demo_history(entity: str, period: str) -> tuple[list[Line], str]:
    from .anomaly_synthetic import demo_history

    return demo_history(entity, period)


_history: HistorySource = _demo_history


def configure(history: HistorySource | None = None) -> None:
    """Tests and a real deployment inject the entity's ledger history here."""
    global _history
    _history = history or _demo_history
    _models.clear()


_models: dict[tuple[str, str, str], Model | str] = {}  # (entity, period, scorer) -> a fitted model or why not


@dataclass(frozen=True)
class Ranker:
    model: Model | None
    note: str = ""  # why there is no model, when there is none

    def line(self, x: ExpenseLine) -> dict[str, Any] | None:
        return self.model.lines([self.model.line_of(x)])[0] if self.model else None

    def variance(self, account: str, current_cents: int, detail: list[ExpenseLine]) -> dict[str, Any] | None:
        return self.model.month(account, current_cents, [self.model.line_of(x) for x in detail]) if self.model else None

    def worth_a_look(
        self, lines: list[ExpenseLine], exclude: set[tuple[str, date, int]], n: int = WORTH_A_LOOK_N
    ) -> dict[str, Any]:
        """Unflagged lines with something unusual about them, at most `n`, as a model's suggestion. The
        memo is left out on purpose: it is typed by outsiders, and the close guards it only where a model reads it."""
        base: dict[str, Any] = {
            "label": "A model's suggestion for where to look first. It changes no entry, figure or status.",
            "scorer": None,
            "note": self.note,
            "items": [],
        }
        if not self.model:
            return base
        rest = [x for x in lines if (x.account, x.date, x.amount_cents) not in exclude]
        scores = self.model.lines([self.model.line_of(x) for x in rest])
        ranked = sorted(((s, x) for x, s in zip(rest, scores, strict=True) if s and s["reasons"]), key=_by_score)
        items = [
            {"account": x.account, "date": str(x.date), "amount_cents": x.amount_cents, "attention": s}
            for s, x in ranked[:n]
        ]
        return {**base, "scorer": vars(self.model.info), "items": items}


def _by_score(pair: tuple[dict[str, Any], Any]) -> float:
    return -pair[0]["score"]


def ranker_for(entity: str, period: str) -> Ranker | None:
    """None when attention is switched off (`hr_attention_scorer` = off): the package then carries no attention at all.
    A Ranker with no model says why (no scikit-learn, too little history) and the close runs exactly the same."""
    # a set HR_ATTENTION_SCORER wins over the release's scorer (close/versions.py)
    name = settings.hr_attention_scorer or versions.scorer_override() or DEFAULT_SCORER
    if name == "off":
        return None
    key = (entity, period, name)
    if key not in _models:
        history, source = _history(entity, period)
        if len(history) < MIN_HISTORY_LINES:
            _models[key] = f"no score: {len(history)} history lines for {entity}, {MIN_HISTORY_LINES} are needed"
        else:
            try:
                _models[key] = fit(history, name, source)
            except ImportError:
                _models[key] = (
                    f"no score: {name} needs scikit-learn, which is not installed; `uv sync --extra ml`, or "
                    f"HR_ATTENTION_SCORER=baseline for the dependency-free scorer. The close is unaffected"
                )
            except ValueError as e:
                _models[key] = f"no score: {e}"
    found = _models[key]
    return Ranker(found) if isinstance(found, Model) else Ranker(None, found)


def by_attention(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Scored items first, highest score first; the rest keep their order. With no scores this is the identity."""
    scored = sorted((x for x in items if x.get("attention")), key=lambda x: -x["attention"]["score"])
    return scored + [x for x in items if not x.get("attention")]


def strip_attention(value: Any) -> Any:
    """The package without the model's suggestions: what must be identical with the scorer on, off or missing."""
    if isinstance(value, dict):
        return {k: strip_attention(v) for k, v in value.items() if k not in ("attention", "worth_a_look")}
    if isinstance(value, list):
        return [strip_attention(v) for v in value]
    return value
