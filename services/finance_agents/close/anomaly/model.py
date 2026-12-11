"""Fitting and inference for the attention scorer. Nothing else.

Owns the two scorers behind one `fit`: the pure-Python median / MAD `baseline` and the scikit-learn
`isolation_forest` (optional `ml` extra, import guarded in `_isolation_forest`), the `ScorerInfo` that makes a run
reproducible, and the plain-word reasons. It deliberately does not build features (`features.py`), pick which history
to fit on, or decide who sees a ranking (`ranker.py`). The model is never loaded from disk: a pickled model is code
that runs when it is loaded, so it is fitted at start-up from the history and `ScorerInfo.history_hash` names it.
"""

from __future__ import annotations

import hashlib
import json
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from ..books import ExpenseLine
from ..presentation import usd  # the close has one money formatter
from .features import (
    APPROVAL_LIMIT_CENTS,
    DUP_DAYS,
    FEATURES,
    Feat,
    Line,
    featurise,
    ln,
    stats,
    typical_for,
)

VERSION = "1"
# It beat the baseline on every one of ten synthetic seeds (synthetic.py; table in ADR 0013).
DEFAULT_SCORER = "isolation_forest"
Z_REASON = 3.0  # a line is called out as large or small at three robust standard deviations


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
        self.typical, self.monthly = stats(history)
        self.vendors = {x.vendor for x in history if x.vendor}
        feats = featurise(history, self.typical, [])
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
        return abs(ln(total_cents) - m.centre) / m.scale

    def line_of(self, x: ExpenseLine) -> Line:
        return Line.from_expense(x, self.vendors)

    def _raw(self, feats: list[Feat]) -> list[float]:
        """The score of each row: |z| for the baseline, how easily the forest isolates the row for the forest."""
        if self._forest is None or not feats:
            return [abs(f.z) for f in feats]
        return [float(v) for v in -self._forest.score_samples([f.vector(self.columns) for f in feats])]

    def _reasons(self, x: Line, f: Feat) -> list[str]:
        """Plain words from the features that are individually unusual, most telling first. The same words for both
        scorers. shortcut: for the forest these are the unusual inputs, not its own attribution of the score."""
        st, out = typical_for(self.typical, x), []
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
        feats = featurise(lines, self.typical, self.history if prior is None else prior)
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
