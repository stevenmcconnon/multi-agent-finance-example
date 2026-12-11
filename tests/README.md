# tests/

Fast pytest tests for the backend; continuous integration (CI) runs them together with the suites under `evals/`. Most run offline: no network, no AWS, and no database. They also hold the architecture ratchet that keeps layers apart.

## Files

| File | What it proves |
|---|---|
| `conftest.py` | Offline fixtures: audit to a list, idempotency to a dict, fixed chunks. Disables OTel exporters. |
| `test_architecture.py` | Pure source checks: `boto3` only in its doors, agent never imports `psycopg`, every chunk/fact query carries `ACL_PREDICATE`, `/documents` reuses it, deterministic agents never touch the gateway. |
| `test_authz.py` | Cedar decisions (group ACL, user ACL, cross-org, tool roles), fail-closed cases, Verified Permissions mapping, group cache. |
| `test_identity_local.py`, `test_identity_cognito.py`, `test_identity_jwks.py` | JWT to `Principal`, split by what each proves: local token semantics; Cognito claim validation and the `HR_MODE=aws` boot guard; the signing-key cache (time to live, one refetch, rate limit). Shared keys, token builders and mode fixtures in `identity_helpers.py`. |
| `test_harness.py` | `run_tool` doors: Cedar, approval, idempotency, retry, breaker, budget, `specs_for`. |
| `test_gateway_offline.py`, `test_gateway_bedrock.py` | The offline stub (understanding, planning, extractive writing), and the Bedrock adapter with a stubbed client (tool use, default model ids, refusals, failures, fallbacks). Shared tool specs in `gateway_helpers.py`. |
| `test_gateway_anthropic.py` | The Anthropic API adapter with a stub client: text blocks only, model per route, refusal, failure, tool filtering, fallbacks. |
| `test_retrieval.py` | SQL invariants, RRF order, calculator, relevance floor, facts; two cases need Postgres. |
| `test_ingest_parse.py` | Chunker, HTML parse and section names from U.S. Securities and Exchange Commission (SEC) item headings. |
| `test_ingest_filings.py` | EDGAR discovery per ticker and form, the facts filter, access groups by form. |
| `test_ingest_jobs.py` | Idempotency key, dead letter after five failures, the `ingest` audit kind, embedding retries. Shared message in `ingest_helpers.py`. |
| `test_ingest_demo_corpus.py` | The pinned demo corpus, the `demo` command and its exit codes, the EDGAR User-Agent check. |
| `test_filing_routing.py`, `test_filing_approvals.py`, `test_filing_grounding.py`, `test_filing_ownership.py` | The whole LangGraph filing turn with `FakeGateway`, in-memory checkpointer and fixed chunks, split by what each proves: tool and fact routing, human approval, grounding and abstention, thread ownership and checkpoints. Shared wiring in `filing_helpers.py`. |
| `test_close_tools.py`, `test_close_lifecycle.py`, `test_close_reporting.py`, `test_close_checkpoints.py` | The month-end close, offline: books, checks and tools; the graph lifecycle (including resume after a crash); the report and number gate; checkpointer wiring. Shared wiring in `close_helpers.py`. |
| `test_close_tracing.py`, `test_close_metrics.py` | Close monitoring: one trace per operation with no sensitive text in any span; the Prometheus counters and the approval-wait histogram. Shared span exporter in `close_observability_helpers.py`. |
| `test_close_year_end_checks.py`, `_ledger.py`, `_workflow.py` | The year-end closing entry: pure arithmetic on trial balances, enforcement at the tool and ledger doors, and the two-run graph. Shared wiring in `close_year_end_helpers.py`. |
| `test_close_number_gate.py`, `test_close_entry_id.py` | The number gate (typed, signed figures and rise/fall words; its three limits pinned) and the entry id (every field the ledger treats as identity is hashed). |
| `test_close_versions.py`, `test_close_runlog.py` | Agent versions as cohorts (selection, assignment, clearance, pinning) and the run log (one redacted record per close). Shared wiring in `close_versions_helpers.py`. |
| `test_a2a.py` | The Agent-to-Agent server: authentication, scopes, ownership, bounded request models for every method, and the body limit. |
| `test_close_memory_cleaning.py`, `_store.py`, `_recall.py`, `_close.py` | Close memory: cleaning, the store contract, recall, and use inside a close. Shared wiring in `close_memory_helpers.py`. |
| `test_events_envelope_queue.py`, `test_events_sqs.py`, `test_events_worker.py` | Event intake for the close: envelope and queue, the Simple Queue Service adapter, the worker. Shared rig in `events_helpers.py`. |
| `test_api.py` | FastAPI `TestClient` over the real graph; identity and database stubbed. |
| `test_guardrails.py` | Input/output checks, personal-data redaction, Redis rate limits, Bedrock Guardrails adapters, and audit redaction. |
| `test_mcp.py` | Spawns the MCP server as a subprocess; skipped without a reachable database. |

## How to run

```sh
uv run --extra dev pytest tests -q            # no database needed; DB-backed cases skip themselves
make up && uv run --extra dev pytest tests -q # with Postgres on DATABASE_URL, the skipped cases run
uv run --extra dev pytest                     # tests/ and evals/ (the close and filing-assistant suites)
```

DB-backed tests skip unless `DATABASE_URL` answers (`test_retrieval.py`, `test_mcp.py`). `make test` runs `uv run --extra dev pytest` (pytest, ruff and mypy live in the `dev` extra); CI runs the same command against a Postgres service, so the DB-backed cases run there.

## Rules that hold here

- A convention becomes a test: `test_architecture.py` is how layer rules stay true.
- Tests never call AWS; inject a fake client (see `test_authz.py`, `test_gateway_bedrock.py`, `test_guardrails.py`).
- New retrieval query: add it to `sql.py` with the predicate, or the architecture test fails.

## Read next

- [`../evals/README.md`](../evals/README.md).
- [`../docs/SECURITY.md`](../docs/SECURITY.md), where each control maps to its test.
- [`../docs/GUARDRAILS.md`](../docs/GUARDRAILS.md), the complete control inventory.
