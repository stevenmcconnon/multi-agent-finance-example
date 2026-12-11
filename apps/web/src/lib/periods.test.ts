import assert from "node:assert/strict";
import test from "node:test";
import { labelFor, monthIssue, pickEntity, pickPeriod } from "./periods.ts";

const range = { from: "2025-01", to: "2027-12" };
test("the default month is 2026-11 when listed, else the latest", () => {
  assert.equal(pickPeriod([{ period: "2026-08" }, { period: "2026-11" }, { period: "2026-12" }]), "2026-11");
  assert.equal(pickPeriod([{ period: "2026-09" }, { period: "2026-08" }]), "2026-09");
  assert.equal(pickPeriod([]), "");
});
test("an entity stays chosen while listed, else the first", () => {
  const menu = { entities: [{ entity: "a", periods: [] }, { entity: "b", periods: [] }], generate: null };
  assert.equal(pickEntity(menu, "b"), "b");
  assert.equal(pickEntity(menu, "zzz"), "a");
});
test("a generated month must be a real month inside the range", () => {
  assert.equal(monthIssue("2026-03", range), "");
  assert.equal(monthIssue("2025-01", range), "");
  assert.equal(monthIssue("2027-12", range), "");
  assert.match(monthIssue("2024-12", range), /January 2025 to December 2027/);
  assert.match(monthIssue("2028-01", range), /Choose a month/);
  assert.match(monthIssue("2026-13", range), /like 2026-11/);
  assert.match(monthIssue("", range), /like 2026-11/);
  assert.match(monthIssue("2026-03", null), /cannot generate/);
});
test("the label falls back to the spelled-out month", () => {
  assert.equal(labelFor({ period: "2026-08", label: "Aug (demo)" }, "2026-08"), "Aug (demo)");
  assert.equal(labelFor(undefined, "2026-08"), "August 2026");
  assert.equal(labelFor({ period: "2026-08", label: "" }, "2026-08"), "August 2026");
});
