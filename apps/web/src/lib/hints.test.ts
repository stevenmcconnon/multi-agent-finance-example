import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { HINTS } from "./hints.ts";

const root = new URL("..", import.meta.url).pathname;
const sources = readdirSync(root, { recursive: true, encoding: "utf8" })
  .filter((f) => /\.tsx?$/.test(f) && !f.endsWith(".test.ts") && f !== "lib/hints.ts")
  .map((f) => readFileSync(root + f, "utf8"))
  .join("\n");

test("every hint is one short sentence", () => {
  for (const [k, v] of Object.entries(HINTS)) {
    assert.ok(v.trim() && v.length <= 140, `${k}: ${v.length} characters`);
  }
});
test("every literal key a component passes exists", () => {
  for (const m of sources.matchAll(/\bk="([^"]+)"/g)) assert.ok(m[1] in HINTS, `unknown hint key ${m[1]}`);
});
test("every hint is used by a component", () => {
  for (const k of Object.keys(HINTS)) assert.ok(sources.includes(`"${k}"`), `unused hint key ${k}`);
});
