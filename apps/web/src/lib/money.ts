// Money is integer cents end to end; a float never reaches the screen.
import type { JournalLine } from "./schemas/index.ts";

/** Same format as `usd` in close/presentation.py: "-$1,234.50". Throws on anything that is not a safe integer. */
export function usd(cents: number): string {
  if (!Number.isSafeInteger(cents)) throw new RangeError(`not integer cents: ${cents}`);
  const abs = Math.abs(cents);
  return `${cents < 0 ? "-" : ""}$${Math.floor(abs / 100).toLocaleString("en-US")}.${String(abs % 100).padStart(2, "0")}`;
}

/** A trial-balance figure as an accountant reads it: the magnitude with Dr (positive) or Cr (negative); zero has neither. */
export function drCr(cents: number): string {
  return cents === 0 ? usd(0) : `${usd(Math.abs(cents))} ${cents > 0 ? "Dr" : "Cr"}`;
}

/** The size of a list of signed amounts, for a folded section's summary: [-120000, 25000] -> "$1,450.00 total". */
export const totalText = (cents: number[]) => `${usd(cents.reduce((n, c) => n + Math.abs(c), 0))} total`;

/** What an entry did to a balance: after minus before, in the same Dr/Cr words. */
export const changeText = (before: number, after: number) => drCr(after - before);

export function lineTotals(lines: JournalLine[]) {
  const debit = lines.reduce((n, l) => n + l.debit_cents, 0);
  const credit = lines.reduce((n, l) => n + l.credit_cents, 0);
  return { debit, credit, balanced: lines.length > 0 && debit === credit };
}
