// #1649: the browser's SQL analytics go through the analytics hook (tool sql_grid). The round trip
// (static/sql-analytics-client.js -> JSON -> hooks/analytics.js sql_grid -> hooks/lib/sql-analytics.js -> JSON -> client)
// must answer exactly what the in-process call answers, Maps and all.
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const require = createRequire(import.meta.url);
const SA = require("../hooks/lib/sql-analytics.js");
const wire = require("../static/sql-analytics-client.js");
const hook = require("../hooks/analytics.js");
const H = 3600000, T0 = Date.UTC(2026, 2, 2);   // a Monday

function grid() {
  const t = [], cols = { fan: [], outdoor_air_intake_temperature: [], return_air_temperature: [], mixed_air_temperature: [], damper: [], discharge_air_temperature: [], ch: [], bas: [], web: [] };
  for (let i = 0; i < 12 * 24 * 9; i++) {
    const x = T0 + i * 300000, h = ((x - T0) / H) % 24, oat = 12 + 10 * Math.sin(((h - 9) / 24) * 2 * Math.PI);
    const on = h >= 6 && h < 18 ? 1 : 0, dmp = oat < 18 ? 80 : 20;
    t.push(x);
    cols.fan.push(on); cols.outdoor_air_intake_temperature.push(i % 3 ? null : oat); cols.return_air_temperature.push(22); cols.mixed_air_temperature.push(22 + (dmp / 100) * (oat - 22) + 0.3);
    cols.damper.push(dmp); cols.discharge_air_temperature.push(13); cols.ch.push(oat > 18 ? 1 : 0);
    cols.bas.push(oat + 0.7); cols.web.push(i % 12 ? null : oat);
  }
  return { t, cols };
}

// the hook answers through sdk.logEvent and its return value; the client gets the JSON text, as from NF's runs API
const viaHook = wire.makeClient(async (args) => {
  for (const v of Object.values(args)) assert.equal(typeof v, "string");   // NF StartHook args: flat string map
  let logged = null;
  const ans = await hook.handle({ sdk: { logEvent: (m) => { logged = m; } }, args });
  assert.deepEqual(JSON.parse(logged), ans);
  return JSON.parse(logged);
});

test("wire: grid encode / decode is lossless and run-length compresses status columns", () => {
  const g = grid(), w = wire.encodeGrid(g);
  assert.deepEqual(w.t, { t0: T0, step: 300000, n: g.t.length });
  assert.ok(w.cols.fan.length < 20 && w.cols.return_air_temperature.length === 1);
  assert.deepEqual(wire.decodeGrid(JSON.parse(JSON.stringify(w))), g);
  const odd = { t: [1, 2, 4], cols: { a: [1, null, NaN] } };
  assert.deepEqual(wire.decodeGrid(wire.encodeGrid(odd)), { t: [1, 2, 4], cols: { a: [1, null, null] } });
});

test("runtime / mech / econ / bas through the hook equal the in-process SQL", async () => {
  const g = grid();
  const weekOf = (x) => x - ((x - T0) % (7 * 24 * H));
  const occ = (x) => { const h = ((x - T0) / H) % 24; return h >= 7 && h < 17; };
  const rspecs = [{ key: "AHU-1", motor: "fan", oat: "outdoor_air_intake_temperature", weekOf, occ }, { key: "AHU-2", motor: "ch", oat: null, weekOf }];
  const direct = await SA.runtimeFromGrid("duckdb", g, rspecs);
  const remote = await viaHook.runtime(g, rspecs);
  assert.ok(remote instanceof Map && remote.get("AHU-1") instanceof Map);
  assert.deepEqual(remote, direct);
  assert.ok(direct.get("AHU-1").size === 2 && direct.get("AHU-1").get(T0).inHours > 0);

  const mspecs = [{ key: "CH-1", proof: "ch", oat: "outdoor_air_intake_temperature" }];
  assert.deepEqual(await viaHook.mech(g, mspecs), await SA.mechFromGrid("duckdb", g, mspecs));

  const eg = { t: g.t, cols: { fan: g.cols.fan, outdoor_air_intake_temperature: g.cols.outdoor_air_intake_temperature, return_air_temperature: g.cols.return_air_temperature, mixed_air_temperature: g.cols.mixed_air_temperature, damper: g.cols.damper, discharge_air_temperature: g.cols.discharge_air_temperature } };
  const econ = await viaHook.econ(eg);
  assert.deepEqual(econ, await SA.econFromGrid("duckdb", eg));
  assert.ok(econ.rows.length > 0 && econ.summary.n > 0);

  const bg = { t: g.t, cols: { bas: g.cols.bas, web: g.cols.web } };
  const bas = await viaHook.bas(bg);
  assert.deepEqual(bas, await SA.basFromGrid("duckdb", bg));
  assert.ok(Math.abs(bas.stats.bias - 0.7) < 0.5 && bas.rows.length === bas.stats.n);
});

test("sql_grid validates every dimension BEFORE expanding anything (untrusted StartHook JSON)", async () => {
  const L = wire.LIMITS;
  const cases = [
    [{ t: [1], cols: { fan: [[1, 1e9]] } }, /cover more than 1/],                       // the review's billion-value run
    [{ t: { t0: 0, step: 300e3, n: 1e9 }, cols: {} }, /t\.n must be an integer/],
    [{ t: { t0: 0, step: 300e3, n: L.rows }, cols: Object.fromEntries(Array.from({ length: 19 }, (_, i) => [`c${i}`, [[1, L.rows]]])) }, /cells exceeds/],
    [{ t: { t0: 0, step: 300e3, n: 2.5 }, cols: {} }, /t\.n must be an integer/],
    [{ t: { t0: 0, step: 0, n: 3 }, cols: {} }, /step positive/],
    [{ t: { t0: 0, step: -1, n: 3 }, cols: {} }, /step positive/],
    [{ t: [1, 2, 3], cols: { a: [[1, 1.5], [2, 1.5]] } }, /positive integers/],
    [{ t: [1, 2, 3], cols: { a: [[1, -1], [2, 4]] } }, /positive integers/],
    [{ t: [1, 2, 3], cols: { a: [[1, 2]] } }, /2 values for 3 times/],
    [{ t: [1, 2, 3], cols: { a: [["x", 3]] } }, /finite numbers or null/],
    [{ t: [1, 1, 3], cols: { a: [[1, 3]] } }, /strictly increasing/],
    [{ t: [1, null, 3], cols: { a: [[1, 3]] } }, /finite numbers/],
    [{ t: [3, 2, 1], cols: {} }, /strictly increasing/],
  ];
  const push = Array.prototype.push, fill = Array.prototype.fill;
  let probes = 0;
  Array.prototype.push = function (...a) { if (++probes > 1000) throw new Error("probe: expanded"); return push.apply(this, a); };
  Array.prototype.fill = function (...a) { if (++probes > 1000) throw new Error("probe: expanded"); return fill.apply(this, a); };
  try {
    for (const [grid, re] of cases) { probes = 0; assert.throws(() => wire.decodeGrid(grid), re, JSON.stringify(grid).slice(0, 80)); }
  } finally { Array.prototype.push = push; Array.prototype.fill = fill; }
  // through the hook: a clear ToolError answer, never a crash or a truncated result
  const ans = await hook.handle({ sdk: { logEvent: () => {} }, args: { tool: "sql_grid", kind: "econ", grid: JSON.stringify(cases[0][0]) } });
  assert.equal(ans.ok, false);
  assert.match(ans.error, /sql_grid: column fan: runs cover more than 1 times/);
  const specs = await hook.handle({ sdk: { logEvent: () => {} }, args: { tool: "sql_grid", kind: "runtime", grid: JSON.stringify({ t: [1, 2], cols: { m: [[1, 2]] } }),
    specs: JSON.stringify([{ key: 0, motor: "m", weeks: [1, "x"] }]) } });
  assert.match(specs.error, /finite epoch ms/);
  // the largest supported request still decodes
  const big = wire.decodeGrid({ t: { t0: 0, step: 300e3, n: L.rows }, cols: { a: [[1, L.rows]] } });
  assert.equal(big.cols.a.length, L.rows);
  // one column per zone: zoneband may carry more columns than the other kinds (a campus), still inside the cell budget
  const wide = { t: [1, 2], cols: Object.fromEntries(Array.from({ length: L.cols + 1 }, (_, i) => [`z${i}`, [[20, 2]]])) };
  assert.throws(() => wire.decodeGrid(wide), /columns exceeds the supported 256/);
  assert.equal(Object.keys(wire.decodeGrid(wide, { maxCols: L.zoneCols }).cols).length, L.cols + 1);
  const zb = await hook.handle({ sdk: { logEvent: () => {} }, args: { tool: "sql_grid", kind: "zoneband", grid: JSON.stringify(wide),
    specs: JSON.stringify([{ bucket_seconds: 1, min_zones: 5 }]) } });
  assert.equal(zb.ok, true, zb.error);
});

test("sql_grid refuses a bad kind or grid; the client turns that into an error", async () => {
  const bad = await hook.handle({ sdk: { logEvent: () => {} }, args: { tool: "sql_grid", kind: "oracle", grid: "{\"t\":[],\"cols\":{}}" } });
  assert.equal(bad.ok, false);
  assert.match(bad.error, /kind must be/);
  const junk = await hook.handle({ sdk: { logEvent: () => {} }, args: { tool: "sql_grid", kind: "econ", grid: "nope" } });
  assert.match(junk.error, /not JSON/);
  const c = wire.makeClient(async () => ({ ok: false, error: "boom" }));
  await assert.rejects(c.econ({ t: [1], cols: {} }), /SQL analytics \(econ\) failed: boom/);
});

test("browser: the script defines ofddSqlAnalytics on the NF api, and leaves a host's own one alone", async () => {
  const src = readFileSync(new URL("../static/sql-analytics-client.js", import.meta.url), "utf8");
  const calls = [];
  const ctx = vm.createContext({ setTimeout, location: { pathname: "/apps/static/open-fdd/index.html" },
    api: async (p, body) => {
      calls.push([p, body]);
      if (body) return { pid: 7 };
      const ans = await hook.handle({ sdk: { logEvent: () => {} }, args: calls[0][1] });
      return { runs: [{ pid: 7, state: "STATE_SUCCESS", results: { a: { events: [{ message: JSON.stringify(ans) }] } } }] };
    } });
  vm.runInContext(src, ctx);
  assert.equal(typeof ctx.ofddSqlAnalytics.econ, "function");
  const bg = { t: [T0, T0 + H, T0 + 2 * H], cols: { bas: [10, 11, 12], web: [9, null, 10] } };
  const r = await ctx.ofddSqlAnalytics.bas(bg);
  assert.equal(calls[0][0], "/api/v1/apps/open-fdd/hooks/analytics");
  assert.match(calls[1][0], /hooks\/analytics\/runs\?/);
  assert.deepEqual(JSON.parse(JSON.stringify(r)), await SA.basFromGrid("duckdb", bg));
  const own = { mine: true };
  const ctx2 = vm.createContext({ api: async () => ({}), ofddSqlAnalytics: own });
  vm.runInContext(src, ctx2);
  assert.equal(ctx2.ofddSqlAnalytics, own);
});

test("motor families through the hook equal the in-process SQL: status over command, ambiguous families skipped", async () => {
  const g = grid();
  const weeks = [T0];
  const specs = [
    { key: "a", equip: "e0", role: "supply_fan_operating_status", motor: "fan", weeks },
    { key: "b", equip: "e0", role: "supply_fan_command", motor: "ch", weeks },                    // status wins
    { key: "c", equip: "e1", role: "pump_operating_status", motor: "fan", weeks },
    { key: "d", equip: "e1", role: "pump_operating_status", motor: "ch", weeks },                  // two pump statuses: skipped
    { key: "e", equip: "e1", role: "chiller_command", motor: "ch", weeks },
  ];
  const direct = await SA.motorFromGrid("duckdb", g, specs);
  const remote = await viaHook.motor(g, specs);
  assert.deepEqual(remote, direct);
  assert.deepEqual(direct.rows.map((r) => [r.equip, r.family, r.signal]), [["e0", "supply_fan", "supply_fan_operating_status"], ["e1", "chiller", "chiller_command"]]);
  assert.equal(direct.rows[0].hours, 12 * 9, "fan 06-18 on, nine days");
  assert.deepEqual(direct.skipped, [{ equip: "e1", family: "pump", nPoints: 2, reason: "ambiguous_binding" }]);
});

test("zone percentile band through the hook equals the in-process SQL: type-7 p10/p50/p90, no band under 5 zones", async () => {
  const T = Array.from({ length: 6 }, (_, i) => T0 + i * 300000);
  const g = { t: T, cols: {} };
  for (let z = 0; z < 5; z++) g.cols[`z${z}`] = T.map((_, i) => (i === 5 ? null : 20 + z + (i % 2)));   // the last step: no zone reports
  g.cols.z4[1] = null;                                                                                   // step 1: four zones only
  const opts = { bucketSeconds: 300 };
  const direct = await SA.zoneBandFromGrid("duckdb", g, opts);
  const remote = await viaHook.zoneBand(g, opts);
  assert.deepEqual(remote, direct);
  assert.deepEqual(direct.map((r) => r.n), [5, 4, 5, 5, 5], "a step without samples has no row");
  assert.equal(direct[1].p10, null);
  assert.deepEqual([direct[0].p10, direct[0].p50, direct[0].p90].map((x) => +x.toFixed(9)), [20.4, 22, 23.6], "h = (n - 1) p over 20..24");
  await assert.rejects(() => SA.zoneBandFromGrid("duckdb", g, { bucketSeconds: 0 }), /bucket_seconds/);
});

test("box plots through the hook equal the in-process SQL: fan-running filter, type-7 quartiles, Tukey whiskers, capped outliers", async () => {
  const T = Array.from({ length: 40 }, (_, i) => T0 + i * 300000);
  const g = { t: T, cols: {
    p0: T.map((_, i) => (i < 20 ? 1 : 0)),                                          // the feeding fan runs for the first 20 samples
    a: T.map((_, i) => (i === 3 ? 500 : i)),                                          // 0..39 with one wild sample at step 3
    b: T.map((_, i) => (i < 4 ? null : 10)),                                          // no proof for this equip; 4 samples are missing
    c: T.map((_, i) => 1 + (i % 4)),
  } };
  const series = [{ key: "a", equip: "vav-a", role: "damper_position", col: "a" }, { key: "b", equip: "vav-b", role: "damper_position", col: "b" },
    { key: "c", equip: "vav-c", role: "heating_valve_position", col: "c" }];
  const opts = { series, proofs: [{ equip: "vav-a", col: "p0" }, { equip: "vav-c", col: "p0", assumed: true }], useFilter: true, perSeries: 2, total: 10 };
  const direct = await SA.boxPlotFromGrid("duckdb", g, opts);
  const remote = await viaHook.boxPlot(g, opts);
  assert.deepEqual(remote, direct);
  const by = Object.fromEntries(direct.series.map((r) => [r.key, r]));
  assert.deepEqual([by.a.filter_status, by.b.filter_status, by.c.filter_status], ["filtered", "no_run_proof_unfiltered", "assumed_single_ahu"]);
  assert.deepEqual([by.a.n_total, by.a.n, by.a.n_filtered_out], [40, 20, 20], "the 20 samples after the fan stopped are dropped");
  // kept a = 0, 1, 2, 500, 4..19: sorted 0 1 2 4 .. 19 500 (n = 20): h = 19 p -> p25 = 4.75 + .. ; the type-7 quartiles of the sorted values
  const kept = [0, 1, 2, ...Array.from({ length: 16 }, (_, i) => i + 4), 500].sort((x, y) => x - y);
  const q = (p) => { const h = (kept.length - 1) * p, lo = Math.floor(h); return kept[lo] + (h - lo) * ((kept[lo + 1] ?? kept[lo]) - kept[lo]); };
  assert.deepEqual([by.a.p25, by.a.median, by.a.p75], [q(0.25), q(0.5), q(0.75)].map((x) => +x.toFixed(6)));
  assert.equal(by.a.whisker_hi, 19);
  assert.equal(by.a.n_outliers, 1);
  assert.deepEqual(direct.outliers.map((o) => [o.key, o.equip, o.ts_ms, o.value]), [["a", "vav-a", T[3], 500]], "only the capped outlier rows");
  assert.equal(by.b.n, 36);
  assert.equal(by.b.p25, 10);
  assert.equal(by.b.n_outliers, 0);
  const off = await SA.boxPlotFromGrid("duckdb", g, { ...opts, useFilter: false });
  assert.deepEqual(off.series.map((r) => [r.filter_status, r.n]), [["off", 40], ["off", 36], ["off", 40]]);
  // fewer than 5 samples: no statistics, never a fake box
  const few = await SA.boxPlotFromGrid("duckdb", { t: T.slice(0, 4), cols: { a: [1, 2, 3, 4] } }, { series: [{ key: "a", equip: "e", role: "damper_position", col: "a" }] });
  assert.deepEqual([few.series[0].n, few.series[0].median, few.series[0].whisker_hi], [4, null, null]);
  await assert.rejects(() => SA.boxPlotFromGrid("duckdb", g, { series: [{ key: "x", equip: "e", role: "r", col: "nope" }] }), /not in the grid/);
});

test("box plots: one column per series and proof signal is accepted past the 256-column cap, inside the cell budget", async () => {
  const L = wire.LIMITS;
  assert.ok(L.boxCols > L.cols && L.boxCols * 2 <= L.cells);
  const cols = Object.fromEntries(Array.from({ length: L.cols + 1 }, (_, i) => [`s${i}`, Array(6).fill(20)]));
  const g = { t: Array.from({ length: 6 }, (_, i) => T0 + i * 300000), cols };
  assert.throws(() => wire.decodeGrid(wire.encodeGrid(g)), /columns exceeds the supported 256/);
  const series = Object.keys(cols).map((c, i) => ({ key: c, equip: `v${i}`, role: "damper_position", col: c }));
  const ans = await hook.handle({ sdk: { logEvent: () => {} }, args: { tool: "sql_grid", kind: "boxplot", grid: JSON.stringify(wire.encodeGrid(g)),
    specs: JSON.stringify([{ series, proofs: [], use_filter: true }]) } });
  assert.equal(ans.ok, true, ans.error);
  assert.equal(ans.result.series.length, L.cols + 1);
  const over = { t: [1, 2], cols: Object.fromEntries(Array.from({ length: L.boxCols + 1 }, (_, i) => [`s${i}`, [[1, 2]]])) };
  assert.throws(() => wire.decodeGrid(over, { maxCols: L.boxCols }), /columns exceeds the supported 4096/);
});

// A fake NF runs API for hookCall: `runs` is newest first, pids are strings, page_size/page_offset page it like NF.
function runsHarness(mkRuns, { ours = "5" } = {}) {
  const src = readFileSync(new URL("../static/sql-analytics-client.js", import.meta.url), "utf8");
  const urls = [];
  const answer = JSON.stringify({ ok: true, result: { mine: true } });
  const done = (pid) => ({ pid, state: "STATE_SUCCESS", results: { a: { events: [{ message: answer }] } } });
  const ctx = vm.createContext({ setTimeout: (f) => setTimeout(f, 0), location: { pathname: "/apps/static/open-fdd/index.html" },
    api: async (p, body) => {
      if (body) return { pid: ours };
      urls.push(p);
      if (urls.length > 3) throw new Error("stop polling");   // lets a never-found run end the test
      const q = new URL(p, "http://x").searchParams;
      const all = mkRuns(done);
      const off = Number(q.get("page_offset") || 0), size = Number(q.get("page_size"));
      return { runs: all.slice(off, off + size), totalCount: String(all.length) };
    } });
  vm.runInContext(src, ctx);
  return { call: () => ctx.ofddSqlAnalyticsWire.hookCall({ tool: "sql_grid" }), urls };
}

test("hookCall finds its run past page one by page_offset when 12 newer runs started meanwhile", async () => {
  const h = runsHarness((done) => [...Array.from({ length: 12 }, (_, i) => ({ pid: String(17 - i), state: "STATE_RUNNING" })), done("5")]);
  assert.deepEqual(JSON.parse(JSON.stringify(await h.call())), { ok: true, result: { mine: true } });
  assert.ok(h.urls.some((u) => /page_size=1&page_offset=12&/.test(u)), h.urls.join("\n"));
});

test("hookCall falls back to a small window when a pid is missing from the list", async () => {
  const pids = [17, 16, 15, 14, 13, 12, 11, 9, 8, 7, 6];   // pid 10 never listed, so ours (5) sits at index 11, not 12
  const h = runsHarness((done) => [...pids.map((n) => ({ pid: String(n), state: "STATE_RUNNING" })), done("5")]);
  assert.equal((await h.call()).ok, true);
  assert.ok(h.urls.some((u) => /page_size=1&page_offset=12&/.test(u)) && h.urls.some((u) => /page_size=10&page_offset=7&/.test(u)), h.urls.join(" "));
});

test("hookCall: a run on page one costs one runs request, with no offset", async () => {
  const h = runsHarness((done) => [{ pid: "6", state: "STATE_RUNNING" }, done("5")]);
  assert.equal((await h.call()).ok, true);
  assert.equal(h.urls.length, 1);
  assert.ok(!h.urls[0].includes("page_offset"));
});

test("hookCall: non-numeric pids never ask for an offset", async () => {
  const h = runsHarness((done) => [...Array.from({ length: 12 }, (_, i) => ({ pid: `x${i}`, state: "STATE_RUNNING" })), done("abc")], { ours: "abc" });
  await assert.rejects(h.call(), /stop polling/);
  assert.ok(h.urls.length > 1 && h.urls.every((u) => !u.includes("page_offset")), h.urls.join("\n"));
});
