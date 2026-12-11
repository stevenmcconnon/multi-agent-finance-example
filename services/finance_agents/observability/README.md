# observability/

OpenTelemetry (OTel) traces and Prometheus metrics for the API; this is the in-app side of L1 Cloud / Platform.

## Files

| File | What it owns |
|---|---|
| `otel.py` | `setup_tracing()`: one tracer provider exporting to the OTel collector and to Phoenix, plus the LangGraph spans; once per process, never fails startup. Privacy is unconditional (the `private` argument is accepted and ignored): graph inputs and outputs are hidden and exception and status text is dropped on every span. `setup_otel(app)`: that, plus FastAPI instrumentation (health checks excluded) and `/metrics`. `expose_metrics(app)`, `get_tracer(name)`, `privacy_processor()`, `error_code()`. `record_tool_span()`: one TOOL span per guarded tool call, called by `harness/runner.py`; it never records the `memo`, `lines` or `source` arguments, and a failed call exports only a stable error code (for example `forbidden` or an exception type name), never the text after it. The full error stays in the audit row. |
| `metrics.py` | The month-end close counters and the approval-wait histogram on the default Prometheus registry, plus `model_tokens_total` and `model_calls_total`. |
| `usage.py` | `begin(use_case, principal, thread_id)` sets the run context once per run; `record_call()` (called by both gateways) writes the two counters, one LLM span and one `model.call` audit row; `cost_usd()`. |
| `langsmith_tracing.py` | `setup_langsmith(private=False)`: exports the LangSmith environment only when `LANGSMITH_TRACING=true` AND a key is set; `private=True` (the close) also sets `LANGSMITH_HIDE_INPUTS` and `LANGSMITH_HIDE_OUTPUTS`. `langsmith_config(use_case, thread_id, otel_trace_id)`: tags and metadata for a run's config. |
| `__init__.py` | Package marker. |

## How it is used

- `api/app.py` calls `setup_otel(app)` once at import, which calls `setup_tracing()`; the chat API is private too.
- The close entry points also call `setup_tracing(private=True)`: `a2a/app.py` and `mcp_server/http.py` in `build_app`, `close/cli.py` only with `--trace`, and a Temporal worker through `close/workflow.py` `tracing_interceptor()` (there is no worker file; the helper is what one needs).
- Every span is private, in every process (`tests/test_trace_privacy_api.py`): each graph node's input and output (the whole state: memos, amounts, the principal) is hidden and exception text and status text are stripped to the exception type, because LangGraph records the approval interrupt as an exception whose message is the whole package. A tool error is exported as a stable code only (`tests/test_runner_error_trace.py`). `setup_langsmith(private=True)` is separate: it sets LangSmith's own hide switches.
- `close/service.py` opens one root span per operation (`close.prepare`, `close.decide`) and increments the run counters once, when a run finishes. `close/presentation.py` increments the guardrail counter where it writes its audit row. `close/ledger.py` sends a `traceparent` header to the Go ledger.

The collector config is `infra/otel/collector.yaml`; the Amazon Web Services (AWS) sidecar is `infra/terraform/modules/observability`.

## The close

What a trace of one close looks like, the metric table and three starting alert rules are in [`docs/CLOSE.md`](../../../docs/CLOSE.md) section 11.

Not monitored: Temporal's own server and worker health, the ledger beyond its request log line (it has no spans or metrics of its own), and the audit table's write failures. Counters live in one process's memory and restart at zero; a scraper must sum across processes.

## Three ways to watch a run

| | OpenTelemetry (OTel) + Phoenix | LangSmith | LangGraph Studio |
|---|---|---|---|
| For | Production monitoring: one trace per request or close, metrics, alerts | Trace review and datasets: read a run, label it, save it to a dataset | Stepping through a graph, editing its state, resuming an interrupt |
| Status here | Verified live locally (`docs/CLOSE.md` section 11) | Opt-in; configured and unit-tested, never run | Verified: `make studio` listed both graphs and ran a close to an approved period through its local API |
| Where data goes | Your collector and Phoenix (localhost in this demo) | An external service, only with your key | Nowhere: a local server on `127.0.0.1:2024` (the browser UI is served from smith.langchain.com and calls that local address) |
| Turn on | `setup_tracing()` / `close run --trace` | `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` | `make studio` |

### LangSmith

In production: LangSmith is a workspace-level service with its own retention and access control; keys come from a secrets manager.
In this demo: tracing to LangSmith is off and was not run, because it sends traces to an external service and needs the owner's key.

`setup_langsmith()` must run before the first graph run, because the SDK caches the variables it reads. Studio calls it; the close entry points should call `setup_langsmith(private=True)` beside `setup_tracing(private=True)`. A shell that already exports `LANGSMITH_TRACING=true` is not overridden (the function only ever turns things on). Merge `langsmith_config("close", thread_id, trace_id)` into the graph config to tag a run with its use case, agent version and thread id, plus the OTel trace id when there is one, so the LangSmith run and the OTel trace in the close report can be matched. No organization or user id is attached.

### LangGraph Studio

`langgraph.json` at the repo root exposes two graphs from `finance_agents/studio.py`: `chat` and `close`. Both run offline on the fake model gateway; the close uses the in-process ledger. Install the optional extra and start the server:

    make studio      # uv run --extra studio langgraph dev --no-browser --port 2024, analytics off

Then open the Studio link it prints, or call `http://127.0.0.1:2024` with the LangGraph SDK.

SECURITY: Studio is a developer tool that runs a graph for whatever principal you type and does not check a token, so it bypasses the token door. Never expose the port. The tool door and the ledger still apply policy and separation of duties to the principal you typed; they cannot know it was invented. Memory is per server start: the in-process ledger and idempotency keys reset on restart, so run one close per start, or restart before repeating the same entity and period.

Close graph input (use the same `thread_id` as the Studio thread's label for your own sanity; it keys the ledger's idempotency):

    {"principal": {"user_id": "alice", "org_id": "00000000-0000-0000-0000-000000000001", "org_slug": "acme",
                   "groups": ["finance", "analysts"], "roles": ["analyst"]},
     "entity": "acme-us", "period": "2026-11", "thread_id": "studio-1"}

The run stops at the `approve` node with an interrupt holding the package (the entries to review). Resume it with this value:

    {"approved": ["<entry id>", "..."], "rejected": {}, "approver": {"user_id": "carol", "org_id": "00000000-0000-0000-0000-000000000001", "org_slug": "acme", "groups": [], "roles": ["admin"]}}

`approver` is Studio's own addition: the real entry points pass it beside the resume value (`close/service.py` `decide`), and Studio's resume box takes one value, so `studio.py` moves it into state. Resume as the preparer (`alice`) and the ledger refuses every post: the entries stay drafts and the period stays open.

Chat graph input is `{"principal": {...}, "question": "...", "thread_id": "..."}`. In this demo its tools are the calculator and ticket tools only, because search and facts need Postgres, so most filing questions abstain.

## Model usage and cost

Every model call is recorded once, in `usage.record_call`, by the gateway that made it. The use case (`chat` or `close`) is set once per run by `filing_assistant/service.py` and `close/service.py` through a context variable, so no signature carries it; a call made outside any run is recorded as `unknown`, never dropped.

| Where | What |
|---|---|
| Prometheus | `model_tokens_total{use_case,task,model,direction}` and `model_calls_total{use_case,task,model,outcome}`. Organization is not a label: one series per customer would grow without bound. |
| Trace | One span per call under the current span: `llm.model_name`, `llm.token_count.prompt`, `llm.token_count.completion`, `llm.token_count.total`, `usage.use_case`, `usage.task`, `usage.estimated`, and `usage.cost_usd` when priced. |
| Audit | One `model.call` row per call in `audit_events`, with the organization in its `org_id` column. The payload holds the same fields, never a prompt or a reply. |

Cost is tokens times the price in `MODEL_PRICE_USD_PER_MILLION_TOKENS` (JSON, dollars per million tokens, by model id). Unset means unset: the row has no `cost_usd`, never a zero. This repo does not hard-code prices it cannot verify; the operator fills them from the provider's current price sheet. Nothing reads these rows back yet (no `usage_summary`), because no caller needs one.

In production: prices from the provider's price sheet and a per-organization budget alarm on the sum of the audit rows.
In this demo: token counts are estimates offline (four characters a token, flagged `estimated`) and prices are unset, because no paid model is called.

## Rules that hold here

- Startup never fails here. A collector that is down only drops spans; each missing instrumentor logs a warning and the app keeps serving.
- `/metrics` and `/healthz` are excluded from metrics and from traces, so health checks do not bury the agent turns.
- Phoenix (http://localhost:6006) files traces under the project `multi-agent-finance`. The trace list focuses on API requests, agent turns, graph nodes, and guarded TOOL calls.
- SQL spans are intentionally disabled. Instrumenting every statement in a streamed turn produced separate top-level traces that buried the agent workflow without adding useful demo context.
- Tests set `OTEL_SDK_DISABLED=true` (`tests/conftest.py`); the close monitoring tests build their own provider (`tests/test_close_tracing.py`, `tests/test_close_metrics.py`).
- Metric labels are small fixed sets, never an entity, organization or thread id.
- Usage rows and labels carry no prompt or reply text (`tests/test_usage_telemetry.py`).

## Production vs this demo

In production: the collector sidecar fans out to X-Ray or Tempo and Phoenix; sampling is set there.
In this demo: both endpoints are localhost from docker compose and every span is exported, because the traffic is one developer.

In production: the close exports from every entry point, and its worker runs Temporal's tracing interceptor.
In this demo: `make close-demo` exports nothing and `uv run python -m finance_agents.close run --trace` does, because a demo that must run with the stack down cannot wait on a collector that is not there.

## Read next

- [`../../infra/README.md`](../../../infra/README.md).
