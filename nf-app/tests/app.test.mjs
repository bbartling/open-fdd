// node --test nf-app/tests — logic tests for the Open-FDD NF app (no NF, no browser).
// The page scripts are classic browser scripts, so they run in a vm context like the page does.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import vm from "node:vm";
import { multiSensorEquip } from "./fixtures/multi_sensor_equip.mjs";

const dir = new URL("../static/", import.meta.url);
const load = (...files) => {
  const ctx = vm.createContext({ console, URLSearchParams, TextDecoder, atob, btoa });
  for (const f of files) vm.runInContext(readFileSync(new URL(f, dir), "utf8"), ctx, { filename: f });
  // Top-level const/let live in the script scope, not on the global object: read them by name.
  ctx.get = (name) => vm.runInContext(name, ctx);
  return ctx;
};

// Globals app.js takes from fdd.js / rcx.js (the page loads those first); the stubbed app.js contexts below get the real ones.
const sharedFdd = () => {
  const c = vm.createContext({ console });
  vm.runInContext(readFileSync(new URL("fdd.js", dir), "utf8"), c, { filename: "fdd.js" });
  return vm.runInContext("({ fddUi, FDD_RULE_RICH, fddRuleTitle, fddRuleOf, fddRuleCellHtml, fddRuleBadgeHtml, fddRuleRich, fddHeatRows, fddEquipOptions, rcxUi: { equip: '', ahuOn: false } })", c);
};

// A small Haystack model in NF's point/query shape: one site, one equip, one device, points.
const rec = (name, pointType, attrs, latest) => ({ uuid: `u-${name}`, name, pointType, attrs, latestValue: latest });
const FIXTURE = {
  sites: [rec("Site A", "SITE", { id: "site-a" })],
  equips: [rec("AHU-1", "EQUIPMENT", { id: "AHU-1", siteRef: "site-a", markers: "equip,ahu,rooftop" })],
  devices: [rec("CTRL-1", "DEVICE", { id: "CTRL-1", siteRef: "site-a", equipRef: "AHU-1", markers: "device,bacnet,controller" })],
  points: [
    rec("SAT", "POINT", { siteRef: "site-a", equipRef: "AHU-1", deviceRef: "CTRL-1", markers: "point,sensor,discharge,air,temp,his,cur", kind: "Number", unit: "°F", dis: "Supply \"air\" temp", class: "discharge-air-temp-sensor" }),
    rec("OAT", "POINT", { siteRef: "site-a", equipRef: "AHU-1", markers: "point,sensor,outside,air,temp,his,cur", kind: "Number", unit: "°F", class: "outside-air-temp-sensor" }),
    rec("OAH", "POINT", { siteRef: "site-a", equipRef: "AHU-1", markers: "point,sensor,outside,air,humidity,his,cur", kind: "Number", unit: "%RH" }),
    rec("FAN-C", "POINT", { siteRef: "site-a", equipRef: "AHU-1", markers: "point,cmd,discharge,fan,run,writable,his,cur", kind: "Bool" }),
    rec("SPARE", "POINT", { siteRef: "site-a", equipRef: "AHU-1", markers: "point,cmd,spare,his,cur", kind: "Number" }),
    rec("WX", "POINT", { siteRef: "site-a", weatherStationRef: "wx-1", markers: "point,sensor,weather,outside,air,temp,his", kind: "Number", unit: "°F" }),
    rec("INTERNAL", "POINT", { siteRef: "site-a", deviceRef: "CTRL-1" }),
  ],
};

function modelFor(ctx) {
  return { sites: FIXTURE.sites, equips: FIXTURE.equips, devices: FIXTURE.devices, points: FIXTURE.points.map(ctx.toPoint) };
}

test("toPoint reads tags, refs, units and labels from NF attrs", () => {
  const ctx = load("paging.js", "nf.js", "model.js");
  const p = ctx.toPoint(FIXTURE.points[0]);
  assert.deepEqual([...p.tags], ["point", "sensor", "discharge", "air", "temp", "his", "cur"]);
  assert.equal(p.equipRef, "AHU-1");
  assert.equal(p.units, "°F");
  assert.equal(p.name, "discharge air temp");
  assert.equal(ctx.toPoint(FIXTURE.points[6]).tags.length, 0);
});

test("Turtle export: every ref target and every non-standard tag is defined (no orphans)", () => {
  const ctx = load("paging.js", "nf.js", "model.js");
  const { turtle, nonStandard } = ctx.modelToTurtle(modelFor(ctx), "urn:test:");
  assert.deepEqual([...nonStandard], ["rooftop", "spare"]);
  const defined = new Set([...turtle.matchAll(/^local:(\S+)\n\s+a /gm)].map((m) => m[1]));
  const refs = [...turtle.matchAll(/(?:siteRef|equipRef|deviceRef|weatherStationRef) local:(\S+?)(?= ;| \.)/g)].map((m) => m[1]);
  assert.ok(refs.length >= 8);
  for (const r of refs) assert.ok(defined.has(r), `ref to undefined ${r}`);
  for (const t of nonStandard) assert.ok(defined.has(t), `tag ${t} not defined`);
  assert.match(turtle, /rdfs:label "Supply \\"air\\" temp"/);          // quotes escaped
  assert.ok(!/local:u-INTERNAL/.test(turtle), "untagged objects stay out of the graph");
});

test("pointSets picks cards, status and weather by tags only", () => {
  const ctx = load("paging.js", "nf.js", "model.js", "charts.js");
  const sets = ctx.pointSets(modelFor(ctx), "site-a", "");
  assert.deepEqual(Array.from(sets.cards, (p) => p.uuid), ["u-SAT", "u-OAT", "u-OAH"]);   // temps first, then by label
  assert.deepEqual(Array.from(sets.status, (p) => p.uuid), ["u-FAN-C"]);
  assert.deepEqual(Array.from(sets.weather, (p) => p.uuid), ["u-WX"]);
  assert.deepEqual(Array.from(ctx.rhPair(sets.cards), (p) => p.uuid), ["u-OAT", "u-OAH"]);
});

test("pickWindow keeps every chart request to ~360 values per series", () => {
  const ctx = load("paging.js", "nf.js", "model.js", "charts.js");
  for (const [hours, win] of [[6, 60], [24, 300], [72, 900], [168, 1800], [720, 7200]]) {
    assert.equal(ctx.get("pickWindow")(hours), win, `${hours} h`);
    assert.ok((hours * 3600) / win <= 360);
  }
});

test("fetchDisplay chunks 161 and 709 point history reads below the request limit", async () => {
  const ctx = load("paging.js", "nf.js", "model.js", "charts.js");
  const requests = [];
  ctx.fetch = async (url) => {
    requests.push(String(url));
    const params = new URL(String(url), "http://mock").searchParams;
    return { ok: true, status: 200, json: async () => ({ data: [...params.getAll("uuids")].map((uuid) => ({
      uuid, values: [{ ts: "2026-01-01T00:00:00Z", double: 1 }],
    })) }) };
  };
  for (const count of [161, 709]) {
    const points = Array.from({ length: count }, (_, i) => ({ uuid: `synthetic-${count}-${i.toString().padStart(4, "0")}`, units: "" }));
    const before = requests.length;
    const result = await ctx.fetchDisplay(points, 24, { windowSec: 3600 });
    const used = requests.slice(before);
    assert.ok(used.length > 1, `${count} uuids use multiple requests`);
    assert.ok(used.every((url) => Buffer.byteLength(url) < 8192), "each request stays below the mock front-door limit");
    assert.ok(used.every((url) => new URL(url, "http://mock").searchParams.getAll("uuids").length <= 40));
    assert.equal(result.size, count);
    assert.ok(points.every((p) => result.get(p.uuid)?.length === 1), "all chunk responses are merged");
  }
});

test("live update stream caps oversized lists and leaves the complete set to polling", () => {
  const ctx = load("paging.js", "nf.js");
  let state, requests = 0;
  ctx.fetch = async () => { requests++; throw new Error("should use polling"); };
  const stop = ctx.streamUpdates(Array.from({ length: 161 }, (_, i) =>
    `00000000-0000-4000-8000-${i.toString(16).padStart(12, "0")}`), () => {}, (up, err) => { state = { up, err }; });
  assert.equal(requests, 0);
  assert.equal(state.up, false);
  assert.match(state.err.message, /safe request limit/);
  assert.equal(typeof stop, "function");
});

test("byDay groups samples by local calendar day, in time order", () => {
  const ctx = load("paging.js", "nf.js", "model.js", "charts.js");
  const t0 = new Date(2026, 10, 1, 23, 30).getTime();
  const days = ctx.byDay([[t0, 1], [t0 + 3600e3, 2], [t0 + 7200e3, 3]]);
  assert.equal(days.size, 2);
  assert.deepEqual(Array.from(days.values(), (v) => v.length), [1, 2]);
  const beforeMidnight = Date.UTC(2026, 0, 2, 5, 30);
  const afterMidnight = Date.UTC(2026, 0, 2, 6, 30);
  const samples = [[beforeMidnight, 1], [afterMidnight, 2]];
  assert.equal(ctx.byDay(samples, "UTC").size, 1);
  assert.equal(ctx.byDay(samples, "America/Chicago").size, 2);
  const localHour = ctx.hourOfDayFormatter("America/Chicago");
  assert.equal(localHour(beforeMidnight), 23.5);
  assert.equal(localHour(afterMidnight), 0.5);
  const chart = ctx.chartOptionSiteTime({ xAxis: { type: "time" }, tooltip: { trigger: "axis" } }, "America/Chicago");
  assert.match(chart.xAxis.axisLabel.formatter(beforeMidnight), /11:30/);
  assert.match(chart.xAxis.axisPointer.label.formatter({ value: beforeMidnight }), /11:30/);
  assert.match(chart.tooltip.formatter([{ axisValue: beforeMidnight, value: [beforeMidnight, 1], seriesName: "series" }]), /11:30/);
});

test("weather hook: site comes from NF, never hard-coded", () => {
  const require = createRequire(import.meta.url);
  const hook = require("../hooks/weather.js");
  const sites = [{ id: "a", latitude: 43.07, longitude: -89.4 }, { id: "b", latitude: 0, longitude: 0 }];
  assert.equal(hook.pickSite(sites).id, "a");
  assert.throws(() => hook.pickSite(sites, "b"), /no latitude\/longitude/);
  assert.throws(() => hook.pickSite([sites[0], { id: "c", latitude: 1, longitude: 2 }]), /set the app config value "site"/);
  assert.throws(() => hook.pickSite([]), /no NF site has latitude/);
  assert.match(hook.openMeteoUrl(1.5, -2.5), /latitude=1\.5&longitude=-2\.5/);
  const dew = hook.magnusDewpointF(70, 50);
  assert.ok(dew > 49 && dew < 52, `dewpoint ${dew}`);
});

test("FDD binding: kinds from equip markers, inputs by NF class or markers", () => {
  const ctx = load("paging.js", "nf.js", "model.js", "fdd.js");
  const catalog = JSON.parse(readFileSync(new URL("fdd-catalog.json", dir), "utf8"));
  const model = modelFor(ctx);
  assert.ok(Array.from(ctx.equipKinds(FIXTURE.equips[0], catalog)).includes("ahu"));
  const rows = ctx.equipRules(FIXTURE.equips[0], model, catalog);
  const byId = Object.fromEntries(Array.from(rows, (r) => [r.rule.id, r]));
  // FAN-RUNTIME-HOURS needs only supply_fan_command: FAN-C carries fan,run,cmd (no class) -> runnable by markers
  assert.equal(byId["FAN-RUNTIME-HOURS"].runnable, true);
  assert.equal(byId["FAN-RUNTIME-HOURS"].bound.supply_fan_command[0].uuid, "u-FAN-C");
  // discharge_air_temperature is filled by class (discharge-air-temp-sensor), outdoor_air_intake_temperature by class outside-air-temp-sensor
  const satRule = rows.find((r) => r.rule.required_roles.includes("discharge_air_temperature"));
  assert.equal(satRule.bound.discharge_air_temperature[0].uuid, "u-SAT");
  // a rule needing a role nobody has is listed with what is missing
  const econ = byId["ECON-1"];
  assert.ok(econ && !econ.runnable && Array.from(econ.missing).includes("outdoor_air_intake_damper_position_command"));
  // weather-service points fill web_* roles only; equipment sensors win outdoor_air_intake_temperature
  const web = rows.find((r) => r.rule.required_roles.includes("weather_service_air_temperature"));
  if (web) assert.equal(web.bound.weather_service_air_temperature[0].uuid, "u-WX");
  const oat = rows.find((r) => r.rule.required_roles.includes("outdoor_air_intake_temperature"));
  assert.deepEqual(Array.from(oat.bound.outdoor_air_intake_temperature, (p) => p.uuid), ["u-OAT"]);
  // rules with no point roles read other data and are not "runnable"
  for (const r of rows) if (!r.pointInputs) assert.equal(r.runnable, false);
  // duplicate required/optional roles are listed once
  for (const r of rows) assert.equal(new Set([...r.required, ...r.optional]).size, r.required.length + r.optional.length);
  // runnable rules sort first
  assert.ok(rows[0].runnable);
});

test("FDD catalog covers every registry rule and only names NF classes", () => {
  const catalog = JSON.parse(readFileSync(new URL("fdd-catalog.json", dir), "utf8"));
  const nf = new Set(JSON.parse(readFileSync(new URL("../rules/nf_classes.json", dir), "utf8")).classes);
  assert.ok(catalog.rules.length >= 70);
  for (const r of catalog.rules) {
    assert.deepEqual(r.unmapped_roles, [], `${r.id} has unmapped roles`);
    for (const role of [...r.required_roles, ...r.optional_roles]) assert.ok(catalog.roles[role], `${r.id}: role ${role}`);
  }
  for (const [role, def] of Object.entries(catalog.roles)) {
    for (const c of def.classes) assert.ok(nf.has(c), `${role}: ${c} is not an NF class`);
    if (role === catalog.operating_status.role) continue;   // resolved from the model (own proof, feeding equipment), never class- or marker-bound
    if (role === "zone_satisfied_fraction") continue;   // a site aggregate the FDD hook computes (sql/analytics/zone_satisfied_fraction.sql), never bound to a point
    if (role === "outdoor_air_intake_minimum") continue;   // explicit-only (roles contract explicit_only, #1999): bound by ofddRole or SPARQL ?role, never by markers
    assert.ok(def.classes.length || def.markers.length, `${role} cannot match anything`);
  }
});

test("Faults panel expands per-sensor sweep rows and heatmap scales hours separately from percent", async () => {
  const els = new Map();
  const el = (id) => { if (!els.has(id)) els.set(id, { hidden: false, checked: false, style: {}, innerHTML: "", textContent: "", attrs: {}, classes: new Set(),
    setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, classList: { add: (x) => el(id).classes.add(x), remove: (x) => el(id).classes.delete(x), contains: (x) => el(id).classes.has(x) } }); return els.get(id); };
  let chartOption = null, disposedCharts = 0, rangeControl, lastRange;
  let chosenRange = { preset: "all" };
  const readRange = async (points, state, opts) => {
    lastRange = { state, opts };
    return { series: new Map(points.map((p) => [p.uuid, p.history || []])), windowSec: 3600 };
  };
  const ctx = vm.createContext({
    ...sharedFdd(), WEATHER_SCOPE: "weather",
    console,
    document: { getElementById: (id) => el(id) },
    location: { pathname: "/apps/static/open-fdd/" },
    has: (p, tag) => p.tags.includes(tag),
    idOf: (e) => e.id,
    latestOf: (p) => p.value,
    esc: (s) => String(s ?? "").replace(/[&<>\"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]),
    fmt: (v) => String(v ?? "–"), dispVal: (_p, v) => v,
    dispUnit: (p) => p.rec.attrs.unit,
    parseTs: (v) => Date.parse(v),
    rcxCurrentOutputSeries: (_p, samples, windowSec = 0) => {
      const boundary = Date.parse(_p.rec.attrs.fddOutputSince || "");
      if (!Number.isFinite(boundary)) return Array.from(samples || []);
      const width = windowSec * 1e3, first = width ? Math.ceil(boundary / width) * width : boundary;
      return Array.from(samples || []).filter(([t]) => t >= first);
    },
    FAULT_LANE: { lineStyle: { color: "#e11d48" } },
    fddCatalog: { sensor_sweep_roles: { "SV-STALE": ["discharge_air_temperature", "mixed_air_temperature", "outdoor_air_intake_temperature", "return_air_temperature"] } },
    echarts: { getInstanceByDom: () => ({ dispose: () => { disposedCharts++; } }) },
    chartTimeZone: (tz) => tz || "UTC", resolveSiteTimeZone: (s) => ({ zone: s?.attrs?.tz || s?.attrs?.timezone || "UTC" }),
    getChartRangeState: () => chosenRange,
    renderRangeControl: (_el, options) => { rangeControl = options; },
    fetchRange: readRange,
    ofddChart: () => ({ setOption: (o) => { chartOption = o; } }),
  });
  for (const f of ["fdd-view.js", "app-core.js", "app.js"]) vm.runInContext(readFileSync(new URL(`../static/${f}`, import.meta.url), "utf8"), ctx, { filename: f });   // shared shell, then the Full tabs
  const h = 3600e3;
  const point = (uuid, name, equipRef, tags, attrs = {}, value = 0, history = []) => ({ uuid, name, dis: name, equipRef, siteRef: attrs.siteRef || "site-fixture", tags, value,
    latest: { ts: "2026-01-01T00:00:00Z" }, history, rec: { attrs: { ...attrs } } });
  const mixedHistory = multiSensorEquip.unitBoundarySeries();
  const mixedBoundary = new Date(mixedHistory[multiSensorEquip.unitBoundaryIndex].ts).toISOString();
  const sensorRoles = {
    "sensor-discharge_air_temperature-1": "discharge_air_temperature", "sensor-discharge_air_temperature-2": "discharge_air_temperature", "sensor-mixed_air_temperature-1": "mixed_air_temperature", "sensor-oa-1": "outdoor_air_intake_temperature",
    "sensor-return_air_temperature-1": "return_air_temperature", "sensor-static-1": "discharge_air_static_pressure",
  };
  const inputs = multiSensorEquip.points.filter((p) => p.attrs.equipRef === "AHU-A").map((p) => point(
    p.uuid, p.attrs.dis, p.attrs.equipRef, p.attrs.markers.split(","), p.attrs, multiSensorEquip.historyValue(p.uuid, 1),
  ));
  const rules = ["SV-RANGE", "SV-FLATLINE", "SV-SPIKE", "SV-STALE", "SV-RATE"];
  const faultRole = { "SV-RANGE": "return_air_temperature", "SV-FLATLINE": "sensor-discharge_air_temperature-2", "SV-SPIKE": "mixed_air_temperature", "SV-RATE": "mixed_air_temperature" };
  const results = [];
  for (const rule of rules) {
    const values = inputs.map((input) => {
      const role = sensorRoles[input.uuid];
      let status = faultRole[rule] === input.uuid || faultRole[rule] === role ? "fault" : "ok";
      if (rule === "SV-STALE" && input.uuid === "sensor-discharge_air_temperature-1") status = "stale";
      if (rule === "SV-STALE" && role === "discharge_air_static_pressure") status = "not-assessed";
      if (rule === "SV-RATE" && input.uuid === "sensor-return_air_temperature-1") status = "not-assessed";
      const value = status === "fault" ? 2 : status === "ok" ? 0 : null;
      return point(`${rule}-${input.uuid}`, `${input.name} ${rule}`, "AHU-A", ["fdd", "fault"], {
        ruleRef: rule, fddSummary: "sensor", sensorRef: input.uuid, roleRef: role,
        unit: "h", fddOutput: "fault_hours", fddOutputSince: new Date(90 * 60e3).toISOString(),
        fddStatus: status, fddWindowHours: "24", fddCoverageHours: status === "ok" ? "23.916666666666668" : "24",
      }, value, [[0, 95], [h, 80], [2 * h, value]]);
    });
    results.push(point(`${rule}-summary`, `AHU-A ${rule}`, "AHU-A", ["fdd", "fault"], {
      ruleRef: rule, fddSummary: "equip", unit: "h", fddOutput: "fault_hours", fddStatus: "fault", fddWindowHours: "24", fddCoverageHours: "24",
    }, 2, [[2 * h, 2]]), ...values);
  }
  const percentResult = point("legacy-pct", "FC1 output", "AHU-A", ["fdd", "fault"], { ruleRef: "FC1", unit: "%", fddOutput: "fault_pct" }, 30, [[h, 30]]);
  const mixedResult = point(multiSensorEquip.unitBoundaryPoint.uuid, "legacy sweep output", "AHU-A", ["fdd", "fault"], {
    ruleRef: "SV-LEGACY", fddSummary: "equip", unit: "h", fddOutput: "fault_hours", fddOutputSince: mixedBoundary,
    fddStatus: "fault", fddWindowHours: "24",
  }, 2.25, mixedHistory.map((x) => [Date.parse(x.ts), x.value]));
  const otherSiteResult = point("other-site-result", "other site", "AHU-A", ["fdd", "fault"], {
    ruleRef: "SV-RANGE", fddSummary: "sensor", sensorRef: "other-sensor", roleRef: "return_air_temperature", siteRef: "site-other", unit: "h", fddOutput: "fault_hours", fddStatus: "fault",
  }, 99);
  const vavResult = point("vav-result", "VAV-only result", "VAV-A", ["fdd", "fault"], {
    ruleRef: "FC1", siteRef: "site-fixture", unit: "%", fddOutput: "fault_pct", fddStatus: "fault",
  }, 5);
  ctx.testModel = { sites: [{ id: "site-fixture", attrs: { tz: "America/Chicago" } }], equips: [
    { id: "AHU-A", name: "AHU-A", attrs: { siteRef: "site-fixture" } },
    { id: "VAV-A", name: "VAV-A", attrs: { siteRef: "site-fixture" } },
    { id: "AHU-A", name: "Other AHU-A", attrs: { siteRef: "site-other" } },
  ], points: [...results, percentResult, mixedResult, otherSiteResult, vavResult, ...inputs] };
  vm.runInContext("model = testModel", ctx);
  vm.runInContext('scope.site = "site-fixture"; scope.equip = "AHU-A"', ctx);   // one equipment: there is no all-devices view (5.0.20)
  ctx.fddUi.heatAll = true;
  const initial = vm.runInContext("renderScopedFddResults()", ctx);
  assert.match(el("fddRangeStatus").textContent, /Loading fault history/);
  assert.equal(el("fddLanes").attrs["aria-busy"], "true");
  await initial;
  assert.equal(el("fddRangeStatus").textContent, "");
  assert.equal(el("fddLanes").attrs["aria-busy"], undefined);
  assert.equal(rangeControl.key, "faults");
  assert.equal(lastRange.state.preset, "all");
  assert.equal(lastRange.opts.siteTz, "America/Chicago");
  chosenRange = { preset: "custom", fromMs: 0, toMs: 3 * h };
  await rangeControl.onChange();
  assert.deepEqual(lastRange.state, chosenRange, "range control refreshes the Faults request");
  chosenRange = { preset: "all" };
  let html = el("fddResultRows").innerHTML;
  assert.match(html, /equipment summary/);
  assert.match(html, /data-expand=/);
  assert.match(html, /not-assessed/);
  assert.match(html, /stale/);
  assert.match(html, /23\.92 h covered/);
  assert.doesNotMatch(html, /23\.916666666666668/);
  assert.equal(vm.runInContext("formatFaultNumber(23.916666666666668)", ctx), "23.92");
  assert.equal(vm.runInContext("formatFaultNumber(0)", ctx), "0");
  assert.equal(vm.runInContext("formatFaultNumber(null)", ctx), "–");
  assert.equal(vm.runInContext("formatFaultNumber('')", ctx), "–");
  assert.doesNotMatch(html, /other-sensor/);
  assert.match(html, /sensor-1/);
  assert.match(html, /sensor-2/);
  assert.equal((html.match(/class="clickable fdd-sensor-row"/g) || []).length, 30, "six rows for each of five SV rules");
  assert.match(html, /fdd-sensor-row[^>]* hidden/);
  assert.equal(chartOption.visualMap.find((x) => x.max === 24).text[0], "24 h");
  assert.equal(chartOption.visualMap.find((x) => x.max === 100).text[0], "100 %");
  const hSeries = chartOption.series.find((s) => s.name === "h");
  const hCells = Array.from(hSeries.data, (x) => Array.from(x));
  assert.ok(hCells.some((x) => x[2] === 2.25), "current h value remains from the shared mixed-history fixture");
  assert.ok(hCells.some((x) => x[2] === 0), "assessed-zero cells remain visible");
  assert.ok(hCells.every((x) => x[2] != null), "missing samples are not displayed as zeros");
  assert.ok(!chartOption.yAxis.data.some((x) => x.includes("SV-STALE") && x.endsWith("sensor-1}")), "empty stale sensor lane is collapsed");
  assert.ok(!chartOption.yAxis.data.some((x) => x.includes("SV-STALE") && x.includes("discharge_air_static_pressure")), "empty excluded-role lane is collapsed");
  assert.ok(chartOption.yAxis.data.some((x) => x.includes("SV-STALE") && x.endsWith("sensor-2}")), "assessed-zero peer stays visible");
  assert.ok(hCells.every((x) => x[2] !== 18 && x[2] !== 95 && x[2] !== 80), "pre-boundary % history is excluded");
  const hRow = chartOption.yAxis.data.findIndex((x) => x.includes("SV-RANGE") && x.includes("sensor-5"));
  assert.match(chartOption.tooltip.formatter({ value: [1, hRow, 2] }), /2 h/);
  const percentRow = chartOption.yAxis.data.findIndex((x) => x.includes("rule FC1"));
  assert.match(chartOption.tooltip.formatter({ value: [0, percentRow, 30] }), /30 %/);

  el("fddFaultedOnly").checked = true;
  await vm.runInContext("renderFddResults(model.equips)", ctx);
  html = el("fddResultRows").innerHTML;
  assert.doesNotMatch(html, /data-rule="SV-RANGE" data-equip="AHU-A" data-sensor="sensor-discharge_air_temperature-1"/);
  assert.doesNotMatch(html, /stale|not-assessed/);
  el("fddFaultedOnly").checked = false;
  await vm.runInContext("renderFddResults(model.equips)", ctx);
  html = el("fddResultRows").innerHTML;
  assert.match(html, /stale/);
  assert.match(html, /not-assessed/);
  vm.runInContext('scope.equip = "VAV-A"', ctx);
  await vm.runInContext("renderScopedFddResults()", ctx);
  assert.match(el("fddResultRows").innerHTML, /data-equip="VAV-A"/);
  assert.doesNotMatch(el("fddResultRows").innerHTML, /SV-RANGE/);
  vm.runInContext('scope.equip = "AHU-A"', ctx);
  await vm.runInContext("renderScopedFddResults()", ctx);
  assert.match(el("fddResultRows").innerHTML, /SV-RANGE/);
  el("fddLanes").textContent = "echarts canvas marker";
  await vm.runInContext("renderFddResults(model.equips)", ctx);
  assert.equal(el("fddLanes").textContent, "echarts canvas marker", "normal rerenders preserve chart DOM");
  assert.equal(disposedCharts, 0, "normal rerenders reuse the live chart instance");
  ctx.fetchRange = async () => { throw new Error("history unavailable"); };
  await vm.runInContext("renderFddResults(model.equips)", ctx);
  assert.equal(el("fddLanes").hidden, false);
  assert.equal(el("fddLanes").attrs.role, "alert");
  assert.match(el("fddLanes").textContent, /history unavailable/);
  assert.equal(disposedCharts, 1, "replace chart DOM only after disposing its instance");
  ctx.fetchRange = readRange;
  await vm.runInContext("renderFddResults(model.equips)", ctx);
  assert.equal(el("fddLanes").textContent, "", "successful recovery clears only the prior error text");
  assert.equal(el("fddLanes").attrs.role, undefined);
  assert.equal(el("fddLanes").classes.has("history-error"), false);
});

test("161 fault lanes render an option using the real chunked All history path", async () => {
  const elements = new Map();
  const el = (id) => {
    if (!elements.has(id)) elements.set(id, { hidden: false, checked: false, style: {}, innerHTML: "", textContent: "", attrs: {}, classes: new Set(),
      setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; },
      classList: { add: (x) => el(id).classes.add(x), remove: (x) => el(id).classes.delete(x), contains: (x) => el(id).classes.has(x) } });
    return elements.get(id);
  };
  const requests = [];
  let option = null;
  const ctx = vm.createContext({
    ...sharedFdd(),
    console, URL, URLSearchParams, TextDecoder,
    fddCatalog: null,
    document: { getElementById: el }, location: { pathname: "/apps/static/open-fdd/" },
    has: (p, tag) => p.tags.includes(tag), idOf: (e) => e.id,
    latestOf: (p) => p.latest?.double, esc: (s) => String(s ?? "").replace(/[&<>\"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]),
    fmt: (v) => String(v ?? "–"), dispVal: (_p, v) => v, dispUnit: (p) => p.units || "",
    rcxCurrentOutputSeries: (_p, samples) => samples,
    FAULT_LANE: { lineStyle: { color: "#e11d48" } },
    echarts: { getInstanceByDom: () => null },
    fetch: async (url) => {
      requests.push(url);
      assert.ok(Buffer.byteLength(url) < 6500, "mock front door allows each chunk");
      const params = new URLSearchParams(url.split("?")[1]);
      const ids = params.getAll("uuids");
      assert.ok(ids.length <= 40);
      return { ok: true, json: async () => ({ data: ids.map((uuid) => ({ uuid, values: [{ ts: "2026-01-01T00:00:00Z", double: 1 }] })) }) };
    },
    ofddChart: () => ({ setOption: (built) => { option = built; } }),
  });
  for (const file of ["paging.js", "nf.js", "model.js", "charts.js", "app-core.js", "app.js"]) {
    vm.runInContext(readFileSync(new URL(`../static/${file}`, import.meta.url), "utf8"), ctx, { filename: file });
  }
  ctx.renderRangeControl = () => {};
  ctx.getChartRangeState = () => ({ preset: "all" });
  const points = Array.from({ length: 161 }, (_, i) => {
    const uuid = `00000000-0000-4000-8000-${i.toString(16).padStart(12, "0")}`;
    return { uuid, name: `sensor-${i}`, dis: `sensor-${i}`, units: "h", equipRef: "equip-1", siteRef: "site-1", tags: ["fdd", "fault"], latest: { double: 1, ts: "2026-01-01T00:00:00Z" },
      rec: { attrs: { ruleRef: "SV-RANGE", sensorRef: uuid, roleRef: "discharge_air_temperature", fddSummary: "sensor", fddOutput: "fault_hours", fddStatus: "fault" } } };
  });
  ctx.testModel = { equips: [{ id: "equip-1", name: "equip-1", attrs: { siteRef: "site-1" } }], points };
  vm.runInContext('model = testModel; scope.site = "site-1"', ctx);
  await vm.runInContext("renderFddResults(model.equips)", ctx);
  assert.equal(option.yAxis.data.length, 12, "the heat map defaults to the most-faulted rows only");
  assert.match(el("fddHeatNote").textContent, /12 most-faulted of 161/);
  ctx.fddUi.heatAll = true;
  await vm.runInContext("renderFddResults(model.equips)", ctx);
  assert.ok(requests.length > 1, "the rendered lanes read history in multiple bounded requests");
  assert.equal(option.yAxis.data.length, 161);
  assert.equal(option.series.length, 1);
  assert.ok(option.series[0].data.length > 0, "the chart option has plotted lane data");
  assert.equal(el("fddLanes").hidden, false);
});

test("point history honors the same mixed-output boundary as FDD plots", async () => {
  const elements = new Map();
  const element = (id) => { if (!elements.has(id)) elements.set(id, { textContent: "", replaceChildren() {}, append() {} }); return elements.get(id); };
  let plotted = null, requestedWindow = null;
  const ctx = vm.createContext({
    console, document: { getElementById: element, createElement: () => ({ append() {}, setAttribute() {}, dataset: {} }) }, location: { pathname: "/apps/static/open-fdd/" },
    GENERIC: new Set(), tooltip: {}, unitLabel: (u) => u, dispUnit: (p) => p.rec.attrs.unit, dispSeries: (_p, arr) => arr,
    pickWindow: () => 3600,
    getChartRangeState: () => ({ preset: "24h" }), renderRangeControl: () => {}, chartTimeZone: (tz) => tz || "UTC", resolveSiteTimeZone: (s) => ({ zone: s?.attrs?.tz || s?.attrs?.timezone || "UTC" }),
    chartOptionSiteTime: (option) => option,
    resolveChartSelection: async (_points, state) => ({ ...state, resolvedBounds: { fromMs: 0, toMs: 24 * 3600e3 } }),
    fetchRange: async (points, _state, options) => {
      requestedWindow = options.windowSec;
      return { windowSec: options.windowSec, fromMs: 0, toMs: 24 * 3600e3,
        series: new Map(points.map((p) => [p.uuid, [[0, 95], [3600e3, 80], [7200e3, 2], [10800e3, 0]]])) };
    },
    rcxCurrentOutputSeries: (_p, samples, width) => {
      const boundary = Date.parse(_p.rec.attrs.fddOutputSince || ""), first = Math.ceil(boundary / (width * 1e3)) * width * 1e3;
      return samples.filter(([t]) => t >= first);
    },
    ofddChart: () => ({}), ofddRender: (_chart, option) => { plotted = option.series[0].data; },
  });
  for (const f of ["fdd-view.js", "history-axes.js", "app-core.js", "app.js"]) vm.runInContext(readFileSync(new URL(`../static/${f}`, import.meta.url), "utf8"), ctx, { filename: f });   // shared shell, then the Full tabs
  const current = { uuid: "legacy", dis: "legacy output", name: "legacy output", kind: "Number", tags: [], rec: { attrs: {
    unit: "h", fddOutput: "fault_hours", fddOutputSince: new Date(90 * 60e3).toISOString(),
  } } };
  ctx.testModel = { points: [current], equips: [] };
  vm.runInContext('model = testModel; selectedPoints = ["legacy"]; histHours = 24', ctx);
  await vm.runInContext("renderPointHistory()", ctx);
  assert.equal(requestedWindow, 3600, "filter cutoff uses the same bucket width as the NF request");
  assert.deepEqual(Array.from(plotted, (x) => Array.from(x)), [[7200e3, 2], [10800e3, 0]], "older % buckets are not shown under current h units");
});

test("point history: same-named points on two equips get unique series names and per-series units; Clear chip renders with picks", async () => {
  const elements = new Map();
  const element = (id) => { if (!elements.has(id)) elements.set(id, { textContent: "", children: [], replaceChildren(...c) { this.children = c; }, append(c) { this.children.push(c); } }); return elements.get(id); };
  let plotted = null;
  const ctx = vm.createContext({
    console, document: { getElementById: element, createElement: () => ({ append() {}, setAttribute() {}, dataset: {} }) }, location: { pathname: "/apps/static/open-fdd/" },
    idOf: (r) => (r.attrs || {}).id || r.name, esc: (x) => String(x ?? ""), fmt: (v) => String(v),
    GENERIC: new Set(), tooltip: {}, unitLabel: (u) => u, dispUnit: (p) => p.rec.attrs.unit, dispSeries: (_p, arr) => arr, pickWindow: () => 3600,
    getChartRangeState: () => ({ preset: "24h" }), renderRangeControl: () => {}, chartTimeZone: (tz) => tz || "UTC", resolveSiteTimeZone: () => ({ zone: "UTC" }),
    chartOptionSiteTime: (option) => option,
    resolveChartSelection: async (_p, state) => ({ ...state, resolvedBounds: { fromMs: 0, toMs: 24 * 3600e3 } }),
    fetchRange: async (points, _s, o) => ({ windowSec: o.windowSec, fromMs: 0, toMs: 24 * 3600e3, series: new Map(points.map((p) => [p.uuid, [[0, 1]]])) }),
    ofddChart: () => ({}), ofddRender: (_c, option) => { plotted = option; },
  });
  for (const f of ["fdd-view.js", "history-axes.js", "app-core.js", "app.js"]) vm.runInContext(readFileSync(new URL(`../static/${f}`, import.meta.url), "utf8"), ctx, { filename: f });
  const pt = (uuid, equipRef, unit) => ({ uuid, dis: "Zone temp", name: "Zone temp", kind: "Number", equipRef, siteRef: "", tags: [], rec: { attrs: { unit } } });
  const eq = (id) => ({ name: id, attrs: { id, dis: id } });
  ctx.testModel = { points: [pt("a", "V3", "degC"), pt("b", "V4", "degF")], equips: [eq("V3"), eq("V4")] };
  vm.runInContext('model = testModel; selectedPoints = ["a", "b"]', ctx);
  await vm.runInContext("renderPointHistory()", ctx);
  assert.deepEqual(Array.from(plotted.series, (s) => s.name), ["Zone temp · V3", "Zone temp · V4"]);
  const tip = plotted.tooltip.formatter([{ seriesName: "x", seriesIndex: 1, value: [0, 2], axisValue: 0 }]);
  assert.match(tip, /: 2 degF$/, "the unit comes from the series index, not the name");
  const chips = element("histChips").children;
  assert.equal(chips.at(-1).dataset.clear, "1", "a Clear button follows the chips");
  vm.runInContext("selectedPoints = []", ctx);
  await vm.runInContext("renderPointHistory()", ctx);
  assert.equal(element("histChips").children.length, 0, "no Clear button without picks");
});

test("RCx ignores superseded range resolutions and failures", async () => {
  const elements = new Map();
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, { textContent: "", innerHTML: "", classList: { add() {}, remove() {}, toggle() {} } });
    return elements.get(id);
  };
  const pending = [];
  const ctx = vm.createContext({
    ...sharedFdd(),
    esc: (x) => String(x ?? ""), fddEquipOptions: () => [],
    console, document: { getElementById: element }, location: { pathname: "/apps/static/open-fdd/" },
    idOf: (r) => (r.attrs || {}).id || r.name,
    has: (p, marker) => (p.tags || []).includes(marker),
    chartTimeZone: (tz) => tz || "UTC", resolveSiteTimeZone: (s) => ({ zone: s?.attrs?.tz || s?.attrs?.timezone || "UTC" }), getChartRangeState: () => ({ preset: "24h" }),
    renderRangeControl: () => {}, loadCatalog: async () => ({}),
    rcxPlan: () => ({ ready: [], missing: [] }),
    resolveChartSelection: () => new Promise((resolve, reject) => pending.push({ resolve, reject })),
  });
  for (const f of ["fdd-view.js", "app-core.js", "app.js"]) vm.runInContext(readFileSync(new URL(`../static/${f}`, import.meta.url), "utf8"), ctx, { filename: f });   // shared shell, then the Full tabs
  ctx.testModel = { sites: [{ name: "Site", attrs: { id: "site-a" } }], equips: [], points: [] };
  vm.runInContext('model = testModel; scope.site = "site-a"', ctx);

  const older = vm.runInContext("renderRcx()", ctx);
  await new Promise(setImmediate);
  const newer = vm.runInContext("renderRcx()", ctx);
  await new Promise(setImmediate);
  element("rcxRangeStatus").textContent = "new range is loading";
  pending[0].reject(new Error("obsolete failure"));
  await assert.rejects(older, /obsolete failure/);
  assert.equal(element("rcxRangeStatus").textContent, "new range is loading");
  pending[1].resolve({ resolvedBounds: { fromMs: 0, toMs: 3600e3 } });
  await newer;
  assert.equal(element("rcxRangeStatus").textContent, "");
});

test("rule plot panel is visible while resolving a range and exposes lookup errors", async () => {
  const elements = new Map();
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, { textContent: "", hidden: true, classList: { add() {}, remove() {} }, scrollIntoView() {} });
    return elements.get(id);
  };
  let rejectRange;
  const ctx = vm.createContext({
    ...sharedFdd(),
    esc: (x) => String(x ?? ""), fddCatalog: null,
    console, document: { getElementById: element }, location: { pathname: "/apps/static/open-fdd/" },
    idOf: (r) => (r.attrs || {}).id || r.name, has: (p, marker) => (p.tags || []).includes(marker),
    equipLabel: (e) => e.name, chartTimeZone: () => "UTC", resolveSiteTimeZone: () => ({ zone: "UTC" }), getChartRangeState: () => ({ preset: "custom" }),
    renderRangeControl: () => {}, loadCatalog: async () => ({}), equipRules: () => [{ rule: { id: "SV-RANGE", description: "sensor bounds" }, bound: {} }],
    resolveChartSelection: () => new Promise((_resolve, reject) => { rejectRange = reject; }),
  });
  for (const f of ["fdd-view.js", "app-core.js", "app.js"]) vm.runInContext(readFileSync(new URL(`../static/${f}`, import.meta.url), "utf8"), ctx, { filename: f });   // shared shell, then the Full tabs
  ctx.testModel = { equips: [{ name: "AHU-1", attrs: { id: "AHU-1", siteRef: "site-a" } }],
    points: [{ name: "SAT", equipRef: "AHU-1", siteRef: "site-a", tags: ["his"] }] };
  vm.runInContext('model = testModel; scope.site = "site-a"', ctx);

  const plot = vm.runInContext('showRulePlot("SV-RANGE", "AHU-1").catch((e) => { $("fddPlotNote").textContent = `could not draw: ${e.message}`; })', ctx);
  await new Promise(setImmediate);
  assert.equal(element("fddPlotPanel").hidden, false);
  assert.equal(element("fddPlotRangeStatus").textContent, "Resolving range…");
  rejectRange(new Error("range lookup failed"));
  await plot;
  assert.equal(element("fddPlotRangeStatus").textContent, "Could not load this range: range lookup failed");
  assert.equal(element("fddPlotNote").textContent, "could not draw: range lookup failed");
});

test("AHU on defaults to ON when a feeding AHU is known (airRef or the only AHU) and OFF when unknown; a click is explicit", () => {
  const elements = new Map();
  const el = (id) => { if (!elements.has(id)) elements.set(id, { textContent: "", hidden: true, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, classList: { toggle() {} } }); return elements.get(id); };
  const ctx = vm.createContext({ console, URLSearchParams, TextDecoder, atob, btoa, document: { getElementById: el }, location: { pathname: "/apps/static/open-fdd/" }, esc: (x) => String(x ?? "") });
  for (const f of ["paging.js", "nf.js", "model.js", "fdd.js", "rcx.js", "charts.js", "app-core.js", "app.js"]) vm.runInContext(readFileSync(new URL(f, dir), "utf8"), ctx, { filename: f });
  const catalog = JSON.parse(readFileSync(new URL("fdd-catalog.json", dir), "utf8"));
  const eq = (name, markers, extra = {}) => ({ uuid: `u-${name}`, name, attrs: { id: name, siteRef: "s", markers, ...extra } });
  const ui = vm.runInContext("rcxUi", ctx);
  const run = (equips) => { ui.ahuOn = null; return vm.runInContext("renderAhuControl", ctx)(equips, catalog); };
  assert.equal(run([eq("A1", "equip,ahu"), eq("V1", "equip,vav", { airRef: "A1" })]), true, "airRef known");
  assert.equal(run([eq("A1", "equip,ahu"), eq("V1", "equip,vav")]), true, "the only AHU is assumed");
  assert.equal(run([eq("A1", "equip,ahu"), eq("A2", "equip,ahu"), eq("V1", "equip,vav")]), false, "two AHUs, no airRef: unknown");
  assert.match(el("rcxAhuNote").textContent, /feeding AHU is unknown/);
  ui.ahuOn = false;
  assert.equal(vm.runInContext("renderAhuControl", ctx)([eq("A1", "equip,ahu"), eq("V1", "equip,vav", { airRef: "A1" })], catalog), false, "an explicit choice wins");
});

test("every card chart: x labels hide overlaps; the ECharts title is dropped when the card has a heading", () => {
  const ctx = vm.createContext({ console });
  vm.runInContext(readFileSync(new URL("rcx.js", dir), "utf8").replace(/^const /gm, "var "), ctx, { filename: "rcx.js" });
  const t = (o, drop) => JSON.parse(JSON.stringify(vm.runInContext("rcxTidyOption", ctx)(o, drop)));
  const o = { title: { text: "X", left: 8 }, legend: { top: 28 }, grid: { top: 72 }, xAxis: { type: "time" }, series: [] };
  assert.equal(t(o, false).title.text, "X");
  assert.equal(t(o, false).xAxis.axisLabel.hideOverlap, true);
  const d = t(o, true);
  assert.equal(d.title, undefined);
  assert.deepEqual([d.legend.top, d.grid.top], [4, 48], "the empty title band is given back");
  assert.equal(t({ title: { text: "X", subtext: "why" }, xAxis: [{ type: "time" }, { type: "time", axisLabel: { show: false } }] }, true).title.subtext, "why");
});

test("Timescale history: StartHook gets a flat string-map body and the answer is read from the hook's JSON event line", async () => {
  const el = () => ({ textContent: "", hidden: true, attrs: {}, setAttribute() {}, classList: { toggle() {} } });
  const calls = [];
  const answer = { ok: true, bucket: "1 day", rows: [{ point_uuid: "p1", bucket: "2026-09-02T00:00:00.000Z", avg: 20.5 }] };
  const ctx = vm.createContext({ console, URLSearchParams, TextDecoder, atob, btoa, setTimeout: (f) => setImmediate(f), document: { getElementById: el }, location: { pathname: "/apps/static/open-fdd/" }, esc: (x) => String(x ?? "") });
  for (const f of ["paging.js", "nf.js", "model.js", "fdd.js", "rcx.js", "charts.js", "app-core.js", "app.js"]) vm.runInContext(readFileSync(new URL(f, dir), "utf8"), ctx, { filename: f });
  ctx.__api = async (path, body) => {
    calls.push({ path, body });
    if (body) return { pid: "7" };
    return { runs: [{ pid: "7", state: "STATE_SUCCESS", results: { "": { returnValue: "", events: [{ message: "starting" }, { message: JSON.stringify(answer) }] } } }] };
  };
  vm.runInContext("api = (p, b) => __api(p, b)", ctx);
  const res = await vm.runInContext("queryTimescaleHistory", ctx)({ uuids: ["p1", "p1", " "], fromMs: Date.parse("2026-09-01T00:00:00Z"), toMs: Date.parse("2026-11-01T00:00:00Z"), bucket: "1 day" });
  const start = calls[0];
  assert.match(start.path, /\/hooks\/history$/);
  assert.equal(start.body.args, undefined, "no {args: ...} wrapper (NF answers 500)");
  assert.deepEqual(JSON.parse(JSON.stringify(start.body)), { uuids: '["p1"]', from: "2026-09-01T00:00:00.000Z", to: "2026-11-01T00:00:00.000Z", bucket: "1 day" });
  for (const v of Object.values(start.body)) assert.equal(typeof v, "string");
  assert.ok(calls.slice(1).every((x) => /include_logs=true/.test(x.path)), "run polls ask for the event lines (include_logs)");
  assert.equal(res.ok, true);
  assert.equal(res.rows.length, 1)
  assert.equal(res.rows[0].avg, 20.5);
});

test("Timescale history: more than 200 uuids are sent in batches of at most 200 and the rows merged (the hook refuses more)", async () => {
  const el = () => ({ textContent: "", hidden: true, attrs: {}, setAttribute() {}, classList: { toggle() {} } });
  const starts = [];
  let pid = 0;
  const pending = new Map();
  const ctx = vm.createContext({ console, URLSearchParams, TextDecoder, atob, btoa, setTimeout: (f) => setImmediate(f), document: { getElementById: el }, location: { pathname: "/apps/static/open-fdd/" }, esc: (x) => String(x ?? "") });
  for (const f of ["paging.js", "nf.js", "model.js", "fdd.js", "rcx.js", "charts.js", "app-core.js", "app.js"]) vm.runInContext(readFileSync(new URL(f, dir), "utf8"), ctx, { filename: f });
  ctx.__api = async (path, body) => {
    if (body) {
      const ids = JSON.parse(body.uuids);
      starts.push(ids);
      const id = String(++pid);
      const last = ids.length < 200;   // the last batch is truncated and coarsened to a wider bucket
      pending.set(id, ids.length > 200 ? { ok: false, error: "at most 200 uuids" }
        : { ok: true, bucket: last ? "2 hours" : "1 hour", truncated: last, total: ids.length,
          coverage: { requested: ids.length, with_data: ids.length, without_data: [], complete: !last, points: Object.fromEntries(ids.map((u) => [u, 1])) },
          rows: ids.map((u) => ({ point_uuid: u, bucket: "2026-09-02T00:00:00.000Z", avg: 1 })) });
      return { pid: id };
    }
    return { runs: [...pending].map(([p, a]) => ({ pid: p, state: "STATE_SUCCESS", results: { "": { events: [{ message: JSON.stringify(a) }] } } })) };
  };
  vm.runInContext("api = (p, b) => __api(p, b)", ctx);
  const uuids = Array.from({ length: 450 }, (_, i) => `p${i}`);
  const res = await vm.runInContext("queryTimescaleHistory", ctx)({ uuids, fromMs: Date.parse("2026-09-01T00:00:00Z"), toMs: Date.parse("2026-09-03T00:00:00Z"), bucket: "1 hour" });
  assert.deepEqual(starts.map((s) => s.length), [200, 200, 50]);
  assert.equal(res.ok, true, JSON.stringify(res).slice(0, 200));
  assert.equal(res.rows.length, 450);
  assert.equal(new Set(res.rows.map((r) => r.point_uuid)).size, 450);
  assert.equal(res.truncated, true);
  assert.equal(res.coverage.complete, false, "a truncated later batch makes the merged coverage incomplete");
  assert.equal(res.coverage.requested, 450);
  assert.equal(Object.keys(res.coverage.points).length, 450);
  assert.equal(res.total, 450);
  assert.match(res.bucket, /mixed/);
});
