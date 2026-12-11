# Discovery: how the month-end close slice was scoped

## Purpose

This document shows how the month-end close demo was scoped the way a customer engagement would scope it. It records who is asked, how the current close is mapped, how each step is scored for automation, and what was built first as a result. It also covers rollout, feedback and the differences at year-end. The technical description of the close slice is in [CLOSE.md](CLOSE.md).

In production: a discovery engagement interviews the customer's own controller, staff accountants and system owners and measures their real close.
In this demo: the process map below is a representative small-company close written for the fictional Acme US, because there is no customer; the times in it are illustrative and are labelled as such.

Acme US is a small company with one bank account. The demo closes November 2026 by default; the other months it can close are in [CLOSE.md](CLOSE.md) section 1.

## Who is in the room

| Role | What they are asked | What they sign off on |
|---|---|---|
| Controller (head of accounting) | Which steps cause late closes? Which entries would they never delegate? What does "done" mean for a period? | The scope, the scoring decisions, the policy text the agents may cite, and each move to the next rollout stage |
| Staff accountant | Walk through each step as done today: what is opened, what is compared, what is typed. Where do errors get caught? | The current-state map, and that the checks match how a careful accountant would decide |
| Accounts payable (AP) clerk | How do invoices arrive, get coded and get paid? How often does a payment differ from its invoice? | The AP inputs and the cases that need a person |
| System owner for the accounting system | What data can be read, by what route, and with which permissions? Who can post and lock a period? | The data access, the posting permissions and the period-lock rule |
| Internal audit or compliance | Which controls must hold? What evidence must each entry carry? | The separation-of-duties rule and the audit trail |

## Current-state map of the month-end close

This is a representative close for a small company. The day column is illustrative: it is not measured at Acme US or anywhere else. "In demo" shows whether the slice covers the step.

| # | Step | Who does it today | What they look at | What makes it slow or error-prone | Typical day (illustrative) | In demo |
|---|---|---|---|---|---|---|
| 1 | Cut-off | Staff accountant | Last invoices, receipts and payments near month-end | Items dated in the wrong period; depends on knowing what happened | Day 1 | No |
| 2 | Bank reconciliation | Staff accountant | Bank statement lines against cash postings in the books | Line-by-line matching; transposed digits; timing items mixed with real errors | Day 1 to 2 | Yes |
| 3 | AP subledger tie-out | AP clerk | Open invoice list against the AP control account | Invoices received but not entered; manual totals | Day 2 | Yes |
| 4 | Accounts receivable (AR) tie-out | Staff accountant | Customer balances against the AR control account | Unapplied cash; disputed items | Day 2 | No |
| 5 | Accruals and prepaid expenses | Staff accountant, controller | Expense detail with service periods; unbilled costs | Payments that cover several months are expensed at once; accruals need judgment | Day 3 | Prepaid only |
| 6 | Depreciation | Staff accountant | Fixed-asset schedule | Rule-based but easy to forget; new assets missed | Day 3 | No |
| 7 | Intercompany, if any | Staff accountant | Balances between entities | Mismatched balances across entities; Acme US has one entity | Day 3 | No |
| 8 | Variance review | Controller | Income statement, this month against last month | Reading every account; writing the reason; reasons not tied to evidence | Day 4 | Yes |
| 9 | Journal approval and posting | Controller approves; preparer posts | Each proposed entry and its support | Review depends on one person's time; separation of duties tracked by hand | Day 4 to 5 | Yes |
| 10 | Financial statements | Controller | Adjusted trial balance | Rework when a late entry arrives | Day 5 | No |
| 11 | Period lock | Controller or system owner | Open entries, open reconciliations | Locked too early or not at all | Day 5 | Yes |

## Scoring the automation candidates

Each step is asked five questions. Is the answer rule-based, so that two careful accountants would reach the same result? How often does the step occur? What does a wrong answer cost? Are the inputs available as data? Must a person still decide? A step that is rule-based, frequent and has data inputs is a candidate for deterministic code. A step that needs words or a draft is a candidate for an agent with a person approving. A step that needs judgment, or has inputs only in people's heads, stays human. Cost of a wrong answer sets how much review a candidate gets, and a high cost never removes the person who approves.

| Step | Rule-based | Frequency | Cost of a wrong answer | Inputs as data | Person must decide | Decision |
|---|---|---|---|---|---|---|
| Cut-off | Partly | Monthly | High: wrong period | No | Yes | Stays human: it depends on facts outside the books |
| Bank reconciliation | Yes | Monthly | High | Yes | Only for differences | Automate fully: match and prove to the cent in code; a difference that does not prove is a blocker |
| AP tie-out | Yes | Monthly | Medium | Yes | Only for differences | Automate fully; an unrecorded invoice becomes a drafted entry for approval |
| AR tie-out | Yes | Monthly | Medium | Not in this slice | Only for differences | Later candidate: needs customer and cash-application data first |
| Prepaid detection | Yes for the test, partly for the entry | Monthly | Medium | Yes | Yes | Code finds the payment; an agent drafts the reclassification; a person approves |
| Accruals with no invoice | No | Monthly | High | No | Yes | Stays human: an estimate is a judgment the controller owns |
| Depreciation | Yes | Monthly | Low | Not in this slice | Review only | Later candidate |
| Intercompany | Yes | Monthly | Medium | Not applicable | Only for differences | Out of scope: one entity |
| Variance review | Flag: yes. Reason: no | Monthly | Medium | Yes | Yes | Code flags; an agent drafts a cited explanation; a person decides |
| Journal approval | No | Every entry | High | Yes | Yes | Stays human: separation of duties requires it |
| Posting and period lock | Yes | Monthly | High | Yes | Approval already given | Automate in the ledger service, after approval |
| Financial statements | Yes | Monthly | Medium | Yes | Review only | Later candidate |

## What was built first and why

The scoring puts the first build where the rules are clear, the inputs are data and a wrong answer is costly if missed: bank reconciliation, AP tie-out, variance review and prepaid detection. These became four deterministic checks. The variance threshold is an income-statement account that moves by $1,000.00 or more and 10% or more. The prepaid test is a payment of $1,000.00 or more that covers more than one month.

Each finding gets one of four treatments: propose a journal entry; timing item with no entry (an outstanding check, a deposit in transit); needs a person (a payment recorded at $1,530.00 that the bank cleared at $1,350.00, or a receipt the books cannot identify); needs an explanation (a flagged variance). A reconciliation that does not prove is a blocker, and nothing posts until a person resolves it.

Two rules follow from the steps that stay human. The model never originates a number: it never originates or calculates an accounting amount or a journal line, and it may repeat only figures that code computed as evidence. It writes only the explanation of a variance, from retrieved evidence, with citations. Code withholds an explanation with a figure, a sign or a rise or fall that the evidence lacks; a number spelled out in words, a true figure put on the wrong account or period, or another direction word is left to a second model role (the verifier), which checks every sentence against that evidence and is a model, not a proof. The person who prepared an entry cannot decide its package: the decision door refuses the preparer and any caller who is not an admin of the organization, and the ledger service refuses the preparer's post as a second defence.

The demo month plants six exceptions so that each treatment is exercised: a $35.00 bank fee not in the books (entry); an outstanding check of $1,200.00 (timing); a deposit in transit of $4,500.00 (timing); the $1,530.00 against $1,350.00 transposition (person); a $2,400.00 invoice in AP but not in the ledger (entry); and a $3,600.00 twelve-month software license expensed in one month (entry: reclassify 11 of 12 months, $3,300.00, to prepaid expenses).

## What stays with a person, by design

- Approval of every journal entry.
- Any difference the reconciliation cannot explain.
- A mismatch between a recorded payment and the cleared amount.
- A receipt the books cannot identify.
- Any estimate or judgment, such as an accrual with no invoice.
- Changes to the written accounting policy.

## Rolling it out

Adoption goes in stages. The controller decides when to move from one stage to the next.

| Stage | What runs | What the team does | Move on when |
|---|---|---|---|
| 1. Shadow | The agents run beside the manual close and post nothing | Compare the agents' findings with the manual close | The agreed measures hold for the agreed number of closes |
| 2. Suggest | The agents draft entries | The controller approves or rejects every entry | The agreed measures hold again |
| 3. Widen | More entities and account types are added | Repeat stage 1 and 2 for each addition | Per addition, by the same measures |

Measures to track, with target values set by the controller and not by this document: the share of proposed entries the controller approves unchanged; findings the agents missed that a person caught; blockers raised; days to close.

## Feedback loop

When the controller rejects an entry, the rejection and the controller's note are recorded as a candidate test case. A person promotes it into the scenario suite with the expected behavior, so the same mistake cannot return. A finding the agents missed and a person caught follows the same path.

A troubleshooting session runs in five steps:

1. Replay the checkpointed run.
2. Read the audit trail for the entry or finding in question.
3. Find which check or rule produced the result.
4. Change the rule.
5. Add the case to the suite and confirm it fails before the change and passes after.

## Year-end differences

Year-end adds work on top of a month-end close. One item is built; the rest need people or other systems, and are not.

**Built (December 2026 as the demo year-end; the month is a `Books` field, `fiscal_year_end_month`, default 12):**

- Closing income and expense accounts to retained earnings: `checks.closing_entry_lines` computes the entry from the
  year-to-date trial balance after the adjusting entries, balanced by construction; `close/year_end.py` drafts it.
- A prepaid balance whose service has ended is found by the subledger tie-out (`checks.elapsed_prepaids`) and becomes an
  ordinary adjusting entry, so the closing entry is computed after it.
- The sequence is two approvals: the adjusting entries are approved and posted first, then a second close of the same
  period proposes the closing entry as its own package. Closing the period is refused (`year_end_closing_required`, by
  the close tool and by both the in-memory and the Go ledger) until every revenue or expense account the year's posted
  entries touched has a closing entry as its latest posting, and the ledger's period lock then stops anything more
  posting to that period. The ledger also refuses, when a closing entry is drafted, one that touches any account but
  revenue, expense and retained earnings (`invalid_closing_entry`). Both are rules about shape and order, not a proof
  that balances are zero.

  In production: the ledger holds the balances and refuses to close the year while any income or expense balance is
  non-zero.
  In this demo: the rule is shape and order, because the ledger holds postings but not opening balances (the period's
  trial balance lives in the Python books), so it cannot check that a closing entry clears an account or posts the
  right amount to retained earnings.
- No closing entry is proposed while a blocker is open or an adjusting entry is still a draft.
- The preparer cannot decide the closing entry's package; the decision door refuses them first and the ledger refuses their post as it does for any entry.

Status: the closing step runs as a `year_end` node in `close/graph.py` between `review` and `approve`. A December close's
first run proposes only the adjusting entries and ends open at the first approval, as designed, with no closing entry; the
second run proposes the closing entry (`tests/test_close_year_end_workflow.py`).

**Not built, and why:**

- Tax provisions and information returns, such as Form 1099-NEC for contractors in the United States: they need the tax
  adviser's judgment and the tax system of record, not the ledger.
- Audit adjustments and audit support schedules: they come from the auditor after the books are drafted, and a
  controller decides each one.
- Consolidation of more than one entity: this slice closes one entity.
- True-up of accruals and estimates (other than elapsed prepaids), inventory count and fixed-asset review: each needs
  a count or an estimate a person makes.
- Reconciliations for every balance-sheet account, not only cash, payables and prepaids.
- A hard period lock for the year beyond the ledger's own: the lock exists, but it is the ledger's period close, not a
  separate year lock with its own approver.

In production: the accounting system's trial balance already includes posted entries and a separate year-end lock.
In this demo: unadjusted books plus the entries returned by the ledger, because each month's books are static, committed or seeded.

## Handoff runbook

| Situation | What the customer's team does | Who owns the decision |
|---|---|---|
| Starting a close | Start a run for one entity and month with the five inputs: trial balance, cash postings, bank lines, open AP invoices, expense detail | Staff accountant |
| Run stopped on a blocker | Read the finding, resolve the difference in the books or the bank data, then rerun | Controller |
| Run failed | Read the audit trail to find the failing step; fix the input or the rule; resume from the checkpoint | System owner, with the staff accountant |
| Awaiting approval past its deadline | The workflow escalates automatically; the controller or the named delegate approves or rejects each entry | Controller |
| Entry rejected | Add the note; a person promotes the case into the scenario suite | Controller, then the person maintaining the suite |
| Period still open after approvals | Read the report for the reason: unposted entries or an open blocker | Controller |
| Policy change | Update the written policy the Analyst cites, and add a case | Controller |
