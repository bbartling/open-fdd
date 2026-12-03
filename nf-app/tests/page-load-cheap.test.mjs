// Page-load slice: sql_grid memo in the analytics client, and the bounded-concurrency pool.
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const wire = require("../static/sql-analytics-client.js");
const paging = require("../static/paging.js");

const grid = () => ({ t: [0, 300000, 600000], cols: { a: [1, 2, 3] } });
const okAns = { ok: true, result: { rows: 1 } };

test("memo: an identical second call makes no new hook request", async () => {
  let calls = 0;
  const c = wire.makeClient(async () => { calls++; return okAns; });
  const a = await c.econ(grid());
  const b = await c.econ(grid());
  assert.equal(calls, 1);
  assert.deepEqual(a, b);
});

test("memo: concurrent identical calls share one request", async () => {
  let calls = 0, release;
  const gate = new Promise((ok) => { release = ok; });
  const c = wire.makeClient(async () => { calls++; await gate; return okAns; });
  const ps = [c.bas(grid()), c.bas(grid()), c.bas(grid())];
  release();
  await Promise.all(ps);
  assert.equal(calls, 1);
});

test("memo: a rejected call is not cached", async () => {
  let calls = 0;
  const c = wire.makeClient(async () => { calls++; return calls === 1 ? { ok: false, error: "boom" } : okAns; });
  await assert.rejects(c.econ(grid()), /boom/);
  assert.deepEqual(await c.econ(grid()), okAns.result);
  assert.equal(calls, 2);
});

test("memo: different kind or specs miss", async () => {
  let calls = 0;
  const c = wire.makeClient(async () => { calls++; return okAns; });
  await c.zoneBand(grid(), { bucketSeconds: 300, minZones: 5 });
  await c.zoneBand(grid(), { bucketSeconds: 900, minZones: 5 });
  await c.econ(grid());
  await c.bas(grid());
  assert.equal(calls, 4);
});

test("memo: bounded to 32 entries (oldest evicted)", async () => {
  let calls = 0;
  const c = wire.makeClient(async () => { calls++; return okAns; });
  for (let i = 0; i < 33; i++) await c.zoneBand(grid(), { bucketSeconds: i + 1, minZones: 5 });
  assert.equal(calls, 33);
  await c.zoneBand(grid(), { bucketSeconds: 33, minZones: 5 });   // newest still cached
  assert.equal(calls, 33);
  await c.zoneBand(grid(), { bucketSeconds: 1, minZones: 5 });    // oldest evicted
  assert.equal(calls, 34);
});

test("mapPool keeps order and never exceeds the limit", async () => {
  let live = 0, peak = 0;
  const items = Array.from({ length: 30 }, (_, i) => i);
  const out = await paging.mapPool(items, 8, async (x) => {
    live++; peak = Math.max(peak, live);
    await new Promise((ok) => setTimeout(ok, (x * 7) % 5));
    live--;
    return x * 2;
  });
  assert.deepEqual(out, items.map((x) => x * 2));
  assert.ok(peak <= 8 && peak > 1, `peak ${peak}`);
  assert.deepEqual(await paging.mapPool([], 8, async (x) => x), []);
});

test("memo: each caller gets its own copy (mutating one answer leaves the next hit unchanged)", async () => {
  const c = wire.makeClient(async () => ({ ok: true, result: { series: [{ key: "a", n: 1 }], outliers: [] } }));
  const a = await c.boxPlot(grid(), { series: [], proofs: [] });
  a.series.push({ key: "junk" }); a.series[0].n = 99; a.outliers = null;
  const b = await c.boxPlot(grid(), { series: [], proofs: [] });
  assert.deepEqual(b, { series: [{ key: "a", n: 1 }], outliers: [] });
});

test("mapPool: a rejection from one item rejects the call", async () => {
  await assert.rejects(paging.mapPool([1, 2, 3], 2, async (x) => { if (x === 2) throw new Error("boom"); return x; }), /boom/);
});
