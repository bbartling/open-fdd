// #1949: shared_point must reflect site-wide input_point when the plugin loads one equipment at a time.
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const fdd = require("../hooks/fdd.js");
const engines = require("../hooks/lib/engines.js");
const ts = require("../hooks/lib/timescale.js");
const { createEngine, releaseDuckDb } = engines;

const pgPack = JSON.parse(readFileSync(new URL("../rules/pack-postgres.json", import.meta.url), "utf8"));

let unavailable = "";
try { await import("@duckdb/node-api"); } catch (e) { unavailable = `@duckdb/node-api not loadable here: ${e.message}`; }
const duckOpts = { skip: unavailable || false };

const SHARED = "00000000-0000-4000-8000-oat-shared01";
const FROM = Date.UTC(2026, 0, 5, 0, 0, 0);
const TO = FROM + 4 * 3600e3;
const STEP = 300;

function sharedBindings(equipIds) {
  return equipIds.map((equipment_id) => ({
    equipment_id,
    role: "outdoor_air_intake_temperature",
    point_id: SHARED,
  }));
}

/** Minimal OAT-METEO input: one equip in history, site bindings for every equip. */
function oneEquipOatInput(equipId = "AHU-1", peerId = "AHU-2") {
  const grid = [];
  for (let t = FROM; t < TO; t += STEP * 1000) grid.push(t);
  const roles = {
    outdoor_air_intake_temperature: { uuid: SHARED, units: "°C" },
    weather_service_air_temperature: { uuid: SHARED, units: "°C" },
    supply_fan_operating_status: { uuid: "u-fan", units: "" },
  };
  const hist = {
    [SHARED]: new Map(grid.map((t) => [t, 25])),
    "u-fan": new Map(grid.map((t) => [t, 1])),
  };
  const built = fdd.buildInput({ equipId, siteId: "site-1", roles, hist, grid, pack: pgPack });
  return {
    ...built,
    inputPoint: sharedBindings([equipId, peerId]),
    sensorHistory: [],
    sweepSeries: [],
  };
}

after(async () => { await releaseDuckDb(); });

test("duckdb: shared_point=1 when only one equip history is loaded but input_point lists two binders", duckOpts, async () => {
  const input = oneEquipOatInput();
  const eng = await createEngine({ kind: "duckdb", pack: pgPack });
  try {
    await eng.load(input);
    const rows = await eng.query("OAT-METEO");
    assert.equal(rows.length, 1, "one row for the loaded equip");
    assert.equal(rows[0].equipment_id, "AHU-1");
    assert.equal(rows[0].subject_point_id, SHARED);
    assert.equal(Number(rows[0].shared_point), 1, "site-wide input_point must mark sharing without peer history");
  } finally {
    await eng.close();
  }
});

test("timescale loadHistory: inserts the full site input_point while history stays on one equip", async () => {
  const bindings = sharedBindings(["AHU-1", "AHU-2", "AHU-3"]);
  let inserted = null;
  const client = {
    async query(sql, params = []) {
      const s = String(sql);
      if (s.includes("INSERT INTO pg_temp.input_point")) {
        inserted = JSON.parse(params[0]);
        return { rows: [], rowCount: inserted.length };
      }
      if (s.includes("CREATE TEMP") || s.includes("CREATE INDEX") || s.includes("ANALYZE") || s.includes("DROP TABLE")) {
        return { rows: [], rowCount: 0 };
      }
      if (s.includes("INSERT INTO pg_temp.history")) return { rows: [], rowCount: 12 };
      if (s.includes("INSERT INTO pg_temp.weather")) return { rows: [], rowCount: 0 };
      return { rows: [], rowCount: 0 };
    },
  };
  const pack = pgPack;
  await ts.loadHistory(client, {
    pack,
    equipId: "AHU-1",
    siteId: "site-1",
    roleToUuid: { outdoor_air_intake_temperature: SHARED, supply_fan_operating_status: "u-fan-1" },
    unitsByUuid: { [SHARED]: "°C", "u-fan-1": "" },
    booleanRoles: ["supply_fan_operating_status"],
    from: FROM,
    to: TO,
    stepSec: STEP,
    inputPoint: bindings,
  });
  assert.deepEqual(inserted, bindings, "per-equip load must still carry every site's oat binding");
});
