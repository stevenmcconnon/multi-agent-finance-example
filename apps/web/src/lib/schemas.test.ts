import assert from "node:assert/strict";
import test from "node:test";
import { ClosePackage } from "./schemas.ts";

const base = { entity: "acme-us", period: "2026-12", prepared_by: "alice", entries: [], timing: [], needs_a_person: [], commentary: [] };
const posted = { id: "e0", memo: "Accrue rent", source: "f0", lines: [], status: "posted", prepared_by: "alice" };

test("a package without posted_earlier parses with an empty list", () => {
  assert.deepEqual(ClosePackage.parse(base).posted_earlier, []);
});

test("posted_earlier entries parse like any entry", () => {
  const p = ClosePackage.parse({ ...base, posted_earlier: [posted] });
  assert.equal(p.posted_earlier[0].memo, "Accrue rent");
});

test("a final report keeps posted_earlier, and parses without it", async () => {
  const { CloseReport } = await import("./schemas.ts");
  const r = { status: "closed", entity: "acme-us", period: "2026-12", findings: [], entries: [], posted: [] };
  assert.deepEqual(CloseReport.parse(r).posted_earlier, []);
  assert.equal(CloseReport.parse({ ...r, posted_earlier: [posted] }).posted_earlier[0].memo, "Accrue rent");
});

test("books_source is optional, and an unknown kind is dropped instead of failing the close", async () => {
  const { CloseReport, PeriodMenu } = await import("./schemas.ts");
  const r = { status: "closed", entity: "acme-us", period: "2026-12", findings: [], entries: [], posted: [] };
  assert.equal(CloseReport.parse(r).books_source, undefined);
  assert.equal(CloseReport.parse({ ...r, books_source: { kind: "generated", seed: "7", note: "n" } }).books_source?.kind, "generated");
  assert.equal(CloseReport.parse({ ...r, books_source: { kind: "live" } }).books_source, undefined);
  const m = PeriodMenu.parse({ entities: [{ entity: "acme-us", periods: [{ period: "2026-08", label: "August 2026", source: "demo" }] }] });
  assert.equal(m.generate, null);
  assert.equal(m.entities[0].periods[0].note, "");
});
