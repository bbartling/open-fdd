'use strict';
// Read-only schema probe (5.0.13, #1585): which openfdd schema_version does the Timescale database behind the app
// option "timescale" have, and does it meet what this release needs?
//
//   POST /api/v1/apps/open-fdd/hooks/schema            (no args)
//   GET  /api/v1/apps/open-fdd/hooks/schema/runs?include_results=true     -> {ok, installed, required}
//
// Why it is a hook: the database is usually on the NF host's loopback, so the installer workstation (nf_app_sync.py
// install / doctor) can neither reach it nor needs a PostgreSQL client. The hook already runs next to the database with
// the app's own option, so the check happens there and only the schema fields leave NF.
//
// READ ONLY, enforced by the database: BEGIN TRANSACTION READ ONLY ... ROLLBACK. It never installs or upgrades a schema.
// It returns { ok, installed, required, core_ok, core_version, core_shape, point_legacy, point_modern,
// config_legacy, config_modern } (core_ok = fdd.point, fdd.rule_result, fdd.rule_config and fdd.input_sample exist;
// core_shape is legacy, modern, mixed or empty). ok is false when rows are mixed and core_version is still
// below 5, so a later core.sql is not applied over data it would have to refuse. Never a
// host, user, password or connection string; a failure carries the error text with the connection redacted.
const settings = require('./lib/settings.js');
const ts = require('./lib/timescale.js');
const engineBuild = require('./lib/engine-build.js');

/**
 * @param {{ sdk?: any, config?: any, client?: any, loadDuckdb?: Function }} p
 * client = an already connected pg client (tests). loadDuckdb stubs the native package probe.
 */
async function handle({ sdk, config: rawConfig = {}, client: given, loadDuckdb }) {
  const log = (/** @type {string} */ m) => (sdk && sdk.logEvent ? sdk.logEvent(m) : console.log(m));
  const config = settings.normalizeConfig(rawConfig);
  const done = (/** @type {any} */ result) => {
    const fields = engineBuild.statusFields(loadDuckdb, config);
    const out = { ...result, ...fields };
    if (fields.engine_error && !out.error) out.error = fields.engine_error;
    if (fields.engine_error) out.ok = false;
    log(JSON.stringify(out));
    return out;
  };
  const engine = String(config.engine || 'auto').toLowerCase();
  if (engine === 'sqlite' || engine === 'pglite') {
    return done({ ok: false, required: ts.SCHEMA_VERSION, error: engineBuild.retiredEngineError(engine) });
  }
  let conn = null;
  try { conn = settings.parseTimescale(config.timescale); } catch (e) {
    return done({ ok: false, required: ts.SCHEMA_VERSION, error: 'the app option "timescale" is not a usable connection (value not shown)' });
  }
  if (!conn && engine !== 'timescale') {
    return done({ ok: true, skipped: true, reason: 'timescale not selected', required: ts.SCHEMA_VERSION });
  }
  if (!conn && !given) return done({ ok: false, required: ts.SCHEMA_VERSION, error: 'engine "timescale" but the app option "timescale" is not set' });
  let client = given;
  try {
    if (!client) client = await ts.connect(conn);
    await client.query('BEGIN TRANSACTION READ ONLY');
    let installed;
    let coreOk = false;
    try {
      installed = await ts.schemaVersion(client);
      coreOk = installed >= ts.SCHEMA_VERSION && await ts.coreOk(client);
      const status = await ts.coreMigrationStatus(client);
      const blocked = status.shape === 'mixed' && !(status.core_version >= ts.CORE_VERSION);
      return done({
        ok: installed >= ts.SCHEMA_VERSION && coreOk && !blocked,
        installed, required: ts.SCHEMA_VERSION, core_ok: coreOk,
        core_version: status.core_version, core_shape: status.shape,
        point_legacy: status.point_legacy, point_modern: status.point_modern,
        config_legacy: status.config_legacy, config_modern: status.config_modern,
      });
    } finally { await client.query('ROLLBACK'); }
  } catch (e) {
    let text = settings.redact((e && e.message) || e, conn);
    for (const v of endpointParts(conn)) {     // a driver error may name the endpoint
      if (v && String(v).length > 2) text = text.split(String(v)).join('***');
    }
    return done({ ok: false, required: ts.SCHEMA_VERSION, error: text });
  } finally {
    if (client && !given) { try { await client.end(); } catch (_) { /* nothing to report */ } }
  }
}

/** Host, user and database of a connection, from its fields or its postgres:// URL (for redacting driver errors). */
function endpointParts(/** @type {any} */ conn) {
  if (!conn || typeof conn !== 'object') return [];
  const out = [conn.host, conn.user, conn.database];
  if (conn.connectionString) {
    try {
      const u = new URL(String(conn.connectionString));
      out.push(u.hostname, decodeURIComponent(u.username), decodeURIComponent(u.pathname.replace(/^\//, '')));
    } catch (_) { /* not a URL: the fields above only */ }
  }
  return out.filter(Boolean).map(String).sort((x, y) => y.length - x.length);
}

/** NF hook entry point; handle exported for tests. */
const hook = async (/** @type {any} */ ctx) => handle({ sdk: ctx.sdk, config: ctx.config || {} });
module.exports = Object.assign(hook, { handle });
