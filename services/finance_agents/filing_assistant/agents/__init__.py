"""The filing assistant's team: one module per agent, each with `name`, `kind` and the one method its graph node calls.

  agent       kind           what it does                                                     graph node
  Guard       code           Cedar `answer` decision on the organization, fail closed        policy
  Planner     model          understands the question and picks the tools                     understand, plan
  Researcher  code           runs the planned calls through run_tool, collects the evidence   act
  Approver    human          approves or denies a write or money tool via interrupt()         act (inside)
  Writer      model          a grounded draft from the numbered evidence only                 generate
  Judge       model          verifies every sentence of the draft (second model role)         verify

Only the Planner, Writer and Judge reach the model gateway; the Guard and Researcher never import it
(tests/test_architecture.py pins this). Every tool call goes through `harness.runner.run_tool` (policy, approval,
idempotency, audit). The graph (filing_assistant/graph.py) only routes between them.
"""

from .approver import Approver
from .guard import Guard
from .judge import Judge
from .planner import Planner
from .researcher import Researcher
from .writer import Writer

__all__ = ["Approver", "Guard", "Judge", "Planner", "Researcher", "Writer"]
