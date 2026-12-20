// OPENFDD_TS_TEST_DISPOSABLE=1 PGURL=... node --test nf-app/timescale/test/raw-timestamp-load.test.mjs
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { assertDisposable, createDb, dbNameFor, dropDb, guarded, newToken, OPT_IN, urlForDb } from "./disposable.mjs";

const require = createRequire(import.meta.url);
const ts = require("../../hooks/lib/timescale.js");
const hook = require("../../hooks/fdd.js");
const { createEngine } = require("../../hooks/lib/engines.js");
const pack = JSON.parse(readFileSync(new URL("../../rules/pack-postgres.json", import.meta.url), "utf8"));
const seedSql = readFileSync(new URL("./seed_nf_like.sql", import.meta.url), "utf8");
const catalog = JSON.parse(readFileSync(new URL("../../static/fdd-catalog.json", import.meta.url), "utf8"));

const PGURL = process.env.PGURL;
const TOKEN = newToken();
const DBNAME = dbNameFor(TOKEN);
const PG_NET_ERRORS = new Set(["ECONNREFUSED", "ENOTFOUND", "ETIMEDOUT", "ECONNRESET", "EAI_AGAIN"]);
let admin = null;
let raw = null;
let db = null;
let skip = false;

async function teardownDisposable() {
  if (raw) {
    try { await raw.end(); } catch (_) { /* ignore */ }
    raw = null;
  }
  if (admin) {
    try { await dropDb(admin, DBNAME); } catch (_) { /* ignore */ }
    try { await admin.end(); } catch (_) { /* ignore */ }
    admin = null;
  }
  db = null;
}

if (process.env[OPT_IN] !== "1") skip = `${OPT_IN}=1 is not set`;
else if (!PGURL) skip = "PGURL is not set";
else {
  try {
    admin = await ts.connect({ connectionString: PGURL });
    await createDb(admin, DBNAME, TOKEN);
    raw = await ts.connect({ connectionString: urlForDb(PGURL, DBNAME) });
    db = guarded(raw, TOKEN);
    await assertDisposable(db, TOKEN);
    await db.query("CREATE EXTENSION IF NOT EXISTS timescaledb");
    await db.query(seedSql);
    await ts.install(db);
  } catch (e) {
    if (PG_NET_ERRORS.has(e?.code)) skip = `TimescaleDB not reachable at PGURL (${e.code || e.message})`;
    await teardownDisposable();
    if (!skip) throw e;
  }
}
if (skip) console.log(`# SKIPPED: ${skip}`);

after(async () => {
  if (!admin) return;
  if (raw) await raw.end();
  await dropDb(admin, DBNAME);
  await admin.end();
});

function scaled(r2u, units) {
  const roles = {};
  for (const [role, uuid] of Object.entries(r2u)) roles[role] = { uuid, name: role, units: units[uuid] || "" };
  const plan = hook.siPlan(roles, catalog);
  const kept = Object.fromEntries(Object.entries(r2u).filter(([r]) => !plan.skipped.has(r)));
  return { plan, args: { roleToUuid: kept, unitsByUuid: units, fractionRoles: [...plan.scaled], booleanRoles: [...plan.bool], percentRoles: [...(plan.percent || [])], raisedRoles: [...(plan.raised || [])] } };
}

async function load(args) {
  await ts.syncPoints(db, { siteId: args.siteId || "", equipId: args.equipId, rows: ts.pointRows({ pack, ...args }) });
  return ts.loadHistory(db, { pack, ...args });
}

test("enrichment updates every distinct raw timestamp (sub-ms + ms-aligned)", { skip: !!skip, timeout: 120000 }, async () => {
  const equip = "RAW-ENRICH";
  const site = "site-1";
  const tSubMs = "2026-12-01T00:00:00.123456Z";
  const tAligned = "2026-12-01T00:05:00.123Z";
  const role = "zone_air_temperature";
  const uuid = (await db.query("SELECT md5($1)::uuid AS u", [`${equip}/${role}`])).rows[0].u;
  await db.query("INSERT INTO public.points (id, instance_id, name, units) VALUES ($1::uuid, md5('instance')::uuid, $2, 'degC') ON CONFLICT DO NOTHING",
    [uuid, `${equip}/${role}`]);
  await db.query("DELETE FROM public.data WHERE point_id = $1::uuid", [uuid]);
  await db.query(
    "INSERT INTO public.data (point_id, \"time\", value) VALUES ($1::uuid, $2::timestamptz, 22), ($1::uuid, $3::timestamptz, 22)",
    [uuid, tSubMs, tAligned],
  );
  const r2u = { [role]: uuid };
  const units = { [uuid]: "degC" };
  const { args } = scaled(r2u, units);
  const from = "2026-12-01T00:00:00Z";
  const to = "2026-12-02T00:00:00Z";
  const loaded = await load({ equipId: equip, siteId: site, ...args, from, to, stepSec: pack.poll_seconds });
  assert.equal(loaded.rows, 2);
  const engine = await createEngine({ kind: "timescale", pack, client: db });
  assert.equal(await engine.occupancy(equip, () => true), 2);
  assert.equal(await engine.zoneFraction(equip, (ms) => (new Date(ms).getUTCMilliseconds() === 123 ? 0.8 : 0.6)), 2);
  const rows = (await db.query(
    `SELECT timestamp_utc::text AS t, occupancy_status, zone_satisfied_fraction
     FROM pg_temp.history WHERE equipment_id = $1 ORDER BY timestamp_utc`,
    [equip],
  )).rows;
  assert.equal(rows.length, 2);
  for (const row of rows) {
    assert.equal(row.occupancy_status, 1);
    assert.ok(row.zone_satisfied_fraction != null);
  }
});

test("loadHistory collapses duplicate same-instant samples with MAX", { skip: !!skip, timeout: 120000 }, async () => {
  const equip = "RAW-DUP";
  const site = "site-1";
  const role = "discharge_air_temperature";
  const tsIso = "2026-12-02T12:00:00.789Z";
  const uuid = (await db.query("SELECT md5($1)::uuid AS u", [`${equip}/${role}`])).rows[0].u;
  await db.query("INSERT INTO public.points (id, instance_id, name, units) VALUES ($1::uuid, md5('instance')::uuid, $2, 'degF') ON CONFLICT DO NOTHING",
    [uuid, `${equip}/${role}`]);
  await db.query("DELETE FROM public.data WHERE point_id = $1::uuid", [uuid]);
  await db.query(
    "INSERT INTO public.data (point_id, \"time\", value) VALUES ($1::uuid, $2::timestamptz, 50), ($1::uuid, $2::timestamptz, 55)",
    [uuid, tsIso],
  );
  const r2u = { [role]: uuid };
  const units = { [uuid]: "\u00b0F" };
  const { args } = scaled(r2u, units);
  const from = "2026-12-02T00:00:00Z";
  const to = "2026-12-03T00:00:00Z";
  const loaded = await load({ equipId: equip, siteId: site, ...args, from, to, stepSec: pack.poll_seconds });
  assert.equal(loaded.rows, 1);
  const h = (await db.query(
    "SELECT discharge_air_temperature FROM pg_temp.history WHERE equipment_id = $1",
    [equip],
  )).rows[0];
  const si55 = (55 - 32) * 5 / 9;
  assert.ok(Math.abs(h.discharge_air_temperature - si55) < 1e-6, `expected MAX -> ${si55}, got ${h.discharge_air_temperature}`);
});

test("loadHistory collapses duplicate same-instant sensor samples with MAX", { skip: !!skip, timeout: 120000 }, async () => {
  const equip = "RAW-SENSOR-DUP";
  const site = "site-1";
  const role = "discharge_air_temperature";
  const tsIso = "2026-12-03T08:00:00.456Z";
  const uuid = (await db.query("SELECT md5($1)::uuid AS u", [`${equip}/${role}`])).rows[0].u;
  await db.query("INSERT INTO public.points (id, instance_id, name, units) VALUES ($1::uuid, md5('instance')::uuid, $2, 'degC') ON CONFLICT DO NOTHING",
    [uuid, `${equip}/${role}`]);
  await db.query("DELETE FROM public.data WHERE point_id = $1::uuid", [uuid]);
  await db.query(
    "INSERT INTO public.data (point_id, \"time\", value) VALUES ($1::uuid, $2::timestamptz, 18), ($1::uuid, $2::timestamptz, 21)",
    [uuid, tsIso],
  );
  const r2u = {};
  const units = { [uuid]: "degC" };
  const sensorSeries = [{ uuid, role, unit: "degC" }];
  const from = "2026-12-03T00:00:00Z";
  const to = "2026-12-04T00:00:00Z";
  const loaded = await load({
    equipId: equip,
    siteId: site,
    roleToUuid: r2u,
    unitsByUuid: units,
    sensorSeries,
    from,
    to,
    stepSec: pack.poll_seconds,
    fractionRoles: [],
    booleanRoles: [],
    percentRoles: [],
    raisedRoles: [],
  });
  assert.equal(loaded.sensorRows, 1);
  const row = (await db.query(
    "SELECT value FROM pg_temp.sensor_history WHERE equipment_id = $1 AND series_id = $2",
    [equip, uuid],
  )).rows[0];
  assert.equal(row.value, 21);
});