import assert from "node:assert/strict";
import { test } from "node:test";
import { answerBlocks, boldRuns } from "./answerProse.ts";

const LIVE = "Apple describes several categories of supply chain risk.\n\n**Component availability and pricing**\n- Apple depends on single sources [1].\n- Shortages happen [1].\n\n## Tariffs\nThe impact is **uncertain** [3].";

test("a live model's Markdown becomes headings, paragraphs and lists with numbered markers", () => {
  assert.deepEqual(answerBlocks(LIVE), [
    { kind: "p", parts: ["Apple describes several categories of supply chain risk."] },
    { kind: "h", text: "Component availability and pricing" },
    { kind: "ul", items: [["Apple depends on single sources", 1, "."], ["Shortages happen", 1, "."]] },
    { kind: "h", text: "Tariffs" },
    { kind: "p", parts: ["The impact is **uncertain**", 3, "."] },
  ]);
});

test("plain sentences from the offline stand-in stay one paragraph", () => {
  assert.deepEqual(answerBlocks("Revenue was $478.83 billion [1]."), [{ kind: "p", parts: ["Revenue was $478.83 billion", 1, "."] }]);
});

test("bold runs are split out and an unpaired marker is left alone", () => {
  assert.deepEqual(boldRuns("a **b** c"), [{ text: "a " }, { text: "b", bold: true }, { text: " c" }]);
  assert.deepEqual(boldRuns("2 ** 3"), [{ text: "2 ** 3" }]);
});
