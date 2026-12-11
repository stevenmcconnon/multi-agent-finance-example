# ledger-go

A general-ledger journal service: the stand-in for an accounting system's journal application programming interface (API), such as QuickBooks or NetSuite. The Python agent harness drafts and posts journal entries through it during a month-end close.

It is an Open Authorization (OAuth) 2.1 resource server. It trusts nothing but a verified, audience-bound, delegated bearer token.

## Routes

| Route | Scope | Result |
| --- | --- | --- |
| `GET /healthz` | none | `{"ok":true}` |
| `GET /.well-known/oauth-protected-resource` | none | Protected resource metadata (Request for Comments (RFC) 9728) |
| `POST /v1/entries` | `ledger:draft` | 201 with the new draft entry; 200 on an identical replay |
| `POST /v1/entries/{id}/post` | `ledger:post` | 200 with the posted entry |
| `GET /v1/entries?entity=&period=` | `ledger:read` | 200 `{"entries":[...]}`, sorted by id |
| `POST /v1/periods/{entity}/{period}/close` | `ledger:post` | 200 `{"entity","period","status":"closed"}` |

Every error from a ledger route is `{"error":"<code>","detail":"<text>"}`; an unknown path or a wrong method gets
Go's plain-text 404 or 405.

| Code | Status | Meaning |
| --- | --- | --- |
| `invalid_token` | 401 | Missing or unverifiable token |
| `insufficient_scope` | 403 | The token lacks the route's scope |
| `separation_of_duties` | 403 | The preparer cannot approve their own entry |
| `not_found` | 404 | No such entry in the token's org |
| `id_conflict` | 409 | The id exists with a different entity, period, source, memo or lines |
| `period_closed` | 409 | The period is closed to new entries and new approvals |
| `open_drafts` | 409 | The period still has draft entries; the detail lists them |
| `year_end_closing_required` | 409 | The fiscal year-end period cannot close while a revenue or expense account is not closed to retained earnings |
| `body_too_large` | 413 | The request body exceeds 1 MiB |
| `invalid_entry`, `invalid_period` | 422 | The first validation problem |
| `invalid_closing_entry` | 422 | An entry sourced `year_end_closing:` touches an account other than revenue, expense or retained earnings (3100) |

## Ledger rules

- An entry needs an id, an entity, a `YYYY-MM` period and at least two lines. Each line has an account and exactly one of `debit_cents` or `credit_cents` above zero. Total debits must equal total credits.
- Drafting is idempotent on the id within an org. Order: an existing id with the same entity, period, source, memo and lines returns the stored entry (200); an existing id with a different one of those is `id_conflict` (the source decides whether an entry is a year-end closing entry, so a replay may not change it; the Python `MemoryLedger` applies the same rule, `_same` in `close/ledger.py`); only a new entry is checked against a closed period.
- Posting is idempotent. Order: `not_found`; an already posted entry returns unchanged (200) for any caller with the scope, the first approver stays; then `separation_of_duties` (the human who prepared an entry cannot post it); then `period_closed`.
- A period closes only when it has no drafts. The fiscal year-end period (`LEDGER_FISCAL_YEAR_END_MONTH`, default 12) also needs every revenue or expense account (account numbers starting 4 to 9) that the year's posted entries touched to have a closing entry as its latest posting (source starts `year_end_closing:`); otherwise `year_end_closing_required`. A closing entry is checked when drafted: it may touch only revenue accounts, expense accounts and retained earnings (3100, absent in a break-even year), else `invalid_closing_entry`.

  In production: the ledger holds the balances and refuses to close the year while any income or expense balance is non-zero.
  In this demo: the rule is shape and order, not a balance proof, because the ledger holds postings but not opening balances (the period's trial balance lives in the Python books), so it cannot check that a closing entry clears an account or posts the right amount to retained earnings. The ledger's own chart decides the account type, never the caller. A closed period refuses new entries, and retries of stored ones stay safe.
  What the rule proves and what it cannot, for revenue account 4000 and three posted entries in this order:
  1. a sale credits 4000 for $3,000.00 (ordinary source): 4000 is listed as not closed;
  2. an entry sourced `year_end_closing:` debits 4000 $1,000.00 and credits 3100 $1,000.00 (a valid shape): 4000 is no
     longer listed, though $2,000.00 is still on the account;
  3. an adjusting entry credits 4000 for $500.00: 4000 is listed again, because a later posting reopens it.
  The rule proves order (a closing-source entry was the last to touch the account) and shape (no other account type).
  It cannot prove the balance is zero: after entry 2 it passes with $2,000.00 still there, so the books and the close
  tool, not this rule, must show the amounts. The same example is in the docstring of `close/ledger.py`.
- This order matches the Python in-memory ledger (`services/finance_agents/close/ledger.py`, class `MemoryLedger`).

## Token rules

Every `/v1` route requires `Authorization: Bearer <token>` (the scheme name is case-insensitive), a JSON Web Token (JWT) signed with HS256. Any other algorithm, including `none`, is refused.

| Claim | Rule |
| --- | --- |
| `exp` | Required, not passed |
| `iss` | Equals `LEDGER_ISSUER` |
| `aud` | A string or array that contains `LEDGER_RESOURCE` |
| `sub` | Non-empty: the human |
| `org` | Non-empty: the tenant |
| `scope` | Space-separated; must include the route's scope |
| `act.sub` | Non-empty: the agent acting for the human (RFC 8693 actor claim) |

A token with no `act` claim is refused. The ledger accepts only exchanged, delegated tokens, never a user's session token passed through.

The tenant is always the token's `org`. The service never reads a tenant from the body, path or query, and an entry in another org answers 404, exactly like a missing one.

Refusals carry a `WWW-Authenticate: Bearer` header with `error` and `resource_metadata` (plus `scope` for `insufficient_scope`), so a client can discover where to get a token.

## Run

    go run .
    go test -race ./...
    docker build -t ledger-go .

| Variable | Default |
| --- | --- |
| `LEDGER_ADDR` | `:8090` |
| `LEDGER_RESOURCE` | `http://localhost:8090` |
| `HR_JWT_SECRET` | `dev-only-change-me` |
| `LEDGER_ISSUER` | `multi-agent-finance-example-local` |

The service logs one structured line per request (method, path, status, org, sub, actor) and never logs the token.

## Demo versus production

    In production: Postgres with row-level security, or the accounting system itself.
    In this demo: an in-memory map behind a mutex, because the demo needs no durability.

    In production: tokens are signed with a private key (the RS256 algorithm) and verified against the authorization server's JSON Web Key Set.
    In this demo: a secret for the HS256 algorithm shared with the token issuer, because the demo runs no key server.
