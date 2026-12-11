import assert from "node:assert/strict";
import test from "node:test";
import { inlineParts, proseBlocks } from "./closeProse.ts";

const SAMPLE =
  "Software expense rose to $8,100.00 in 2026-11 from $5,000.00 the prior month, a change of +$3,100.00 (62.0%) [1]. The November total includes three postings:\n- $4,400.00 for Cloudhost hosting for November [2].\n- $3,600.00 for the Draftline annual design license, covering 2026-11-01 to 2027-10-31 (12 months) [3].\n- $100.00 for Domain renewals [4].\n\nThe prepaid expense policy requires that a payment of $1,000.00 or more that covers more than one month be recorded as a prepaid expense [5].";

test("an explanation becomes a paragraph, a three-item list and a second paragraph, markers kept in place", () => {
  const b = proseBlocks(SAMPLE);
  assert.deepEqual(b.map((x) => x.kind), ["p", "ul", "p"]);
  assert.deepEqual(b[0].kind === "p" && b[0].parts, [
    "Software expense rose to $8,100.00 in 2026-11 from $5,000.00 the prior month, a change of +$3,100.00 (62.0%)",
    1,
    ". The November total includes three postings:",
  ]);
  assert.deepEqual(b[1].kind === "ul" && b[1].items, [
    ["$4,400.00 for Cloudhost hosting for November", 2, "."],
    ["$3,600.00 for the Draftline annual design license, covering 2026-11-01 to 2027-10-31 (12 months)", 3, "."],
    ["$100.00 for Domain renewals", 4, "."],
  ]);
  assert.deepEqual(b[2].kind === "p" && b[2].parts.filter((p) => typeof p === "number"), [5]);
  // the old sentence splitter produced lines starting ". -": no text part may
  for (const x of b) for (const p of x.kind === "p" ? x.parts : x.items.flat()) if (typeof p === "string") assert.doesNotMatch(p, /^\.\s*-/);
});

test("markers after the full stop, and adjacent markers, stay separate numbers", () => {
  assert.deepEqual(inlineParts("It rose. [1] Policy applies. [2][3]"), ["It rose.", 1, " Policy applies.", 2, 3]);
  assert.deepEqual(proseBlocks("no markers at all"), [{ kind: "p", parts: ["no markers at all"] }]);
  assert.deepEqual(proseBlocks(""), []);
});
