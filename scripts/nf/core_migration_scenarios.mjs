// Runs the four core.sql migration scenarios on PGlite (real Postgres). Exit 1 on failure.
//   node scripts/nf/core_migration_scenarios.mjs
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import assert from "node:assert/strict";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const require = createRequire(path.join(root, "nf-app", "package.json"));
const ts = require("./hooks/lib/timescale.js");
const { PGlite } = await import(pathToFileURL(require.resolve("@electric-sql/pglite")).href);
const coreSql = readFileSync(path.join(root, "sql/fdd/schema/core.sql"), "utf8");

function num(v) {
  return v == null ? null : Number(v);
}

async function statusOf(db) {
  const { rows } = await db.query("SELECT * FROM fdd.core_migration_status()");
  return rows[0];
}

async function pointsOf(db) {
  const { rows } = await db.query("SELECT point_key, role, si_scale FROM fdd.point ORDER BY point_key");
  return rows.map((r) => ({ point_key: r.point_key, role: r.role, si_scale: num(r.si_scale) }));
}

async function paramsOf(db) {
  const { rows } = await db.query("SELECT parameters FROM fdd.rule_config ORDER BY rule_id");
  return rows.map((r) => (typeof r.parameters === "string" ? JSON.parse(r.parameters) : r.parameters));
}

async function fresh() {
  const db = new PGlite();
  await db.exec(coreSql);
  await db.exec(`
    CREATE SCHEMA IF NOT EXISTS openfdd;
    CREATE TABLE IF NOT EXISTS openfdd.config (key text PRIMARY KEY, value jsonb NOT NULL);
    INSERT INTO openfdd.config (key, value) VALUES ('schema_version', to_jsonb(6))
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  `);
  return db;
}

async function clearMeta(db) {
  await db.exec("DELETE FROM fdd.schema_meta");
  await db.exec("DELETE FROM fdd.point");
  await db.exec("DELETE FROM fdd.rule_config");
}

const failures = [];
async function scenario(name, fn) {
  try {
    await fn();
    console.log("ok", name);
  } catch (e) {
    failures.push(name + ": " + (e && e.stack || e));
    console.error("FAIL", name);
    console.error(e);
  }
}

await scenario("empty then second run", async () => {
  const db = await fresh();
  try {
    const first = await statusOf(db);
    assert.equal(num(first.core_version), 5);
    assert.equal(first.shape, "empty");
    assert.equal(num(first.schema_version), 6);
    const read = await ts.coreMigrationStatus(db);
    assert.equal(read.shape, "empty");
    assert.equal(read.core_version, 5);
    await db.exec(coreSql);
    assert.equal(num((await statusOf(db)).core_version), 5);
  } finally { await db.close(); }
});

await scenario("legacy once, then a second run", async () => {
  const db = await fresh();
  try {
    await clearMeta(db);
    await db.exec("UPDATE openfdd.config SET value = to_jsonb(4) WHERE key = 'schema_version'");
    await db.exec(`
      INSERT INTO fdd.point (site_id, point_key, role, si_scale) VALUES
        ('s', 'valve', 'clg_valve_pct', 1),
        ('s', 'damper', 'oa_damper_pct', 0.01),
        ('s', 'fan', 'fan_cmd', 1);
      INSERT INTO fdd.rule_config (site_id, rule_id, scope_key, revision, parameters, created_by)
      VALUES ('s', 'ECON-1', 'site', 1, '{"econ1_damper_max": 0.05, "roles": {"sat": "x"}}'::jsonb, 'test');
    `);
    const before = await pointsOf(db);
    const seen = await statusOf(db);
    assert.equal(seen.shape, "legacy", JSON.stringify(seen));
    assert.equal(num(seen.schema_version), 4);
    assert.equal(seen.core_version, null);
    assert.deepEqual(await pointsOf(db), before);
    await db.exec(coreSql);
    assert.deepEqual(await pointsOf(db), [
      { point_key: "damper", role: "outdoor_air_intake_damper_position_command", si_scale: 1 },
      { point_key: "fan", role: "supply_fan_command", si_scale: 1 },
      { point_key: "valve", role: "cooling_valve_position_command", si_scale: 100 },
    ]);
    const params = await paramsOf(db);
    assert.equal(num(params[0].econ1_damper_max), 5);
    assert.equal(params[0].roles.discharge_air_temperature, "x");
    assert.equal(params[0].roles.sat, undefined);
    assert.equal(num((await statusOf(db)).core_version), 5);
    await db.exec(coreSql);
    assert.deepEqual(await pointsOf(db), [
      { point_key: "damper", role: "outdoor_air_intake_damper_position_command", si_scale: 1 },
      { point_key: "fan", role: "supply_fan_command", si_scale: 1 },
      { point_key: "valve", role: "cooling_valve_position_command", si_scale: 100 },
    ]);
    assert.equal(num((await paramsOf(db))[0].econ1_damper_max), 5);
  } finally { await db.close(); }
});

await scenario("schema 6 renames a legacy role and does not rescale tuning", async () => {
  const db = await fresh();
  try {
    await clearMeta(db);
    await db.exec(`
      INSERT INTO fdd.point (site_id, point_key, role, si_scale) VALUES
        ('s', 'fan', 'fan_cmd', 1);
      INSERT INTO fdd.rule_config (site_id, rule_id, scope_key, revision, parameters, created_by)
      VALUES ('s', 'ECON-1', 'site', 1, '{"econ1_damper_max": 0.05, "roles": {"sat": "x"}}'::jsonb, 'test');
    `);
    const seen = await statusOf(db);
    assert.equal(seen.shape, "legacy", JSON.stringify(seen));
    assert.equal(num(seen.schema_version), 6);
    await db.exec(coreSql);
    assert.deepEqual(await pointsOf(db), [
      { point_key: "fan", role: "supply_fan_command", si_scale: 1 },
    ]);
    const params = (await paramsOf(db))[0];
    assert.equal(num(params.econ1_damper_max), 0.05);
    assert.equal(params.roles.discharge_air_temperature, "x");
    assert.equal(params.roles.sat, undefined);
  } finally { await db.close(); }
});

await scenario("already-modern schema 6 without schema_meta", async () => {
  const db = await fresh();
  try {
    await clearMeta(db);
    await db.exec(`
      INSERT INTO fdd.point (site_id, point_key, role, unit, si_scale) VALUES
        ('s', 'valve', 'cooling_valve_position_command', 'PERCENT', 1),
        ('s', 'speed', 'supply_fan_speed_command', 'PERCENT', 100);
      INSERT INTO fdd.rule_config (site_id, rule_id, scope_key, revision, parameters, created_by)
      VALUES ('s', 'ECON-1', 'site', 1, '{"econ1_damper_max": 5, "confirm_min": 15}'::jsonb, 'test');
    `);
    const seen = await statusOf(db);
    assert.equal(seen.shape, "modern", JSON.stringify(seen));
    assert.equal(num(seen.schema_version), 6);
    assert.equal(seen.core_version, null);
    await db.exec(coreSql);
    assert.deepEqual(await pointsOf(db), [
      { point_key: "speed", role: "supply_fan_speed_command", si_scale: 100 },
      { point_key: "valve", role: "cooling_valve_position_command", si_scale: 1 },
    ]);
    assert.equal(num((await paramsOf(db))[0].econ1_damper_max), 5);
    assert.equal(num((await statusOf(db)).core_version), 5);
  } finally { await db.close(); }
});

await scenario("pre-v5 unrenamed role and a percent value above 1 stay legacy", async () => {
  const db = await fresh();
  try {
    await clearMeta(db);
    await db.exec("UPDATE openfdd.config SET value = to_jsonb(4) WHERE key = 'schema_version'");
    await db.exec(`
      INSERT INTO fdd.point (site_id, point_key, role, si_scale) VALUES
        ('s', 'sat', 'sat', 1),
        ('s', 'dat', 'discharge_air_temperature', 1),
        ('s', 'valve', 'cooling_valve_position_command', 1);
      INSERT INTO fdd.rule_config (site_id, rule_id, scope_key, revision, parameters, created_by)
      VALUES ('s', 'ECON-1', 'site', 1, '{"econ1_damper_max": 0.05, "reset_slope": 2}'::jsonb, 'test');
    `);
    const seen = await statusOf(db);
    assert.equal(seen.shape, "legacy", JSON.stringify(seen));
    assert.equal(num(seen.schema_version), 4);
    assert.equal(num(seen.point_modern), 0);
    await db.exec(coreSql);
    assert.deepEqual(await pointsOf(db), [
      { point_key: "dat", role: "discharge_air_temperature", si_scale: 1 },
      { point_key: "sat", role: "discharge_air_temperature", si_scale: 1 },
      { point_key: "valve", role: "cooling_valve_position_command", si_scale: 100 },
    ]);
    const params = (await paramsOf(db))[0];
    assert.equal(num(params.econ1_damper_max), 5);
    assert.equal(num(params.reset_slope), 2);
    await db.exec(coreSql);
    assert.equal(num((await paramsOf(db))[0].reset_slope), 2);
    assert.equal(num((await pointsOf(db)).find((row) => row.point_key === "valve").si_scale), 100);
  } finally { await db.close(); }
});

await scenario("modern schema 6 keeps a percent tuning value of 1 or below", async () => {
  const db = await fresh();
  try {
    await clearMeta(db);
    await db.exec(`
      INSERT INTO fdd.point (site_id, point_key, role, unit, si_scale) VALUES
        ('s', 'valve', 'cooling_valve_position_command', 'PERCENT', 1);
      INSERT INTO fdd.rule_config (site_id, rule_id, scope_key, revision, parameters, created_by)
      VALUES ('s', 'ECON-1', 'site', 1, '{"econ1_damper_max": 0.5, "reset_slope": 1}'::jsonb, 'test');
    `);
    const seen = await statusOf(db);
    assert.equal(seen.shape, "modern", JSON.stringify(seen));
    assert.equal(num(seen.schema_version), 6);
    assert.equal(seen.core_version, null);
    await db.exec(coreSql);
    assert.equal(num((await pointsOf(db))[0].si_scale), 1);
    const params = (await paramsOf(db))[0];
    assert.equal(num(params.econ1_damper_max), 0.5);
    assert.equal(num(params.reset_slope), 1);
    assert.equal(num((await statusOf(db)).core_version), 5);
  } finally { await db.close(); }
});

await scenario("modern percent scale keeps a small tuning value when schema_version is still 4", async () => {
  const db = await fresh();
  try {
    await clearMeta(db);
    await db.exec("UPDATE openfdd.config SET value = to_jsonb(4) WHERE key = 'schema_version'");
    await db.exec(`
      INSERT INTO fdd.point (site_id, point_key, role, unit, si_scale) VALUES
        ('s', 'speed', 'supply_fan_speed_command', 'PERCENT', 100);
      INSERT INTO fdd.rule_config (site_id, rule_id, scope_key, revision, parameters, created_by)
      VALUES ('s', 'ECON-1', 'site', 1, '{"econ1_damper_max": 0.5}'::jsonb, 'test');
    `);
    const seen = await statusOf(db);
    assert.equal(seen.shape, "modern", JSON.stringify(seen));
    assert.equal(num(seen.schema_version), 4);
    await db.exec(coreSql);
    assert.equal(num((await pointsOf(db))[0].si_scale), 100);
    assert.equal(num((await paramsOf(db))[0].econ1_damper_max), 0.5);
  } finally { await db.close(); }
});

await scenario("mixed rows are refused", async () => {
  const db = await fresh();
  try {
    await clearMeta(db);
    await db.exec(`
      INSERT INTO fdd.point (site_id, point_key, role, unit, si_scale) VALUES
        ('s', 'old', 'clg_valve_pct', NULL, 1),
        ('s', 'new', 'cooling_valve_position_command', 'PERCENT', 1);
    `);
    const seen = await statusOf(db);
    assert.equal(seen.shape, "mixed", JSON.stringify(seen));
    const before = await pointsOf(db);
    await assert.rejects(db.exec(coreSql), /mixed legacy and modern/);
    assert.deepEqual(await pointsOf(db), before);
    const meta = await db.query("SELECT count(*)::int AS n FROM fdd.schema_meta");
    assert.equal(num(meta.rows[0].n), 0);
  } finally { await db.close(); }
});

await scenario("JS helper without the function", async () => {
  const db = await fresh();
  try {
    await clearMeta(db);
    await db.exec(`
      INSERT INTO fdd.point (site_id, point_key, role, unit, si_scale)
      VALUES ('s', 'valve', 'cooling_valve_position_command', 'PERCENT', 1);
    `);
    await db.exec("DROP FUNCTION fdd.core_migration_status()");
    const got = await ts.coreMigrationStatus(db);
    assert.equal(got.shape, "modern");
    assert.equal(got.core_version, null);
    assert.equal(got.schema_version, 6);
    assert.equal(got.point_modern, 1);
    assert.equal(got.point_legacy, 0);
    assert.deepEqual(await pointsOf(db), [
      { point_key: "valve", role: "cooling_valve_position_command", si_scale: 1 },
    ]);
  } finally { await db.close(); }
});

if (failures.length) {
  console.error(failures.join("\n\n"));
  process.exit(1);
}
console.log("core migration scenarios passed");
