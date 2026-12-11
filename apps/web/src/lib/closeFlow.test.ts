import assert from "node:assert/strict";
import test from "node:test";
import { CloseFlow, loadWork } from "./closeFlow.ts";
import type { CloseOutcome } from "./schemas/index.ts";

const deferred = <T>() => {
  let resolve!: (v: T) => void, reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => ((resolve = res), (reject = rej)));
  return { promise, resolve, reject };
};
const settle = () => new Promise((r) => setTimeout(r, 0));
const pkg = (by: string) => ({ status: "awaiting_approval", thread_id: "t", package: { prepared_by: by } }) as unknown as CloseOutcome;
const flow = () => new CloseFlow((_k, e) => (e instanceof Error ? e.message : String(e)));
/** A persona's load: its identity and package requests are held until the test settles them. */
const persona = (name: string) => {
  const me = deferred<{ user_id: string }>(), close = deferred<CloseOutcome>();
  return { me, close, work: loadWork("t", () => me.promise, () => close.promise), name };
};

test("a new load clears the previous identity at once, and applies identity and package together", async () => {
  const f = flow();
  const carol = persona("carol");
  const first = f.run("loading", carol.work, true);
  carol.me.resolve({ user_id: "carol" }); carol.close.resolve(pkg("alice"));
  await first;
  assert.equal(f.get().me, "carol");

  const alice = persona("alice");
  const second = f.run("loading", alice.work, true);
  assert.equal(f.get().me, undefined); // carol is not alice's identity, not even while alice's requests are pending
  assert.equal(f.get().outcome, null);
  alice.close.resolve(pkg("alice"));
  await settle();
  assert.deepEqual([f.get().me, f.get().outcome, f.get().busy], [undefined, null, "loading"]); // the package alone is not shown without an identity
  alice.me.resolve({ user_id: "alice" });
  await second;
  assert.deepEqual([f.get().me, f.get().outcome?.package?.prepared_by, f.get().busy], ["alice", "alice", ""]);
});

test("an older request that rejects after a newer load started changes nothing", async () => {
  const f = flow();
  const carol = persona("carol"), alice = persona("alice");
  const older = f.run("loading", carol.work, true);
  const newer = f.run("loading", alice.work, true);
  carol.me.resolve({ user_id: "carol" }); carol.close.reject(new Error("carol's request failed"));
  assert.equal(await older, false);
  assert.deepEqual([f.get().error, f.get().notFound, f.get().busy], [null, false, "loading"]);
  alice.me.resolve({ user_id: "alice" }); alice.close.resolve(pkg("bob"));
  assert.equal(await newer, true);
  assert.equal(f.get().me, "alice");
});

test("an older request that finishes first does not clear busy while the newer one runs", async () => {
  const f = flow();
  const carol = persona("carol"), alice = persona("alice");
  const older = f.run("loading", carol.work, true);
  const newer = f.run("loading", alice.work, true);
  carol.me.resolve({ user_id: "carol" }); carol.close.resolve(pkg("bob"));
  await older;
  assert.equal(f.get().busy, "loading");
  assert.equal(f.get().outcome, null);
  alice.me.resolve({ user_id: "alice" }); alice.close.resolve(pkg("bob"));
  await newer;
  assert.equal(f.get().busy, "");
});

test("the current request's failure shows: not-found as a notice, anything else as an error with retry", async () => {
  const f = flow();
  const notFound = new CloseFlow((_k, e) => (e === "404" ? null : String(e)));
  await notFound.run("loading", () => Promise.reject("404"));
  assert.deepEqual([notFound.get().notFound, notFound.get().error, notFound.get().busy], [true, null, ""]);
  await f.run("deciding", () => Promise.reject(new Error("boom")));
  assert.deepEqual([f.get().error, f.get().busy], [{ message: "boom", retry: true }, ""]);
});

test("a failed identity request leaves the identity unknown but still shows the package", async () => {
  const f = flow();
  await f.run("loading", loadWork("t", () => Promise.reject(new Error("no")), () => Promise.resolve(pkg("bob"))), true);
  assert.deepEqual([f.get().me, f.get().outcome?.thread_id, f.get().error], [undefined, "t", null]);
});

test("a decision keeps the identity, and a load without a thread shows no package and no busy line", async () => {
  const f = flow();
  await f.run("loading", loadWork(null, () => Promise.resolve({ user_id: "bob" }), () => Promise.reject(new Error("never"))), true);
  assert.deepEqual([f.get().me, f.get().outcome, f.get().busy], ["bob", null, ""]);
  await f.run("deciding", async () => ({ outcome: pkg("alice") }));
  assert.equal(f.get().me, "bob");
});
