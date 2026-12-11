"""The close team: one module per agent, each with `name`, `kind` and the one method its graph node calls.

  agent       kind           what it does                                                     graph node
  Reconciler  code           bank reconciliation and payables tie-out, one finding each       bank, subledger
  Analyst     model          prepaid reclasses and a written, cited reason for each variance  flux
  Preparer    code           one draft journal entry per finding that needs one               prepare
  Reviewer    code           checks the books after the drafts; unflagged lines worth a look  review
  Controller  human          approves or rejects each entry via interrupt()                   approve
  (YearEnd, close/year_end.py, is code too: the closing entry at a fiscal year-end, node year_end.)

Only the Analyst reaches the model gateway; the code agents never import it (tests/test_architecture.py pins this).
Every tool call goes through `harness.runner.run_tool` (policy, approval, idempotency, audit). The model writes
sentences about numbers; every number in them was computed by checks.py and reached the model as evidence.
"""

from .analyst import Analyst
from .controller import Controller
from .preparer import Preparer
from .reconciler import Reconciler
from .reviewer import Reviewer

__all__ = ["Analyst", "Controller", "Preparer", "Reconciler", "Reviewer"]
