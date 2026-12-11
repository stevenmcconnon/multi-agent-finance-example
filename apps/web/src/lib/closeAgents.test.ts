import assert from "node:assert/strict";
import test from "node:test";
import { agentSteps } from "./closeAgents.ts";
import { ClosePackage, CloseReport } from "./schemas/index.ts";

const lines = [{ account: "6900", debit_cents: 3500, credit_cents: 0 }, { account: "1000", debit_cents: 0, credit_cents: 3500 }];
const entry = (id: string, source: string) => ({ id, memo: id, source, lines, status: "draft", prepared_by: "alice" });
const timing = { id: "t", kind: "outstanding_check", treatment: "timing", level: "info", amount_cents: 1, summary: "" };

test("each agent's line comes from the package, in graph order", () => {
  const pkg = ClosePackage.parse({
    entity: "acme-us", period: "2026-11", prepared_by: "alice", timing: [timing], needs_a_person: [],
    entries: [entry("a", "bank_fee:x"), entry("b", "prepaid_reclass:y")],
    commentary: [{ account: "6100", text: "t", grounded: true, verifier_model: "offline-stub" }, { account: "6200", text: "t", grounded: false, verifier_model: "offline-stub" }],
    review: { trial_balance_sums_to_zero: true, remaining_variances: [] },
  });
  const s = agentSteps(pkg, undefined);
  assert.deepEqual(s.map((x) => x.agent), ["Reconciler", "Analyst", "Preparer", "Reviewer", "Controller"]);
  assert.match(s[0].did[0], /2 exceptions \(bank fee, outstanding check\)/);
  assert.match(s[1].did[0], /1 prepaid reclassification/);
  assert.match(s[1].did[1], /1 passed .* 1 withheld \(checked by offline-stub\)/);
  assert.equal(s[2].did[0], "Drafted 2 journal entries as alice.");
  assert.match(s[3].did[0], /sums to zero/);
  assert.match(s[4].did[0], /other than alice/);
});

test("on a final report the controller line counts posted, refused and not approved", () => {
  const r = CloseReport.parse({
    status: "open", entity: "e", period: "2026-11", findings: [], commentary: [],
    entries: [entry("a", "bank_fee:x"), entry("b", "bank_fee:y"), entry("c", "bank_fee:z")],
    posted: [{ id: "a", ok: true }, { id: "b", ok: false, error: "period_closed" }],
  });
  assert.equal(agentSteps(undefined, r)[4].did[0], "Decided: 1 posted, 1 refused by the ledger, 1 not approved. Status: open.");
  assert.deepEqual(agentSteps(undefined, undefined), []);
});
