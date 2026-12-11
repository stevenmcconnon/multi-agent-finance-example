import assert from "node:assert/strict";
import test from "node:test";
import { inlineParts, proseBlocks, withoutRemembered } from "./closeProse.ts";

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

// what the API sends for Acme US, November 2026, with the offline writer (it cut the quotation at its first full stop)
const WITH_MEMORY =
  'Software expense was $8,100.00 in 2026-11 against $5,000.00 in the prior month, a change of +$3,100.00 (62.0%). [1] In an earlier close (July) a controller accepted this explanation of Software expense, figures omitted: "Software expense was [earlier figure] in [earlier date] against [earlier figure] in the prior month, a change of +[earlier figure] ([earlier figure]). [2] Software expense includes $4,400.00 posted 2026-11-15 for Cloudhost hosting for November. [3]\n- $100.00 for Domain renewals [4].';

test("the product view drops the quoted earlier-close sentence and its marker, and keeps the other markers' numbers", () => {
  const text = withoutRemembered(WITH_MEMORY);
  assert.doesNotMatch(text, /earlier (figure|date)|In an earlier close/);
  const markers = proseBlocks(text).flatMap((b) => (b.kind === "p" ? b.parts : b.items.flat())).filter((p) => typeof p === "number");
  assert.deepEqual(markers, [1, 3, 4]);
  assert.match(text, /\(62\.0%\)\. \[1\] Software expense includes \$4,400\.00/);
  // a closed quotation with two markers goes the same way
  assert.equal(withoutRemembered('It rose. [1] In an earlier close (March) a controller accepted this explanation of Rent, figures omitted: "Rent rose." [2][3] Policy. [4]'), "It rose. [1] Policy. [4]");
});

test("text without that exact sentence, or with no marker after it, is left alone", () => {
  for (const keep of [
    "Software expense rose. [1] A controller accepted a similar explanation before. [2]",
    'In an earlier close (July) a controller accepted this explanation of Rent, figures omitted: "Rent rose."',
    'In an earlier close (July) a controller accepted this explanation of Rent, figures omitted: "Rent rose.\nNext paragraph [2]',
  ])
    assert.equal(withoutRemembered(keep), keep);
});
