# Month-end close: a guided tour

The close slice takes one entity's books for one month, reconciles them, proposes the adjusting journal
entries, explains what moved, and stops for a second person to approve before anything is posted. This page
walks it in run order. Each stop names the file, what it decides and what it refuses. How the scope was chosen
is in [DISCOVERY.md](DISCOVERY.md).

Run it with the stack down:

```
make close-demo                                                  # alice prepares, carol approves: closed
uv run python -m finance_agents.close run --preparer carol --approver carol   # refused: prints why, exits 1
uv run python -m finance_agents.close run --preparer bob                      # failed: bob may not read finance
```

## The ten-minute path

For a short walkthrough, open these in order and skip the rest. Each line says what to tell an interviewer.

1. `close/books.py`: typed records in integer cents, and one pinned month (Acme US, 2026-11) with six planted
   exceptions. Say: money is never a float, and the test month is fixed so the answer keys can be written by hand.
   Then `close/demo_months.py` (`CATALOGUE`) and `close/generated_months.py`. Say: committed months for three
   invented entities tell different stories (one blocks the close, two hold an entry a careful approver rejects), and any other month from 2025-01 to 2027-12 is synthetic, seeded from a hash, so the same
   month always gives the same books; the pinned November was not changed to make room for them.
2. `close/checks.py` `reconcile_bank`: pure functions, no input or output, no model. Say: the answer is code, and the
   reconciliation must prove to the cent or the close stops.
3. `close/tool_contracts.py` (the input and output models), then `close/tools.py` `close_registry` and
   `harness/runner.py` `run_tool`: eight tools, one door. Say: every call gets a Cedar policy check, an approval gate
   for write and money risk, an idempotency key and an audit row; the contracts are pinned by hash.
4. `close/agents/` (`reconciler`, `analyst`, `preparer`, `reviewer`, `controller`, `plumbing`) and
   `close/presentation.py` (`Finding`, `usd`, `_guard`). Say: the Analyst is the only agent that reaches a model;
   a test pins that the others never import the gateway, and a figure the evidence lacks is withheld in code.
   Then the two packages: `close/anomaly/` (`features.py`, `model.py`, `ranker.py`; ranks attention, never produces a
   number) and `close/memory/` (`store.py`, `patterns.py`, `service.py`; informs, never decides).
5. `close/graph.py`: state, nodes and topology only. Say: three specialists run in parallel, then prepare, review,
   year-end, and one approval interrupt.
6. `close/service.py` `start_close`, `decide`, `status`: the public entry points. Say: deciding is its own Cedar
   action (`tool:close_decide`); a refused decision is audited and leaves the close waiting, and a decision must
   answer every entry (decision record 0018).
7. `close/reporting.py` `package` and `final_report`: the read-only projections. Say: balances are computed
   once on the server, and a client only formats integer cents.
8. `close/ledger.py` `MemoryLedger.post`, then `services/ledger-go/ledger.go`: the same refusals in two languages.
   Say: the ledger refuses the preparer's post, and it refuses a year-end close unless each revenue or expense
   account the year touched has a closing entry as its latest posting, even if every caller above it is wrong. That
   is a rule about shape and order, not a proof that balances are zero (section 5).
9. `apps/web/src/pages/ClosePage.tsx` and `apps/web/src/components/close/`, or `make close-demo`: what the
   controller sees. Say: every figure opens its source, and no explanation shows a figure, sign or rise or fall that
   its code-computed evidence lacks (the limits are under "The two rules").

Then `evals/close/datasets/close_scenarios.jsonl` and `make eval-gate`: answer keys, and what holds them.

## The two rules

1. **The model never originates a number.** The model never originates or calculates an accounting amount or a journal
   line. The test used everywhere: would two careful accountants get the same answer? Then it is code
   (`close/checks.py`), not a model. The model writes one thing, the reason an account moved, and may repeat figures
   that code computed and handed to it as evidence. Code checks every draft before the verifier model reads it
   (`number_gate` in `close/presentation.py`, called by `close/agents/analyst.py` `Analyst._explain`) and withholds
   it, whatever the verifier says, if it holds any of these that this period's evidence lacks:
   - a figure of the same type and value: money, percentage, date or other number (`$1,000.00` is not `1,000.00%`);
   - a sign: `+$3,100.00` needs `+$3,100.00`, not `-$3,100.00` (an unsigned figure is read as a size);
   - a direction: a word from a fixed list (rose, increased, up, higher, grew; fell, decreased, down, lower, dropped,
     declined) needs a word from the same list or a change of that sign in the evidence.

   Code does not check a number spelled out in words, a true figure or direction put on the wrong account or period
   within the same evidence, or a direction word outside the list ("climbed"). The verifier model is the control for
   those, and it is a model, not a proof. The ranking model produces attention scores only, never an accounting
   amount, an entry or a status. A variance left unexplained goes to a person.
2. **The preparer cannot approve.** Separation of duties is enforced twice: at the decision door (`close/service.py`
   `decide` refuses the package's preparer before anything resumes) and in the ledger, the last place a posting passes
   through, so no caller can skip it. Deciding is also its own permission (section 4).

## 1. The books: `close/books.py`, `close/demo_months.py`, `close/generated_months.py`

Typed records (`CashLine`, `Invoice`, `ExpenseLine`, `Books`). Money is integer cents. Trial-balance amounts
are signed (debit positive, credit negative), so a balanced trial balance sums to zero. `demo_books()` is one
pinned month, Acme US 2026-11, with six planted exceptions listed in the module docstring.

    In production: the books come from the accounting system's application programming interface (API), scoped to the
    caller's tenant.
    In this demo: committed months for three invented entities plus seeded synthetic months, for the `acme` organization
    only, because the close must run offline and reproducibly.

The organization has three entities (`close/demo_data.py` `ENTITIES`, with the display name the entity list shows):
`acme-us` (Acme US, `close/demo_months.py`), `acme-retail` (Acme Retail, a second operating company with card
settlements and a store lease, `close/demo_retail.py`) and `acme-labs` (Acme Labs, a small research subsidiary that
bills its parent and runs at a loss, `close/demo_labs.py`). Every figure is invented and describes no company.

`close/demo_months.py` holds `CATALOGUE`: eight committed months for `acme-us`, each with a one-line note that the API
and the web screen show. November is `demo_books()` unchanged; the others are built through
`close/month_assembly.py` `assemble`, which derives the trial balance from the month's parts, so each balances and its
cash ties by construction. The months chain: each month's prior-month activity and opening cash are the month before's
figures after its entries post. Outcomes below are what `tests/test_close_demo_months.py` asserts when alice prepares
and carol approves every entry:

| Month | What it demonstrates | Outcome in the tests |
|---|---|---|
| 2026-05 | A \$30.00 wire fee to book, and a \$1,250.00 incoming wire nobody can name | One `bank_fee` entry and one item for a person; closes |
| 2026-06 | A \$150.00 invoice missing from the ledger, and a deposit in transit | One `unposted_invoice` entry and one timing item; closes |
| 2026-07 | A year of software paid and expensed in July | One `prepaid_reclass` entry (eleven twelfths) and one timing item; closes |
| 2026-08 | A clean month: everything reconciles, nothing to post | No entries, no timing item, nothing for a person; closes on an empty decision |
| 2026-09 | A \$25.00 bank fee to book and a check not yet cleared | One `bank_fee` entry and one timing item; closes |
| 2026-10 | An invoice missing from the ledger, and a deposit the bank credited \$50.00 short | One `unposted_invoice` entry and one item for a person; closes |
| 2026-11 | The pinned month: six planted exceptions | Three entries (`bank_fee`, `prepaid_reclass`, `unposted_invoice`), two timing items, one item for a person; closes |
| 2026-12 | Fiscal year-end: a bank fee and an ended prepaid post first | Run 1: two entries (`bank_fee`, `elapsed_prepaid`), one timing item, the period stays open. Run 2: one `year_end_closing` entry, closes |

May to July were added later and written to meet August, which did not change. The other two entities' months
chain the same way, through the decision a careful approver makes (`tests/test_close_demo_entities.py`, keys written by
hand; carol rejects the entry named and approves the rest):

| Entity | Month | What it demonstrates | Outcome in the tests |
|---|---|---|---|
| acme-retail | 2026-07 | A \$45.00 card-terminal fee; Friday's card settlement in transit | One `bank_fee`, one timing item; closes |
| acme-retail | 2026-08 | A bookkeeping bill missing from the ledger; an ACH credit nobody can name | One `unposted_invoice`, one item for a person; closes |
| acme-retail | 2026-09 | INV-4471 keyed again as INV4471, and a \$25.00 chargeback fee | Two entries; the duplicate is rejected, so the month stays open |
| acme-retail | 2026-10 | A year of point-of-sale software billed at once | One `prepaid_reclass`, one timing item; closes |
| acme-retail | 2026-11 | Payables hold \$125.00 more than the ledger for INV-4520 and nothing explains it | **Blocked**: an `unexplained_difference` blocker; nothing is drafted and there is no package |
| acme-labs | 2026-09 | A \$20.00 incoming wire fee | One `bank_fee`; closes |
| acme-labs | 2026-10 | Two invoices missing; QH-2290 is billed to Acme US, not Acme Labs | Two entries; QH-2290 is rejected, so the month stays open |
| acme-labs | 2026-11 | A licence true-up, an uncleared check, a deposit to name | One `unposted_invoice`, one timing item, one item for a person; closes |
| acme-labs | 2026-12 | Fiscal year-end with nothing to adjust | One run: the `year_end_closing` entry debits retained earnings with a \$915.00 loss; closes |

A rejected entry stays a draft (there is no void door, section 4), so a month with a rejection is `open`, never
`closed`, until a person resolves the entry in the ledger.

`close/generated_months.py` makes any other month from 2025-01 to 2027-12 on demand (`generate_books`,
`planted_items`, `in_range`). Its seed is the first 16 hexadecimal digits of the SHA-256 hash (Secure Hash Algorithm,
256-bit) of `organization:entity:period` (`seed_for`), so the same request gives the same books in any process; a test
runs a second Python process and compares. A generated month is a balanced base plus zero to three planted items the
checks understand (a bank fee, an uncleared check, a deposit in transit, an unposted invoice, an annual payment
expensed in one month, an amount the bank cleared differently), and a December sometimes also has an ended prepaid.
`close/demo_data.py` `demo_source` picks the committed month when there is one and otherwise generates; any other
organization, entity or month is `KeyError`, as another organization's request is.

Limits of a generated month: every figure is invented and describes no company; none plants a blocker, so each can
close (the tests close 24 of them end to end in one ledger, out of order, and check the books' invariants for 216
entity and month pairs; the three demo entities are served); about one month in seven, by the generator's 15% draw, has
nothing planted. The 24 are a fixed sample, not every month.

The package and the final report carry `books_source` (`kind` `demo` or `generated`, the seed, a note). The web screen
shows "Generated books" for a generated month, and the command line prints the note.
Decision record: [adr/0019](adr/0019-demo-books-are-committed-months-plus-seeded-synthetic-months.md).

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

## 3. The tools: `close/tool_contracts.py`, `close/tool_support.py`, `close/tools.py`

The pydantic input and output models are in `close/tool_contracts.py` and carry no docstrings, because a docstring
becomes the schema's description and the schemas are pinned by hash. The shared plumbing (the books source, the
`ok` and `refused` result helpers, the spec builder, the read-tool base class) is in `close/tool_support.py`. The
implementations and `close_registry` are in `close/tools.py`.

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
| `post_journal_entry` | money | admin | the entry id | Needs approval plus the ledger's own validation (balanced entry, known accounts, preparer is not the approver); no second model |
| `close_period` | write | admin | `close:<entity>:<period>` | Refused while drafts remain |
| `score_anomalies` | read | analyst, admin | none | Calls the trained ranking model; changes no entry, figure or status |

The tools read their books through one injected source; by default `close/demo_data.py` `demo_source` (section 1).
The API route `GET /close/periods` lists, per entity, the months it can serve (the committed ones with their notes, and
the generated ones somebody has run), where each month's close stands, and the range of any other month that is
generated (docs/CONTRACTS.md).

### Where a month stands, and the seeded history: `close/period_state.py`, `close/seed.py`

Each month in `GET /close/periods` carries `state` (`not_started`, `awaiting_approval`, `open`, `closed`), the
`thread_id` of its latest close, and who prepared and decided it. Nothing new is stored: `close/service.py` `closes`
scans the checkpointer for the caller's organization's closes (one first checkpoint per thread), the latest close of the
month that did not fail decides the state, and the ledger has the last word, because Postgres keeps checkpoints across
a restart while the in-memory ledger and the Go service forget everything at once:

1. A close that left entries in the ledger counts only while the ledger holds every one of them (the posted ones as
   posted).
2. A clean month that closed left no row to look up; it counts only when another close of the organization that
   finished no later passes rule 1, which proves the ledger has not restarted since. A close that claims nothing in the
   ledger (a waiting empty package, a blocked run) needs no proof.
3. Anything else is stale and lists as `not_started` with no thread id, and a ledger that cannot be read proves nothing.
   The next start runs a fresh close.

    In production: the ledger is durable and answers period status itself, and a read model indexes the closes.
    In this demo: the state is derived on each request from the checkpointer and checked against the ledger, because
    the demo's ledger forgets on restart and a few dozen closes need no new store.

`close/seed.py` gives the demo a history through the production path, `service.start_close` as alice and
`service.decide` as carol, never by writing a checkpoint or a ledger row: acme-us May to July closed; acme-retail July
and August closed, September decided with INV4471 rejected (open), October waiting; acme-labs September closed, October
decided with QH-2290 rejected (open), November waiting. acme-us August to December, acme-retail November (the blocker)
and acme-labs December (the year-end) are left for a person. It is idempotent by state: a month that is not
`not_started` is kept, whatever it is, so a second run starts nothing and a month somebody moved on is never touched;
a stale month is closed again under a new thread id.

It runs three ways. `make close-seed` (`python -m finance_agents.close seed`) always uses the offline stand-in model
and writes to the checkpointer and ledger its process is configured for (Postgres when it answers; set
`HR_LEDGER_URL` to the ledger the API uses, or the in-memory ledger is gone when the command exits). The API's start-up
schedules it in the background only when `HR_MODE` is `local` and `HR_MODEL_BACKEND` is `fake`; in any other mode or
with a paid model it logs why and skips, because the model gateway is one per process and the seed could not use the
stand-in without also answering a person's close with it. Scheduling adds under a millisecond to start-up; the seed
itself took 0.93 seconds for ten months in memory, and 0.002 seconds when everything is kept (one machine, one run each,
not a benchmark). Tests: `tests/test_close_period_state.py`, `tests/test_close_seed.py`.

An entry id is a hash of its content, so proposing the same entry twice is the same entry. That is what makes
a retry safe without a separate dedupe table.

## 4. The team and the graph: `close/agents/`, `close/graph.py`, `close/service.py`

```
START -> bank, subledger, flux      three specialists in one superstep, merged by reducers
      -> prepare -> review -> year_end -> blocked | failed -> report
                                       -> approve (interrupt) -> post -> report
```

| Node | Agent (file) | Kind | Does |
|---|---|---|---|
| bank, subledger | Reconciler (`agents/reconciler.py`) | code | One finding per exception |
| flux | Analyst (`agents/analyst.py`) | model | Prepaid reclasses; a cited reason per flagged variance |
| prepare | Preparer (`agents/preparer.py`) | code | One draft entry per finding that needs one, as the preparer |
| review | Reviewer (`agents/reviewer.py`) | code | Checks the books after the drafts: the trial balance sums to zero and ledger cash ties to the books' cash lines |
| year_end | YearEnd (`close/year_end.py`) | code | In the fiscal year-end month, drafts the closing entry once the adjusting entries are posted |
| approve | Controller (`agents/controller.py`) | person | `interrupt()`: approve or reject each entry |
| post, report | Supervisor (`close/graph.py`) | code | Posts approved entries as the approver; closes if all posted |

The Analyst is the only model-driven agent. The files around the graph each own one thing:

| File | Owns |
|---|---|
| `close/graph.py` | The state, the nodes and the topology; it only routes |
| `close/service.py` | `start_close`, `decide`, `status`, `DecisionRefused`, `decision_problem`; the root spans and run metrics |
| `close/wiring.py` | The injected gateway, registry, books source and checkpointer; `configure`, `startup`, `shutdown` |
| `close/reporting.py` | The approval package and the final report, as read-only projections |
| `close/presentation.py` | `Finding`, `usd`, stable finding ids, `_guard` (what withholds an outsider's text) |
| `close/agents/plumbing.py` | How an agent reads the run state and makes one tool call |

Each finding has a treatment (`entry`, `timing`, `human`, `explain`) and a level
(`info`, `confirm`, `blocker`). What to notice:

- A reconciliation that does not prove is a `blocker`: the run ends `blocked`, nothing is drafted.
- Ledger cash that differs from the books' cash lines (opening balance plus every line) is a `blocker`
  (`cash_does_not_tie_to_ledger`): the bank reconciliation proves the cash lines against the bank, and this
  ties those lines to the ledger.
- A tool error ends the run `failed`, nothing is drafted. The report names the step and a stable code, for example
  `bank_reconciliation: tool_unavailable` (`tool_unavailable`, `tool_timeout`, `tool_failed`), never the exception
  text; that goes to the server log and the redacted audit row. A ledger outage is `tool_unavailable`, not a
  ledger-specific code. A business refusal (`books_not_found`) keeps its own code. Test: `tests/test_public_errors.py`.
- Drafts are checked once, by `propose_journal_entry` (`entry_problems` on the chart), so an entry that fails
  is never drafted and shows as `entry_refused`; the reviewer does not repeat that check.
- Two identical lines on one day (two \$35.00 bank fees) are two findings and two entries: the second's id and
  `source` end in `#2`.
- The checkpointer is handed `close:<thread_id>` (`close/service.py` `_checkpoint_id`) and the filing assistant
  `filing:<thread_id>` (`filing_assistant/service.py` `CHECKPOINT_PREFIX`), so a chat and a close with the same
  thread id cannot read or extend each other's state on the shared Postgres saver. Everything outside the
  checkpointer (the API, the Agent-to-Agent (A2A) server, the audit rows, the traces, the Temporal workflow)
  keeps the plain id.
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
- Entries an earlier run of the same period already posted come back from the ledger as posted (an entry's id is a
  hash of its content). They go to `posted_earlier`, immutable history the arithmetic starts from; only drafts are in
  `entries`, so nothing is approved twice. The web screen shows them as "Already posted". At a year-end the adjusting
  entries from the first run appear this way in the second.

### Who may decide

Deciding a package (approving or rejecting its entries) is its own Cedar action, `tool:close_decide`
(`db/policies/tools.cedar`, rule `close_decide_admin`: an admin of the same organization). `close/service.py`
`decide` asks it, and refuses before the graph resumes, in this order:

1. `not_permitted_to_decide`: Cedar does not allow the caller (a viewer, an analyst, another organization's admin).
2. `preparer_cannot_decide`: the caller prepared the package.
3. `invalid_decision`: the decision does not cover the package exactly. An entry is approved twice, approved and
   rejected at once, named but not in the package, or left out. When the package has entries, the approved ids and
   the rejected ids together must equal the package's entry ids (`decision_problem`; the API body model
   also asks it, without the package, for the first two).

An empty package (a clean month, or a year-end second run whose entries all posted earlier) is confirmed with
`approved=[]` and `rejected={}`; the web screen's button then reads "Confirm close with no entries". A decision that
leaves an entry out is refused, not accepted partly, because one decision answers the one approval interrupt: a
partial one would post some entries and strand the rest as drafts on a finished thread. On the command line,
`--approve none` or a list of ids needs `--reject <id>=<note>` for every other entry.

A refusal raises `DecisionRefused` with that code, writes a `hitl` audit row carrying the code, and does not
consume the approval: the interrupt stays, the entries stay drafts, and a permitted person can still decide. It
surfaces as follows.

| Caller | Refusal looks like |
|---|---|
| API `POST /close/{thread_id}/decide` | 403 (the first two) or 422 (`invalid_decision`), body `{"detail": {"code", "message"}}` |
| Agent-to-Agent (A2A) `close.approve` | JavaScript Object Notation Remote Procedure Call (JSON-RPC) error -32010 with Hypertext Transfer Protocol (HTTP) 403 (the first two), -32602 (`invalid_decision`); the task stays `input-required` |
| Temporal workflow | the `decide` activity fails without retry, the stage becomes `approval_refused`, and the workflow keeps waiting |
| Command line | `Refused: <message>`, exit code 1 |

The ledger's own `separation_of_duties` refusal still exists as a second defence, and `tests/test_close_decide_authz.py`
holds the cases.

## 5. The ledger: `close/ledger.py`, `services/ledger-go`

`Ledger` is a port with two adapters. `MemoryLedger` is the default. `HttpLedger` calls the Go service when
`HR_LEDGER_URL` is set. `tests/test_ledger_contract.py` runs one set of rules against both; the Go half runs
when `LEDGER_TEST_URL=http://localhost:8090` is set with `make ledger` running (continuous integration does this).
`make test-ledger-months` builds the Go service, starts it, runs that contract file and
`tests/test_close_months_go_ledger.py`, and stops it.

The rules: another organization's entry is `not_found`; an entry's preparer cannot post it
(`separation_of_duties`); a period with drafts cannot close (`open_drafts`); a closed period refuses changes
(`period_closed`); a retried post returns the stored entry; a replay of an entry id with a different entity, period,
source, memo or lines is `id_conflict` (`_same` in `close/ledger.py`, `Draft` in `services/ledger-go/ledger.go`).
Both adapters also hold the year-end to two rules about
shape and order (section 18):

- At draft, an entry whose source starts `year_end_closing:` may touch only revenue, expense and retained-earnings
  accounts, else `invalid_closing_entry`.
- At the close of the fiscal year-end period (`LEDGER_FISCAL_YEAR_END_MONTH`, default 12; the Python `MemoryLedger`
  takes the same default), every revenue or expense account the year's posted entries touched must have a closing entry
  as its latest posting, else `year_end_closing_required`.

The ledger takes the account type from the account number, never from the caller.

In production: the ledger holds the balances and refuses to close the year while any income or expense balance is
non-zero.
In this demo: the rule is shape and order, not a balance proof, because the ledger holds postings but not opening
balances (the opening trial balance lives in the books), so it cannot check that a closing entry clears an account or
posts the right amount to retained earnings.

Two more limits: the ledger sees only the accounts posted entries touched (an account whose postings net to zero but
which no closing entry names keeps the period from closing until one does), and one year-end month applies to every
entity.

## 6. Delegation: `harness/delegation.py`

The agent never forwards the user's token to the ledger. `exchange` mints a new five-minute token per call (token
exchange, Request for Comments (RFC) 8693): audience is the ledger only, scope is the one scope the call needs, `sub`
is the person and `act.sub` is the agent acting for them. The Go service checks the signature and its algorithm,
issuer, expiry, audience, scope and that an `act` claim is present. An analyst asking for `ledger:post` is refused
before any request is sent.

In production: the identity provider performs the exchange and signs with a private key (the RS256 algorithm),
verified against its published keys. In this demo: the application mints the token with a shared development secret
(the HS256 algorithm), because the demo runs with no identity provider.

## 7. The tool server over Hypertext Transfer Protocol (HTTP): `mcp_server/http.py`

The same registry served over the Model Context Protocol (MCP) as an Open Authorization (OAuth) 2.1 resource server:
protected resource metadata (RFC 9728), audience-bound tokens (RFC 8707), a scope per tool. Decision record:
[adr/0011](adr/0011-mcp-oauth-resource-server.md).

## 8. The feedback loop: `close/feedback.py`, `evals/`

When the controller rejects an entry with a note, `record_rejection` stores the entry and the note as a
candidate case. A person promotes it into `evals/close/datasets/close_scenarios.jsonl` with the behaviour expected
next time. Nothing is promoted automatically, because a rejection may be the controller's mistake.

`evals/close/test_close_scenarios.py` runs 26 scenario months through the real graph and scores each against an answer
key written from the accounting rules, not copied from the program's output. The 26 fall in 12 categories in the
dataset: person 4, blocker 4, entry 3, injection 3, year_end 3, timing 2, duplicate 2, and one each of clean,
composite, feedback, pii and misleading. Scenario books are built by `evals/close/close_books.py`: a clean month plus
named mutations. Three invariants hold on every scenario: each proposed entry balances, every dollar figure in the
model's text appears in the computed findings, and every explanation cites a source. The first run of this suite found
a real defect (a period closed although one entry could not be drafted); `close/graph.py` `post` now keeps that period
open.

## 9. The close calendar: `close/workflow.py`

`MonthEndCloseWorkflow` is the Temporal workflow around the graph. It runs `prepare`, then waits for an `approve`
signal with a timeout (three days by default), escalating on each timeout and ending `expired` after the last one. A
decision the service refuses (section 4) is not retried: the stage becomes `approval_refused` and the workflow keeps
waiting for a permitted approver. Its history holds ids only, never tokens; each activity rebuilds the principal when
it runs, so a role revoked during the wait is caught at approval. The workflow id is `close-<org>-<entity>-<period>`,
so a second start for the same period is rejected unless the first run failed. Why Temporal owns the wait and
LangGraph the step: [adr/0010](adr/0010-temporal-owns-the-close-calendar.md).

## 10. Other agents and frameworks

- **Agent-to-agent (A2A):** `a2a/app.py` (the server) and `a2a/protocol.py` (the card, task shapes and replies) serve
  an agent card and JSON Remote Procedure Call (JSON-RPC) `message/send` and `tasks/get`. A task is a graph thread;
  `input-required` means the package is waiting for an approver. Its token audience differs from the tool server's, so a
  token for one is refused by the other.
- **LangChain:** `harness/langchain_tools.py` `as_langchain_tools` turns each registered tool into a `StructuredTool`
  whose body calls `run_tool`. A LangChain agent gets the same policy check, approval gate and audit as the graph; the
  adapter never approves on its own.

## 11. Monitoring: `observability/`

One close is two operations, so it is two traces joined by a link. `service.start_close` runs inside a `close.prepare`
span and `decide` inside a `close.decide` span, each with the organization, entity, period, thread id and user id. The
prepare span's trace id and World Wide Web Consortium (W3C) `traceparent` are stored in the graph state, so a decision
days later opens a new trace with a span link back to it (a link, not a parent: the two are not one request). Both
`status` and the report carry `trace_id`; `make close-demo` prints no trace id, and `uv run python -m
finance_agents.close run --trace` prints `Trace: <id>`.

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

What is never in a span: a memo, a vendor name, an amount, a card number, a token. Privacy is unconditional, in every
process that exports (the API, the A2A and tool servers, the command line, the Temporal worker helper): graph node
inputs and outputs are hidden, exception and status text is stripped to the exception type, a failed tool call is
exported as a stable error code only (the full error stays in the audit row), and the tool spans leave out the `memo`,
`lines` and `source` arguments (entry ids, entities and periods stay). `tests/test_close_tracing.py` closes a
month whose bank memos hold a card number and an injection and searches every span attribute and event for them.
The Go ledger gets the trace id by a `traceparent` request header and writes `trace_id` on its request log line, so
`grep <trace id>` on the ledger log finds the calls one close made (seen live: the three draft calls of the run above
carried that run's trace id; its post calls carry the decide trace's).

| Metric | Labels | Counted |
|---|---|---|
| `close_runs_total` | `status`: closed, open, blocked, failed | once, when a run reaches its report |
| `close_findings_total` | `kind` (those `close/agents/` assign), `treatment` (entry, timing, human, explain) | with the report |
| `close_explanations_withheld_total` | none | with the report |
| `close_guardrail_hits_total` | `kind`: injection, redaction | where `close/presentation.py` `_guard` writes its audit row |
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
Prometheus, with the alert rules next to the service. In this demo: the local collector, Phoenix and an in-process
registry, because one developer and no cloud run exist here.

## 12. The controller's screen: `apps/web/src/pages/ClosePage.tsx`

The approval step has a screen at `/close` in the web app (the app is called Ledger Desk; its header carries Home,
Close, Ask and Documents, `components/AppShell.tsx`). `ClosePage.tsx` (355 lines) holds the page's state and lays out a
three-pane workspace; the pieces are in `apps/web/src/components/close/`:

| Pane | Piece | What it shows |
|---|---|---|
| Left | `PeriodRail.tsx` | The entity and its months, each with a state badge (Not started, Awaiting approval, Open, Closed, Blocked, Failed), who prepared and decided it, its one-line note, and "Generate another month...". |
| Centre | `CloseHeader.tsx`, `CloseNotices.tsx`, `CloseStartForm.tsx`, `CloseEntryCard.tsx`, `FindingCard.tsx`, `ExplanationCard.tsx`, `JournalTable.tsx`, `BalanceTable.tsx`, `PostedEarlier.tsx`, `ReviewExtras.tsx`, `EntriesOverview.tsx`, `CloseResult.tsx`, `SourcePanel.tsx` | The close as one document: title line, then Blocks the close, Entries to approve (each a card with Approve and Reject on it), Needs a person, Variance explanations, Timing with no entry; after the decision, the result. |
| Right | `GateRail.tsx` | Four status tiles, the "Next step" sentence, decision progress, "Submit decision", "Approve all remaining", "Run the close again" and the keyboard help. On a narrow screen the rail becomes a bar fixed to the bottom. |

`SummaryStrip`, `DecisionBar` and `RunDetails` no longer exist; their jobs moved to the tiles and the title line, the
rail, and the engineering drawer below. The data and focus logic is in the hooks `src/lib/useCloseReview.ts`,
`src/lib/useFocusRequest.ts` and `src/lib/useStartChoice.ts`. The request state machine is `src/lib/closeFlow.ts` (no
API calls, no rendering), and the decision rules are pure functions in `src/lib/closeDecision.ts`; the rail's sentence,
tiles and the state badges are `src/lib/closeGate.ts`. The page calls four routes in `api/routes/close.py`:
`GET /close/periods` lists the entities and months that can be chosen, with where each stands (`state`, `thread_id`,
`prepared_by`, `decided_by`; contract in [CONTRACTS.md](CONTRACTS.md)), `POST /close` starts a close,
`GET /close/{thread_id}` reads it, and `POST /close/{thread_id}/decide` posts the decision. The approver is always the
principal in the bearer token; the body has no field to name one and refuses extra fields. Another organization's thread
answers 404 with the same body as an unknown thread. A refused decision (section 4) answers 403 or 422 with
`{"detail": {"code", "message"}}` and leaves the close waiting.

**How a month opens.** The home page's cards and any link of the form `/close?entity=acme-us&period=2026-11` go through
one function, `openMonth`: when the month list says the month already has a close, that close opens by its thread
(`?thread=` in the address); when it has none, the close starts. The same function runs when a month is clicked in the
rail. The link is read once, after the month list has loaded, so a reload does not start a second close. The three
entities (`acme-us`, `acme-retail`, `acme-labs`) are in the rail's entity list; in local mode with the offline stand-in model the API
seeds closes at start-up ("Where a month stands, and the seeded history"), so most months open on a close that already exists.

The page is built so a controller can decide quickly without being able to decide carelessly:

- **Where each month stands.** The rail's badges come from `state` in `GET /close/periods` (`periodBadge` in
  `src/lib/closeGate.ts`); an absent state shows no badge. On a narrow container the rail is two pickers (entity and
  month) at the top, the month list carrying the same words.
- **The answer first.** The title line (`CloseHeader.tsx`) gives the entity, the month, the status in plain words, whether
  the books are sample or generated, and who prepared the close and, after a decision, who decided it (`decided_by` on
  the report). Four status tiles in the rail count what needs attention; a tile with a count above zero jumps to its
  section, and a blocker count above zero is red.
- **One sentence for what is next.** The rail's "Next step" box (`pendingGate` and `reportGate` in
  `src/lib/closeGate.ts`) names the first reason that applies, in this order: posting now, identity unknown, the signed-in
  user prepared the close, blockers, nothing to approve, a rejected entry without a reason, entries left to decide, and
  finally "Ready to submit: N approved, M rejected". After the decision it says "Closed" or what must happen first.
- **Triage, not a flat list.** Blocks the close, entries to approve, needs a person, then explanations and timing, each
  with a count. A finding the guardrail flagged carries a badge.
- **Approve and reject on the entry.** Each entry is a card (`CloseEntryCard.tsx`): its memo, the amount, why it was
  drafted, then, opened, the journal and a source button. Approve and Reject are buttons on the card; Reject opens a
  required reason box and "Save rejection and continue". After each decision focus moves to the next undecided entry,
  then to "Submit decision". A package with no entries shows one button, "Confirm close with no entries", which sends an
  empty decision.
- **Explanations as prose.** A variance explanation is paragraphs and bullet lists with its `[n]` markers turned into
  numbered chips that open the source (`src/lib/closeProse.ts`, `ExplanationCard.tsx`). The page renders no explanation
  whose figures are absent from its evidence; an explanation that failed verification shows "Withheld", never its text.
- **Accountant's notation.** Balances read "$9,400.00 Cr", never a minus sign (`drCr` in `src/lib/money.ts`);
  accounts carry their names; the ledger's refusal codes and the decision door's (`not_permitted_to_decide`,
  `preparer_cannot_decide`, `invalid_decision`) are translated into plain words (`REFUSALS` in `src/lib/close.ts`).
- **Choose the entity and month from lists.** The rail lists them (above). With nothing on screen, the centre shows
  `CloseStartForm.tsx`: the month's note and what preparing does in three steps. "Generate another month..." opens a month
  picker limited to the range the route reports (`src/lib/periods.ts` holds the range check and the default, 2026-11). If
  the route is missing or fails, the rail is not drawn and the form falls back to two text inputs, entity and period, and
  the server still validates them. A generated month shows "Generated books" on the title line; its hint says the books were made up from a fixed seed.
- **A hint on every control and term.** `components/Hint.tsx` has four named variants: `TermHint` (plain words or a
  badge, a tab stop), `PassiveHint` (text inside a button or summary, opens on hover and tap, not a tab stop),
  `ControlHint` (an enabled control, which gets `aria-describedby`) and `ControlHint` with `disabled` (the wrapper is
  the tab stop and takes the tap, because a disabled control gets no events of its own). A hint shows a plain-words
  sentence on hover, on keyboard focus and on tap, and Escape dismisses it. The sentence is tied to its control with
  `aria-describedby` and is placed by
  `src/lib/hintPlace.ts` under the control, or above when there is no room, kept inside the window. A disabled control
  (the submit button, "Approve all remaining", a preparer's locked entry) is wrapped so the hint can still be read, and
  the hint says why it is disabled. All the wording is one typed map, `src/lib/hints.ts`; `src/lib/hints.test.ts`
  fails when a hint is over 140 characters, when a component names a key that is not in the map and when a key is
  unused. Terms carry a dashed underline, because a dotted underline means "opens the record behind this figure".
- **Developer details are behind the Engineering view switch.** The switch in the header (`EngineeringSwitch.tsx`, state
  in `src/lib/engineering.ts`, stored in the browser's `localStorage` under `hr-engineering`, off by default; children of
  `EngineeringOnly.tsx` render only when it is on) adds to this page: the entry ids on each card, the anomaly scorer's
  name on the "worth a look" sources, and a "How this was prepared" button on the title line. The button opens a
  right-side drawer (`CloseEngineeringDrawer.tsx`, a native modal `<dialog>`, never inline): the agents in order with what
  each did and whether it is code, a model or a person, the run details (agent version, release, trace id with a copy
  button), each entry's id and posting outcome, the explanation checks and the anomaly scorer. It shows only what the API
  returned. Escape closes it and focus returns to the button.
- **Every figure opens its source.** A figure opens a panel with the record it was computed from, in a native modal
  `<dialog>` (`SourcePanel.tsx`: the browser's own focus containment, inert background and Escape; its evidence rows
  are built in `src/lib/closeSources.ts`).
- **Journal entries as debit and credit columns**, with totals and a balanced indicator computed in integer
  cents (`src/lib/money.ts`).
- **Keyboard review.** `j` and `k` move, `a` approves, `r` rejects and moves focus to a required note; Ctrl+Enter saves
  the note and Escape cancels the rejection. "Approve all remaining" stays disabled until every entry has been opened once
  (`src/lib/close.ts`). The rail's "Keyboard shortcuts" button lists the keys.
- **Separation of duties before the click.** If the signed-in user prepared the entries, the controls are
  disabled with the reason shown (`separationBlock` in `src/lib/closeDecision.ts`) and the rail offers no submit button;
  the "Next step" sentence names the person to switch to. If the screen could not read who is
  signed in (the identity read failed), approval is locked too, with the reason "We could not confirm who is signed
  in" and a reload prompt: an unknown identity locks, it never unlocks. The server still refuses a preparer's decision
  (the decision door, then the ledger); the screen does not rely on itself.
- **Already posted.** Entries an earlier run posted (`posted_earlier`) show in their own "Already posted" section, with
  no controls: they are history, not a decision. The section also shows on the final result, after the decision.
- **The result names the reasons.** After a decision the result lists each entry as Posted, Refused, Rejected or Not
  posted, with the ledger's outcome in plain words. A rejected entry shows the reason typed in this session, or, when the
  page was reloaded, the `rejection_note` the report kept (redacted by the server).
- **Quick persona switches.** The page reloads the thread when the persona changes. Every request (load, start,
  decide) is one generation-numbered transaction in `CloseFlow.run` (`src/lib/closeFlow.ts`, built on
  `src/lib/latestOnly.ts`): only the most recently started one may apply its result, success or failure, so a slow
  answer for the previous persona cannot overwrite the current one. The load is a single transaction, `loadWork`:
  who is signed in (`GET /me`) and the package are fetched together and applied together, and a persona switch
  forgets both first, so the new person never sees the previous one's controls even when the package arrives before the
  identity.
- **Nothing optimistic.** Money actions wait for the server.
- **Tests.** `npm test` in `apps/web` runs 81 tests under `node --test` (the pure logic in `src/lib/`, including
  `closeFlow`, `closeDecision`, `closeGate` (the "Next step" order, the tiles and the state badges), `closeProse` and the
  contract mirrors in `src/lib/schemas/`), then 14 component tests under vitest with happy-dom, in four files:
  `src/components/Hint.dom.test.tsx` (five: the four hint variants, including a tap and a focus on a disabled control),
  `src/components/close/ExplanationCard.dom.test.tsx` (two: paragraphs, a real list and numbered chips that open their
  source; a withheld explanation shows no text), `src/pages/ClosePage.dom.test.tsx` (six: an empty package confirmed by
  another approver, the preparer told why they cannot decide, entries posted earlier shown as history on the package and
  the final result, a persona switch never showing the previous persona's controls, and an older request that fails late
  changing nothing) and `src/pages/HomePage.dom.test.tsx` (one: each home card links to its screen). Counts as run on
  2026-12-11; the 2026-12-10 run was 66 and 11 on the earlier screen. No test covers the header shell, the Engineering
  switch, either drawer, the rail's month list, the Ask page, or `/close?entity=...&period=...` opening a month.
- **Before and after, computed by the server.** Each entry shows the balance of every account it touches
  before and after that entry, with account names; the screen only formats integer cents. Each entry's
  source panel shows the finding it came from, as the redacted copy the guardrails produce.

How the screens were checked: the redesigned screens were looked at in Playwright screenshots in Chromium, at desktop and
phone width, in light and dark mode, and by the component tests above. They were not tested with a screen reader, on real
touch hardware, or in Safari or Firefox.

In production: the controller signs in as themself through Amazon Cognito, any API task resumes the thread from a
durable Postgres checkpointer, and entries post to a ledger service on durable storage.
In this demo: a persona switcher in the header (alice prepares, carol approves); the API opens the Postgres checkpointer when the
database answers (`close/wiring.py` `startup`, called from the API lifespan) and otherwise keeps a per-process
`MemorySaver`, because the close must run with the database down.

`docker-compose.yml` runs the Go ledger and points the API at it with `HR_LEDGER_URL`; unset, the API uses the in-memory
ledger. The Terraform does not deploy the ledger (see the deployment matrix in `infra/terraform/README.md`), so an API
task in the cloud as written would keep its ledger in process.

## 13. Pinned tool contracts: `mcp_server/lock.py`, `mcp_server/catalog.py`

A tool's contract is what a caller relies on: its name, description, input and output schema, risk, idempotency and
whether it stores a row (`contracts.py` `ToolSpec`). A tool is advertised as read-only only when its risk is read and
it stores nothing, so `propose_journal_entry`, which saves a draft, is not. A model chooses tools from that text
alone, so a changed description can carry instructions (tool poisoning). `mcp_server/tools.lock.json` holds a hash of
each of the 11 contracts (the 8 close tools plus `calculator`, `create_ticket` and `facts_sql`; `search_documents` is
in both sets), and both tool servers refuse to start if a tool differs from it, naming the tool. `make mcp-lock`
rewrites the lock after a reviewed change. Descriptions are checked for hidden characters and instruction-like
phrases, and tool results are scrubbed with the same check the close uses on memos. The finance policies are readable
as `policy://` resources only by principals the reader filter allows, and two prompts tell a client's model to state
no figure a tool did not return. Decision record: [adr/0012](adr/0012-tool-contracts-are-pinned.md).

## 14. Model routing and usage: `gateway/routes.py`, `observability/usage.py`

One table maps each task to a model tier, with the reason on the row: understanding and verifying go to the small
model, planning and the text a controller reads go to the large one, and a task that would decide money has no route
and raises. An unknown task also raises. Every model call is recorded once: call and token counts by use case, task
and model, a span, and one audit row carrying the organization and, when a rollout assigned one, the version and
cohort. Organization is not a metric label, because one series per customer grows without bound. The demo month's
flagged variance costs two calls: the Analyst's draft and the verifier's check.

In production: prices from the provider's current price sheet and a budget alarm per organization.
In this demo: token counts are estimates and prices are unset, because no paid model is called.

## 15. Where to look first: `close/anomaly/`

The package holds `features.py` (the line, the statistics, the seven features), `model.py` (the two scorers and the
plain-word reasons), `ranker.py` (which history, which scorer, what the controller sees) and `synthetic.py` (the
seeded history). A small statistical model ranks flagged variances and lists up to five lines nobody flagged, labelled
as a model's suggestion. It changes nothing: the threshold in `checks.flux` still decides what is flagged, and the
package without its `attention` fields is identical with the scorer on, off or missing. Each score carries reasons
built by code from the books ("first payment to this vendor", "posted on a Saturday"). The scorer is a median-based
baseline in plain Python, or scikit-learn's isolation forest behind the optional `ml` extra. Agents can call it as the
`score_anomalies` tool, through the same tool door as every other tool: it is on both tool-server transports (scope
`close:read`) and the LangChain adapter, and its contract is pinned. The result names the scorer, its version and the
history it was fitted on. `make close-demo` prints the unflagged lines under "Worth a look (a model's suggestion; it
changes nothing)".

Measured on synthetic data only (10 seeds, fitted on 16 months, scored on the next 8, top 5 lines a month
shown): the forest with all features found 96% of planted anomalies (range 88% to 100%), the amount-only
baseline 71% (58% to 81%); random order has 5% precision. The forest on the amount alone did no better than
the baseline, so the gain is the added features. It finds fewer ten-times-typical lines than the baseline
(14 of 18 against 18 of 18). Decision record: [adr/0013](adr/0013-ml-ranks-attention-never-numbers.md).

In production: fitted on the entity's own posted history and calibrated on what its controller confirms.
In this demo: fitted on synthetic history from a seeded generator, because there is one real month.

## 16. Regression gate: `evals/gate.py`

`make eval-gate` (`evals/gate.py`) runs the offline suites, builds a scorecard (pass counts per category, each
dataset's row count and hash, every passing case, the agent version) and compares it with the committed
`evals/baseline.json`. It fails, naming the cases, when a category's pass rate falls, when a case that passed no
longer passes, or when a dataset lost rows. Improvements pass with a note to run `make eval-baseline`, after which a
person reviews and commits the new baseline. This is what holds a promoted rejection: once a controller's rejection
becomes a scenario row and enters the baseline, a later change cannot quietly break it.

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
(`year_end_closing_required`; refused by the Python `close_period` tool and by both ledgers, the in-memory one and the
Go service, which read the account type from the account number; section 5 states the rule and its limit: shape and
order, not a balance proof). A second close of the same period computes the closing entry, income and expense accounts
into retained earnings, from the trial balance after the adjusting entries, and the controller approves it as its own
package. The package's summary says whether the year is a profit, a loss or break-even; a break-even year has no
retained-earnings line, so nothing goes to retained earnings. No closing entry is proposed while a blocker is open or
an adjusting entry is still a draft, and the preparer cannot decide it (section 4). Tax provisions, audit adjustments,
consolidation and information returns are out of scope ([DISCOVERY.md](DISCOVERY.md)).

The two runs in order (the repository's docs use no diagram language, so this is a numbered sequence):

1. Controller starts the close of the year-end period. Close service: run 1 reconciles and drafts the adjusting
   entries; no closing entry yet.
2. Controller approves the adjusting entries. Ledger: they go from draft to posted.
3. Anything asks the ledger to close the period. Ledger: refused with `year_end_closing_required`; the period stays
   open.
4. Controller starts a second close of the same period (a new thread). Close service: run 2 finds every adjusting entry
   already posted and carries them as `posted_earlier` (read-only); it drafts the closing entry from the trial balance
   after them.
5. Controller approves the closing entry as its own package. Ledger: it goes from draft to posted.
6. The period is closed: the ledger now allows it.

A month with no adjusting entry skips steps 1 to 3.

An entry posted in run 1 that run 2's checks do not rediscover (the source list changed between the runs) is not
noticed by `YearEnd`, but it is caught before the period closes: the `close_period` tool applies every posted entry
of the period to the books and recomputes the closing lines, and refuses while any are left
(`close/year_end.py` states both cases in full):

- Changed proposal (the invoice's amount changed): run 2 drafts a second adjusting entry with a new id beside the
  posted one and holds the closing entry. Approved, the expense is counted twice and the closing entry later drafted
  from the books plus the new entry leaves a balance, so `close_period` is refused; rejected, it stays a draft and
  `close_period` is refused while a draft exists. The period stays open either way.
- Removed proposal (the invoice is gone): run 2 drafts the closing entry from the static books alone, and approving it
  posts that wrong entry. `close_period` then finds account 6200 still holding $2,400.00 and refuses with
  `year_end_closing_required`; the report's status is `open` and its reason names the refusal, and the period stays
  open. The report's adjusted trial balance covers only that run's entries, so it shows the income statement cleared.
  Pinned by `test_a_posted_adjustment_run_two_does_not_rediscover_leaves_the_year_open`
  (tests/test_close_year_end_workflow.py).

In production: a wrong posted entry is corrected by a reversing entry through the ledger, and the closing entry is
computed from the ledger's own trial balance.
In this demo: nothing corrects or reverses the wrong entry automatically, and the period stays open until a person
fixes the ledger, because the demo ledgers have no reversal or void door.

In production: the accounting system's trial balance already includes posted entries.
In this demo: unadjusted books plus the entries the ledger returns, because each month's books are static, committed
or seeded.

## 19. Memory from earlier closes: `close/memory/`

The package holds `store.py` (the row, the port, the in-memory and Postgres adapters), `patterns.py` (cleaning,
figure masking, the pattern) and `service.py` (remember, recall, erase, permissions). The close remembers what a controller decided, per
organization and entity, and shows it next time: a rejection with its note, each entry approved and posted, and an
accepted variance explanation. They appear as "From earlier closes" beside the entry ("approved 3 times before",
"rejected last month, note: ..."). Memory informs and never decides: it cannot change which entries are proposed,
their amounts, a finding's treatment, or whether approval is required, and a test requires the package minus its
memory fields to be identical with memory empty, full or failing. A note that reads like a rule is kept as a note,
because a person promotes rules. Notes are redacted before they are stored and again when recalled, remembered figures
are masked so they cannot widen the number gate, only a controller's decision writes memory, and an admin can list and
erase it. Decision record: [adr/0015](adr/0015-memory-informs-never-decides.md).

In production: Postgres (`close_memory`) behind the same port.
In this demo: an in-memory store unless Postgres is selected, because the close must run with the database
down; memory then lasts one process.

## 20. Starting a close from an event: `events/`

A "books ready for period" event can start the close. The producer sends one small message (ids only) to a queue; a
worker rebuilds the user's permissions from the id at that moment and starts the close under the same deterministic id
as the Temporal workflow. A message delivered twice starts nothing new. A malformed message is returned until the
queue moves it to the dead-letter queue; a ledger or network failure is retried with growing delays and then
dead-lettered; a refusal (unknown user, a viewer, a closed period) is written as an `event` audit row, as is each
dead-letter, and acknowledged, not retried, because a refusal is an answer. `make events-demo` shows all of it
offline, including a redrive. Decision record: [adr/0014](adr/0014-events-start-the-close.md).

In production: Amazon Simple Queue Service (SQS) with a dead-letter queue and alarms
(`infra/terraform/modules/queue`), and the worker starts the Temporal workflow.
In this demo: an in-memory queue that keeps the visibility-timeout and redrive behaviour, and the worker calls
the graph in the same process, because the demo must run with no cloud account.

## 21. Versions as cohorts, and replay: `close/versions.py`, `close/runlog.py`, `evals/close/replay.py`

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

OpenTelemetry with Phoenix is the monitoring path (section 11). LangSmith is an opt-in second trace sink, off unless a
flag and a key are both set; for the close it hides each step's inputs and outputs. LangGraph Studio (`make studio`,
`langgraph.json`, `studio.py`) steps through the close graph offline: the run stops at the approval, and resuming as a
different admin closes the period, while resuming as the preparer leaves every entry a draft. Studio runs whatever
principal is typed and bypasses the token check and the decision door (`service.decide` is not on its path, so only
the ledger's refusals apply); it is a developer tool and must never be exposed.

## The agent version

`CLOSE_AGENT_VERSION` in `close/__init__.py` (today `close-agent-demo-2`) is on every package, report and root span,
and the regression gate's baseline records it (`evals/gate.py` reads the constant; `evals/baseline.json` names it). It
is a label bumped by hand when the close's behaviour changes; nothing checks that it moves with the code, and the gate
only reports a difference between the baseline's label and the constant.

## Guardrails

What the close does with untrusted memos, vendor names and the controller's note, and the checks on the model's
text, are listed with their tests in [GUARDRAILS.md](GUARDRAILS.md) under "Month-end close".

## What is not real

- No cloud run: the Terraform is validated, not applied, and no model call here used Amazon Bedrock. The demo uses the
  offline model stub (an extractive writer and a substring verifier).
- The close's checkpoints are in Postgres only in the API, and only when the database answers at startup; the command
  line, the tests, the A2A and tool servers and the Temporal worker helper keep a per-process `MemorySaver`. The
  ledger is in memory unless `HR_LEDGER_URL` names the Go service (docker compose sets it for the API), and the Go
  service itself keeps entries in memory. The Terraform does not deploy the ledger. The audit log is in memory unless
  the stack is up.
- Months: the demo has seventeen committed months for three invented entities (`acme-us` May to December 2026,
  `acme-retail` July to November, `acme-labs` September to December) and synthetic months from 2025-01 to 2027-12. A
  generated month contains no blocker; acme-retail November is the one committed month that blocks the close.
- The seeded history is made by the offline stand-in model, not a language model, and by the demo's own alice and
  carol. After the in-memory ledger restarts while Postgres keeps its idempotency keys, a fresh close's posts return
  the cached success and post nothing (the item below on idempotency keys): the period list then shows the month as
  not started, never as closed, and the seed logs a warning naming the month. Restart both, or clear the keys.
- A clean month closed before any entry of its organization was posted cannot be proven against the ledger and lists
  as not started (rule 2 in section 3); the seed always posts first, so the demo does not hit it.
- The books carry no reconciling item from the month before (the `reconcile_bank` shortcut in `close/checks.py`), so
  every month's bank statement opens at the books' opening balance. September's uncleared check and October's short
  deposit therefore never reach the next month's statement, and a check that clears in a later month would block it.
- A month's income and expense balances are that month's activity, not the year to date (the shortcut in
  `close/month_assembly.py`), so December's closing entry closes December's activity.
- `tests/test_close_months_go_ledger.py` closes every committed month of the three entities and six generated months (the first
  generated December, the first month that plants nothing, and four chosen with a fixed seed) through the real graph
  against the Go ledger, each under a fresh organization, and checks each month's outcome; it also closes December
  twice and replays it a third time. It runs when `LEDGER_TEST_URL` is set (`make test-ledger-months`; CI sets it) and
  skips otherwise. The other generated months are closed through the in-memory ledger only.
- The demo ledger locks only the period that was closed. Closing December closes December; an earlier month of the
  year that was never closed still accepts a posting, and nothing stops posting to a month after its year has closed.
- A clean month, August 2026, was driven in a browser through "Confirm close with no entries" on 2026-12-10, and a
  generated month (March 2025) was driven in a browser too. That is one pass each, not a recorded test.
- The screen (the three-pane close, the header shell, the Engineering view, Home and Ask) was not tested with a screen
  reader, on a real touch device, or in Safari or Firefox. It was checked in Chromium with Playwright screenshots at
  desktop and phone width, light and dark, and by component tests. Those run in happy-dom, a simulated browser, so a tap
  there is a dispatched click, not a touch. Each hint adds a keyboard tab stop where the control it explains is disabled or a term.
- The Temporal workflow was tested on Temporal's time-skipping test server, not a deployed cluster.
- Live trace export was verified once, on 2026-12-10, with `docker compose up -d otel-collector phoenix` and
  `HR_LEDGER_URL=http://localhost:8090 uv run python -m finance_agents.close run --trace`: the collector reported 25
  spans, Phoenix listed them under `multi-agent-finance`, and the Go ledger's log carried the same trace id. The A2A
  and MCP entry points, the Temporal worker helper (only the test server) and the alert rules were not run live.
- A real model ran the close once, on 2026-12-11, through the Anthropic API (`make close-demo-live`), not Bedrock:
  docs/LIVE_RUN_2026-12-11.md has the output and the two defects that run found. One month, one variance, one run.
- The anomaly model's figures are from synthetic data with anomalies planted by the author, not from real books.
- The second-model check of explanations (`evals/close/judge_variance.py`) has never been run against a live model.
- LangSmith tracing was configured and never run; nothing was sent to it. The Studio server was run locally and driven
  through its interface for programs, not its web page.
- The SQS adapter was tested against a stubbed client, and the queue Terraform module was validated, never applied.
- The cohort report, the replay and the run log use simulated runs; none of their figures describe real use.
- The retrieval figures in section 17 come from 15 questions written by the author of the test.
- The tool runner's idempotency keys persist in Postgres while the demo ledger is in memory, so after a restart with
  the database up a repeated post can return a cached success without posting. Run the Go ledger or clear the keys;
  production keeps both in durable stores. The compose stack runs the Go ledger for the API, which avoids this there;
  the command line and the tests still use the in-memory ledger.
- No load or latency figure is claimed anywhere in this slice.
