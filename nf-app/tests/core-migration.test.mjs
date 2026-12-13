// node --test nf-app/tests/core-migration.test.mjs
// Decision table for the Timescale loader. The Postgres scenarios live in
// scripts/nf/core_migration_scenarios.mjs (PGlite) and tests/test_core_migration.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("../hooks/lib/timescale.js");

test("coreInstallAction covers current, behind, modern-without-meta, and mixed", () => {
  assert.equal(ts.coreInstallAction(6, { core_version: 5, shape: "modern" }), "none");
  assert.equal(ts.coreInstallAction(6, { core_version: 5, shape: "legacy" }), "none");
  assert.equal(ts.coreInstallAction(4, { core_version: null, shape: "legacy" }), "install");
  assert.equal(ts.coreInstallAction(6, { core_version: null, shape: "modern" }), "core");
  assert.equal(ts.coreInstallAction(6, { core_version: null, shape: "empty" }), "core");
  assert.equal(ts.coreInstallAction(6, { core_version: null, shape: "legacy" }), "core");
  assert.equal(ts.coreInstallAction(6, { core_version: null, shape: "mixed" }), "refuse");
  assert.equal(ts.coreInstallAction(3, { core_version: null, shape: "mixed" }), "refuse");
  assert.equal(ts.migrationShape({ point_legacy: 0, point_modern: 0, config_legacy: 0, config_modern: 0 }), "empty");
  assert.equal(ts.migrationShape({ point_legacy: 2, point_modern: 0, config_legacy: 0, config_modern: 0 }), "legacy");
  assert.equal(ts.migrationShape({ point_legacy: 0, point_modern: 1, config_legacy: 0, config_modern: 1 }), "modern");
  assert.equal(ts.migrationShape({ point_legacy: 1, point_modern: 1, config_legacy: 0, config_modern: 0 }), "mixed");
});

test("ensureTimescaleSchema applies core.sql for a current schema with no core_version and refuses mixed rows", async () => {
  function client(status) {
    const sql = [];
    return {
      sql,
      async query(text) {
        const s = String(text);
        sql.push(s);
        if (s.includes("to_regclass('openfdd.config') AS r")) return { rows: [{ r: "openfdd.config" }] };
        if (s.includes("WHERE key = 'schema_version'") && !s.includes("to_regprocedure")) return { rows: [{ value: 6, schema_version: 6 }] };
        if (s.includes("to_regprocedure")) {
          return { rows: [{ fn: null, conf: "openfdd.config", meta: null, point: "fdd.point", cfg: "fdd.rule_config" }] };
        }
        if (s.includes("AS point_legacy")) return { rows: [{ point_legacy: status.point_legacy, point_modern: status.point_modern }] };
        if (s.includes("AS config_legacy")) return { rows: [{ config_legacy: status.config_legacy, config_modern: status.config_modern }] };
        if (s.includes("CREATE TABLE IF NOT EXISTS fdd.point")) return { rows: [] };
        return { rows: [] };
      },
    };
  }
  const modern = client({ point_legacy: 0, point_modern: 1, config_legacy: 0, config_modern: 0 });
  const applied = await ts.ensureTimescaleSchema(modern);
  assert.equal(applied.action, "core");
  assert.equal(applied.status.shape, "modern");
  assert.ok(modern.sql.some((s) => s.includes("CREATE TABLE IF NOT EXISTS fdd.point")));
  const mixed = client({ point_legacy: 1, point_modern: 1, config_legacy: 0, config_modern: 0 });
  await assert.rejects(ts.ensureTimescaleSchema(mixed), (err) => {
    assert.equal(err.code, "22000");
    assert.match(err.message, /mixed legacy and modern/);
    return true;
  });
  assert.equal(mixed.sql.some((s) => s.includes("CREATE TABLE IF NOT EXISTS fdd.point")), false);
});
