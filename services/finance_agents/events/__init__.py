"""Event intake for the month-end close: a queue in front of the close, a worker that starts it.

  envelope.py  the "books ready for period" event (versioned, strict) and the producer's `publish`
  queue.py     the `Queue` port and `MemoryQueue` (visibility timeout, receive count, redrive to a dead-letter queue)
  sqs.py       `SqsQueue`, the Amazon Simple Queue Service (SQS) adapter over boto3
  worker.py    `Worker.handle(message)`: idempotent start, poison, transient and refusal paths, graceful stop
  metrics.py   Prometheus counters and gauges for the intake
  cli.py       `python -m finance_agents.events demo | serve | redrive`

Decision record: docs/adr/0014-events-start-the-close.md.
"""
