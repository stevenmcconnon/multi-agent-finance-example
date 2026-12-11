import assert from "node:assert/strict";
import test from "node:test";
import { latestOnly } from "./latestOnly.ts";

test("a newer load invalidates the older one, whichever response arrives last", () => {
  const loads = latestOnly();
  const carol = loads.next();
  assert.equal(carol(), true);
  const alice = loads.next();
  assert.equal(carol(), false);
  assert.equal(alice(), true);
});

test("a guard stays valid until another load starts", () => {
  const loads = latestOnly();
  const only = loads.next();
  assert.equal(only(), true);
  assert.equal(only(), true);
});
