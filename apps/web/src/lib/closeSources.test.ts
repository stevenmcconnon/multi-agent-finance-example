import assert from "node:assert/strict";
import test from "node:test";
import { accountLabel, accountSource, attentionSource, balanceText, entrySource, evidenceRows, touchedAccounts } from "./closeSources.ts";
import type { CloseEntry, CloseFinding } from "./schemas/index.ts";

const finding = (id: string, treatment: CloseFinding["treatment"], level: CloseFinding["level"] = "info"): CloseFinding => ({
  id, kind: "k", treatment, level, amount_cents: 100, summary: id, evidence: { source: "books_cash", line: { amount_cents: -120000, ref: "CHK-302" } }, flags: [],
});
const entry = (id: string, source = "f1", status = "draft"): CloseEntry => ({
  id, memo: `memo ${id}`, source, status, prepared_by: "alice", why: "because", balances: [],
  lines: [{ account: "6900", debit_cents: 3500, credit_cents: 0 }, { account: "1000", debit_cents: 0, credit_cents: 3500 }],
});

test("evidence rows format cents as money and nest paths", () => {
  assert.deepEqual(evidenceRows({ source: "books_cash", line: { amount_cents: -120000, ref: "CHK-302", memo: null } }), [
    ["source", "books_cash"], ["line › amount cents", "-$1,200.00"], ["line › ref", "CHK-302"], ["line › memo", "none"],
  ]);
});

test("an entry's source shows its lines and the finding it came from", () => {
  const s = entrySource(entry("e1"), [finding("f1", "entry")]);
  assert.deepEqual(s.rows.slice(0, 2), [["6900 debit", "$35.00"], ["1000 credit", "$35.00"]]);
  assert.ok(s.rows.some(([k, v]) => k === "line › ref" && v === "CHK-302"));
  assert.ok(entrySource(entry("e1"), []).rows.some(([, v]) => v.includes("evidence record is not in the package")));
});

test("an entry's source names its accounts, shows the server's before and after and the finding's guarded evidence", () => {
  const e: CloseEntry = {
    ...entry("e1"),
    finding: { id: "f1", kind: "bank_fee", evidence: { line: { memo: "Monthly service fee card [redacted-card]", amount_cents: -3500 } } },
    balances: [
      { account: "1000", name: "Cash", before_cents: 6_417_000, after_cents: 6_416_650 },
      { account: "6900", name: "Bank fees", before_cents: 0, after_cents: 3500 },
    ],
  };
  const rows = Object.fromEntries(entrySource(e, []).rows);
  assert.equal(rows["6900 Bank fees debit"], "$35.00");
  assert.equal(rows["1000 Cash before → after"], "$64,170.00 Dr → $64,166.50 Dr");
  assert.equal(rows["line › memo"], "Monthly service fee card [redacted-card]");
  assert.equal(balanceText(e.balances[1]), "$0.00 → $35.00 Dr");
  assert.equal(accountLabel("6900", { "6900": "Bank fees" }), "6900 Bank fees");
  assert.equal(accountLabel("9999", {}), "9999");
});

test("an attention source labels itself a suggestion and lists its reasons", () => {
  const s = attentionSource("6100", { score: 3.14159, percentile: 97, reasons: ["posted on a Sunday"] });
  assert.match(s.summary ?? "", /changes no entry/);
  assert.deepEqual(s.rows, [["score", "3.14"], ["percentile of its history", "97"], ["reason", "posted on a Sunday"]]);
});

test("only posted lines back an adjusted balance", () => {
  const es = [entry("e1", "f1", "posted"), entry("e2", "f2", "draft")];
  assert.deepEqual(touchedAccounts(es), ["1000", "6900"]);
  assert.equal(accountSource("6900", es, 0, 3500).rows.length, 1);
  assert.match(accountSource("6900", es, 0, 3500).summary ?? "", /unadjusted \$0\.00 plus/);
});
