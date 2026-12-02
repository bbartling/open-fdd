import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL("../static/charts.js", import.meta.url), "utf8");
const scheduleSource = readFileSync(new URL("../static/schedule.js", import.meta.url), "utf8");
function context(search = "") {
  const state = { href: `https://nf.example.test/app/${search ? `?${search}` : ""}`, search: search ? `?${search}` : "" };
  const ctx = vm.createContext({ URL, URLSearchParams, Intl, Date, Math, Object, Number, String, Map, Set,
    location: state, history: { pushState(_s, _t, href) { state.href = String(href); state.search = new URL(href).search; }, replaceState(_s, _t, href) { state.href = String(href); state.search = new URL(href).search; } } });
  vm.runInContext(scheduleSource, ctx, { filename: "schedule.js" });
  vm.runInContext(source, ctx, { filename: "charts.js" });
  ctx.get = (name) => vm.runInContext(name, ctx);
  return ctx;
}

test("range presets resolve to the expected elapsed intervals and All uses oldest history", () => {
  const c = context(), resolve = c.get("resolveChartRange"), now = Date.UTC(2026, 10, 10, 12);
  for (const [preset, hours] of [["1h", 1], ["24h", 24], ["1w", 168]]) {
    const r = resolve({ preset }, { nowMs: now });
    assert.equal(r.toMs - r.fromMs, hours * 3600e3);
    assert.equal(r.toMs, now);
  }
  assert.deepEqual({ ...resolve({ preset: "all" }, { nowMs: now, oldestMs: now - 1234567 }) }, { fromMs: now - 1234567, toMs: now });
  assert.deepEqual({ ...resolve({ preset: "custom", fromMs: now - 5000, toMs: now - 1000 }, { nowMs: now }) }, { fromMs: now - 5000, toMs: now - 1000 });
});

test("chart range URL state restores custom bounds and malformed links fall back to the default 7 days", () => {
  const c = context("range.points=custom&from.points=1794300000000&to.points=1794303600000");
  assert.deepEqual({ ...c.get("getChartRangeState")("points") }, { preset: "custom", fromMs: 1794300000000, toMs: 1794303600000 });
  c.get("setChartRangeState")("points", { preset: "1w" });
  assert.equal(c.get("getChartRangeState")("points").preset, "1w");
  const invalid = context("range.points=custom&from.points=bad&to.points=100");
  assert.deepEqual({ ...invalid.get("getChartRangeState")("points") }, { preset: "1w" });
  const backwards = context("range.points=custom&from.points=200&to.points=100");
  assert.deepEqual({ ...backwards.get("getChartRangeState")("points") }, { preset: "1w" });
});

test("the default range is the last 7 days for every view, in one shared place", () => {
  const c = context();
  assert.equal(c.get("DEFAULT_RANGE_PRESET"), "1w");
  assert.equal(c.get("DEFAULT_RANGE_HOURS"), 168);
  assert.deepEqual({ ...c.get("defaultChartRange")() }, { preset: "1w" });
  for (const key of ["overview", "charts", "points", "faults", "rulePlot", "rcx", "export"]) {
    assert.equal(c.get("getChartRangeState")(key).preset, "1w", `${key} starts at 7 days`);
  }
  const now = Date.UTC(2026, 10, 12, 12), r = c.get("resolveChartRange")(c.get("getChartRangeState")("charts"), { nowMs: now });
  assert.equal(r.toMs - r.fromMs, 168 * 3600e3);
  assert.equal(c.get("resolveChartRange")(undefined, { nowMs: now }).toMs - now + 168 * 3600e3, 168 * 3600e3 - 0 + 0 * 1, "no state at all: still 7 days");
  // the longer ranges stay selectable
  assert.equal(c.get("getChartRangeState")("charts").preset, "1w");
  assert.equal(context("range.charts=all").get("getChartRangeState")("charts").preset, "all");
  assert.equal(context("range.charts=24h").get("getChartRangeState")("charts").preset, "24h");
});

test("custom chart dates use the site timezone wall clock", () => {
  const c = context();
  assert.equal(c.get("chartTimeZone")("not a timezone"), "UTC");
  const display = c.get("dateTimeInputValue")(Date.UTC(2026, 0, 1, 12), "America/Chicago");
  assert.equal(display, "2026-01-01T06:00");
  assert.ok(Number.isNaN(c.get("dateTimeInputMs")("2026-03-08T02:30", "America/Chicago")), "rejects a skipped DST wall time");
  assert.equal(Number.isFinite(c.get("dateTimeInputMs")("2026-03-08T03:30", "America/Chicago")), true);
});

test("All range discovery and history reads stay in 40 UUID, count-bounded requests", async () => {
  const c = context(), calls = [];
  c.api = async (path) => {
    calls.push(path);
    const q = new URL(path, "https://nf.example.test").searchParams;
    const uuids = q.getAll("uuids");
    if (q.has("count") && q.get("count") === "1") return { data: uuids.map((uuid) => ({ uuid, values: [{ ts: "2026-11-01T00:00:00Z", double: 1 }] })) };
    return { data: uuids.map((uuid) => ({ uuid, values: [{ ts: "2026-11-01T00:00:00Z", double: 2 }] })) };
  };
  const points = Array.from({ length: 41 }, (_, i) => ({ uuid: `p-${String(i).padStart(36, "0")}` }));
  const result = await c.get("fetchRange")(points, { preset: "all" }, { nowMs: Date.parse("2026-11-02T00:00:00Z"), target: 72 });
  assert.equal(result.series.size, points.length);
  assert.equal(result.fromMs, Date.parse("2026-11-01T00:00:00Z"));
  assert.equal(calls.length, 4); // two oldest-discovery + two data batches
  for (const path of calls) {
    assert.ok(path.length <= 6000);
    assert.ok(new URL(path, "https://nf.example.test").searchParams.getAll("uuids").length <= 40);
  }
  assert.ok(calls.some((p) => new URL(p, "https://nf.example.test").searchParams.get("count") === "1"));
  assert.ok(calls.some((p) => new URL(p, "https://nf.example.test").searchParams.get("count") === "10000"));
});

test("All discovery caches successful chunks only and retries a failed chunk", async () => {
  const c = context(), calls = [];
  let failUuid = "p-40";
  c.api = async (path) => {
    calls.push(path);
    const q = new URL(path, "https://nf.example.test").searchParams, uuids = q.getAll("uuids");
    if (q.get("count") === "1") {
      if (uuids.includes(failUuid)) { failUuid = null; throw new Error("temporary oldest lookup failure"); }
      return { data: uuids.map((uuid) => ({ uuid, values: [{ ts: "2026-11-01T00:00:00Z" }] })) };
    }
    return { data: [] };
  };
  const points = Array.from({ length: 41 }, (_, i) => ({ uuid: `p-${i}` }));
  await assert.rejects(c.get("fetchRange")(points, { preset: "all" }), /temporary oldest lookup failure/);
  const firstAttempt = calls.filter((x) => new URL(x, "https://nf.example.test").searchParams.get("count") === "1");
  assert.equal(firstAttempt.length, 2);
  const result = await c.get("fetchRange")(points, { preset: "all" });
  const totalOldestReads = calls.filter((x) => new URL(x, "https://nf.example.test").searchParams.get("count") === "1");
  assert.equal(totalOldestReads.length, 3, "the completed chunk stays cached; only the failed chunk retries");
  assert.equal(result.fromMs, Date.parse("2026-11-01T00:00:00Z"));
});

test("multi-page range merges duplicate boundary timestamps, preferring the later page", async () => {
  const c = context();
  let boundary, dataPage = 0;
  c.api = async (path) => {
    const q = new URL(path, "https://nf.example.test").searchParams;
    if (q.get("count") === "1") return { data: [] };
    dataPage++;
    if (dataPage === 1) boundary = Date.parse(q.get("to"));
    return { data: [{ uuid: "p1", values: [{ ts: new Date(boundary).toISOString(), double: dataPage }] }] };
  };
  const toMs = Date.parse("2026-11-10T00:00:00Z"), fromMs = toMs - 8 * 86400000;
  const result = await c.get("fetchRange")([{ uuid: "p1" }], { preset: "custom", fromMs, toMs },
    { windowSec: 60, minWindowSec: 60, preserveWindow: true });
  assert.equal(dataPage, 2);
  assert.deepEqual(Array.from(result.series.get("p1"), (row) => Array.from(row)), [[boundary, 2]]);
});

test("custom range includes clipped edge buckets and sends exact endpoints", async () => {
  const c = context(), fromMs = Date.parse("2026-11-01T01:02:00Z"), toMs = Date.parse("2026-11-01T01:04:00Z");
  let dataUrl;
  c.api = async (path) => {
    dataUrl = path;
    return { data: [{ uuid: "p1", values: [{ ts: "2026-11-01T01:00:00Z", double: 3 }] }] };
  };
  const result = await c.get("fetchRange")([{ uuid: "p1" }], { preset: "custom", fromMs, toMs }, { windowSec: 300, minWindowSec: 300 });
  const q = new URL(dataUrl, "https://nf.example.test").searchParams;
  assert.equal(Date.parse(q.get("from")), fromMs);
  assert.equal(Date.parse(q.get("to")), toMs);
  assert.deepEqual(Array.from(result.series.get("p1"), (x) => Array.from(x)), [[fromMs, 3]]);
});

test("fetchRange fills older uncovered range from the Timescale fallback when registered", async () => {
  const c = context();
  const toMs = Date.parse("2026-11-10T00:00:00Z");
  const fromMs = toMs - 10 * 86400e3;
  const nfStart = toMs - 2 * 86400e3;
  c.api = async () => ({
    data: [{ uuid: "p1", values: [{ ts: new Date(nfStart).toISOString(), double: 72 }] }],
  });
  let tsCalls = 0;
  c.ofddTimescaleHistory = async ({ uuids, fromMs: tf, toMs: tt }) => {
    tsCalls++;
    assert.deepEqual(uuids, ["p1"]);
    assert.equal(tf, fromMs);
    assert.equal(tt, nfStart);
    return { ok: true, bucket: "1 hour", rows: [{ point_uuid: "p1", bucket: new Date(fromMs).toISOString(), avg: 66.5, max: 67, n: 1 }] };
  };
  const out = await c.get("fetchRange")(
    [{ uuid: "p1", kind: "Number" }, { uuid: "s1", kind: "String" }],
    { preset: "custom", fromMs, toMs },
    { nowMs: toMs },
  );
  assert.equal(tsCalls, 1);
  assert.equal(out.timescaleFallback.used, true);
  assert.equal(out.series.get("p1")[0][1], 66.5);
  assert.equal(out.series.get("p1").at(-1)[1], 72);
});

test("All on the Timescale backend starts at the earlier of NF's and Timescale's oldest sample (#1612)", async () => {
  const now = Date.parse("2026-11-14T00:00:00Z"), nfOldest = "2026-11-07T00:00:00Z", tsOldest = Date.parse("2026-11-02T00:00:00Z");
  const nf = (c) => {
    c.api = async (path) => {
      const q = new URL(path, "https://nf.example.test").searchParams;
      return { data: q.getAll("uuids").map((uuid) => ({ uuid, values: [{ ts: nfOldest, double: 1 }] })) };
    };
  };
  const pts = [{ uuid: "num-1" }, { uuid: "num-2" }, { uuid: "txt-1", kind: "String" }];
  // no Timescale: NF only
  const nfOnly = context(); nf(nfOnly);
  const a = await nfOnly.get("resolveChartSelection")(pts, { preset: "all" }, { nowMs: now });
  assert.equal(a.resolvedBounds.fromMs, Date.parse(nfOldest));
  // Timescale: the answer is earlier and wins; only numeric points are asked
  const full = context(); nf(full);
  const asked = [];
  full.ofddTimescaleOldest = async (uuids) => { asked.push(uuids); return { ok: true, complete: true, oldest: { "num-1": new Date(tsOldest).toISOString(), "num-2": null } }; };
  const b = await full.get("resolveChartSelection")(pts, { preset: "all" }, { nowMs: now });
  assert.deepEqual(asked.map((x) => [...x]), [["num-1", "num-2"]]);
  assert.equal(b.resolvedBounds.fromMs, tsOldest);
  assert.equal(b.oldestSource, "timescale");
  // a failed or partial Timescale answer falls back to NF's start and says so
  for (const ans of [{ ok: false, error: "boom" }, null]) {
    const f = context(); nf(f);
    f.ofddTimescaleOldest = async () => { if (!ans) throw new Error("network"); return ans; };
    const r = await f.get("resolveChartSelection")(pts, { preset: "all" }, { nowMs: now });
    assert.equal(r.resolvedBounds.fromMs, Date.parse(nfOldest));
    assert.match(r.oldestWarning, /Timescale/);
  }
  // non-All presets never ask Timescale
  const w = context(); nf(w);
  w.ofddTimescaleOldest = async () => { throw new Error("must not be called"); };
  const r = await w.get("resolveChartSelection")(pts, { preset: "1w" }, { nowMs: now });
  assert.equal(r.resolvedBounds.toMs - r.resolvedBounds.fromMs, 168 * 3600e3);
});
test("All on Timescale then draws the Timescale-only history before NF's oldest sample (#1612)", async () => {
  const now = Date.parse("2026-11-14T00:00:00Z"), nfStart = Date.parse("2026-11-07T00:00:00Z"), tsStart = Date.parse("2026-11-02T00:00:00Z");
  const c = context();
  c.api = async (path) => {
    const q = new URL(path, "https://nf.example.test").searchParams;
    return { data: q.getAll("uuids").map((uuid) => ({ uuid, values: [{ ts: new Date(nfStart).toISOString(), double: 1 }] })) };
  };
  c.ofddTimescaleOldest = async (uuids) => ({ ok: true, complete: true, oldest: Object.fromEntries(uuids.map((u) => [u, new Date(tsStart).toISOString()])) });
  const asked = [];
  c.ofddTimescaleHistory = async (q) => {
    asked.push(q);
    return { ok: true, bucket: q.bucket, rows: [{ point_uuid: "num-1", bucket: new Date(tsStart).toISOString(), avg: 7 }] };
  };
  const r = await c.get("fetchRange")([{ uuid: "num-1" }], { preset: "all" }, { nowMs: now });
  assert.equal(r.fromMs, tsStart);
  assert.equal(asked.length, 1);
  assert.equal(asked[0].fromMs, tsStart);
  assert.ok(asked[0].toMs <= nfStart, "Timescale fills only before NF's own data");
  assert.deepEqual([...r.series.get("num-1")[0]], [tsStart, 7]);
  assert.equal(r.timescaleFallback.used, true);
});
test("All on Timescale fetches a short Timescale-only interval too when Timescale set the start (#1612)", async () => {
  const now = Date.parse("2026-11-14T00:00:00Z"), nfStart = Date.parse("2026-11-13T12:00:00Z"), tsStart = nfStart - 30 * 60e3;
  const c = context();
  c.api = async (path) => {
    const q = new URL(path, "https://nf.example.test").searchParams;
    return { data: q.getAll("uuids").map((uuid) => ({ uuid, values: [{ ts: new Date(nfStart).toISOString(), double: 1 }] })) };
  };
  c.ofddTimescaleOldest = async (uuids) => ({ ok: true, complete: true, oldest: Object.fromEntries(uuids.map((u) => [u, new Date(tsStart).toISOString()])) });
  const asked = [];
  c.ofddTimescaleHistory = async (q) => {
    asked.push(q);
    return { ok: true, bucket: q.bucket, rows: [{ point_uuid: "num-1", bucket: new Date(tsStart).toISOString(), avg: 7 }] };
  };
  const r = await c.get("fetchRange")([{ uuid: "num-1" }], { preset: "all" }, { nowMs: now });
  assert.equal(r.fromMs, tsStart);
  assert.equal(asked.length, 1, "the 30-minute Timescale interval is fetched");
  assert.deepEqual([...r.series.get("num-1")[0]], [tsStart, 7]);
});

function rangeContext(search = "") { const c = context(search); c.esc = (x) => String(x); return c; }
// A range control stand-in: innerHTML writes rebuild the From / To inputs from their value attributes.
function fakeControl() {
  const inputs = new Map();
  let html = "";
  return {
    classList: { add() {} },
    get innerHTML() { return html; },
    set innerHTML(v) {
      html = v; inputs.clear();
      for (const [, attr, value] of v.matchAll(/(data-range-from|data-range-to)[^>]*value="([^"]*)"/g))
        inputs.set(`[${attr}]`, { value, setCustomValidity() {}, reportValidity() {} });
    },
    querySelector: (sel) => inputs.get(sel) || null,
    from() { return inputs.get("[data-range-from]").value; },
    to() { return inputs.get("[data-range-to]").value; },
    apply() { this.onclick({ target: { closest: (sel) => (sel === "[data-range-apply]" ? {} : null) } }); },
  };
}

test("All: From / To show the resolved oldest sample through now in the site zone, and Apply keeps that range (#1771)", async () => {
  const c = rangeContext("range.charts=all"), oldest = Date.parse("2026-11-01T00:00:00Z"), tz = "America/Chicago";
  c.api = async (path) => {
    const uuids = new URL(path, "https://nf.example.test").searchParams.getAll("uuids");
    return { data: uuids.map((uuid) => ({ uuid, values: [{ ts: "2026-11-01T00:00:00Z", double: 1 }] })) };
  };
  const el = fakeControl(), state = c.get("getChartRangeState")("charts");
  c.get("renderRangeControl")(el, { key: "charts", state, siteTz: tz });
  const toInput = c.get("dateTimeInputValue");
  assert.notEqual(el.from(), toInput(oldest, tz), "before resolving, From is only a placeholder");
  const now = Date.now();
  const range = await c.get("resolveChartSelection")([{ uuid: "p-all" }], state, { siteTz: tz, nowMs: now });
  assert.equal(range.resolvedBounds.fromMs, oldest);
  assert.equal(el.from(), "2026-10-31T19:00", "oldest sample as Chicago wall time");
  assert.equal(el.from(), toInput(range.resolvedBounds.fromMs, tz));
  assert.equal(el.to(), toInput(now, tz));
  el.apply();
  const applied = c.get("getChartRangeState")("charts");
  assert.equal(applied.preset, "custom");
  assert.equal(applied.fromMs, oldest, "Apply keeps the All start, not 24 h ago");
  assert.equal(applied.toMs, c.get("dateTimeInputMs")(toInput(now, tz), tz));
});

test("a normal preset fills From / To with its resolved bounds, also through fetchRange (#1771)", async () => {
  const c = rangeContext(), tz = "America/Chicago", now = Date.UTC(2026, 10, 23, 20, 45);
  c.api = async (path) => ({ data: new URL(path, "https://nf.example.test").searchParams.getAll("uuids").map((uuid) => ({ uuid, values: [] })) });
  const toInput = c.get("dateTimeInputValue");
  for (const [preset, hours] of [["24h", 24], ["1w", 168]]) {
    const el = fakeControl(), state = { preset };
    c.get("renderRangeControl")(el, { key: "overview", state, siteTz: tz });
    await c.get("fetchRange")([{ uuid: "p-1" }], state, { siteTz: tz, nowMs: now });
    assert.equal(el.from(), toInput(now - hours * 3600e3, tz), preset);
    assert.equal(el.to(), toInput(now, tz), preset);
  }
  assert.equal(toInput(now - 24 * 3600e3, tz), "2026-11-22T14:45");
});

test("a late answer for a replaced range does not overwrite the control's newer From / To (#1771)", async () => {
  const c = rangeContext(), tz = "UTC";
  let release;
  c.api = (path) => new Promise((resolve) => { release = () => resolve({ data: new URL(path, "https://nf.example.test").searchParams.getAll("uuids").map((uuid) => ({ uuid, values: [{ ts: "2020-01-01T00:00:00Z", double: 1 }] })) }); });
  const el = fakeControl(), stale = { preset: "all" }, fresh = { preset: "1h" }, now = Date.UTC(2026, 10, 23, 12);
  c.get("renderRangeControl")(el, { key: "points", state: stale, siteTz: tz });
  const pending = c.get("resolveChartSelection")([{ uuid: "p-stale" }], stale, { siteTz: tz, nowMs: now });
  c.get("renderRangeControl")(el, { key: "points", state: fresh, siteTz: tz });
  await c.get("resolveChartSelection")([{ uuid: "p-stale" }], fresh, { siteTz: tz, nowMs: now });
  release();
  await pending;
  assert.equal(el.from(), "2026-11-23T11:00");
  assert.equal(el.to(), "2026-11-23T12:00");
  assert.equal(c.get("syncRangeInputs")(null, { fromMs: 1, toMs: 2 }), false);
});
