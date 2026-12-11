# Architecture decision record (ADR) 0010: Temporal owns the close calendar; LangGraph owns reasoning inside one step

Status: accepted · 2026-12

## Context

The month-end close (`close/graph.py`, `close/service.py`) reconciles, drafts and reviews entries, then stops at an approval
interrupt until a controller decides. Real approvals take hours or days. During that wait, nobody may be
answering, a worker may restart, the approver's role may change, and a person has to be told. The graph
answers none of those questions: it is a function of its state, run in one process.

## Decision

Temporal owns the calendar; LangGraph owns the thinking. `MonthEndCloseWorkflow` (`close/workflow.py`) runs
three activities and holds no logic about accounting:

- `prepare` calls `service.start_close` and returns at the interrupt (or at a terminal `blocked`, `failed`, `closed`).
- The workflow waits for an `approve` signal with a timeout (default three days). On timeout it runs `escalate`
  and keeps waiting; after a bounded number of escalations (default two) it finishes `expired`.
- `decide` calls `service.decide` as the approver. The workflow history holds user and organization ids only; each
  activity rebuilds the `Principal` when it runs, so a role revoked during the wait is refused at approval time and
  the approval stays pending for someone else. A `status` query reports the stage.

The workflow id is `close-{org}-{entity}-{period}` and doubles as the graph thread id, so Temporal refuses a second
start for the same period. Retries are safe because entry ids are content hashes and the ledger returns an
already posted entry unchanged. The approver still cannot be the preparer, and must be an admin of the organization: `service.decide` refuses both
before the graph resumes (ADR 0018) and the ledger refuses the preparer's post again. The refusal does not consume the
approval, so the workflow records the stage `approval_refused` and keeps waiting for a permitted approver.

    In production: Temporal on Fargate or Temporal Cloud, principals from the identity provider, and the graph
    checkpointed in Postgres (`AsyncPostgresSaver`) so any worker can run `decide` days after `prepare`.
    In this demo: a Temporal dev server or time-skipping test server, seeded identities, and the graph's in-process
    MemorySaver, because the close must run with the database down. Prepare and decide share one worker process.

## Alternatives

- **LangGraph checkpointer alone.** It persists the interrupt, but nothing wakes up. A timer, an escalation, a
  signal from a webhook and a policy for an activity that fails on Tuesday are all code someone must host and
  schedule. Temporal already provides these, and ADR 0003 already runs it.
- **A cron job that scans for stale approvals.** Works for one deadline; it spreads state across a table and a
  schedule, with no history of what was escalated and when.
- **Temporal for everything, without LangGraph.** Model-driven steps need a graph's parallel specialists, reducers
  and in-step interrupt; a workflow function is the wrong place for them, and workflow code must stay deterministic.

## Consequences

- Two state stores to reason about: Temporal history (what happened, when) and the graph checkpoint (what the
  reviewer sees). The workflow id as thread id ties them together.
- The graph must be resumable by any worker, so the checkpointer must be shared before this runs on more than one
  process.
- Escalation here is a log line; wiring a pager is separate work.
- A finished run, including `blocked` and `open`, keeps its id: a second attempt for that period needs a new run
  suffix or an operator decision. Only a failed run may restart under the same id.
