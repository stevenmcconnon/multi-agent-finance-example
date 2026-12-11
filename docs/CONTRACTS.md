# Cross-layer contracts (pinned before parallel build)

Types: `services/finance_agents/contracts.py`. Ports: `interfaces.py`. Settings: `config.py` (env names in `.env.example`).

## Agent entry points (`finance_agents.filing_assistant.service`)
- `async def run_turn(principal: Principal, question: str, thread_id: str) -> Answer` (a turn suspended at the approval interrupt returns `reason: "approval_pending"`)
- `async def stream_turn(principal: Principal, question: str, thread_id: str) -> AsyncIterator[TurnEvent]`
- `async def approve(principal: Principal, thread_id: str, approved: bool, note: str | None) -> AsyncIterator[TurnEvent]` resumes a human in the loop (HITL) interrupt; with none pending it yields `error {code: "nothing_pending"}`
- `async def replay(principal: Principal, thread_id: str) -> list[dict]` checkpoints oldest→newest: `{checkpoint_id, step, node, state_summary, at}`
- All four raise `PermissionError` when the thread belongs to another principal (the API answers 403).

## Hypertext Transfer Protocol (HTTP) and application programming interface (API) routes (FastAPI: the app is `finance_agents.api.app`, the routes are `api/routes/`) — all routes except /healthz, /metrics, /config, /auth/dev-token need `Authorization: Bearer <jwt>`
- `GET /healthz` → `{ok, db, redis}`; HTTP 503 when `ok` is false (Postgres or Redis down)
- `GET /metrics` Prometheus
- `GET /config` → which models and auth mode this deployment runs (shape in "Demo-hardening decisions" below)
- `POST /auth/dev-token {user: "alice"|"bob"|"carol"}` → `{token}` ONLY when HR_JWT_MODE=local; 404 otherwise; 400 for an unknown dev user
- `GET /me` → Principal
- `POST /chat {question, thread_id?}` → server-sent events (SSE) stream of `TurnEvent` (`event: <type>`, `data: <json>`); first event `guardrail`, last event `answer` or `hitl` or `error`. 403 when `thread_id` belongs to another principal; 422 `{"detail": {"reasons": [...]}}` when the input guardrail refuses the question (`too_long`, `control_characters`, `empty_after_redaction`, `bedrock_guardrail`; the last adds `message`), and FastAPI's own 422 for a malformed body; 429 with `Retry-After` past the rate limit
- `POST /chat/{thread_id}/approve {approved: bool, note?}` → SSE stream (resumes); 403 on another principal's thread, 429 past the rate limit
- `GET /threads/{thread_id}/replay` → replay list; 403 on another principal's thread
- `GET /documents?limit=` → documents the caller may read (id, title, uri, version, metadata)
- `GET /close/periods` → `{entities: [{entity, name, periods: [{period, label, source, note, state, thread_id, prepared_by, decided_by}]}], generate: {from, to} | null}`: the months the caller can close and where each stands. `entities` are, in order, `acme-us` ("Acme US"), `acme-retail` ("Acme Retail") and `acme-labs` ("Acme Labs"); `name` is the display name. `periods` are oldest first: every committed month (`source` `"demo"`) and every generated month somebody in the organization has run that still has a close standing (`source` `"generated"`, `note` the synthetic-books note with its seed). `period` is `YYYY-MM`, `label` for example "August 2026", `note` one plain line. `state` is `"not_started" | "awaiting_approval" | "open" | "closed"`: the latest close of that entity and month that did not fail, as `GET /close/{thread_id}` reports it (`open` covers an ended-open close, a blocked one and one stopped mid-run); `thread_id` is that close's id (open it with `GET /close/{thread_id}`), `prepared_by` and `decided_by` are user ids, each null when there is none. A close whose entries the ledger no longer holds (the in-memory ledger restarted) is stale and lists as `not_started` with all three null (rule: `close/period_state.py`, docs/CLOSE.md section 1). `generate` is the range any other month is generated in, today `{"from": "2025-01", "to": "2027-12"}`. Another organization gets `{"entities": [], "generate": null}` and never a thread id; no token is 401. It is declared before `/close/{thread_id}`. Owners `close/demo_data.py` `listing` (books) and `close/period_state.py` `listing` (states).
- `POST /close {entity, period}` → starts a month-end close and returns `{status, thread_id, package?, report?, trace_id?}`; `GET /close/{thread_id}` → the same shape; an unknown thread and another organization's thread are both 404 with one body. The package (`package`) and the final report (`report`) carry `books_source: {kind: "demo" | "generated", seed: string | null, note: string}` when the demo's own books source served the month: `seed` is null for a committed month and the 16-character hexadecimal seed for a generated one. An entity or month with no books (out of range, another entity, another organization) is not a 404: the close ends `failed` with `books_not_found` in `report.reason` and no `books_source`. The field is absent when an injected books source served the month, and the web client treats it as optional. The report also carries `decided_by` (the user id of the person who decided the package, or null when nobody has: a run that failed, was blocked or still waits), and each row of `report.entries` that the decision rejected carries `rejection_note`, the note typed with the rejection, redacted like every other note a person types (`[redacted-<kind>]` for an e-mail address, card number, phone number or Social Security number); an approved, refused or undecided entry has no `rejection_note` key. Both are read back by `GET /close/{thread_id}` days later. Owner `close/reporting.py` `final_report`.
- `POST /close/{thread_id}/decide {approved: [entry id], rejected: {entry id: note}}` → the same shape after resuming. The approver is the token's principal; extra body fields are refused. A refusal leaves the close waiting and answers `{"detail": {"code", "message"}}`: 403 `not_permitted_to_decide` (the caller is not an admin of the organization) or `preparer_cannot_decide`; 422 `invalid_decision` (an entry approved twice, approved and rejected at once, not in the package, or a package entry left undecided: the approved and rejected ids together must equal the package's entry ids, and an empty package is confirmed with `approved: []` and `rejected: {}`). 409 when nothing is pending. Detail: [CLOSE.md](CLOSE.md) section 4.

## TurnEvent.data by type
- status: `{node, agent, kind, message}` (see "The agent team") · policy: `PolicyDecision` · retrieval: `{candidate_count, chunks:[{document_id, title, section, score}]}`
- tool: `{tool, ok, latency_ms, from_cache, error?}` (`error` is a code, never exception text: a business refusal such as `forbidden`, `approval_required`, `denied`, `circuit_open`, `in_progress`, `separation_of_duties` or `books_not_found`, or, after an unexpected failure, one of `tool_unavailable`, `tool_timeout`, `model_call_failed`, `tool_failed`; the detail goes to the server log and the redacted `tool.call` audit row only; `harness/errors.py`) · token: `{text}` · hitl: `{tool, arguments, reason}`
- answer: `Answer` · error: `{code, message}`; `code` is `budget_exceeded`, `nothing_pending`, or, after an unexpected failure, a stable public code with a fixed message (`model_call_failed` when a Bedrock call fails, `tool_unavailable`, `tool_timeout`, `tool_failed`, or `turn_failed` for anything else; `harness/errors.py` `PUBLIC_MESSAGES`). The exception's type name and text are never in the stream. A ledger outage is `tool_unavailable`, not a ledger-specific code.
- close report errors: a tool that failed unexpectedly puts `<tool>: <code>` in `report.errors` and `report.reason` (for example `bank_reconciliation: tool_unavailable`), the same code set as the tool event; a business refusal keeps its own code (`books_not_found`). Test: `tests/test_public_errors.py`.
- guardrail: `{stage: "input", injection_suspected, redactions:[kind]}` (first event of a `/chat` stream) · `{stage: "output", redactions:[kind], uncited}` (just before `answer`)

## JSON Web Token (JWT) → Principal (`harness.identity`)
The token says WHO; the database says WHAT (groups and roles via `authz.group_cache.resolve_from_db`; token groups are a hint only). `exp` is REQUIRED in both modes; a missing or past `exp` is a 401. A refused token always answers `{"detail": "invalid token"}` (a missing one, `missing bearer token`) with `WWW-Authenticate: Bearer`; the reason is logged, never sent. Every request body is at most 64 KiB (413 `{"detail": "request body too large"}`; limits in `limits.py`). Tests: `tests/test_api.py`, `tests/test_a2a.py`.
- Local (`HR_JWT_MODE=local`, HMAC with SHA-256 signature (HS256) with `HR_JWT_SECRET`, `iss` `multi-agent-finance-example-local`): `sub` = user external_id, `org` = org slug, `groups`/`roles` (hint), `iat`, `exp`. Minted by `/auth/dev-token` and `harness.devtoken`.
- Cognito (`HR_JWT_MODE=cognito`, RSA with SHA-256 signature (RS256) against the pool's JSON Web Key Set (JWKS)): must be an Open Authorization (OAuth) access token (`token_use` = `access`), not the identity (ID) token, with `iss` = `https://cognito-idp.<region>.amazonaws.com/<pool id>`, `client_id` = the app client id (access tokens carry no `aud`) and `api/access` in `scope`. Signature algorithm RS256 only. User external_id = `username` (Terraform creates users named `alice`/`bob`/`carol`, matching the seed rows; the pool does NOT use email as username). Org slug = the single `cognito:groups` entry named `org:<slug>` (`org:acme` for the demo users); zero or two or more `org:` groups is a 401. `sub` (a UUID) is not used as an identity. Cognito puts `username` and `cognito:groups` in access tokens by default; no custom attribute or pre-token trigger is needed. Signing keys are cached for one hour (3600 seconds); a key id not in the cache triggers one refetch, at most once per 30 seconds. The browser keeps the access token in memory only.
- Boot guard (`identity.check_config()`): with `HR_MODE=aws`, `HR_JWT_MODE=local` or the default `HR_JWT_SECRET` raises at startup instead of leaving `/auth/dev-token` as an admin door.

## Dev identities (db/migrations/0002_seed_dev.sql)
org `acme` id `00000000-0000-0000-0000-000000000001`; alice (finance, analysts; analyst), bob (engineering; viewer), carol (admin).
Ingestion access control list (ACL) mapping: Form 10-K (annual report) and Form 10-Q (quarterly report) → groups `finance`,`analysts`; Form 8-K (current report) → `engineering`,`finance`,`analysts`. So bob can read 8-Ks only.

## Ports
API `8000` (`API_PORT` moves it on the host), web `3000` (`WEB_PORT`), Postgres `5432`, Valkey `6379`, Temporal `7233` (user interface (UI) `8233`), Phoenix `6006`, OpenTelemetry (OTel) collector `4318`.

## Ingestion durability decision
Temporal owns ingestion durability (retries, backoff, dead-letter via `ingest_jobs.status='dead'`). There is NO Simple Queue Service (SQS) in the ingestion path and no queue settings. Architecture decision record (ADR) 0003 records when SQS alone would win.

## Auth flow decision
Cognito: authorization code + Proof Key for Code Exchange (PKCE) in the browser (no client secret). Never the implicit flow.

## The agent team (pinned 2026-11-11, Steve: "it's supposed to be a multi-agentic workflow with deterministic and non-deterministic parts")
One LangGraph graph is the **Supervisor**: deterministic routing between specialized agents, checkpointed, replayable.
| Agent | Kind | Owns | Model role |
|---|---|---|---|
| Guard | deterministic | Cedar `answer` decision on the Principal the API already verified, fail closed | none |
| Planner | model (non-deterministic) | understands the question, chooses tools from `registry.specs_for(principal)` via Bedrock Converse tool use | `understand` (the verifier model on Bedrock); the plan call has no role of its own and runs on the `generate` model |
| Researcher | deterministic | runs the planned calls through `harness.runner.run_tool`, assembles evidence (facts first, then chunks; the relevance floor is applied in retrieval) | none |
| Approver | human | approves or denies write tools through the interrupt (the close's one `money` tool is approved by `close/service.py` `decide`, not by this Approver) | none |
| Writer | model (non-deterministic) | grounded draft from the evidence only, cites by index | `generate` |
| Judge | model (non-deterministic, second cheaper model) | verifies every claim against the evidence; one retry, then abstain | `verify` |
`status` TurnEvents carry `{node, agent, kind: "deterministic"|"model"|"human", message}`. Node names stay (`understand`, `policy`, `plan`, `act`, `generate`, `verify`, `answer`); `agent` is the team member acting in that node.

## Guardrails (pinned 2026-11-11)
`guardrails/` is a belt to the policy layer's braces, never a replacement: `check_input` runs before `service.stream_turn` (hard failures are 422 `{"detail": {"reasons": [...]}}`; personally identifiable information (PII) is redacted to `[redacted-<kind>]` in the question the graph sees, a prompt-injection match is tagged, not blocked), `check_output` runs on the final `answer` (text redacted, `uncited` flagged), and `authz.audit._jsonable` redacts every string so no PII lands in `audit_events`. `POST /chat` and `POST /chat/{id}/approve` return 429 with `Retry-After` past `HR_RATE_LIMIT_PER_MINUTE` per principal (Redis key `hr:rl:<org>:<user>:<minute>`; Redis down = allow). Audit kind `guardrail` records one row per turn with the input verdict. When `BEDROCK_GUARDRAIL_ID` is set, every Converse call carries `guardrailConfig` and `ApplyGuardrail` runs on the question and the answer. Table of every guardrail: `docs/GUARDRAILS.md`.

## Demo-hardening decisions (pinned 2026-11-11)

**`GET /config`** (no auth) → `{"model_backend": "fake"|"bedrock", "models": {"generate": str, "verify": str, "embed": str, "rerank": str}, "auth_mode": "local"|"cognito"}`. The web app shows it so nobody mistakes the offline stub for a language model.

**`Answer.reason`** (new field, string, always set): `answered` · `no_relevant_evidence` (the reader's permitted documents do not answer it, or the reader has none) · `out_of_scope` · `policy_denied` · `not_grounded` · `action_done` · `action_denied` (the human said no) · `action_forbidden` (the caller's role may not use the tool) · `action_failed` (approved, then the tool itself failed) · `model_declined` (the model refused, or a content filter or guardrail stopped it) · `approval_pending` (`run_turn` only: the turn is suspended at the approval interrupt). `Answer.trace_id` exists in the type and is never set. `Answer.text` carries a sentence a person can read for each; the web headline is chosen from `reason`.

**`QueryIntent.action`** (new value): a request to do something (a write tool) rather than a question over the filings. A write tool the caller's roles were not offered is still sent to `run_tool`, so the refusal is Cedar's decision with an audit row (`action_forbidden`).

**Numeric questions.** Structured facts are the evidence. When `facts_sql` returns rows for a numeric question the document search is skipped; with no rows the search runs as the fallback. Years named in the question filter the facts by fiscal year. For exactly two periods of one concept the Researcher runs the `calculator` tool and adds the change (absolute and percent) as its own evidence line.

**Thread ownership in the UI.** Switching persona always starts a new thread (a thread belongs to the principal who opened it; the API answers 403 otherwise).

**Retrieval event wording.** Every candidate already passed the permission filter in SQL. `candidate_count` = authorized candidates; `chunks` = what the reranker kept above the relevance floor.

**Demo corpus (pinned).** `make ingest` loads a fixed manifest, not "the newest filings", so the example questions keep working: AAPL 10-K `0000320193-26-000026`, MSFT 10-K `0001193125-26-323660`, AAPL 8-K `0001140361-26-042798` (notes issuance), MSFT 8-K `0001193125-26-447173` (notes issuance), MSFT 8-K `0001193125-26-448357` (a director not standing for re-election). `cli run --tickers ... --forms ... --limit N` still ingests the newest N filings **per form** per ticker.

**Example questions (web chips, DEMO.md, tests all use these exact strings).**
1. `What risks does Apple describe about its supply chain?`: 10-K lookup; alice answers, bob abstains.
2. `What was Apple's revenue in fiscal 2026?`: facts table; one figure, cited to the XBRL fact.
3. `How did Apple's net income change from fiscal 2024 to fiscal 2026?`: two facts plus the calculator.
4. `Which Microsoft director is not standing for re-election?`: 8-K lookup; alice and bob both answer.
5. `Create a ticket to review Apple's 10-K risk section`: write tool; carol gets the approval card, alice and bob are told their role may not.

**Personas.** alice: analyst, reads 10-K and 8-K. bob: viewer, reads 8-K only. carol: operations admin, may run write tools after approval, belongs to no reader group and so reads no filings (separation of duties; say so wherever carol is introduced).

**Bedrock models (cloud mode).** Generation and planning `us.anthropic.claude-sonnet-5-5`, verification and classification `us.anthropic.claude-haiku-5-5` (inference profile ids; the bare model ids cannot be invoked on demand). No `temperature`/`top_p`. Thinking is always on, so output caps leave room for it and text is read from `text` blocks only. Not run live: this mode, Bedrock Guardrails, Cognito sign-in, the Temporal worker path and the Terraform are validated or unit-tested with stubs only.
