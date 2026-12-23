// Site zone fraction pre-pass (hooks/fdd.js siteZoneFraction) and the engine side of zone_satisfied_fraction
// (hooks/lib/engines.js zoneSatisfiedFraction / zoneFraction), with fake NF, fake engines and a scripted pg client.
// Needs Node DuckDB (@duckdb/node-api): only the last test ("duckdb engine ...", skipped with the reason when it does not load).
// Everything else runs on any Node.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const fdd = require("../hooks/fdd.js");
const SA = require("../hooks/lib/sql-analytics.js");
const engines = require("../hooks/lib/engines.js");
const ts = require("../hooks/lib/timescale.js");
const zoneBand = require("../hooks/lib/zone-band.js");

let unavailable = "";
try { await import("@duckdb/node-api"); } catch (e) { unavailable = `@duckdb/node-api not loadable here: ${e.message}`; }

const STEP = 300;
const FROM = Date.parse("2026-11-05T00:00:00Z");
const TO = FROM + 2 * 3600e3;      // 24 grid points
const shared = fdd.loadShared();
const LO = zoneBand.DEFAULT_LO_C, HI = zoneBand.DEFAULT_HI_C;

const site = { uuid: "s", name: "site-a", pointType: "SITE", attrs: { id: "site-a", markers: "site" } };
const equip = (id, markers = "equip,vav", siteRef = "site-a", extra = {}) => ({ uuid: `e-${id}`, name: id, pointType: "EQUIPMENT", attrs: { id, siteRef, markers, ...extra } });
const zoneT = (equipId, unit, siteRef = "site-a") => ({ uuid: `u-${equipId}`, name: `${equipId}-ZT`, layer: "default", pointType: "POINT",
  attrs: { siteRef, equipRef: equipId, markers: "point,his,zone,air,temp,sensor", class: "zone-air-temp-sensor", dis: `${equipId}-ZT`, ...(unit ? { unit } : {}) } });

/** Model as loadModel builds it, from a fake NF (equips + points of one or more sites). */
async function modelOf(equips, points) {
  const http = { async post(p, body) {
    assert.equal(p, "/api/v1/point/query");
    if (body.layer === "model") return { data: { points: [site, { ...site, uuid: "s2", name: "site-b", attrs: { id: "site-b", markers: "site" } }, ...equips] } };
    const want = body.structuredQuery.field.text;
    return { data: { points: points.filter((x) => x.attrs.siteRef === want) } };
  } };
  return fdd.loadModel(http, shared);
}

/** Fake NF history: value(uuid, t) per sample on the 5-min grid; counts the data requests. */
function fakeHistory(valueOf, calls = []) {
  return { calls, async get(p) {
    const q = new URLSearchParams(p.split("?")[1]);
    const uuids = q.getAll("uuids");
    calls.push({ uuids, from: Date.parse(q.get("from")), to: Date.parse(q.get("to")), window: q.get("window") });
    const from = Date.parse(q.get("from")), to = Date.parse(q.get("to"));
    return { data: { data: uuids.map((uuid) => {
      const values = [];
      for (let t = Math.ceil(from / (STEP * 1e3)) * STEP * 1e3; t < to; t += STEP * 1e3) {
        const v = valueOf(uuid, t);
        if (v != null) values.push({ ts: new Date(t).toISOString(), double: v });
      }
      return { uuid, values };
    }) } };
  } };
}

/** Engine double: records the zoneSatisfiedFraction call and answers by the supplied fn. */
function fakeEngine(answer) {
  const eng = { calls: [], async zoneSatisfiedFraction(args) { eng.calls.push(args); return answer ? answer(args) : []; } };
  return eng;
}
const asRows = (grid, f) => grid.map((t) => ({ t_ms: t, n_valid: f(t) == null ? 0 : 3, n_satisfied: 1, zone_satisfied_fraction: f(t) }));
const band = { lo_c: LO, hi_c: HI, source: "default", revision: null };
const base = (over) => ({ shared, siteId: "site-a", band, from: FROM, to: TO, step: STEP, log() {}, warned: new Set(), cache: new Map(), ...over });

test("zone band in effect: saved calendar band, then the schedule option band, then the shipped default", () => {
  assert.deepEqual(fdd.siteZoneBandFor(null, "s"), { lo_c: zoneBand.DEFAULT_LO_C, hi_c: zoneBand.DEFAULT_HI_C, source: "default", revision: null });
  assert.equal(fdd.siteZoneBandFor({}, "s").source, "default", "a tuning result without zoneBand (nothing saved)");
  const saved = { zoneBand: () => ({ lo_c: 20, hi_c: 24, revision: 7, source: "occupancy_calendar" }) };
  assert.deepEqual(fdd.siteZoneBandFor(saved, "s"), { lo_c: 20, hi_c: 24, source: "occupancy_calendar", revision: 7 });
  const option = { zoneBand: () => ({ lo_c: 19, hi_c: 25, revision: null, source: "app_option_schedule" }) };
  assert.deepEqual(fdd.siteZoneBandFor(option, "s"), { lo_c: 19, hi_c: 25, source: "app_option_schedule", revision: null });
  assert.equal(fdd.siteZoneBandFor({ zoneBand: () => null }, "s").source, "default");
});

test("pre-pass: VAV zone temperatures, SI per point, ONE fetch, a site series and one per feeding AHU, cached per site and band", async () => {
  const model = await modelOf(
    [equip("VAV-1", "equip,vav", "site-a", { airRef: "AHU-1" }), equip("VAV-2", "equip,vav", "site-a", { airRef: "AHU-2" }), equip("VAV-3"), equip("VAV-4"),
      equip("AHU-1", "equip,ahu"), equip("AHU-2", "equip,ahu"), equip("AHU-3", "equip,ahu"), equip("CH-1", "equip,chiller"), equip("VAV-B", "equip,vav", "site-b")],
    [zoneT("VAV-1", "°C"), zoneT("VAV-2", "°F"), zoneT("VAV-3", ""), /* VAV-4: no point */ zoneT("AHU-1", "°C"), zoneT("VAV-B", "°C", "site-b")]);
  const logs = [];
  const http = fakeHistory((u, t) => (u === "u-VAV-1" ? 22 : u === "u-VAV-2" ? 71.6 : 99));   // 71.6 degF = 22 degC
  const eng = fakeEngine(({ grid }) => asRows(grid, (t) => (t < FROM + 3600e3 ? 0.5 : null)));
  const args = base({ http, engine: eng, model, log: (m) => logs.push(m) });
  const z = await fdd.siteZoneFraction(args);
  assert.equal(z.available, true);
  assert.deepEqual([z.zones, z.unbound, z.skipped], [2, 1, 1], "VAV-1 and VAV-2 used; VAV-4 has no point; VAV-3's unitless point is not guessed");
  assert.match(logs.join("\n"), /role zone_air_temperature \(temperature\) has no unit, role skipped/);
  assert.equal(http.calls.length, 1, "one history request for the whole site");
  assert.deepEqual(http.calls[0].uuids.sort(), ["u-VAV-1", "u-VAV-2"], "no AHU, no other site, no unbound or unusable point");
  assert.equal(http.calls[0].window, "300s");
  assert.equal(http.calls[0].from, FROM - 3600e3, "one MAX_GAP_HOURS of lookback before the window");
  assert.equal(eng.calls.length, 3, "the site series, then AHU-1 and AHU-2 (their zones only)");
  const call = eng.calls[0];
  assert.deepEqual([call.lo, call.hi, call.maxGapSeconds], [LO, HI, 3600]);
  assert.equal(call.grid.length, 24);
  assert.equal(call.grid[0], FROM);
  assert.ok(call.samples.every((s) => Math.abs(s.value - 22) < 1e-9), "degF brought to degC, the unitless zone left out");
  assert.deepEqual([...new Set(call.samples.map((s) => s.zone_key))].sort(), ["u-VAV-1", "u-VAV-2"]);
  assert.deepEqual([...new Set(eng.calls[1].samples.map((s) => s.zone_key))], ["u-VAV-1"]);
  assert.deepEqual([...new Set(eng.calls[2].samples.map((s) => s.zone_key))], ["u-VAV-2"]);
  assert.equal(z.unfed, 0, "VAV-3 has no usable point and is not a zone at all");
  const plant = z.pick(model.equips.find((e) => e.attrs.id === "CH-1"));
  assert.deepEqual([plant.scope, plant.zones], ["site", 2], "a plant motor is judged against every zone of the site");
  const ahu = z.pick(model.equips.find((e) => e.attrs.id === "AHU-1"));
  assert.deepEqual([ahu.scope, ahu.zones], ["ahu", 1], "an AHU against the zones it feeds");
  const none = z.pick(model.equips.find((e) => e.attrs.id === "AHU-3"));
  assert.equal(none.at, undefined);
  assert.match(none.reason, /no VAV zone with a zone air temperature is fed by this AHU/, "no served zones: a reason, never a silent value");
  assert.equal(plant.at(FROM), 0.5);
  assert.equal(plant.at(FROM + 3600e3), null, "an unknown timestamp is null, not 0");
  assert.equal(plant.at(FROM + 7), 0.5, "a run-grid timestamp between buckets reads the bucket at or before it (as-of backward)");
  // cached: the same site and band again costs nothing, whatever the equipment asking
  assert.equal(await fdd.siteZoneFraction(args), z);
  assert.equal(http.calls.length, 1);
  assert.equal(eng.calls.length, 3);
  // another band (the calendar was saved) is another key; another site too
  const other = await fdd.siteZoneFraction({ ...args, band: { lo_c: 20, hi_c: 24, source: "occupancy_calendar", revision: 3 } });
  assert.notEqual(other, z);
  assert.equal(eng.calls.length, 6);
  assert.deepEqual([eng.calls[3].lo, eng.calls[3].hi], [20, 24]);
  const siteB = await fdd.siteZoneFraction({ ...args, siteId: "site-b" });
  assert.equal(siteB.zones, 1);
  assert.deepEqual(http.calls[2].uuids, ["u-VAV-B"]);
});

test("pre-pass: a VAV with no airRef uses the site's only AHU, unless assumeSingleFeeder is off", async () => {
  const model = await modelOf([equip("VAV-1"), equip("AHU-1", "equip,ahu")], [zoneT("VAV-1", "°C")]);
  const mk = (assumeSingle) => fdd.siteZoneFraction(base({ http: fakeHistory(() => 22), engine: fakeEngine(({ grid }) => asRows(grid, () => 1)), model, assumeSingle }));
  const ahu = model.equips.find((e) => e.attrs.id === "AHU-1");
  const on = await mk(true);
  assert.equal(on.pick(ahu).scope, "ahu");
  const off = await mk(false);
  assert.equal(off.unfed, 1);
  assert.match(off.pick(ahu).reason, /fed by this AHU/);
  assert.equal(off.pick(model.equips.find((e) => e.attrs.id === "VAV-1")).scope, "site", "non-AHU equipment still use the site series");
});

test("pre-pass: no VAV zone temperatures, an engine without the query, no samples, a failed fetch: unavailable with a reason", async () => {
  const ahuOnly = await modelOf([equip("AHU-1", "equip,ahu")], [zoneT("AHU-1", "°C")]);
  let z = await fdd.siteZoneFraction(base({ http: fakeHistory(() => 22), engine: fakeEngine(), model: ahuOnly }));
  assert.equal(z.available, false);
  assert.equal(z.pick(ahuOnly.equips[0]).reason, z.reason);
  assert.match(z.reason, /no VAV equipment with a zone air temperature/);

  const unbound = await modelOf([equip("VAV-1"), equip("VAV-2")], []);
  z = await fdd.siteZoneFraction(base({ http: fakeHistory(() => 22), engine: fakeEngine(), model: unbound }));
  assert.match(z.reason, /none of the 2 VAV equipment has a usable zone_air_temperature point/);
  assert.equal(z.unbound, 2);

  const one = await modelOf([equip("VAV-1")], [zoneT("VAV-1", "°C")]);
  z = await fdd.siteZoneFraction(base({ http: fakeHistory(() => 22), engine: {}, model: one }));
  assert.match(z.reason, /this engine cannot compute the site zone fraction/);

  z = await fdd.siteZoneFraction(base({ http: fakeHistory(() => null), engine: fakeEngine(({ grid }) => asRows(grid, () => null)), model: one }));
  assert.match(z.reason, /no sample of the site's 1 VAV zone temperatures in the window/);

  const down = { async get() { throw new Error("HTTP 503"); } };
  z = await fdd.siteZoneFraction(base({ http: down, engine: fakeEngine(), model: one }));
  assert.equal(z.available, false);
  assert.match(z.reason, /zone_satisfied_fraction unavailable: HTTP 503/);
});

test("buildInput: the site fraction is a synthesized column on rows that exist, an explicit null where unknown", () => {
  const pack = { contract: { history: [{ name: "equipment_id", type: "text" }, { name: "timestamp_utc", type: "timestamp" },
    { name: "supply_fan_operating_status", type: "double" }, { name: "zone_satisfied_fraction", type: "double" }] } };
  const roles = { supply_fan_operating_status: { uuid: "u-fan", units: "" } };
  const hist = { "u-fan": new Map([[0, 1], [300000, 1], [600000, 0]]) };
  const zsf = (t) => (t === 0 ? 0.75 : t === 300000 ? null : 0);
  const inp = fdd.buildInput({ equipId: "AHU-1", siteId: "s", roles, hist, grid: [0, 300000, 600000, 900000], pack, zsf });
  assert.deepEqual(inp.history.map((r) => r.zone_satisfied_fraction), [0.75, null, 0], "0 is a real value; unknown is an explicit null (so the store replaces an older value); no row at an empty timestamp");
  assert.equal(inp.history.length, 3);
  const none = fdd.buildInput({ equipId: "AHU-1", siteId: "s", roles, hist, grid: [0], pack });
  assert.equal("zone_satisfied_fraction" in none.history[0], false, "not requested: absent");
});

test("pre-pass: an AHU that serves zones but has no recent samples gets the missing-samples reason, not the no-zones one", async () => {
  const model = await modelOf([equip("VAV-1", "equip,vav", "site-a", { airRef: "AHU-1" }), equip("VAV-2", "equip,vav", "site-a", { airRef: "AHU-2" }),
    equip("AHU-1", "equip,ahu"), equip("AHU-2", "equip,ahu"), equip("AHU-3", "equip,ahu")], [zoneT("VAV-1", "°C"), zoneT("VAV-2", "°C")]);
  const http = fakeHistory((u) => (u === "u-VAV-2" ? 22 : null));   // AHU-1's only zone has no samples
  const z = await fdd.siteZoneFraction(base({ http, engine: fakeEngine(({ samples, grid }) => asRows(grid, () => (samples.length ? 1 : null))), model }));
  assert.equal(z.available, true);
  const pick = (id) => z.pick(model.equips.find((e) => e.attrs.id === id));
  assert.match(pick("AHU-1").reason, /no recent zone temperature samples for the VAV zones fed by this AHU/);
  assert.equal(pick("AHU-2").scope, "ahu");
  assert.match(pick("AHU-3").reason, /no VAV zone with a zone air temperature is fed by this AHU/);
});

test("pre-pass: an AHU whose own zones report is judged even when the site-wide series is below the min valid share", async () => {
  const model = await modelOf([equip("VAV-1", "equip,vav", "site-a", { airRef: "AHU-1" }), equip("VAV-2", "equip,vav", "site-a", { airRef: "AHU-2" }),
    equip("VAV-3", "equip,vav", "site-a", { airRef: "AHU-2" }), equip("VAV-4", "equip,vav", "site-a", { airRef: "AHU-2" }),
    equip("AHU-1", "equip,ahu"), equip("AHU-2", "equip,ahu"), equip("CH-1", "equip,chiller")],
    ["VAV-1", "VAV-2", "VAV-3", "VAV-4"].map((v) => zoneT(v, "°C")));
  const http = fakeHistory((u) => (u === "u-VAV-1" ? 22 : null));   // only AHU-1's one zone reports: 1 of 4 site zones
  const reporting = (samples) => new Set(samples.map((r) => r[0] ?? r.zone_key)).size;
  const z = await fdd.siteZoneFraction(base({ http, model,
    engine: fakeEngine(({ samples, grid, nZones }) => asRows(grid, () => (reporting(samples) * 2 >= nZones ? 1 : null))) }));
  assert.equal(z.available, true);
  const pick = (id) => z.pick(model.equips.find((e) => e.attrs.id === id));
  assert.equal(pick("AHU-1").scope, "ahu", "AHU-1's own scope has 1 of 1 zones");
  assert.ok(pick("AHU-2").reason, "AHU-2's zones never report");
  assert.match(pick("CH-1").reason, /site/, "plant motors use the site series, which is unknown");
});

test("pre-pass grid is on epoch poll buckets even when the window start is not (Timescale time_bucket origin)", async () => {
  assert.deepEqual(fdd.epochGrid(FROM + 7e3, FROM + 7e3 + 900e3, STEP), [FROM, FROM + 300e3, FROM + 600e3, FROM + 900e3], "starts at the bucket at or before from");
  assert.deepEqual(fdd.epochGrid(FROM, FROM + 600e3, STEP), [FROM, FROM + 300e3], "an aligned start is kept");
  const model = await modelOf([equip("VAV-1"), equip("AHU-1", "equip,ahu")], [zoneT("VAV-1", "°C")]);
  const eng = fakeEngine(({ grid }) => asRows(grid, () => 0.5));
  const z = await fdd.siteZoneFraction(base({ http: fakeHistory(() => 22), engine: eng, model, from: FROM + 7e3, to: TO + 7e3 }));
  assert.ok(eng.calls[0].grid.every((t) => t % (STEP * 1e3) === 0), "every grid timestamp is a whole poll bucket from the epoch");
  assert.equal(z.pick(model.equips.find((e) => e.attrs.id === "VAV-1")).at(FROM + 300e3), 0.5);
  // an off-bucket `from`: the first run-grid row (the window start itself) floors to a bucket that is in the grid, never null
  assert.equal(z.pick(model.equips.find((e) => e.attrs.id === "VAV-1")).at(FROM + 7e3), 0.5, "the first run-grid row is not null");
  // the Timescale writer then finds the bucketed history timestamps
  const hist = [new Date(FROM + 300e3), new Date(FROM + 600e3)];
  const client = scriptedClient({
    "FROM pg_temp.history WHERE equipment_id": {
      rows: hist.map((d) => ({ ts_key: d.toISOString(), timestamp_utc: d })),
    },
    "UPDATE pg_temp.history": (params) => ({ rows: [], rowCount: params[1].length }),
  });
  const tse = await engines.createEngine({ kind: "timescale", pack: { rules: {}, contract: { history: [] } }, client });
  assert.equal(await tse.zoneFraction("AHU-1", z.pick(model.equips[0]).at), 2);
});

test("duckdb store: a fraction that becomes unknown is an explicit null that replaces the value an earlier run wrote", { skip: unavailable || false }, async () => {
  const { mkdtempSync, rmSync, readFileSync } = require("node:fs");
  const { tmpdir } = require("node:os");
  const dir = mkdtempSync(require("node:path").join(tmpdir(), "openfdd-zsf-"));
  const full = JSON.parse(readFileSync(fileURLToPath(new URL("../rules/pack-postgres.json", import.meta.url)), "utf8"));
  const pack = full;
  const hp = require("../hooks/lib/duckdb-parquet.js");
  const roles = { supply_fan_operating_status: { uuid: "u-fan", units: "" } };
  const hist = { "u-fan": new Map([[FROM, 1], [FROM + 300e3, 1]]) };
  const grid = [FROM, FROM + 300e3];
  const mkInput = (zsf) => ({ ...fdd.buildInput({ equipId: "AHU-1", siteId: "s", roles, hist, grid, pack, zsf }), pointIds: { supply_fan_operating_status: "u-fan" },
    siteId: "s", equipId: "AHU-1", window: { from: FROM, to: FROM + 600e3 }, sensorHistory: [], sweepSeries: [] });
  const second = mkInput((t) => (t === FROM ? null : 25));
  assert.ok(hp.samplesFromInput(second).some((x) => x.role === "zone_satisfied_fraction" && x.ts_ms === FROM && x.value === null), "the unknown timestamp is written as a null sample");
  try {
    const e1 = await engines.createEngine({ kind: "duckdb", pack, config: { parquetDir: dir, retentionDays: 0 } });
    await e1.load(mkInput(() => 100));
    await e1.close(); await engines.releaseDuckDb();
    const e2 = await engines.createEngine({ kind: "duckdb", pack, config: { parquetDir: dir, retentionDays: 0 } });
    await e2.load(second);
    const wide = (await e2.windowHistory("AHU-1")).sort((a, b) => a.ts - b.ts);
    assert.deepEqual(wide.map((r) => r.zone_satisfied_fraction), [null, 25], "the earlier 100 at the first timestamp is replaced by unknown");
    await e2.close();
  } finally { await engines.releaseDuckDb(); rmSync(dir, { recursive: true, force: true }) }
});

const MIN_CASES = [[20, 0.5], [10, 0.3], [10, 0.7], [7, 0.1], [3, 0.5], [10, 0], [10, 1], [1, 0.5], [0, 0.5], [null, 0.5], [1000, 0.001]];

test("the JS renderer gives the SQL the Python renderer gives (band, gap, n_zones, min valid share)", () => {
  const root = fileURLToPath(new URL("../..", import.meta.url));
  const py = process.env.OPENFDD_PYTHON || "python3";
  const want = JSON.parse(execFileSync(py, ["-c", `import json, sys; sys.path.insert(0, ${JSON.stringify(root)})
from open_fdd.analytics.sql_zone_fraction import render_zone_fraction_sql, min_valid_zones
cases = json.loads(${JSON.stringify(JSON.stringify(MIN_CASES))})
print(json.dumps({"sql": [render_zone_fraction_sql(${LO}, ${HI}), render_zone_fraction_sql(19.5, 25.0, 1800.0), render_zone_fraction_sql(${LO}, ${HI}, 3600.0, 20, 0.3)],
  "min": [min_valid_zones(n, s) for n, s in cases], "all": [render_zone_fraction_sql(${LO}, ${HI}, 3600.0, n, s) for n, s in cases]}))`], { encoding: "utf8" }));
  assert.equal(SA.renderZoneFraction({ lo: LO, hi: HI }), want.sql[0]);
  assert.equal(SA.renderZoneFraction({ lo: 19.5, hi: 25, maxGapSeconds: 1800 }), want.sql[1]);
  assert.equal(SA.renderZoneFraction({ lo: LO, hi: HI, nZones: 20, minValidShare: 0.3 }), want.sql[2]);
  assert.deepEqual(MIN_CASES.map(([n, s]) => SA.minValidZones(n, s)), want.min, "ceil(share * n) with the float guard, at least 1, same as Python");
  assert.deepEqual(MIN_CASES.map(([n, s]) => SA.renderZoneFraction({ lo: LO, hi: HI, nZones: n, minValidShare: s })), want.all);
  assert.match(SA.renderZoneFraction({ lo: LO, hi: HI, nZones: 20 }), /COUNT\(v\.zone_key\) < 10 THEN NULL/, "default share 0.5");
  assert.equal(SA.minValidZones(10, 0.3), 3, "0.3 * 10 is 3.0000000000000004: not 4");
  assert.throws(() => SA.renderZoneFraction({ lo: 25, hi: 20 }), /lo must not be above hi/);
  assert.throws(() => SA.renderZoneFraction({ lo: NaN, hi: 20 }), /finite/);
  for (const bad of [-0.1, 1.1, NaN]) assert.throws(() => SA.minValidZones(10, bad), /min_valid_share/);
});

/** A scripted pg client: records statements, answers the ones the engine needs. */
function scriptedClient(script = {}) {
  const log = [];
  return { log, async query(sql, params = []) {
    const s = String(sql);
    log.push({ sql: s, params });
    if (s.includes("to_regprocedure")) return { rows: [{ fn: "fdd.core_migration_status()", conf: "openfdd.config", meta: "fdd.schema_meta", point: "fdd.point", cfg: "fdd.rule_config" }] };
    if (s.includes("fdd.core_migration_status()")) return { rows: [{ schema_version: ts.SCHEMA_VERSION, core_version: ts.CORE_VERSION, point_legacy: 0, point_modern: 0, config_legacy: 0, config_modern: 0, shape: "empty" }] };
    if (s.includes("to_regclass('openfdd.config')")) return { rows: [{ r: "openfdd.config" }] };
    if (s.includes("FROM openfdd.config WHERE key = 'schema_version'")) return { rows: [{ value: ts.SCHEMA_VERSION }] };
    for (const [needle, res] of Object.entries(script)) if (s.includes(needle)) return typeof res === "function" ? res(params) : res;
    return { rows: [], rowCount: 0 };
  } };
}

test("timescale engine: zoneSatisfiedFraction loads the two session tables, runs the shared SQL, drops them", async () => {
  const sqlOut = SA.renderZoneFraction({ lo: LO, hi: HI, maxGapSeconds: 3600 });
  const client = scriptedClient({ "LEFT JOIN valid v": { rows: [
    { t_ms: "1000", n_valid: "2", n_satisfied: "1", zone_satisfied_fraction: "0.5" },
    { t_ms: "2000", n_valid: "0", n_satisfied: null, zone_satisfied_fraction: null }] } });
  const eng = await engines.createEngine({ kind: "timescale", pack: { rules: {}, contract: { history: [] } }, client });
  const rows = await eng.zoneSatisfiedFraction({ samples: [{ zone_key: "a", ts_ms: 1000, value: 22 }, { zone_key: "b", ts_ms: 1000, value: 30 }],
    grid: [1000, 2000], lo: LO, hi: HI, maxGapSeconds: 3600 });
  assert.deepEqual(rows, [{ t_ms: 1000, n_valid: 2, n_satisfied: 1, zone_satisfied_fraction: 0.5 },
    { t_ms: 2000, n_valid: 0, n_satisfied: 0, zone_satisfied_fraction: null }]);
  const sqls = client.log.map((x) => x.sql);
  assert.ok(sqls.includes(sqlOut), "the rendered shared query ran as is");
  assert.ok(sqls.some((x) => /^CREATE TEMP TABLE zsf_sample/.test(x)) && sqls.some((x) => /^CREATE TEMP TABLE zsf_grid/.test(x)));
  assert.equal(sqls.filter((x) => /DROP TABLE IF EXISTS pg_temp\.zsf_/.test(x)).length, 4, "dropped before creating and again after");
  const ins = client.log.find((x) => x.sql.startsWith("INSERT INTO zsf_sample"));
  assert.deepEqual(ins.params, [["a", "b"], [1000, 1000], [22, 30]]);
  assert.deepEqual(client.log.find((x) => x.sql.startsWith("INSERT INTO zsf_grid")).params, [[1000, 2000]]);
});

test("timescale engine: zoneFraction updates only the rows whose fraction is known", async () => {
  const t1 = new Date("2026-11-05T00:00:00Z"), t2 = new Date("2026-11-05T00:05:00Z");
  const client = scriptedClient({
    "FROM pg_temp.history WHERE equipment_id": {
      rows: [{ ts_key: t1.toISOString(), timestamp_utc: t1 }, { ts_key: t2.toISOString(), timestamp_utc: t2 }],
    },
    "UPDATE pg_temp.history": { rows: [], rowCount: 1 },
  });
  const eng = await engines.createEngine({ kind: "timescale", pack: { rules: {}, contract: { history: [] } }, client });
  const n = await eng.zoneFraction("AHU-1", (ms) => (ms === t1.getTime() ? 0.25 : null));
  assert.equal(n, 1);
  const upd = client.log.find((x) => x.sql.includes("UPDATE pg_temp.history"));
  assert.match(upd.sql, /timestamp_utc::text = v\.ts_key/);
  assert.deepEqual(upd.params, ["AHU-1", [t1.toISOString()], [0.25]]);
  assert.equal(await eng.zoneFraction("AHU-1", () => null), 0, "nothing known: no update at all");
  assert.equal(client.log.filter((x) => x.sql.includes("UPDATE pg_temp.history")).length, 1);
});

test("timescale engine: occupancy joins history on timestamp_utc::text keys", async () => {
  const tSub = new Date("2026-12-01T00:00:00.123Z");
  const tKey = "2026-12-01 00:00:00.123456+00";
  const client = scriptedClient({
    "FROM pg_temp.history WHERE equipment_id": {
      rows: [{ ts_key: tKey, timestamp_utc: tSub }],
    },
    "UPDATE pg_temp.history": { rows: [], rowCount: 1 },
  });
  const eng = await engines.createEngine({ kind: "timescale", pack: { rules: {}, contract: { history: [] } }, client });
  assert.equal(await eng.occupancy("EQ-1", () => true), 1);
  const upd = client.log.find((x) => x.sql.includes("UPDATE pg_temp.history"));
  assert.deepEqual(upd.params[1], [tKey]);
});

test("duckdb engine: zoneSatisfiedFraction gives the rows of the SQL (band edges inclusive, gap expiry, unknown = null)", { skip: unavailable || false }, async () => {
  const pack = JSON.parse((await import("node:fs")).readFileSync(new URL("../rules/pack-postgres.json", import.meta.url), "utf8"));
  const eng = await engines.createEngine({ kind: "duckdb", pack });
  try {
    const T0 = FROM;
    const rows = await eng.zoneSatisfiedFraction({
      samples: [{ zone_key: "z1", ts_ms: T0, value: LO }, { zone_key: "z2", ts_ms: T0, value: HI }, { zone_key: "z3", ts_ms: T0, value: HI + 1e-6 },
        { zone_key: "z1", ts_ms: T0 + 3600e3 + 300e3, value: 22 }],
      grid: [T0, T0 + 3600e3, T0 + 3600e3 + 1, T0 + 3600e3 + 300e3], lo: LO, hi: HI, maxGapSeconds: 3600 });
    assert.deepEqual(rows.map((r) => [r.n_valid, r.n_satisfied, r.zone_satisfied_fraction]),
      [[3, 2, 2 / 3], [3, 2, 2 / 3], [0, 0, null], [1, 1, 1]]);
    assert.deepEqual(await eng.zoneSatisfiedFraction({ samples: [], grid: [T0], lo: LO, hi: HI, maxGapSeconds: 3600 }),
      [{ t_ms: T0, n_valid: 0, n_satisfied: 0, zone_satisfied_fraction: null }]);
    // min valid: 10 zones served, 1 reports = unknown at share 0.5 (needs 5), known at share 0 (the old behaviour)
    const one = { samples: [{ zone_key: "z1", ts_ms: T0, value: 22 }], grid: [T0], lo: LO, hi: HI, maxGapSeconds: 3600, nZones: 10 };
    assert.deepEqual((await eng.zoneSatisfiedFraction(one)).map((r) => [r.n_valid, r.zone_satisfied_fraction]), [[1, null]]);
    assert.deepEqual((await eng.zoneSatisfiedFraction({ ...one, minValidShare: 0 })).map((r) => [r.n_valid, r.zone_satisfied_fraction]), [[1, 1]]);
    const five = { ...one, samples: [1, 2, 3, 4, 5].map((i) => ({ zone_key: `z${i}`, ts_ms: T0, value: i === 1 ? 30 : 22 })) };
    assert.deepEqual((await eng.zoneSatisfiedFraction(five)).map((r) => [r.n_valid, r.zone_satisfied_fraction]), [[5, 0.8]], "exactly ceil(0.5 * 10) decides");
    assert.deepEqual((await eng.zoneSatisfiedFraction({ ...five, samples: five.samples.slice(0, 4) })).map((r) => r.zone_satisfied_fraction), [null], "one below");
  } finally { await eng.close(); await engines.releaseDuckDb(); }
});

/** Ten VAVs on one AHU; only VAV-1 has history. */
async function tenZoneSite() {
  const ids = Array.from({ length: 10 }, (_, i) => `VAV-${i + 1}`);
  const model = await modelOf([...ids.map((id) => equip(id, "equip,vav", "site-a", { airRef: "AHU-1" })), equip("AHU-1", "equip,ahu")], ids.map((id) => zoneT(id, "°C")));
  return { model, http: fakeHistory((u) => (u === "u-VAV-1" ? 22 : null)) };
}

test("pre-pass: 1 of 10 zones reporting is unknown (no value, a reason, drop counts); share 0 restores the old answer", { skip: unavailable || false }, async () => {
  const pack = JSON.parse((await import("node:fs")).readFileSync(new URL("../rules/pack-postgres.json", import.meta.url), "utf8"));
  const eng = await engines.createEngine({ kind: "duckdb", pack });
  try {
    const { model, http } = await tenZoneSite();
    const z = await fdd.siteZoneFraction(base({ http, engine: eng, model }));
    assert.equal(z.available, false);
    assert.match(z.reason, /fewer than 5 of the site's 10 VAV zones reported/);
    assert.deepEqual([z.scopes.site.served, z.scopes.site.needed, z.scopes.site.steps, z.scopes.site.dropped], [10, 5, 24, 24], "every step had a valid zone but too few");
    assert.equal(z.pick(model.equips.find((e) => e.attrs.id === "AHU-1")).at, undefined, "the AHU is not given a 0 or 100");
    const old = await fdd.siteZoneFraction(base({ http, engine: eng, model, minValidShare: 0 }));
    assert.equal(old.available, true);
    assert.equal(old.pick(model.equips.find((e) => e.attrs.id === "AHU-1")).at(FROM + 3600e3), 1, "one reporting zone, in band: the old 100%");
    assert.equal(old.scopes.site.dropped, 0);
  } finally { await eng.close(); await engines.releaseDuckDb(); }
});

test("pre-pass: the engine is told the zones served and the share; the share is part of the cache key", async () => {
  const { model, http } = await tenZoneSite();
  const eng = fakeEngine(({ grid }) => asRows(grid, () => 0.5));
  const a = await fdd.siteZoneFraction(base({ http, engine: eng, model }));
  assert.deepEqual(eng.calls.map((c) => [c.nZones, c.minValidShare]), [[10, 0.5], [10, 0.5]], "the site series, then AHU-1: both serve all 10");
  const b = await fdd.siteZoneFraction(base({ http, engine: eng, model, minValidShare: 0.25 }));
  assert.notEqual(a, b);
  assert.equal(eng.calls[2].minValidShare, 0.25);
});

// ---- the real SCHED-MOTOR-OFFHRS rule through runFdd (fake NF, fake engine; no DuckDB needed) ---------------------------------
test("runFdd + SCHED-MOTOR-OFFHRS: the AHU's own zones as PERCENT in its history, an AHU with no served zones skipped with a reason", async () => {
  const fs = require("node:fs");
  const full = JSON.parse(fs.readFileSync(fileURLToPath(new URL("../rules/pack-postgres.json", import.meta.url)), "utf8"));
  const pack = { ...full, rules: { "SCHED-MOTOR-OFFHRS": full.rules["SCHED-MOTOR-OFFHRS"] } };
  const NOW = Date.parse("2026-11-08T03:02:00Z");
  const rec = (uuid, type, attrs) => ({ uuid, name: attrs.id || attrs.dis || uuid, pointType: type, layer: type === "POINT" ? "default" : "model", attrs });
  const fan = (e) => rec(`u-fan-${e}`, "POINT", { siteRef: "site-a", equipRef: e, dis: `${e} fan status`, markers: "point,his,discharge,fan,run,sensor", class: "discharge-run-sensor" });
  const equips = [rec("s", "SITE", { id: "site-a", markers: "site" }),
    rec("a1", "EQUIPMENT", { id: "AHU-1", siteRef: "site-a", markers: "equip,ahu" }), rec("a2", "EQUIPMENT", { id: "AHU-2", siteRef: "site-a", markers: "equip,ahu" }),
    rec("v1", "EQUIPMENT", { id: "VAV-1", siteRef: "site-a", markers: "equip,vav", airRef: "@AHU-1" })];
  const points = [fan("AHU-1"), fan("AHU-2"), zoneT("VAV-1", "°C")];
  const http = {
    async post(p, body) {
      if (p === "/api/v1/point/query") return { data: { points: body.layer === "model" ? equips : points } };
      return { data: { success: true } };
    },
    async get(p) {
      const uuids = [...p.matchAll(/uuids=([^&]+)/g)].map((m) => decodeURIComponent(m[1]));
      const values = [];
      for (let t = NOW - 24 * 3600e3; t < NOW; t += STEP * 1e3) values.push({ ts: new Date(t).toISOString(), double: uuids[0] === "u-VAV-1" ? 22 : 1 });
      return { data: { data: uuids.map((uuid) => ({ uuid, values })) } };
    },
  };
  const loaded = {};
  const createEngine = async () => ({
    kind: "duckdb",
    async zoneSatisfiedFraction({ samples, grid }) { return grid.map((t) => ({ t_ms: t, n_valid: 1, n_satisfied: 1, zone_satisfied_fraction: 0.75 })); },
    async load(input) { for (const id of new Set(input.history.map((r) => r.equipment_id))) loaded[id] = input.history.filter((r) => r.equipment_id === id); return input.history.length; },
    async query() { return []; },
    async close() {},
  });
  const logs = [];
  const summary = await fdd.runFdd({ sdk: { http, logEvent: (m) => logs.push(m) }, config: { engine: "duckdb" }, pack, createEngine, now: NOW });
  const mine = loaded["AHU-1"] || [];
  assert.ok(mine.length, logs.join("\n"));
  const vals = [...new Set(mine.map((r) => r.zone_satisfied_fraction))];
  assert.deepEqual(vals, [75], "a 0-1 fraction goes to the history as PERCENT 0-100");
  assert.equal(loaded["AHU-2"], undefined, "no zone feeds AHU-2: never given a value");
  assert.match(logs.join("\n"), /AHU-2.*zone_satisfied_fraction unavailable: no VAV zone with a zone air temperature is fed by this AHU/s);
  assert.equal(summary.zone_fraction["site-a"].available, true);
});

test("runFdd + SCHED-MOTOR-OFFHRS: 1 of 10 zones reporting is unknown, so the rule is not assessed (no fault, skipped with a reason); zoneMinValidShare 0 restores the old value", async () => {
  const fs = require("node:fs");
  const full = JSON.parse(fs.readFileSync(fileURLToPath(new URL("../rules/pack-postgres.json", import.meta.url)), "utf8"));
  const pack = { ...full, rules: { "SCHED-MOTOR-OFFHRS": full.rules["SCHED-MOTOR-OFFHRS"] } };
  const NOW = Date.parse("2026-11-08T03:02:00Z");
  const rec = (uuid, type, attrs) => ({ uuid, name: attrs.id || attrs.dis || uuid, pointType: type, layer: type === "POINT" ? "default" : "model", attrs });
  const ids = Array.from({ length: 10 }, (_, i) => `VAV-${i + 1}`);
  const equips = [rec("s", "SITE", { id: "site-a", markers: "site" }), rec("a1", "EQUIPMENT", { id: "AHU-1", siteRef: "site-a", markers: "equip,ahu" }),
    ...ids.map((id) => rec(`v-${id}`, "EQUIPMENT", { id, siteRef: "site-a", markers: "equip,vav", airRef: "@AHU-1" }))];
  const points = [rec("u-fan", "POINT", { siteRef: "site-a", equipRef: "AHU-1", dis: "AHU-1 fan status", markers: "point,his,discharge,fan,run,sensor", class: "discharge-run-sensor" }),
    ...ids.map((id) => zoneT(id, "°C"))];
  const http = {
    async post(p, body) { return p === "/api/v1/point/query" ? { data: { points: body.layer === "model" ? equips : points } } : { data: { success: true } }; },
    async get(p) {
      const uuids = [...p.matchAll(/uuids=([^&]+)/g)].map((m) => decodeURIComponent(m[1]));
      const values = [];
      for (let t = NOW - 24 * 3600e3; t < NOW; t += STEP * 1e3) values.push({ ts: new Date(t).toISOString(), double: uuids[0] === "u-VAV-1" ? 22 : 1 });
      return { data: { data: uuids.map((uuid) => ({ uuid, values: uuid.startsWith("u-VAV") && uuid !== "u-VAV-1" ? [] : values })) } };
    },
  };
  const run = async (config) => {
    const loaded = {}, asked = [];
    const createEngine = async () => ({
      kind: "duckdb",
      // the SQL's rule, in JS: NULL below ceil(share * nZones) valid zones
      async zoneSatisfiedFraction({ samples, grid, nZones, minValidShare }) {
        asked.push([nZones, minValidShare]);
        const n = new Set(samples.map((x) => x.zone_key)).size, need = SA.minValidZones(nZones, minValidShare);
        return grid.map((t) => ({ t_ms: t, n_valid: n, n_satisfied: n, zone_satisfied_fraction: n < need || n === 0 ? null : 1 }));
      },
      async load(input) { for (const id of new Set(input.history.map((r) => r.equipment_id))) loaded[id] = input.history.filter((r) => r.equipment_id === id); return input.history.length; },
      async query() { return []; },
      async close() {},
    });
    const logs = [];
    const summary = await fdd.runFdd({ sdk: { http, logEvent: (m) => logs.push(m) }, config: { engine: "duckdb", ...config }, pack, createEngine, now: NOW });
    return { loaded, asked, logs, summary };
  };
  const dflt = await run({});
  assert.equal(dflt.loaded["AHU-1"], undefined, "the AHU is not given a value decided by one zone");
  assert.deepEqual(dflt.asked[0], [10, 0.5]);
  assert.equal(dflt.summary.zone_fraction["site-a"].available, false);
  assert.match(dflt.summary.zone_fraction["site-a"].reason, /fewer than 5 of the site's 10 VAV zones reported/);
  const sc = dflt.summary.zone_fraction["site-a"].scopes.site;
  assert.ok(sc.steps > 0 && sc.dropped > 0, "the run summary counts the steps dropped as insufficient");
  const old = await run({ zoneMinValidShare: "0" });
  assert.deepEqual([...new Set((old.loaded["AHU-1"] || []).map((r) => r.zone_satisfied_fraction))], [100], "share 0: one reporting zone decides, as before");
  assert.match(old.logs.join("\n"), /min valid share 0: site 0\/\d+ time steps unknown, needs 1 of 10 zones/);
  await assert.rejects(run({ zoneMinValidShare: 1.5 }), /zoneMinValidShare/);
});

test("runFdd + SCHED-MOTOR-OFFHRS on a chiller: it gets the site-wide zone fraction (not an AHU's), and the site reason when the site series is below the min valid share", async () => {
  const fs = require("node:fs");
  const full = JSON.parse(fs.readFileSync(fileURLToPath(new URL("../rules/pack-postgres.json", import.meta.url)), "utf8"));
  const pack = { ...full, rules: { "SCHED-MOTOR-OFFHRS": full.rules["SCHED-MOTOR-OFFHRS"] } };
  const NOW = Date.parse("2026-11-08T03:02:00Z");
  const rec = (uuid, type, attrs) => ({ uuid, name: attrs.id || attrs.dis || uuid, pointType: type, layer: type === "POINT" ? "default" : "model", attrs });
  const status = (uuid, e, markers) => rec(uuid, "POINT", { siteRef: "site-a", equipRef: e, dis: `${e} status`, markers });
  const vavs = ["VAV-1", "VAV-2", "VAV-3", "VAV-4"];
  const equips = [rec("s", "SITE", { id: "site-a", markers: "site" }),
    rec("a1", "EQUIPMENT", { id: "AHU-1", siteRef: "site-a", markers: "equip,ahu" }), rec("a2", "EQUIPMENT", { id: "AHU-2", siteRef: "site-a", markers: "equip,ahu" }),
    rec("c1", "EQUIPMENT", { id: "CH-1", siteRef: "site-a", markers: "equip,chiller" }),
    ...vavs.map((id, i) => rec(`v-${id}`, "EQUIPMENT", { id, siteRef: "site-a", markers: "equip,vav", airRef: i < 2 ? "@AHU-1" : "@AHU-2" }))];
  const points = [status("u-fan-AHU-1", "AHU-1", "point,his,discharge,fan,run,sensor"), status("u-fan-AHU-2", "AHU-2", "point,his,discharge,fan,run,sensor"),
    status("u-ch-run", "CH-1", "point,his,chiller,run,sensor"), ...vavs.map((id) => zoneT(id, "°C"))];
  const http = {
    async post(p, body) { return p === "/api/v1/point/query" ? { data: { points: body.layer === "model" ? equips : points } } : { data: { success: true } }; },
    async get(p) {
      const uuids = [...p.matchAll(/uuids=([^&]+)/g)].map((m) => decodeURIComponent(m[1]));
      const values = [];
      for (let t = NOW - 24 * 3600e3; t < NOW; t += STEP * 1e3) values.push({ ts: new Date(t).toISOString(), double: uuids[0].startsWith("u-VAV") ? 22 : 1 });
      return { data: { data: uuids.map((uuid) => ({ uuid, values })) } };
    },
  };
  // 4 VAV zones: 2 fed by AHU-1, 2 by AHU-2. The engine double answers by the zones served: the site scope (4) and an AHU scope (2).
  const run = async (siteValue) => {
    const loaded = {}, asked = [];
    const createEngine = async () => ({
      kind: "duckdb",
      async zoneSatisfiedFraction({ grid, nZones }) {
        asked.push(nZones);
        // the site series is null (2 zones valid, below the needed count) or 0.75; every AHU scope is 0.25
        const v = nZones === 4 ? siteValue : 0.25;
        return grid.map((t) => ({ t_ms: t, n_valid: 2, n_satisfied: 1, zone_satisfied_fraction: v }));
      },
      async load(input) { for (const id of new Set(input.history.map((r) => r.equipment_id))) loaded[id] = input.history.filter((r) => r.equipment_id === id); return input.history.length; },
      async query() { return []; },
      async close() {},
    });
    const logs = [];
    const summary = await fdd.runFdd({ sdk: { http, logEvent: (m) => logs.push(m) }, config: { engine: "duckdb" }, pack, createEngine, now: NOW });
    return { loaded, asked, logs: logs.join("\n"), summary };
  };
  const ok = await run(0.75);
  assert.ok(ok.asked.includes(4) && ok.asked.includes(2), "a site scope (4 zones) and one scope per feeding AHU (2 zones)");
  assert.deepEqual([...new Set((ok.loaded["CH-1"] || []).map((r) => r.zone_satisfied_fraction))], [75], ok.logs + "\nthe chiller is judged on the site-wide series, PERCENT 0-100");
  assert.deepEqual([...new Set((ok.loaded["AHU-1"] || []).map((r) => r.zone_satisfied_fraction))], [25], "an AHU keeps its own zones' series");

  const low = await run(null);
  assert.equal(low.loaded["CH-1"], undefined, "no site series: the chiller is never given a value");
  assert.deepEqual([...new Set((low.loaded["AHU-1"] || []).map((r) => r.zone_satisfied_fraction))], [25], "an AHU whose own zones report is still judged");
  assert.equal(low.summary.zone_fraction["site-a"].available, true);
  assert.match(low.logs, /CH-1.*zone_satisfied_fraction unavailable: fewer than 2 of the site's 4 VAV zones reported in every time step \(zoneMinValidShare 0\.5\)/s);
});
