# Architecture decision record (ADR) 0019: Demo books are five committed months plus seeded synthetic months

Status: accepted · 2026-12

## Context

The close demo had one set of books: Acme US, November 2026, with six planted exceptions (`close/books.py`
`demo_books()`). It is a good answer key, but a visitor saw one story: a month with entries, timing items and a person
to consult. Nothing showed a clean month confirmed with no entries, a month with one simple entry, or a fiscal year-end
that needs two runs, and the web screen and command line could close no other month than November
(`demo_source` answered nothing else). Changing November would break the answer keys written for it by hand
(`evals/close/datasets/close_scenarios.jsonl` includes it as its full demo month).

## Decision

1. **Five committed months, November unchanged.** `close/demo_months.py` `CATALOGUE` holds `acme-us` for 2026-08 to
   2026-12, each with a one-line note of what it demonstrates: August is clean, September has a bank fee and an
   uncleared check, October an unposted invoice and a short deposit for a person, November is the pinned month, and
   December is the fiscal year-end (two runs). The months chain: a month's prior-month activity and opening cash are the
   month before's figures after its entries post (`tests/test_close_demo_months.py` runs the chain).
2. **Any other month from 2025-01 to 2027-12 is generated.** `close/generated_months.py` `generate_books` builds a
   balanced month with zero to three planted items the checks understand, seeded from the first 16 hexadecimal digits of
   SHA-256 (Secure Hash Algorithm, 256-bit) over `organization:entity:period` (`seed_for`), so the same request gives the
   same books in any process. It never plants a blocker.
3. **One assembly function.** `close/month_assembly.py` `assemble` derives each month's trial balance from its parts, so
   committed and generated months balance and tie by construction. `demo_data.py` `demo_source` chooses between them:
   a committed month wins; the range outside it is generated; everything else, including another organization or another
   entity, is `books_not_found`, as before.
4. **The package says where the books came from.** `books_source` (`kind`, `seed`, `note`) is on the approval package
   and the final report, `GET /close/periods` lists the months and the generated range (`demo_data.py` `listing`), the
   command line takes `--period` and has a `periods` command, and the web screen shows a dropdown and a "Synthetic
   books" chip.

Owners: `close/demo_months.py`, `close/generated_months.py`, `close/month_assembly.py`, `close/demo_data.py`,
`close/reporting.py`, `api/routes/close.py`, `close/cli.py`. Tests: `tests/test_close_demo_months.py` (each committed
month runs to a hand-written outcome, the months chain, a year-end closes on its second run),
`tests/test_close_generated_months.py` (invariants for 216 entity and month pairs, determinism across two processes, 24
generated months closed end to end in one ledger), `tests/test_api_close.py`.

    In production: the books come from the accounting system's application programming interface (API), scoped to the
    caller's tenant, and no month is made up.
    In this demo: committed months plus seeded synthetic months for the `acme` organization and `acme-us` only, because
    the close must run offline and reproducibly and a visitor should see more than one story.

## Alternatives

- **Random, unseeded data.** Simplest to write, but a visitor cannot get the same month twice, a failing test cannot
  be replayed, and nothing can be compared across runs. A seed derived from a stable hash (not Python's salted `hash`)
  gives variety and repeatability.
- **A database of fixtures.** Would let months be edited without code, but the close must run with the stack down, and
  a table of books would need its own migration, seed and access rules for no new behaviour.
- **Change November to cover more cases.** The pinned month's six exceptions and every answer key written against it
  would have to be rewritten, and the scenario suite would lose its one fixed reference month.

## Consequences

- A generated month is synthetic and contains no blocker, so the blocker stories live only in the scenario suite, not in
  the months a visitor can pick. About one generated month in seven (the generator's 15% draw) has nothing planted.
- The books carry no reconciling item from the month before (the `reconcile_bank` shortcut in `close/checks.py`), so a
  month's bank statement opens at its books' opening balance; September's uncleared check and October's short deposit
  never reach the next month. A month's income and expense balances are that month's activity, not the year to date.
- `tests/test_close_months_go_ledger.py` closes the five committed months and six generated months against the Go
  ledger when `LEDGER_TEST_URL` is set (`make test-ledger-months`; CI sets it); the other generated months run through
  the in-memory ledger only. The demo ledger closes only the period named, so it does not stop a
  posting to an earlier month of a year that has closed.
- Only `acme-us` for the `acme` organization has books; the invariants hold for other entity names in the generator's
  tests, but no route serves them.
- The generated range ends in 2027-12 and starts in 2025-01 because the tests cover that range; a month outside it is a
  failed close, not an error from the route.
- Not measured: no load or latency figure is claimed for generating a month.

## Amendment, 2026-12-11: three entities, and a seeded history

- The organization now has three entities (`close/demo_data.py` `ENTITIES`, each with a display name): `acme-us` gained
  May to July 2026, written to meet August, which did not change; `acme-retail` (`close/demo_retail.py`, July to
  November) and `acme-labs` (`close/demo_labs.py`, September to December) are new. Between them they show what the
  first five months did not: an item at the bank nobody can name, an entry a careful approver rejects (a duplicate
  invoice; an invoice billed to the parent), a month that BLOCKS the close (a payables subledger edited after posting),
  and a year-end that closes a loss in one run. Generated months are served for all three. The consequence above that
  "only `acme-us` has books" no longer holds, and the blocker story now lives in a month a visitor can pick.
- `GET /close/periods` adds each entity's `name` and each month's `state`, `thread_id`, `prepared_by` and `decided_by`,
  derived from the checkpointer and confirmed against the ledger (`close/period_state.py`), and lists generated months
  somebody has run. `close/seed.py` closes earlier months through `service.start_close` and `service.decide` at API
  start-up in local mode with the offline model, or by `make close-seed`. The rule for a checkpoint the ledger no
  longer bears out is in docs/CLOSE.md section 3.
- Every month in the first five is byte-identical; `evals/baseline.json` did not change.
