// node --test nf-app/tests/fault-correlation.test.mjs
// The post-rule correlation SELECT on DuckDB: overlap links, and the misses that must stay unlinked.
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { createEngine, releaseDuckDb } = require("../hooks/lib/engines.js");
const corr = require("../hooks/lib/fault-correlation.js");

const pack = JSON.parse(readFileSync(new URL("../rules/pack-postgres.json", import.meta.url), "utf8"));
const source = readFileSync(new URL("../../sql/fdd/fault_correlation.sql", import.meta.url), "utf8");

after(async () => { await releaseDuckDb(); });

const iv = (equipment_id, rule_id, ts_start, ts_end, series_id = "", sensor_role = "") =>
  ({ equipment_id, rule_id, series_id, sensor_role, ts_start, ts_end });

test("pack ships the correlation statement and DuckDB links only the overlapping role", async () => {
  assert.equal(pack.fault_correlation_sql, source);
  const roles = [
    { rule_id: "ZONE-TEMP-SP", role: "zone_air_temperature" },
    { rule_id: "ZONE-TEMP-SP", role: "occupancy_status" },
    { rule_id: "FC1", role: "discharge_air_static_pressure" },
  ];
  const intervals = [
    iv("e1", "SV-RANGE", 0, 100, "zone-1", "zone_air_temperature"),
    iv("e1", "ZONE-TEMP-SP", 50, 150),
    iv("e1", "ZONE-TEMP-SP", 500, 600),
    iv("e1", "SV-RANGE", 50, 150, "duct-1", "discharge_air_temperature"),
    iv("e1", "FC1", 100, 200),
    iv("e1", "SV-RANGE", 0, 100, "static-1", "discharge_air_static_pressure"),
    iv("e2", "SV-RANGE", 50, 150, "zone-2", "zone_air_temperature"),
    iv("e2", "ZONE-TEMP-SP", 1000, 1100),
  ];
  const engine = await createEngine({ kind: "duckdb", pack });
  try {
    const links = await corr.correlate(engine, pack.fault_correlation_sql, intervals, roles);
    assert.deepEqual(links, [{
      equipment_id: "e1", symptom_rule_id: "ZONE-TEMP-SP", symptom_series_id: "",
      role: "zone_air_temperature", cause_rule_id: "SV-RANGE", cause_series_id: "zone-1",
      overlap_start: 50, overlap_end: 100,
    }]);
    const records = [
      { layer: "model", attrs: { ruleRef: "ZONE-TEMP-SP", sensorRef: "", fddCorrelation: "" } },
      { layer: "model", attrs: { ruleRef: "SV-RANGE", sensorRef: "zone-1", fddCorrelation: "" } },
    ];
    const dbRows = [
      { rule_id: "ZONE-TEMP-SP", subject_key: "", fault_hours: 7, diagnostics: {} },
      { rule_id: "SV-RANGE", subject_key: "zone-1", fault_hours: 1, diagnostics: {} },
    ];
    corr.applyLinks(records, dbRows, links);
    assert.equal(dbRows[0].fault_hours, 7);
    assert.equal(dbRows[1].fault_hours, 1);
    assert.equal(dbRows[1].diagnostics.correlation, undefined);
    const payload = JSON.parse(records[0].attrs.fddCorrelation);
    assert.equal(payload.kind, "secondary_symptom");
    assert.equal(payload.causes[0].rule_id, "SV-RANGE");
    assert.equal(payload.causes[0].role, "zone_air_temperature");
    assert.equal(records[1].attrs.fddCorrelation, "");
    assert.equal(dbRows[0].diagnostics.correlation.kind, "secondary_symptom");
  } finally {
    await engine.close();
  }
});

test("PostgreSQL (the Timescale statement) links the same overlap", async (t) => {
  const url = process.env.OFDD_CORRELATION_PG;
  if (!url) { t.skip("PostgreSQL is not configured (OFDD_CORRELATION_PG)"); return; }
  const { Client } = require("pg");
  const u = new URL(url);
  const config = { database: decodeURIComponent(u.pathname.replace(/^\//, "")) || "postgres" };
  if (u.username) config.user = decodeURIComponent(u.username);
  if (u.password) config.password = decodeURIComponent(u.password);
  if (u.port) config.port = Number(u.port);
  config.host = u.searchParams.get("host") || u.hostname || "/var/run/postgresql";
  const client = new Client(config);
  await client.connect();
  const engine = {
    kind: "timescale",
    async exec(sql) {
      const res = await client.query(sql);
      return res.rows || [];
    },
    async close() { await client.end(); },
  };
  try {
    const links = await corr.correlate(engine, source, [
      iv("e1", "SV-RANGE", 0, 100, "zone-1", "zone_air_temperature"),
      iv("e1", "ZONE-TEMP-SP", 50, 150),
      iv("e1", "ZONE-TEMP-SP", 500, 600),
    ], [{ rule_id: "ZONE-TEMP-SP", role: "zone_air_temperature" }]);
    assert.equal(links.length, 1);
    assert.equal(links[0].cause_rule_id, "SV-RANGE");
    assert.equal(links[0].role, "zone_air_temperature");
    assert.equal(links[0].overlap_start, 50);
    assert.equal(links[0].overlap_end, 100);
  } finally {
    await engine.close();
  }
});

test("timeline samples become half-open intervals and a zero hold is dropped", () => {
  const rows = corr.intervalsFromTimeline("ZONE-TEMP-SP", [
    { equipment_id: "e1", ts_epoch: 10, confirmed: 1, held_seconds: 300 },
    { equipment_id: "e1", ts_epoch: 310, confirmed: 0, held_seconds: 300 },
    { equipment_id: "e1", ts_epoch: 610, confirmed: 1, held_seconds: 0 },
    { equipment_id: "other", ts_epoch: 10, confirmed: 1, held_seconds: 300 },
  ], "e1");
  assert.deepEqual(rows, [{
    equipment_id: "e1", rule_id: "ZONE-TEMP-SP", series_id: "", sensor_role: "", ts_start: 10, ts_end: 310,
  }]);
});
