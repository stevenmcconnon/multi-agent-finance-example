> File paths in this record predate the 2026-12-10 restructure: `close/team.py` is now `close/agents/*.py` and `close/presentation.py`; the `close/graph.py` entry points are in `close/service.py`, `wiring.py` and `reporting.py`; `api/app.py` routes are in `api/routes/`; `agent/` is `filing_assistant/`; `evals/suites/` and `evals/*.py` moved under `evals/close/` and `evals/rag/`. A later restructure moved more: `filing_assistant/team.py` is now `filing_assistant/agents/*.py` and `filing_assistant/evidence.py`, and the filing assistant's entry points, wiring and citation numbering are in `filing_assistant/service.py`, `wiring.py` and `citations.py`; `close/anomaly.py` and `close/memory.py` are the packages `close/anomaly/` and `close/memory/`; the tool input and output models moved from `close/tools.py` to `close/tool_contracts.py` and `close/tool_support.py`.

# Ponytail audit 2026-12-10 (month-end close slice)

Scope: everything added on the `month-end-close` branch. `services/finance_agents/close/`, `a2a/`,
`mcp_server/http.py`, `harness/delegation.py`, `harness/langchain_tools.py`, the `audience` change in
`harness/identity.py`, `services/ledger-go/`, `services/recon-rs/`, the close suites under `evals/`, their tests,
and the documents that describe them. The earlier audits' findings are not repeated.

Method: three read-only reviewers (close core; edges and authorization; Go, Rust, evaluations and documents),
each required to reproduce a finding or cite exact lines. Fixes were then applied test-first: the test was seen
to fail for the stated reason before the change. Checks after the fixes: `ruff format`, `ruff check`, `mypy`,
`pytest tests evals/suites` (416 passed, 10 skipped at that point), `go test -race`, `cargo test`, and the
ledger contract test against the running Go service (10 of 10). Counts at the end of the day are in the last
section.

## Must fix

**1. Two identical same-day items became one entry and the period closed short** (`close/team.py`)
- Problem: a finding id, and the source an entry id is hashed from, was `kind:date:amount`. Two \$35.00 bank
  fees on one day produced the same entry twice in the package, one posting in the ledger, status `closed`,
  and a report whose adjusted cash disagreed with the ledger.
- Fix: the second occurrence gets a `#2` source suffix at every producer (bank, payables, prepaid).
  Test `test_two_identical_same_day_fees_*`, scenario `two_identical_bank_fees`. **APPLIED.**

**2. "The model never produces a number" rested on a second model** (`close/team.py` `Analyst._explain`)
- Problem: with a verifier that answered grounded, the text "rose \$9,999.00" entered the controller's package.
- Fix: a check in code before the verifier. Every figure in the draft must appear in the evidence, or the text
  is withheld. Test `test_a_figure_not_in_the_evidence_is_withheld_even_if_the_verifier_agrees`. **APPLIED.**
  `shortcut:` it compares digits only, not sign or spelled-out numbers.

**3. Nothing tied the cash list to the ledger's cash account** (`close/team.py` `Reviewer.check`)
- Problem: \$100,000.00 added to ledger cash and taken from equity kept the trial balance at zero; the bank
  reconciliation proved against a cash list that was not the ledger, and the period closed.
- Fix: a blocker finding `cash_does_not_tie_to_ledger`. Scenario `ledger_cash_does_not_tie`. **APPLIED.**

**4. A post that failed midway left drafts stranded and the workflow reported success**
(`close/graph.py` `decide`, `close/workflow.py`)
- Problem: the Temporal retry found no pending approval, returned status `unknown`, and the run ended without
  error with the ledger holding two drafts and one posting.
- Fix: `decide` resumes a thread that is mid-run; the workflow raises if the result is still `unknown`.
  Test `test_a_post_that_dies_midway_resumes_on_retry_and_closes`. **APPLIED.**

**5. The Go ledger server had no read, write or idle timeout** (`services/ledger-go/main.go`)
- Problem: a client that sent headers and never sent its body held a connection open before authentication;
  measured, no response in 20 seconds.
- Fix: three timeouts. **APPLIED.**

## Should fix

**6. Any caller with a thread id could read another organization's close** (`close/graph.py` `status`) — found
by the new permission cases. `status` now takes the principal and refuses another organization, as `decide`
does. **APPLIED.**

**7. A retried start doubled the package** (`close/graph.py` `start_close`) — the same thread id re-ran the
graph on existing state (6 entries, 14 findings). It now returns the existing run. **APPLIED.**

**8. Two token verifiers, and the copy had two bugs** (`mcp_server/http.py`, `harness/identity.py`) — a
list-valued audience crashed, and a token with no organization reached the database. `decode_claims` and
`verify_token` take an `audience`; the copy is deleted. **APPLIED.**

**9. The ledger client did not escape ids in paths** (`close/ledger.py`) — `x/../../periods/acme-us/2026-11/close`
as an entry id sent a request to the close route on the approver's token. Not reachable through a door today.
`quote(value, safe="")`. **APPLIED.**

**10. The ledger client's comment promised a retry that did not happen** (`close/ledger.py`) — transport
errors and 5xx answers now raise the runner's `TransientError`. **APPLIED.**

**11. The agent-to-agent endpoint answered 500** for a malformed message and for a signed token naming an
unknown organization. Now `-32602` and 401. **APPLIED.**

**12. Accounting wording and classification** (`close/team.py`, `close/checks.py`), each with a test. **APPLIED.**
- A debit whose memo contains "fee" inside another word ("Coffee") was drafted as a bank fee.
- A prepaid term starting next month was ignored; it now goes wholly to prepaid.
- A revenue increase read "Revenue fell" with a negative amount.
- A deposit difference read as money out.
- A 9.98% variance was flagged because the rounded figure was compared.
- A variance whose explanation was withheld vanished from a closed report; it is now carried to a person.

**13. Untested fail-closed branches** — the Go overflow guard (an entry of wrapped totals validated as
balanced with the guard removed), the tool mapping of ledger refusals, missing expiry, wrong issuer, wrong
algorithm, non-local mode, an approver from another organization, a second approval of a closed task, the
policy reader filter, and the match between a tool's risk and its Cedar action group. **APPLIED.**

**14. The Go half of the ledger contract test ran nowhere** — the continuous integration job now builds and
starts the service first. **APPLIED (the workflow file was not run).**

**15. Documents** — four factual errors in `docs/CLOSE.md`, a decision record missing from its index,
placeholder OAuth addresses on the agent card presented as real, and acronyms not expanded in five documents.
**APPLIED.**

## Nice to have

- Deleted with a grep proving no reader: the `events` state channel and its producers, the Reviewer's `held`
  path (unreachable: the propose tool runs the same check first), `Books.status`, a second `usd`, threshold
  parameters nobody passed, `FEEDBACK_SINK`, a retriever parameter, unused scope entries. **APPLIED.**
- `except PermissionError` in `a2a/app.py` could not be proven unreachable. **LEFT.**
- A rejected entry stays a draft, so the period cannot close until a person resolves it in the ledger; there
  is no void door. **LEFT, recorded as a `shortcut:` and in `docs/CLOSE.md`.**
- `unexplained_cents` in the bank reconciliation equals bank opening minus book opening, so a check written
  last month that clears this month blocks the close. **LEFT, recorded as a `shortcut:` and pinned by a test.**
- A prepaid term starting mid-month is spread over the calendar months it touches (13 for a 12-month term).
  **LEFT, a policy decision; recorded as a `shortcut:` and pinned by a test.**
- The agent-to-agent endpoint keeps an in-process map of task owners. **LEFT, documented.**

Verdict: the two rules now hold in code and not by convention. A figure reaches the controller only if code
computed it, and an entry posts only under a second person's principal, in Python and in the Go service. The
audit's most serious findings were accounting ones a demo month does not exercise (duplicates, a cash list
that is not the ledger) and one durability one (a retry that reported success).

Not checked: any Amazon Web Services adapter live; a deployed Temporal cluster or a durable checkpointer under
the close; a real model's resistance to injected text (the offline stub cannot be persuaded); the continuous
integration workflow itself; concurrent approvals on one thread.

## Found after the audit, while building on the slice

Work added the same day (guardrails on the close, monitoring, the controller's screen, tool pinning, routing
and usage, the ranking model, memory, events, cohorts and replay, hybrid policy retrieval, year-end) surfaced
more defects in the slice. Each was fixed with a test seen failing first unless noted.

- **Traces leaked the close package.** LangGraph recorded the approval interrupt as an exception whose message
  was the whole package, memos and amounts included; tool spans carried memos and entry lines. Span text is
  now reduced to the error type and those arguments are dropped (`observability/otel.py`).
- **A refused start held the period.** A viewer's start ended `failed` but left a thread under the period's
  deterministic id, so the next permitted caller was handed the failed run; in Temporal the viewer's workflow
  completed and locked the id. A failed run is now replaced, and a workflow whose prepare failed fails.
- **A start that crashed midway returned `unknown`.** It now resumes from the checkpoint, as `decide` does.
- **The tool server declared an output schema and returned unstructured text** on one transport; the other
  passed only because the test fell back to parsing text. One shared helper now returns structured content.
- **`propose_journal_entry` was advertised as read-only** although it stores a draft. `ToolSpec.stores` fixes
  the hint at the root and is part of the pinned hash.
- **The audit redactor turns a string that looks like a card number into a redaction marker, including some
  organization ids written as strings.** The events worker passes the id as its own type. **LEFT** for other
  callers: the redactor is shared with the chat path.
- **The relevance floor drops most right answers on short policy text** (5 of 12, against 11 of 12 with the
  floor off, on 15 test questions). **LEFT**: recorded in decision record 0017, not tuned on 15 questions.

Counts at the end of the day: `pytest` offline 745 passed, 16 skipped; with Postgres, Valkey and the Go ledger
up, 761 passed, 0 skipped. Web tests 28. Eight tools in the close registry, 11 pinned contracts, 26 scenario
months in 12 categories, 11 close permission cases, 17 decision records. Not run: any paid model, any Amazon
Web Services call, LangSmith, a deployed Temporal cluster.
