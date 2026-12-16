// #1949: runFdd on Timescale with one outdoor-air uuid bound to two AHUs (disposable DB only).
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createDb, dbNameFor, dropDb, guarded, newToken, OPT_IN, urlForDb } from "./disposable.mjs";

const require = createRequire(import.meta.url);
const ts = require("../../hooks/lib/timescale.js");
const hook = require("../../hooks/fdd.js");
const { createEngine } = require("../../hooks/lib/engines.js");
const pgPack = JSON.parse(readFileSync(new URL("../../rules/pack-postgres.json", import.meta.url), "utf8"));

const STEP = pgPack.poll_seconds;
const NOW = Date.parse("2026-11-09T15:02:00Z");
const SHARED = "00000000-0000-4000-8000-0000000a0101";
const WX = "00000000-0000-4000-8000-0000000a0102";
const INST = "11111111-1111-1111-1111-111111111111";

const MODEL = [
  { uuid: "s1", name: "site-a", pointType: "SITE", attrs: { id: "site-a", markers: "site" } },
  ...["AHU-1", "AHU-2", "AHU-3"].map((id, i) => ({
    uuid: `e${i}`, name: id, pointType: "EQUIPMENT", attrs: { id, siteRef: "site-a", markers: "equip,ahu" },
  })),
];
const oatRec = (equipRef) => ({
  uuid: SHARED, name: "OAT", layer: "default", pointType: "POINT",
  attrs: { siteRef: "site-a", equipRef, markers: "point,his,sensor,outside,air,temp", class: "outside-air-temp-sensor", unit: "°C", dis: `OAT ${equipRef}` },
});
const WX_REC = {
  uuid: WX, name: "web-oat", layer: "default", pointType: "POINT",
  attrs: { siteRef: "site-a", weatherStationRef: "wx-1", markers: "point,his,weather,outside,air,temp,sensor", unit: "°C", dis: "Web OAT" },
};
const DEFAULT_POINTS = [oatRec("AHU-1"), oatRec("AHU-2"), WX_REC];

function fakeHttp() {
  return {
    async post(p, body) {
      if (p !== "/api/v1/point/query") throw new Error("unexpected POST " + p);
      if (body.layer === "model") return { data: { points: MODEL, totalCount: String(MODEL.length) } };
      return { data: { points: DEFAULT_POINTS, totalCount: String(DEFAULT_POINTS.length) } };
    },
    async get() { throw new Error("timescale runFdd should not use NF history GET"); },
  };
}

const PGURL = process.env.PGURL;
const token = newToken();
const dbName = dbNameFor(token);
let admin;
let client;
let skip = "";

if (process.env[OPT_IN] !== "1") skip = `${OPT_IN}=1 is not set`;
else if (!PGURL) skip = "PGURL is not set";
else {
  try {
    admin = await ts.connect({ connectionString: PGURL });
    await createDb(admin, dbName, token);
    client = guarded(await ts.connect({ connectionString: urlForDb(PGURL, dbName) }), token);
    console.log(`# disposable database: ${dbName}`);
  } catch (e) {
    skip = `PostgreSQL unavailable (${e.code || e.message})`;
    if (admin) { try { await dropDb(admin, dbName); } catch { /* ignore */ } await admin.end(); admin = null; }
  }
}
if (skip) console.log(`# SKIPPED: ${skip}`);

after(async () => {
  if (client?.raw) await client.raw.end();
  if (admin) {
    await dropDb(admin, dbName);
    await admin.end();
  }
});

test("runFdd timescale: shared outdoor-air uuid binds two AHUs and OAT-METEO sets shared_point", { skip: !!skip }, async () => {
  assert.ok(client);
  await client.query(`
    CREATE EXTENSION IF NOT EXISTS timescaledb;
    DROP TABLE IF EXISTS public.data CASCADE;
    DROP TABLE IF EXISTS public.points CASCADE;
    DROP TABLE IF EXISTS public.instances CASCADE;
    CREATE TABLE public.instances (id uuid PRIMARY KEY, name text NOT NULL);
    CREATE TABLE public.points (id uuid PRIMARY KEY, instance_id uuid REFERENCES public.instances(id), name text NOT NULL, units text);
    CREATE TABLE public.data (point_id uuid NOT NULL, time timestamptz NOT NULL, value double precision);
    SELECT create_hypertable('public.data', 'time', chunk_time_interval => interval '1 day');
  `);
  await ts.install(client);
  const from = new Date(NOW - 24 * 3600e3).toISOString();
  const to = new Date(NOW).toISOString();
  await client.query(
    `INSERT INTO public.instances VALUES ($1::uuid, 'nf-test')
     ON CONFLICT DO NOTHING`,
    [INST],
  );
  await client.query(
    `INSERT INTO public.points (id, instance_id, name, units) VALUES
       ($1::uuid, $3::uuid, 'shared-oat', 'degC'),
       ($2::uuid, $3::uuid, 'web-oat', 'degC')
     ON CONFLICT DO NOTHING`,
    [SHARED, WX, INST],
  );
  await client.query(
    `INSERT INTO public.data (point_id, time, value)
     SELECT $1::uuid, g.t, 25::float FROM generate_series($3::timestamptz, $4::timestamptz, interval '5 minutes') g(t)
     UNION ALL
     SELECT $2::uuid, g.t, 18::float FROM generate_series($3::timestamptz, $4::timestamptz, interval '5 minutes') g(t)`,
    [SHARED, WX, from, to],
  );
  await client.query("ANALYZE public.data");

  const tsCfg = { connectionString: urlForDb(PGURL, dbName) };
  const s = await hook.runFdd({
    sdk: { http: fakeHttp(), logEvent() {} },
    config: { engine: "timescale", timescale: JSON.stringify(tsCfg), dryRun: true, windowHours: 24 },
    pack: pgPack,
    createEngine,
    now: NOW,
  });
  assert.equal(s.failure, null, JSON.stringify(s));
  const oat = s.results.filter((r) => r.rule === "OAT-METEO");
  assert.ok(oat.some((r) => r.equip === "AHU-1" && r.shared_point), JSON.stringify(oat));
  assert.ok(oat.some((r) => r.equip === "AHU-2" && r.shared_point), JSON.stringify(oat));
});
