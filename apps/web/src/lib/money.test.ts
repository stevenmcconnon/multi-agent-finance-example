import assert from "node:assert/strict";
import test from "node:test";
import { changeText, drCr, lineTotals, totalText, usd } from "./money.ts";

test("a folded section's total adds magnitudes, so a credit never cancels a debit", () => {
  assert.equal(totalText([-120000, 25000]), "$1,450.00 total");
  assert.equal(totalText([]), "$0.00 total");
});

test("usd formats integer cents, negatives and large values", () => {
  assert.equal(usd(0), "$0.00");
  assert.equal(usd(5), "$0.05");
  assert.equal(usd(3500), "$35.00");
  assert.equal(usd(-120000), "-$1,200.00");
  assert.equal(usd(-5), "-$0.05");
  assert.equal(usd(123456789012), "$1,234,567,890.12");
  assert.equal(usd(Number.MAX_SAFE_INTEGER), "$90,071,992,547,409.91");
});

test("usd refuses a float or an unsafe integer", () => {
  assert.throws(() => usd(0.1 + 0.2), RangeError);
  assert.throws(() => usd(Number.MAX_SAFE_INTEGER + 2), RangeError);
});

test("an entry balances only when debits equal credits to the cent", () => {
  const line = (account: string, debit_cents: number, credit_cents: number) => ({ account, debit_cents, credit_cents });
  assert.deepEqual(lineTotals([line("6900", 3500, 0), line("1000", 0, 3500)]), { debit: 3500, credit: 3500, balanced: true });
  assert.equal(lineTotals([line("6900", 3500, 0), line("1000", 0, 3499)]).balanced, false);
  assert.equal(lineTotals([]).balanced, false);
});

test("drCr reads a signed balance as a trial balance does: positive is a debit, negative a credit", () => {
  assert.equal(drCr(940000), "$9,400.00 Dr");
  assert.equal(drCr(-940000), "$9,400.00 Cr");
  assert.equal(drCr(0), "$0.00");
  assert.equal(drCr(-5), "$0.05 Cr");
  assert.throws(() => drCr(0.5), RangeError);
});

test("a change is after minus before, as Dr or Cr", () => {
  assert.equal(changeText(-940000, -1180000), "$2,400.00 Cr");
  assert.equal(changeText(0, 3500), "$35.00 Dr");
  assert.equal(changeText(100, 100), "$0.00");
});
