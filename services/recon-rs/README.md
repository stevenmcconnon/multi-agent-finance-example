# recon-rs

The bank reconciliation from the month-end close, ported to Rust as a command-line binary named `recon`.
It reads one JavaScript Object Notation (JSON) object on standard input and writes one on standard output.

## Why two implementations

The Python function `reconcile_bank` in `services/finance_agents/close/checks.py` is the reference and
stays the reference: it is the one the close workflow imports and the one an accountant reads next to the
policy text. This crate is a port, not a second design. A Python parity test (`tests/test_recon_parity.py`)
feeds the same inputs to both and compares the outputs as JSON values, so the two cannot drift apart
unnoticed. Change the Python first, then this crate, and the parity test tells you when they agree again.

## Interface

Input:

```json
{"book_opening_cents": 5000000, "bank_opening_cents": 5000000,
 "book": [{"date": "2026-11-03", "amount_cents": 1200000, "ref": "DEP-101", "memo": "Customer payments"}],
 "bank": [{"date": "2026-11-03", "amount_cents": 1200000, "ref": "DEP-101", "memo": "Deposit"}]}
```

- `date` is a calendar date written `YYYY-MM-DD`; anything else is refused.
- `amount_cents` is a signed 64-bit integer; positive is money in.
- `ref` may be null or absent. An empty string counts as no reference, as it does in the Python.
- `memo` may be absent (default `""`).

Output: the fields of Python's `BankRec.model_dump(mode="json")`: `matched`, `outstanding_checks`,
`deposits_in_transit`, `bank_only`, `mismatches`, `book_balance_cents`, `bank_balance_cents`,
`adjusted_book_cents`, `adjusted_bank_cents`, `unexplained_cents`.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Reconciled and written. A non-zero `unexplained_cents` is a finding, not a failure. |
| 2 | Bad arguments, unreadable input, a malformed date, or a total that does not fit in 64-bit cents. One line on standard error, nothing on standard output. |

The only arguments are `--help` and `--version`.

## Build and test

```sh
cargo build --release   # produces target/release/recon
cargo test              # unit tests in src/recon.rs, the binary end to end in tests/cli.rs
```

`tests/fixtures/demo_month.expected.json` is the Python reference's answer for the pinned demo month
(`demo_books()`); regenerate it from the Python if that month changes.

## How the binary ships

    In production: the binary is compiled in the service image's build stage and copied into the runtime image, so the version that runs is the version that was tested.
    In this demo: `make recon` builds it on the host, because the demo must run with the container stack down.
