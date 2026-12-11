import assert from "node:assert/strict";
import test from "node:test";
import { decisionLine } from "./close.ts";
import { allOpened, approveRemaining, buildDecision, canSubmit, decisionCounts, isDecided, nextUndecided, readyToSubmit, separationBlock } from "./closeDecision.ts";

test("approve all remaining waits for every entry to be opened", () => {
  const ids = ["a", "b"];
  assert.equal(allOpened(ids, new Set()), false);
  assert.equal(allOpened(ids, new Set(["a"])), false);
  assert.equal(allOpened(ids, new Set(["a", "b"])), true);
  assert.equal(allOpened([], new Set()), true);
});

test("a rejection needs a note; approve-remaining leaves decided entries alone", () => {
  const ids = ["a", "b", "c"];
  const marks = { a: "reject", b: "reject" } as const;
  const notes = { a: "wrong account", b: "  " };
  assert.deepEqual([isDecided("a", marks, notes), isDecided("b", marks, notes), isDecided("c", marks, notes)], [true, false, false]);
  assert.equal(readyToSubmit(ids, marks, notes), false);
  const next = approveRemaining(ids, marks, notes);
  assert.deepEqual(next, { a: "reject", b: "approve", c: "approve" });
  assert.deepEqual(buildDecision(ids, next, notes), { approved: ["b", "c"], rejected: { a: "wrong account" } });
  assert.equal(readyToSubmit(ids, next, notes), true);
});

test("the preparer is blocked before the click, with the reason", () => {
  assert.match(separationBlock("alice", "alice") ?? "", /alice prepared these entries/);
  assert.equal(separationBlock("carol", "alice"), null);
  assert.match(separationBlock(undefined, "alice") ?? "", /could not confirm who is signed in/); // unknown identity locks, never unlocks
});

test("the decision line counts only complete decisions", () => {
  const ids = ["a", "b", "c"];
  const c = decisionCounts(ids, { a: "approve", b: "reject", c: "reject" }, { b: "wrong", c: " " });
  assert.deepEqual(c, { total: 3, decided: 2, approved: 1, rejected: 1 });
  assert.equal(decisionLine(c), "2 of 3 decided · 1 approved · 1 rejected");
  assert.equal(decisionLine(decisionCounts(ids, {}, {})), "0 of 3 decided");
});

test("the next undecided entry wraps round and never returns the current one", () => {
  const ids = ["a", "b", "c"];
  assert.equal(nextUndecided(ids, 0, { a: "approve" }, {}), "b");
  assert.equal(nextUndecided(ids, 2, { c: "approve", a: "approve" }, {}), "b");
  assert.equal(nextUndecided(ids, 0, { a: "approve", b: "approve", c: "approve" }, {}), null);
  assert.equal(nextUndecided(["a"], 0, {}, {}), null);
});

test("an empty package can be confirmed at once; a non-empty one still needs every entry decided", () => {
  assert.equal(canSubmit([], {}, {}), true);
  assert.deepEqual(buildDecision([], {}, {}), { approved: [], rejected: {} });
  assert.equal(canSubmit(["a"], {}, {}), false);
  assert.equal(canSubmit(["a"], { a: "approve" }, {}), true);
  assert.equal(readyToSubmit([], {}, {}), false);
});

