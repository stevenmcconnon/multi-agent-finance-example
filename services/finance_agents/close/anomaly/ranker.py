"""The close-specific ranking: which history, which scorer, what the controller sees. Nothing else.

Owns configuration (`configure`, the history hook, the cache of fitted models), the `Ranker` that turns a model
into the "Worth a look" list and per-line attention, and the helpers that order or strip that attention. It
deliberately does not compute features or scores (`features.py`, `model.py`), and it never creates, changes or
blocks an entry, a finding, a figure or a status: a ranking only orders the controller's attention.

In production: fit on the entity's own posted history (the general ledger, the last 24 months), refit each close.
In this demo: fit on SYNTHETIC history from a seeded generator (`synthetic.py`), because there is one real month.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from ...config import settings
from .. import versions
from ..books import ExpenseLine
from .features import Line
from .model import DEFAULT_SCORER, Model, fit

WORTH_A_LOOK_N = 5  # the controller's budget: a short list, never a second review queue
MIN_HISTORY_LINES = 50


HistorySource = Callable[[str, str], tuple[list[Line], str]]  # (entity, period) -> (lines before the period, source)


def _demo_history(entity: str, period: str) -> tuple[list[Line], str]:
    from .synthetic import demo_history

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
