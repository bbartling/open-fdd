// SQL analytics for the NF app (#1649): the portable queries in sql/analytics (copied to nf-app/rules/analytics by
// scripts/nf/sync_shared.py) rendered and run in-process on DuckDB. There is no SQLite and no PGlite.
//
// The renderers mirror the Python ones byte for byte (open_fdd/analytics/sql_runtime.py, sql_mech_cooling.py,
// sql_economizer.py, sql_bas_web.py): comment lines dropped, {placeholders} replaced by checked literals (quoted strings,
// integers, Python-repr floats), inline tables as SELECT ... UNION ALL. pandas is the reference; the parity tests compare
// the answers. There is no JS analytics math: these queries are the math.
"use strict";

const fs = require("fs");
const path = require("path");

const TEMPLATE_DIR = path.join(__dirname, "..", "..", "rules", "analytics");
const TS_MS = { sqlite: "s.ts", postgres: "CAST(EXTRACT(EPOCH FROM s.ts) * 1000 AS BIGINT)", duckdb: "CAST(EXTRACT(EPOCH FROM s.ts) * 1000 AS BIGINT)" };
/** DuckDB runs the Postgres SQL text. */
const dialectOf = (engine) => (engine === "pglite" || engine === "duckdb" ? "postgres" : engine);
/** open_fdd.analytics.si_thresholds.MECH_OAT_BIN_EDGES_C and MECH_OAT_BIN_LABELS. */
const MECH_OAT_BIN_EDGES_C = [10.0, 15.555555555555556, 21.11111111111111, 26.666666666666668, 32.22222222222222];
const MECH_OAT_BIN_LABELS = ["<10", "10-16", "16-21", "21-27", "27-32", ">=32"];
const ELAPSED_MAX_GAP_SECONDS = 3600.0;
const ECON_DIAG_DT_MIN_C = 10.0 * 5.0 / 9.0;
const BAS_WEB_BAND_C = 2.0;

const templates = {};
const analyticsFragments = {};
const FRAGMENT_DIR = path.join(TEMPLATE_DIR, "fragments");

function analyticsFragment(name) {
  if (!analyticsFragments[name]) {
    analyticsFragments[name] = fs.readFileSync(path.join(FRAGMENT_DIR, `${name}.sql`), "utf8").replace(/\r\n/g, "\n");
  }
  return analyticsFragments[name];
}

function expandAnalyticsIncludes(text, sourceName) {
  return text.replace(/\{\{>\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}/g, (_, name) => {
    const body = analyticsFragment(name).replace(/^\s*(?:--[^\n]*\n)*/m, "");
    if (/\{\{>/.test(body)) throw new Error(`${sourceName}: nested analytics fragment ${name}`);
    return body.replace(/\s+$/, "");
  });
}

function template(name) {
  if (!templates[name]) {
    const raw = fs.readFileSync(path.join(TEMPLATE_DIR, `${name}.sql`), "utf8").replace(/\r\n/g, "\n");
    templates[name] = expandAnalyticsIncludes(raw, name);
  }
  return templates[name];
}

/** Python repr() of a float (the renderers' literal for a double): 5.0, 0.638888889, 1e-05. */
function pyRepr(v) {
  const x = Number(v);
  if (!Number.isFinite(x)) throw new Error("numbers rendered into SQL must be finite");
  if (Object.is(x, -0)) return "-0.0";
  const ax = Math.abs(x);
  if (x !== 0 && (ax < 1e-4 || ax >= 1e16)) {
    const [m, e] = x.toExponential().split("e");
    const exp = Number(e);
    return `${m}e${exp < 0 ? "-" : "+"}${String(Math.abs(exp)).padStart(2, "0")}`;
  }
  return Number.isInteger(x) ? `${x}.0` : String(x);
}

const quote = (s) => "'" + String(s).replace(/'/g, "''") + "'";

function intOf(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) throw new Error(`not an integer: ${v}`);
  return String(Math.trunc(n));
}

/** A typed inline table (open_fdd.analytics.sql_runtime._inline). columns: [[name, "TEXT"|"INTEGER"|"DOUBLE PRECISION"]]. */
function inline(columns, rows) {
  const lit = (v, t) => {
    if (v === null || v === undefined) return `CAST(NULL AS ${t})`;
    if (t === "TEXT") return quote(v);
    if (t === "INTEGER") return intOf(v);
    return `CAST(${pyRepr(v)} AS DOUBLE PRECISION)`;
  };
  if (!rows.length) return "  SELECT " + columns.map(([c, t]) => `${lit(null, t)} AS ${c}`).join(", ") + " WHERE 1 = 0";
  return rows.map((row) => "  SELECT " + columns.map(([c, t], i) => `${lit(row[i], t)} AS ${c}`).join(", ")).join("\n  UNION ALL\n");
}

/** Drop comment lines and fill {placeholders}; every placeholder must be supplied. */
function render(name, values) {
  const lines = template(name).split("\n");
  if (lines.length && lines[lines.length - 1] === "") lines.pop();   // Python str.splitlines() drops the final newline
  const body = lines.filter((ln) => !ln.trimStart().startsWith("--")).join("\n");
  return body.replace(/\{(\w+)\}/g, (m, k) => {
    if (!(k in values)) throw new Error(`${name}: no value for {${k}}`);
    return values[k];
  });
}

// ---------------------------------------------------------------- motor families (sql/analytics/motor_roles.json)

const WEEK_MS = 604800000;
let motorDoc = null;
/** The motor families, copied to rules/analytics by scripts/nf/sync_shared.py. */
function motorRoles() {
  if (!motorDoc) motorDoc = JSON.parse(fs.readFileSync(path.join(TEMPLATE_DIR, "motor_roles.json"), "utf8"));
  return motorDoc;
}

/** open_fdd.analytics.motor_runtime.motor_sql_parts: the IN lists and the role -> family CASE. */
function motorSqlParts() {
  const roles = [];                                   // [role, family, pref]; pref 1 is a status role, 2 a command role
  for (const f of motorRoles().families) {
    for (const [pref, key] of [[1, "status"], [2, "command"]]) for (const r of f[key]) roles.push([r, f.family, pref]);
  }
  return {
    motor_roles: roles.map(([r]) => quote(r)).join(", "),
    status_roles: roles.filter(([, , p]) => p === 1).map(([r]) => quote(r)).join(", "),
    family_case: "CASE role " + roles.map(([r, f]) => `WHEN ${quote(r)} THEN ${quote(f)}`).join(" ") + " END",
  };
}

/** open_fdd.analytics.motor_runtime.check_max_weeks: the 52-week cap (the limit is in motor_roles.json). */
function checkMaxWeeks(weeks) {
  const limit = Number(motorRoles().max_weeks);
  if (weeks == null) return limit;
  const n = Math.trunc(Number(weeks));
  if (!Number.isFinite(n) || n < 1 || n > limit) throw new Error(`max_weeks must be between 1 and ${limit}`);
  return n;
}

function windowFilter(startMs, endMs, col = "t") {
  if (startMs != null && endMs != null && Number(endMs) <= Number(startMs)) throw new Error("end_ms must be after start_ms");
  let f = "";
  if (startMs != null) f += ` AND ${col} >= ${intOf(startMs)}`;
  if (endMs != null) f += ` AND ${col} < ${intOf(endMs)}`;
  return f;
}

function checkEngine(engine) {
  if (!(engine in TS_MS)) throw new Error(`unknown engine ${engine}`);
}

function gapMs(seconds = ELAPSED_MAX_GAP_SECONDS) {
  const g = Number(seconds);
  if (!Number.isFinite(g) || g <= 0) throw new Error("max_gap_seconds must be a positive number");
  return String(Math.round(g * 1000));
}

// ---------------------------------------------------------------- renderers (twins of the Python ones)

/** sql_runtime.render_runtime_sql. */
function renderRuntime(engine, { siteId = "local", equipmentIds = null, startMs = null, endMs = null,
  maxGapSeconds = ELAPSED_MAX_GAP_SECONDS, oats = [], weeks = [], occupied = null, maxWeeks = null } = {}) {
  checkEngine(engine);
  const g = gapMs(maxGapSeconds);
  const kept = checkMaxWeeks(maxWeeks);
  const eqs = equipmentIds || [];
  return render("motor_weekly_runtime", {
    site_id: quote(siteId),
    equipment_filter: eqs.length ? "\n    AND p.equipment_id IN (" + eqs.map(quote).join(", ") + ")" : "",
    window_filter: windowFilter(startMs, endMs),
    ts_ms: TS_MS[engine],
    max_gap_ms: g,
    oats: inline([["equipment_id", "TEXT"], ["point_key", "TEXT"]], oats),
    weeks: inline([["equipment_id", "TEXT"], ["week_ms", "INTEGER"]], weeks),
    occ: inline([["equipment_id", "TEXT"], ["start_ms", "INTEGER"], ["end_ms", "INTEGER"]], occupied || []),
    use_occ: occupied == null ? "0" : "1",
    max_weeks: String(kept),
    cap_ms: String((kept - 1) * WEEK_MS + WEEK_MS / 2),
    ...motorSqlParts(),
  });
}

/** sql_runtime.render_skipped_sql: the (equipment, family) pairs the runtime query leaves out as ambiguous. */
function renderRuntimeSkipped(engine, { siteId = "local", equipmentIds = null, startMs = null, endMs = null } = {}) {
  checkEngine(engine);
  const eqs = equipmentIds || [];
  return render("motor_weekly_runtime_skipped", {
    site_id: quote(siteId),
    equipment_filter: eqs.length ? "\n    AND p.equipment_id IN (" + eqs.map(quote).join(", ") + ")" : "",
    window_filter: windowFilter(startMs, endMs),
    ts_ms: TS_MS[engine],
    ...motorSqlParts(),
  });
}

/**
 * sql_zone_fraction.render_zone_fraction_sql: sql/analytics/zone_satisfied_fraction.sql with the band (degC, inclusive) and
 * the as-of limit filled in. It reads the session relations zsf_sample (zone_key, ts_ms, value) and zsf_grid (t_ms).
 */
function renderZoneFraction({ lo, hi, maxGapSeconds = ELAPSED_MAX_GAP_SECONDS, nZones = null, minValidShare = ZONE_MIN_VALID_SHARE }) {
  const l = Number(lo), h = Number(hi);
  if (!Number.isFinite(l) || !Number.isFinite(h)) throw new Error("lo and hi must be finite");
  if (l > h) throw new Error("lo must not be above hi");
  return render("zone_satisfied_fraction", { lo: pyRepr(l), hi: pyRepr(h), max_gap_ms: gapMs(maxGapSeconds), min_valid: minValidZones(nZones, minValidShare) });
}

/** sql_zone_fraction.DEFAULT_MIN_VALID_SHARE: the share of a scope's zones that must report for a time step to count. */
const ZONE_MIN_VALID_SHARE = 0.5;

/**
 * sql_zone_fraction.min_valid_zones: the fewest valid zones that may decide a time step, ceil(share * nZones) and at least 1
 * (1e-9 guards float error). nZones is the number of zones the scope serves, not the number with samples; null or 0 gives 1.
 */
function minValidZones(nZones, minValidShare = ZONE_MIN_VALID_SHARE) {
  const share = Number(minValidShare);
  if (!Number.isFinite(share)) throw new Error("min_valid_share must be finite");
  if (share < 0 || share > 1) throw new Error("min_valid_share must be between 0 and 1");
  const n = nZones == null ? 0 : Math.trunc(Number(nZones));
  if (!Number.isFinite(n) || n < 0) throw new Error("n_zones must not be negative");
  return Math.max(1, Math.ceil(share * n - 1e-9));
}

/** open_fdd.analytics.sql_zone_band.ZONE_BAND_MIN_ZONES: percentiles across fewer zones mean nothing. */
const ZONE_BAND_MIN_ZONES = 5;

/**
 * sql_zone_band.render_zone_band_sql: sql/analytics/zone_percentile_band.sql with the bucket width and the fewest zones of a
 * band filled in. It reads the session relation zb_sample (zone_key, ts_ms, value; degC).
 */
function renderZoneBand({ bucketSeconds, minZones = ZONE_BAND_MIN_ZONES }) {
  const b = Number(bucketSeconds), m = Math.trunc(Number(minZones));
  if (!Number.isFinite(b) || b <= 0 || Math.round(b * 1000) <= 0) throw new Error("bucket_seconds must be a positive number");
  if (!Number.isFinite(m) || m < 1) throw new Error("min_zones must be at least 1");
  return render("zone_percentile_band", { bucket_ms: String(Math.round(b * 1000)), min_zones: String(m) });
}

/** open_fdd.analytics.box_plot.MAX_GAP_HOURS: a proof sample older than this before a box-plot sample does not prove the fan ran. */
const BOX_MAX_GAP_HOURS = 1.0;
/** open_fdd.analytics.box_plot.OUTLIERS_PER_SERIES / OUTLIERS_PER_CALL. */
const BOX_OUTLIERS_PER_SERIES = 50, BOX_OUTLIERS_PER_CALL = 500;
/** open_fdd.analytics.box_plot.MIN_SAMPLES: a series of fewer samples has no statistics. */
const BOX_MIN_SAMPLES = 5;
let boxProofContract = null;
/** The run-proof contract (sql/fdd/run_proof.json, served as fdd-catalog.json operating_status): the threshold and the ranked proof roles. */
function boxProof() {
  if (!boxProofContract) {
    const c = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "static", "fdd-catalog.json"), "utf8")).operating_status;
    boxProofContract = { threshold: Number(c.threshold), roles: [...c.own.status, ...c.own.command].map((r, i) => [r, i]) };
  }
  return boxProofContract;
}

/**
 * sql_box_plot.render_box_stats_sql / render_box_outliers_sql: sql/analytics/box_plot_stats.sql and box_plot_outliers.sql with the
 * plotted roles, the run-proof map ([equipment_id, carrier_id, assumed]) and the filter switch filled in. The grid is the window.
 */
function renderBoxPlot(name, engine, { roles, proofMap, useFilter = true, perSeries = BOX_OUTLIERS_PER_SERIES, total = BOX_OUTLIERS_PER_CALL, siteId = "local" }) {
  checkEngine(engine);
  const c = boxProof();
  const values = {
    ts_ms: TS_MS[engine], site_id: quote(siteId),
    role_filter: roles.length ? ` AND p.role IN (${roles.map(quote).join(", ")})` : " AND 1 = 0",
    equipment_filter: "", window_filter: "", use_filter: useFilter ? "1" : "0",
    proof_map: inline([["equipment_id", "TEXT"], ["carrier_id", "TEXT"], ["assumed", "INTEGER"]], proofMap.map(([e, k, a]) => [e, k, a ? 1 : 0])),
    proof_roles: inline([["role", "TEXT"], ["rnk", "INTEGER"]], c.roles),
    proof_threshold: pyRepr(c.threshold), max_gap_ms: String(Math.round(BOX_MAX_GAP_HOURS * 3600000)),
  };
  if (name === "box_plot_outliers") {
    const ps = Math.trunc(Number(perSeries)), tot = Math.trunc(Number(total));
    if (!(ps >= 1 && ps <= 100000 && tot >= 1 && tot <= 100000)) throw new Error("per_series and total must be 1..100000");
    values.per_series = String(ps); values.total = String(tot);
  }
  return render(name, values);
}

/** sql_mech_cooling.render_mech_bins_sql (plan = { candidates, gates, oats }). */
function renderMechBins(engine, plan, { siteId = "local", startMs = null, endMs = null, maxGapSeconds = ELAPSED_MAX_GAP_SECONDS } = {}) {
  checkEngine(engine);
  const g = gapMs(maxGapSeconds);
  for (const row of plan.candidates) if (row[4] !== "on" && row[4] !== "above") throw new Error(`unknown proof kind ${row[4]}`);
  let cases = MECH_OAT_BIN_EDGES_C.map((e, i) => `WHEN oat < ${pyRepr(e)} THEN ${i}`).join(" ");
  cases += ` ELSE ${MECH_OAT_BIN_EDGES_C.length}`;
  return render("mech_cooling_oat_bins", {
    candidates: inline([["equipment_id", "TEXT"], ["tier", "INTEGER"], ["alt", "INTEGER"], ["point_key", "TEXT"],
      ["kind", "TEXT"], ["thr", "DOUBLE PRECISION"]], plan.candidates),
    gates: inline([["equipment_id", "TEXT"], ["point_key", "TEXT"]], plan.gates),
    oats: inline([["equipment_id", "TEXT"], ["point_key", "TEXT"]], plan.oats),
    ts_ms: TS_MS[engine],
    site_id: quote(siteId),
    window_filter: windowFilter(startMs, endMs),
    max_gap_ms: g,
    bin_cases: cases,
  });
}

/** sql_economizer.render_economizer_sql (roles = [[equipment_id, role, point_key]]). */
function renderEconomizer(engine, roles, { siteId = "local", dtMinC = ECON_DIAG_DT_MIN_C, startMs = null, endMs = null,
  maxGapSeconds = ELAPSED_MAX_GAP_SECONDS } = {}) {
  checkEngine(engine);
  for (const [, role] of roles) if (!["fan", "oat", "return_air_temperature", "mixed_air_temperature", "damper_position"].includes(role)) throw new Error(`unknown economizer role ${role}`);
  const dt = Number(dtMinC);
  if (!Number.isFinite(dt) || dt < 0) throw new Error("dt_min_c must be a non-negative number");
  return render("economizer_metrics", {
    roles: inline([["equipment_id", "TEXT"], ["role", "TEXT"], ["point_key", "TEXT"]], roles),
    ts_ms: TS_MS[engine],
    site_id: quote(siteId),
    window_filter: windowFilter(startMs, endMs),
    max_gap_ms: gapMs(maxGapSeconds),
    dt_min: pyRepr(dt),
  });
}

/** sql_economizer.render_economizer_points_sql (same roles and checks as the metrics query, no gap limit). */
function renderEconomizerPoints(engine, roles, { siteId = "local", dtMinC = ECON_DIAG_DT_MIN_C, startMs = null, endMs = null } = {}) {
  checkEngine(engine);
  for (const [, role] of roles) if (!["fan", "oat", "return_air_temperature", "mixed_air_temperature", "damper_position"].includes(role)) throw new Error(`unknown economizer role ${role}`);
  const dt = Number(dtMinC);
  if (!Number.isFinite(dt) || dt < 0) throw new Error("dt_min_c must be a non-negative number");
  return render("economizer_points", {
    roles: inline([["equipment_id", "TEXT"], ["role", "TEXT"], ["point_key", "TEXT"]], roles),
    ts_ms: TS_MS[engine],
    site_id: quote(siteId),
    window_filter: windowFilter(startMs, endMs),
    dt_min: pyRepr(dt),
  });
}

/** sql_bas_web.render_bas_web_sql (pairs = [[equipment_id, bas_key, web_key, max_age_ms]]). */
function renderBasWeb(engine, pairs, opts = {}) {
  return renderBasWebTemplate("bas_vs_web_oat", engine, pairs, opts);
}

/** sql_bas_web.render_bas_web_points_sql: the paired samples bas_vs_web_oat.sql aggregates (same arguments). */
function renderBasWebPoints(engine, pairs, opts = {}) {
  return renderBasWebTemplate("bas_vs_web_points", engine, pairs, opts);
}

function renderBasWebTemplate(name, engine, pairs, { siteId = "local", bandC = BAS_WEB_BAND_C, startMs = null, endMs = null } = {}) {
  checkEngine(engine);
  for (const p of pairs) if (!(Number(p[3]) >= 0)) throw new Error("max_age_ms must be >= 0");
  const band = Number(bandC);
  if (!Number.isFinite(band) || band < 0) throw new Error("band_c must be a non-negative number");
  if (startMs != null && endMs != null && Number(endMs) <= Number(startMs)) throw new Error("end_ms must be after start_ms");
  let wf = "", wwf = "";
  if (startMs != null) { wf += ` AND t >= ${intOf(startMs)}`; wwf += ` AND w.t >= ${intOf(startMs)} - w.max_age_ms`; }
  if (endMs != null) { wf += ` AND t < ${intOf(endMs)}`; wwf += ` AND w.t < ${intOf(endMs)}`; }
  return render(name, {
    pairs: inline([["equipment_id", "TEXT"], ["bas_key", "TEXT"], ["web_key", "TEXT"], ["max_age_ms", "INTEGER"]], pairs),
    ts_ms: TS_MS[engine],
    site_id: quote(siteId),
    window_filter: wf,
    web_window_filter: wwf,
    band: pyRepr(band),
  });
}

// ---------------------------------------------------------------- the core tables, in-process

/**
 * An in-process database with fdd.point + fdd.input_sample (a view over fdd.sample_store). samples: [[pointKey, tsMs,
 * value]] (SI, UTC ms). Returns { engine, query(sql) -> rows, close() }. SQLite stores integer ms; PGlite timestamptz.
 */
async function openDuckCore(points, samples, siteId) {
  let api;
  try { api = await import("@duckdb/node-api"); }
  catch (e) {
    const err = new Error(`DuckDB engine failed to load: ${e && e.message ? e.message : e}. Reinstall the DuckDB backend or switch to the Timescale backend.`);
    /** @type {any} */ (err).code = "OPENFDD_DUCKDB_UNAVAILABLE";
    throw err;
  }
  const instance = await api.DuckDBInstance.create(":memory:", {
    autoinstall_known_extensions: "false", autoload_known_extensions: "false", temp_directory: "",
  });
  const conn = await instance.connect();
  const num = (v) => (typeof v === "bigint" ? Number(v) : typeof v === "object" && v && typeof v.toDouble === "function" ? v.toDouble() : v);
  await conn.run("SET TimeZone = 'UTC'");
  await conn.run("SET threads = 1");   // one thread: AVG stays the same number on every run
  await conn.run("CREATE SCHEMA fdd");
  await conn.run("CREATE TABLE fdd.point (site_id VARCHAR NOT NULL, point_key VARCHAR NOT NULL, equipment_id VARCHAR, role VARCHAR, PRIMARY KEY (site_id, point_key))");
  await conn.run("CREATE TABLE fdd.sample_store (site_id VARCHAR NOT NULL, point_key VARCHAR NOT NULL, ts TIMESTAMPTZ NOT NULL, value DOUBLE)");
  await conn.run("CREATE VIEW fdd.input_sample AS SELECT site_id, point_key, ts, value FROM fdd.sample_store WHERE value IS NOT NULL");
  for (let i = 0; i < points.length; i += 200) {
    const vals = points.slice(i, i + 200).map((p) => `(${quote(siteId)}, ${quote(p.point_key)}, ${p.equipment_id == null ? "NULL" : quote(p.equipment_id)}, ${p.role ? quote(p.role) : "NULL"})`);
    await conn.run(`INSERT INTO fdd.point VALUES ${vals.join(", ")}`);
  }
  for (let i = 0; i < samples.length; i += 500) {
    const vals = samples.slice(i, i + 500).map(([k, t, v]) =>
      `(${quote(siteId)}, ${quote(k)}, to_timestamp(${Math.trunc(t)} / 1000.0), ${v == null ? "NULL" : pyRepr(v)})`);
    await conn.run(`INSERT INTO fdd.sample_store VALUES ${vals.join(", ")}`);
  }
  return {
    engine: "duckdb",
    async query(sql) {
      const rows = (await conn.runAndReadAll(sql)).getRowObjectsJS();
      return rows.map((r) => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, num(v)])));
    },
    close() { conn.closeSync(); instance.closeSync(); },
  };
}

async function openCore(engine, points, samples, { siteId = "local" } = {}) {
  if (engine !== "duckdb") {
    throw new Error(`analytics SQL runs on DuckDB (got ${JSON.stringify(engine)}). There is no SQLite and no PGlite.`);
  }
  return openDuckCore(points, samples, siteId);
}

// ---------------------------------------------------------------- grid adapters (the RCx data entry points)

/**
 * Weekly motor run hours for the RCx weekly view and the analytics hook, from an aligned grid g = { t: [ms], cols }.
 * specs: [{ key, motor: colName, oat: colName|null, weekOf: (ms) -> weekStartMs|null, occ: (ms) -> bool|null }].
 * Returns Map(key -> Map(weekStartMs -> { hours, inHours, afterHours, oat, n, partial })), the shape the views read.
 * The weeks are the site's own (weekOf, e.g. local Mondays): every distinct weekOf(t) of the grid is a boundary. The
 * occupancy is evaluated at each sample time (the SQL books an interval by the state at its start). A week with no
 * running time has no entry (the SQL, like pandas, emits weeks with ON time only).
 */
async function runtimeFromGrid(engine, g, specs) {
  const points = [], samples = [], oats = [], weeks = [], occupied = [];
  const t = g.t;
  specs = require("../../static/sql-analytics-client.js").plainRuntimeSpecs(t, specs);
  specs.forEach((s, i) => {
    const eq = `e${i}`;
    const motor = g.cols[s.motor] || [];
    points.push({ point_key: `${eq}/m`, equipment_id: eq, role: "supply_fan_operating_status" });
    for (let j = 0; j < t.length; j++) if (motor[j] != null && Number.isFinite(Number(motor[j]))) samples.push([`${eq}/m`, t[j], Number(motor[j])]);
    if (s.oat && g.cols[s.oat]) {
      points.push({ point_key: `${eq}/o`, equipment_id: eq, role: "outside_air_temp" });
      const o = g.cols[s.oat];
      for (let j = 0; j < t.length; j++) if (o[j] != null && Number.isFinite(Number(o[j]))) samples.push([`${eq}/o`, t[j], Number(o[j])]);
      oats.push([eq, `${eq}/o`]);
    }
    if (s.weeks) for (const k of s.weeks) weeks.push([eq, k]);
    if (s.occupied) for (const [a, b] of s.occupied) occupied.push([eq, a, b]);
  });
  const anyOcc = specs.some((s) => s.occupied);
  const db = await openCore(engine, points, samples);
  try {
    const rows = await db.query(renderRuntime(dialectOf(engine),
      { oats, weeks, occupied: anyOcc ? occupied : null }));
    const out = new Map(specs.map((s) => [s.key, new Map()]));
    for (const r of rows) {
      const spec = specs[Number(String(r.equipment_id).slice(1))];
      const hours = Number(r.run_hours), inH = r.in_hours == null ? null : Number(r.in_hours);
      out.get(spec.key).set(Number(r.week_start_ms), {
        hours, inHours: spec.occupied ? inH : null, afterHours: spec.occupied ? hours - inH : null,
        oat: r.avg_oat_c == null ? null : Number(r.avg_oat_c), n: Number(r.n_samples), partial: !!Number(r.partial_week),
      });
    }
    return out;
  } finally {
    await db.close();
  }
}

/**
 * Weekly run hours for EVERY motor family of an aligned grid (the Overview motor chart). One spec per point:
 * { key, equip: string (equipment id), role: 223P motor role, motor: colName, weeks?: [weekStartMs] | weekOf: fn }.
 * The SQL (motor_weekly_runtime.sql + motor_roles.json) picks status over command per equipment and family and leaves
 * an ambiguous family out; the companion skipped query names it. Weeks are per equipment (the first spec that has them).
 * Returns { rows: [{ equip, family, signal, weekStartMs, hours, n, partial }], skipped: [{ equip, family, nPoints, reason }] }.
 */
async function motorFromGrid(engine, g, specs) {
  const points = [], samples = [], weeks = [];
  const t = g.t;
  specs = require("../../static/sql-analytics-client.js").plainRuntimeSpecs(t, specs.map((s) => ({ ...s, oat: null, occ: null })));
  const weeksOf = new Map();
  specs.forEach((s, i) => {
    const equip = String(s.equip), col = g.cols[s.motor] || [];
    points.push({ point_key: `p${i}`, equipment_id: equip, role: String(s.role) });
    for (let j = 0; j < t.length; j++) if (col[j] != null && Number.isFinite(Number(col[j]))) samples.push([`p${i}`, t[j], Number(col[j])]);
    if (s.weeks && !weeksOf.has(equip)) weeksOf.set(equip, s.weeks);
  });
  for (const [equip, ks] of weeksOf) for (const k of ks) weeks.push([equip, k]);
  const db = await openCore(engine, points, samples);
  try {
    const rows = await db.query(renderRuntime(dialectOf(engine), { weeks }));
    const skipped = await db.query(renderRuntimeSkipped(dialectOf(engine)));
    return {
      rows: rows.map((r) => ({ equip: String(r.equipment_id), family: String(r.motor_family), signal: String(r.signal),
        weekStartMs: Number(r.week_start_ms), hours: Number(r.run_hours), n: Number(r.n_samples), partial: !!Number(r.partial_week) })),
      skipped: skipped.map((r) => ({ equip: String(r.equipment_id), family: String(r.family), nPoints: Number(r.n_points), reason: String(r.reason) })),
    };
  } finally {
    await db.close();
  }
}

/**
 * The zone temperature percentile band of an aligned grid g = { t: [ms], cols } (the Overview all-zones chart): one column
 * per zone, degC. opts = { bucketSeconds, minZones? }. Returns [{ t, n, p10, p50, p90 }] per grid time that has a sample
 * (the percentiles are null when fewer than minZones zones report). The math is sql/analytics/zone_percentile_band.sql.
 */
async function zoneBandFromGrid(engine, g, opts) {
  const keys = Object.keys(g.cols), points = [], samples = [];
  keys.forEach((k, i) => {
    points.push({ point_key: `z${i}`, equipment_id: null, role: null });
    const col = g.cols[k];
    for (let j = 0; j < g.t.length; j++) if (col[j] != null && Number.isFinite(Number(col[j]))) samples.push([`z${i}`, g.t[j], Number(col[j])]);
  });
  const sql = renderZoneBand(opts);
  const db = await openCore(engine, points, samples);
  try {
    await db.query("CREATE TEMP VIEW zb_sample AS SELECT point_key AS zone_key, CAST(EXTRACT(EPOCH FROM ts) * 1000 AS BIGINT) AS ts_ms, value FROM fdd.input_sample");
    const rows = await db.query(sql);
    const f = (v) => (v == null ? null : Number(v));
    return rows.map((r) => ({ t: Number(r.t_ms), n: Number(r.n), p10: f(r.p10), p50: f(r.p50), p90: f(r.p90) }));
  } finally {
    await db.close();
  }
}

const box6 = (v) => (v == null ? null : Math.round(Number(v) * 1e6) / 1e6);

/**
 * Box-plot statistics of an aligned grid g = { t: [ms], cols } (the VAV box plots): one column per plotted series and one per
 * run-proof signal. opts = { series: [{ key, equip, role, col }], proofs: [{ equip, col, assumed? }], useFilter?, perSeries?, total? }.
 * A proof column holds the feeding equipment's fan signal (0-1 fraction or 0/1; run when above the contract threshold); equips that
 * name the same column share one carrier. An equip with no proof entry is never filtered (filter_status no_run_proof_unfiltered).
 * Returns { series: [{ key, equip, role, n, n_total, n_filtered_out, n_outliers, min, p25, median, p75, max, mean, whisker_lo,
 * whisker_hi, filter_status }], outliers: [{ key, equip, role, ts_ms, value }] }; the statistics are null below 5 samples. The math
 * is sql/analytics/box_plot_stats.sql and box_plot_outliers.sql (rounded to 6 decimals, like the pandas twin).
 */
async function boxPlotFromGrid(engine, g, opts) {
  const series = (opts && opts.series) || [], proofs = (opts && opts.proofs) || [];
  if (!Array.isArray(series) || !Array.isArray(proofs)) throw new Error("box plot: series and proofs must be arrays");
  const have = (c) => Object.prototype.hasOwnProperty.call(g.cols, c);
  for (const s of series) {
    if (!s || typeof s.equip !== "string" || typeof s.role !== "string" || typeof s.col !== "string") throw new Error("box plot: each series needs string equip, role and col");
    if (!have(s.col)) throw new Error(`box plot: series column ${s.col} is not in the grid`);
  }
  for (const p of proofs) {
    if (!p || typeof p.equip !== "string" || typeof p.col !== "string") throw new Error("box plot: each proof needs string equip and col");
    if (!have(p.col)) throw new Error(`box plot: proof column ${p.col} is not in the grid`);
  }
  const equipIds = new Map(), points = [], samples = [];
  const eqId = (e) => { if (!equipIds.has(e)) equipIds.set(e, `e${equipIds.size}`); return equipIds.get(e); };
  const addCol = (pointKey, equipmentId, role, col) => {
    points.push({ point_key: pointKey, equipment_id: equipmentId, role });
    const v = g.cols[col];
    for (let j = 0; j < g.t.length; j++) if (v[j] != null && Number.isFinite(Number(v[j]))) samples.push([pointKey, g.t[j], Number(v[j])]);
  };
  series.forEach((s, i) => addCol(`s${i}`, eqId(s.equip), s.role, s.col));
  const carriers = new Map(), proofMap = [], statusRole = boxProof().roles[0][0];
  for (const p of proofs) {
    if (!carriers.has(p.col)) { carriers.set(p.col, `c${carriers.size}`); addCol(`p${carriers.size - 1}`, carriers.get(p.col), statusRole, p.col); }
    proofMap.push([eqId(p.equip), carriers.get(p.col), p.assumed ? 1 : 0]);
  }
  const o = { roles: [...new Set(series.map((s) => s.role))], proofMap, useFilter: opts.useFilter !== false,
    perSeries: opts.perSeries == null ? BOX_OUTLIERS_PER_SERIES : opts.perSeries, total: opts.total == null ? BOX_OUTLIERS_PER_CALL : opts.total };
  const statsSql = renderBoxPlot("box_plot_stats", engine, o), outSql = renderBoxPlot("box_plot_outliers", engine, o);
  const db = await openCore(engine, points, samples);
  try {
    const stats = await db.query(statsSql), outs = await db.query(outSql);
    const own = new Map(series.map((s, i) => [`s${i}`, s]));
    const int = (v) => (v == null ? null : Number(v));
    return {
      series: stats.map((r) => {
        const s = own.get(r.point_key);
        return { key: s.key ?? s.col, equip: s.equip, role: s.role, n: Number(r.n), n_total: Number(r.n_total), n_filtered_out: Number(r.n_filtered_out), n_outliers: int(r.n_outliers),
          min: box6(r.min), p25: box6(r.p25), median: box6(r.median), p75: box6(r.p75), max: box6(r.max), mean: box6(r.mean),
          whisker_lo: box6(r.whisker_lo), whisker_hi: box6(r.whisker_hi), filter_status: String(r.filter_status) };
      }),
      outliers: outs.map((r) => { const s = own.get(r.point_key); return { key: s.key ?? s.col, equip: s.equip, role: s.role, ts_ms: Number(r.ts_ms), value: box6(r.value) }; }),
    };
  } finally {
    await db.close();
  }
}

/**
 * Mechanical-cooling hours per SI OAT bin from an aligned grid, one proof column per equip (a one-tier ladder).
 * specs: [{ key, proof: colName, oat: colName }] -> Map(key -> [hours per bin, MECH_OAT_BIN_LABELS order]).
 */
async function mechFromGrid(engine, g, specs) {
  const points = [], samples = [], plan = { candidates: [], gates: [], oats: [] };
  const t = g.t;
  specs.forEach((s, i) => {
    const eq = `e${i}`, proof = g.cols[s.proof] || [], oat = g.cols[s.oat] || [];
    points.push({ point_key: `${eq}/p`, equipment_id: eq, role: "proof" }, { point_key: `${eq}/o`, equipment_id: eq, role: "oat" });
    for (let j = 0; j < t.length; j++) {
      if (proof[j] != null && Number.isFinite(Number(proof[j]))) samples.push([`${eq}/p`, t[j], Number(proof[j])]);
      if (oat[j] != null && Number.isFinite(Number(oat[j]))) samples.push([`${eq}/o`, t[j], Number(oat[j])]);
    }
    plan.candidates.push([eq, 1, 0, `${eq}/p`, "on", null]);
    plan.oats.push([eq, `${eq}/o`]);
  });
  const db = await openCore(engine, points, samples);
  try {
    const rows = await db.query(renderMechBins(dialectOf(engine), plan));
    const out = new Map(specs.map((s) => [s.key, MECH_OAT_BIN_LABELS.map(() => 0)]));
    for (const r of rows) out.get(specs[Number(String(r.equipment_id).slice(1))].key)[Number(r.bin)] = Number(r.on_ms) / 3600000;
    return out;
  } finally {
    await db.close();
  }
}

/**
 * Economizer rows (the chart points) and the per-equip metrics from one equip's aligned grid
 * g = { t, cols: { outdoor_air_intake_temperature, return_air_temperature, mixed_air_temperature, fan, discharge_air_temperature, damper } }. Every value is computed by economizer_points.sql /
 * economizer_metrics.sql; discharge_air_temperature only passes through for display. Rows keep the view's shape.
 */
async function econFromGrid(engine, g) {
  const t = g.t, roleOf = { fan: "fan", outdoor_air_intake_temperature: "oat", return_air_temperature: "return_air_temperature", mixed_air_temperature: "mixed_air_temperature", damper: "damper_position" };
  const points = [], samples = [], roles = [];
  for (const [col, role] of Object.entries(roleOf)) {
    const v = g.cols[col];
    if (!v) continue;
    points.push({ point_key: col, equipment_id: "E", role });
    roles.push(["E", role, col]);
    for (let j = 0; j < t.length; j++) if (v[j] != null && Number.isFinite(Number(v[j]))) samples.push([col, t[j], Number(v[j])]);
  }
  if (!roles.some((r) => r[1] === "fan") || !roles.some((r) => r[1] === "oat") || !roles.some((r) => r[1] === "return_air_temperature")) {
    return { rows: [], summary: { n: 0, nIdent: 0, medianResid: null, maeResid: null } };
  }
  const eng = dialectOf(engine);
  const db = await openCore(engine, points, samples);
  try {
    const discharge_air_temperature = new Map((g.cols.discharge_air_temperature || []).map((v, j) => [t[j], v]));
    const pts = await db.query(renderEconomizerPoints(eng, roles));
    const rows = pts.filter((r) => r.mixed_air_temperature != null).map((r) => {
      const ts = Number(r.t), resid = r.mat_resid == null ? null : Number(r.mat_resid);
      return { t: ts, oa: Number(r.oat), return_air_temperature: Number(r.return_air_temperature), mixed_air_temperature: Number(r.mixed_air_temperature), discharge_air_temperature: discharge_air_temperature.get(ts) ?? null,
        damperPct: r.damper_position == null ? null : Number(r.damper_position), dOR: Number(r.d_or), dMR: Number(r.d_mr),
        ident: !!Number(r.identifiable), oaFrac: r.oa_frac_pct == null ? null : Number(r.oa_frac_pct),
        matPred: resid == null ? null : Number(r.mixed_air_temperature) - resid, matResid: resid };
    });
    const m = (await db.query(renderEconomizer(eng, roles)))[0];
    const summary = m ? { n: Number(m.n_fan_on), nIdent: Number(m.n_identifiable),
      medianResid: m.median_resid == null ? null : Number(m.median_resid), maeResid: m.mae_resid == null ? null : Number(m.mae_resid) }
      : { n: 0, nIdent: 0, medianResid: null, maeResid: null };
    return { rows, summary };
  } finally {
    await db.close();
  }
}

/**
 * As-of age limit for the web reading, ms: max(1.5 x median web interval, 2 x median BAS interval), each over its
 * non-null samples (weather_resolver.default_web_max_age_seconds).
 */
function webMaxAgeMs(t, bas, web) {
  const medianStep = (v) => {
    const ts = t.filter((_, j) => v[j] != null && Number.isFinite(Number(v[j])));
    if (ts.length < 2) return 0;
    const d = ts.slice(1).map((x, j) => x - ts[j]).sort((a, b) => a - b), m = d.length >> 1;
    return d.length % 2 ? d[m] : (d[m - 1] + d[m]) / 2;
  };
  return Math.max(1.5 * medianStep(web), 2 * medianStep(bas));
}

/**
 * BAS vs web outdoor air from one aligned grid g = { t, cols: { bas, web } } (degC): the paired samples
 * (bas_vs_web_points.sql) and their statistics (bas_vs_web_oat.sql). Returns { rows: [{t, bas, web, d}], band,
 * stats: { n, bias, mae, maxAbs, withinBand } }. maxAgeMs overrides the as-of limit (default webMaxAgeMs).
 */
async function basFromGrid(engine, g, { bandC = BAS_WEB_BAND_C, maxAgeMs = null } = {}) {
  const t = g.t, empty = { rows: [], band: bandC, stats: { n: 0, bias: null, mae: null, maxAbs: null, withinBand: null } };
  const bas = g.cols.bas || [], web = g.cols.web || [];
  const samples = [];
  for (const [key, v] of [["bas", bas], ["web", web]]) {
    for (let j = 0; j < t.length; j++) if (v[j] != null && Number.isFinite(Number(v[j]))) samples.push([key, t[j], Number(v[j])]);
  }
  if (!samples.some((s) => s[0] === "bas") || !samples.some((s) => s[0] === "web")) return empty;
  const eng = dialectOf(engine);
  const pairs = [["E", "bas", "web", Math.floor(maxAgeMs == null ? webMaxAgeMs(t, bas, web) : maxAgeMs)]];
  const db = await openCore(engine, [{ point_key: "bas", equipment_id: "E", role: "outdoor_air_intake_temperature" },
    { point_key: "web", equipment_id: null, role: "weather_service_air_temperature" }], samples);
  try {
    const rows = (await db.query(renderBasWebPoints(eng, pairs))).map((r) =>
      ({ t: Number(r.t), bas: Number(r.bas), web: Number(r.web), d: Number(r.d) }));
    const s = (await db.query(renderBasWeb(eng, pairs, { bandC })))[0];
    if (!s) return { ...empty, rows };
    const n = Number(s.n);
    return { rows, band: bandC, stats: { n, bias: Number(s.bias), mae: Number(s.mae), maxAbs: Number(s.max_abs),
      withinBand: Number(s.n_within) / n } };
  } finally {
    await db.close();
  }
}

module.exports = {
  runtimeFromGrid, motorFromGrid, zoneBandFromGrid, renderZoneBand, boxPlotFromGrid, renderBoxPlot, BOX_MIN_SAMPLES, ZONE_BAND_MIN_ZONES, renderRuntimeSkipped, motorRoles, mechFromGrid, econFromGrid, basFromGrid, webMaxAgeMs, renderBasWebPoints,
  TS_MS, MECH_OAT_BIN_EDGES_C, MECH_OAT_BIN_LABELS, ELAPSED_MAX_GAP_SECONDS, ECON_DIAG_DT_MIN_C, BAS_WEB_BAND_C,
  pyRepr, inline, render, renderRuntime, renderZoneFraction, minValidZones, ZONE_MIN_VALID_SHARE, renderMechBins, renderEconomizer, renderEconomizerPoints, renderBasWeb, openCore,
};
