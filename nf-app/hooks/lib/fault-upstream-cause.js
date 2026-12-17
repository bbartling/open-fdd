"use strict";
/**
 * Post-rule mechanical upstream fault linkage (#2032), layer 2.
 * Walks Haystack feeder refs (airRef, chilledWaterRef, hotWaterRef, isFedBy, feeds) on the NF model.
 * Rules are untouched; fault hours stay as written.
 *
 * @typedef {{ equipment_id: string, rule_id: string, series_id: string, sensor_role: string, ts_start: number, ts_end: number }} UpInterval
 */

const faultCorrelation = require("./fault-correlation.js");
const settings = require("./settings.js");

/** @param {string} ref */
function refId(ref) {
  return String(ref ?? "").trim().replace(/^@/, "");
}

/**
 * @param {any[]} equips
 * @param {(rec: any) => string[]} kindsOf
 * @param {(rec: any) => string} idOf
 */
function buildFeederMap(equips, kindsOf, idOf, assumeSingle = true) {
  const byId = new Map();
  for (const rec of equips) {
    const id = idOf(rec);
    byId.set(id, rec);
    const dis = (rec.attrs || {}).dis;
    if (dis) byId.set(refId(dis), rec);
    if (rec.uuid) byId.set(rec.uuid, rec);
  }
  const siteOf = (rec) => (rec.attrs || {}).siteRef || "";
  const findTarget = (site, selfId, target) => {
    const t = refId(target);
    if (!t) return null;
    for (const rec of equips) {
      if (siteOf(rec) !== site) continue;
      const id = idOf(rec);
      if (id === selfId) continue;
      const names = new Set([id, refId((rec.attrs || {}).dis), rec.uuid].filter(Boolean));
      if (names.has(t)) return id;
    }
    return byId.has(t) ? idOf(byId.get(t)) : null;
  };

  const direct = new Map();
  for (const rec of equips) {
    const id = idOf(rec);
    const site = siteOf(rec);
    const attrs = rec.attrs || {};
    const ups = [];
    for (const refName of ["airRef", "chilledWaterRef", "hotWaterRef"]) {
      const hit = findTarget(site, id, attrs[refName]);
      if (hit) ups.push(hit);
    }
    for (const raw of String(attrs.isFedBy || "").split(",")) {
      const hit = findTarget(site, id, raw);
      if (hit) ups.push(hit);
    }
    for (const feeder of equips) {
      if (siteOf(feeder) !== site || idOf(feeder) === id) continue;
      const feeds = String((feeder.attrs || {}).feeds || "").split(",").map(refId).filter(Boolean);
      const mine = new Set([id, refId(attrs.dis), rec.uuid].filter(Boolean));
      if (feeds.some((f) => mine.has(f))) ups.push(idOf(feeder));
    }
    const kinds = kindsOf(rec);
    if (assumeSingle && kinds.includes("vav") && !attrs.airRef) {
      const ahus = equips.filter((e) => siteOf(e) === site && kindsOf(e).includes("ahu"));
      if (ahus.length === 1) ups.push(idOf(ahus[0]));
    }
    direct.set(id, [...new Set(ups)]);
  }
  return direct;
}

/**
 * @param {string} equipId
 * @param {Map<string, string[]>} direct
 * @param {number} maxHops
 * @returns {{ id: string, hop: number }[]}
 */
function ancestors(equipId, direct, maxHops) {
  const best = new Map([[equipId, 0]]);
  const out = [];
  /** @type {[string, number][]} */
  const queue = [[equipId, 0]];
  while (queue.length) {
    const entry = queue.shift();
    if (!entry) break;
    const cur = entry[0];
    const hop = entry[1];
    if (hop !== best.get(cur)) continue;
    for (const up of direct.get(cur) || []) {
      const nh = hop + 1;
      if (nh > maxHops || nh >= (best.get(up) ?? maxHops + 1)) continue;
      if (!best.has(up)) {
        best.set(up, nh);
        out.push({ id: up, hop: nh });
        queue.push([up, nh]);
      }
    }
  }
  return out.sort((a, b) => a.hop - b.hop || a.id.localeCompare(b.id));
}

function overlap(a0, a1, b0, b1) {
  const start = Math.max(a0, b0);
  const end = Math.min(a1, b1);
  return end > start ? [start, end] : null;
}

/**
 * @param {UpInterval[]} intervals
 * @param {Map<string, string[]>} feederMap
 */
function linkIntervals(intervals, feederMap) {
  const grouped = new Map();
  for (const row of mergeIslands(intervals)) {
    const key = row.equipment_id;
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(row);
  }
  const links = [];
  for (const symptom of mergeIslands(intervals)) {
    const ups = ancestors(symptom.equipment_id, feederMap, 16);
    for (const { id: upEquip } of ups) {
      if (upEquip === symptom.equipment_id) continue;
      for (const upstream of grouped.get(upEquip) || []) {
        const ov = overlap(symptom.ts_start, symptom.ts_end, upstream.ts_start, upstream.ts_end);
        if (!ov) continue;
        links.push({
          downstream_equipment_id: symptom.equipment_id,
          downstream_rule_id: symptom.rule_id,
          downstream_series_id: symptom.series_id || "",
          upstream_equipment_id: upEquip,
          upstream_rule_id: upstream.rule_id,
          upstream_series_id: upstream.series_id || "",
          overlap_start: ov[0],
          overlap_end: ov[1],
        });
      }
    }
  }
  return links.sort((a, b) =>
    a.downstream_equipment_id.localeCompare(b.downstream_equipment_id)
      || a.downstream_rule_id.localeCompare(b.downstream_rule_id)
      || a.upstream_equipment_id.localeCompare(b.upstream_equipment_id)
      || a.overlap_start - b.overlap_start);
}

/** @param {UpInterval[]} intervals */
function mergeIslands(intervals) {
  const groups = new Map();
  for (const row of intervals) {
    const key = `${row.equipment_id}\0${row.rule_id}\0${row.series_id || ""}\0${row.sensor_role || ""}`;
    if (!groups.has(key)) groups.set(key, []);
    const start = Number(row.ts_start);
    const end = Number(row.ts_end);
    if (end > start) groups.get(key).push([start, end]);
  }
  const out = [];
  for (const [key, spans] of groups) {
    const [equip, rule, series] = key.split("\0");
    spans.sort((a, b) => a[0] - b[0]);
    let curS = spans[0][0], curE = spans[0][1];
    const merged = [];
    for (const [s, e] of spans.slice(1)) {
      if (s > curE) {
        merged.push([curS, curE]);
        curS = s;
        curE = e;
      } else curE = Math.max(curE, e);
    }
    merged.push([curS, curE]);
    for (const [ts_start, ts_end] of merged) {
      out.push({ equipment_id: equip, rule_id: rule, series_id: series, sensor_role: "", ts_start, ts_end });
    }
  }
  return out;
}

function indexLinks(rows) {
  const grouped = new Map();
  for (const row of rows || []) {
    const key = `${row.downstream_equipment_id}\0${row.downstream_rule_id}\0${row.downstream_series_id || ""}`;
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(row);
  }
  const out = new Map();
  for (const [key, list] of grouped) {
    const causes = new Map();
    for (const row of list) {
      const ck = `${row.upstream_equipment_id}\0${row.upstream_rule_id}\0${row.upstream_series_id || ""}`;
      const start = faultCorrelation.isoEpoch(row.overlap_start);
      const end = faultCorrelation.isoEpoch(row.overlap_end);
      const prev = causes.get(ck);
      if (!prev) {
        causes.set(ck, {
          equipment_id: String(row.upstream_equipment_id),
          rule_id: String(row.upstream_rule_id),
          subject_point_id: String(row.upstream_series_id || "") || null,
          overlap_start: start,
          overlap_end: end,
        });
      } else {
        if (start < prev.overlap_start) prev.overlap_start = start;
        if (end > prev.overlap_end) prev.overlap_end = end;
      }
    }
    out.set(key, {
      kind: "mechanical_upstream",
      causes: [...causes.values()].sort((a, b) =>
        a.equipment_id.localeCompare(b.equipment_id) || a.rule_id.localeCompare(b.rule_id)),
    });
  }
  return out;
}

/**
 * @param {any[]} records
 * @param {any[]} dbRows
 * @param {any[]} links
 */
function applyLinks(records, dbRows, links) {
  const index = indexLinks(links);
  for (const rec of records || []) {
    if (!rec || rec.layer !== "model" || !rec.attrs) continue;
    const payload = index.get(`${rec.attrs.equipRef}\0${rec.attrs.ruleRef}\0${rec.attrs.sensorRef || ""}`);
    if (payload) rec.attrs.fddUpstreamCause = JSON.stringify(payload);
  }
  for (const row of dbRows || []) {
    const payload = index.get(`${row.equipment_id}\0${row.rule_id}\0${row.subject_key || ""}`);
    if (!payload) continue;
    row.diagnostics = Object.assign({}, row.diagnostics || {}, { upstream_cause: payload });
  }
}

/**
 * @param {any} model
 * @param {any} shared
 * @param {UpInterval[]} intervals
 * @param {any} rawConfig
 */
function linkFromModel(model, shared, intervals, rawConfig) {
  if (!intervals.length) return [];
  const config = settings.normalizeConfig(rawConfig || {});
  const equips = model.equips || [];
  const kindsOf = (rec) => shared.equipKinds(rec, shared.catalog);
  const idOf = (rec) => shared.idOf(rec);
  const assumeSingle = config.assumeSingleFeeder !== false;
  const feederMap = buildFeederMap(equips, kindsOf, idOf, assumeSingle);
  return linkIntervals(intervals, feederMap);
}

module.exports = {
  buildFeederMap,
  linkIntervals,
  linkFromModel,
  applyLinks,
  mergeIslands,
};