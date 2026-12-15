"use strict";
/** Collapse duplicate (equipment_id, timestamp_utc) history rows at load (#1904). Twin: open_fdd.parity.history_dedup. */

const quoteId = (s) => '"' + String(s).replace(/"/g, '""') + '"';

function dedupSelectSql(columns, { source = "history", quote = quoteId } = {}) {
  const roles = columns.filter((c) => c.name !== "equipment_id" && c.name !== "timestamp_utc");
  const parts = [quote("equipment_id"), quote("timestamp_utc")];
  for (const col of roles) {
    const name = quote(col.name);
    parts.push(`max(${name}) AS ${name}`);
  }
  return `SELECT ${parts.join(", ")}\nFROM ${source}\nGROUP BY ${quote("equipment_id")}, ${quote("timestamp_utc")}`;
}

function dedupSensorSelectSql(columns, { source = "sensor_history", quote = quoteId } = {}) {
  const q = quote;
  return (
    `SELECT ${q("equipment_id")}, ${q("series_id")}, max(${q("sensor_role")}) AS ${q("sensor_role")}, ` +
    `max(${q("unit")}) AS ${q("unit")}, ${q("timestamp_utc")}, max(${q("value")}) AS ${q("value")}\n` +
    `FROM ${source}\nGROUP BY ${q("equipment_id")}, ${q("series_id")}, ${q("timestamp_utc")}`
  );
}

/** Replace session ``history`` (and ``sensor_history`` when present) with deduped rows. */
async function replaceHistoryDedup(conn, packColumns, { run, hasSensor = false }) {
  const histSpec = packColumns.history || [];
  if (!histSpec.length) return;
  await run(`CREATE OR REPLACE TEMP TABLE history AS ${dedupSelectSql(histSpec)}`);
  if (!hasSensor) return;
  const sensorSpec = packColumns.sensor_history || [];
  if (!sensorSpec.length) return;
  await run(`CREATE OR REPLACE TEMP TABLE sensor_history AS ${dedupSensorSelectSql(sensorSpec)}`);
}

module.exports = { dedupSelectSql, dedupSensorSelectSql, replaceHistoryDedup, quoteId };
