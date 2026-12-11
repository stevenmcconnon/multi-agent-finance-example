"""Where to look first: a ranking of expense lines and account-months by how unusual they are. Nothing else.

This module never creates, changes or blocks an entry, a finding, a figure or a status. The fixed threshold in
`checks.flux` still decides what is flagged; a score only orders the controller's attention and lists a few lines
nobody flagged. Every number in a reason is computed here from the books and the entity's history, never written
by a language model. ADR 0013 is the decision record.

Two scorers behind one function (`fit`):
  baseline          pure Python: median / median absolute deviation (MAD) of the log amount, per account.
  isolation_forest  scikit-learn, optional (`uv sync --extra ml`), over the features below.
Which is the default is a measurement (`synthetic.py`), not a preference. With the default selected and
scikit-learn missing, there is no score and a note saying so; the close runs the same.

In production: fit on the entity's own posted history (the general ledger, the last 24 months), refit each close.
In this demo: fit on SYNTHETIC history from a seeded generator, because there is one real month. Every figure
    here that comes from that history says so.

The model is never loaded from disk: a pickled model is code that runs when it is loaded. It is fitted at start-up
from the history, and `ScorerInfo.history_hash` names exactly what it was fitted on. Quantization or compression
is not applicable to a model this small (under a thousand rows, 200 shallow trees).

Layout: `features.py` (lines, robust statistics, features), `model.py` (the two scorers, fit and inference),
`ranker.py` (configuration, history hook, the close's "Worth a look" ranking), `synthetic.py` (seeded demo history
and the measurement behind the default). This file re-exports the public names so `anomaly.X` keeps working.
"""

from __future__ import annotations

from ..presentation import usd  # noqa: F401  (re-exported: `anomaly.usd` predates the package)
from .features import APPROVAL_LIMIT_CENTS, FEATURES, Line
from .model import DEFAULT_SCORER, VERSION, Model, ScorerInfo, fit
from .ranker import (
    WORTH_A_LOOK_N,
    HistorySource,
    Ranker,
    by_attention,
    configure,
    ranker_for,
    strip_attention,
)

__all__ = [
    "APPROVAL_LIMIT_CENTS",
    "DEFAULT_SCORER",
    "FEATURES",
    "VERSION",
    "WORTH_A_LOOK_N",
    "HistorySource",
    "Line",
    "Model",
    "Ranker",
    "ScorerInfo",
    "by_attention",
    "configure",
    "fit",
    "ranker_for",
    "strip_attention",
    "usd",
]
