// node --test nf-app/tests/schema-probe.test.mjs
// 5.0.13 (#1585): the NF-side read-only schema probe (hooks/schema.js): {ok, installed, required, core_ok} only,
// inside BEGIN TRANSACTION READ ONLY ... ROLLBACK, no connection detail in the answer or the log.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const schema = require("../hooks/schema.js");
const ts = require("../hooks/lib/timescale.js");
const eb = require("../hooks/lib/engine-build.js");
const loaded = () => ({ ok: true, reason: "" });
const handle = (opts) => schema.handle({ loadDuckdb: loaded, ...opts });
const fields = (config) => eb.statusFields(loaded, config);

/** A pg-client stand-in that records every statement. `version` = the stored schema_version (null = no table). */
function coreStatus(version, shape = null) {
  if (version == null) {
    return { schema_version: null, core_version: null, point_legacy: 0, point_modern: 0, config_legacy: 0, config_modern: 0, shape: shape || "empty" };
  }
  const current = version >= 6;
  return {
    schema_version: version, core_version: current ? 5 : null,
    point_legacy: shape === "mixed" || shape === "legacy" ? 1 : 0,
    point_modern: shape === "mixed" || shape === "modern" || (current && !shape) ? 1 : 0,
    config_legacy: 0, config_modern: 0,
    shape: shape || (current ? "modern" : "empty"),
  };
}
function reported(status) {
  return {
    core_version: status.core_version, core_shape: status.shape,
    point_legacy: status.point_legacy, point_modern: status.point_modern,
    config_legacy: status.config_legacy, config_modern: status.config_modern,
  };
}
function fakeClient(version, failWith, core = true, shape = null) {
  const status = coreStatus(version, shape);
  const sql = [];
  return {
    sql,
    status,
    async query(text) {
      sql.push(String(text).trim());
      if (failWith && /to_regclass/.test(text)) throw new Error(failWith);
      if (/to_regprocedure/.test(text)) {
        return { rows: [{ fn: "fdd.core_migration_status()", point: "fdd.point", cfg: "fdd.rule_config", meta: version === null ? null : "fdd.schema_meta", conf: version === null ? null : "openfdd.config" }] };
      }
      if (/FROM fdd\.core_migration_status/.test(text)) return { rows: [status] };
      if (/AS ok/.test(text)) return { rows: [{ ok: core }] };
      if (/to_regclass/.test(text)) return { rows: [{ r: version === null ? null : "openfdd.config" }] };
      if (/schema_version/.test(text)) return { rows: version === null ? [] : [{ value: version }] };
      return { rows: [] };
    },
  };
}
const sdk = () => { const logs = []; return { logs, logEvent: (m) => logs.push(m) }; };
const cfg = { engine: "timescale", timescale: JSON.stringify({ host: "db.internal", user: "u", password: "s3cret-pw" }) };

test("current schema: ok true with installed, required and core_ok only", async () => {
  const s = sdk(), client = fakeClient(ts.SCHEMA_VERSION);
  const r = await handle({ sdk: s, config: cfg, client });
  assert.deepEqual(r, { ok: true, installed: ts.SCHEMA_VERSION, required: ts.SCHEMA_VERSION, core_ok: true, ...reported(client.status), ...fields(cfg) });
  assert.equal(r.engine, "timescale");
  assert.equal(r.engine_label, "Timescale backend");
  assert.equal(r.engine_build, "DuckDB backend");
  assert.equal(client.sql[0], "BEGIN TRANSACTION READ ONLY");
  assert.equal(client.sql.at(-1), "ROLLBACK");
  assert.ok(client.sql.every((q) => !/^(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)/i.test(q)), "only reads");
});

test("schema behind or absent: ok false, installed is the stored version (0 when absent)", async () => {
  const behind = fakeClient(2);
  assert.deepEqual(await handle({ sdk: sdk(), config: cfg, client: behind }),
    { ok: false, installed: 2, required: ts.SCHEMA_VERSION, core_ok: false, ...reported(behind.status), ...fields(cfg) });
  const absent = fakeClient(null);
  assert.deepEqual(await handle({ sdk: sdk(), config: cfg, client: absent }),
    { ok: false, installed: 0, required: ts.SCHEMA_VERSION, core_ok: false, ...reported(absent.status), ...fields(cfg) });
});

test("current version but the core tables / input view are missing: not ok, core_ok false", async () => {
  const client = fakeClient(ts.SCHEMA_VERSION, null, false);
  assert.deepEqual(await handle({ sdk: sdk(), config: cfg, client }),
    { ok: false, installed: ts.SCHEMA_VERSION, required: ts.SCHEMA_VERSION, core_ok: false, ...reported(client.status), ...fields(cfg) });
});

test("mixed rows with no core_version are not ok, and the probe only reads", async () => {
  const client = fakeClient(ts.SCHEMA_VERSION, null, true, "mixed");
  client.status.core_version = null;
  const r = await handle({ sdk: sdk(), config: cfg, client });
  assert.equal(r.ok, false);
  assert.equal(r.core_shape, "mixed");
  assert.equal(r.core_version, null);
  assert.ok(client.sql.every((q) => !/^(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)/i.test(q)));
});

test("Timescale not selected: a clean skip, no connection attempted", async () => {
  const client = fakeClient(3);
  const r = await handle({ sdk: sdk(), config: {}, client });
  assert.equal(r.ok, true); assert.equal(r.skipped, true);
  assert.equal(r.engine, "duckdb");
  assert.equal(r.engine_label, "DuckDB backend");
  assert.equal(r.engine_build, "DuckDB backend");
  assert.equal(r.engine_error, null);
  assert.equal(client.sql.length, 0);
});

test("sqlite and pglite are refused and name duckdb", async () => {
  const client = fakeClient(3);
  for (const engine of ["sqlite", "pglite"]) {
    const r = await handle({ sdk: sdk(), config: { engine, timescale: cfg.timescale }, client });
    assert.equal(r.ok, false);
    assert.match(r.error, new RegExp(`engine "${engine}" was removed`));
    assert.match(r.error, /duckdb/);
  }
  assert.equal(client.sql.length, 0);
});

test("engine timescale without the option fails loudly and names no value", async () => {
  const r = await handle({ sdk: sdk(), config: { engine: "timescale" } });
  assert.equal(r.ok, false); assert.match(r.error, /"timescale" is not set/);
});

test("a database error is redacted in the answer and the log; the transaction is rolled back", async () => {
  const s = sdk();
  const r = await handle({ sdk: s, config: cfg, client: fakeClient(3, "connect ECONNREFUSED db.internal:5432 password s3cret-pw") });
  assert.equal(r.ok, false);
  const all = JSON.stringify(r) + s.logs.join("\n");
  assert.ok(!all.includes("s3cret-pw"), "password never leaves the hook");
  assert.ok(!all.includes("db.internal"), "host never leaves the hook");
  assert.deepEqual(Object.keys(await handle({ sdk: sdk(), config: cfg, client: fakeClient(3) })).sort(),
    ["config_legacy", "config_modern", "core_ok", "core_shape", "core_version", "engine", "engine_build", "engine_error", "engine_label", "engine_library", "engine_library_version", "installed", "ok", "point_legacy", "point_modern", "required"]);
});

test("an unparsable option is reported without echoing it", async () => {
  const r = await handle({ sdk: sdk(), config: { engine: "timescale", timescale: "not json or url s3cret" } });
  assert.equal(r.ok, false); assert.ok(!JSON.stringify(r).includes("s3cret"));
});

test("a postgres:// option: host, user and database from the URL are redacted from a driver error", async () => {
  const s = sdk();
  const config = { engine: "timescale", timescale: "postgres://fdduser:s3cret-pw@db.internal:5432/fdddb" };
  const r = await handle({ sdk: s, config, client: fakeClient(3, "getaddrinfo ENOTFOUND db.internal for fdduser on fdddb") });
  assert.equal(r.ok, false);
  const all = JSON.stringify(r) + s.logs.join("\n");
  for (const v of ["db.internal", "fdduser", "fdddb", "s3cret-pw"]) assert.ok(!all.includes(v), `${v} never leaves the hook`);
});
