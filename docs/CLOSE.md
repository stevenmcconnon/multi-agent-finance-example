# Month-end close: a guided tour

The close slice takes one entity's books for one month, reconciles them, proposes the adjusting journal
entries, explains what moved, and stops for a second person to approve before anything is posted. This page
walks it in run order. Each stop names the file, what it decides and what it refuses. How the scope was chosen
is in [DISCOVERY.md](DISCOVERY.md).

Run it with the stack down:

```
make close-demo                                                  # alice prepares, carol approves: closed
uv run python -m finance_agents.close run --preparer carol --approver carol   # refused: same person
uv run python -m finance_agents.close run --preparer bob                      # failed: bob may not read finance
```

## The ten-minute path

For a short walkthrough, open these in order and skip the rest:

1. `close/checks.py` `reconcile_bank`: the answer is code, in integer cents.
2. `close/tools.py` `close_registry` and `harness/runner.py` `run_tool`: the tool contracts and the one door.
3. `close/graph.py`: the team, the parallel step and the approval interrupt.
4. `close/ledger.py` `MemoryLedger.post`, then `services/ledger-go/ledger.go`: the same refusal in two languages.
5. `evals/datasets/close_scenarios.jsonl` and `make eval-gate`: answer keys, and what holds them.
6. `/close` in the web app, or `make close-demo`: what the controller sees.

## The two rules

1. **The model never produces a number.** The test used everywhere: would two careful accountants get the
   same answer? Then it is code (`close/checks.py`), not a model. The model writes one thing, the reason an
   account moved, and its text is checked against evidence built from the computed figures. The check is code
   as well as a verifier model: a draft with a figure that is not in its evidence is withheld
   (`Analyst._explain`), whatever the verifier says. A variance left unexplained goes to a person.
2. **The preparer cannot approve.** Separation of duties is enforced in the ledger, the last place a posting
   passes through, so no caller can skip it.

## 1. The books: `close/books.py`

Typed records (`CashLine`, `Invoice`, `ExpenseLine`, `Books`). Money is integer cents. Trial-balance amounts
are signed (debit positive, credit negative), so a balanced trial balance sums to zero. `demo_books()` is one
pinned month, Acme US 2026-11, with six planted exceptions listed in the module docstring.

## 2. The checks: `close/checks.py`

Pure functions, no input or output, no model.

| Function | Decides |
|---|---|
| `reconcile_bank` | Pairs book and bank cash lines (by reference, then by exact amount), classifies the leftovers, and proves that adjusted book balance equals adjusted bank balance. `unexplained_cents` must be 0. |
| `tie_out` | Payables subledger against the payables control account; lists unposted invoices. |
| `flux` | Accounts that moved at least \$1,000.00 and at least 10% against the prior month. |
| `prepaid_candidates` | Payments of \$1,000.00 or more whose service period runs past the month, with the cents that belong in prepaid. |
| `entry_problems` | A journal entry must balance, use known accounts and each line must be one positive debit or one positive credit. |
| `apply_entries` | The trial balance after a set of entries. |

The reconciliation also exists in Rust (`services/recon-rs`). Python is the reference; Rust is opt-in with
`HR_RECON_ENGINE=rust`, and `tests/test_recon_parity.py` holds the two to the same answer on the demo month
and on seeded random months.

## 3. The tools: `close/tools.py`

Eight tools in one registry (`close_registry`). Every call goes through the one door,
`harness/runner.py` `run_tool`: Cedar policy check, approval gate for write and money risk, idempotency
reservation, timeout and retry, audit row.

| Tool | Risk | Roles | Idempotency key | Notes |
|---|---|---|---|---|
| `bank_reconciliation` | read | analyst, admin | none | Output typed (`output_schema`) |
| `subledger_tieout` | read | analyst, admin | none | |
| `flux_analysis` | read | analyst, admin | none | |
| `search_documents` | read | any signed-in role | none | Policy text, filtered by who may read it |
| `propose_journal_entry` | read | analyst, admin | none (the id is a content hash) | A draft moves no balance, so it is read risk on purpose |
| `post_journal_entry` | money | admin | the entry id | Needs approval; refused for the preparer |
| `close_period` | write | admin | `close:<entity>:<period>` | Refused while drafts remain |
| `score_anomalies` | read | analyst, admin | none | Calls the trained ranking model; changes no entry, figure or status |

An entry id is a hash of its content, so proposing the same entry twice is the same entry. That is what makes
a retry safe without a separate dedupe table.

## 4. The team and the graph: `close/team.py`, `close/graph.py`

```
START -> bank, subledger, flux      three specialists in one superstep, merged by reducers
      -> prepare -> review -> year_end -> blocked | failed -> report
                                       -> approve (interrupt) -> post -> report
```

| Node | Agent | Kind | Does |
|---|---|---|---|
| bank, subledger | Reconciler | code | One finding per exception |
| flux | Analyst | model | Prepaid reclasses; a cited reason per flagged variance |
| prepare | Preparer | code | One draft entry per finding that needs one, as the preparer |
| review | Reviewer | code | Checks the books after the drafts: the trial balance sums to zero and ledger cash ties to the books' cash lines |
| year_end | YearEnd | code | In the fiscal year-end month, drafts the closing entry once the adjusting entries are posted |
| approve | Controller | person | `interrupt()`: approve or reject each entry |
| post, report | Supervisor | code | Posts approved entries as the approver; closes if all posted |

`graph.py` only routes. Each finding has a treatment (`entry`, `timing`, `human`, `explain`) and a level
(`info`, `confirm`, `blocker`). What to notice:

- A reconciliation that does not prove is a `blocker`: the run ends `blocked`, nothing is drafted.
- Ledger cash that differs from the books' cash lines (opening balance plus every line) is a `blocker`
  (`cash_does_not_tie_to_ledger`): the bank reconciliation proves the cash lines against the bank, and this
  ties those lines to the ledger.
- A tool error ends the run `failed`, nothing is drafted.
- Drafts are checked once, by `propose_journal_entry` (`entry_problems` on the chart), so an entry that fails
  is never drafted and shows as `entry_refused`; the reviewer does not repeat that check.
- Two identical lines on one day (two \$35.00 bank fees) are two findings and two entries: the second's id and
  `source` end in `#2`.
- `start_close` is idempotent per thread: a second start (a retried Temporal activity) returns the run that
  exists, except a run that ended `failed`: it drafted and posted nothing, so it is replaced, and a refused
  caller cannot hold a period. `status` and `decide` refuse another organization's thread.
- A rejected entry stays a draft, and the period cannot close while a draft exists, so a rejection keeps the
  period open until a person resolves it in the ledger. There is no void door.
- The `approve` node holds only the interrupt, because a node re-runs from its top on resume.
- `post` runs under the approver's own principal, re-supplied at decision time, never the preparer's.
- A closed period still names what it carries: the \$180.00 check difference is not booked by the software, it
  goes to a person and is listed under "Carried into next period". So is a variance whose explanation was
  withheld.
- After the three demo entries, professional fees is still flagged against the prior month. The package says
  so under "Still flagged after these entries" and leaves the reason to the controller.

## 5. The ledger: `close/ledger.py`, `services/ledger-go`

`Ledger` is a port with two adapters. `MemoryLedger` is the default. `HttpLedger` calls the Go service when
`HR_LEDGER_URL` is set. `tests/test_ledger_contract.py` runs one set of rules against both; the Go half runs
when `LEDGER_TEST_URL=http://localhost:8090` is set with `make ledger` running (continuous integration does this).

The rules: another organization's entry is `not_found`; an entry's preparer cannot post it
(`separation_of_duties`); a period with drafts cannot close (`open_drafts`); a closed period refuses changes
(`period_closed`); a retried post returns the stored entry.

## 6. Delegation: `harness/delegation.py`

The agent never forwards the user's token to the ledger. `exchange` mints a new five-minute token per call
(token exchange, Request for Comments (RFC) 8693): audience is the ledger only, scope is the one scope the call needs, `sub` is the
person and `act.sub` is the agent acting for them. The Go service checks the signature and its algorithm, issuer, expiry,
audience, scope and that an `act` claim is present. An analyst asking for `ledger:post` is refused before any request is sent.

In production: the identity provider performs the exchange and signs with a private key (the RS256 algorithm), verified
against its published keys.
In this demo: the application mints the token with a shared development secret (the HS256 algorithm), because the demo runs
with no identity provider.

## 7. The tool server over Hypertext Transfer Protocol (HTTP): `mcp_server/http.py`

The same registry served over the Model Context Protocol (MCP) as an Open Authorization (OAuth) 2.1 resource server: protected
resource metadata (RFC 9728), audience-bound tokens (RFC 8707), a scope per tool. Decision record:
[adr/0011](adr/0011-mcp-oauth-resource-server.md).

## 8. The feedback loop: `close/feedback.py`, `evals/`

When the controller rejects an entry with a note, `record_rejection` stores the entry and the note as a
candidate case. A person promotes it into `evals/datasets/close_scenarios.jsonl` with the behaviour expected
next time. Nothing is promoted automatically, because a rejection may be the controller's mistake.

`evals/suites/test_close_scenarios.py` runs 23 scenario months through the real graph and scores each against
an answer key written from the accounting rules, not copied from the program's output. Scenario books are
built by `evals/suites/close_books.py`: a clean month plus named mutations. Three invariants hold on every
scenario: each proposed entry balances, every dollar figure in the model's text appears in the computed
findings, and every explanation cites a source. The first run of this suite found a real defect (a period closed although one entry could not be
drafted); `graph.py` `post` now keeps that period open.

## 9. The close calendar: `close/workflow.py`

`MonthEndCloseWorkflow` is the Temporal workflow around the graph. It runs `prepare`, then waits for an
`approve` signal with a timeout (three days by default), escalating on each timeout and ending `expired` after
the last one. Its history holds ids only, never tokens; each activity rebuilds the principal when it runs, so
a role revoked during the wait is caught at approval. The workflow id is `close-<org>-<entity>-<period>`, so a
second start for the same period is rejected unless the first run failed. Why Temporal owns the wait and LangGraph the step:
[adr/0010](adr/0010-temporal-owns-the-close-calendar.md).

## 10. Other agents and frameworks

- **Agent-to-agent (A2A):** `a2a/app.py` serves an agent card and JSON Remote Procedure Call (JSON-RPC) `message/send` and `tasks/get`. A
  task is a graph thread; `input-required` means the package is waiting for an approver. Its token audience
  differs from the tool server's, so a token for one is refused by the other.
- **LangChain:** `harness/langchain_tools.py` `as_langchain_tools` turns each registered tool into a
  `StructuredTool` whose body calls `run_tool`. A LangChain agent gets the same policy check, approval gate
  and audit as the graph; the adapter never approves on its own.

## 11. Monitoring: `observability/`

One close is two operations, so it is two traces joined by a link. `start_close` runs inside a `close.prepare` span and
`decide` inside a `close.decide` span, each with the organization, entity, period, thread id and user id. The
prepare span's trace id and World Wide Web Consortium (W3C) `traceparent` are stored in the graph state, so a decision
days later opens a new trace with a span link back to it (a link, not a parent: the two are not one request). Both
`status` and the report carry `trace_id`; `make close-demo` prints no trace id, and
`uv run python -m finance_agents.close run --trace` prints `Trace: <id>`.

What one close looked like in Phoenix (project `multi-agent-finance`), as exported live from the demo with the
collector and Phoenix running:

```
close.prepare                              user alice; entries 3, findings by treatment, withheld 0, status awaiting_approval
  LangGraph
    bank | subledger | flux                three specialists
    prepare -> review -> year_end -> approve           approve ends in the interrupt
  tool bank_reconciliation, flux_analysis, search_documents, subledger_tieout, propose_journal_entry x3
close.decide  (new trace, link to close.prepare)   user carol; status closed
  LangGraph
    approve (re-runs from its top on resume) -> post -> report
  tool post_journal_entry x3, close_period
```

Tool spans hang under the root span, beside the graph span, not under the node that called them. With Temporal's
interceptor on (`workflow.tracing_interceptor()`), the same close is one trace that also holds `StartWorkflow`,
`RunWorkflow`, `StartActivity`/`RunActivity` for `prepare` and `decide`, `SignalWorkflow` and `HandleSignal`
(the span names seen in `tests/test_close_workflow.py`), with `close.prepare` and `close.decide` inside the
activities. The decide span still links to the prepare span.

What is never in a span: a memo, a vendor name, an amount, a card number, a token. Graph node inputs and outputs
are hidden, exception and status text is stripped to the exception type, and the tool spans leave out the `memo`,
`lines` and `source` arguments (entry ids, entities and periods stay). `tests/test_close_observability.py` closes a
month whose bank memos hold a card number and an injection and searches every span attribute and event for them.
The Go ledger gets the trace id by a `traceparent` request header and writes `trace_id` on its request log line, so
`grep <trace id>` on the ledger log finds the calls one close made (seen live: the three draft calls of the run above
carried that run's trace id; its post calls carry the decide trace's).

| Metric | Labels | Counted |
|---|---|---|
| `close_runs_total` | `status`: closed, open, blocked, failed | once, when a run reaches its report |
| `close_findings_total` | `kind` (those `close/team.py` assigns), `treatment` (entry, timing, human, explain) | with the report |
| `close_explanations_withheld_total` | none | with the report |
| `close_guardrail_hits_total` | `kind`: injection, redaction | where `_guard` writes its audit row |
| `close_approval_wait_seconds` | none (histogram) | at decide: package ready to decision; in the Temporal path the workflow's own clock |
| `close_escalations_total` | `final`: true, false | the `escalate` activity |

Labels are fixed sets on purpose: an entity, organization or thread id would be a new series per close and would put
names in a metrics store. `/metrics` is served by the A2A app and the chat API; the tool server has none, and a worker
needs its own scrape port (not built).

Find a run: take `trace_id` from `status` or the report, open Phoenix (http://localhost:6006), and search it, or
`grep` the collector's or the ledger's log. A decision's trace id is on its own report; follow the span link to the
prepare.

Three alert rules to start with, written as intent (no threshold here was measured; tune them on a month of real runs):

1. **A close blocked or failed:** any increase in `close_runs_total` with status `blocked` or `failed`, and `open`
   when a period stays open after approval. A person must look; nothing posts.
2. **Approval waiting too long:** `close_escalations_total` increasing (an approver stayed silent past the timeout),
   and a `final` one means the close expired. The histogram shows the usual wait, so the timeout can be set from data.
3. **Rising withheld explanations or guardrail hits:** `close_explanations_withheld_total` or
   `close_guardrail_hits_total{kind="injection"}` growing faster than usual means the model or the books' text changed
   character; read the audit rows (`kind=guardrail`) before trusting the next package.

In production: spans and metrics go through the collector sidecar to X-Ray or Tempo and Amazon Managed Service for
Prometheus, with the alert rules next to the service.
In this demo: the local collector, Phoenix and an in-process registry, because one developer and no cloud run exist here.

## 12. The controller's screen: `apps/web/src/pages/ClosePage.tsx`

The approval step has a screen at `/close` in the web app. It calls three routes in `api/app.py`: `POST /close`
starts a close, `GET /close/{thread_id}` reads it, and `POST /close/{thread_id}/decide` posts the decision. The
approver is always the principal in the bearer token; the body has no field to name one and refuses extra
fields. Another organization's thread answers 404 with the same body as an unknown thread.

The page is built so a controller can decide quickly without being able to decide carelessly:

- **The answer first.** A summary strip (`components/SummaryStrip.tsx`) gives the period, the status in plain
  words and four counts; each count jumps to its section. A blocker count above zero goes first, in red.
- **Triage, not a flat list.** Blocks the close, entries to approve, needs a person, timing with no entry, then
  explanations, each with a count. A finding the guardrail flagged carries a badge.
- **One decision bar, always in reach.** `components/DecisionBar.tsx` stays at the bottom of the screen with
  progress ("2 of 3 decided"), "Approve all remaining" and "Submit decision". After each approve or reject,
  focus moves to the next undecided entry, then to the submit button.
- **Accountant's notation.** Balances read "$9,400.00 Cr", never a minus sign (`drCr` in `src/lib/money.ts`);
  accounts carry their names; the ledger's refusal codes are translated into plain words on the result banner.
- **Developer details last.** Agent version, release and trace id sit in a closed "Run details" section.
- **Every figure opens its source.** A figure opens a side panel with the record it was computed from. The
  page never renders a number the model typed; an explanation that failed verification shows "Withheld".
- **Journal entries as debit and credit columns**, with totals and a balanced indicator computed in integer
  cents (`src/lib/money.ts`).
- **Keyboard review.** `j` and `k` move, `a` approves, `r` rejects and moves focus to a required note.
  "Approve all remaining" stays disabled until every entry has been opened once (`src/lib/close.ts`).
- **Separation of duties before the click.** If the signed-in user prepared the entries, the controls are
  disabled with the reason shown. The ledger still refuses it; the screen does not rely on itself.
- **Nothing optimistic.** Money actions wait for the server.
- **Before and after, computed by the server.** Each entry shows the balance of every account it touches
  before and after that entry, with account names; the screen only formats integer cents. Each entry's
  source panel shows the finding it came from, as the redacted copy the guardrails produce.

In production: the controller signs in as themself through Amazon Cognito, and any worker resumes the thread
from a durable checkpointer.
In this demo: a persona switcher (alice prepares, carol approves) and a per-process checkpointer, because the
close must run with the database down.

## 13. Pinned tool contracts: `mcp_server/lock.py`, `mcp_server/catalog.py`

A tool's contract is what a caller relies on: its name, description, input and output schema, risk,
idempotency and whether it stores a row (`contracts.py` `ToolSpec`). A tool is advertised as read-only only
when its risk is read and it stores nothing, so `propose_journal_entry`, which saves a draft, is not. A model chooses tools from that text alone, so a changed description
can carry instructions (tool poisoning). `mcp_server/tools.lock.json` holds a hash of each contract, and both
tool servers refuse to start if a tool differs from it, naming the tool. `make mcp-lock` rewrites the lock
after a reviewed change. Descriptions are checked for hidden characters and instruction-like phrases, and
tool results are scrubbed with the same check the close uses on memos. The finance policies are readable as
`policy://` resources only by principals the reader filter allows, and two prompts tell a client's model to
state no figure a tool did not return. Decision record: [adr/0012](adr/0012-tool-contracts-are-pinned.md).

## 14. Model routing and usage: `gateway/routes.py`, `observability/usage.py`

One table maps each task to a model tier, with the reason on the row: understanding and verifying go to the
small model, planning and the text a controller reads go to the large one, and a task that would decide money
has no route and raises. An unknown task also raises. Every model call is recorded once: call and token
counts by use case, task and model, a span, and one audit row carrying the organization and, when a rollout assigned one, the version and cohort. Organization is not
a metric label, because one series per customer grows without bound. The demo month's flagged variance costs
two calls: the Analyst's draft and the verifier's check.

In production: prices from the provider's current price sheet and a budget alarm per organization.
In this demo: token counts are estimates and prices are unset, because no paid model is called.

## 15. Where to look first: `close/anomaly.py`

A small statistical model ranks flagged variances and lists up to five lines nobody flagged, labelled as a
model's suggestion. It changes nothing: the threshold in `checks.flux` still decides what is flagged, and the
package without its `attention` fields is identical with the scorer on, off or missing. Each score carries
reasons built by code from the books ("first payment to this vendor", "posted on a Saturday"). The scorer is
a median-based baseline in plain Python, or scikit-learn's isolation forest behind the optional `ml` extra.
Agents can call it as the `score_anomalies` tool, through the same tool door as every other tool: it is on
both tool-server transports (scope `close:read`) and the LangChain adapter, and its contract is pinned. The
result names the scorer, its version and the history it was fitted on. `make close-demo` prints the unflagged
lines under "Worth a look (a model's suggestion; it changes nothing)".

Measured on synthetic data only (10 seeds, fitted on 16 months, scored on the next 8, top 5 lines a month
shown): the forest with all features found 96% of planted anomalies (range 88% to 100%), the amount-only
baseline 71% (58% to 81%); random order has 5% precision. The forest on the amount alone did no better than
the baseline, so the gain is the added features. It finds fewer ten-times-typical lines than the baseline
(14 of 18 against 18 of 18). Decision record: [adr/0013](adr/0013-ml-ranks-attention-never-numbers.md).

In production: fitted on the entity's own posted history and calibrated on what its controller confirms.
In this demo: fitted on synthetic history from a seeded generator, because there is one real month.

## 16. Regression gate: `evals/gate.py`

`make eval-gate` runs the offline suites, builds a scorecard (pass counts per category, each dataset's row
count and hash, every passing case, the agent version) and compares it with the committed
`evals/baseline.json`. It fails, naming the cases, when a category's pass rate falls, when a case that passed
no longer passes, or when a dataset lost rows. Improvements pass with a note to run `make eval-baseline`,
after which a person reviews and commits the new baseline. This is what holds a promoted rejection: once a
controller's rejection becomes a scenario row and enters the baseline, a later change cannot quietly break it.

## 17. Policy search through the real retrieval: `close/policies.py`, `ingest/policies.py`

The close's `search_documents` finds the finance policies through one of two adapters of the same `Retriever`
port, chosen by `HR_POLICY_RETRIEVER`. `offline` (the default) is a keyword adapter over the four policies in
code. `database` is the chat path's hybrid retriever (dense plus sparse in Postgres, access control in the
query, a reranker with a relevance floor), limited to the `policies` source. Load them with
`uv run python -m finance_agents.ingest.cli policies`.

Measured on 15 questions written for this test (12 with a right policy, 3 with none), 4 policy documents,
top 2 returned:

| Adapter | Right policy first | Right policy in top 2 | "No answer" correct |
|---|---|---|---|
| Offline keyword | 9 of 12 | 11 of 12 | 2 of 3 |
| Hybrid, default relevance floor | 5 of 12 | 5 of 12 | 3 of 3 |
| Hybrid, floor off | 11 of 12 | 12 of 12 | 0 of 3 |

What to notice: the hybrid ranking is good, but the relevance floor was set on long annual reports and drops
7 of 12 right answers on short policy text, and no single threshold separates right answers from unanswerable
questions on this set. The floor was left alone and not tuned on 15 questions. Decision record:
[adr/0017](adr/0017-the-close-reads-policy-through-the-same-retrieval.md).

## 18. Year-end: `close/year_end.py`, `checks.closing_entry_lines`

In the fiscal year-end month (December in the demo) the close has two approvals. The first posts the adjusting
entries, including one for any prepaid whose service has ended; closing the period is then refused
(`year_end_closing_required`; enforced only at the Python `close_period` tool, because the Go ledger service
holds no account types and would still let a year-end period close early). A second close of the same period computes the closing entry, income and
expense accounts into retained earnings, from the trial balance after the adjusting entries, and the
controller approves it as its own package. No closing entry is proposed while a blocker is open or an
adjusting entry is still a draft, and the preparer cannot approve it. Tax provisions, audit adjustments,
consolidation and information returns are out of scope ([DISCOVERY.md](DISCOVERY.md)).

In production: the accounting system's trial balance already includes posted entries.
In this demo: unadjusted books plus the entries the ledger returns, because the books are one pinned month.

## 19. Memory from earlier closes: `close/memory.py`

The close remembers what a controller decided, per organization and entity, and shows it next time: a
rejection with its note, each entry approved and posted, and an accepted variance explanation. They appear as
"From earlier closes" beside the entry ("approved 3 times before", "rejected last month, note: ..."). Memory
informs and never decides: it cannot change which entries are proposed, their amounts, a finding's treatment,
or whether approval is required, and a test requires the package minus its memory fields to be identical with
memory empty, full or failing. A note that reads like a rule is kept as a note, because a person promotes
rules. Notes are redacted before they are stored and again when recalled, remembered figures are masked so
they cannot widen the number gate, only a controller's decision writes memory, and an admin can list and
erase it. Decision record: [adr/0015](adr/0015-memory-informs-never-decides.md).

In production: Postgres (`close_memory`) behind the same port.
In this demo: an in-memory store unless Postgres is selected, because the close must run with the database
down; memory then lasts one process.

## 20. Starting a close from an event: `events/`

A "books ready for period" event can start the close. The producer sends one small message (ids only) to a
queue; a worker rebuilds the user's permissions from the id at that moment and starts the close under the
same deterministic id as the Temporal workflow. A message delivered twice starts nothing new. A malformed
message is returned until the queue moves it to the dead-letter queue; a ledger or network failure is retried
with growing delays and then dead-lettered; a refusal (unknown user, a viewer, a closed period) is written as an `event` audit
row, as is each dead-letter, and acknowledged, not retried, because a refusal is an answer. `make events-demo` shows all of it offline,
including a redrive. Decision record: [adr/0014](adr/0014-events-start-the-close.md).

In production: Amazon Simple Queue Service (SQS) with a dead-letter queue and alarms
(`infra/terraform/modules/queue`), and the worker starts the Temporal workflow.
In this demo: an in-memory queue that keeps the visibility-timeout and redrive behaviour, and the worker calls
the graph in the same process, because the demo must run with no cloud account.

## 21. Versions as cohorts, and replay: `close/versions.py`, `close/runlog.py`, `evals/replay.py`

A version is a named, frozen bundle of release-time choices that cannot change accounting; today that is the
attention scorer. A close is assigned a version once, by a hash of organization and entity against a rollout
table (a percentage, per-organization pins, a kill switch), and the decision days later uses the stored
answer. A version the regression baseline does not list as passing is never assigned. Every finished close
appends a record to a run log. `make replay` re-runs logged runs through a candidate and fails on any change
in entries or a lost guardrail flag; `make cohort-report` compares versions and recommends, never performs, a
rollback. The three gates compose: scenario regression gate, then replay, then cohort rollout. Decision
record: [adr/0016](adr/0016-versions-ship-as-cohorts-and-replay-gates-them.md).

In production: a feature-flag service, an append-only stream and a shadow deployment.
In this demo: a table in code, a local file and an in-process replay. The run log is simulated end to end
(48 runs: generated books, a simulated controller and clock), and the cohort report says itself that the
sample is too small to conclude anything.

## 22. Three ways to watch a run

OpenTelemetry with Phoenix is the monitoring path (section 11). LangSmith is an opt-in second trace sink, off
unless a flag and a key are both set; for the close it hides each step's inputs and outputs. LangGraph Studio
(`make studio`, `langgraph.json`, `studio.py`) steps through the close graph offline: the run stops at the
approval, and resuming as a different admin closes the period, while resuming as the preparer leaves every
entry a draft. Studio runs whatever principal is typed and bypasses the token check; it is a developer tool
and must never be exposed.

## The agent version

`CLOSE_AGENT_VERSION` in `close/__init__.py` is on every package, report and root span, and the regression
gate's baseline is tied to it. It is bumped by hand; nothing checks that it moves with the code.

## Guardrails

What the close does with untrusted memos, vendor names and the controller's note, and the checks on the model's
text, are listed with their tests in [GUARDRAILS.md](GUARDRAILS.md) under "Month-end close".

## What is not real

- No cloud run: the Terraform is validated, not applied, and no model call here used Amazon Bedrock. The demo
  uses the offline model stub (an extractive writer and a substring verifier).
- Checkpoints, the audit log and the ledger are in memory unless the stack or the Go service is up.
- The Temporal workflow was tested on Temporal's time-skipping test server, not a deployed cluster.
- Live trace export was verified once, on 2026-12-10, with `docker compose up -d otel-collector phoenix` and
  `HR_LEDGER_URL=http://localhost:8090 uv run python -m finance_agents.close run --trace`: the collector reported 25 spans,
  Phoenix listed them under `multi-agent-finance`, and the Go ledger's log carried the same trace id. The A2A and MCP
  entry points, the Temporal worker helper (only the test server) and the alert rules were not run live.
- The anomaly model's figures are from synthetic data with anomalies planted by the author, not from real books.
- The second-model check of explanations (`evals/judge_variance.py`) has never been run against a live model.
- LangSmith tracing was configured and never run; nothing was sent to it. The Studio server was run locally
  and driven through its interface for programs, not its web page.
- The SQS adapter was tested against a stubbed client, and the queue Terraform module was validated, never
  applied.
- The cohort report, the replay and the run log use simulated runs; none of their figures describe real use.
- The retrieval figures in section 17 come from 15 questions written by the author of the test.
- The tool runner's idempotency keys persist in Postgres while the demo ledger is in memory, so after a
  restart with the database up a repeated post can return a cached success without posting. Run the Go ledger
  or clear the keys; production keeps both in durable stores.
- No load or latency figure is claimed anywhere in this slice.
