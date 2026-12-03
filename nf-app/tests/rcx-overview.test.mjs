// node --test nf-app/tests/rcx-overview.test.mjs — overview RCx views (rcx-overview.js).
// Classic browser scripts run in a vm context, like app.test.mjs. NF history, ECharts and the
// theme are stubbed: fetchSeries serves fixtures (in the point's own unit), ofddRender captures the
// option it is given. The math runs in SI (ctx.series converts through units.js); charts and notes
// show the display system (ctx.units = "imperial" | "si").
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { createRequire } from "node:module";
const SA = createRequire(import.meta.url)("../hooks/lib/sql-analytics.js");

const dir = new URL("../static/", import.meta.url);
const catalog = JSON.parse(readFileSync(new URL("fdd-catalog.json", dir), "utf8"));

const HOUR = 3600e3;
const T0 = Date.UTC(2026, 9, 26);            // a Monday 00:00 UTC (ISO week 2026-W44)

function load() {
  const ctx = vm.createContext({ console, URLSearchParams, TextDecoder, atob, btoa,
    localStorage: { getItem: () => ctx.units },             // ofddUnits.displaySystem()
    // #1649: the views run the SQL analytics; in a page they reach them through the analytics hook, here in-process
    ofddSqlAnalytics: { runtime: (g, specs) => SA.runtimeFromGrid("duckdb", g, specs), motor: (g, specs) => SA.motorFromGrid("duckdb", g, specs), mech: (g, specs) => SA.mechFromGrid("duckdb", g, specs), econ: (g) => SA.econFromGrid("duckdb", g), bas: (g) => SA.basFromGrid("duckdb", g) } });
  ctx.units = "imperial";
  ctx.pickWindow = () => 3600;                // one value per hour
  ctx.FAULT_LANE = { lineStyle: { color: "red" }, areaStyle: { color: "red" } };
  ctx.ofddChart = (el) => ({ el, setOption(option) { this.option = option; } });
  ctx.rendered = [];
  ctx.ofddRender = (chart, option, name) => { chart.setOption?.(option); ctx.rendered.push({ option: chart.option || option, name }); };
  ctx.series = new Map();                      // uuid -> [[ms, v]] served by the fetchSeries stub
  ctx.fetchSeries = async (list) => new Map(list.map((p) => [p.uuid, ctx.series.get(p.uuid) || []]));
  for (const f of ["units.js", "paging.js", "nf.js", "model.js", "fdd.js", "schedule.js", "occupancy.js", "charts.js", "rcx.js", "motor-roles.js", "rcx-overview.js"]) {
    vm.runInContext(readFileSync(new URL(f, dir), "utf8"), ctx, { filename: f });
  }
  ctx.fetchSeries = async (list) => new Map(list.map((p) => [p.uuid, ctx.series.get(p.uuid) || []]));
  ctx.pickWindow = () => 3600;
  ctx.get = (name) => vm.runInContext(name, ctx);
  return ctx;
}
const arr = (x, f) => Array.from(x, f);
const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} != ${b}`);
const F2C = (f) => (f - 32) * 5 / 9;

// ---- fixture model: one AHU with every role, a chiller, weather, an ECON-1 result point ------
const rec = (name, pointType, attrs) => ({ uuid: `u-${name}`, name, pointType, attrs });
const pt = (name, markers, extra = {}) => rec(name, "POINT", { siteRef: "s", equipRef: "AHU-1", markers: `point,his,${markers}`, kind: "Number", unit: "°F", ...extra });
const AHU = rec("AHU-1", "EQUIPMENT", { id: "AHU-1", siteRef: "s", markers: "equip,ahu" });
const POINTS = [
  pt("OAT", "sensor,outside,air,temp", { class: "outside-air-temp-sensor" }),
  pt("RAT", "sensor,return,air,temp", { class: "return-air-temp-sensor" }),
  pt("MAT", "sensor,mixed,air,temp", { class: "mixed-air-temp-sensor" }),
  pt("SAT", "sensor,discharge,air,temp", { class: "discharge-air-temp-sensor" }),
  pt("FAN-S", "sensor,discharge,fan,run", { class: "discharge-run-sensor", kind: "Bool", unit: "" }),
  pt("FAN-C", "cmd,discharge,fan,run", { class: "discharge-run-cmd", kind: "Bool", unit: "" }),
  pt("DMP", "cmd,outside,damper", { class: "outside-damper-cmd", unit: "%" }),
  pt("ECON1", "fdd,fault", { ruleRef: "ECON-1", unit: "" }),
  rec("WX", "POINT", { siteRef: "s", weatherStationRef: "w", markers: "point,weather,outside,air,temp,sensor,his", kind: "Number", unit: "°F" }),
];
function setup(points = POINTS) {
  const ctx = load();
  const model = { sites: [], equips: [AHU], devices: [], points: points.map(ctx.toPoint) };
  const byName = (n) => model.points.find((p) => p.rec.name === n);
  return { ctx, model, byName };
}
const views = (ctx) => arr(ctx.get("RCX_VIEWS"));
const view = (ctx, id) => views(ctx).find((v) => v.id === id);
const hourly = (n, f) => Array.from({ length: n }, (_, i) => [T0 + i * HOUR, f(i)]);
/** Render a view against the fixture the way app.js does. */
async function renderView(ctx, model, id, hours = 48) {
  const v = view(ctx, id);
  const bound = ctx.rcxBind(v, model.equips, model, catalog);
  assert.ok(bound.length, `${id}: nothing bound`);
  const eqs = v.scope === "site" ? bound : [bound[0]];
  const note = await v.render({}, ctx.rcxContext(v, eqs, hours, model, catalog));
  return { note, out: ctx.rendered[ctx.rendered.length - 1] };
}

// ---- registration ----------------------------------------------------------------------------
test("every view uses real catalog roles and kinds, unique ids, valid scope/group", () => {
  const { ctx } = setup();
  const vs = views(ctx);
  assert.ok(vs.length >= 12);
  assert.equal(new Set(vs.map((v) => v.id)).size, vs.length);
  for (const v of vs) {
    for (const r of [...v.roles.required, ...(v.roles.anyOf || []), ...v.roles.optional]) assert.ok(catalog.roles[r] || ctx.get("FDD_EXTRA_ROLES")[r], `${v.id}: role ${r}`);
    for (const k of v.kinds) assert.ok(catalog.equipment_kinds[k], `${v.id}: kind ${k}`);
    assert.ok(["equip", "site"].includes(v.scope));
    assert.ok(["Air handlers", "Weather", "Plant", "Run hours"].includes(v.group), `${v.id}: group ${v.group}`);
    assert.ok(v.roles.required.length || (v.roles.anyOf || []).length, `${v.id} needs a required role (or an anyOf set)`);
  }
  for (const id of ["weekly-fan", "weekly-fan-cmd", "weekly-pump", "weekly-compressor", "mech-cooling-chiller-status",
    "economizer-delta", "economizer-mixed_air_temperature-residual", "economizer-temps", "bas-vs-web-oat", "bas-vs-web-oat-hist"]) {
    assert.ok(view(ctx, id), id);
  }
  assert.deepEqual(Object.keys(ctx).filter((k) => /^rcxOverview/.test(k)), ["rcxOverviewMath"]);
});

// ---- pure math ------------------------------------------------------------------------------
test("ISO weeks: Monday start (UTC), week labels, year boundary", () => {
  const { rcxOverviewMath: m } = setup().ctx;
  assert.equal(m.weekStart(Date.UTC(2026, 10, 5, 13)), Date.UTC(2026, 10, 2));
  assert.equal(m.weekStart(Date.UTC(2026, 10, 8, 23, 59)), Date.UTC(2026, 10, 2));   // Sunday stays in the week
  assert.equal(m.isoWeekLabel(Date.UTC(2026, 10, 5)), "2026-W45");
  assert.equal(m.isoWeekLabel(Date.UTC(2027, 0, 1)), "2026-W53");
  assert.equal(m.isoWeekLabel(Date.UTC(2025, 11, 29)), "2026-W01");
});

// #1649: run hours, cooling bins and the economizer are SQL (sql/analytics/*.sql, pandas parity in tests/test_sql_*.py);
// these pin the definitions the charts rely on, through the same SQL the views run.
const SQL = { runtime: (g, specs) => SA.runtimeFromGrid("duckdb", g, specs), mech: (g, specs) => SA.mechFromGrid("duckdb", g, specs) };
const MON = Date.UTC(2026, 9, 26), WEEK = 7 * 86400e3;
const runtime1 = async (t, v, o = {}) => (await SA.runtimeFromGrid("duckdb", { t, cols: { m: v, o: o.oat || null } },
  [{ key: 0, motor: "m", oat: o.oat ? "o" : null, weekOf: (ms) => MON + Math.floor((ms - MON) / WEEK) * WEEK }])).get(0);

test("weekly runtime (SQL): 0.05 on-limit, percent inputs, gap cap, week split, OAT while on", async () => {
  // Sunday 22:00 .. Monday 04:00 (UTC): 6 hourly samples ending in week 2026-W45's Monday.
  const sun = Date.UTC(2026, 10, 1, 22);
  const t = Array.from({ length: 7 }, (_, i) => sun + i * HOUR);
  const w = await runtime1(t, new Array(7).fill(1));
  assert.deepEqual([...w.keys()], [MON, MON + WEEK]);
  assert.equal(w.get(MON).hours, 2);                            // 22:00, 23:00 intervals
  assert.equal(w.get(MON + WEEK).hours, 4);                     // 00:00..03:00 intervals (last sample has no interval)
  assert.equal(w.get(MON + WEEK).partial, true);                // under 6 days observed
  // any > 5 % counts the whole interval; percent inputs are normalized (50 -> 0.5); <= 0.05 is off
  assert.equal((await runtime1(t, [0.3, 50, 0.04, 0, 0, 0, 0])).get(MON).hours, 2);
  assert.equal((await runtime1(t, [0.05, 0.05, 1, 0, 0, 0, 0])).has(MON), false, "no running time: no week row (pandas)");
  // a gap longer than the 3600 s cap is not counted
  const gap = [T0, T0 + HOUR, T0 + 6 * HOUR, T0 + 7 * HOUR];
  assert.equal((await runtime1(gap, [1, 1, 1, 1])).get(MON).hours, 2);
  // average OAT is taken while running only
  const o = await runtime1(t, [1, 0, 1, 0, 0, 0, 0], { oat: [40, 99, 60, 99, 99, 99, 99] });
  assert.equal(o.get(MON).oat, 40);
  assert.equal(o.get(MON + WEEK).oat, 60);
});

test("cooling bins (SQL): bins are fixed in degC (50..90 degF); labels follow the display system", async () => {
  const { rcxOverviewMath: m } = setup().ctx;
  assert.deepEqual(arr(m.oatBinLabels()), ["<10", "10-16", "16-21", "21-27", "27-32", ">=32"]);
  assert.deepEqual(arr(m.oatBinLabels((c) => c * 1.8 + 32)), ["<50", "50-60", "60-70", "70-80", "80-90", ">=90"]);
  assert.equal(SA.MECH_OAT_BIN_LABELS.length, 6);
  const t = Array.from({ length: 6 }, (_, i) => T0 + i * HOUR);
  const bins = async (a, oat) => (await SQL.mech({ t, cols: { a, o: oat } }, [{ key: 0, proof: "a", oat: "o" }])).get(0);
  // the same physical temperatures (given in degC) land in the same bins whichever labels are shown
  assert.deepEqual(await bins([1, 1, 0, 1, 1, 1], [45, 55, 55, 75, 95, 95].map(F2C)), [1, 1, 0, 1, 0, 1]);   // last sample has no interval
  assert.deepEqual(await bins([1, 1, 1, 1, 1, 1], [5, 5, 12, 33, 33, 33]), [2, 1, 0, 0, 0, 2]);
});

test("economizer (SQL): fan gate, identifiable delta (5.5556 delta degC = 10 delta degF), OA fraction, mixing residual", async () => {
  const { rcxOverviewMath: m } = setup().ctx;
  near(m.ECON_DT_MIN_C, 50 / 9, 1e-12);
  near(SA.ECON_DIAG_DT_MIN_C, m.ECON_DT_MIN_C, 1e-12);          // the caption constant is the SQL's
  const edge = await SA.econFromGrid("duckdb", { t: [1, 2, 3], cols: { return_air_temperature: [21, 21, 21], mixed_air_temperature: [18, 18, 18], fan: [1, 1, 1], outdoor_air_intake_temperature: [21 - 5.5, 21 - 5.6, 21 + 5.6] } });
  assert.deepEqual(edge.rows.map((r) => r.ident), [false, true, true]);
  const g = { t: [1, 2, 3, 4, 5], cols: {
    outdoor_air_intake_temperature: [10, 10, 10, 10, 10], return_air_temperature: [30, 30, 30, 30, 30], mixed_air_temperature: [20, 25, 20, 30, 20],
    fan: [1, 1, 0, 1, 1], discharge_air_temperature: [13, 13, 13, 13, 13], damper: [50, 50, 50, 50, null] } };
  const { rows, summary } = await SA.econFromGrid("duckdb", g);
  assert.deepEqual(rows.map((r) => r.t), [1, 2, 4, 5]);          // fan off (t=3) dropped
  assert.deepEqual([rows[0].dOR, rows[0].dMR, rows[0].oaFrac, rows[0].matPred, rows[0].matResid], [-20, -10, 50, 20, 0]);
  assert.equal(rows[1].matResid, 5);
  assert.equal(rows[2].oaFrac + 0, 0);                         // SQL may give -0
  assert.deepEqual([rows[3].matResid, rows[3].damperPct], [null, null]);   // no damper reading
  assert.deepEqual([summary.n, summary.nIdent, summary.medianResid, summary.maeResid], [4, 4, 5, 5]);
  // not identifiable below the minimum delta: no OA fraction
  const lo = await SA.econFromGrid("duckdb", { ...g, cols: { ...g.cols, outdoor_air_intake_temperature: [27, 27, 27, 27, 27] } });
  assert.ok(lo.rows.length && lo.rows.every((r) => !r.ident && r.oaFrac === null));
});

test("BAS vs web (SQL): web joined as-of within its cadence, delta, band stats; histogram", async () => {
  const { rcxOverviewMath: m } = setup().ctx;
  const t = Array.from({ length: 8 }, (_, i) => T0 + i * HOUR);
  const bas = [50, 51, 52, 53, 54, 55, 56, 57];
  const web = [50, null, null, 50, null, null, 50, null];       // 3 h cadence
  assert.equal(SA.webMaxAgeMs(t, bas, web), 4.5 * HOUR);       // max(1.5 x 3 h web, 2 x 1 h BAS), as pandas
  const r = await SA.basFromGrid("duckdb", { t, cols: { bas, web } });
  assert.deepEqual(r.rows.map((x) => x.d), [0, 1, 2, 3, 4, 5, 6, 7]);
  assert.equal(r.band, 2);                                      // delta degC (= 3.6 delta degF)
  assert.equal(r.stats.n, 8);
  assert.equal(r.stats.bias, 3.5);
  assert.equal(r.stats.maxAbs, 7);
  assert.equal(r.stats.withinBand, 3 / 8);                      // |d| <= 2 degC: 0, 1, 2
  // stale web (older than the bound) is not joined: one reading, BAS hourly -> limit 2 h, three samples pair
  const stale = await SA.basFromGrid("duckdb", { t, cols: { bas, web: [10, null, null, null, null, null, null, null] } });
  assert.deepEqual(stale.rows.map((x) => x.t), t.slice(0, 3));
  // histogram: contiguous bins, ends clamped
  const h = m.deltaHist([0.2, 0.4, 1.6, -0.7, 100], 1);
  assert.deepEqual(arr(h.labels).slice(0, 3), ["-1", "0", "1"]);
  assert.deepEqual(arr(h.counts).slice(0, 3), [1, 2, 1]);
  assert.equal(h.counts[h.counts.length - 1], 1);
  assert.equal(h.labels[h.labels.length - 1], "20");
});

test("mergeFaultLanes ORs equips into one time-ordered lane", () => {
  const { rcxOverviewMath: m } = setup().ctx;
  assert.deepEqual(arr(m.mergeFaultLanes([[[2, 0], [1, 1]], [[2, 1], [3, 0]], null]), (x) => arr(x)), [[1, 1], [2, 1], [3, 0]]);
});

// ---- views end to end (stubbed NF history) ----------------------------------------------------
test("weekly-fan view: runtime bars per equip, fault lane last when the SCHED-247 result point exists", async () => {
  const withResult = [...POINTS, pt("SCHED", "fdd,fault", { ruleRef: "SCHED-247", unit: "" })];
  const { ctx, model, byName } = setup(withResult);
  ctx.series.set(byName("FAN-S").uuid, hourly(48, (i) => (i < 24 ? 1 : 0)));
  ctx.series.set(byName("OAT").uuid, hourly(48, () => 40));
  ctx.series.set(byName("WX").uuid, hourly(48, () => 40));      // weather outdoor air is preferred over the equip outdoor_air_intake_temperature
  ctx.series.set(byName("SCHED").uuid, hourly(48, (i) => (i > 30 ? 1 : 0)));
  const { note, out } = await renderView(ctx, model, "weekly-fan", 48);
  const o = out.option;
  // one stack per equip: in-schedule + after-hours bars add up to the 24 hourly intervals while on
  const bars = o.series.filter((s) => s.type === "bar");
  assert.deepEqual(arr(bars, (b) => b.name), ["AHU-1", "AHU-1 (after hours)"]);
  const sum = (b) => b.data.reduce((a, [, h]) => a + h, 0);
  assert.equal(sum(bars[0]) + sum(bars[1]), 24);
  assert.equal(sum(bars[0]), 10);                                // no NF schedule, no site tz: default Mon-Fri 07-17 (UTC) = 10 h of Monday
  // the schedule reference is a step line labelled as the default calendar
  const ref = o.series.find((s) => /^schedule /.test(s.name));
  assert.equal(ref.name, "schedule 58 h/week (default)");
  assert.equal(ref.step, "end");
  assert.deepEqual(arr(ref.data[0]), [T0, 58]);
  assert.ok(o.series.some((s) => /Avg OAT/.test(s.name)));
  // lane = last grid / x axis / y axis / series
  assert.equal(o.series[o.series.length - 1].name, "SCHED-247");
  assert.equal(o.grid.length, 2);
  assert.equal(o.grid[o.grid.length - 1].height, 26);
  assert.equal(o.series[o.series.length - 1].xAxisIndex, o.xAxis.length - 1);
  assert.ok(o.xAxis.every((x) => x.min === o.xAxis[0].min));
  assert.match(note, /ISO weeks/);
  // supply_fan_command view yields to supply_fan_operating_status: this equip has a status point, so nothing to draw
  ctx.series.set(byName("FAN-C").uuid, hourly(48, () => 1));
  const cmd = await view(ctx, "weekly-fan-cmd").render({}, ctx.rcxContext(view(ctx, "weekly-fan-cmd"),
    ctx.rcxBind(view(ctx, "weekly-fan-cmd"), model.equips, model, catalog), 48, model, catalog));
  assert.match(cmd, /counted by the supply_fan_operating_status view/);
});

test("weekly runtime keeps week buckets visible for a one-hour historical range and bounds fault lanes to it", async () => {
  const result = pt("SCHED", "fdd,fault", { ruleRef: "SCHED-247", unit: "" });
  const { ctx, model, byName } = setup([...POINTS, result]);
  const fromMs = T0 + 2 * 86400e3 + 12 * HOUR, toMs = fromMs + HOUR;
  const range = { preset: "custom", resolvedBounds: { fromMs, toMs } };
  const calls = [];
  ctx.fetchRange = async (points, selected, options) => {
    calls.push({ selected, options });
    return { series: new Map(points.map((p) => [p.uuid, p.rec.name === "SCHED" ? [[fromMs, 1]]
      : p.rec.name === "FAN-S" ? [[fromMs, 1], [fromMs + 5 * 60e3, 1]] : p.rec.name === "OAT" ? [[fromMs, 10]] : []])) };
  };
  const v = view(ctx, "weekly-fan"), bound = ctx.rcxBind(v, model.equips, model, catalog);
  const note = await v.render({}, ctx.rcxContext(v, bound, 1, model, catalog, range, "UTC"));
  assert.ok(ctx.rendered.length, `weekly chart should render: ${note}`);
  const option = ctx.rendered.at(-1).option;
  const lane = option.series.at(-1);
  assert.ok(calls.some((c) => c.selected === range && c.options.method === "MAX"), "fault result history uses the selected interval");
  assert.deepEqual(arr(lane.data, (x) => arr(x)), [[fromMs, 1]]);
  assert.ok(option.xAxis[0].min <= fromMs && option.xAxis[0].max > toMs, "weekly aggregate axis still spans its whole week");

  const chart = ctx.rcxContext(v, bound, 1, model, catalog, range, "UTC").chart({});
  chart.setOption({ xAxis: { type: "time" }, series: [] });
  assert.equal(chart.option.xAxis.min, fromMs, "ordinary time axes retain the selected lower bound");
  assert.equal(chart.option.xAxis.max, toMs, "ordinary time axes retain the selected upper bound");
  assert.equal(typeof chart.option.xAxis.axisLabel.formatter, "function", "site-time formatting remains installed");
});

test("no result point -> no fault lane", async () => {
  const { ctx, model, byName } = setup(POINTS.filter((p) => p.name !== "ECON1"));
  for (const n of ["OAT", "RAT", "MAT", "FAN-S", "DMP"]) ctx.series.set(byName(n).uuid, hourly(24, () => 1));
  ctx.series.get(byName("OAT").uuid).forEach((s) => (s[1] = 50));
  ctx.series.get(byName("RAT").uuid).forEach((s) => (s[1] = 70));
  ctx.series.get(byName("MAT").uuid).forEach((s) => (s[1] = 60));
  ctx.series.get(byName("DMP").uuid).forEach((s) => (s[1] = 50));
  const { out } = await renderView(ctx, model, "economizer-mixed_air_temperature-residual", 24);
  assert.ok(!Array.isArray(out.option.grid), "grid stays a single object without a lane");
  assert.equal(out.option.series.length, 1);
});

test("economizer views: lane is the last grid when ECON-1 result exists; delta scatter has none", async () => {
  const { ctx, model, byName } = setup();
  const set = (n, f) => ctx.series.set(byName(n).uuid, hourly(24, f));
  set("OAT", () => 50); set("RAT", () => 70); set("MAT", (i) => 60 + (i % 3)); set("SAT", () => 55);
  set("FAN-S", () => 1); set("DMP", () => 50); set("ECON1", (i) => (i > 12 ? 1 : 0));
  for (const id of ["economizer-mixed_air_temperature-residual", "economizer-temps"]) {
    const { out } = await renderView(ctx, model, id, 24);
    const o = out.option;
    assert.equal(o.series[o.series.length - 1].name, "ECON-1", id);
    assert.equal(o.grid[o.grid.length - 1].height, 26, id);
    assert.equal(o.yAxis[o.yAxis.length - 1].gridIndex, o.grid.length - 1, id);
    assert.ok(o.series[o.series.length - 1].areaStyle === ctx.FAULT_LANE.areaStyle);
  }
  const resid = ctx.rendered.find((r) => r.name === "economizer_mat_residual").option.series[0].data;
  assert.deepEqual(arr(resid, (d) => d[1]).slice(0, 3), [0, 1, 2]);   // MAT 60..62 vs mixing model 60
  const scatter = await renderView(ctx, model, "economizer-delta", 24);
  assert.ok(scatter.out.option.series.every((s) => s.type === "scatter"));
  assert.ok(!Array.isArray(scatter.out.option.grid));
});

test("bas-vs-web views: overlay with OAT-METEO lane, band uses theme colors, histogram has no lane", async () => {
  const meteo = [...POINTS, pt("OATM", "fdd,fault", { ruleRef: "OAT-METEO", unit: "" })];
  const { ctx, model, byName } = setup(meteo);
  ctx.series.set(byName("OAT").uuid, hourly(24, (i) => 50 + (i % 2)));
  ctx.series.set(byName("WX").uuid, hourly(24, () => 50));
  ctx.series.set(byName("OATM").uuid, hourly(24, (i) => (i > 20 ? 1 : 0)));
  const { note, out } = await renderView(ctx, model, "bas-vs-web-oat", 24);
  const o = out.option;
  assert.equal(o.series[o.series.length - 1].name, "OAT-METEO");
  assert.deepEqual(arr(o.series.slice(0, 2), (s) => s.name), ["Web OAT", "BAS outdoor_air_intake_temperature"]);
  assert.equal(o.series[3].areaStyle.color, undefined);         // color comes from the theme palette
  near(o.series[3].data[0][1], 7.2, 1e-9);                      // 2 x 3.6 delta degF band (2 degC in SI math)
  assert.match(note, /bias 0\.50 Δ°F/);
  const h = await renderView(ctx, model, "bas-vs-web-oat-hist", 24);
  assert.ok(!Array.isArray(h.out.option.grid));
  assert.deepEqual(arr(h.out.option.series[0].data), [12, 12]);
});

test("mech-cooling view bins on-hours by web OAT", async () => {
  const { ctx, model } = setup([
    rec("CH-1", "POINT", { siteRef: "s", equipRef: "AHU-1", markers: "point,his,compressor,run,sensor", kind: "Bool" }),
    POINTS[8],
  ]);
  const byName = (n) => model.points.find((p) => p.rec.name === n);
  ctx.series.set(byName("CH-1").uuid, hourly(10, (i) => (i < 5 ? 1 : 0)));
  ctx.series.set(byName("WX").uuid, hourly(10, () => 85));
  const { out } = await renderView(ctx, model, "mech-cooling-compressor-status", 10);
  const bar = out.option.series[0];
  assert.equal(bar.name, "AHU-1");
  assert.deepEqual(arr(out.option.xAxis.data), ["<50", "50-60", "60-70", "70-80", "80-90", ">=90"]);
  assert.deepEqual(arr(bar.data), [null, null, null, null, 5, null]);
});

// ---- the same physical data in degF and degC points: same SI decisions, display switches last ----
function unitSetup(unit) {
  const conv = unit === "°F" ? (f) => f : F2C;                  // fixtures are written in degF
  const pts = POINTS.map((p) => (p.attrs.unit === "°F" ? { ...p, attrs: { ...p.attrs, unit } } : p));
  const s = setup(pts.concat([pt("OATM", "fdd,fault", { ruleRef: "OAT-METEO", unit: "" })]));
  const set = (n, f) => s.ctx.series.set(s.byName(n).uuid, hourly(48, (i) => conv(f(i))));
  set("OAT", (i) => 50 + (i % 2)); set("WX", () => 50); set("RAT", () => 70); set("MAT", (i) => 60 + (i % 3));
  set("SAT", () => 55);
  s.ctx.series.set(s.byName("DMP").uuid, hourly(48, () => 50));   // percent: not a temperature, never converted
  s.ctx.series.set(s.byName("FAN-S").uuid, hourly(48, () => 1));
  return s;
}

test("BAS vs web OAT: a degF point and a degC point give the same decision (within band %, bias)", async () => {
  const f = unitSetup("°F"), c = unitSetup("°C");
  const rf = await renderView(f.ctx, f.model, "bas-vs-web-oat", 48), rc = await renderView(c.ctx, c.model, "bas-vs-web-oat", 48);
  assert.equal(rf.note, rc.note);                               // 24 + 24 samples, bias 0.50 delta degF, 100 % in band
  assert.match(rf.note, /within band 100%/);
  const a = rf.out.option.series[1].data, b = rc.out.option.series[1].data;
  a.forEach(([, v], i) => near(v, b[i][1], 1e-9));
});

test("display system switches last: SI shows degC / delta degC, imperial degF / delta degF, same math", async () => {
  const s = unitSetup("°F");
  s.ctx.units = "imperial";
  const imp = await renderView(s.ctx, s.model, "bas-vs-web-oat", 48);
  s.ctx.units = "si";
  const si = await renderView(s.ctx, s.model, "bas-vs-web-oat", 48);
  assert.equal(imp.out.option.yAxis.name, "°F"); assert.equal(si.out.option.yAxis.name, "°C");
  near(imp.out.option.series[1].data[0][1], 50, 1e-9);          // BAS 50 degF ...
  near(si.out.option.series[1].data[0][1], 10, 1e-9);           // ... = 10 degC
  assert.match(si.note, /bias 0\.28 Δ°C/);                      // 0.5 delta degF = 0.278 delta degC
  near(si.out.option.series[3].data[0][1], 4, 1e-9);            // band = 2 x 2 delta degC (imperial: 7.2)
  // economizer scatter: the identifiable-delta note shows 10 delta degF or 5.6 delta degC
  const eImp = (s.ctx.units = "imperial", await renderView(s.ctx, s.model, "economizer-delta", 48));
  const eSi = (s.ctx.units = "si", await renderView(s.ctx, s.model, "economizer-delta", 48));
  assert.match(eImp.note, />= 10\.0 Δ°F/); assert.match(eSi.note, />= 5\.6 Δ°C/);
  const x = (o) => o.series.flatMap((q) => q.data.map((d) => d[0]));
  x(eImp.out.option).forEach((v, i) => near(v, x(eSi.out.option)[i] * 1.8, 0.02));
});

test("economizer residual / mech-cooling: degF and degC points give identical SI decisions", async () => {
  const f = unitSetup("°F"), c = unitSetup("°C");
  const rf = await renderView(f.ctx, f.model, "economizer-mixed_air_temperature-residual", 48), rc = await renderView(c.ctx, c.model, "economizer-mixed_air_temperature-residual", 48);
  assert.equal(rf.note, rc.note);
  assert.deepEqual(arr(rf.out.option.series[0].data, (d) => d[1]), arr(rc.out.option.series[0].data, (d) => d[1]));
});

// ---- AHU run hours per day (replaces the weekly "Supply fans (command)" bars in the RCx tab) -----------------
// Truth for the fixtures is computed by an independent integration: consecutive valid samples, interval length <= 3600 s
// counts when the sample at its start is on (> 5 %), bucketed by the calendar day of that sample.
function truthHours(t, v, dayOf, gapSec = 3600) {
  const rows = t.map((x, i) => [x, v[i]]).filter(([, x]) => x != null);
  const out = new Map();
  for (let j = 0; j + 1 < rows.length; j++) {
    const dt = (rows[j + 1][0] - rows[j][0]) / 1000;
    if (dt <= 0 || dt > gapSec || !(rows[j][1] > 0.05)) continue;
    const d = dayOf(rows[j][0]);
    out.set(d, (out.get(d) || 0) + dt / 3600);
  }
  return out;
}

test("daily runtime hours equal the raw-data truth on a 5-minute grid, with a data gap (UTC days)", async () => {
  const { rcxOverviewMath: m } = setup().ctx;
  const STEP = 300e3, t = [], v = [];
  for (let x = T0; x < T0 + 3 * 24 * HOUR; x += STEP) {
    const h = ((x - T0) / HOUR) % 24, day = Math.floor((x - T0) / (24 * HOUR));
    t.push(x);
    // fan runs 08:00-17:30 every day; on day 1 the sensor is silent 12:00-13:00 (null samples: an uncovered gap, not "off")
    const silent = day === 1 && h >= 12 && h < 13;
    v.push(silent ? null : (h >= 8 && h < 17.5 ? 1 : 0));
  }
  const dayOf = (ms) => new Date(ms).toISOString().slice(0, 10);
  const truth = truthHours(t, v, dayOf);
  const [got] = await m.dailyRuntimes(SQL, { t, cols: { v } }, ["v"]);
  assert.deepEqual(arr(got, (d) => d.day), ["2026-10-26", "2026-10-27", "2026-10-28"]);
  near(got[0].hours, 9.5, 1e-9);
  near(got[2].hours, 9.5, 1e-9);
  near(got[1].hours, 9.5 - 65 / 60, 1e-9);                      // the 11:55 -> 13:00 interval is longer than 3600 s and dropped
  for (const d of got) near(d.hours, truth.get(d.day), 1e-9);   // and agrees with the independent integration
});

test("daily runtime: calendar days follow the site time zone; on = above 5 %, the whole interval", async () => {
  const { rcxOverviewMath: m } = setup().ctx;
  const start = Date.UTC(2026, 6, 1), t = [], v = [];
  for (let x = start; x < start + 48 * HOUR; x += 300e3) {
    const h = (x - start) / HOUR;
    t.push(x); v.push(h >= 27 && h < 33 ? 1 : 0);                // 03:00-09:00 UTC on Jul 2 = 22:00 (Jul 1) .. 04:00 (Jul 2) in CDT
  }
  const [chicago] = await m.dailyRuntimes(SQL, { t, cols: { v } }, ["v"], { tz: "America/Chicago" });
  const [utc] = await m.dailyRuntimes(SQL, { t, cols: { v } }, ["v"], { tz: "UTC" });
  const hoursByDay = (rows) => Object.fromEntries(arr(rows, (d) => [d.day, +d.hours.toFixed(6)]));
  assert.deepEqual(hoursByDay(chicago), { "2026-06-30": 0, "2026-07-01": 2, "2026-07-02": 4 });
  assert.deepEqual(hoursByDay(utc), { "2026-07-01": 0, "2026-07-02": 6 });
  const tz = "America/Chicago", dayOf = m.dayKeyer(tz);
  const truth = truthHours(t, v, (ms) => new Date(dayOf(ms)).toISOString().slice(0, 10));
  for (const d of chicago) near(d.hours, truth.get(d.day) || 0, 1e-9);
  // a resampled Bool of 0.5 is on (> 5 %): the whole interval counts, as in the weekly hours and the SQL pack
  const [half] = await m.dailyRuntimes(SQL, { t: [T0, T0 + HOUR, T0 + 2 * HOUR], cols: { v: [0.5, 0.5, 0.5] } }, ["v"]);
  assert.equal(half[0].hours, 2);
  const [off] = await m.dailyRuntimes(SQL, { t: [T0, T0 + HOUR], cols: { v: [0.04, 0.04] } }, ["v"]);
  assert.deepEqual(arr(off, (d) => d.hours), [0], "5 % or less is off; the day still gets a row");
});

test("ahu-runtime-daily view: hours per day per AHU from fan status, labelled; command only where there is no status", async () => {
  const { ctx, model, byName } = setup();
  ctx.series.set(byName("FAN-S").uuid, hourly(48, (i) => (i % 24 >= 8 && i % 24 < 16 ? 1 : 0)));
  const v = view(ctx, "ahu-runtime-daily");
  assert.equal(v.headline, true);
  assert.ok(!v.fleet, "an AHU's own runtime also belongs to a single-device view");
  const bound = ctx.rcxBind(v, model.equips, model, catalog), kpis = [];
  const note = await v.render({}, ctx.rcxContext(v, bound, 48, model, catalog, null, "UTC", { kpis }));
  const o = ctx.rendered[ctx.rendered.length - 1].option;
  assert.deepEqual(arr(o.series, (s) => [s.name, arr(s.data)]), [["AHU-1 (status)", [8, 8]]]);
  assert.deepEqual(arr(o.xAxis.data), ["2026-10-26", "2026-10-27"]);
  assert.equal(o.yAxis.max, 24);
  assert.equal(kpis[0].id, "ahu-run-hours"); assert.equal(kpis[0].value, "8.0 h");
  assert.match(note, /from status/);
  assert.ok(!view(ctx, "weekly-fan").tabHidden && !view(ctx, "weekly-fan-cmd").tabHidden, "the weekly AHU runtime chart is back on the tab (daily stays as the headline)");
  // an AHU with only a command point: same chart, labelled "command"
  const noStatus = setup(POINTS.filter((p) => p.name !== "FAN-S"));
  noStatus.ctx.series.set(noStatus.byName("FAN-C").uuid, hourly(48, (i) => (i % 24 >= 6 && i % 24 < 12 ? 1 : 0)));
  const r = await renderView(noStatus.ctx, noStatus.model, "ahu-runtime-daily", 48);
  assert.deepEqual(arr(r.out.option.series, (s) => [s.name, arr(s.data)]), [["AHU-1 (command)", [6, 6]]]);
  assert.match(r.note, /from command \(no status point\)/);
  // no fan point at all: the AHU does not bind (listed as missing "supply_fan_operating_status or supply_fan_command")
  const none = setup(POINTS.filter((p) => !/^FAN/.test(p.name)));
  assert.equal(none.ctx.rcxBind(view(none.ctx, "ahu-runtime-daily"), none.model.equips, none.model, catalog).length, 0);
});

test("BAS vs web OAT is an FDD-tab chart (signals + OAT-METEO fault lane) under Weather; the deviation histogram is not drawn", () => {
  const { ctx } = setup();
  const v = view(ctx, "bas-vs-web-oat");
  assert.equal(v.tab, "fdd");
  assert.equal(v.group, "Weather");
  assert.equal(v.groupOf([{ kinds: ["ahu"] }]), "Weather", "never filed under the air handlers");
  assert.equal(v.groupOf([{ kinds: ["boiler"] }]), "Boiler / hot-water plant", "a hard-wired OA sensor on the boiler sits under the plant");
  assert.equal(view(ctx, "bas-vs-web-oat-hist").tabHidden, true);
  assert.equal(ctx.rcxPlan([AHU], { points: [] , equips: [AHU], sites: [] }, catalog, { tab: "rcx" }).ready.some((r) => r.view.id === "bas-vs-web-oat"), false);
});

test("plant motors keep their weekly charts (the daily ones are registered only); cooling hours are one chart for all modeled cooling devices", async () => {
  const { ctx } = setup();
  const vs = views(ctx), byId = Object.fromEntries(vs.map((v) => [v.id, v]));
  for (const v of vs.filter((x) => /^weekly-/.test(x.id))) assert.ok(!v.tabHidden, `${v.id} is drawn`);
  for (const id of ["runtime-daily-pump", "runtime-daily-chw-pump", "runtime-daily-cw-pump", "runtime-daily-compressor", "runtime-daily-chiller", "runtime-daily-tower-fan"]) {
    assert.equal(byId[id].group, "Plant", id); assert.equal(byId[id].tabHidden, true, `${id}: the weekly chart replaces it`);
  }
  assert.deepEqual(Array.from(byId["runtime-daily-chiller"].roles.anyOf), ["chiller_operating_status", "chiller_command"], "status before command");
  for (const id of ["mech-cooling-compressor-status", "mech-cooling-chiller-status", "mech-cooling-chiller-cmd"]) assert.equal(byId[id].tabHidden, true);
  assert.equal(byId["mech-cooling-hours"].scope, "site", "one chart includes every relevant device (no picker)");
  assert.deepEqual(Array.from(byId["mech-cooling-hours"].roles.anyOf), ["chiller_operating_status", "compressor_operating_status", "dx_cooling", "chiller_command", "compressor_cmd", "dx_cool_cmd"], "statuses before commands; no CHW valve");
  // AHU / RTU DX proof binds (by markers, no catalog role needed)
  const RTU = rec("RTU-1", "EQUIPMENT", { id: "RTU-1", siteRef: "s", markers: "equip,ahu,rtu" });
  const dx = setup([rec("DX", "POINT", { siteRef: "s", equipRef: "RTU-1", markers: "point,his,dx,cool,cmd", kind: "Bool", unit: "" }),
    rec("CV", "POINT", { siteRef: "s", equipRef: "RTU-1", markers: "point,his,cool,valve,cmd", class: "chilled-water-cool-valve-cmd", kind: "Number", unit: "%" })]);
  dx.model.equips = [RTU];
  const bound = dx.ctx.rcxBind(view(dx.ctx, "mech-cooling-hours"), [RTU], dx.model, catalog);
  assert.equal(bound.length, 1);
  assert.deepEqual(arr(bound[0].bound.dx_cool_cmd, (p) => p.rec.name), ["DX"]);
  const valveOnly = setup([rec("CV", "POINT", { siteRef: "s", equipRef: "RTU-1", markers: "point,his,cool,valve,cmd", class: "chilled-water-cool-valve-cmd", kind: "Number", unit: "%" })]);
  valveOnly.model.equips = [RTU];
  assert.equal(valveOnly.ctx.rcxBind(view(valveOnly.ctx, "mech-cooling-hours"), [RTU], valveOnly.model, catalog).length, 0, "a CHW valve is never cooling proof");
  // a chiller with both status and command is drawn once, from the status; labelled
  const CH = rec("CH-1", "EQUIPMENT", { id: "CH-1", siteRef: "s", markers: "equip,chiller" });
  const chp = (n, m, extra = {}) => rec(n, "POINT", { siteRef: "s", equipRef: "CH-1", markers: `point,his,${m}`, kind: "Bool", unit: "", ...extra });
  const mk = setup([chp("CH-S", "chiller,run,sensor"), chp("CH-C", "chiller,run,cmd"), rec("WX2", "POINT", { siteRef: "s", weatherStationRef: "w", markers: "point,weather,outside,air,temp,his", kind: "Number", unit: "°F" })]);
  mk.model.equips = [CH];
  mk.ctx.series.set(mk.byName("CH-S").uuid, hourly(48, (i) => (i < 12 ? 1 : 0)));
  mk.ctx.series.set(mk.byName("CH-C").uuid, hourly(48, () => 1));
  mk.ctx.series.set(mk.byName("WX2").uuid, hourly(48, () => 75));
  const r = await renderView(mk.ctx, mk.model, "runtime-daily-chiller", 48);
  assert.deepEqual(arr(r.out.option.series, (x) => [x.name, arr(x.data)]), [["CH-1 (status)", [12, 0]]]);
  const c = await renderView(mk.ctx, mk.model, "mech-cooling-hours", 48);
  assert.deepEqual(arr(c.out.option.series, (x) => x.name), ["CH-1"], "one series per device, named by the device");
  assert.match(c.note, /CH-1: chiller operating status/, "the proof is the status, not the command");
  assert.ok(c.out.option.series[0].data.some((h) => h > 0));
  // every cooling device of the site on ONE chart (no device picker): a chiller (status) and a DX rooftop unit (command)
  const RTU2 = rec("RTU-2", "EQUIPMENT", { id: "RTU-2", siteRef: "s", markers: "equip,ahu,rtu" });
  const both = setup([chp("CH-S", "chiller,run,sensor"), rec("DX2", "POINT", { siteRef: "s", equipRef: "RTU-2", markers: "point,his,dx,cool,cmd", kind: "Bool", unit: "" }),
    rec("WX3", "POINT", { siteRef: "s", weatherStationRef: "w", markers: "point,weather,outside,air,temp,his", kind: "Number", unit: "°F" })]);
  both.model.equips = [CH, RTU2];
  both.ctx.series.set(both.byName("CH-S").uuid, hourly(48, (i) => (i < 12 ? 1 : 0)));
  both.ctx.series.set(both.byName("DX2").uuid, hourly(48, (i) => (i >= 24 && i < 30 ? 1 : 0)));
  both.ctx.series.set(both.byName("WX3").uuid, hourly(48, () => 75));
  const cb = await renderView(both.ctx, both.model, "mech-cooling-hours", 48);
  assert.deepEqual(arr(cb.out.option.series, (x) => x.name).sort(), ["CH-1", "RTU-2"]);
  assert.match(cb.note, /RTU-2: dx cool cmd/);
});

test("weekly chart: the reference line is the occupancy calendar's bare-minimum hours; weeks below it are shaded", async () => {
  const { ctx, model, byName } = setup();
  ctx.series.set(byName("FAN-S").uuid, hourly(21 * 24, (i) => (i % 24 < 9 ? 1 : 0)));      // 9 h a day = 63 h a week
  const v = view(ctx, "weekly-fan"), bound = ctx.rcxBind(v, model.equips, model, catalog);
  const run = async () => { const note = await v.render({}, ctx.rcxContext(v, bound, 21 * 24, model, catalog)); return { note, option: ctx.rendered[ctx.rendered.length - 1].option }; };
  // no calendar saved, no NF schedule: the default line (58 h), 63 h weeks are above it
  let r = await run();
  let ref = r.option.series.find((s) => /^schedule-ref:/.test(s.id || ""));
  assert.ok(ref, "reference line present");
  assert.equal(r.option.bareMinOccHoursPerWeek, 58);
  assert.equal(r.option.belowWeeks.length, 0);
  // a saved calendar of Mon-Fri 06:00-18:00 + the default weekends = 68 h: full 63 h weeks fall below and are shaded
  const long = ctx.ofddOccupancy.defaultCalendar("UTC");
  for (const d of ["mon", "tue", "wed", "thu", "fri"]) long.days[d] = { occupied: true, start: "06:00", end: "18:00" };
  ctx.ofddOccCalendars = { s: long };
  r = await run();
  ref = r.option.series.find((s) => /^schedule-ref:/.test(s.id || ""));
  assert.match(ref.name, /^occupancy calendar 68 h\/week \(UTC\)/);
  assert.ok(arr(ref.data, (d) => d[1]).every((h) => h === 68), "flat 68 h line");
  assert.equal(r.option.bareMinOccHoursPerWeek, 68);
  assert.ok(r.option.belowWeeks.length >= 2, "full weeks under 68 h are highlighted");
  const area = r.option.series[0].markArea;
  assert.equal(area.data.length, r.option.belowWeeks.length);
  assert.match(r.note, /amber = \d+ weeks? below the line/);
  assert.match(r.note, /bare-minimum occupied hours\/week/);
  // a saved Sunday night shift wraps past midnight into Monday: 68 - 4 + 8 = 72 h
  const cal = JSON.parse(JSON.stringify(long));
  cal.days.sun = { occupied: true, start: "22:00", end: "06:00" };
  ctx.ofddOccCalendars = { s: cal };
  r = await run();
  assert.equal(r.option.bareMinOccHoursPerWeek, 72);
  const legend = r.option.series.map((s) => s.name).filter((n) => /Avg OAT/.test(n));
  assert.ok(legend.every((n) => n.length < 20), "short legend names");
});

test("weekly runtime is the Overview's AHU chart: the daily AHU view is registered only", () => {
  const { ctx } = setup();
  assert.equal(view(ctx, "ahu-runtime-daily").tabHidden, true);
  assert.ok(!view(ctx, "weekly-fan").tabHidden);
});

// ---- Overview motor chart: weekly run hours of EVERY motor (view motor-weekly, SQL motor families) -------------------
const motorModel = () => {
  const BO = rec("BOILER-1", "EQUIPMENT", { id: "BOILER-1", siteRef: "s", markers: "equip,boiler" });
  const CH = rec("CH-1", "EQUIPMENT", { id: "CH-1", siteRef: "s", markers: "equip,chiller" });
  const on = (equipRef, name, markers) => rec(name, "POINT", { siteRef: "s", equipRef, markers: `point,his,${markers}`, kind: "Bool", unit: "" });
  const points = [
    ...POINTS.filter((p) => ["FAN-S", "FAN-C"].includes(p.name)),
    on("BOILER-1", "PUMP-A", "pump,run,sensor"), on("BOILER-1", "PUMP-B", "pump,run,sensor"),   // two pump status points: ambiguous
    on("CH-1", "CH-C", "chiller,run,cmd"),                                                         // command only
  ];
  const { ctx, model, byName } = setup(points);
  model.equips = [AHU, BO, CH];
  return { ctx, model, byName };
};
const motorRender = async (ctx, model, hours = 21 * 24) => {
  const v = view(ctx, "motor-weekly"), bound = ctx.rcxBind(v, model.equips, model, catalog);
  const note = await v.render({}, ctx.rcxContext(v, bound, hours, model, catalog));
  return { note, option: ctx.rendered[ctx.rendered.length - 1].option, v };
};

test("motor-weekly: one line per equip + family from the SQL hours, status over command, skipped families in the note", async () => {
  const { ctx, model, byName } = motorModel();
  const v = view(ctx, "motor-weekly");
  assert.deepEqual([v.group, v.scope, v.wide, v.fine, v.hours], ["Run hours", "site", true, true, 52 * 168]);
  // every motor role of sql/analytics/motor_roles.json is a role of the view (one list, generated static/motor-roles.js)
  const doc = JSON.parse(readFileSync(new URL("../../sql/analytics/motor_roles.json", import.meta.url), "utf8"));
  assert.deepEqual([...v.roles.anyOf].sort(), [...new Set(doc.families.flatMap((f) => [...f.status, ...f.command]))].sort());
  ctx.series.set(byName("FAN-S").uuid, hourly(21 * 24, (i) => (i % 24 < 9 ? 1 : 0)));          // 63 h a week
  ctx.series.set(byName("FAN-C").uuid, hourly(21 * 24, () => 1));                                // a command that would say 168 h
  ctx.series.set(byName("CH-C").uuid, hourly(21 * 24, (i) => (i % 24 < 12 ? 1 : 0)));          // 84 h a week
  ctx.series.set(byName("PUMP-A").uuid, hourly(21 * 24, () => 1));
  ctx.series.set(byName("PUMP-B").uuid, hourly(21 * 24, () => 1));
  const { note, option } = await motorRender(ctx, model);
  const lines = option.series.filter((s) => s.type === "line" && !/^schedule-ref:/.test(s.id || ""));
  assert.deepEqual(arr(lines, (s) => s.name), ["AHU-1 · supply fan", "CH-1 · chiller"], "BOILER-1 · pump is ambiguous: no line");
  const week = (s) => arr(s.data, (d) => d[1]);
  assert.deepEqual(week(lines[0]), [63, 63, 63], "status wins over the always-on command");
  assert.deepEqual(week(lines[1]), [84, 84, 84]);
  assert.deepEqual(arr(lines[0].data, (d) => d[0]), [T0, T0 + WEEK, T0 + 2 * WEEK]);
  assert.equal(option.yAxis.min, 0);
  assert.equal(option.legend.show, false, "the legend is the HTML one outside the plot");
  assert.deepEqual(arr(option.motorSkipped, (s) => [s.equip, s.family, s.nPoints]), [["BOILER-1", "pump", 2]]);
  assert.match(note, /Skipped, two points of one kind on one equip \(not summed\): BOILER-1 · pump \(2 points\)/);
  assert.match(note, /2 motors, 3 ISO weeks/);
  assert.equal(option.series.filter((s) => s.type === "bar").length, 0, "no faults and no bars: lines only");
});

test("motor-weekly: the occupancy calendar bare-minimum hours are the dashed reference line; the legend lists every series", async () => {
  const { ctx, model, byName } = motorModel();
  ctx.series.set(byName("FAN-S").uuid, hourly(21 * 24, (i) => (i % 24 < 9 ? 1 : 0)));
  let { option } = await motorRender(ctx, model);
  let ref = option.series.find((s) => /^schedule-ref:/.test(s.id || ""));
  assert.equal(ref.step, "end");
  assert.equal(ref.lineStyle.type, "dashed");
  assert.equal(option.bareMinOccHoursPerWeek, 58);
  assert.ok(arr(ref.data, (d) => d[1]).every((h) => h === 58));
  const cal = ctx.ofddOccupancy.defaultCalendar("UTC");
  for (const d of ["mon", "tue", "wed", "thu", "fri"]) cal.days[d] = { occupied: true, start: "06:00", end: "18:00" };
  ctx.ofddOccCalendars = { s: cal };
  ({ option } = await motorRender(ctx, model));
  ref = option.series.find((s) => /^schedule-ref:/.test(s.id || ""));
  assert.equal(option.bareMinOccHoursPerWeek, 68);
  assert.match(ref.name, /^occupancy calendar 68 h\/week/);
  assert.deepEqual(arr(option.legend.data), arr(option.series, (s) => s.name), "hidden chart legend = every series, reference line last");
  assert.deepEqual(arr(option.motorLegend, (l) => l.name), ["AHU-1 · supply fan", ref.name]);
  assert.ok(option.motorLegend[1].ref && !option.motorLegend[0].ref);
  assert.ok(option.motorLegend[0].color && option.series[0].lineStyle.color === option.motorLegend[0].color, "swatch = line colour");
});

test("motor-weekly: up to 52 weeks (older weeks cut), requests stay under the hook grid budget", async () => {
  const { ctx, model, byName } = motorModel();
  const N = 400 * 24;                                                    // 400 days hourly: more than a year
  ctx.series.set(byName("FAN-S").uuid, hourly(N, (i) => (i % 24 < 9 ? 1 : 0)));
  ctx.series.set(byName("CH-C").uuid, hourly(N, () => 1));
  const calls = [];
  const real = ctx.ofddSqlAnalytics.motor;
  ctx.ofddSqlAnalytics.motor = async (g, specs) => { calls.push({ n: g.t.length, cols: Object.keys(g.cols).length }); return real(g, specs); };
  const { option, note } = await motorRender(ctx, model, N);
  const a = option.series.find((s) => s.name === "AHU-1 · supply fan");
  assert.ok(a.data.length >= 52 && a.data.length <= 53, `${a.data.length} weeks`);
  assert.ok(a.data.filter((d) => d[1] > 0).length <= 52, "the SQL keeps the latest 52 weeks");
  assert.match(note, /at most 52 \(older history not shown\)/);
  assert.ok(calls.length >= 1 && calls.every((c) => c.n * c.cols <= 2000000), "each request stays inside the hook grid budget");
});

test("motor-weekly legend: DOM outside the plot with search, toggle, All and None (fake DOM)", () => {
  const { ctx } = setup();
  class El {
    constructor(tag) { this.tag = tag; this.children = []; this.classes = new Set(); this.attrs = {}; this.listeners = {}; this.dataset = {}; this.style = {}; this.hidden = false; this.parentNode = null; }
    set className(v) { this.classes = new Set(String(v).split(" ").filter(Boolean)); }
    get classList() { const c = this.classes; return { toggle: (k, on) => (on ? c.add(k) : c.delete(k)) }; }
    setAttribute(k, v) { this.attrs[k] = v; }
    addEventListener(t, f) { this.listeners[t] = f; }
    append(...n) { for (const x of n) { x.parentNode = this; this.children.push(x); } }
    insertBefore(n) { n.parentNode = this; this.children.push(n); }
    get nextSibling() { return null; }
    remove() {}
  }
  const doc = { createElement: (t) => new El(t) };
  const parent = new El("div"), chart = new El("div");
  parent.children.push(chart); chart.parentNode = parent;
  const actions = [];
  const items = [{ name: "AHU-1 · supply fan", color: "#111" }, { name: "AHU-2 · supply fan", color: "#222" }, { name: "CH-1 · chiller", color: "#333" }, { name: "schedule 58 h/week", color: "#888", ref: true }];
  const box = ctx.rcxOverviewMath.mountMotorLegend(chart, { dispatchAction: (a) => actions.push(a) }, items, doc);
  assert.equal(parent.children[1], box, "the legend sits after the chart, outside the plot");
  const [bar, list] = box.children, [search, all, none] = bar.children;
  assert.equal(list.children.length, 4);
  assert.equal(search.placeholder, "Search 4 series");
  assert.equal(list.children[0].children[0].style.background, "#111");
  assert.ok(list.children[3].children[0].classes.has("ref"));
  search.value = "AHU"; search.listeners.input();
  assert.deepEqual(list.children.map((b) => b.hidden), [false, false, true, true]);
  none.listeners.click();                                              // hides the matching series only
  assert.deepEqual(actions.map((a) => [a.type, a.name]), [["legendUnSelect", "AHU-1 · supply fan"], ["legendUnSelect", "AHU-2 · supply fan"]]);
  assert.ok(!list.children[0].classes.has("on") && list.children[2].classes.has("on"));
  list.children[0].listeners.click();                                  // one click toggles it back
  assert.deepEqual([actions[2].type, actions[2].name], ["legendSelect", "AHU-1 · supply fan"]);
  all.listeners.click();
  assert.equal(actions.length, 5);
  assert.ok(list.children[1].classes.has("on"));
});

test("zone legend (highlight mode): hover highlights, click pins, search narrows the drawn zones, Clear resets (fake DOM)", () => {
  const { ctx } = setup();
  class El {
    constructor(tag) { this.tag = tag; this.children = []; this.classes = new Set(); this.attrs = {}; this.listeners = {}; this.dataset = {}; this.style = {}; this.hidden = false; this.parentNode = null; }
    set className(v) { this.classes = new Set(String(v).split(" ").filter(Boolean)); }
    get classList() { const c = this.classes; return { toggle: (k, on) => (on ? c.add(k) : c.delete(k)), remove: (k) => c.delete(k) }; }
    setAttribute(k, v) { this.attrs[k] = v; }
    addEventListener(t, f) { this.listeners[t] = f; }
    append(...n) { for (const x of n) { x.parentNode = this; this.children.push(x); } }
    insertBefore(n) { n.parentNode = this; this.children.push(n); }
    get nextSibling() { return null; }
    remove() {}
  }
  const doc = { createElement: (t) => new El(t) };
  const parent = new El("div"), chart = new El("div");
  parent.children.push(chart); chart.parentNode = parent;
  const actions = [];
  const items = [{ name: "VAV-1", color: "#111" }, { name: "VAV-2", color: "#222" }, { name: "RTU-1", color: "#333" }];
  const box = ctx.rcxOverviewMath.mountMotorLegend(chart, { dispatchAction: (a) => actions.push(a) }, items, doc, { mode: "highlight" });
  const [bar, list] = box.children, [search, clear] = bar.children;
  assert.equal(bar.children.length, 2, "Clear only: no All / None in highlight mode");
  assert.equal(search.placeholder, "Search 3 zones");
  const [v1, v2] = list.children;
  v1.listeners.mouseenter(); v1.listeners.mouseleave();
  assert.deepEqual(actions.map((a) => [a.type, a.seriesName]), [["highlight", "VAV-1"], ["downplay", "VAV-1"]]);
  actions.length = 0;
  v2.listeners.click();                                                // pin
  v2.listeners.mouseleave();                                           // a pinned zone stays highlighted
  assert.deepEqual(actions.map((a) => [a.type, a.seriesName]), [["highlight", "VAV-2"]]);
  assert.ok(v2.classes.has("pin"));
  actions.length = 0;
  search.value = "vav"; search.listeners.input();
  assert.deepEqual(list.children.map((b) => b.hidden), [false, false, true]);
  assert.deepEqual(actions.map((a) => [a.type, a.name]), [["legendSelect", "VAV-1"], ["legendSelect", "VAV-2"], ["legendUnSelect", "RTU-1"]], "the filter decides which zones are drawn");
  actions.length = 0;
  clear.listeners.click();
  assert.equal(search.value, "");
  assert.ok(list.children.every((b) => !b.hidden) && !v2.classes.has("pin"));
  assert.deepEqual(actions.filter((a) => a.type === "legendUnSelect"), []);
  assert.ok(actions.some((a) => a.type === "downplay" && a.seriesName === "VAV-2"), "the pinned highlight is dropped");
});

test("motor-weekly: a point goes under its most specific family; a tower fan command binds only on a cooling tower", async () => {
  const CT = rec("CT-1", "EQUIPMENT", { id: "CT-1", siteRef: "s", markers: "equip,coolingTower" });
  const CP = rec("CWP-1", "EQUIPMENT", { id: "CWP-1", siteRef: "s", markers: "equip,chiller" });
  const on = (equipRef, name, markers) => rec(name, "POINT", { siteRef: "s", equipRef, markers: `point,his,${markers}`, kind: "Bool", unit: "" });
  const { ctx, model, byName } = setup([on("CT-1", "TF", "fan,run,cmd"), on("CWP-1", "PS", "chilled,water,pump,run,sensor"), ...POINTS.filter((p) => p.name === "FAN-C")]);
  model.equips = [AHU, CT, CP];
  for (const n of ["TF", "PS", "FAN-C"]) ctx.series.set(byName(n).uuid, hourly(21 * 24, () => 1));
  const { option } = await motorRender(ctx, model);
  assert.deepEqual(arr(option.series.filter((s) => s.type === "line" && !/^schedule-ref:/.test(s.id || "")), (s) => s.name),
    ["AHU-1 · supply fan", "CT-1 · cooling tower fan", "CWP-1 · chilled water pump"]);
});
