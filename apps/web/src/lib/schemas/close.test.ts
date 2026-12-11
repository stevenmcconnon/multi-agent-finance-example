import assert from "node:assert/strict";
import test from "node:test";
import { ClosePackage } from "./close.ts";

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
  const { CloseReport } = await import("./close.ts");
  const r = { status: "closed", entity: "acme-us", period: "2026-12", findings: [], entries: [], posted: [] };
  assert.deepEqual(CloseReport.parse(r).posted_earlier, []);
  assert.equal(CloseReport.parse({ ...r, posted_earlier: [posted] }).posted_earlier[0].memo, "Accrue rent");
});

test("books_source is optional, and an unknown kind is dropped instead of failing the close", async () => {
  const { CloseReport, PeriodMenu } = await import("./close.ts");
  const r = { status: "closed", entity: "acme-us", period: "2026-12", findings: [], entries: [], posted: [] };
  assert.equal(CloseReport.parse(r).books_source, undefined);
  assert.equal(CloseReport.parse({ ...r, books_source: { kind: "generated", seed: "7", note: "n" } }).books_source?.kind, "generated");
  assert.equal(CloseReport.parse({ ...r, books_source: { kind: "live" } }).books_source, undefined);
  const m = PeriodMenu.parse({ entities: [{ entity: "acme-us", periods: [{ period: "2026-08", label: "August 2026", source: "demo" }] }] });
  assert.equal(m.generate, null);
  assert.equal(m.entities[0].periods[0].note, "");
});

test("a month may carry its latest close; an older API without those fields still parses", async () => {
  const { PeriodMenu } = await import("./close.ts");
  const month = { period: "2026-11", label: "November 2026", source: "demo" };
  const m = PeriodMenu.parse({
    entities: [{ entity: "acme-us", name: "Acme US", periods: [{ ...month, state: "awaiting_approval", thread_id: "close-1", prepared_by: "alice", decided_by: null }, { ...month, period: "2026-12", state: "archived" }] }],
  });
  const [nov, dec] = m.entities[0].periods;
  assert.equal(m.entities[0].name, "Acme US");
  assert.deepEqual([nov.state, nov.thread_id, nov.prepared_by], ["awaiting_approval", "close-1", "alice"]);
  assert.equal(dec.state, undefined); // an unknown state is dropped, not fatal
  const old = PeriodMenu.parse({ entities: [{ entity: "acme-us", periods: [month] }] });
  assert.deepEqual([old.entities[0].name, old.entities[0].periods[0].state, old.entities[0].periods[0].thread_id], [undefined, undefined, undefined]);
});
