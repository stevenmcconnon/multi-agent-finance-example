"""The input and output models of the close's tools, and the table that says which tool uses which. Nothing else.

| tool                   | input model     | output model    | risk  | stores |
|------------------------|-----------------|-----------------|-------|--------|
| bank_reconciliation    | PeriodInput     | BankRec         | read  | no     |
| subledger_tieout       | PeriodInput     | TieOut          | read  | no     |
| flux_analysis          | PeriodInput     | FluxOutput      | read  | no     |
| score_anomalies        | ScoreInput      | ScoreOutput     | read  | no     |
| propose_journal_entry  | ProposeInput    | JournalEntry    | read  | yes    |
| post_journal_entry     | EntryInput      | JournalEntry    | money | no     |
| close_period           | PeriodInput     | ClosedOutput    | write | no     |
| search_documents       | (harness tool)  | (harness tool)  | read  | no     |

`BankRec`, `TieOut` and `JournalEntry` live in `checks.py` because the arithmetic owns its own result shapes. This
file deliberately holds no behaviour (that is `tools.py`) and its classes carry no docstrings: a pydantic docstring
becomes the schema's description, and the schemas are pinned by hash in mcp_server/tools.lock.json.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from . import anomaly
from . import books as books_mod
from .books import ExpenseLine
from .checks import JournalLine, PrepaidCandidate, Variance


class PeriodInput(BaseModel):
    entity: str = Field(min_length=1)
    period: str = Field(pattern=books_mod.PERIOD_PATTERN)


class FluxOutput(BaseModel):
    variances: list[Variance]
    detail: dict[str, list[ExpenseLine]]  # the expense lines of each flagged account
    prepaid_candidates: list[PrepaidCandidate]


class ScoreInput(PeriodInput):
    top_n: int = Field(default=anomaly.WORTH_A_LOOK_N, ge=1, le=20)  # how many unflagged lines to list


class ScorerOut(BaseModel):
    name: str
    version: str
    history_lines: int
    history_hash: str  # names exactly what the model was fitted on
    history_source: str  # "synthetic: ..." in the demo


class ScoredItem(BaseModel):
    kind: Literal["variance", "line"]
    account: str
    date: date | None  # a variance is a month, so it has no day
    amount_cents: int  # the line, or the account's month total for a variance
    score: float
    percentile: int  # against the fitted history
    reasons: list[str]


class ScoreOutput(BaseModel):
    label: str
    scorer: ScorerOut | None  # None: no score was made, and `note` says why
    note: str
    items: list[ScoredItem]


class ProposeInput(PeriodInput):
    memo: str = Field(min_length=1, max_length=300)
    source: str = Field(min_length=1, max_length=200)
    lines: list[JournalLine] = Field(min_length=2)


class EntryInput(BaseModel):
    entry_id: str = Field(min_length=1)


class ClosedOutput(BaseModel):
    entity: str
    period: str
    status: str
