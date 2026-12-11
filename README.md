# Multi-Agent RAG Finance Assistant

A production-shaped reference architecture for **multi-agent artificial intelligence (AI)** and
**retrieval-augmented generation (RAG)**: specialized AI agents research company documents, enforce
document-level permissions, cite their evidence, and require human approval before taking action.

[![ci](https://github.com/stevenmcconnon/multi-agent-finance-example/actions/workflows/ci.yml/badge.svg)](https://github.com/stevenmcconnon/multi-agent-finance-example/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg)](pyproject.toml)
[![terraform](https://img.shields.io/badge/terraform-1.6-7B42BC.svg)](infra/terraform)

Built as an **agentic AI architect and engineer portfolio project**, the repository demonstrates how to
move from a generative AI and large language model (LLM) prototype to an enterprise-ready design. It
combines multi-agent orchestration, permission-aware RAG, LLM guardrails, human-in-the-loop approval, Model Context Protocol
(MCP) tools, evaluation, observability, and Amazon Web Services (AWS) infrastructure in one runnable system.

![An annotated multi-agent RAG turn showing the user question, policy guard, authorized retrieval, writing, and verification](docs/diagrams/multi-agent-rag-turn-annotated.png)

The annotated turn shows the core architecture in the running product: the **Guard** authorizes the
request, the **Researcher** retrieves only permitted evidence, the **Writer** drafts from that evidence,
and the **Judge** verifies the answer before delivery.

## Agentic AI architecture highlights

- **Multi-agent system:** a Supervisor coordinates Guard, Planner, Researcher, Writer, Judge, and human
  Approver roles through a checkpointed LangGraph state machine.
- **Permission-aware RAG pipeline:** a Postgres and pgvector vector database combines semantic search,
  keyword search, and reranking while applying access control before evidence enters the LLM context window.
- **Agent tools, tool calling, and MCP:** every tool call uses the same policy-enforced runner whether it
  comes from the web application, the agent graph, or a Model Context Protocol client.
- **LLM safety and guardrails:** deterministic identity, authorization, tool policy, budgets,
  idempotency, and citation checks bound the non-deterministic model steps.
- **Human-in-the-loop agent workflow:** write actions pause for explicit approval and can execute
  only once after resumption.
- **LLMOps and AI observability:** audit events, OpenTelemetry traces, graph checkpoints, adversarial
  evaluations, and citation-quality tests make agent behavior inspectable.
- **Enterprise AI security and governance:** fail-closed authorization, prompt-injection tests,
  permission-leak evaluations, audit trails, and explicit demo limitations make trust boundaries visible.
- **Cloud architecture:** Docker supports the local development stack, while Terraform describes an AWS
  deployment using Bedrock, Cognito, Verified Permissions, Fargate, and managed data services.

## What the demo does

The application answers questions over real Apple and Microsoft filings from the U.S. Securities and
Exchange Commission (SEC). Those public filings stand in for a private company document library.

A user can:

- ask a finance or risk question in plain English;
- receive an answer tied to the exact source passages or financial facts;
- see the agent team plan, research, write, and verify the response;
- compare the same question under different document permissions;
- approve or deny a proposed write action; and
- replay the full decision trail after the turn completes.

The important result is not simply “chat with documents.” It is a controlled multi-agent RAG system in
which an unauthorized passage never reaches the LLM, financial numbers come from structured facts, and an
AI agent cannot execute a write by itself.

### The five-minute walkthrough

| Step | Try this | What it demonstrates |
|---|---|---|
| 1 | Sign in as **alice** (you land on Home) and ask about Apple’s supply-chain risks | A grounded answer with source citations; turn on **Engineering view** and **View trace** for the agent timeline |
| 2 | Re-ask the same question as **bob** (Engineering view) | The system abstains when the user cannot access relevant documents |
| 3 | Ask for Apple revenue | A number is retrieved from structured filing data rather than generated from model memory |
| 4 | Sign in as **carol** and create a review ticket | The run pauses until a human approves or denies the action |
| 5 | Open **Documents**, and the replay page from a trace (Engineering view) | Every step is checkpointed, and document visibility is enforced on the server |

See [the complete demo script](docs/DEMO.md) for the prompts, screenshots, and narration.

## Filing assistant and close assistant

The repository holds two assistants on one harness. Read this table first so the folder names make sense.

| Filing assistant | Close assistant |
|---|---|
| **Does:** answers a question about United States Securities and Exchange Commission (SEC) filings, with citations, from documents the signed-in person may read; abstains otherwise. | **Does:** closes one entity's books for one month: reconciles, drafts adjusting journal entries, explains what moved, and waits for a second person to decide. |
| **Code:** `services/finance_agents/filing_assistant/` (graph and agents); the web chat, replay and documents pages; routes `/chat`, `/threads` and `/documents`. | **Code:** `services/finance_agents/close/` (books, checks, tool contracts, tools, `agents/`, graph, service, reporting, ledger); web page `/close`; routes `/close`. |
| **Model use:** the Planner, Writer and Judge call the model. | **Model use:** only the Analyst calls the model, to write the reason an account moved; every figure is computed by code. |
| **Human step:** the Approver approves or denies a write tool such as `create_ticket`. | **Human step:** a different admin of the same organization decides the entries; that is its own permission (decision record 0018 in `docs/adr/`). |

They share:

- the tool door, `harness/runner.py` `run_tool` (policy check, approval gate, idempotency, audit row);
- authorization (`authz/`, Cedar policies in `db/policies/`) and identity (`harness/identity.py`);
- the model gateway (`gateway/`), which routes each task to a model tier or refuses it;
- observability (`observability/`: OpenTelemetry traces with private payloads, metrics, usage rows);
- the guardrails (`guardrails/`: input checks and redaction) and the Analyst's reuse of the filing assistant's `Writer`,
  `Judge` and citation mapping.

They do not share: the graph, its state and its checkpoint; the data (filings in Postgres against pinned demo books);
how a number is produced (the fact store and calculator tool against `close/checks.py`); the approval rule (the person
who asks approves their own filing-assistant ticket, but never decides their own close package); or the ledger, which only the close uses.

## Month-end close

A second slice applies the same harness to an accounting close. A LangGraph team reconciles one entity's bank
and payables, drafts the adjusting journal entries, explains what moved, and stops for a second person before
anything posts. Two rules hold: the model never originates a number, and the preparer cannot approve. The model may
repeat figures that code computed as evidence; code withholds an explanation with a figure, a sign or a rise or fall
that evidence lacks. Code does not catch a number spelled out in words, a true figure put on the wrong account or
period, or a direction word outside its list: a second model checks those, and it is a model, not a proof
([docs/CLOSE.md](docs/CLOSE.md), "The two rules").

```
make close-demo      # runs offline: alice prepares, carol approves, the period closes
uv run python -m finance_agents.close periods                # the months there are books for
uv run python -m finance_agents.close run --period 2026-12   # another month; December runs twice for year-end
```

| Piece | Where |
|---|---|
| Deterministic checks, tools, agents, graph and service (Python) | `services/finance_agents/close/` |
| Ledger service that enforces separation of duties and the year-end closing rule (Go) | `services/ledger-go/` |
| Reconciliation engine held to the Python answer (Rust) | `services/recon-rs/` |
| Multi-day approval wait and escalation (Temporal) | `services/finance_agents/close/workflow.py` |
| Open Authorization (OAuth) 2.1 tool server, agent-to-agent endpoint, LangChain adapter | `mcp_server/http.py`, `a2a/`, `harness/langchain_tools.py` |
| Scenario months with answer keys, adversarial and permission cases, and a regression gate | `evals/close/`, `evals/gate.py`, `make eval-gate` |
| Five committed demo months (August to December 2026, one entity) and synthetic months from 2025-01 to 2027-12 made on demand from a fixed seed, so the same month always gives the same books | `close/demo_months.py`, `close/generated_months.py`, `close/demo_data.py` |
| Controller's approval screen (Ledger Desk): month rail, close document, next-step rail, Engineering view drawer, plain-words hints on every control | `apps/web/src/pages/ClosePage.tsx`, `apps/web/src/components/close/`, `apps/web/src/lib/hints.ts` |
| Tracing, close metrics, model usage per organization | `services/finance_agents/observability/` |
| Pinned tool contracts, model routing table | `mcp_server/lock.py`, `gateway/routes.py` |
| Anomaly ranking model, callable as a tool (attention scores only: never an amount, an entry or a status) | `services/finance_agents/close/anomaly/` |
| Policy search through the hybrid, access-controlled retrieval; year-end closing entry as a second approval | `close/policies.py`, `close/year_end.py` |
| Memory of the controller's earlier decisions (informs, never decides) | `close/memory/` |
| Event-driven start with a dead-letter queue and redrive (`make events-demo`) | `services/finance_agents/events/` |
| Versions released as cohorts, replay of logged runs (`make replay`, `make cohort-report`) | `close/versions.py`, `evals/close/replay.py` |
| LangGraph Studio (`make studio`) and opt-in LangSmith tracing | `langgraph.json`, `observability/` |

Start with the [month-end close tour](docs/CLOSE.md).

## How the multi-agent system works

A Supervisor orchestrates six specialized agent roles. Deterministic code owns permissions, tool
execution, and routing; LLM agents handle interpretation and language; a person owns approval. This
separation makes the multi-agent workflow easier to test, audit, and evolve than a single unconstrained
agent with direct access to data and tools.

| Role | Type | Responsibility |
|---|---|---|
| **Supervisor** | Deterministic | Routes the turn, checkpoints each stage, and chooses answer or abstention |
| **Guard** | Deterministic | Applies authorization policy to the already-verified identity; fails closed |
| **Planner** | Model | Interprets the question and selects from the tools the user is allowed to call |
| **Researcher** | Deterministic | Retrieves authorized passages or structured financial facts |
| **Approver** | Human | Approves or denies write actions |
| **Writer** | Model | Drafts an answer using only the retrieved evidence |
| **Judge** | Model | Checks the draft against that evidence before it is returned |

![Color-coded multi-agent RAG architecture showing the Supervisor, specialized agents, knowledge layer, guarded tools, model gateway, and human approval](docs/diagrams/multi-agent-rag-architecture.svg)

Teal components are deterministic controls, purple components are model-driven agents, and amber marks the
human approval boundary. LangGraph orchestrates the interactive agent turn. A separate Temporal workflow
handles document ingestion, where long-running retries and resumable jobs matter more than conversational
state. The default quickstart runs the same ingestion steps inline; `docker compose --profile temporal up -d`
runs them as Temporal workflows.

## System design at a glance

The system follows one request through seven layers:

- **L7 Experience:** a React web application, streaming FastAPI interface, and Model Context Protocol server.
- **L6 Orchestration:** the LangGraph Supervisor coordinates the multi-agent workflow and stores checkpoints.
- **L5 AI Harness:** one guarded agent-tool runner applies policy, approval, timeouts, retries,
  budgets, and idempotency; turn-boundary checks redact personal data, tag injection patterns, check output,
  and rate-limit each principal.
- **L4 Knowledge / Retrieval:** pgvector semantic search, keyword retrieval, reranking, and structured facts
  share a database-level permission filter.
- **L3 Models:** one LLM gateway selects local deterministic behavior or Amazon Bedrock foundation models.
- **L2 Data / Pipelines:** an ingestion workflow parses filings into searchable passages and structured
  financial facts.
- **L1 Cloud / Platform:** Docker runs the local stack; Terraform describes the Amazon Web Services deployment.

![The seven system layers and their local and cloud implementations](docs/diagrams/stack.svg)

Three design choices carry most of the project’s value:

- **Permission filtering happens before retrieval results reach a model.** The same database predicate
  protects semantic search, keyword search, structured facts, and the Documents page.
- **Model judgment is bounded by deterministic controls.** A model may rank authorized evidence or choose
  an allowed tool; it cannot grant permissions, bypass approval, or execute a tool directly.
- **Every important step is inspectable.** Policy decisions, retrievals, tool calls, approvals, answers,
  traces, and graph checkpoints all leave evidence for debugging or audit.

For the request-level code path, read the [guided code tour](docs/TOUR.md). For component boundaries and
adapter choices, read the [architecture guide](docs/ARCHITECTURE.md).

## Repository guide

| Path | What it contains |
|---|---|
| [`apps/web/`](apps/web/) | React user interface (Ledger Desk): sign-in personas, Home, Ask, the close screen, approval cards, documents, and replay |
| [`services/finance_agents/filing_assistant/`](services/finance_agents/filing_assistant/) | Supervisor graph, agent roles, state, checkpoints, and approval interrupts |
| [`services/finance_agents/harness/`](services/finance_agents/harness/) | Identity, tool registry, guarded tool runner, budgets, retries, and idempotency |
| [`services/finance_agents/guardrails/`](services/finance_agents/guardrails/) | Input/output checks, personal-data redaction, per-user rate limiting, and Bedrock Guardrails |
| [`services/finance_agents/retrieval/`](services/finance_agents/retrieval/) | Permission-filtered semantic, keyword, and structured-fact retrieval |
| [`services/finance_agents/authz/`](services/finance_agents/authz/) | Cedar policy adapters, group resolution, and audit records |
| [`services/finance_agents/gateway/`](services/finance_agents/gateway/) | The single gateway for local and Amazon Bedrock model backends |
| [`services/finance_agents/ingest/`](services/finance_agents/ingest/) | SEC filing discovery, parsing, chunking, fact extraction, and Temporal workflows |
| [`services/finance_agents/api/`](services/finance_agents/api/) | FastAPI routes and server-sent event streaming |
| [`services/finance_agents/mcp_server/`](services/finance_agents/mcp_server/) | The same guarded tools exposed through the Model Context Protocol |
| [`db/`](db/) | Postgres schema, seed data, document permissions, and Cedar policies |
| [`evals/`](evals/) | `rag/`: permission-leak, citation-quality and optional model-quality evaluations; `close/`: close scenarios, permissions, replay and cohorts; `gate.py`: the regression gate |
| [`tests/`](tests/) | Unit, integration, and architecture tests across the system |
| [`infra/`](infra/) | Docker support, observability configuration, and Terraform modules |
| [`docs/`](docs/) | Architecture, security, demo, decisions, diagrams, and dated review records |
| [`scripts/`](scripts/) | Repeatable teardown and operational helpers |

Each major folder has a short README explaining its boundary and pointing to the relevant code.

## Run it locally

The default local path costs $0 and does not call Amazon Web Services. It uses a deterministic model
gateway so the complete control flow can be tested without credentials.

### Prerequisites

- Docker with Docker Compose
- an email address for the SEC request header
- `uv` and `pnpm`, only for `make test` and `make lint`

The SEC’s Electronic Data Gathering, Analysis, and Retrieval system (EDGAR) requires automated clients to
identify themselves with an application name and contact email.

### Start the stack

```sh
cp .env.example .env
# Set EDGAR_USER_AGENT in .env, for example:
# EDGAR_USER_AGENT=multi-agent-finance-example you@example.com

make up
make ingest
```

`make ingest` loads a pinned set of five filings (two annual reports, three current reports) and warms the
models. Open [http://localhost:3000](http://localhost:3000). The first start downloads the required
container images; the local embedding and reranking models download on the first ingest.

Useful commands:

```sh
make logs    # follow service logs
make test    # run the test and evaluation suites
make test-ledger-months  # start the Go ledger and close the demo months through it (needs Go, port 8090 free)
make lint    # install locked web dependencies, then run formatting, lint, and type checks
make down    # stop the local stack
```

The local stack includes the web app, API, Postgres with vector search, Valkey, Temporal, an OpenTelemetry
collector, and Phoenix tracing. See [the port list](docs/CONTRACTS.md#ports) if a local port is already in
use; set `WEB_PORT` to move the web app.

## Production-shaped, with explicit demo shortcuts

This repository implements production boundaries, but it does not claim production scale. Where the demo
takes a lower-cost path, the tradeoff is stated explicitly. The cloud paths (Bedrock models and Guardrails,
Cognito sign-in, the Temporal worker, and the Terraform) are validated or unit-tested with stubs and have not
been run live.

> In production: company documents and their real permissions come from a system such as SharePoint.
>
> In this demo: public SEC filings receive simulated document permissions, because the corpus is free,
> versioned, and contains both narrative text and structured financial facts.

> In production: Amazon Verified Permissions evaluates Cedar policies as a managed service.
>
> In this demo: Cedar is evaluated in process, because local policy checks cost nothing and use the same
> policies and entity mapping.

> In production: Amazon Bedrock language, embedding, and reranking models handle model work.
>
> In this demo: deterministic language behavior and local embedding and reranking models are the defaults,
> because the quickstart must run offline without cloud credentials; `make up-bedrock` uses Claude locally.

> In production: the Terraform-managed Bedrock Guardrail filters every model call and both ends of a turn,
> alongside load-balancer and web-application-firewall limits.
>
> In this demo: deterministic input/output checks and the Redis per-principal limit still run, but managed
> content classification is off, because the local stack makes no AWS calls.

> In production: each person signs in through a real identity provider and approvals may be routed to an
> enterprise workflow.
>
> In this demo: seeded personas and an in-app approval card make permission and approval behavior easy to
> inspect on one laptop.

More detail on the layer boundaries and interchangeable adapters is in the
[architecture guide](docs/ARCHITECTURE.md).

## Tests and evaluation

```sh
uv run --extra dev pytest
```

The automated checks cover:

- identity and authorization failures;
- malformed input, prompt-injection tagging, personal-data redaction, rate limiting, and output checks;
- permission filtering for passages and financial facts;
- grounded answers, abstention, and citation ownership;
- human approval and exactly-once write behavior;
- thread ownership, replay, and API boundaries;
- adversarial attempts to leak forbidden document identifiers; and
- architecture rules, including the requirement that protected queries carry the permission predicate.

Optional Ragas and DeepEval runners measure answer and retrieval quality against a live model backend. See
[the evaluation guide](evals/README.md) for datasets, commands, and limitations.

## Technology

Python 3.11 · FastAPI · LangGraph · Temporal · Postgres · pgvector · Cedar · React · TypeScript · Amazon
Bedrock · Amazon Cognito · Amazon Verified Permissions · OpenTelemetry · Phoenix · Terraform · Docker

## Documentation

- [Demo script](docs/DEMO.md) — what to click, say, and observe
- [Code tour](docs/TOUR.md) — one request from token verification to stored checkpoint
- [Month-end close tour](docs/CLOSE.md) — the close slice in run order: checks, tools, team, ledger, approval
- [Discovery write-up](docs/DISCOVERY.md) — how the close was scoped, rolled out and measured
- [Architecture](docs/ARCHITECTURE.md) — layers, interfaces, data stores, and production tradeoffs
- [Security](docs/SECURITY.md) — trust boundaries, threats, and controls
- [Guardrails](docs/GUARDRAILS.md) — every control mapped to its owner, test, and local/cloud behavior
- [Architecture decisions](docs/adr/README.md) — why the major implementation choices were made
- [Documentation index](docs/README.md) — all guides and dated review records

## License

[MIT](LICENSE)
