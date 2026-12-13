"use strict";
/**
 * Post-rule fault correlation (layer 1). The SELECT is pack.fault_correlation_sql
 * (sql/fdd/fault_correlation.sql). DuckDB and Timescale run that text. Rules are not modified.
 *
 * @typedef {{ equipment_id: string, rule_id: string, series_id: string, sensor_role: string, ts_start: number, ts_end: number }} CorrInterval
 * @typedef {{ rule_id: string, role: string }} CorrRole
 */

const CAUSE_RULES = Object.freeze(["SV-RANGE", "SV-FLATLINE", "SV-SPIKE"]);

/** @param {unknown} value */
function sqlLiteral(value) {
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new Error("non-finite correlation timestamp");
    return String(value);
  }
  return "'" + String(value).replace(/'/g, "''") + "'";
}

/**
 * @param {string} table
 * @param {string[]} columns
 * @param {unknown[][]} rows
 */
function insertStatements(table, columns, rows) {
  const out = [];
  for (let i = 0; i < rows.length; i += 400) {
    const values = rows.slice(i, i + 400).map((row) => "(" + row.map(sqlLiteral).join(", ") + ")").join(", ");
    out.push(`INSERT INTO ${table} (${columns.join(", ")}) VALUES ${values}`);
  }
  return out;
}

/**
 * @param {{ rules?: { id?: string, rule_id?: string, required_roles?: string[], optional_roles?: string[] }[] }} catalog
 * @returns {CorrRole[]}
 */
function rolesFromCatalog(catalog) {
  const rules = (catalog && catalog.rules) || [];
  const seen = new Set();
  const out = [];
  for (const rule of rules) {
    const rid = rule.id || rule.rule_id || "";
    if (!rid || CAUSE_RULES.includes(rid)) continue;
    for (const role of [...(rule.required_roles || []), ...(rule.optional_roles || [])]) {
      if (!role) continue;
      const key = `${rid}\0${role}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ rule_id: rid, role });
    }
  }
  return out;
}

/**
 * Confirmed timeline samples -> half-open fault intervals.
 * @param {string} ruleId
 * @param {any[]} rows
 * @param {string} [equipmentId]
 * @returns {CorrInterval[]}
 */
function intervalsFromTimeline(ruleId, rows, equipmentId) {
  const out = [];
  for (const row of rows || []) {
    if (equipmentId != null && row.equipment_id != null && row.equipment_id !== equipmentId) continue;
    if (Number(row.confirmed) !== 1) continue;
    const held = Number(row.held_seconds);
    const start = Number(row.ts_epoch != null ? row.ts_epoch : row.ts_start);
    if (!(held > 0) || !Number.isFinite(start)) continue;
    out.push({
      equipment_id: row.equipment_id || equipmentId || "",
      rule_id: ruleId,
      series_id: row.series_id || "",
      sensor_role: row.sensor_role || "",
      ts_start: start,
      ts_end: start + held,
    });
  }
  return out;
}

/** @param {number} seconds */
function isoEpoch(seconds) {
  const ms = Math.round(Number(seconds) * 1000);
  const text = new Date(ms).toISOString();
  return text.endsWith(".000Z") ? text.slice(0, -5) + "Z" : text;
}

/**
 * @param {any[]} rows
 * @returns {Map<string, { kind: "secondary_symptom", causes: any[] }>}
 */
function indexLinks(rows) {
  const grouped = new Map();
  for (const row of rows || []) {
    const key = `${row.symptom_rule_id}\0${row.symptom_series_id || ""}`;
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(row);
  }
  const out = new Map();
  for (const [key, list] of grouped) {
    const causes = new Map();
    for (const row of list) {
      const ck = `${row.cause_rule_id}\0${row.role}\0${row.cause_series_id || ""}`;
      const start = isoEpoch(row.overlap_start);
      const end = isoEpoch(row.overlap_end);
      const prev = causes.get(ck);
      if (!prev) {
        causes.set(ck, {
          rule_id: String(row.cause_rule_id), role: String(row.role), series_id: String(row.cause_series_id || ""),
          overlap_start: start, overlap_end: end,
        });
      } else {
        if (start < prev.overlap_start) prev.overlap_start = start;
        if (end > prev.overlap_end) prev.overlap_end = end;
      }
    }
    out.set(key, {
      kind: "secondary_symptom",
      causes: [...causes.values()].sort((a, b) => a.rule_id.localeCompare(b.rule_id) || a.role.localeCompare(b.role) || a.series_id.localeCompare(b.series_id)),
    });
  }
  return out;
}

/**
 * Write fddCorrelation on model result records and diagnostics.correlation on fdd.rule_result rows.
 * Fault hours already stored on those records are not changed.
 * @param {any[]} records
 * @param {any[]} dbRows
 * @param {any[]} links
 */
function applyLinks(records, dbRows, links) {
  const index = indexLinks(links);
  for (const rec of records || []) {
    if (!rec || rec.layer !== "model" || !rec.attrs) continue;
    const payload = index.get(`${rec.attrs.ruleRef}\0${rec.attrs.sensorRef || ""}`);
    if (payload) rec.attrs.fddCorrelation = JSON.stringify(payload);
  }
  for (const row of dbRows || []) {
    const payload = index.get(`${row.rule_id}\0${row.subject_key || ""}`);
    if (!payload) continue;
    row.diagnostics = Object.assign({}, row.diagnostics || {}, { correlation: payload });
  }
  return index;
}

/**
 * @param {{ kind: string, exec: (sql: string) => Promise<any[]> }} engine
 * @param {string} sql
 * @param {CorrInterval[]} intervals
 * @param {CorrRole[]} roles
 */
async function correlate(engine, sql, intervals, roles) {
  if (engine.kind === "duckdb") {
    await engine.exec(
      "CREATE OR REPLACE TEMP TABLE corr_timeline ("
      + "equipment_id VARCHAR, rule_id VARCHAR, series_id VARCHAR, sensor_role VARCHAR, ts_start DOUBLE, ts_end DOUBLE)");
    await engine.exec("CREATE OR REPLACE TEMP TABLE corr_rule_role (rule_id VARCHAR, role VARCHAR)");
  } else {
    await engine.exec("DROP TABLE IF EXISTS corr_timeline");
    await engine.exec("DROP TABLE IF EXISTS corr_rule_role");
    await engine.exec(
      "CREATE TEMP TABLE corr_timeline ("
      + "equipment_id text, rule_id text, series_id text, sensor_role text, ts_start double precision, ts_end double precision)");
    await engine.exec("CREATE TEMP TABLE corr_rule_role (rule_id text, role text)");
  }
  const timelineRows = intervals.map((row) => [row.equipment_id, row.rule_id, row.series_id || "", row.sensor_role || "", row.ts_start, row.ts_end]);
  const roleRows = roles.map((row) => [row.rule_id, row.role]);
  for (const stmt of insertStatements("corr_timeline", ["equipment_id", "rule_id", "series_id", "sensor_role", "ts_start", "ts_end"], timelineRows)) {
    await engine.exec(stmt);
  }
  for (const stmt of insertStatements("corr_rule_role", ["rule_id", "role"], roleRows)) {
    await engine.exec(stmt);
  }
  const raw = await engine.exec(sql);
  return (raw || []).map((row) => ({
    equipment_id: String(row.equipment_id),
    symptom_rule_id: String(row.symptom_rule_id),
    symptom_series_id: String(row.symptom_series_id || ""),
    role: String(row.role),
    cause_rule_id: String(row.cause_rule_id),
    cause_series_id: String(row.cause_series_id || ""),
    overlap_start: Number(row.overlap_start),
    overlap_end: Number(row.overlap_end),
  }));
}

module.exports = {
  CAUSE_RULES, rolesFromCatalog, intervalsFromTimeline, correlate, indexLinks, applyLinks, isoEpoch,
};
