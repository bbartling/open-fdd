// node --test nf-app/tests/fdd-plots.test.mjs — FDD + sensor plots (fdd-plots.js).
// Sensor limits/masks/health run in SI; NF history arrives in each point's own unit (fetchSeries
// stub) and charts show the display system (ctx.units = "imperial" | "si").
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { multiSensorEquip } from "./fixtures/multi_sensor_equip.mjs";

const dir = new URL("../static/", import.meta.url);
const catalog = JSON.parse(readFileSync(new URL("fdd-catalog.json", dir), "utf8"));
const H = 3600e3;

// Fake NF history: seriesData[uuid] = [[ms, v], ...]; calls are recorded.
function load(seriesData = {}) {
  const calls = [];
  const ctx = vm.createContext({
    console, URLSearchParams, localStorage: { getItem: () => ctx.units },
    FAULT_LANE: { lineStyle: { color: "red", width: 1 }, areaStyle: { color: "pink" } },
    palette: () => ["c0", "c1", "c2", "c3", "c4", "c5"],
    pickWindow: () => 300,
    fetchSeries: async (list, hours, o = {}) => {
      calls.push({ uuids: list.map((p) => p.uuid), hours, o });
      return new Map(list.map((p) => [p.uuid, seriesData[p.uuid] || []]));
    },
    ofddChart: (el) => ({ setOption() {}, resize() {}, el }),
    ofddRender: (chart, option, name) => { chart.rendered = { option, name }; ctx.last = chart; },
  });
  ctx.units = "imperial";
  for (const f of ["units.js", "model.js", "fdd.js", "rcx.js", "plot-spec-data.js", "fdd-plots.js"]) vm.runInContext(readFileSync(new URL(f, dir), "utf8"), ctx, { filename: f });
  ctx.calls = calls;
  ctx.get = (name) => vm.runInContext(name, ctx);
  return ctx;
}
const plain = (x) => JSON.parse(JSON.stringify(x));
const F2C = (f) => (f - 32) * 5 / 9;
const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} != ${b}`);
const pt = (uuid, name, extra = {}) => ({ uuid, name, dis: name, tags: ["point"], units: "°F", kind: "Number", equipRef: "AHU-1", siteRef: "s", rec: { attrs: {} }, ...extra });

test("views register in the right groups with roles that exist in fdd-catalog", () => {
  const ctx = load();
  const views = ctx.get("RCX_VIEWS");
  const by = Object.fromEntries(views.map((v) => [v.id, v]));
  assert.equal(by["fdd-oat-meteo"], undefined, "the redundant Weather OAT-METEO chart is gone (the FDD BAS-vs-web chart replaces it)");
  assert.equal(by["fdd-sensor-health"], undefined, "the separate sensor health view is dropped: the four sweep lanes cover it");
  assert.equal(by["fdd-sensor-fault"].group, "Sensors");
  assert.equal(by["fdd-sensor-fault"].tab, "fdd");
  assert.equal(by["fdd-sensor-fault"].scope, "site", "one worst-sensor chart for the whole scope, not one huge card per equip");
  for (const v of views) for (const r of [...v.roles.required, ...v.roles.optional]) assert.ok(catalog.roles[r], `${v.id}: role ${r} not in catalog`);
  assert.ok(catalog.roles.outdoor_air_intake_damper_position_command);
});

test("role expansion: ECON rules gain the OA damper when it is bound", () => {
  const ctx = load();
  const bound = { outdoor_air_intake_damper_position_command: [pt("d", "damper_position")] };
  assert.deepEqual(Array.from(ctx.fddPlotExpandRoles("ECON-3", ["outdoor_air_intake_temperature"], bound)), ["outdoor_air_intake_temperature", "outdoor_air_intake_damper_position_command"]);
  assert.deepEqual(Array.from(ctx.fddPlotExpandRoles("ECON-3", ["outdoor_air_intake_temperature", "outdoor_air_intake_damper_position_command"], bound)), ["outdoor_air_intake_temperature", "outdoor_air_intake_damper_position_command"]);
  assert.deepEqual(Array.from(ctx.fddPlotExpandRoles("ECON-3", ["outdoor_air_intake_temperature"], {})), ["outdoor_air_intake_temperature"]);
  assert.deepEqual(Array.from(ctx.fddPlotExpandRoles("SV-RANGE", ["outdoor_air_intake_temperature"], bound)), ["outdoor_air_intake_temperature"]);
});

test("sensor masks: flatline, spike and range (z and physical bounds)", () => {
  const ctx = load();
  const v = [...Array(10).fill(70), 70.5, 69.5, 70, 70.2, 69.8, 200, 70, 70];
  const m = plain(ctx.fddPlotSensorMasks(v, { flatlineWindow: 6, minSlice: 5, rangeZ: 3, spikeZ: 3 }));
  assert.deepEqual(m["SV-FLATLINE"].slice(0, 10), Array(10).fill(1));
  assert.equal(m["SV-FLATLINE"][12], 0);
  assert.equal(m["SV-SPIKE"][15], 1);
  assert.equal(m["SV-RANGE"][15], 1);
  const b = plain(ctx.fddPlotSensorMasks([60, 70, 160, null, -50], { bounds: { min: -40, max: 150 } }));
  assert.deepEqual(b["SV-RANGE"], [0, 0, 1, 0, 1]);
});

test("hourly health: ok / flatline / out of range / stale, with gaps handled", () => {
  const ctx = load();
  const grid = Array.from({ length: 10 }, (_, i) => i * H);
  const m = (pairs) => new Map(pairs);
  // SI inputs (degC): 21 C ~ 70 F; 93 C is out of range (limit 65.556 C = 150 F)
  const avg = m([[0, 21], [1 * H, 21], [2 * H, 21], [3 * H, 93], [4 * H, 21.5], /* 5 gap (short) */ [6 * H, 21.5]]);
  const min = m([[0, 15.5], [1 * H, 21], [2 * H, 21], [3 * H, 93], [4 * H, 21], [6 * H, 21]]);
  const max = m([[0, 26.7], [1 * H, 21.01], [2 * H, 21], [3 * H, 93], [4 * H, 22.2], [6 * H, 22.2]]);
  const count = m([[0, 12], [1 * H, 12], [2 * H, 2], [3 * H, 12], [4 * H, 12], [6 * H, 12]]);
  const s = plain(ctx.fddPlotHealthStates(grid, { avg, min, max, count }, { family: "temp" }));
  // hours 7-9 have no data: a 3 h trailing run >= staleHours(2) -> stale; hour 5 is a 1 h gap -> null.
  assert.deepEqual(s, [0, 2, 0, 3, 0, null, 0, 1, 1, 1]);
  // leading hours before first sample stay null; the limit is SI (65.556 C): 80 C is out of range, 21 C is fine
  const one = (v) => ({ avg: m([[2 * H, v]]), min: m([[2 * H, v]]), max: m([[2 * H, v]]), count: m([[2 * H, 1]]) });
  assert.deepEqual(plain(ctx.fddPlotHealthStates([0, H, 2 * H], one(80), { family: "temp" })), [null, null, 3]);
  assert.deepEqual(plain(ctx.fddPlotHealthStates([0, H, 2 * H], one(65), { family: "temp" })), [null, null, 0]);
  // pressure limits are Pa (-5..15 inH2O = -1245..3736 Pa); percent -2..102
  assert.deepEqual(plain(ctx.fddPlotHealthStates([0], { avg: m([[0, 3700]]), min: m([[0, 3700]]), max: m([[0, 3700]]) }, { family: "pressure" })), [0]);
  assert.deepEqual(plain(ctx.fddPlotHealthStates([0], { avg: m([[0, 3800]]), min: m([[0, 3800]]), max: m([[0, 3800]]) }, { family: "pressure" })), [3]);
  assert.equal(ctx.fddPlotCanon, undefined, "no per-unit canon helper any more");
  assert.deepEqual(plain(ctx.fddPlotLimits.temp), { min: -40, max: 65.556 });
});

test("unit families group by quantity (any temperature unit -> temp, any pressure unit -> pressure)", () => {
  const ctx = load();
  const fam = (units, extra) => ctx.fddPlotUnitFamily(pt("x", "x", { units, ...extra }));
  assert.equal(fam("°F"), "temp"); assert.equal(fam("°C"), "temp"); assert.equal(fam("K"), "temp");
  assert.equal(fam("inH₂O"), "pressure"); assert.equal(fam("kPa"), "pressure");
  assert.equal(fam("cfm"), "flow"); assert.equal(fam("L/s"), "flow");
  assert.equal(fam("kW"), "power"); assert.equal(fam("%"), "pct");
  assert.equal(fam("", { kind: "Bool" }), "bool");
});

test("heatmap option: categorical states, one row per sensor, no data cells for null", () => {
  const ctx = load();
  const o = ctx.fddPlotHealthOption({ title: "t", hours: [0, H], rows: [{ label: "a", states: [0, null] }, { label: "b", states: [3, 1] }] });
  assert.deepEqual(plain(o.series[0].data), [[0, 0, 0], [0, 1, 3], [1, 1, 1]]);
  assert.equal(o.visualMap.pieces.length, 4);
  assert.equal(o.visualMap.pieces[3].color, "red");
});

test("rule plot: unit-family grids, fault lane is the LAST grid (via rcxWithFaultLane)", async () => {
  const discharge_air_temperature = pt("discharge_air_temperature", "discharge_air_temperature"), oat = pt("oat", "oat", { units: "°F" }), damper = pt("dmp", "damper_position", { units: "%" });
  const res = pt("res", "res", { tags: ["fdd", "fault"], rec: { attrs: { ruleRef: "ECON-1" } } });
  const ctx = load({
    discharge_air_temperature: [[0, 55], [300e3, 56]], oat: [[0, 40], [300e3, 41]], dmp: [[0, 10]],
    res: [[0, 0], [H, 12], [2 * H, 0]],
  });
  const rule = { id: "ECON-1", required_roles: ["discharge_air_temperature", "outdoor_air_intake_temperature"], optional_roles: [] };
  const el = { style: {} };
  const note = await ctx.fddRulePlot(el, {
    rule, equipRec: { name: "AHU-1", attrs: {} }, resultPoint: res, hours: 24,
    bound: { discharge_air_temperature: [discharge_air_temperature], outdoor_air_intake_temperature: [oat], outdoor_air_intake_damper_position_command: [damper] },
  });
  const o = plain(ctx.last.rendered.option);
  assert.equal(o.grid.length, 3, "temp grid, pct grid, fault lane");
  assert.equal(o.series.length, 4);
  const lane = o.series[o.series.length - 1];
  assert.equal(lane.name, "ECON-1");
  assert.equal(lane.xAxisIndex, 2);
  assert.equal(lane.step, "end");
  assert.deepEqual(lane.lineStyle, { color: "red", width: 1, type: "dashed" }, "result-point only = rolling fault_pct fallback, drawn dashed");
  assert.equal(lane.approximate, true);
  assert.deepEqual(lane.data, [[0, 0], [H, 1], [2 * H, 0]]);
  assert.deepEqual(o.series.slice(0, 3).map((s) => s.yAxisIndex), [0, 0, 1]);
  assert.match(note, /fault in 1 of 3/);
  assert.ok(parseInt(el.style.height) > 400);
  // The fault lane is fetched hourly with MAX.
  assert.ok(ctx.calls.some((c) => c.uuids[0] === "res" && c.o.method === "MAX" && c.o.windowSec === 3600));
  // imperial display: the degF history is plotted as-is, axis named in degF
  assert.equal(o.yAxis[0].name, "°F");
  near(o.series[0].data[0][1], 55, 1e-9);
});

test("rule plot: signals are plotted in the display system (SI display shows degC, same history)", async () => {
  const discharge_air_temperature = pt("discharge_air_temperature", "discharge_air_temperature"), oatC = pt("oat", "oat", { units: "°C" }), dmp = pt("dmp", "damper_position", { units: "%" });
  const hist = { discharge_air_temperature: [[0, 55], [300e3, 56]], oat: [[0, F2C(40)], [300e3, F2C(41)]], dmp: [[0, 10]] };
  const run = async (units) => {
    const ctx = load(hist);
    ctx.units = units;
    await ctx.fddRulePlot({ style: {} }, { rule: { id: "ECON-1", required_roles: ["discharge_air_temperature", "outdoor_air_intake_temperature"], optional_roles: [] },
      equipRec: { name: "AHU-1", attrs: {} }, hours: 24, bound: { discharge_air_temperature: [discharge_air_temperature], outdoor_air_intake_temperature: [oatC], outdoor_air_intake_damper_position_command: [dmp] } });
    return plain(ctx.last.rendered.option);
  };
  const imp = await run("imperial"), si = await run("si");
  // one temp family even though the two points have different native units (°F vs °C)
  assert.equal(imp.grid.length, 2); assert.equal(si.grid.length, 2);
  assert.equal(imp.yAxis[0].name, "°F"); assert.equal(si.yAxis[0].name, "°C");
  near(imp.series[0].data[0][1], 55, 1e-9); near(si.series[0].data[0][1], F2C(55), 1e-9);   // discharge_air_temperature: native F
  near(imp.series[1].data[0][1], 40, 1e-9); near(si.series[1].data[0][1], F2C(40), 1e-9);   // oat: native C
  assert.match(imp.series[0].name, /discharge_air_temperature \(°F\)/); assert.match(si.series[1].name, /outdoor_air_intake_temperature \(°C\)/);
  assert.equal(imp.series[2].data[0][1], 10);                                            // percent never converted
});

test("rule plot without a result point draws signals only; without bound inputs it says so", async () => {
  const ctx = load({ a: [[0, 1], [300e3, 2]] });
  const rule = { id: "SV-X", required_roles: ["discharge_air_temperature"], optional_roles: [] };
  const note = await ctx.fddRulePlot({ style: {} }, { rule, equipRec: { name: "E", attrs: {} }, bound: { discharge_air_temperature: [pt("a", "a")] }, resultPoint: null });
  assert.match(note, /no result point/);
  assert.equal(plain(ctx.last.rendered.option).grid.length, 1);
  assert.match(await ctx.fddRulePlot({ style: {} }, { rule, equipRec: { name: "E", attrs: {} }, bound: {} }), /No bound input/);
});

test("SV rule plot draws six fixture sensors with sensor-specific status and timelines", async () => {
  const roleByUuid = {
    "sensor-discharge_air_temperature-1": "discharge_air_temperature", "sensor-discharge_air_temperature-2": "discharge_air_temperature", "sensor-mixed_air_temperature-1": "mixed_air_temperature", "sensor-oa-1": "outdoor_air_intake_temperature",
    "sensor-return_air_temperature-1": "return_air_temperature", "sensor-static-1": "discharge_air_static_pressure",
  };
  const data = {};
  const bound = {};
  const inputs = multiSensorEquip.points.filter((p) => p.attrs.equipRef === "AHU-A").map((raw) => {
    const input = pt(raw.uuid, raw.attrs.dis, { units: raw.attrs.unit, equipRef: "AHU-A", siteRef: "site-fixture", rec: { attrs: raw.attrs } });
    const role = roleByUuid[raw.uuid];
    (bound[role] ||= []).push(input);
    data[raw.uuid] = Array.from({ length: 288 }, (_, i) => [i * 300e3, multiSensorEquip.historyValue(raw.uuid, i)]);
    return input;
  });
  const sensorResults = [], timelines = [];
  for (const input of inputs) {
    const role = roleByUuid[input.uuid], status = input.uuid === "sensor-mixed_air_temperature-1" ? "fault" : "ok";
    sensorResults.push(pt(`result-${input.uuid}`, `${input.dis} result`, { tags: ["point", "fdd", "fault"], equipRef: "AHU-A", siteRef: "site-fixture",
      rec: { attrs: { ruleRef: "SV-RATE", sensorRef: input.uuid, fddSummary: "sensor", fddStatus: status, roleRef: role, unit: "h", fddOutput: "fault_hours" } } }));
    timelines.push(pt(`timeline-${input.uuid}`, `${input.dis} timeline`, { tags: ["point", "his", "fault_timeline"], equipRef: "AHU-A", siteRef: "site-fixture",
      rec: { attrs: { ruleRef: "SV-RATE", sensorRef: input.uuid, roleRef: role, markers: "point,his,fault_timeline" } } }));
    data[`timeline-${input.uuid}`] = [[0, 0], [300e3, status === "fault" ? 1 : 0]];
  }
  const ctx = load(data);
  const equipRec = { name: "AHU-A", attrs: { id: "AHU-A", siteRef: "site-fixture" } };
  const model = { equips: [equipRec], points: [...sensorResults, ...timelines, ...inputs] };
  const note = await ctx.fddRulePlot({ style: {} }, { rule: { id: "SV-RATE", required_roles: [], optional_roles: ["discharge_air_temperature", "mixed_air_temperature", "outdoor_air_intake_temperature", "return_air_temperature"] },
    equipRec, bound, model, hours: 24 });
  const o = plain(ctx.last.rendered.option);
  assert.match(note, /6 input sensors · 6 per-sensor timelines · 1 faulted/);
  assert.equal(o.series.length, 12, "six input lines and one lane per sensor");
  assert.equal(o.series.find((s) => s.name.includes("sensor-3")).lineStyle.color, "red", "mixed_air_temperature gets its own fault color");
  assert.equal(o.series.find((s) => s.name.includes("sensor-1")).lineStyle.color, "#16a34a", "healthy SAT keeps its own status color");
  for (const raw of inputs) assert.ok(o.series.some((s) => s.name.includes(raw.dis)), `${raw.dis} plotted`);
  const lanes = o.series.slice(-6);
  assert.equal(lanes.length, 6);
  assert.ok(lanes.some((s) => s.name.includes("sensor-3")), "spiking MAT has its own lane");
  assert.deepEqual(Array.from(lanes.find((s) => s.name.includes("sensor-3")).data, (x) => Array.from(x)), [[0, 0], [300e3, 1]]);
});

test("legacy result history in a rule plot is cut at its % to h output boundary", async () => {
  const discharge_air_temperature = pt("discharge_air_temperature", "discharge_air_temperature");
  const res = pt("res", "result", { tags: ["fdd", "fault"], rec: { attrs: {
    ruleRef: "SV-RANGE", unit: "h", fddOutput: "fault_hours", fddOutputSince: new Date(90 * 60e3).toISOString(),
  } } });
  const ctx = load({ discharge_air_temperature: [[2 * H, 55]], res: [[0, 95], [H, 80], [2 * H, 2], [3 * H, 0]] });
  const note = await ctx.fddRulePlot({ style: {} }, { rule: { id: "SV-RANGE", required_roles: ["discharge_air_temperature"], optional_roles: [] },
    equipRec: { name: "AHU-1", attrs: {} }, bound: { discharge_air_temperature: [discharge_air_temperature] }, resultPoint: res, hours: 24 });
  const lane = plain(ctx.last.rendered.option.series.at(-1));
  assert.deepEqual(lane.data, [[2 * H, 1], [3 * H, 0]]);
  assert.match(note, /fault in 1 of 2/);
});

test("sensor fault view: the worst sensor of the scope, always the four SV lanes (Range, Rate, Spike, Stale)", async () => {
  const a = pt("a", "good"), b = pt("b", "bad");
  const good = Array.from({ length: 8 }, (_, i) => [i * H, 70 + i]);
  const bad = Array.from({ length: 8 }, (_, i) => [i * H, i === 4 ? 300 : 70 + (i % 2)]);
  const ctx = load({ a: good, b: bad });
  const view = ctx.get("RCX_VIEWS").find((v) => v.id === "fdd-sensor-fault");
  const eq = { id: "AHU-1", name: "AHU-1", bound: { discharge_air_temperature: [a], outdoor_air_intake_temperature: [b] } };
  const note = await view.render({ style: {} }, ctx.rcxContext(view, [eq], 24, { points: [] }, catalog));
  const o = plain(ctx.last.rendered.option);
  assert.equal(o.yAxis[0].name, "°F");                       // flagged in SI (300 F = 149 C > 65.6 C), shown in display units
  near(o.series[0].data.find(([, v]) => v > 200)[1], 300, 1e-9);
  assert.equal(o.grid.length, 5, "signal + the four SV lanes");
  assert.deepEqual(o.series.slice(1).map((s) => s.name), ["SV Range", "SV Rate", "SV Spike", "SV Stale"]);
  assert.deepEqual(o.series.slice(1).map((s) => s.xAxisIndex), [1, 2, 3, 4]);
  assert.match(o.title.text, /bad/);
  assert.match(o.title.subtext, /Worst of 2 sensors/, "the title says which sensor this is and why");
  assert.match(o.title.text, /estimated in browser/);
  assert.ok(o.legend && o.legend.top != null, "legend is drawn");
  assert.match(note, /bad/);
  const range = o.series.find((s) => s.name === "SV Range").data, rate = o.series.find((s) => s.name === "SV Rate").data;
  assert.deepEqual(range.filter(([, f]) => f === 1).map(([t]) => t), [4 * H]);
  assert.ok(rate.filter(([, f]) => f === 1).length >= 1, "a 70 F -> 300 F jump in one hour is a rate fault");
  const el = { style: {}, dataset: {} };
  await view.render(el, ctx.rcxContext(view, [eq], 24, { points: [] }, catalog));
  assert.equal(el.dataset.sized, "1", "the chart is sized for its lanes (the tab must not add more height)");
});

test("sensor fault view: a clean sensor still shows all four lanes (nothing flagged)", async () => {
  const a = pt("a", "good");
  const ctx = load({ a: Array.from({ length: 8 }, (_, i) => [i * H, 70 + (i % 2)]) });
  const view = ctx.get("RCX_VIEWS").find((v) => v.id === "fdd-sensor-fault");
  await view.render({ style: {} }, ctx.rcxContext(view, [{ id: "AHU-1", name: "AHU-1", bound: { discharge_air_temperature: [a] } }], 24, { points: [] }, catalog));
  const o = plain(ctx.last.rendered.option);
  assert.deepEqual(o.series.slice(1).map((s) => s.name), ["SV Range", "SV Rate", "SV Spike", "SV Stale"]);
  assert.ok(o.series.slice(1).every((s) => s.data.length === 8 && s.data.every(([, f]) => f === 0)));
});

const LIM = { lo: -50, hi: 60, spike_delta: 20, rate_per_h: 3.333333, stale_s: 7200 };
test("sweep lanes (estimate): stale = a run of hours without samples; range, rate and spike use the given limits; null before the first sample", () => {
  const ctx = load();
  const arr = [[0, 20], [H, 20.5], [5 * H, 21], [6 * H, 21.2]];                       // gap of 3 empty hours (2..4)
  const lanes = plain(ctx.fddPlotSweepLanes(arr, LIM, { firstMs: -2 * H, lastMs: 6 * H }));
  assert.deepEqual(Object.keys(lanes), ["SV-RANGE", "SV-RATE", "SV-SPIKE", "SV-STALE"]);
  assert.deepEqual(lanes["SV-STALE"].map(([t, f]) => [t / H, f]).filter(([, f]) => f === 1).map(([t]) => t), [2, 3, 4]);
  assert.equal(lanes["SV-STALE"][0][1], null, "before the first sample there is no verdict");
  assert.equal(lanes["SV-RANGE"][2][1], 0);
  assert.equal(lanes["SV-RANGE"][4][1], null, "an hour without a sample has no range verdict");
  const jump = plain(ctx.fddPlotSweepLanes([[0, 20], [H, 30]], LIM));                  // +10 degC in one hour: a rate fault, not a spike (< 20)
  assert.deepEqual([jump["SV-RATE"][1][1], jump["SV-SPIKE"][1][1]], [1, 0]);
  assert.equal(plain(ctx.fddPlotSweepLanes([[0, 20], [H, 45]], LIM))["SV-SPIKE"][1][1], 1);
  assert.equal(plain(ctx.fddPlotSweepLanes([[0, 20], [H, 99]], LIM))["SV-RANGE"][1][1], 1);
  assert.equal(plain(ctx.fddPlotSweepLanes([[0, 20], [H, 21]], LIM))["SV-RATE"][1][1], 0);
  const noRate = plain(ctx.fddPlotSweepLanes([[0, 20], [H, 30]], { ...LIM, rate_per_h: null }));
  assert.equal(noRate["SV-RATE"][1][1], 0, "a limit the file leaves null gives that lane no verdict");
  assert.equal(ctx.fddPlotWorstSensor([{ k: "a", score: 1 }, { k: "b", score: 3 }, { k: "c", score: 3 }]).k, "b");
});

test("sweep limits come from open_fdd/data/sensor_sweep_limits.json: per-role entry, else the quantity fallback", () => {
  const ctx = load();
  const doc = JSON.parse(readFileSync(new URL("../../open_fdd/data/sensor_sweep_limits.json", import.meta.url), "utf8"));
  assert.deepEqual(plain(ctx.get("ofddPlotSpecData").sweep_limits), doc, "plot-spec-data.js carries the file verbatim");
  const oa = plain(ctx.fddPlotSweepLimits("outdoor_air_intake_temperature", "temp"));
  const entry = doc.roles.find((r) => r.role === "outdoor_air_intake_temperature");
  assert.deepEqual([oa.lo, oa.hi, oa.spike_delta, oa.rate_per_h, oa.stale_s, oa.source], [entry.lo, entry.hi, entry.spike_delta, entry.rate_per_h, doc.defaults.stale_s, "role"]);
  const hw = plain(ctx.fddPlotSweepLimits("supply_hot_water_temperature", "temp"));
  assert.ok(hw.hi > 90, "hot water is judged by its own band (no air-sensor limit, no skip)");
  const fb = plain(ctx.fddPlotSweepLimits("no-such-role", "pct"));
  assert.deepEqual([fb.lo, fb.hi, fb.spike_delta, fb.rate_per_h, fb.source], [0, 100, 25, null, "quantity"]);
  assert.equal(ctx.fddPlotSweepLimits("x", "bool"), null);
});

test("sensor fault view: with FDD hook results the four lanes ARE the hook's timelines; no browser thresholds", async () => {
  const a = pt("a", "calm"), b = pt("b", "stuck");
  const res = (id, rule, sensor, extra = {}) => pt(id, id, { tags: ["fdd", "fault"], latest: { double: extra.v ?? 0 }, rec: { attrs: { ruleRef: rule, sensorRef: sensor, fddSummary: "sensor" } } });
  const tl = (id, rule, sensor) => pt(id, id, { tags: ["fault_timeline"], rec: { attrs: { ruleRef: rule, sensorRef: sensor } } });
  const points = [a, b, res("ra", "SV-RANGE", "a"), res("rb", "SV-RANGE", "b", { v: 2 }), res("rb2", "SV-STALE", "b", { v: 1 }),
    tl("tb-range", "SV-RANGE", "b"), tl("tb-stale", "SV-STALE", "b")];
  const hist = Array.from({ length: 6 }, (_, i) => [i * H, 70]);                       // flat, in range: a browser estimate would flag nothing
  const ctx = load({ a: hist, b: hist, "tb-range": [[0, 0], [H, 1], [2 * H, 1]], "tb-stale": [[3 * H, 1]] });
  const view = ctx.get("RCX_VIEWS").find((v) => v.id === "fdd-sensor-fault");
  const eq = { id: "AHU-1", name: "AHU-1", bound: { discharge_air_temperature: [a], outdoor_air_intake_temperature: [b] } };
  const note = await view.render({ style: {} }, ctx.rcxContext(view, [eq], 24, { points }, catalog));
  const o = plain(ctx.last.rendered.option);
  assert.match(o.title.text, /stuck/); assert.match(o.title.text, /FDD hook results/);
  assert.deepEqual(o.series.slice(1).map((s) => s.name), ["SV Range", "SV Rate", "SV Spike", "SV Stale"]);
  assert.deepEqual(o.series[1].data.filter(([, f]) => f != null), [[0, 0], [H, 1], [2 * H, 1]], "the hook's SV-RANGE timeline, as written (gaps between samples stay gaps)");
  assert.deepEqual(o.series[2].data.map(([, f]) => f), [null, null], "SV-RATE not written: an empty lane, still drawn");
  assert.deepEqual(o.series[4].data, [[3 * H, 1]]);
  assert.match(note, /from the FDD hook/);
});

test("health states are still available as a pure helper (heat map option)", () => {
  const ctx = load();
  assert.equal(typeof ctx.fddPlotHealthStates, "function");
});

test("#1646 run-proof legend: a VAV's off-shading comes from its AHU's fan status, named 'via feeder' (else own bound role)", () => {
  const ctx = load();
  vm.runInContext(readFileSync(new URL("run-proof.js", dir), "utf8"), ctx, { filename: "run-proof.js" });
  const rec = (uuid, name, markers, attrs) => ({ uuid, name, pointType: "POINT", attrs: { siteRef: "site-a", markers: ["point", "his", ...markers].join(","), dis: name, ...attrs } });
  const ahu = { uuid: "e1", name: "AHU-1", pointType: "EQUIPMENT", attrs: { id: "AHU-1", siteRef: "site-a", markers: "equip,ahu" } };
  const vav = { uuid: "e2", name: "VAV-1", pointType: "EQUIPMENT", attrs: { id: "VAV-1", siteRef: "site-a", markers: "equip,vav", airRef: "@AHU-1" } };
  const toPoint = ctx.get("toPoint");
  const model = { sites: [{ uuid: "s", name: "site-a", pointType: "SITE", attrs: { id: "site-a", markers: "site" } }], equips: [ahu, vav], devices: [],
    points: [rec("u-fan", "AHU-1 fan", ["discharge", "fan", "run", "sensor"], { equipRef: "AHU-1", class: "discharge-run-sensor", kind: "Bool" }),
      rec("u-rh", "VAV-1 RH", ["reheat", "cmd"], { equipRef: "VAV-1", class: "reheat-cmd", unit: "%" })].map(toPoint) };
  const viaFeeder = ctx.fddPlotProof(vav, {}, model, catalog);
  assert.equal(viaFeeder.point.uuid, "u-fan");
  assert.equal(viaFeeder.role, "supply_fan_operating_status");
  assert.equal(viaFeeder.where, "supply fan operating status AHU-1 fan, via feeder AHU-1 (airRef)");
  assert.match(ctx.fddPlotProof(ahu, {}, model, catalog).where, /^supply fan operating status AHU-1 fan, own$/);
  // no model / no resolver: the rule's own bound proof role, as before
  const ownOnly = ctx.fddPlotProof(vav, { supply_fan_operating_status: [pt("x", "VAV fan")] }, null, null);
  assert.equal(ownOnly.where, "supply fan operating status VAV fan, own");
  assert.equal(ctx.fddPlotProof(vav, {}, null, null).point, null);
});

test("ahuMask: an AHU that has a feeder (airRef to another AHU) still takes its mask from its OWN fan", async () => {
  const H1 = 3600e3;
  const fanPt = (uuid, equipRef) => pt(uuid, `${equipRef} fan status`, { equipRef, siteRef: "s", tags: ["point", "supply", "fan", "run", "sensor"], kind: "Bool", units: "", rec: { attrs: {} } });
  const own = fanPt("fan-own", "AHU-2"), feeder = fanPt("fan-feeder", "AHU-1");
  const ctx = load({ "fan-own": [[0, 1], [H1, 0]], "fan-feeder": [[0, 0], [H1, 1]] });
  const ahu = (id, extra = {}) => ({ name: id, attrs: { id, siteRef: "s", markers: "equip,ahu", ...extra } });
  const rec1 = ahu("AHU-1"), rec2 = ahu("AHU-2", { airRef: "@AHU-1" });
  const model = { equips: [rec1, rec2], points: [own, feeder] };
  // the feed map only lists VAVs today; force AHU-2 -> AHU-1 so the test catches a regression of "feeder first"
  vm.runInContext("rcxAirFeedMap = (equips) => new Map([['AHU-2', { ahu: { rec: equips.find((e) => e.attrs.id === 'AHU-1'), id: 'AHU-1', name: 'AHU-1' }, assumed: false }]])", ctx);
  const view = ctx.get("RCX_VIEWS")[0];
  const c = ctx.rcxContext(view, [{ id: "AHU-2", name: "AHU-2", rec: rec2, kinds: ["ahu"], bound: {} }], 24, model, catalog);
  const m = await c.ahuMask({ id: "AHU-2", name: "AHU-2", rec: rec2, kinds: ["ahu"], bound: {} }, 300);
  assert.ok(m, "a mask is produced");
  assert.equal(m.ahu.id, "AHU-2", "the AHU's own fan, not the feeder's");
  assert.equal([...m.on.values()][0], true, "own fan is on in the first bucket");
});
