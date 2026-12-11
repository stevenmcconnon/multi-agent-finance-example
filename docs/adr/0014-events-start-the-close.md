# Architecture decision record (ADR) 0014: a queue in front of Temporal starts the close from an event

Status: accepted · 2026-12

## Context

Today a person starts the month-end close (`close/cli.py`, or `close/workflow.py` `start`). The natural trigger is an
event: the bank feed and the payables cutoff for a period have landed ("books ready"). Events from other systems arrive
in bursts, can be sent twice, can be malformed or from a newer producer, and can name a user whose access was revoked
after the event was sent. The producer is a feed job that should hand off cheaply and durably and not wait for a close,
which reconciles, drafts and may call a model. ADR 0010 gives the close a Temporal workflow whose id is
`close-{org}-{entity}-{period}`; ADR 0003 kept Amazon Simple Queue Service (SQS) out of ingestion because those steps
had no need for it. Here the producer and the long-running work belong to different systems, which is what a queue is for.

## Decision

An SQS queue sits in front, Temporal stays behind. The queue absorbs bursts and gives the producer one cheap, durable
call (`events/envelope.py` `publish`). Temporal (or, in the demo, `service.start_close`) owns the long-running state.
`events/worker.py` is the only consumer.

- **The event** (`BooksReady`, schema version 1) holds ids only: event id, type, version, organization id, entity,
  period, occurred-at, requested-by user id. No token, no amount. Validation is strict, extra fields are rejected, and
  the version is read first, so a newer producer's message is named `unknown_schema_version` and not "malformed".
- **At least once, made safe.** The ack is the last step. Two keys make a repeat harmless: the event id (a processed
  ledger) and the natural key org+entity+period, which is the Temporal workflow id / graph thread id from
  `workflow_id`. Before starting, the worker reads the thread: a thread that exists means the period has its run, so a
  second event (a duplicate delivery or another producer) starts nothing. A crash between the start and the ack
  therefore ends as a duplicate on redelivery. The ledger exists so a redelivery after the period closed is still a
  duplicate and not a refusal.
- **Poison** (invalid envelope, unknown version) is never acked and never retried with a delay. The worker returns it
  at once and the queue's redrive policy moves it to the dead-letter queue (DLQ) after `maxReceiveCount` receives. This
  is what SQS does: a consumer cannot send to the DLQ, and a message cannot carry its reason there. The reason is
  therefore recorded where it happens (a metric label and a log line on every receive, the last one as
  `dead_lettered`) and never includes the payload. The cost is `maxReceiveCount - 1` quick wasted receives.
- **Transient failure** (`TransientError`, timeout, connection error) returns the message with exponential backoff
  through `ChangeMessageVisibility`, then lets the queue dead-letter it at the limit. An unexpected exception takes
  the same path under the reason `internal`: a bug must end in the DLQ and an alarm, never in a loop and never in a
  lost message.
- **Permanent business refusal** (unknown or revoked user, a role that may not start a close, a period already
  closed) is **acked and recorded, not dead-lettered**. A refusal is an answer: retrying cannot change it, the system
  worked, and a DLQ alarm should mean "engineering must look". If every viewer's mistaken request paged someone, the
  alarm would be ignored. The counter `close_events_total{outcome="refused",reason}` is the record; a rate of
  `unknown_principal` that suddenly rises is how a directory problem shows up. Permission is asked of the policy
  engine for the first tool the close calls, before the start, so a refused person leaves no thread behind (a thread
  from a refused start would be returned to the next, permitted caller as the period's run).
- **Ordering is not assumed**, so the queue is a standard queue, not first in, first out (FIFO). One workflow runs per
  period and the start is idempotent, so two events for the same period commute and two events for different periods
  are independent. FIFO would be needed if events for one period could change what the close must do (a "books
  amended" event that must be applied after "books ready"), or if the consumer were not idempotent. Then the message
  group id would be org+entity+period.
- **Identity is resolved at handling time** from the ids, the same lookup and demo shortcut as `close/workflow.py`
  `_principal`, so a user revoked while the message waited is refused.
- **Graceful shutdown.** On SIGTERM the message being handled is finished and acked; the rest of the received batch is
  returned with visibility 0, so another worker takes them now. A handler that runs past its timeout is cancelled and
  returned. The queue's visibility timeout is twice the handler timeout so a message is not delivered to a second
  worker while the first still holds it.
- **Redrive** is the queue's own message move task (`SqsQueue.redrive`, `events redrive`), run by a person after the
  cause is fixed, and reports how many messages it moved. A poison message redriven without a fix fails the same way
  and returns to the DLQ.
- **Trace context** is the W3C `traceparent` in the message attributes. The handler span links to the producer's span
  (a link, not a parent: the event may be handled long after it was sent) and the close's own `close.prepare` span is
  its child.

Observability: counters `close_events_received_total` and `close_events_total{outcome,reason}` (both label sets are
fixed lists, and a new value raises), and depth and oldest-age gauges for the in-memory queue (`events/metrics.py`).
Infrastructure: `infra/terraform/modules/queue`, with alarms on DLQ depth above zero and on the oldest message age.

    In production: the worker is a Fargate service whose role holds only the worker policy (receive, delete, change
    visibility); the producer's role only send. The start is a Temporal client call with the workflow id above (Temporal
    refuses a second start itself), the processed-event ledger is a conditional write in a table with a lifetime
    longer than the queue's retention, the principal comes from the identity provider, and the queue depth and age
    come from CloudWatch.
    In this demo: `MemoryQueue` with a fake clock, `service.start_close` called in process, a dict for the ledger,
    the seeded identities, and gauges set by the worker, because the demo must run with no AWS account, no Temporal
    server and no database. Only the AWS client calls of `SqsQueue` are tested, against a stubbed client; it has not
    been run against SQS, and the Terraform has been validated, never applied.

## Alternatives

- **The producer calls the close API directly.** One fewer moving part, but the producer waits on, and fails with, the
  close; a burst becomes a burst of close starts; and a close service outage loses the event unless the producer builds
  its own retry and dead-letter handling, which is this queue.
- **EventBridge straight to the workflow.** Good routing and fan-out, and it can target many services. It does not
  give the consumer pacing, visibility-timeout backoff or an inspectable dead-letter queue to redrive from. EventBridge
  could still sit in front of this queue to route "books ready" events from several producers; the consumer would not change.
- **Kafka.** Replay and ordering per key are strong, but a log does not fit "one message, one decision, retry or park
  it"; it brings a cluster to run and no per-message backoff. It would fit if many consumers needed to replay the same
  history of events, which is not a need here.

## Consequences

- Two layers of idempotency (queue and workflow) must stay aligned on one key; `workflow_id` is the single owner, and
  the worker imports it.
- `maxReceiveCount` is configured in Terraform and in the worker (`max_receives`, which labels the last attempt); a
  mismatch mislabels the metric but never loses a message. The worker's counters say "dead_lettered" on the last
  receive, one visibility step before the queue has moved the message.
- A person who starts a close by hand under another thread id is not seen as a duplicate. The thread id convention is
  the contract.
- With in-process starts and more than one worker, two workers can both see "no thread" for the same period and both
  start it. The Temporal start closes that window (one workflow id, one run); the in-process path is for the demo.
- Refusals are not written to `audit_events`: its kinds are a closed list (`authz/audit.py`). Adding an `event` kind
  is the follow-up that makes them queryable with the rest of the audit trail.
- Message retention (four days for the main queue, fourteen for the DLQ) bounds how long a missing worker can be
  survived and how long a dead-lettered event can wait for a fix.
