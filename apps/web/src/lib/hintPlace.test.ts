import assert from "node:assert/strict";
import test from "node:test";
import { placeTip } from "./hintPlace.ts";

const tip = { w: 200, h: 40 };
test("goes under the trigger when it fits", () => {
  assert.deepEqual(placeTip({ left: 50, top: 100, bottom: 120 }, tip, 800, 600), { left: 50, top: 126 });
});
test("flips above when there is no room below", () => {
  assert.deepEqual(placeTip({ left: 50, top: 560, bottom: 580 }, tip, 800, 600), { left: 50, top: 514 });
});
test("stays inside a 360-wide screen at both edges", () => {
  assert.equal(placeTip({ left: 340, top: 0, bottom: 20 }, { w: 344, h: 40 }, 360, 600).left, 8);
  assert.equal(placeTip({ left: -30, top: 0, bottom: 20 }, tip, 360, 600).left, 8);
});
