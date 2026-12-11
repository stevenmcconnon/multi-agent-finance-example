# docs/adr/

Architecture decision records (ADRs): one short file per decision, with context, the decision and its consequences. Nineteen records, all accepted as of 2026-12.

## Files

| Record | Decision |
|---|---|
| [`0001-pgvector-over-opensearch.md`](0001-pgvector-over-opensearch.md) | One Postgres holds the vector index, the keyword index, facts, ACLs and the control plane, so the permission filter is one SQL predicate. |
| [`0002-cedar-for-authorization.md`](0002-cedar-for-authorization.md) | Policies are Cedar, run in process locally and by Verified Permissions on AWS, over one entity mapping. |
| [`0003-temporal-owns-ingestion-durability.md`](0003-temporal-owns-ingestion-durability.md) | Temporal owns retries, backoff and at-most-once start for ingestion; no queue service in the path. |
| [`0004-edgar-as-the-corpus.md`](0004-edgar-as-the-corpus.md) | The corpus is SEC EDGAR filings with item ACLs simulated by form type. |
| [`0005-512-dim-embeddings.md`](0005-512-dim-embeddings.md) | Both embedders produce 512 dimensions, so one column and one index serve both. |
| [`0006-no-langchain-retrieval-abstractions.md`](0006-no-langchain-retrieval-abstractions.md) | LangGraph for the turn only; retrieval, embedding, rerank and model calls are our own small adapters. |
| [`0007-pkce-not-implicit.md`](0007-pkce-not-implicit.md) | Cognito authorization code with PKCE; the implicit flow is never used. |
| [`0008-model-driven-tool-selection.md`](0008-model-driven-tool-selection.md) | The model selects tools through Converse tool use; the harness enforces. |
| [`0009-rerank-relevance-floor.md`](0009-rerank-relevance-floor.md) | Chunks below the reranker's score floor are dropped; no evidence means abstain. |
| [`0010-temporal-owns-the-close-calendar.md`](0010-temporal-owns-the-close-calendar.md) | Temporal owns the close's multi-day approval wait, escalation and retries; LangGraph owns reasoning inside one step. |
| [`0011-mcp-oauth-resource-server.md`](0011-mcp-oauth-resource-server.md) | The Model Context Protocol (MCP) server over HTTP is an OAuth 2.1 resource server only: audience-bound tokens, a scope per tool. |
| [`0012-tool-contracts-are-pinned.md`](0012-tool-contracts-are-pinned.md) | Tool contracts are pinned by a reviewed lock file and a description lint, servers fail closed, and tool results are treated as data. |
| [`0013-ml-ranks-attention-never-numbers.md`](0013-ml-ranks-attention-never-numbers.md) | A small statistical scorer ranks where the controller looks first; it produces attention scores only, never an accounting amount, an entry or a status. |
| [`0015-memory-informs-never-decides.md`](0015-memory-informs-never-decides.md) | Close memory is keyed, organization-scoped and carries provenance; it shows earlier decisions as evidence and labels and never changes an entry, a figure, a finding or the need for approval. |
| [`0014-events-start-the-close.md`](0014-events-start-the-close.md) | A Simple Queue Service (SQS) queue with a dead-letter queue sits in front of Temporal and starts the close from a "books ready" event: idempotent start, poison dead-lettered, refusals acked, no ordering assumed. |
| [`0016-versions-ship-as-cohorts-and-replay-gates-them.md`](0016-versions-ship-as-cohorts-and-replay-gates-them.md) | Agent versions that cannot change accounting ship to a share of organization-entity pairs behind a kill switch, after a scenario gate and a replay of logged runs; a rollback rule recommends and a person acts. |
| [`0017-the-close-reads-policy-through-the-same-retrieval.md`](0017-the-close-reads-policy-through-the-same-retrieval.md) | The close finds the finance policies with the same hybrid, access-controlled, reranked retrieval as the chat path (database adapter), with the keyword adapter kept for offline runs; retrieval quality is measured by a labelled test. |
| [`0018-deciding-a-close-is-its-own-permission.md`](0018-deciding-a-close-is-its-own-permission.md) | Deciding a close package is its own Cedar action (admin, same organization); the service also refuses the package's preparer and a malformed decision before the approval resumes, so a refusal leaves the close waiting. |
| [`0019-demo-books-are-committed-months-plus-seeded-synthetic-months.md`](0019-demo-books-are-committed-months-plus-seeded-synthetic-months.md) | The demo books are five committed months for one entity plus synthetic months for 2025-01 to 2027-12, seeded from a hash so the same month always gives the same books; November is unchanged and a generated month never contains a blocker. Amended 2026-12-11: three entities, one committed month that blocks, and a seeded history checked against the ledger. |

## How it is used

Read the record before changing the thing it governs. To change a decision, add a new numbered record that supersedes the old one.

## Rules that hold here

- Number records in order and never renumber; do not edit an accepted record's decision.
- Each record names the code that implements it, so it can be checked.
- Use the `In production:` and `In this demo:` form where the demo differs.

## Read next

- [`../ARCHITECTURE.md`](../ARCHITECTURE.md).
- [`../TOUR.md`](../TOUR.md).
