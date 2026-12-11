import assert from "node:assert/strict";
import test from "node:test";
import { triage } from "./close.ts";
import { pendingGate, periodBadge, reportGate, statusTiles } from "./closeGate.ts";
import { CloseReport } from "./schemas/index.ts";

const base = { me: "carol", preparedBy: "alice", blockers: 0, ids: ["a", "b", "c"], marks: {}, notes: {}, posting: false };

test("the gate names the first thing still needed, in order", () => {
  assert.deepEqual(pendingGate({ ...base, me: "alice" }), { tone: "amber", text: "Alice prepared this close, so another approver must decide." });
  assert.match(pendingGate({ ...base, me: undefined }).text, /could not confirm who is signed in/);
  assert.equal(pendingGate({ ...base, me: "alice", posting: true }).text, "Posting your decision. Waiting for the ledger…");
  assert.equal(pendingGate({ ...base, blockers: 1 }).tone, "red");
  assert.equal(pendingGate(base).text, "Decide the 3 entries to submit.");
  assert.equal(pendingGate({ ...base, marks: { a: "approve" } }).text, "Decide the 2 remaining entries to submit.");
  assert.equal(pendingGate({ ...base, marks: { a: "approve", b: "reject" } }).text, "Add a reason to the rejected entry to submit.");
  const ready = pendingGate({ ...base, marks: { a: "approve", b: "approve", c: "reject" }, notes: { c: "wrong account" } });
  assert.deepEqual(ready, { tone: "green", text: "Ready to submit: 2 approved, 1 rejected." });
  assert.equal(pendingGate({ ...base, ids: [] }).text, "Nothing to approve. Confirm to close the period with no entries.");
});

test("after the decision the gate says closed, or what to do next", () => {
  const r = { entity: "e", period: "2026-11", findings: [], commentary: [], entries: [], posted: [] };
  assert.equal(reportGate(CloseReport.parse({ ...r, status: "closed" })).tone, "green");
  assert.match(reportGate(CloseReport.parse({ ...r, status: "open", reason: "x" })).text, /run the close again/);
});

test("tiles keep summaryCounts' order and colour only a count above zero", () => {
  const f = (id: string, treatment: "human" | "timing") => ({ id, kind: "k", treatment, level: "info" as const, amount_cents: 1, summary: "", evidence: {}, flags: [] });
  const t = triage({ findings: [f("p", "human"), f("t", "timing")], entries: [], commentary: [] });
  const tiles = statusTiles(t, true);
  assert.deepEqual(tiles.map((x) => [x.label, x.n, x.tone]), [["To approve", 0, "neutral"], ["Needs review", 1, "amber"], ["Blocking issues", 0, "neutral"], ["Timing items", 1, "neutral"]]);
});

test("a decided close's entries tile leads with what did not post, matching the result banner", () => {
  const entry = (id: string) => ({ id, memo: id, source: "s", lines: [], status: "draft", prepared_by: "alice" });
  const r = { entity: "e", period: "2026-09", findings: [], commentary: [], entries: [entry("a"), entry("b")] };
  const t = triage({ findings: [], entries: CloseReport.parse({ ...r, status: "open", posted: [] }).entries, commentary: [] });
  const tile = (report: CloseReport) => statusTiles(t, false, report).find((x) => x.key === "entries")!;
  assert.deepEqual(pick(tile(CloseReport.parse({ ...r, status: "open", posted: [{ id: "a", ok: true }] }))), [1, "Not approved", "amber"]);
  assert.deepEqual(pick(tile(CloseReport.parse({ ...r, status: "open", posted: [{ id: "a", ok: true }, { id: "b", ok: false, error: "x" }] }))), [1, "Not posted", "amber"]);
  assert.deepEqual(pick(tile(CloseReport.parse({ ...r, status: "closed", posted: [{ id: "a", ok: true }, { id: "b", ok: true }] }))), [2, "Entries", "neutral"]);
});
const pick = (x: { n: number; label: string; tone: string }) => [x.n, x.label, x.tone];

test("a month's state reads in words, and an absent state shows nothing", () => {
  assert.equal(periodBadge("awaiting_approval")?.label, "Awaiting approval");
  assert.equal(periodBadge("closed")?.tone, "green");
  assert.equal(periodBadge(undefined), null);
  assert.equal(periodBadge("something_new"), null);
});
