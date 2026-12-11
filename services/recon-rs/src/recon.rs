//! Bank reconciliation, ported from the Python reference `reconcile_bank` in
//! services/finance_agents/close/checks.py. The Python stays the reference; a parity test there compares
//! the two as JavaScript Object Notation (JSON) values, so change the Python first and this file second.

use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

/// One movement of cash, in the books or on the bank statement. Positive = money in.
#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct Line {
    pub date: String,
    pub amount_cents: i64,
    #[serde(rename = "ref", default)]
    pub reference: Option<String>,
    #[serde(default)]
    pub memo: String,
}

#[derive(Debug, Deserialize)]
pub struct Input {
    pub book_opening_cents: i64,
    pub bank_opening_cents: i64,
    pub book: Vec<Line>,
    pub bank: Vec<Line>,
}

/// One reference present on both sides at different amounts.
#[derive(Debug, PartialEq, Serialize)]
pub struct Mismatch {
    #[serde(rename = "ref")]
    pub reference: String,
    pub book_cents: i64,
    pub bank_cents: i64,
}

#[derive(Debug, PartialEq, Serialize)]
pub struct BankRec {
    pub matched: u64,
    pub outstanding_checks: Vec<Line>,
    pub deposits_in_transit: Vec<Line>,
    pub bank_only: Vec<Line>,
    pub mismatches: Vec<Mismatch>,
    pub book_balance_cents: i64,
    pub bank_balance_cents: i64,
    pub adjusted_book_cents: i64,
    pub adjusted_bank_cents: i64,
    pub unexplained_cents: i64,
}

/// A real calendar date written YYYY-MM-DD, the only shape whose string order is its date order.
fn is_iso_date(s: &str) -> bool {
    let b = s.as_bytes();
    let shaped = b.len() == 10
        && (0..10).all(|i| {
            if i == 4 || i == 7 {
                b[i] == b'-'
            } else {
                b[i].is_ascii_digit()
            }
        });
    if !shaped {
        return false;
    }
    let number = |from: usize, to: usize| s[from..to].parse::<u32>().unwrap_or(0);
    let (year, month, day) = (number(0, 4), number(5, 7), number(8, 10));
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let days = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 if leap => 29,
        2 => 28,
        _ => 0,
    };
    year >= 1 && (1..=days).contains(&day)
}

/// Indexes of `lines` in (date, original index) order.
fn by_date(lines: &[Line]) -> Vec<usize> {
    let mut order: Vec<usize> = (0..lines.len()).collect();
    order.sort_by_key(|&i| (&lines[i].date, i));
    order
}

/// Reference -> line index, for references that appear exactly once on this side.
fn unique_refs(lines: &[Line]) -> BTreeMap<&str, usize> {
    let mut seen: BTreeMap<&str, Vec<usize>> = BTreeMap::new();
    for (i, line) in lines.iter().enumerate() {
        // An empty reference is no reference, as in the Python (`if lines[i].ref`).
        if let Some(reference) = line.reference.as_deref().filter(|r| !r.is_empty()) {
            seen.entry(reference).or_default().push(i);
        }
    }
    seen.into_iter()
        .filter(|(_, ids)| ids.len() == 1)
        .map(|(reference, ids)| (reference, ids[0]))
        .collect()
}

fn sum(lines: &[Line]) -> i128 {
    lines.iter().map(|line| i128::from(line.amount_cents)).sum()
}

/// Match the books to the statement by reference, then by exact amount; see the Python docstring for the
/// accounting. Refuses a malformed date and any total that does not fit in 64-bit cents.
pub fn reconcile(input: &Input) -> Result<BankRec, String> {
    let (book, bank) = (&input.book, &input.bank);
    if let Some(line) = book
        .iter()
        .chain(bank)
        .find(|line| !is_iso_date(&line.date))
    {
        return Err(format!(
            "date {:?} is not a calendar date written YYYY-MM-DD",
            line.date
        ));
    }
    let (mut book_left, mut bank_left) = (by_date(book), by_date(bank));
    let mut matched = 0;
    let mut mismatches = Vec::new();

    // 1. A reference unique on both sides pairs its two lines. The map iterates in sorted reference
    //    order, which is the order the Python reports mismatches in.
    let bank_refs = unique_refs(bank);
    for (reference, b) in unique_refs(book) {
        let Some(&k) = bank_refs.get(reference) else {
            continue;
        };
        if book[b].amount_cents == bank[k].amount_cents {
            matched += 1;
        } else {
            mismatches.push(Mismatch {
                reference: reference.to_string(),
                book_cents: book[b].amount_cents,
                bank_cents: bank[k].amount_cents,
            });
        }
        book_left.retain(|&i| i != b);
        bank_left.retain(|&i| i != k);
    }

    // 2. Each remaining book line takes the earliest remaining bank line of the same amount dated on or
    //    after it: a bank clears a payment after it is written, never before.
    for b in book_left.clone() {
        let hit = bank_left.iter().position(|&k| {
            bank[k].amount_cents == book[b].amount_cents && bank[k].date >= book[b].date
        });
        if let Some(position) = hit {
            matched += 1;
            bank_left.remove(position);
            book_left.retain(|&i| i != b);
        }
    }

    // 3. What is left over, each list still in (date, index) order.
    let leftover = |money_out: bool| -> Vec<Line> {
        book_left
            .iter()
            .map(|&i| book[i].clone())
            .filter(|line| (line.amount_cents < 0) == money_out)
            .collect()
    };
    let (outstanding_checks, deposits_in_transit) = (leftover(true), leftover(false));
    let bank_only: Vec<Line> = bank_left.iter().map(|&i| bank[i].clone()).collect();

    // Totals are added in 128 bits, where 64-bit amounts cannot overflow, then each reported figure must
    // fit back into 64-bit cents: never a wrapped number, and no refusal the Python's exact integers
    // would not also need.
    let cents = |total: i128| {
        i64::try_from(total).map_err(|_| "a total overflows 64-bit cents".to_string())
    };
    let book_balance = i128::from(input.book_opening_cents) + sum(book);
    let bank_balance = i128::from(input.bank_opening_cents) + sum(bank);
    // Signed amounts: adding them adds the deposits in transit and takes off the outstanding checks.
    let adjusted_bank = bank_balance + sum(&outstanding_checks) + sum(&deposits_in_transit);
    let mismatch_net: i128 = mismatches
        .iter()
        .map(|m| i128::from(m.bank_cents) - i128::from(m.book_cents))
        .sum();
    let adjusted_book = book_balance + sum(&bank_only) + mismatch_net;

    Ok(BankRec {
        matched,
        outstanding_checks,
        deposits_in_transit,
        bank_only,
        mismatches,
        book_balance_cents: cents(book_balance)?,
        bank_balance_cents: cents(bank_balance)?,
        adjusted_book_cents: cents(adjusted_book)?,
        adjusted_bank_cents: cents(adjusted_bank)?,
        unexplained_cents: cents(adjusted_bank - adjusted_book)?,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn line(day: u32, amount_cents: i64, reference: &str) -> Line {
        Line {
            date: format!("2026-11-{day:02}"),
            amount_cents,
            reference: (!reference.is_empty()).then(|| reference.to_string()),
            memo: String::new(),
        }
    }

    fn rec(book: Vec<Line>, bank: Vec<Line>) -> BankRec {
        reconcile(&Input {
            book_opening_cents: 1_000,
            bank_opening_cents: 1_000,
            book,
            bank,
        })
        .unwrap()
    }

    #[test]
    fn clean_month_matches_everything() {
        let lines = vec![
            line(3, 500, "DEP-1"),
            line(9, -200, "CHK-1"),
            line(12, -75, ""),
        ];
        let r = rec(lines.clone(), lines);
        assert_eq!(r.matched, 3);
        assert!(r.outstanding_checks.is_empty() && r.deposits_in_transit.is_empty());
        assert!(r.bank_only.is_empty() && r.mismatches.is_empty());
        assert_eq!(
            (
                r.book_balance_cents,
                r.bank_balance_cents,
                r.unexplained_cents
            ),
            (1_225, 1_225, 0)
        );
    }

    #[test]
    fn bank_only_fee_adjusts_the_books() {
        let r = rec(
            vec![line(3, 500, "DEP-1")],
            vec![line(3, 500, "DEP-1"), line(30, -35, "")],
        );
        assert_eq!(r.bank_only, vec![line(30, -35, "")]);
        assert_eq!(
            (
                r.adjusted_book_cents,
                r.adjusted_bank_cents,
                r.unexplained_cents
            ),
            (1_465, 1_465, 0)
        );
    }

    #[test]
    fn outstanding_check_and_deposit_in_transit_adjust_the_bank() {
        let r = rec(
            vec![
                line(26, -120, "CHK-2"),
                line(30, 450, "DEP-3"),
                line(30, 0, "ZERO"),
            ],
            vec![],
        );
        assert_eq!(r.outstanding_checks, vec![line(26, -120, "CHK-2")]);
        // Zero is not money out, so it sits with the deposits, as in the Python (`>= 0`).
        assert_eq!(
            r.deposits_in_transit,
            vec![line(30, 450, "DEP-3"), line(30, 0, "ZERO")]
        );
        assert_eq!(
            (
                r.bank_balance_cents,
                r.adjusted_bank_cents,
                r.unexplained_cents
            ),
            (1_000, 1_330, 0)
        );
    }

    #[test]
    fn shared_reference_at_different_amounts_is_a_mismatch_sorted_by_reference() {
        let book = vec![line(14, -153, "CHK-9"), line(15, -40, "CHK-1")];
        let bank = vec![line(17, -135, "CHK-9"), line(16, -44, "CHK-1")];
        let r = rec(book, bank);
        let found: Vec<_> = r
            .mismatches
            .iter()
            .map(|m| (m.reference.as_str(), m.book_cents, m.bank_cents))
            .collect();
        assert_eq!(found, vec![("CHK-1", -40, -44), ("CHK-9", -153, -135)]);
        assert_eq!((r.matched, r.unexplained_cents), (0, 0));
    }

    #[test]
    fn reference_repeated_on_one_side_is_not_paired_by_reference() {
        // Step 1 skips CHK-1; step 2 pairs the -100 lines by amount and leaves the -999 for a person.
        let r = rec(
            vec![line(5, -100, "CHK-1"), line(6, -999, "CHK-1")],
            vec![line(7, -100, "CHK-1")],
        );
        assert_eq!(r.matched, 1);
        assert!(r.mismatches.is_empty());
        assert_eq!(r.outstanding_checks, vec![line(6, -999, "CHK-1")]);
    }

    #[test]
    fn amount_match_needs_a_bank_date_on_or_after_the_book_date() {
        let r = rec(
            vec![line(10, -50, ""), line(12, -70, "")],
            vec![line(9, -50, ""), line(12, -70, "")],
        );
        assert_eq!(r.matched, 1);
        assert_eq!(r.outstanding_checks, vec![line(10, -50, "")]);
        assert_eq!(r.bank_only, vec![line(9, -50, "")]);
    }

    #[test]
    fn equal_amounts_take_the_two_earliest_bank_lines_in_order() {
        let book = vec![line(2, -50, "B-LATE"), line(1, -50, "B-EARLY")];
        let bank = vec![
            line(9, -50, "K-9"),
            line(3, -50, "K-3"),
            line(5, -50, "K-5"),
        ];
        let r = rec(book, bank);
        assert_eq!(r.matched, 2);
        assert_eq!(r.bank_only, vec![line(9, -50, "K-9")]);
    }

    #[test]
    fn empty_inputs_report_the_opening_balances() {
        let r = rec(vec![], vec![]);
        assert_eq!(
            (
                r.matched,
                r.book_balance_cents,
                r.bank_balance_cents,
                r.unexplained_cents
            ),
            (0, 1_000, 1_000, 0)
        );
    }

    #[test]
    fn overflow_is_refused_not_wrapped() {
        let input = |book: Vec<Line>| Input {
            book_opening_cents: i64::MAX,
            bank_opening_cents: 0,
            book,
            bank: vec![],
        };
        assert!(reconcile(&input(vec![line(1, 1, "")])).is_err());
        // The 128-bit sum passes through an overflowing subtotal and still lands on a figure that fits.
        let fits = reconcile(&input(vec![line(1, 1, ""), line(2, -1, "")])).unwrap();
        assert_eq!(fits.book_balance_cents, i64::MAX);
    }

    #[test]
    fn dates_must_be_real_calendar_dates_in_iso_form() {
        for good in ["2026-11-30", "2024-02-29", "0001-01-01"] {
            assert!(is_iso_date(good), "{good}");
        }
        for bad in [
            "2026-02-29",
            "2026-13-01",
            "2026-11-31",
            "2026-1-05",
            "11/30/2026",
            "2026-11-30T00:00",
            "0000-01-01",
            "",
        ] {
            assert!(!is_iso_date(bad), "{bad}");
        }
    }
}
