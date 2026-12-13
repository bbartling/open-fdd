// #2008 Option A: a required role NULL on every row of an equipment is the run-proof skip shape
// (fault_hours NULL, covered_hours 0, empty timeline). Occupancy on VAV-1 is the same skip.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { createEngine } = require("../hooks/lib/engines.js");
const PACK = JSON.parse(readFileSync(new URL("../rules/pack-postgres.json", import.meta.url), "utf8"));
const START = Date.UTC(2026, 0, 1);

function input(cols) {
  const names = Object.keys(cols);
  const history = [];
  for (let m = 0; m <= 360; m += 5) {
    const row = { equipment_id: "ahu-1", ts: START + m * 60_000 };
    for (const [name, value] of Object.entries(cols)) row[name] = typeof value === "function" ? value(m) : value;
    history.push(row);
  }
  return {
    historyColumns: names.map((name) => ({ name, type: "double" })),
    history, weather: [], sensorHistory: [],
  };
}

test("every skip_equipment timeline filters that equipment out of the chart", () => {
  for (const [rid, r] of Object.entries(PACK.rules)) {
    if (!r.timeline_sql || !/\bskip_equipment\b/.test(r.sql)) continue;
    assert.match(r.timeline_sql, /NOT IN \(SELECT sk\.equipment_id FROM skip sk WHERE sk\.skip_equipment = 1\)/, rid);
  }
});

async function run(rule, cols) {
  const eng = await createEngine({ kind: "duckdb", pack: PACK });
  try {
    await eng.load(input(cols));
    const [row] = await eng.query(rule);
    const tl = await eng.timeline(rule);
    return { row, tl };
  } finally {
    await eng.close();
  }
}

function assertSkip(got, label) {
  assert.equal(got.row.fault_hours, null, label);
  assert.equal(got.row.covered_hours, 0, label);
  assert.equal(got.tl.length, 0, `${label}: timeline must be empty`);
}

test("VAV-1: no occupancy source is the skip shape; occupied out of band is assessed", async () => {
  const skip = await run("VAV-1", { zone_air_temperature: 30, occupancy_status: null });
  assertSkip(skip, "VAV-1 no occupancy");
  const ok = await run("VAV-1", { zone_air_temperature: 30, occupancy_status: 1 });
  assert.ok(ok.row.fault_hours > 0, ok.row);
  assert.ok(ok.tl.length > 0);
});

test("FC14: all-null coil temperatures are the skip shape", async () => {
  const skip = await run("FC14", {
    operating_status: 1, supply_fan_operating_status: 1, supply_fan_command: 1,
    cooling_valve_position_command: 0, outdoor_air_intake_damper_position_command: 50,
    heating_valve_position_command: 50, cooling_coil_inlet_air_temperature: null,
    cooling_coil_outlet_air_temperature: null,
  });
  assertSkip(skip, "FC14 all-null coil temps");
});

test("ECON-4 and OA-1: an all-null required temperature is the skip shape", async () => {
  const base = {
    operating_status: 1, supply_fan_operating_status: 1, supply_fan_command: 1,
    mixed_air_temperature: 20, return_air_temperature: 22, outdoor_air_intake_temperature: 10,
    outdoor_air_intake_damper_position_command: 50,
  };
  for (const rule of ["ECON-4", "OA-1"]) {
    const skip = await run(rule, { ...base, mixed_air_temperature: null });
    assertSkip(skip, `${rule} all-null mixed air`);
    const ok = await run(rule, base);
    assert.equal(typeof ok.row.fault_hours, "number", rule);
    assert.ok(ok.row.covered_hours > 0, rule);
    assert.ok(ok.tl.length > 0, rule);
  }
});

test("TRIM-1: all-null request count is the skip shape", async () => {
  const skip = await run("TRIM-1", {
    operating_status: 1, supply_fan_operating_status: 1, supply_fan_command: 1,
    discharge_air_static_pressure: 600, discharge_air_static_pressure_reset_request_count: null,
  });
  assertSkip(skip, "TRIM-1 all-null request count");
});

test("VAV-REHEAT-LEAK: all-null airflow is skip; bound zero flow is assessed", async () => {
  const base = {
    operating_status: 1, supply_fan_operating_status: 1, supply_fan_command: 1,
    terminal_unit_heating_valve_position_command: 0, terminal_unit_inlet_air_temperature: 13,
    terminal_unit_discharge_air_temperature: 17,
  };
  const skip = await run("VAV-REHEAT-LEAK", { ...base, discharge_air_volume_flow_rate: null });
  assertSkip(skip, "VAV-REHEAT-LEAK all-null airflow");
  const zero = await run("VAV-REHEAT-LEAK", { ...base, discharge_air_volume_flow_rate: 0 });
  assert.equal(zero.row.fault_hours, 0);
  assert.ok(zero.row.covered_hours > 0, zero.row);
  assert.ok(zero.tl.length > 0);
});
