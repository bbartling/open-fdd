// Open-FDD rule runner (ADR-014 slice 3). Scheduled NF hook, no point bindings.
//
// Each run, for every Haystack equip in NF's model layer:
//   1. bind rule roles to the equip's points (static/fdd.js — the exact code the FDD tab runs)
//   2. read the bound points' history from NF, resampled server side to the pack's grid
//      (GET /api/v1/point/data …&window=300s&method=AVERAGE) for the trailing window
//      (values are brought to the role's declared scale first: SI by unit, fraction 0-1, boolean 0/1; see siPlan)
//   3. run every runnable rule of the SQL pack (sql/fdd → rules/pack-*.json) in an
//      embedded engine: server-side Node DuckDB (@duckdb/node-api) over Parquet, or Timescale on the Timescale build.
//   4. write one result point per (site, equip, rule): automation layer (history) + model layer (all queued, then
//      flushed in batches at the end of the run: one UpdatePoints + one AddData call per chunk, see flushWrites)
//      (Haystack tags fault/ruleRef/equipRef/siteRef), value = fault % of covered time
//      (metric rules: their first declared output), trended every run.
//
// Result identity (site scoped): the uuid is derived from resultKey(equip) + rule id, where the key is the equip
// record's own NF uuid when it has one (stable across renames of the equip id or the site, and unique across sites),
// else "site:<siteRef>:<equip id>". Equip ids alone are NOT unique across sites. MIGRATION (5.0.0 -> 5.0.1): 5.0.0
// derived the uuid from "<equip id>:<rule id>" only, so those old result points are not reused and not touched; new
// points appear next to them. The operator can delete the old ones (application_id open-fdd, no siteRef-scoped name,
// no fddStatus attribute) once the new ones are trending. Nothing is deleted automatically.
//
// FAULT TIMELINE (5.0.3). fault_pct is a rolling number (one value per run over the trailing window): a fault that
// cleared an hour ago still shows a percentage, and it says nothing about WHEN. So every fault rule whose pack entry has
// a timeline_sql (68 of 77; see scripts/nf/build_sql_pack.py) also publishes a per-timestamp series on a SECOND result
// point per (equip, rule): markers point,his,fault_timeline (deliberately NOT `fdd`/`fault`, so the FDD results table
// and the old fault_pct lookups never see it), uuid = nameUuid("<resultKey>:<rule id>:timeline"), same ruleRef /
// equipRef / siteRef (+ equipUuid) attributes. Each sample is the rule's own confirmed flag at that history timestamp:
//   1 = confirmed fault, 0 = assessed and ok, NOT WRITTEN = not assessed (last sample, a gap longer than MAX_GAP_HOURS,
//   or a REQUIRED input of the rule missing at that timestamp). Unknown is never written as 0.
// Append-only: a run writes only samples newer than the point's attribute fddTimelineThrough (ISO, the newest sample
// written so far; advanced only after the AddData call that carried them succeeded), so nothing is written twice and
// NF is never asked to overwrite. The first run writes the whole trailing window. A rule without a timeline_sql
// (ratio / count / window-statistic rules) keeps only its per-run status sample.
// The fault_pct point, its uuid and its meaning are unchanged (FDD table, BACnet export, 5.0.1/5.0.2 readers).
//
// FAULT CORRELATION (layer 1). After the timelines for one equipment are computed, a portable SQL statement
// (pack.fault_correlation_sql) links a downstream fault to an overlapping SV-RANGE, SV-FLATLINE or SV-SPIKE fault
// on a role that rule reads. The link is stored as fddCorrelation on the result point and as diagnostics.correlation
// on fdd.rule_result. The downstream fault hours and timeline stay as the rule wrote them. No equipment feeds walk.
//
// UPSTREAM CAUSE (layer 2, #2032). After all equipment in the run, fault-upstream-cause.js walks feeder topology
// (airRef / plant refs / isFedBy / feeds) and links overlapping downstream faults to upstream equipment faults.
// Stored as fddUpstreamCause on the result point and diagnostics.upstream_cause on fdd.rule_result. Rules unchanged.
//
// OCCUPANCY (5.0.3). A runnable rule that lists occupancy_status as OPTIONAL (VAV-1, ...) and has no bound occupancy_status point gets
// occupancy_status synthesized onto its history rows before the SQL runs, from the site's saved weekly occupancy calendar
// (OCC-CALENDAR in fdd.rule_config, the Overview editor; #1636), else the app option `schedule` (the same document as
// JSON), else the site's NF schedule (read only, static/schedule.js: a schedule that targets the site's occupancy
// point, holidays included), else the default calendar (Mon-Fri 07:00-17:00, Sat/Sun 09:00-13:00), in the site timezone: 1 = occupied, 0 = unoccupied (the SQL treats <= 0.05 as
// unoccupied). The source lands in the result attributes as fddOccSource = point | calendar | schedule | default
// (rules with occupancy_status REQUIRED, e.g. VAV-2, are untouched: no point, no run). The timescale engine writes the
// synthesized occupancy_status into its session history table after loading (engine.occupancy).
//
// Result contract (typed, unknown is never healthy):
//   fault rule   = pack output_columns contain fault_pct or fault_hours. Published value = fault_pct (unit %) else
//                  fault_hours (unit h). covered_hours null/0 -> fddStatus "not-assessed", NO numeric value written.
//                  Otherwise fddStatus "ok" (0) or "fault" (> 0) and fddCoverageHours. Always keeps the fault marker.
//   metric rule  = every other rule. Publishes its first declared output column (0 is a valid value), markers
//                  point,his,metric,fdd, unit = the column's SI unit (static/fdd.js FDD_METRIC_UNITS; #1775).
//   stale        = a previously published result point whose rule could not be refreshed this run (no history,
//                  roles missing, rule error): its record gets fddStatus "stale" + fddReason, no new value.
//   Every model record also carries fddLastRun (ISO). Any rule error makes the hook throw at the very end, after
//   everything else was written, so NF records the run as failed.
//   LOUD FAILURE (5.0.5, #1550). A run that had eligible equips (results published before, or rules runnable now) but
//   freshly assessed none of them (ok + fault = 0) also throws, never STATE_SUCCESS with nothing written. Each equip
//   that produced nothing says why, and stale results carry the same reason: "required roles missing" | "unit unusable" |
//   "no input data in window (newest sample at <ISO>)" | "rule error: ...". The log always has the engine, the data
//   window, the newest input sample (engine source and NF latest value) and eligible / evaluated / written / skipped /
//   stale counts (summary.eligible, .skipped, .stale_reasons, .source_freshness, .window, .failure).
//
// Nothing site-specific: sites, equips, points and units all come from NF.
// config (hook settings, all optional). NF stores these as app OPTIONS and passes them as ctx.config (scalars only:
// see lib/settings.js; a string value such as "24" or a JSON string for timescale is converted):
//   engine        "auto" | "duckdb" | "timescale"
//                 auto: Timescale when this is the Timescale build or the timescale option is set, otherwise DuckDB.
//                 sqlite and pglite were removed: naming either fails the run and names duckdb. There is no fallback and no WASM engine.
//                 On the DuckDB build, if @duckdb/node-api does not load, the run logs the error and does not run rules.
//                 With the option timescale set, duckdb reads the saved tuning (fdd.rule_config) from it like the timescale engine.
//   duckdbMemoryLimit  DuckDB memory cap, e.g. "96MB" on a 1 GB Pi (default: none); duckdbThreads  DuckDB threads (default: all cores). Engine duckdb only
//   timescale     the NF Timescale connection: JSON {"host","port","database","user","password"} or a postgres:// URL
//   windowHours   trailing window per run (default 24)
//   weather       false = web weather is OFF (#1552): weather points are ignored (they are stale leftovers), rules that read
//                 weather_service_air_temperature use the equip's own outside-air sensor when tagged, else skip with a reason (alias weatherEnabled)
//   timezone      IANA zone (e.g. America/Chicago) for the occupancy schedule when the model site has no tz (#1587)
//   equips        list of equip ids to limit a run to (default: every equip)
//   dryRun        true → compute and log, write nothing
//   bacnet        { enabled: true, firstInstance: 1000 } → fault count per equip as an AV on
//                 NF's BACnet server (off by default; see exportToBacnet)
const fs = require('fs');
const os = require('os');
const path = require('path');
const vm = require('vm');
const crypto = require('crypto');
// Units: FDD math is SI only. Every NF history value goes through toSI() before the rules see it.
const ofddUnits = require('../static/units.js');

const APP_ID = 'open-fdd';
const STATIC = path.join(__dirname, '..', 'static');
const RULES = path.join(__dirname, '..', 'rules');
const { queryPoints } = require('./lib/paging.js');
const settings = require('./lib/settings.js');
const roleLimits = require('./lib/role-limits.js');
const ruleTuning = require('./lib/rule-tuning.js');
const zoneBand = require('./lib/zone-band.js');
const SA = require('./lib/sql-analytics.js');
const engineBuild = require('./lib/engine-build.js');
const faultCorrelation = require('./lib/fault-correlation.js');
const faultUpstreamCause = require('./lib/fault-upstream-cause.js');
// ---- shared code with the UI ------------------------------------------------------
/** model.js + fdd.js run unchanged in a sandbox: one binding implementation for UI and hook. */
function loadShared() {
  const ctx = vm.createContext({ console });
  for (const f of ['model.js', 'fdd.js', 'run-proof.js']) {
    vm.runInContext(fs.readFileSync(path.join(STATIC, f), 'utf8'), ctx, { filename: f });
  }
  const get = (n) => vm.runInContext(n, ctx);
  return {
    toPoint: get('toPoint'), idOf: get('idOf'), has: get('has'), equipRules: get('equipRules'),
    bindRoles: get('bindRoles'), equipPool: get('equipPool'), resolveRunProof: get('resolveRunProof'), equipKinds: get('equipKinds'), runProofFeeders: get('runProofFeeders'),
    singleAhuRecord: get('singleAhuRecord'),
    ENTITY_TYPES: get('ENTITY_TYPES'),
    catalog: JSON.parse(fs.readFileSync(path.join(STATIC, 'fdd-catalog.json'), 'utf8')),
  };
}

// duckdb and timescale run the Postgres pack. duckdb's fdd.* helpers are macros (pack.duckdb_helpers_sql).
const PACK_FILE = { timescale: 'pack-postgres.json', duckdb: 'pack-postgres.json' };
const loadPack = (kind) => JSON.parse(fs.readFileSync(path.join(RULES, PACK_FILE[kind]), 'utf8'));

// ---- NF reads -----------------------------------------------------------------------
const errText = (e) => (e && (e.message || (e.response && JSON.stringify(e.response.data)))) || String(e);

// Every point/query goes through the shared pager (lib/paging.js): NF pages by pageOffset + totalCount, not only by a
// next-page token (#1550). It throws a PagingError rather than ever returning a truncated list.
const queryAll = (http, body) => queryPoints(http, body);

async function loadModel(http, shared) {
  const recs = await queryAll(http, { layer: 'model' });
  const of = (t) => recs.filter((r) => r.pointType === t);
  const model = { sites: of('SITE'), equips: of('EQUIPMENT'), devices: of('DEVICE'), points: [], results: new Map(), timelines: new Map(),
    read: { records: recs.length, total: /** @type {any} */ (recs).totalCount, sitePointQueries: 0 } };
  // result points published by earlier runs (model-layer records), by uuid; used to mark them stale
  for (const r of recs) {
    const a = r.attrs || {};
    if (r.uuid && a.ruleRef && /(^|,)fdd(,|$)/.test(String(a.markers || ''))) model.results.set(r.uuid, r);
    if (r.uuid && a.ruleRef && /(^|,)fault_timeline(,|$)/.test(String(a.markers || ''))) model.timelines.set(r.uuid, r);
  }
  for (const s of model.sites) {
    const pts = await queryAll(http, { layer: 'default', structuredQuery: { field: { property: 'siteRef', text: shared.idOf(s) } } });
    model.read.sitePointQueries++;
    model.points.push(...pts.filter((r) => !shared.ENTITY_TYPES.includes(r.pointType)).map(shared.toPoint));
  }
  return model;
}

const scalar = (v) => {
  if (!v) return null;
  for (const k of ['double', 'real', 'unsigned', 'signed', 'enumerated']) if (v[k] != null) return Number(v[k]);
  if (v.boolean != null) return v.boolean === true || v.boolean === 'true' ? 1 : 0;
  return null;
};

/** {uuid: Map(bucketMs -> value)} on the pack grid, NF resamples (AVERAGE per window). */
async function fetchHistory(http, uuids, fromMs, toMs, stepSec) {
  const out = Object.fromEntries(uuids.map((u) => [u, new Map()]));
  for (let i = 0; i < uuids.length; i += 20) {
    const chunk = uuids.slice(i, i + 20);
    const qs = chunk.map((u) => 'uuids=' + encodeURIComponent(u)).join('&')
      + `&from=${new Date(fromMs).toISOString()}&to=${new Date(toMs).toISOString()}&window=${stepSec}s&method=AVERAGE`;
    const { data } = await http.get('/api/v1/point/data?' + qs);
    for (const series of (data && data.data) || []) {
      const m = out[series.uuid];
      if (!m) continue;
      for (const s of series.values || []) {
        const v = scalar(s);
        if (v == null || !Number.isFinite(v) || !s.ts) continue;
        const t = Date.parse(String(s.ts).replace(/(\.\d{3})\d+/, '$1'));
        m.set(Math.floor(t / (stepSec * 1e3)) * stepSec * 1e3, v);
      }
    }
  }
  return out;
}

// ---- input freshness (#1550) ------------------------------------------------------------
const tsMs = (ts) => { const t = Date.parse(String(ts).replace(/(\.\d{3})\d+/, '$1')); return Number.isFinite(t) ? t : null; };
const isoOrNull = (ms) => (ms == null ? null : new Date(ms).toISOString());
const maxOrNull = (list) => list.reduce((a, b) => (b == null ? a : a == null || b > a ? b : a), null);

/** Newest `latest.ts` (ms) over toPoint() records (NF's own latest value of each point); null when none has one. */
function newestLatest(points) {
  return maxOrNull((points || []).map((p) => (p && p.latest && p.latest.ts ? tsMs(p.latest.ts) : null)));
}

/** Newest bucket (ms) over the {uuid: Map(bucketMs -> value)} that fetchHistory returned; null when empty. */
function newestOfHistory(hist) {
  return maxOrNull(Object.values(hist).map((m) => maxOrNull([...m.keys()])));
}

// ---- SI conversion --------------------------------------------------------------------
// Quantities whose unit must be known: guessing °F vs °C (or inH2O vs Pa) would silently change the physics.
const STRICT_QUANTITY = ['temperature', 'pressure', 'flow'];

/** Quantity a role carries, from its Haystack-style name (fdd-catalog roles). null = unitless/other. */
function roleQuantity(role, catalog) {
  const name = String(((catalog && catalog.roles && catalog.roles[role]) || {}).name || role);
  if (/request|count/.test(name)) return null;
  if (/temp|dew_?point|wet_?bulb/.test(name)) return 'temperature';
  if (/pressure/.test(name)) return 'pressure';
  if (/airflow|(^|[-_])flow($|[-_])/.test(name)) return 'flow';
  return null;
}

/** Units that already mean "a fraction 0-1" (not a percent). */
const FRACTION_UNIT = /^(ratio|fraction|frac|0-1|0\.\.1|0 to 1|unitless ratio)$/i;
const isBoolKind = (kind) => /^bool/i.test(String(kind || ''));

/**
 * Role scale (issue #1541) from the catalog (sql/fdd/role_scales.json -> fdd-catalog.json roles.<role>.scale):
 *   fraction | boolean | percent_rh | text | si:<unit>. null = the catalog does not declare one (legacy / tests).
 */
function roleScale(role, catalog) {
  const s = ((catalog && catalog.roles && catalog.roles[role]) || {}).scale;
  return typeof s === 'string' ? s : null;
}

/**
 * Per bound role: how to bring the point's values to the role's declared scale and which unit to declare.
 *   convert[role](v) -> value (null = reject this value); unit[role] -> unit string;
 *   skipped = roles that cannot be brought to their scale; scaled = roles divided by 100; bool = 0/1 roles.
 * The scales (sql/fdd/README.md, "Input contract"): the SQL rules never guess a scale by magnitude, so this is the
 * ONE place that decides, from the point's DECLARED unit and kind. hooks/lib/timescale.js applies exactly these
 * decisions (plan.scaled / plan.bool) in SQL.
 *   fraction  unit "%"/"percent" -> v/100; unit ratio/fraction/0-1 -> as is; kind Bool -> as is (0/1 is a valid
 *             fraction); NO unit (or any other unit) -> SKIPPED and logged, never guessed (a unitless 0-100
 *             command cannot be told from a 0-1 one).
 *   boolean   kind Bool -> as is; Number/Enum: a "%" unit is /100 first; the value must then lie in [0, 1]
 *             (a resampled 0/1 status is an on-fraction of the bucket) - anything outside is REJECTED (null), not
 *             thresholded and not rescaled: a 0-100 analog or an enum 1/2/3 is not 0/1 data.
 *   percent_rh / text / si:<unit>  physical quantity (humidity stays 0-100) or categorical: the SI conversion below.
 * A known unit is converted (degF -> degC, inH2O -> Pa, cfm -> L/s ...). An unknown or empty unit leaves the value
 * as it is (humidity, ppm, counts), except for temperature/pressure/flow roles: those are skipped, logged once per
 * point, never guessed.
 */
function siPlan(roles, catalog, log, warned) {
  const plan = { convert: {}, unit: {}, skipped: new Set(), scaled: new Set(), bool: new Set(), percent: new Set(), raised: new Set() };
  const skip = (role, p, why) => {
    plan.skipped.add(role);
    if (log && warned && !warned.has(p.uuid)) { warned.add(p.uuid); log(`${p.name || p.uuid}: role ${role} ${why}, role skipped`); }
  };
  for (const [role, p] of Object.entries(roles)) {
    const unit = p.units || '';
    const probe = ofddUnits.toSI(1, unit);
    const scale = roleScale(role, catalog);
    if (scale === 'PERCENT') {
      // Damper, valve and fan speed are PERCENT 0-100. A percent unit is already there. A 0-1 fraction unit is ×100.
      const pct = !!probe && probe.quantity === 'percent' && !/rh/i.test(unit);
      if (pct || isBoolKind(p.kind)) { plan.convert[role] = (v) => v; }
      else if (FRACTION_UNIT.test(unit)) { plan.convert[role] = (v) => v * 100; plan.raised.add(role); }
      else { skip(role, p, unit ? `is PERCENT 0-100 but unit "${unit}" is not a percent or fraction` : 'is PERCENT 0-100 but its point has no unit (0-100 or 0-1 cannot be told apart)'); continue; }
      plan.percent.add(role);
      plan.unit[role] = 'PERCENT';
      continue;
    }
    if (scale === 'PERCENT_RH') {
      plan.convert[role] = (v) => v;
      plan.unit[role] = '%';
      continue;
    }
    if (scale === 'fraction' || scale === 'boolean') {
      const pct = !!probe && probe.quantity === 'percent' && !/rh/i.test(unit);
      const bool = isBoolKind(p.kind);
      if (scale === 'fraction') {
        if (bool || FRACTION_UNIT.test(unit)) { plan.convert[role] = (v) => v; }
        else if (pct) { plan.convert[role] = (v) => v / 100; plan.scaled.add(role); }
        else { skip(role, p, unit ? `is a fraction 0-1 but unit "${unit}" is not a percent or fraction` : 'is a fraction 0-1 but its point has no unit (0-100 or 0-1 cannot be told apart)'); continue; }
        plan.unit[role] = 'fraction';
      } else {
        if (probe && !pct && !FRACTION_UNIT.test(unit)) { skip(role, p, `is a 0/1 status but unit "${unit}" is a ${probe.quantity}`); continue; }
        const div = !bool && pct;
        if (div) plan.scaled.add(role);
        plan.bool.add(role);
        plan.convert[role] = (v) => { const x = div ? v / 100 : v; return x >= -1e-9 && x <= 1 + 1e-9 ? Math.min(1, Math.max(0, x)) : null; };
        plan.unit[role] = 'bool';
      }
      continue;
    }
    const want = roleQuantity(role, catalog);
    if (probe) {
      if (want && probe.quantity !== want) { // e.g. a temperature role whose point says kPa: wrong binding, not ours to fix
        skip(role, p, `is a ${want} but unit "${unit}" is a ${probe.quantity}`);
        continue;
      }
      plan.convert[role] = (v) => { const r = ofddUnits.toSI(v, unit); return r ? r.value : v; };
      plan.unit[role] = probe.unit;
    } else if (want && STRICT_QUANTITY.includes(want)) {
      skip(role, p, `(${want}) has ${unit ? `unknown unit "${unit}"` : 'no unit'}`);
    } else {
      plan.unit[role] = unit;
    }
  }
  return plan;
}

// ---- rule inputs ----------------------------------------------------------------------
/** The point that feeds each bound role of the runnable rules (best match = first). */
function roleInputs(rows) {
  const roles = {};
  for (const r of rows) for (const role of [...r.required, ...r.optional]) {
    const p = r.bound[role] && r.bound[role][0];
    if (p && !roles[role]) roles[role] = p;
  }
  return roles;
}

/** Site-wide ``input_point`` rows for every bound role on runnable rules (#1949). */
function siteInputPoint(model, shared, pack) {
  const rows = [];
  const seen = new Set();
  for (const equipRec of model.equips) {
    const equipId = shared.idOf(equipRec);
    const siteId = (equipRec.attrs || {}).siteRef || '';
    const bound = shared.equipRules(equipRec, model, shared.catalog).filter((r) => pack.rules[r.rule.id]);
    const roles = roleInputs(bound);
    for (const [role, p] of Object.entries(roles)) {
      if (!p || !p.uuid) continue;
      const key = `${siteId}\0${equipId}\0${role}`;
      if (seen.has(key)) continue;
      seen.add(key);
      rows.push({ site_id: siteId, equipment_id: equipId, role, point_id: p.uuid });
    }
  }
  return rows;
}

/** Rows for one site (equipment ids can repeat across sites, #1538). */
function inputPointForSite(siteBindings, siteId) {
  return siteBindings.filter((r) => (r.site_id || '') === (siteId || ''))
    .map(({ equipment_id, role, point_id }) => ({ equipment_id, role, point_id }));
}

/**
 * Shared outdoor-air bindings on one site: use one OAT-METEO SQL render so equip overrides cannot diverge (#1949).
 * @returns {{ tuning: any, conflict: boolean, shared: boolean }}
 */
function oatMeteoTuningForEquip(siteBindings, siteId, equipId, roles, tuning, log) {
  const tuned = tuning.forRule(siteId, equipId, 'OAT-METEO');
  const oat = roles.outdoor_air_intake_temperature;
  if (!oat || !oat.uuid) return { tuning: tuned, conflict: false, shared: false };
  const peers = siteBindings.filter((b) => (b.site_id || '') === (siteId || '')
    && b.role === 'outdoor_air_intake_temperature' && b.point_id === oat.uuid);
  const equipIds = [...new Set(peers.map((p) => p.equipment_id))].sort();
  if (equipIds.length <= 1) return { tuning: tuned, conflict: false, shared: false };
  const canonical = equipIds[0];
  const hashes = new Set(equipIds.map((id) => {
    const t = tuning.forRule(siteId, id, 'OAT-METEO');
    return (t && t.configHash) || '';
  }));
  const conflict = hashes.size > 1;
  if (conflict) {
    log(`${siteId || 'site'} OAT-METEO: ${equipIds.length} AHUs share point ${oat.uuid} but use different tuning; `
      + `running the render from ${canonical}`);
  }
  const canonicalTuning = tuning.forRule(siteId, canonical, 'OAT-METEO');
  return { tuning: equipId === canonical ? tuned : canonicalTuning, conflict, shared: true };
}

/** Engine input for one equip: history on the grid, weather, unit catalog for the SV rules. */
function buildInput({ equipId, siteId, roles, hist, grid, pack, si, occ, zsf }) {
  si = si || siPlan(roles, null);
  const conv = (role, v) => (si.convert[role] ? si.convert[role](v) : v);
  const contract = pack.contract.history.filter((c) => c.name !== 'equipment_id' && c.name !== 'timestamp_utc');
  const history = [];
  for (const ts of grid) {
    const row = { equipment_id: equipId, ts };
    let any = false;
    for (const [role, p] of Object.entries(roles)) {
      const v = hist[p.uuid].get(ts);
      const x = v != null ? conv(role, v) : null;
      if (x != null) { row[role] = x; any = true; }
    }
    if (any) {                           // a timestamp with no data at all is a gap, not zeros
      if (occ) row.occupancy_status = occ(ts) ? 1 : 0;   // synthesized from the schedule (occ is only passed when no occupancy_status point is bound)
      if (zsf) { const f = zsf(ts); row.zone_satisfied_fraction = f == null ? null : f; }   // the site's zone fraction; unknown is an explicit null (the Parquet store keeps it, so it replaces a value an earlier run wrote)
      history.push(row);
    }
  }
  const weather = [];
  for (const ts of grid) {
    const w = { ts };
    let any = false;
    for (const role of ['outdoor_air_intake_temperature', 'weather_service_air_temperature', 'weather_service_air_dew_point_temperature']) {
      const p = roles[role];
      const v = p && hist[p.uuid].get(ts);
      const x = v != null ? conv(role, v) : null;
      if (x != null) { w[role] = x; any = true; }
    }
    if (any) weather.push(w);
  }
  return {
    historyColumns: contract.map((c) => ({ name: c.name, type: c.type })),
    history,
    weather,
  };
}

/** Long-form sweep input. Each physical point keeps its own identity and SI conversion. */
function buildSensorInput({ equipId, sensors, hist, grid, catalog, log, warned }) {
  const sensorSeries = [];
  const sensorHistory = [];
  const skipped = {};
  for (const sensor of sensors) {
    const role = sensor.role;
    const point = sensor.point;
    const si = siPlan({ [role]: point }, catalog, log, warned);
    if (si.skipped.has(role)) { skipped[role] = (skipped[role] || 0) + 1; continue; }
    const unit = si.unit[role] != null ? si.unit[role] : point.units || '';
    sensorSeries.push({ uuid: point.uuid, role, unit });
    const samples = hist[point.uuid];
    if (!samples) continue;
    for (const ts of grid) {
      const raw = samples.get(ts);
      if (raw == null) continue;
      const value = si.convert[role] ? si.convert[role](raw) : raw;
      if (value == null || !Number.isFinite(value)) continue;
      sensorHistory.push({ equipment_id: equipId, series_id: point.uuid, sensor_role: role, unit, ts, value });
    }
  }
  return { sensorSeries, sensorHistory, skipped };
}

// ---- outputs ------------------------------------------------------------------------
/** Deterministic RFC 4122 v5-style uuid from a name (stable across runs and restarts). */
function nameUuid(name) {
  const h = crypto.createHash('sha1').update(`${APP_ID}:${name}`).digest();
  h[6] = (h[6] & 0x0f) | 0x50;
  h[8] = (h[8] & 0x3f) | 0x80;
  const x = h.subarray(0, 16).toString('hex');
  return `${x.slice(0, 8)}-${x.slice(8, 12)}-${x.slice(12, 16)}-${x.slice(16, 20)}-${x.slice(20)}`;
}

/** Site-scoped identity of an equip's results: its NF uuid when it has one, else "site:<siteRef>:<equip id>". */
function resultKey(equipRec, siteId, equipId) {
  return equipRec && equipRec.uuid ? `equip:${equipRec.uuid}` : `site:${siteId || ''}:${equipId}`;
}
const resultUuid = (key, ruleId) => nameUuid(`${key}:${ruleId}`);
const sensorResultUuid = (key, ruleId, seriesId) => nameUuid(`${key}:${ruleId}:${seriesId}`);

// NF merges attrs in UpdatePoints, so every Open-FDD-owned key is written on every update.
const OFDD_RESULT_ATTRS = Object.freeze([
  'fddStatus', 'fddOutput', 'unit', 'fddLastRun', 'fddCoverageHours', 'fddSensorFaultHours',
  'fddOccSource', 'fddReason', 'fddWindowHours', 'equipUuid', 'sensorRef', 'roleRef', 'fddSummary',
  'fddOutputSince', 'fddCorrelation',
]);

const FAULT_COLS = ['fault_pct', 'fault_hours'];

/** SI unit of a metric output column ('' when not declared), from static/fdd.js (shared with the UI). */
let metricUnits = null;
function metricUnit(column) {
  if (!metricUnits) {
    const ctx = vm.createContext({});
    vm.runInContext(fs.readFileSync(path.join(STATIC, 'fdd.js'), 'utf8'), ctx, { filename: 'fdd.js' });
    metricUnits = vm.runInContext('FDD_METRIC_UNITS', ctx);
  }
  return metricUnits[column] || '';
}


/**
 * What one rule run publishes.
 * @returns {{ kind: string, status: 'ok'|'fault'|'not-assessed', value: any, unit: string,
 *   fault: boolean, column: string, coverage: any, reason: string }}
 */
function resultValue(packRule, row) {
  const cols = (packRule && packRule.output_columns) || Object.keys(row || {});
  const num = (v) => (v != null && Number.isFinite(Number(v)) ? Number(v) : null);
  if (cols.some((c) => FAULT_COLS.includes(c))) {
    const column = cols.includes('fault_pct') ? 'fault_pct' : 'fault_hours';
    const unit = column === 'fault_pct' ? '%' : 'h';
    const base = { kind: 'fault', unit, fault: true, column, value: null, coverage: null };
    if (!row) return { ...base, status: 'not-assessed', reason: 'rule returned no row (no usable input)' };
    const coverage = cols.includes('covered_hours') ? num(row.covered_hours) : null;
    if (cols.includes('covered_hours') && !(coverage > 0)) {
      return { ...base, coverage: coverage || 0, status: 'not-assessed', reason: 'no covered time in the window (covered_hours 0)' };
    }
    const value = num(row[column]);
    if (value == null) {
      // #1670: rules that report why they did not assess (SCHED-247 insufficient_proof / no_proof) say so
      const why = typeof row.assessment === 'string' && row.assessment !== 'assessed' ? row.assessment : `${column} is null`;
      return { ...base, coverage, status: 'not-assessed', reason: why };
    }
    return { ...base, value, coverage, status: value > 0 ? 'fault' : 'ok', reason: '' };
  }
  const column = cols.find((c) => c !== 'equipment_id') || '';
  const base = { kind: 'metric', unit: metricUnit(column), fault: false, column, value: null, coverage: null };
  if (!row) return { ...base, status: 'not-assessed', reason: 'rule returned no row (no usable input)' };
  const value = num(row[column]);
  if (value == null) return { ...base, status: 'not-assessed', reason: `${column} is null` };
  return { ...base, value, status: 'ok', reason: '' };
}

/** Equipment summary is the max per-series hours; retain rows for per-series result records. */
function equipmentResult(packRule, rows, equipId, sensorNames = {}) {
  if (!packRule.output_columns?.includes('sensor_role')) {
    return rows.find((row) => row.equipment_id === equipId) || rows[0];
  }
  const scores = rows.filter((row) => row.equipment_id === equipId && typeof row.series_id === 'string'
    && typeof row.sensor_role === 'string');
  if (!scores.length) return undefined;
  const sensorValues = scores.map((row) => ({ row, out: resultValue(packRule, row) }));
  const assessed = sensorValues.filter(({ out }) => out.status !== 'not-assessed');
  return {
    equipment_id: equipId,
    fault_hours: assessed.length ? Math.max(...assessed.map(({ out }) => out.value)) : null,
    covered_hours: Math.max(...sensorValues.map(({ out }) => Number(out.coverage) || 0)),
    sensor_rows: scores,
    sensor_fault_hours: Object.fromEntries(sensorValues.map(({ row, out }) => [row.series_id, {
      role: row.sensor_role, name: sensorNames[row.series_id] || row.series_id,
      hours: out.status === 'not-assessed' ? null : out.value, status: out.status,
    }])),
  };
}

const siteEquipLabel = (siteId, equipId) => (siteId ? `${siteId}/${equipId}` : equipId);

function resultRecords({ equipRec, siteId, rule, out, shared, windowHours, key, runIso, occSource = undefined,
  sensorFaultHours = undefined, sensor = null, previous = null, outputSince = runIso }) {
  const equipId = shared.idOf(equipRec);
  const uuid = sensor ? sensorResultUuid(key, rule.id, sensor.series_id) : resultUuid(key, rule.id);
  const dis = `${(equipRec.attrs || {}).dis || equipRec.name} ${rule.id}`;
  const name = `${siteEquipLabel(siteId, equipId)}/${rule.id}${sensor ? `/${sensor.name || sensor.series_id}` : ''}`;
  const markers = ['point', 'his', out.kind === 'fault' ? 'fault' : 'metric', 'fdd'];
  const oldAttrs = previous && previous.attrs || {};
  const boundary = oldAttrs.fddOutput === out.column && oldAttrs.fddOutputSince
    ? oldAttrs.fddOutputSince : outputSince;
  const attrs = Object.fromEntries(OFDD_RESULT_ATTRS.map((k) => [k, '']));
  Object.assign(attrs, {
    dis, markers: markers.join(','), kind: 'Number', unit: out.unit,
    siteRef: siteId, equipRef: equipId, ruleRef: rule.id,
    fddWindowHours: String(windowHours), fddOutput: out.column,
    fddStatus: out.status, fddReason: out.reason || '', fddLastRun: runIso, fddOutputSince: boundary,
    fddCoverageHours: out.coverage == null ? '' : String(out.coverage),
    fddSensorFaultHours: sensorFaultHours ? JSON.stringify(sensorFaultHours) : '',
    fddOccSource: occSource || '', equipUuid: equipRec.uuid || '',
    sensorRef: sensor ? sensor.series_id : '', roleRef: sensor ? sensor.sensor_role : '',
    fddSummary: sensor ? 'sensor' : 'equip',
  });
  return [
    { uuid, name, layer: 'automation', pointType: 'POINT', attrs: {
      application_id: APP_ID, type: 'fdd-result', label: rule.id, group_key: siteEquipLabel(siteId, equipId),
      description: rule.description || rule.id, units: out.unit } },
    { uuid, name, layer: 'model', attrs },
  ];
}

// ---- fault timeline (see the header) ---------------------------------------------------------
const timelineUuid = (key, ruleId, seriesId = '') => nameUuid(`${key}:${ruleId}${seriesId ? `:${seriesId}` : ''}:timeline`);

/**
 * Timeline rows (engine.timeline) -> the samples to publish: [{ ms, value: 1 | 0 }], oldest first.
 * Skipped (= not assessed, nothing written): held_seconds 0 (last sample, gap over MAX_GAP_HOURS), a null flag,
 * a timestamp for which assessed(ms) is false (a required input missing), and anything at or before `after` (already written).
 * Sensor sweeps use SQL's assessed intervals, including silence, and combine their overlap on the pack grid.
 * @param {any[]} rows @param {{ assessed?: ((ms: number) => boolean) | null, after?: number, equipId?: string, stepSec?: number, seriesId?: string | null }} [o]
 */
function timelineSamples(rows, { assessed, after = -Infinity, equipId, stepSec = 300, seriesId = null } = {}) {
  if (rows?.some((row) => typeof row.sensor_role === 'string')) {
    return sweepTimelineSamples(rows, equipId, after, stepSec, seriesId);
  }
  const out = [];
  for (const r of rows || []) {
    if (equipId != null && r.equipment_id !== equipId) continue;
    const ms = Math.round(Number(r.ts_epoch) * 1000);
    if (!Number.isFinite(ms) || ms <= after) continue;
    if (!(Number(r.held_seconds) > 0) || r.confirmed == null) continue;
    if (assessed && !assessed(ms)) continue;
    out.push({ ms, value: Number(r.confirmed) === 1 ? 1 : 0 });
  }
  return out.sort((a, b) => a.ms - b.ms);
}

/** Collapse overlapping sensor intervals into one equipment lane on the pack grid. */
function sweepTimelineSamples(rows, equipId, after, stepSec, seriesId = null) {
  const events = new Map();
  const add = (ms, assessed, faults) => {
    const event = events.get(ms) || { assessed: 0, faults: 0 };
    event.assessed += assessed;
    event.faults += faults;
    events.set(ms, event);
  };
  for (const row of rows) {
    if ((equipId != null && row.equipment_id !== equipId) || (seriesId != null && row.series_id !== seriesId)) continue;
    const start = Math.round(Number(row.ts_epoch) * 1000);
    const end = start + Math.round(Number(row.held_seconds) * 1000);
    if (!Number.isFinite(end) || end <= start || end <= after || row.confirmed == null) continue;
    const fault = Number(row.confirmed) === 1 ? 1 : 0;
    add(start, 1, fault);
    add(end, -1, -fault);
  }
  const step = Math.max(1, Math.round(stepSec * 1000));
  const times = [...events.keys()].sort((a, b) => a - b);
  const samples = [];
  let assessed = 0, faults = 0;
  for (let i = 0; i + 1 < times.length; i++) {
    const start = times[i], next = times[i + 1];
    const event = events.get(start);
    assessed += event.assessed;
    faults += event.faults;
    if (assessed <= 0) continue;
    const value = faults > 0 ? 1 : 0;
    if (start > after) samples.push({ ms: start, value });
    for (let ms = Math.floor(Math.max(start, after) / step) * step + step; ms < next; ms += step) {
      samples.push({ ms, value });
    }
  }
  return samples;
}

/** The two records (automation + model) of an equip + rule's timeline point; `through` (ms) = newest sample written so far. */
function timelineRecords({ equipRec, siteId, rule, shared, windowHours, key, runIso, through, sensor = null }) {
  const equipId = shared.idOf(equipRec);
  const uuid = timelineUuid(key, rule.id, sensor && sensor.series_id);
  const dis = `${(equipRec.attrs || {}).dis || equipRec.name} ${rule.id} fault timeline`;
  const name = `${siteEquipLabel(siteId, equipId)}/${rule.id}${sensor ? `/${sensor.name || sensor.series_id}` : ''}/timeline`;
  const attrs = { dis, markers: ['point', 'his', 'fault_timeline'].join(','), kind: 'Number', unit: '',
    siteRef: siteId, equipRef: equipId, ruleRef: rule.id, fddKind: 'fault-timeline', fddTimelineOf: sensor
      ? sensorResultUuid(key, rule.id, sensor.series_id) : resultUuid(key, rule.id),
    fddWindowHours: String(windowHours), fddLastRun: runIso };
  if (equipRec.uuid) attrs.equipUuid = equipRec.uuid;
  if (sensor) { attrs.sensorRef = sensor.series_id; attrs.roleRef = sensor.sensor_role; }
  if (Number.isFinite(through)) attrs.fddTimelineThrough = new Date(through).toISOString();
  return [
    { uuid, name, layer: 'automation', pointType: 'POINT', attrs: {
      application_id: APP_ID, type: 'fdd-fault-timeline', label: `${rule.id} timeline`, group_key: siteEquipLabel(siteId, equipId),
      description: `${rule.id} confirmed fault per assessed timestamp: 1 fault, 0 ok, no sample = not assessed`, units: '' } },
    { uuid, name, layer: 'model', attrs },
  ];
}

// ---- outside-air temperature policy (#1552): web weather first, else the equip's local sensor ----------------------
/**
 * The same OAT policy as the RCx charts ("web first, else local"), applied to the rules that read `weather_service_air_temperature`:
 *   - web weather bound (a point tagged `weather`) -> used, nothing changes;
 *   - none bound but the equip has its own tagged outside-air temperature (role outdoor_air_intake_temperature) -> that sensor feeds weather_service_air_temperature
 *     (not on the timescale engine: fdd.point keys one role per point);
 *   - none of either -> the rule is skipped with a reason that says why (only when weather is switched OFF; with weather
 *     on but nothing bound yet the rule keeps its old behaviour).
 * A rule that lists BOTH outdoor_air_intake_temperature and weather_service_air_temperature (OAT-METEO) compares the two, so a local fallback would compare a sensor with
 * itself: it is skipped when weather is off. Mutates the rows of equipRules(); returns what it did.
 * @param {any[]} rows @param {{ localOat?: any, weatherOn: boolean, canSubstitute: boolean }} o
 * @returns {{ source: 'web' | 'local' | 'none', local: any, skipped: string[] }}
 */
function applyOatPolicy(rows, { localOat, weatherOn, canSubstitute }) {
  const out = { source: /** @type {'web' | 'local' | 'none'} */ ('none'), local: null, skipped: /** @type {string[]} */ ([]) };
  if (rows.some((r) => (r.bound.weather_service_air_temperature || []).length)) out.source = 'web';
  for (const r of rows) {
    const roles = [...r.required, ...r.optional];
    if (!roles.includes('weather_service_air_temperature') || (r.bound.weather_service_air_temperature || []).length) continue;
    const compares = roles.includes('outdoor_air_intake_temperature');
    if (!compares && localOat && canSubstitute) {
      r.bound.weather_service_air_temperature = [localOat];
      r.oatLocal = true;
      r.missing = r.required.filter((x) => !(r.bound[x] || []).length);
      r.pointInputs = true;
      r.runnable = r.missing.length === 0;
      out.local = localOat;
      if (out.source === 'none') out.source = 'local';
      continue;
    }
    if (weatherOn) continue;                                   // nothing bound yet: old behaviour
    r.runnable = false;
    r.skipReason = compares
      ? 'needs web weather to compare with the equip outside-air sensor, and weather is disabled (app option weather=false)'
      : `needs an outside-air temperature: weather is disabled (app option weather=false) and ${localOat ? 'the local sensor cannot be used on the timescale engine' : 'this equip has no outside-air temperature sensor tagged'}`;
    out.skipped.push(r.rule.id);
  }
  return out;
}

// ---- occupancy for rules whose occupancy_status is optional and unbound -------------------------------------
const scheduleLib = require('../static/schedule.js');
const occupancyLib = require('../static/occupancy.js');
const siteTz = require('./lib/site-timezone.js');

/**
 * { source: 'calendar' | 'option' | 'schedule' | 'default', label, tz, tz_source, at(ms) -> occupied } for a site.
 * Precedence: the site's saved calendar (Timescale fdd.rule_config) > the app option `schedule` (scheduleOption, a
 * validated calendar; the DuckDB home of the same document) > the NF ScheduleManager > the default calendar
 * (Mon-Fri 07-17, Sat/Sun 09-13). NF schedules are read once per run (cache.schedules) and never written. Timezone (#1587), the dashboard's order: the model site's tz / timezone,
 * then the app option `timezone`, then NF Sites, then the host zone (UTC on real NF), then UTC; `tz_source` says which.
 */
async function siteOccupancy({ http, model, shared, siteId, cache, config, calendar = null, scheduleOption = null }) {
  if (calendar && calendar.calendar) {
    // #1636: the saved calendar wins over the NF schedule; it carries its own wall-clock zone
    const sched = occupancyLib.calendarSchedule(calendar.calendar);
    return { source: 'calendar', label: `${sched.label} rev ${calendar.revision}`, tz: sched.tz, tz_source: 'occupancy calendar',
      tz_fallback: false, revision: calendar.revision, at: (ms) => scheduleLib.occupied(sched, ms, sched.tz) };
  }
  if (scheduleOption) {
    const sched = occupancyLib.calendarSchedule(scheduleOption);
    return { source: 'option', label: `${sched.label} (app option schedule)`, tz: sched.tz, tz_source: 'app option schedule',
      tz_fallback: false, revision: null, at: (ms) => scheduleLib.occupied(sched, ms, sched.tz) };
  }
  if (!cache.schedules) cache.schedules = scheduleLib.loadSchedules(async (p) => { const r = await http.get(p); return r && r.data; });
  const schedules = await cache.schedules;
  const site = model.sites.find((x) => shared.idOf(x) === siteId);
  if (!cache.nfSites) cache.nfSites = siteTz.loadNfSites(http);
  const nf = await cache.nfSites;
  const z = siteTz.resolveSiteTimeZone(site, { config, sites: nf.sites });
  // the schedule label names the zone from the site record: hand it the resolved one
  const sites = z.source === 'model site' || !site ? model.sites
    : model.sites.map((x) => (x === site ? { ...x, attrs: { ...(x.attrs || {}), tz: z.zone } } : x));
  const picked = scheduleLib.pickSiteSchedule(schedules, { sites, points: model.points }, siteId);
  const sched = picked || scheduleLib.defaultSchedule(z.zone);
  const tz = z.zone;
  return { source: picked ? 'schedule' : 'default', label: sched.label, tz, tz_source: z.source, tz_fallback: z.fallback,
    tz_ignored: z.ignored, tz_sites_error: nf.error, at: (ms) => scheduleLib.occupied(sched, ms, tz) };
}

/** Model record of a previously published result, flagged stale: nothing else about it changes. */
// ---- site zone fraction for rules that ask for zone_satisfied_fraction (SCHED-MOTOR-OFFHRS) ----------------
// The input is a site aggregate, not a point: the share (0-1 here, written to the rule input as PERCENT 0-100) of the site's VAV zones whose zone_air_temperature is inside the
// zone band, as-of backward within MAX_GAP_HOURS (sql/analytics/zone_satisfied_fraction.sql, run by the engine). ONE pre-pass per
// site per run: find the VAV equipment of the site and the point of each one's zone_air_temperature role (the binding the rules
// use), bring each to SI with siPlan, read the histories once through fetchHistory (NF resamples to the pack grid), let the
// engine answer for the whole grid, keep the answer per site and band. Nothing runs per equipment: a motor only looks its
// timestamps up. No VAV zone temperature (or an engine that cannot run the query) = available false with the reason, and every
// rule that asks for the input is skipped with that reason; unknown is never an assumed 0 or 1.
const ZONE_FRACTION_ROLE = 'zone_satisfied_fraction';
const ZONE_TEMP_ROLE = 'zone_air_temperature';
const ZONE_EQUIP_KIND = 'vav';
const FEEDER_EQUIP_KIND = 'ahu';       // an air-side feeder: AHU, RTU, MAU, DOAS (equipment_kinds.json); judged against the zones it feeds
const ZONE_MAX_GAP_SECONDS = 3600;     // MAX_GAP_HOURS (sql/fdd/run_proof.json alignment, runtime_defaults.json)

/**
 * Grid timestamps (ms) of [from, to) on whole `step`-second buckets counted from the Unix epoch: the origin of loadHistory's
 * time_bucket. It starts at the bucket at or BEFORE `from`, so a run-grid timestamp in [from, next bucket) floors to a bucket
 * that is in the grid (the lookback fetch already covers the earlier samples).
 */
function epochGrid(from, to, step) {
  const stepMs = step * 1e3;
  const grid = [];
  for (let t = Math.floor(from / stepMs) * stepMs; t < to; t += stepMs) grid.push(t);
  return grid;
}

/**
 * The zone band in effect for a site (degC): the saved calendar band, then the `schedule` option band, then the shipped
 * default: the same order as parameters.zone_band of a comfort rule. `tuning` is loadRoleLimitOverrides' result.
 */
function siteZoneBandFor(tuning, siteId) {
  const b = tuning && typeof tuning.zoneBand === 'function' ? tuning.zoneBand(siteId) : null;
  if (b) return { lo_c: b.lo_c, hi_c: b.hi_c, source: b.source || 'occupancy_calendar', revision: b.revision == null ? null : b.revision };
  return { ...zoneBand.defaultBand(), source: 'default', revision: null };
}

/**
 * The site's zone fraction, computed once per run for a site and band (cache = a Map kept for the run), as TWO kinds of series
 * from the same single fetch:
 *   site       every VAV zone of the site (what a plant motor, such as a chiller, boiler or pump, is judged against);
 *   byAhu[id]  only the zones fed by that AHU: the VAV's airRef / isFedBy / feeds link (the run-proof feeder links), or, when it
 *              has none and assumeSingle is on, the site's only AHU (as the run proof does). An AHU / fan is judged against its own.
 * Result: { available, reason, zones, unbound, skipped, unfed, band, pick(equipRec) -> { at, zones, scope } | { reason } }.
 * A motor with no served zone is never given a value: pick() returns the reason and the rule is skipped with it.
 */
function siteZoneFraction({ http, engine, model, shared, siteId, band, from, to, step, cache, log, warned, assumeSingle = true, minValidShare = 0.5 }) {
  const key = `${siteId}\u0001${band.lo_c}|${band.hi_c}|${from}|${to}|${assumeSingle ? 1 : 0}|${minValidShare}`;
  if (!cache.has(key)) cache.set(key, (async () => {
    const out = { available: false, reason: '', siteReason: '', zones: 0, unbound: 0, skipped: 0, unfed: 0, ahus: 0, minValidShare,
      /** @type {{ site: { served: number, needed: number, steps: number, dropped: number } | null, ahu: Record<string, { served: number, needed: number, steps: number, dropped: number }> }} */
      scopes: { site: null, ahu: {} },
      band: { lo_c: band.lo_c, hi_c: band.hi_c, source: band.source, revision: band.revision },
      pick: /** @type {(rec: any) => { reason?: string, at?: (ms: number) => number | null, zones?: number, scope?: string }} */ ((_rec) => ({ reason: out.reason })) };
    /** @type {Map<string, { at: (ms: number) => number | null, zones: number }>} */
    const byAhu = new Map();
    /** @type {{ at: (ms: number) => number | null, zones: number } | null} */
    let site = null;
    const servedAhus = new Set();   // AHUs that feed at least one usable VAV zone (membership, apart from whether samples exist)
    try {
      if (typeof engine.zoneSatisfiedFraction !== 'function') {
        out.reason = 'zone_satisfied_fraction unavailable: this engine cannot compute the site zone fraction';
        return out;
      }
      const vavs = model.equips.filter((e) => ((e.attrs || {}).siteRef || '') === siteId && shared.equipKinds(e, shared.catalog).includes(ZONE_EQUIP_KIND));
      /** @type {{ uuid: string, convert: (v: number) => number, ahu: string | null }[]} */
      const zones = [];
      for (const equipRec of vavs) {
        const point = shared.bindRoles([ZONE_TEMP_ROLE], shared.equipPool(equipRec, model), shared.catalog, equipRec)[ZONE_TEMP_ROLE][0];
        if (!point) { out.unbound++; continue; }
        const plan = siPlan({ [ZONE_TEMP_ROLE]: point }, shared.catalog, log, warned);
        if (plan.skipped.has(ZONE_TEMP_ROLE)) { out.skipped++; continue; }   // unknown unit: logged by siPlan, never guessed
        // the feeding AHU: the run-proof feeder links first, else (option) the site's only AHU
        const fed = shared.runProofFeeders(equipRec, model, shared.catalog).find((f) => shared.equipKinds(f.rec, shared.catalog).includes(FEEDER_EQUIP_KIND));
        const single = !fed && assumeSingle ? shared.singleAhuRecord(equipRec, model, shared.catalog) : null;
        const ahuRec = fed ? fed.rec : single;
        if (!ahuRec) out.unfed++;
        zones.push({ uuid: point.uuid, convert: plan.convert[ZONE_TEMP_ROLE] || ((v) => v), ahu: ahuRec ? shared.idOf(ahuRec) : null });
      }
      out.zones = zones.length;
      if (!zones.length) {
        out.reason = vavs.length
          ? `zone_satisfied_fraction unavailable: none of the ${vavs.length} VAV equipment has a usable ${ZONE_TEMP_ROLE} point`
          : 'zone_satisfied_fraction unavailable: the site has no VAV equipment with a zone air temperature';
        return out;
      }
      const lookback = ZONE_MAX_GAP_SECONDS * 1000;   // a sample just before the window still serves its first timestamps
      const hist = await fetchHistory(http, [...new Set(zones.map((z) => z.uuid))], from - lookback, to, step);
      const samplesOf = (/** @type {typeof zones} */ list) => {
        const rows = [];
        for (const z of list) {
          for (const [ts, v] of hist[z.uuid] || []) {
            const x = z.convert(v);
            if (x != null && Number.isFinite(x)) rows.push({ zone_key: z.uuid, ts_ms: ts, value: x });
          }
        }
        return rows;
      };
      const grid = epochGrid(from, to, step);   // the epoch buckets loadHistory's time_bucket (Timescale) and NF's resample (DuckDB) use
      // One scope = the zones it serves (list.length, also those with no sample) and the share of them that must report:
      // a time step with fewer valid zones is unknown (null), never a 0 or 100 decided by one zone. Steps with no valid zone
      // at all are not "dropped" (nothing reported); dropped counts steps where some zones reported but too few.
      const answer = async (/** @type {typeof zones} */ list) => {
        const rows = await engine.zoneSatisfiedFraction({ samples: samplesOf(list), grid, lo: band.lo_c, hi: band.hi_c, maxGapSeconds: ZONE_MAX_GAP_SECONDS, nZones: list.length, minValidShare });
        const byTs = new Map();
        let dropped = 0;
        for (const r of rows || []) {
          if (r.zone_satisfied_fraction != null && Number.isFinite(Number(r.zone_satisfied_fraction))) byTs.set(Number(r.t_ms), Number(r.zone_satisfied_fraction));
          else if (Number(r.n_valid) > 0) dropped++;
        }
        const stat = { served: list.length, needed: SA.minValidZones(list.length, minValidShare), steps: (rows || []).length, dropped };
        // a timestamp of the run grid (which starts at `from`) reads the epoch bucket at or before it: as-of backward, never a later value
        const stepMs = step * 1e3;
        return { stat, scope: byTs.size ? { zones: list.length, at: (/** @type {number} */ ms) => { const k = Math.floor(ms / stepMs) * stepMs; return byTs.has(k) ? byTs.get(k) : null; } } : null };
      };
      const siteAns = await answer(zones);
      site = siteAns.scope;
      out.scopes.site = siteAns.stat;
      const ahuIds = [...new Set(zones.map((z) => z.ahu).filter((x) => x != null))];
      for (const id of ahuIds) {
        const one = await answer(zones.filter((z) => z.ahu === id));
        out.scopes.ahu[/** @type {string} */ (id)] = one.stat;
        if (one.scope) byAhu.set(/** @type {string} */ (id), one.scope);
      }
      out.ahus = ahuIds.length;
      for (const id of ahuIds) servedAhus.add(/** @type {string} */ (id));
      out.siteReason = site ? '' : (out.scopes.site && out.scopes.site.dropped
        ? `zone_satisfied_fraction unavailable: fewer than ${out.scopes.site.needed} of the site's ${zones.length} VAV zones reported in every time step (zoneMinValidShare ${minValidShare})`
        : `zone_satisfied_fraction unavailable: no sample of the site's ${zones.length} VAV zone temperatures in the window`);
      // available when any scope has a value: an AHU whose own zones report is judged even when the site-wide series is unknown
      if (site || byAhu.size) out.available = true;
      else out.reason = out.siteReason;
    } catch (e) {
      out.available = false;
      site = null;
      byAhu.clear();
      out.reason = `zone_satisfied_fraction unavailable: ${errText(e)}`;
    }
    out.pick = (/** @type {any} */ equipRec) => {
      if (!out.available) return { reason: out.reason };
      if (shared.equipKinds(equipRec, shared.catalog).includes(FEEDER_EQUIP_KIND)) {   // an AHU / fan: the zones it feeds
        const own = byAhu.get(shared.idOf(equipRec));
        if (own) return { at: own.at, zones: own.zones, scope: 'ahu' };
        const st = out.scopes.ahu[shared.idOf(equipRec)];
        if (st && st.dropped) return { reason: `zone_satisfied_fraction unavailable: fewer than ${st.needed} of the ${st.served} VAV zones fed by this AHU reported in every time step (zoneMinValidShare ${minValidShare})` };
        if (servedAhus.has(shared.idOf(equipRec))) return { reason: 'zone_satisfied_fraction unavailable: no recent zone temperature samples for the VAV zones fed by this AHU in the window' };
        return { reason: 'zone_satisfied_fraction unavailable: no VAV zone with a zone air temperature is fed by this AHU (set airRef on its VAVs, or leave assumeSingleFeeder on for a single-AHU site)' };
      }
      if (!site) return { reason: out.siteReason };
      return { at: site.at, zones: site.zones, scope: 'site' };   // plant motors: every zone of the site
    };
    return out;
  })());
  return cache.get(key);
}

/** The per-scope drop counts of a zone fraction for the run log (counts only: no point names). */
function zoneScopesText(/** @type {any} */ z) {
  const one = (/** @type {any} */ st) => `${st.dropped}/${st.steps} time steps unknown, needs ${st.needed} of ${st.served} zones`;
  const parts = [];
  if (z.scopes && z.scopes.site) parts.push(`site ${one(z.scopes.site)}`);
  const ahus = Object.entries((z.scopes && z.scopes.ahu) || {});
  const hit = ahus.filter(([, st]) => /** @type {any} */ (st).dropped > 0);
  for (const [id, st] of hit) parts.push(`AHU ${id} ${one(st)}`);
  if (ahus.length > hit.length) parts.push(`${ahus.length - hit.length} AHU scopes complete`);
  return `min valid share ${z.minValidShare}: ${parts.join('; ')}`;
}

function staleRecord(rec, reason, runIso) {
  const attrs = { ...Object.fromEntries(OFDD_RESULT_ATTRS.map((k) => [k, ''])), ...(rec.attrs || {}) };
  attrs.fddCoverageHours = '';
  attrs.fddSensorFaultHours = '';
  attrs.fddCorrelation = '';
  attrs.fddStatus = 'stale'; attrs.fddReason = reason; attrs.fddLastRun = runIso;
  return { uuid: rec.uuid, name: rec.name, layer: 'model', attrs };
}

// ---- NF writes (batched) ------------------------------------------------------------------
// Everything a run publishes is queued while the equips are processed and flushed once at the end:
//   metadata  POST /api/v1/point/points   { points: [record, ...] }              (UpdatePoints, many records per call)
//   values    POST /api/v1/points/data    { points: [{ uuid, values: [{ ts, real }] }, ...] }   (AddData, batched)
// https://docs.normal.dev/api/html/api.html : AddData "carries any number of (uuid, values, errors) tuples in one
// request"; its reply is only { success, taskUuid }, so a failed call cannot say which point failed.
const WRITE_MAX_RECORDS = 500;          // records (metadata) or points (values) per call
const WRITE_MAX_BYTES = 512 * 1024;     // JSON payload cap per call
const RETRY_ATTEMPTS = 3;               // 429/503 only
const RETRY_BASE_MS = 500;
const httpStatus = (e) => Number((e && ((e.response && e.response.status) || e.status || e.statusCode)) || 0);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Split items into chunks of at most maxCount items and about maxBytes of JSON (a single big item stands alone). */
function chunkBySize(items, maxCount = WRITE_MAX_RECORDS, maxBytes = WRITE_MAX_BYTES) {
  const chunks = [];
  let cur = [];
  let bytes = 0;
  for (const it of items) {
    const n = JSON.stringify(it).length + 1;
    if (cur.length && (cur.length >= maxCount || bytes + n > maxBytes)) { chunks.push(cur); cur = []; bytes = 0; }
    cur.push(it);
    bytes += n;
  }
  if (cur.length) chunks.push(cur);
  return chunks;
}

/**
 * One POST with retry: only 429/503 are retried (at most RETRY_ATTEMPTS attempts, exponential backoff);
 * any other error (400, 500, network) fails at once. counter.n counts every request actually sent.
 */
async function postRetry(http, url, body, counter, baseMs) {
  for (let attempt = 1; ; attempt++) {
    counter.n++;
    try {
      return await http.post(url, body);
    } catch (e) {
      const st = httpStatus(e);
      if ((st !== 429 && st !== 503) || attempt >= RETRY_ATTEMPTS) throw e;
      await sleep(baseMs * 2 ** (attempt - 1));
    }
  }
}

/** Flush the queued metadata + values; fills summary.written / errors / requests. Never throws. */
async function flushWrites(http, queue, summary, log, baseMs) {
  const counters = { metadata: { n: 0 }, data: { n: 0 } };
  const failedMeta = new Set();     // uuids whose metadata could not be written
  for (const chunk of chunkBySize(queue.meta)) {
    try {
      const res = await postRetry(http, '/api/v1/point/points', { points: chunk }, counters.metadata, baseMs); const data = res && res.data;
      for (const r of (data && data.results) || []) if (r && r.success === false && r.uuid) failedMeta.add(r.uuid);
    } catch (e) {
      for (const r of chunk) failedMeta.add(r.uuid);
      log(`result metadata: ${chunk.length} records failed: ${errText(e)}`);
    }
  }
  if (failedMeta.size) log(`result metadata: ${failedMeta.size} points not written`);
  let failedData = 0;
  // a point whose metadata failed is not written to (it may not exist); it is already counted as an error
  const pending = queue.values.filter((v) => !failedMeta.has(v.uuid))
    .map((v) => ({ uuid: v.uuid, values: [{ ts: v.ts, real: v.value }] }));
  // fault timelines: one entry per point with all its new samples, in the same batched AddData calls
  const seriesByUuid = new Map((queue.series || []).filter((s) => !failedMeta.has(s.uuid)).map((s) => [s.uuid, s]));
  for (const s of seriesByUuid.values()) pending.push({ uuid: s.uuid, values: s.values });
  const wrote = new Set();            // timeline uuids whose samples reached NF
  for (const chunk of chunkBySize(pending)) {
    try {
      const res = await postRetry(http, '/api/v1/points/data', { points: chunk }, counters.data, baseMs); const data = res && res.data;
      if (data && data.success === false) throw new Error('AddData success=false');
      for (const x of chunk) { if (seriesByUuid.has(x.uuid)) wrote.add(x.uuid); else summary.written++; }
    } catch (e) {
      failedData += chunk.length;
      log(`result values: ${chunk.length} points failed: ${errText(e)}`);
    }
  }
  // advance each timeline's fddTimelineThrough only now that its samples are in NF (a failed AddData is retried next run)
  const advance = [...seriesByUuid.values()].filter((s) => wrote.has(s.uuid));
  for (const chunk of chunkBySize(advance.map((s) => s.record))) {
    try { await postRetry(http, '/api/v1/point/points', { points: chunk }, counters.metadata, baseMs); }
    catch (e) { failedData += chunk.length; log(`timeline watermark: ${chunk.length} records failed (those samples are written again next run): ${errText(e)}`); }
  }
  summary.timeline = { points: advance.length, samples: advance.reduce((a, s) => a + s.values.length, 0) };
  summary.errors += failedMeta.size + failedData;
  summary.requests = { metadata: counters.metadata.n, data: counters.data.n };
}

// ---- run ----------------------------------------------------------------------------
/** A run that stopped before any rule. `ok: false` and the same sentence in the log, the summary and the thrown error. */
function engineStopped(message, config) {
  return {
    ok: false, error: message, failure: message, engine: null,
    engine_configured: (config && config.engine) || 'auto', engine_note: message, engine_error: message,
    errors: 0, written: 0, rules: 0, equips: 0, eligible: 0, results: [], skipped: [], stale_reasons: {},
    status: { ok: 0, fault: 0, 'not-assessed': 0, stale: 0 },
    sensor_results: { total: 0, ok: 0, fault: 0, 'not-assessed': 0, stale: 0 },
    window: { from: null, to: null, hours: 0 },
    source_freshness: { engine: null, newest_sample: null, age_minutes: null, nf_latest: null, nf_latest_age_minutes: null },
  };
}

/**
 * Which engine to run. Returns {kind, note}. Throws (never swaps) when the name is retired or unknown, and when the
 * DuckDB build's native package does not load. `buildId` overrides the stamped build (tests). `hasDuckdb` is
 * engine-build.duckdbLoadable, or a stub `() => ({ ok, reason })`.
 * auto: Timescale on the Timescale build or when `timescaleConfig` is set; otherwise DuckDB over Parquet.
 * @param {any} http unused (kept so callers stay in order)
 */
async function pickEngine(http, wanted, timescaleConfig, hasDuckdb, buildId) {
  void http;
  const name = String(wanted == null || String(wanted).trim() === '' ? 'auto' : wanted).trim().toLowerCase();
  if (name === 'sqlite' || name === 'pglite') {
    const err = new Error(engineBuild.retiredEngineError(name));
    /** @type {any} */ (err).code = 'OPENFDD_ENGINE_RETIRED';
    throw err;
  }
  if (name !== 'auto' && name !== 'duckdb' && name !== 'timescale') {
    throw new Error(`unknown engine ${JSON.stringify(name)}. Use "duckdb", "timescale", or "auto" `
      + '(auto runs DuckDB unless this is the Timescale build or Timescale is configured).');
  }
  const build = buildId || engineBuild.record().id;
  const kind = (name === 'timescale' || (name === 'auto' && (build === 'timescale' || timescaleConfig))) ? 'timescale' : 'duckdb';
  // A DuckDB build that cannot load its package stops, even if Timescale is also configured. A Timescale build
  // does not load DuckDB unless the option asks for it. Neither path substitutes another engine.
  if (build === 'duckdb' || kind === 'duckdb') {
    const probe = engineBuild.describeLoad(hasDuckdb || engineBuild.duckdbLoadable);
    if (!probe.ok) {
      const err = new Error(engineBuild.duckdbLoadError(probe.reason));
      /** @type {any} */ (err).code = 'OPENFDD_DUCKDB_UNAVAILABLE';
      throw err;
    }
  }
  return { kind, note: '' };
}

/**
 * Persisted sweep role-limit overrides (#1589; Timescale engine only). Reads the active SV-LIMITS revisions
 * of fdd.rule_config once per run and returns forEquip(site, equip): null when the shipped limits apply, else the five
 * sweep rules re-rendered from the pack's role_limit_templates with shipped < site < equipment, plus the provenance the
 * fdd.rule_result rows record (rule_hash of the rendered SQL, config_hash, config_revision, effective_parameters).
 * An override that no longer validates (e.g. after a newer shipped file) is skipped LOUDLY: logged and listed in the summary.
 * @param {{ engine: any, pack: any, log: (m: string) => void }} args
 */
/**
 * Is the run-proof gate on for this rule on this equipment (#1608)? The EFFECTIVE tuning decides, not the catalog alone:
 * a saved require_run_proof 0 (or the legacy alias require_operational_gate 0 when require_run_proof is not set)
 * runs the rule ungated, so it is assessed, keeps its timeline, and is never reported as no_run_proof.
 * @param {any} rule catalog rule  @param {any} ruleTpl pack.rule_tuning_templates.rules[id]  @param {any} tunedHere tuning.forRule()
 */
function runProofGateOn(rule, ruleTpl, tunedHere) {
  if (!rule || rule.operating_status !== 'gated') return false;
  const rp = tunedHere && tunedHere.parameters && tunedHere.parameters.rule_params;
  const layers = rp && rp.overrides ? [rp.overrides.equip, rp.overrides.site] : [];
  for (const layer of layers) {
    if (!layer || typeof layer !== 'object') continue;
    const v = layer.require_run_proof !== undefined ? layer.require_run_proof : layer.require_operational_gate;
    if (v !== undefined && v !== null) return Number(v) >= 0.5;
  }
  const ctrl = (ruleTpl && ruleTpl.controls) || {};
  const shipped = ctrl.require_run_proof || ctrl.require_operational_gate;
  return shipped ? Number(shipped.default) >= 0.5 : true;
}

async function loadRoleLimitOverrides({ engine, pack, log, scheduleOption = null }) {
  const summary = { source: 'shipped', revisions: 0, equips: 0, rule_revisions: 0, errors: /** @type {string[]} */ ([]) };
  /** @type {{ summary: typeof summary, forEquip: (siteId: string, equipId: string) => any, forRule: (siteId: string, equipId: string, ruleId: string) => any, occupancyCalendar: (siteId: string) => ({ revision: number, calendar: any } | null) }} */
  const none = { summary, forEquip: () => null, forRule: () => null, occupancyCalendar: () => null };
  // The app option `schedule` (the DuckDB home of the calendar document) can carry the zone band too; a site's saved
  // calendar band (Timescale rule_config) wins over it. Only a usable band counts (the lenient read, like a saved one).
  const ob = scheduleOption && scheduleOption.zone_band != null ? zoneBand.resolveBand(scheduleOption.zone_band) : null;
  const optionBand = ob && ob.source === 'saved' ? { lo_c: ob.lo_c, hi_c: ob.hi_c, revision: null, source: 'app_option_schedule' } : null;
  const readFn = engine.ruleConfigOverrides || engine.roleLimitOverrides;
  if (!readFn && !optionBand) return none;
  let rows = [];
  if (readFn) {
    try { rows = await readFn(); } catch (e) {
      summary.errors.push(`could not read tuning overrides: ${errText(e)}`);
      log(`tuning: could not read fdd.rule_config (${errText(e)}); shipped rules used`);
      if (!optionBand) return none;
    }
  }
  if (!rows.length && !optionBand) return none;
  /** The site's active saved weekly occupancy calendar { revision, calendar }, or null (none, or reset). #1636 */
  const occupancyCalendar = (/** @type {string} */ siteId) => {
    const r = rows.find((x) => x.site_id === siteId && x.rule_id === occupancyLib.RULE_ID && x.scope_key === ruleTuning.SITE_SCOPE);
    if (!r || !r.parameters || r.parameters.reset || !r.parameters.calendar) return null;
    return { revision: r.revision, calendar: r.parameters.calendar };
  };
  /**
   * The site's saved occupied zone temperature range (5.0.22; the OCC-CALENDAR document's zone_band, degC), validated
   * on read: { lo_c, hi_c, revision, source } or null (none saved, or an unusable value: the shipped rule thresholds apply).
   * Order: the site's saved calendar band, then the app option `schedule` band.
   */
  const siteZoneBand = (/** @type {string} */ siteId) => {
    const c = occupancyCalendar(siteId);
    if (c && c.calendar && c.calendar.zone_band != null) {
      const b = zoneBand.resolveBand(c.calendar.zone_band);
      if (b.source === 'saved') return { lo_c: b.lo_c, hi_c: b.hi_c, revision: c.revision, source: 'occupancy_calendar' };
    }
    return optionBand;
  };
  if (!pack.role_limit_templates) return { ...none, occupancyCalendar, zoneBand: siteZoneBand };   // a pack without tuning templates: calendar only
  const svRows = rows.filter((r) => !r.rule_id || r.rule_id === roleLimits.LIMITS_RULE_ID);
  const ruleRows = rows.filter((r) => r.rule_id && r.rule_id !== roleLimits.LIMITS_RULE_ID);
  summary.source = rows.length ? 'fdd.rule_config' : 'app option schedule';
  summary.revisions = svRows.length;
  summary.rule_revisions = ruleRows.length;
  const tpl = pack.role_limit_templates;
  const ruleTpls = pack.rule_tuning_templates;
  const bySvKey = new Map(svRows.map((r) => [`${r.site_id}\u0001${r.scope_key}`, r]));
  const byRuleKey = new Map(ruleRows.map((r) => [`${r.site_id}\u0001${r.rule_id}\u0001${r.scope_key}`, r]));
  const svCache = new Map();
  const ruleCache = new Map();
  const emptySv = (r) => !r || !r.parameters || !r.parameters.roles || !Object.keys(r.parameters.roles).length;
  const emptyRule = (r) => !r || !r.parameters || !r.parameters.params || !Object.keys(r.parameters.params).length;
  const sha = (/** @type {string} */ t) => crypto.createHash('sha256').update(t).digest('hex');
  const getSv = (siteId, equipId) => {
    const site = bySvKey.get(`${siteId}\u0001${roleLimits.SITE_SCOPE}`);
    const equip = bySvKey.get(`${siteId}\u0001${roleLimits.EQUIP_SCOPE_PREFIX}${equipId}`);
    if (emptySv(site) && emptySv(equip)) return null;
    const text = roleLimits.configText(site && site.parameters, equip && equip.parameters);
    // Include text/siteId in cache key so distinct sites sharing revision numbers never collide.
    const key = `${siteId}\u0001${site ? site.revision : ''}|${equip ? equip.revision : ''}|${text}`;
    if (!svCache.has(key)) {
      try {
        const limits = roleLimits.effectiveRoleLimits(tpl.shipped, tpl.allowlists, site && site.parameters, equip && equip.parameters);
        const sweeps = roleLimits.renderSweeps(pack, limits);
        svCache.set(key, {
          limits,
          sweeps,
          ruleHashes: Object.fromEntries(Object.entries(sweeps).map(([id, x]) => [id, sha(x.sql)])),
          configHash: sha(text),
          configRevision: !emptySv(equip) ? equip.revision : site.revision,
          parameters: { role_limits: { config_rule_id: roleLimits.LIMITS_RULE_ID, site_revision: site ? site.revision : null,
            equipment_revision: equip ? equip.revision : null, overrides: JSON.parse(text) } },
        });
      } catch (e) {
        const msg = `${siteId || '(no site)'} / ${equipId}: role-limit override not applied (${errText(e)}); shipped limits used`;
        summary.errors.push(msg);
        log(`role limits: ${msg}`);
        svCache.set(key, null);
      }
    }
    return svCache.get(key);
  };
  return {
    summary,
    occupancyCalendar,
    zoneBand: siteZoneBand,
    forEquip(siteId, equipId) {
      const out = getSv(siteId, equipId);
      if (out) summary.equips++;
      return out;
    },
    forRule(siteId, equipId, ruleId) {
      const svHere = roleLimits.SWEEP_RULES.includes(ruleId) ? getSv(siteId, equipId) : null;
      const siteR = byRuleKey.get(`${siteId}\u0001${ruleId}\u0001${ruleTuning.SITE_SCOPE}`);
      const equipR = byRuleKey.get(`${siteId}\u0001${ruleId}\u0001${ruleTuning.EQUIP_SCOPE_PREFIX}${equipId}`);
      const hasExplicit = !(emptyRule(siteR) && emptyRule(equipR));
      // 5.0.22: a rule with a comfort pair (VAV-1 zone_t_lo/hi, SCHED-1 comfort_low/high) follows the site's saved zone
      // temperature range unless that key was tuned on the rule itself (shipped < site band < site rule < equipment rule).
      const ruleTplHere = ruleTpls && ruleTpls.rules && ruleTpls.rules[ruleId];
      const band = ruleTplHere && zoneBand.rulePairs(ruleTplHere.controls).length ? siteZoneBand(siteId) : null;
      const hasRule = hasExplicit || !!band;
      if (!hasRule) {
        if (!svHere || !svHere.sweeps[ruleId]) return null;
        return {
          sql: svHere.sweeps[ruleId].sql,
          timeline_sql: svHere.sweeps[ruleId].timeline_sql,
          ruleHash: svHere.ruleHashes[ruleId],
          configHash: svHere.configHash,
          configRevision: svHere.configRevision,
          parameters: svHere.parameters,
        };
      }
      const rTpl = ruleTpls && ruleTpls.rules && ruleTpls.rules[ruleId];
      if (!rTpl) return null;
      const ruleText = ruleTuning.canonicalJson({
        site: !emptyRule(siteR) ? siteR.parameters.params : null,
        equip: !emptyRule(equipR) ? equipR.parameters.params : null,
      });
      const bandText = band ? `${band.lo_c}|${band.hi_c}|${band.revision}` : '';
      const cacheKey = `${siteId}\u0001${ruleId}\u0001${siteR ? siteR.revision : ''}|${equipR ? equipR.revision : ''}|${ruleText}|${svHere ? svHere.configHash : ''}|${bandText}`;
      if (!ruleCache.has(cacheKey)) {
        try {
          const merged = ruleTuning.mergeRuleParams(rTpl.controls, siteR && siteR.parameters, equipR && equipR.parameters, ruleId, rTpl.legacy);
          for (const m of merged.migration) log(`${equipId}: ${ruleId} saved tuner ${m.layer}.${m.key} ${m.action}${m.to || m.by ? ' -> ' + (m.to || m.by) : ''}${m.reason ? ' (' + m.reason + ')' : ''}`);
          const banded = zoneBand.applyToEffective(rTpl.controls, merged.effective, merged.overrideKeys, band);
          const values = ruleTuning.resolvePlaceholders(ruleTuning.ruleDefaults(ruleTpls, rTpl), rTpl.controls, banded.effective, merged.overrideKeys, pack.poll_seconds, ruleId);
          const roleLimitsOpt = roleLimits.SWEEP_RULES.includes(ruleId) && tpl.rules && tpl.rules[ruleId]
            ? {
              roleTemplate: tpl.rules[ruleId],
              limits: svHere ? svHere.limits : roleLimits.effectiveRoleLimits(tpl.shipped, tpl.allowlists),
              fillTemplate: roleLimits.fillTemplate,
            }
            : null;
          const sql = ruleTuning.renderRuleSql(rTpl.sql, values, ruleId, roleLimitsOpt);
          const timeline_sql = rTpl.timeline_sql ? ruleTuning.renderRuleSql(rTpl.timeline_sql, values, ruleId, roleLimitsOpt) : null;
          const combinedOverrides = {
            ...(hasExplicit ? { rule_params: { rule_id: ruleId, site_revision: !emptyRule(siteR) ? siteR.revision : null,
              equipment_revision: !emptyRule(equipR) ? equipR.revision : null, effective: banded.effective,
              overrides: JSON.parse(ruleText) } } : {}),
            // the band that fed this run (degC), which parameters took it, and which explicit tuning won
            ...(band ? { zone_band: { source: band.source || 'occupancy_calendar', rule_id: occupancyLib.RULE_ID, revision: band.revision,
              lo_c: band.lo_c, hi_c: band.hi_c, applied: banded.applied, skipped: banded.skipped, effective: banded.effective } } : {}),
            ...(svHere ? svHere.parameters : {}),
          };
          const combinedHashInput = `${svHere ? `${ruleText}|${svHere.configHash}` : ruleText}${bandText ? `|zone_band:${bandText}` : ''}`;
          ruleCache.set(cacheKey, {
            sql,
            timeline_sql,
            ruleHash: sha(sql),
            configHash: sha(combinedHashInput),
            configRevision: !emptyRule(equipR) ? equipR.revision : (!emptyRule(siteR) ? siteR.revision : (band ? band.revision : svHere.configRevision)),
            parameters: combinedOverrides,
          });
        } catch (e) {
          const msg = `${siteId || '(no site)'} / ${equipId} / ${ruleId}: rule-tuning override not applied (${errText(e)}); shipped rule used`;
          summary.errors.push(msg);
          log(`tuning: ${msg}`);
          ruleCache.set(cacheKey, svHere && svHere.sweeps[ruleId] ? {
            sql: svHere.sweeps[ruleId].sql,
            timeline_sql: svHere.sweeps[ruleId].timeline_sql,
            ruleHash: svHere.ruleHashes[ruleId],
            configHash: svHere.configHash,
            configRevision: svHere.configRevision,
            parameters: svHere.parameters,
          } : null);
        }
      }
      return ruleCache.get(cacheKey);
    },
  };
}

function duckdbPin() {
  try {
    const pkg = require('../package.json');
    return (pkg.dependencies && pkg.dependencies['@duckdb/node-api']) || '2.0.1-r.1';
  } catch (e) { return '2.0.1-r.1'; }
}

function parquetDirOf(config) {
  if (config.parquetDir) return String(config.parquetDir);
  if (process.env.OPENFDD_PARQUET_DIR) return process.env.OPENFDD_PARQUET_DIR;
  // node --test runs files in parallel (NODE_TEST_CONTEXT=child-v8; execArgv is empty in that child).
  // A shared directory makes one run's coverage hide the next run's history.
  if (process.env.NODE_TEST_CONTEXT) return fs.mkdtempSync(path.join(os.tmpdir(), 'openfdd-parquet-'));
  return path.join(process.cwd(), 'openfdd-parquet');
}

/**
 * @typedef {{ engine?: string, windowHours?: number, equips?: string[], dryRun?: boolean,
 *   bacnet?: { enabled?: boolean, firstInstance?: number }, timescale?: object, writeRetryMs?: number,
 *   duckdbMemoryLimit?: string, duckdbThreads?: number | string, parquetDir?: string, parquetRetentionDays?: number,
 *   schedule?: object | string }} FddConfig
 * @param {{ sdk: any, config?: FddConfig, createEngine?: Function, pack?: any, now?: number,
 *   hasDuckdb?: Function, buildId?: string }} args
 */
async function runFdd({ sdk, config: rawConfig = {}, createEngine, pack: packIn, now = Date.now(), hasDuckdb, buildId }) {
  const makeEngine = createEngine || require('./lib/engines.js').createEngine;
  // NF hands the app options over as ctx.config: strings for numbers and JSON (lib/settings.js converts them)
  const config = /** @type {FddConfig} */ (settings.normalizeConfig(rawConfig));
  settings.zoneMinValidShare(config);   // a bad option fails the run up front, naming it (not once per equipment)
  const http = sdk.http;
  const log = (m) => (sdk.logEvent ? sdk.logEvent(m) : console.log(m));
  // the app option `schedule` (the calendar as JSON; the DuckDB home of OCC-CALENDAR): an invalid one is logged and ignored
  /** @type {any} */
  let scheduleOption = null;
  try { scheduleOption = settings.parseSchedule(config.schedule, occupancyLib.normalizeCalendar); } catch (e) { log(`${errText(e)}; ignored`); }
  // A test that supplies createEngine is not probing the native package unless it also passes hasDuckdb.
  const probe = hasDuckdb || (createEngine ? () => ({ ok: true, reason: '' }) : undefined);
  let kind, engineNote;
  try {
    ({ kind, note: engineNote } = await pickEngine(http, config.engine, config.timescale, probe, buildId));
  } catch (e) {
    const message = (e && e.message) || String(e);
    log(message);
    return engineStopped(message, config);
  }
  if (engineNote) log(engineNote);
  const shared = loadShared();
  const pack = packIn || loadPack(kind);
  const correlationRoles = faultCorrelation.rolesFromCatalog(shared.catalog);
  const step = pack.poll_seconds;
  const windowHours = Number(config.windowHours) > 0 ? Number(config.windowHours) : 24;
  const to = Math.floor(now / (step * 1e3)) * step * 1e3;
  const from = to - windowHours * 3600e3;
  const grid = [];
  for (let t = from; t < to; t += step * 1e3) grid.push(t);

  const model = await loadModel(http, shared);
  const weatherOn = settings.weatherEnabled(config);
  if (!weatherOn) model.points = model.points.filter((p) => !shared.has(p, 'weather'));   // stale after the hook was switched off
  const modelProblem = modelProblemOf(model);
  const only = Array.isArray(config.equips) && config.equips.length ? new Set(config.equips) : null;
  const runIso = new Date(now).toISOString();
  const built = engineBuild.record();
  const summary = { ok: true, engine: kind, engine_configured: config.engine || 'auto', engine_note: engineNote,
    engine_build: built.label, engine_library: built.library, engine_library_version: built.libraryVersion,
    engine_error: null, equips: 0, rules: 0, errors: 0, written: 0, results: [],
    sensor_results: { total: 0, ok: 0, fault: 0, 'not-assessed': 0, stale: 0 },
    status: { ok: 0, fault: 0, 'not-assessed': 0, stale: 0 }, requests: { metadata: 0, data: 0 },
    // site time zone used for the occupancy schedule, per site, with where it came from (#1587)
    // outside-air temperature policy (#1552): web weather first, else the equip's own sensor
    oat: { weather: weatherOn ? 'on' : 'off', web: 0, local: 0, none: 0, local_points: /** @type {{site: string, equip: string, point: string}[]} */ ([]) },
    timezones: /** @type {Record<string, {zone: string, source: string, fallback: boolean}>} */ ({}),
    occupancy: /** @type {Record<string, {source: string, revision: number | null}>} */ ({}),
    // site zone fraction pre-pass (rules that ask for zone_satisfied_fraction): per site, the VAV zones used and the band in effect
    zone_fraction: /** @type {Record<string, {available: boolean, reason: string, zones: number, unbound: number, skipped: number, unfed: number, ahus: number, band: {lo_c: number, hi_c: number, source: string, revision: number | null}, min_valid_share: number, scopes: any}>} */ ({}),
    // loud-failure bookkeeping (#1550): what was eligible, what was skipped and why, how fresh the input was
    eligible: 0, skipped: [], stale_reasons: {}, failure: null, roles_skipped_by_unit: {}, no_run_proof: 0,
    assumed_feeders: 0, airref_hint: '',
    window: { from: new Date(from).toISOString(), to: new Date(to).toISOString(), hours: windowHours },
    source_freshness: { engine: kind, newest_sample: null, age_minutes: null, nf_latest: isoOrNull(newestLatest(model.points)), nf_latest_age_minutes: null } };
  let sourceNewest = null;                               // newest input sample the engine could see (ms)
  const seenUuids = new Set();                           // every input point of the run (timescale: one freshness query at the end)
  const queue = { meta: [], values: [], series: [] };    // writes, flushed in batches after all equips ran
  const runUpstreamIntervals = [];                         // confirmed fault intervals site-wide for layer-2 linkage
  const pendingDbRows = [];                                // timescale: defer write until upstream_cause is applied
  const occCache = { logged: new Set() };    // NF schedules (read once per run) and which sites were logged
  const zoneCache = new Map();               // site + band -> the site zone fraction (one pre-pass per site per run)
  const zoneLogged = new Set();
  const warnedUnits = new Set();
  const parquetDir = kind === 'duckdb' ? parquetDirOf(config) : '';
  const retentionDays = config.parquetRetentionDays == null ? 90 : Number(config.parquetRetentionDays);
  if (kind === 'duckdb') log(`engine duckdb: @duckdb/node-api ${duckdbPin()}, parquet ${parquetDir}, retention ${retentionDays} days`);
  const engine = await makeEngine({ kind, pack, config: kind === 'duckdb'
    ? { memoryLimit: config.duckdbMemoryLimit, threads: config.duckdbThreads,
        timescale: config.timescale, parquetDir, retentionDays }
    : config.timescale });
  try {
    const tuning = await loadRoleLimitOverrides({ engine, pack, log, scheduleOption });
    summary.role_limits = tuning.summary;
    const siteBindings = siteInputPoint(model, shared, pack);
    for (const equipRec of model.equips) {
      const equipId = shared.idOf(equipRec);
      if (only && !only.has(equipId)) continue;
      const siteId = (equipRec.attrs || {}).siteRef || '';
      const key = resultKey(equipRec, siteId, equipId);
      // results of this equip written (or deliberately flagged) this run; every other previously published
      // result of the equip goes stale with the reason below (per rule) or the equip-level default.
      const touched = new Set();
      const reasons = new Map();
      let defaultReason = 'rule was not run for this equip (not applicable, or required roles missing)';
      let eligible = false;       // had results published before, or has a runnable rule now
      // Why this equip produced nothing: one of the three stale reasons, never a catch-all (#1550).
      const skip = (kind, detail) => {
        defaultReason = detail;
        if (eligible) summary.skipped.push({ site: siteId, equip: equipId, kind, detail });
      };
      try {
        const bound = shared.equipRules(equipRec, model, shared.catalog).filter((r) => pack.rules[r.rule.id]);
        if (bound.some((r) => [...r.required, ...r.optional].includes('weather_service_air_temperature'))) {
          const localOat = shared.bindRoles(['outdoor_air_intake_temperature'], shared.equipPool(equipRec, model), shared.catalog, equipRec).outdoor_air_intake_temperature[0] || null;
          const oat = applyOatPolicy(bound, { localOat, weatherOn, canSubstitute: kind !== 'timescale' });
          summary.oat[oat.source]++;
          if (oat.local) {
            summary.oat.local_points.push({ site: siteId, equip: equipId, point: oat.local.name });
            log(`${equipId}: no web weather bound, using the local outside-air sensor "${oat.local.name}" for weather_service_air_temperature`);
          }
          if (oat.skipped.length) log(`${equipId}: ${oat.skipped.join(', ')} skipped: no outside-air temperature (weather disabled)`);
        }
        for (const r of bound) {
          if (!r.runnable) reasons.set(r.rule.id, r.skipReason || `required roles missing (${r.missing.length ? r.missing.join(', ') : 'no input role is bound'})`);
        }
        let runnable = bound.filter((r) => r.runnable);
        const hadResults = Object.keys(pack.rules).some((id) => model.results.has(resultUuid(key, id)));
        eligible = hadResults || runnable.length > 0;
        if (eligible) summary.eligible++;
        if (!runnable.length) {
          if (!model.points.length) skip('model-incomplete', 'model incomplete: no points were loaded for any site (not a missing role)');
          else skip('roles-missing', 'required roles missing (no rule has all its required roles bound to points of this equip)');
          continue;
        }
        // zone_satisfied_fraction (a site aggregate, never a point): one pre-pass per site and band; a rule that asks for it
        // and has no zones to judge is skipped with the reason, never run on an assumed value.
        /** @type {{ at: ((ms: number) => number | null) } | null} */
        let zsf = null;
        const zsfRules = runnable.filter((r) => r.optional.includes(ZONE_FRACTION_ROLE) || r.required.includes(ZONE_FRACTION_ROLE));
        if (zsfRules.length) {
          const band = siteZoneBandFor(tuning, siteId);
          const z = await siteZoneFraction({ http, engine, model, shared, siteId, band, from, to, step, cache: zoneCache, log, warned: warnedUnits,
            assumeSingle: settings.assumeSingleFeeder(config), minValidShare: settings.zoneMinValidShare(config) });
          if (!zoneLogged.has(siteId)) {
            zoneLogged.add(siteId);
            summary.zone_fraction[siteId || ''] = { available: z.available, reason: z.reason, zones: z.zones, unbound: z.unbound, skipped: z.skipped, unfed: z.unfed, ahus: z.ahus, band: z.band, min_valid_share: z.minValidShare, scopes: z.scopes };
            log(`${siteId || 'site'}: zone_satisfied_fraction ${z.available ? `from ${z.zones} VAV zones (${z.unbound} unbound, ${z.skipped} unusable unit, ${z.unfed} with no feeding AHU; ${z.ahus} AHUs), zone band ${z.band.lo_c.toFixed(3)}..${z.band.hi_c.toFixed(3)} degC from ${z.band.source}; ${zoneScopesText(z)}` : z.reason}`);
          }
          const mine = z.pick(equipRec);
          // the role is PERCENT 0-100 in the input contract (every ratio role is); the pre-pass answers in 0-1
          if (mine.at && (kind !== 'timescale' || typeof engine.zoneFraction === 'function')) { const f = mine.at; zsf = { at: (ms) => { const x = f(ms); return x == null ? null : x * 100; } }; }
          else {
            const why = mine.at ? 'zone_satisfied_fraction unavailable: this engine cannot write the site zone fraction into its history' : String(mine.reason);
            for (const r of zsfRules) reasons.set(r.rule.id, why);
            runnable = runnable.filter((r) => !zsfRules.includes(r));
            if (!runnable.length) { skip('no-zone-data', why); continue; }
          }
        }
        let roles = roleInputs(runnable);
        // Run proof (#1608): ONE resolved point (own status, own command, or the feeding equipment's), fed to the rules as the
        // history column operating_status. None found = gated rules are SKIPPED no_run_proof (SQL returns covered_hours 0).
        let proof = { found: false };
        if (runnable.some((r) => r.rule.operating_status === 'gated')) {
          proof = shared.resolveRunProof(equipRec, model, shared.catalog, { assumeSingleFeeder: settings.assumeSingleFeeder(config) });
          // #1631: commands with an unknown scale are skipped by the resolver (the next candidate wins); say so
          for (const r of proof.refused || []) log(`${equipId}: run proof candidate ${r.equip}/${r.point} (${r.role}) not used: ${r.reason}`);
          if (!proof.found && (proof.refused || []).length) proof = { ...proof, reason: proof.refused.map((r) => r.reason).join('; ') };
          if (proof.found && proof.via === 'assumedSingleAhu') {
            summary.assumed_feeders++;
            log(`${equipId}: run proof uses the site's only AHU ${proof.equip} (no airRef)`);
          }
          if (proof.found && proof.point) roles.operating_status = proof.point;
        }
        const si = siPlan(roles, shared.catalog, log, warnedUnits);
        const sweepSensors = [];
        for (const r of runnable) {
          if (!pack.rules[r.rule.id].output_columns?.includes('series_id')) continue;
          const assessableRoles = shared.catalog.sensor_sweep_roles?.[r.rule.id];
          if (!Array.isArray(assessableRoles)) throw new Error(`fdd catalog has no assessable-role list for ${r.rule.id}`);
          for (const [role, points] of Object.entries(r.bound || {})) {
            if (!assessableRoles.includes(role) || (r.oatLocal && role === 'weather_service_air_temperature')) continue;
            for (const point of points || []) {
              let sensor = sweepSensors.find((s) => s.point.uuid === point.uuid);
              if (!sensor) { sensor = { role, point, ruleIds: new Set() }; sweepSensors.push(sensor); }
              if (sensor.role === role) sensor.ruleIds.add(r.rule.id);
            }
          }
        }
        if (si.skipped.size) {
          const bad = [...si.skipped].sort().join(', ');
          for (const role of si.skipped) if (!sweepSensors.some((sensor) => sensor.role === role))
            summary.roles_skipped_by_unit[role] = (summary.roles_skipped_by_unit[role] || 0) + 1;
          for (const r of runnable) {
            const hit = r.required.filter((x) => si.skipped.has(x));
            if (hit.length) reasons.set(r.rule.id, `unit unusable (role ${hit.join(', ')}: unknown or missing unit on the point)`);
          }
          runnable = runnable.filter((r) => !r.required.some((x) => si.skipped.has(x)));
          roles = roleInputs(runnable);
          if (proof.found && proof.point) roles.operating_status = proof.point;
          for (const x of si.skipped) delete roles[x];
          if (!runnable.length) {
            skip('unit-unusable', `unit unusable (role ${bad}: unknown or missing unit on the point)`);
            continue;
          }
        }
        const uuids = [...new Set([...Object.values(roles).map((p) => p.uuid), ...sweepSensors.map((s) => s.point.uuid)])];
        uuids.forEach((u) => seenUuids.add(u));
        let newestHere = null;        // newest sample of this equip's inputs (ms): from the engine's own source
        let loadedRows;
        let declaredSweep = 0;        // bound sweep series expected over the window (#1673)
        let histByTs = null;          // ms -> history row (which required inputs exist at a timestamp); not on timescale
        let occ = null;               // synthesized occupancy: a runnable rule has occupancy_status optional and no point is bound
        if (!roles.occupancy_status && runnable.some((r) => r.optional.includes('occupancy_status'))
          && (kind !== 'timescale' || typeof engine.occupancy === 'function')) {
          try {
            let calendar = null;
            try { calendar = tuning.occupancyCalendar(siteId); } catch (e) { log(`${siteId || 'site'}: occupancy calendar unreadable (${errText(e)}); falling back to the schedule option, NF schedule or default`); }
            occ = await siteOccupancy({ http, model, shared, siteId, cache: occCache, config, calendar, scheduleOption });
            if (!occCache.logged.has(siteId)) {
              occCache.logged.add(siteId);
              log(`${siteId || 'site'}: occupancy_status synthesized from ${occ.source} (${occ.label}, ${occ.tz}, zone from ${occ.tz_source})`);
              if (occ.tz_ignored) log(`${siteId || 'site'}: ${occ.tz_ignored}`);
              if (occ.tz_sites_error) log(`${siteId || 'site'}: NF Sites unavailable for the time zone (${occ.tz_sites_error})`);
              summary.timezones[siteId || ''] = { zone: occ.tz, source: occ.tz_source, fallback: occ.tz_fallback };
              summary.occupancy[siteId || ''] = { source: occ.source, revision: occ.revision ?? null };
            }
          } catch (e) { log(`${equipId}: occupancy schedule unavailable (${errText(e)}); occupancy_status not synthesized`); }
        }
        if (kind === 'timescale') {   // SQL builds the wide and per-series sweep inputs from stored SI data
          const roleToUuid = Object.fromEntries(Object.entries(roles).map(([r, p]) => [r, p.uuid]));
          const unitsByUuid = Object.fromEntries([...Object.values(roles), ...sweepSensors.map((s) => s.point)].map((p) => [p.uuid, p.units || '']));
          const sensorPlan = buildSensorInput({ equipId, sensors: sweepSensors, hist: {}, grid: [], catalog: shared.catalog, log, warned: warnedUnits });
          for (const [role, count] of Object.entries(sensorPlan.skipped)) summary.roles_skipped_by_unit[role] = (summary.roles_skipped_by_unit[role] || 0) + count;
          const pointMeta = Object.fromEntries([...Object.values(roles), ...sweepSensors.map((s) => s.point)]
            .map((p) => [p.uuid, { name: p.name, dis: p.dis, kind: p.kind }]));
          loadedRows = await engine.load({ equipId, siteId, roleToUuid, unitsByUuid, pointMeta,
            sensorSeries: sensorPlan.sensorSeries, fractionRoles: [...si.scaled], booleanRoles: [...si.bool],
            percentRoles: [...si.percent], raisedRoles: [...si.raised], from, to, stepSec: step, inputPoint: inputPointForSite(siteBindings, siteId) });
          declaredSweep = sensorPlan.sensorSeries.length;   // the engine also fills sweep_series over [from, to) (#1673)
          if (loadedRows && occ && engine.occupancy) await engine.occupancy(equipId, occ.at);   // #1636: same occupancy_status as the other engines
          if (loadedRows && zsf && engine.zoneFraction) {   // the site zone fraction, same values as DuckDB
            const n = await engine.zoneFraction(equipId, zsf.at);
            if (!n) log(`${equipId}: zone_satisfied_fraction matched no history row (no timestamp of the pre-pass grid is in the loaded history); the motor rule sees an unknown zone fraction`);
          }
          if (!loadedRows && engine.newestSample) {   // empty window: when did these points last have a sample at all?
            try { newestHere = await engine.newestSample(uuids); } catch (e) { log(`${equipId}: newest-sample lookup failed: ${errText(e)}`); }
          }
        } else {
          let fetchFrom = from;
          // a rule that reads the site zone fraction re-reads its whole window: the parquet rows keep the fraction of the run that
          // wrote them (the band or the zone histories may have changed since), so every row of the window is written again
          if (typeof engine.coverage === 'function' && !zsf) {
            try {
              const cov = await engine.coverage(uuids);
              const rows = uuids.map((id) => cov[id]);
              const gap = rows.some((r) => !r || r.min_ms == null || r.min_ms > from);
              if (!gap && rows.length) fetchFrom = Math.min(to, Math.min(...rows.map((r) => r.max_ms)) + step * 1000);
            } catch (e) {
              log(`${equipId}: parquet coverage failed (${errText(e)}); reading the full window`);
              fetchFrom = from;
            }
          }
          const hist = fetchFrom >= to
            ? Object.fromEntries(uuids.map((u) => [u, new Map()]))
            : await fetchHistory(http, uuids, fetchFrom, to, step);
          newestHere = newestOfHistory(hist);
          const input = buildInput({ equipId, siteId, roles, hist, grid, pack, si, occ: occ && occ.at, zsf: zsf && zsf.at });
          const long = buildSensorInput({ equipId, sensors: sweepSensors, hist, grid, catalog: shared.catalog, log, warned: warnedUnits });
          for (const [role, count] of Object.entries(long.skipped)) summary.roles_skipped_by_unit[role] = (summary.roles_skipped_by_unit[role] || 0) + count;
          input.sensorSeries = long.sensorSeries;
          input.sensorHistory = long.sensorHistory;
          // #1673: every bound sweep series was fetched (fetchHistory throws on a failed request), so each is expected
          // over the requested window [from, to): SV-STALE assesses it even with no sample.
          input.sweepSeries = long.sensorSeries.map(({ uuid, role, unit }) => ({ equipment_id: equipId, series_id: uuid,
            sensor_role: role, unit, window_start: from, window_end: to }));
          declaredSweep = input.sweepSeries.length;
          input.pointIds = Object.fromEntries(Object.entries(roles).map(([role, p]) => [role, p.uuid]));
          input.inputPoint = inputPointForSite(siteBindings, siteId);
          input.siteId = siteId;
          input.equipId = equipId;
          input.window = { from, to };
          const loaded = await engine.load(input);
          loadedRows = typeof loaded === 'number' ? loaded : input.history.length + input.sensorHistory.length;
          if (fetchFrom > from && typeof engine.windowHistory === 'function') {
            const wide = await engine.windowHistory(equipId);
            histByTs = new Map((wide || []).map((row) => [row.ts, row]));
          } else {
            histByTs = new Map(input.history.map((row) => [row.ts, row]));
          }
        }
        if (newestHere != null) sourceNewest = Math.max(sourceNewest == null ? -Infinity : sourceNewest, newestHere);
        if (!loadedRows) {
          if (newestHere == null) newestHere = newestLatest(Object.values(roles));   // history sources gave nothing: NF's latest values
          const detail = `no input data in window (newest sample at ${newestHere != null ? new Date(newestHere).toISOString() : 'unknown: none found'})`;
          if (!declaredSweep || !runnable.some((r) => r.rule.id === 'SV-STALE')) {
            skip('no-data', detail);
            log(`${equipId}: ${detail}, skipped (window ${summary.window.from} .. ${summary.window.to}, engine ${kind})`);
            continue;
          }
          // #1673: the bound sensors were expected and sent nothing: that is the missing data SV-STALE reports
          log(`${equipId}: ${detail}; only SV-STALE runs (its ${declaredSweep} bound sensor series are expected)`);
          runnable = runnable.filter((r) => r.rule.id === 'SV-STALE');
        }
        defaultReason = 'rule was not run for this equip (not applicable, or required roles missing)';
        summary.equips++;
        const records = [];
        const values = [];
        const timelines = [];         // { records, series } per fault rule with a timeline_sql
        const corrIntervals = [];     // confirmed fault intervals for the post-rule correlation SELECT
        const dbRows = [];            // timescale: rows for fdd.rule_result
        tuning.forEquip(siteId, equipId);                         // keep SV-LIMITS summary counter / validation up to date
        for (const r of runnable) {
          let tunedHere = tuning.forRule(siteId, equipId, r.rule.id);
          if (r.rule.id === 'OAT-METEO') {
            const oatTune = oatMeteoTuningForEquip(siteBindings, siteId, equipId, roles, tuning, log);
            if (oatTune.shared) tunedHere = oatTune.tuning;
            if (oatTune.conflict) summary.shared_oat_tuning_conflicts = (summary.shared_oat_tuning_conflicts || 0) + 1;
          }
          const zb = tunedHere && tunedHere.parameters && tunedHere.parameters.zone_band;
          if (zb) log(`${equipId} ${r.rule.id}: occupied zone range ${zb.lo_c.toFixed(3)}..${zb.hi_c.toFixed(3)} degC from the ${zb.source === "app_option_schedule" ? "schedule app option" : `site calendar (rev ${zb.revision})`}; applied: ${Object.entries(zb.applied).map(([k, v]) => `${k}=${Number(v).toFixed(3)}`).join(', ') || 'none (rule tuning wins)'}`);
          let rows;
          try {
            rows = await engine.query(r.rule.id, tunedHere ? { sql: tunedHere.sql, timeline_sql: tunedHere.timeline_sql } : undefined);
          } catch (e) {
            summary.errors++;
            reasons.set(r.rule.id, `rule error: ${errText(e)}`);
            log(`${equipId} ${r.rule.id}: ${errText(e)}`);
            continue;
          }
          summary.rules++;
          const packRule = pack.rules[r.rule.id];
          const tuned = tunedHere ? { ruleHash: tunedHere.ruleHash,
            configHash: tunedHere.configHash, configRevision: tunedHere.configRevision, parameters: tunedHere.parameters } : {};
          const ruleSensors = packRule.output_columns?.includes('series_id')
            ? sweepSensors.filter((sensor) => sensor.ruleIds.has(r.rule.id)) : [];
          const assessableSeries = new Map(ruleSensors.map((sensor) => [sensor.point.uuid, sensor.role]));
          const ruleRows = packRule.output_columns?.includes('series_id')
            ? (rows || []).filter((x) => assessableSeries.get(x.series_id) === x.sensor_role) : [...(rows || [])];
          for (const sensor of ruleSensors) if (!ruleRows.some((x) => x.equipment_id === equipId && x.series_id === sensor.point.uuid)) {
            ruleRows.push({ equipment_id: equipId, series_id: sensor.point.uuid, sensor_role: sensor.role, fault_hours: null, covered_hours: 0 });
          }
          const row = equipmentResult(packRule, ruleRows, equipId,
            Object.fromEntries(ruleSensors.map((sensor) => [sensor.point.uuid, sensor.point.dis || sensor.point.name || sensor.point.uuid])));
          const out = resultValue(packRule, row);
          const gateOn = runProofGateOn(r.rule, pack.rule_tuning_templates && pack.rule_tuning_templates.rules
            && pack.rule_tuning_templates.rules[r.rule.id], tunedHere);
          const noProof = gateOn && !roles.operating_status;
          if (noProof && out.status === 'not-assessed') {
            const oneAhu = shared.singleAhuRecord(equipRec, model, shared.catalog);
            const hint = oneAhu ? 'add airRef on this VAV (the site has one AHU) to name its feeder' : '';
            out.reason = `${shared.catalog.operating_status.skip_reason}: ${proof.reason && proof.reason !== shared.catalog.operating_status.skip_reason ? proof.reason : 'no status or command of this equipment, or of the equipment feeding it (airRef / chilledWaterRef / hotWaterRef / feeds), is bound'}`
              + (hint ? `; ${hint}` : '');
            summary.no_run_proof++;
            if (hint) {
              if (!summary.airref_vavs) summary.airref_vavs = new Set();
              summary.airref_vavs.add(equipId);
              summary.airref_rules = (summary.airref_rules || 0) + 1;
            }
          }
          const sensorFaultHours = row && row.sensor_fault_hours;
          const perSensor = row && row.sensor_rows || [];
          const sensorById = new Map(ruleSensors.map((sensor) => [sensor.point.uuid, {
            series_id: sensor.point.uuid, sensor_role: sensor.role, name: sensor.point.dis || sensor.point.name,
          }]));
          if (engine.resultRow && perSensor.length) {
            for (const sensorRow of perSensor) dbRows.push(engine.resultRow({ runTs: to, equip: equipId, site: siteId,
              ruleId: r.rule.id, row: sensorRow, windowStart: from, windowEnd: to, ...tuned }));
            if (row) dbRows.push(engine.resultRow({ runTs: to, equip: equipId, site: siteId, ruleId: r.rule.id,
              row, windowStart: from, windowEnd: to, ...tuned }));
          }
          if (perSensor.length) {
            for (const sensorRow of perSensor) {
              const sensor = sensorById.get(sensorRow.series_id) || { series_id: sensorRow.series_id, sensor_role: sensorRow.sensor_role, name: sensorRow.series_id };
              const sensorOut = resultValue(packRule, sensorRow);
              if (noProof && sensorOut.status === 'not-assessed') sensorOut.reason = out.reason;
              summary.sensor_results.total++;
              summary.sensor_results[sensorOut.status]++;
              const sensorUuid = sensorResultUuid(key, r.rule.id, sensor.series_id);
              touched.add(sensorUuid);
              const prevSensor = model.results.get(sensorUuid);
              records.push(...resultRecords({ equipRec, siteId, rule: r.rule, out: sensorOut, shared, windowHours, key, runIso,
                sensor, previous: prevSensor, outputSince: new Date(to).toISOString() }));
              if (sensorOut.status !== 'not-assessed') values.push({ uuid: sensorUuid, value: sensorOut.value });
            }
          }
          summary.status[out.status]++;
          if (out.status !== 'not-assessed') {
            const faultHours = row && row.fault_hours != null && Number.isFinite(Number(row.fault_hours))
              ? Number(row.fault_hours) : null;
            summary.results.push({ site: siteId, equip: equipId, rule: r.rule.id, value: out.value, unit: out.unit, fault: out.fault, status: out.status,
              ...(faultHours != null ? { fault_hours: faultHours } : {}),
              ...(row && row.subject_point_id ? { subject_point_id: row.subject_point_id, shared_point: !!row.shared_point } : {}),
              ...(sensorFaultHours ? { sensor_fault_hours: sensorFaultHours } : {}) });
            if (engine.resultRow && !perSensor.length) dbRows.push(engine.resultRow({ runTs: to, equip: equipId, site: siteId, ruleId: r.rule.id, row, windowStart: from, windowEnd: to, ...tuned }));
          } else if (noProof && engine.resultRow && !perSensor.length) {
            // a skip is a durable result: stored as SKIPPED no_run_proof (unknown, never an assessed zero)
            dbRows.push(engine.resultRow({ runTs: to, equip: equipId, site: siteId, ruleId: r.rule.id,
              row: row || { equipment_id: equipId, fault_hours: null, covered_hours: null }, windowStart: from, windowEnd: to, ...tuned }));
          }
          if (noProof && out.status === 'not-assessed') {
            for (const dbRow of dbRows) if (dbRow && dbRow.rule_id === r.rule.id && dbRow.equipment_id === equipId) {
              Object.assign(dbRow, { status: 'SKIPPED', reason: shared.catalog.operating_status.skip_reason, fault_hours: null, covered_hours: null, fault_pct: null });
            }
          }
          const uuid = resultUuid(key, r.rule.id);
          touched.add(uuid);
          const usesOcc = r.required.includes('occupancy_status') || r.optional.includes('occupancy_status');
          const occSource = usesOcc ? (roles.occupancy_status ? 'point' : occ ? occ.source : undefined) : undefined;
          records.push(...resultRecords({ equipRec, siteId, rule: r.rule, out, shared, windowHours, key, runIso, occSource,
            sensorFaultHours, previous: model.results.get(uuid), outputSince: new Date(to).toISOString() }));
          if (out.status !== 'not-assessed') values.push({ uuid, value: out.value });
          if (out.kind === 'fault' && !noProof && !config.dryRun && engine.timeline && pack.rules[r.rule.id].timeline_sql) {
            try {
              const timelineRows = await engine.timeline(r.rule.id, tunedHere ? { sql: tunedHere.sql, timeline_sql: tunedHere.timeline_sql } : undefined);
              corrIntervals.push(...faultCorrelation.intervalsFromTimeline(r.rule.id, timelineRows, equipId));
              const sensorTimelineRows = timelineRows?.some((x) => x.series_id) ? timelineRows : null;
              if (sensorTimelineRows) {
                const timelineBySeries = new Map();
                for (const event of sensorTimelineRows) {
                  if (!event.series_id) continue;
                  if (!timelineBySeries.has(event.series_id)) timelineBySeries.set(event.series_id, []);
                  timelineBySeries.get(event.series_id).push(event);
                }
                for (const sensorRow of perSensor) {
                  const sensor = sensorById.get(sensorRow.series_id) || { series_id: sensorRow.series_id, sensor_role: sensorRow.sensor_role, name: sensorRow.series_id };
                  const tuuid = timelineUuid(key, r.rule.id, sensor.series_id);
                  const prev = model.timelines.get(tuuid);
                  const prevThrough = prev ? Date.parse((prev.attrs || {}).fddTimelineThrough || '') : NaN;
                  const samples = timelineSamples(timelineBySeries.get(sensor.series_id) || [], { equipId, seriesId: sensor.series_id,
                    after: Number.isFinite(prevThrough) ? prevThrough : -Infinity, stepSec: pack.poll_seconds });
                  const [auto, model2] = timelineRecords({ equipRec, siteId, rule: r.rule, shared, windowHours, key, runIso,
                    through: prevThrough, sensor });
                  const t = { records: [auto, model2], series: null };
                  if (samples.length) {
                    const through = samples[samples.length - 1].ms;
                    t.series = { uuid: tuuid, values: samples.map((x) => ({ ts: new Date(x.ms).toISOString(), real: x.value })),
                      record: { ...model2, attrs: { ...model2.attrs, fddTimelineThrough: new Date(through).toISOString() } } };
                  }
                  timelines.push(t);
                }
                // Keep the documented equipment timeline as "any sensor faulting" for older readers.
                const equipTimelineUuid = timelineUuid(key, r.rule.id);
                const equipPrev = model.timelines.get(equipTimelineUuid);
                const equipThrough = equipPrev ? Date.parse((equipPrev.attrs || {}).fddTimelineThrough || '') : NaN;
                const equipSamples = timelineSamples(sensorTimelineRows, { equipId,
                  after: Number.isFinite(equipThrough) ? equipThrough : -Infinity, stepSec: pack.poll_seconds });
                const [equipAuto, equipModel] = timelineRecords({ equipRec, siteId, rule: r.rule, shared, windowHours, key,
                  runIso, through: equipThrough });
                const equipT = { records: [equipAuto, equipModel], series: null };
                if (equipSamples.length) {
                  const through = equipSamples[equipSamples.length - 1].ms;
                  equipT.series = { uuid: equipTimelineUuid, values: equipSamples.map((x) => ({ ts: new Date(x.ms).toISOString(), real: x.value })),
                    record: { ...equipModel, attrs: { ...equipModel.attrs, fddTimelineThrough: new Date(through).toISOString() } } };
                }
                timelines.push(equipT);
              } else {
              const tuuid = timelineUuid(key, r.rule.id);
              const prev = model.timelines.get(tuuid);
              const prevThrough = prev ? Date.parse((prev.attrs || {}).fddTimelineThrough || '') : NaN;
              // a timestamp is assessed only when every REQUIRED input of the rule has a value there (unknown is not ok)
              const oatSharedTimeline = r.rule.id === 'OAT-METEO' && row && row.shared_point;
              const assessed = oatSharedTimeline ? null
                : histByTs ? (ms) => { const row = histByTs.get(ms); return !!row && r.required.every((role) => row[role] != null); } : null;
              const samples = timelineSamples(timelineRows,
                { assessed, equipId, after: Number.isFinite(prevThrough) ? prevThrough : -Infinity, stepSec: pack.poll_seconds });
              const [auto, model2] = timelineRecords({ equipRec, siteId, rule: r.rule, shared, windowHours, key, runIso, through: prevThrough });
              const t = { records: [auto, model2], series: null };
              if (samples.length) {
                const through = samples[samples.length - 1].ms;
                t.series = { uuid: tuuid, values: samples.map((x) => ({ ts: new Date(x.ms).toISOString(), real: x.value })),
                  record: { ...model2, attrs: { ...model2.attrs, fddTimelineThrough: new Date(through).toISOString() } } };
              }
              timelines.push(t);
              }
            } catch (e) {
              summary.errors++;
              log(`${equipId} ${r.rule.id} timeline: ${errText(e)}`);
            }
          }
        }
        if (!config.dryRun && corrIntervals.length && typeof engine.exec === 'function' && pack.fault_correlation_sql) {
          try {
            const links = await faultCorrelation.correlate(engine, pack.fault_correlation_sql, corrIntervals, correlationRoles);
            faultCorrelation.applyLinks(records, dbRows, links);
          } catch (e) {
            summary.errors++;
            log(`${equipId} fault correlation: ${errText(e)}`);
          }
        }
        if (corrIntervals.length) runUpstreamIntervals.push(...corrIntervals);
        if (config.dryRun) continue;
        if (dbRows.length) pendingDbRows.push(...dbRows);       // timescale: batch write after layer-2 linkage
        if (!records.length) continue;
        queue.meta.push(...records);
        for (const t of timelines) { queue.meta.push(...t.records); if (t.series) queue.series.push(t.series); }
        const ts = new Date(to).toISOString();
        for (const v of values) queue.values.push({ uuid: v.uuid, ts, value: v.value });
      } catch (e) {
        summary.errors++;
        defaultReason = `run error: ${errText(e)}`;
        log(`${equipId}: ${errText(e)}`);
      } finally {
        // previously published results this run did not refresh: flag, never overwrite with a number
        const stale = [];
        for (const [uuid, prev] of model.results) {
          const attrs = prev.attrs || {};
          const ruleId = attrs.ruleRef;
          if (!pack.rules[ruleId] || touched.has(uuid)) continue;
          const expectedUuid = attrs.sensorRef
            ? sensorResultUuid(key, ruleId, attrs.sensorRef)
            : resultUuid(key, ruleId);
          if (uuid !== expectedUuid) continue;
          const why = reasons.get(ruleId) || defaultReason;
          stale.push(staleRecord(prev, why, runIso));
          if (attrs.sensorRef) {
            summary.sensor_results.total++;
            summary.sensor_results.stale++;
            const bucket = why.replace(/\s*\(.*$/s, '').slice(0, 60);
            summary.stale_reasons[bucket] = (summary.stale_reasons[bucket] || 0) + 1;
            const timeline = model.timelines.get(timelineUuid(key, ruleId, attrs.sensorRef));
            if (timeline) stale.push(staleRecord(timeline, why, runIso));
          } else {
            summary.status.stale++;
            const bucket = why.replace(/\s*\(.*$/s, '').slice(0, 60);   // group by the reason, not its details
            summary.stale_reasons[bucket] = (summary.stale_reasons[bucket] || 0) + 1;
          }
        }
        if (stale.length && !config.dryRun) queue.meta.push(...stale);
      }
    }
    if (!config.dryRun && runUpstreamIntervals.length) {
      try {
        const ulinks = faultUpstreamCause.linkFromModel(model, shared, runUpstreamIntervals, config);
        faultUpstreamCause.applyLinks(queue.meta, pendingDbRows, ulinks);
      } catch (e) {
        summary.errors++;
        log(`fault upstream_cause: ${errText(e)}`);
      }
    }
    if (!config.dryRun && pendingDbRows.length && typeof engine.writeResults === 'function') {
      await engine.writeResults(pendingDbRows);
    }
    if (!config.dryRun) {
      const retryMs = Number(config.writeRetryMs) >= 0 && config.writeRetryMs != null ? Number(config.writeRetryMs) : RETRY_BASE_MS;
      await flushWrites(http, queue, summary, log, retryMs);
    }
    if (kind === 'timescale' && engine.newestSample && seenUuids.size) {   // freshness of the source the engine reads
      try { sourceNewest = maxOrNull([sourceNewest, await engine.newestSample([...seenUuids])]); } catch (e) { log(`newest-sample lookup failed: ${errText(e)}`); }
    }
    if (engine.maybeEnforceCap && !config.dryRun) {   // retention cap (a no-op when the TimescaleDB job exists)
      try { summary.cap = await engine.maybeEnforceCap(); } catch (e) { summary.errors++; log(`size cap: ${errText(e)}`); }
    }
  } finally {
    await engine.close();
    // Small edges: hand freed engine memory back now rather than at the next GC.
    if (typeof global.gc === 'function') global.gc();
  }
  const faultHoursOf = (r) => {
    if (r.fault_hours != null && Number.isFinite(Number(r.fault_hours))) return Number(r.fault_hours);
    if (r.unit === 'h') return Number(r.value) || 0;
    return 0;
  };
  const faults = summary.results.filter((r) => r.fault && r.value > 0);
  summary.fault_hours = faults.reduce((sum, r) => sum + faultHoursOf(r), 0);
  const sharedOatKeys = new Set();
  summary.fault_hours_deduped = faults.reduce((sum, r) => {
    if (r.rule === 'OAT-METEO' && r.shared_point && r.subject_point_id) {
      if (sharedOatKeys.has(r.subject_point_id)) return sum;
      sharedOatKeys.add(r.subject_point_id);
    }
    return sum + faultHoursOf(r);
  }, 0);
  if (config.bacnet && config.bacnet.enabled && !config.dryRun) {
    try {
      summary.bacnet = await exportToBacnet(http, summary.results, config.bacnet, log);
    } catch (e) {
      summary.errors++;
      log(`BACnet export: ${errText(e)}`);
    }
  }
  const st = summary.status;
  const sensorStale = summary.sensor_results.stale || 0;
  const reportedStale = st.stale + sensorStale;
  summary.reported_stale = reportedStale;
  const reportedNa = st['not-assessed'] + (summary.sensor_results['not-assessed'] || 0);
  const skippedRoles = Object.entries(summary.roles_skipped_by_unit).filter(([, n]) => n > 0).sort(([a], [b]) => a.localeCompare(b));
  const skippedRoleCount = skippedRoles.reduce((n, [, count]) => n + count, 0);
  const unitSkipText = `roles skipped by unit: ${skippedRoleCount} (${skippedRoles.length ? skippedRoles.map(([role, count]) => `${role} ${count}`).join(', ') : 'none'})`;
  summary.roles_skipped_by_unit_total = skippedRoleCount;
  const fresh = summary.source_freshness;
  fresh.newest_sample = isoOrNull(sourceNewest);
  fresh.age_minutes = sourceNewest == null ? null : Math.round((now - sourceNewest) / 60e3);
  fresh.nf_latest_age_minutes = fresh.nf_latest ? Math.round((now - Date.parse(fresh.nf_latest)) / 60e3) : null;
  // eligible equips (had results, or have runnable rules) but not one output freshly assessed: this run did nothing useful
  if (!config.dryRun && summary.eligible > 0 && st.ok + st.fault === 0) {
    summary.failure = `no fresh results were written for any of ${summary.eligible} eligible equips`;
  }
  // An empty / incomplete MODEL is its own failure with its own reason: never "required roles missing" (#1550)
  if (modelProblem) summary.failure = modelProblem;
  if (summary.airref_vavs && summary.airref_vavs.size) {
    summary.airref_hint = `add airRef to ${summary.airref_vavs.size} VAVs to enable ${summary.airref_rules} rules`;
    summary.airref_vavs = summary.airref_vavs.size;
  }
  for (const line of runReport(summary, windowHours)) log(line);
  log(`open-fdd ${kind}: ${summary.equips} equips, ${summary.rules} rule runs, ${summary.errors} errors, `
    + `${faults.length} with fault time, ${summary.written} values written (window ${windowHours} h); `
    + `ok ${st.ok}, fault ${st.fault}, not-assessed ${reportedNa}, stale ${reportedStale} (equipment ${st.stale}, sensor ${sensorStale}); `
    + `requests: ${summary.requests.metadata} metadata, ${summary.requests.data} data; ${unitSkipText}`);
  return summary;
}

/**
 * Why the model cannot be evaluated at all, or null when it can. "0 equipment" is NOT "required roles missing": it
 * means the model layer was not read completely (paging, #1550), was emptied, or was never built. The text says how
 * many records were read of how many NF reported, and whether results published earlier prove equipment existed.
 * @param {{ sites: any[], equips: any[], points: any[], results: Map<any, any>, read?: { records: number, total: any } }} model
 */
function modelProblemOf(model) {
  const r = model.read || { records: 0, total: null };
  const read = `${r.records} model records read${r.total != null ? ` of totalCount ${r.total}` : ''}`;
  const counts = `${model.sites.length} sites, ${model.equips.length} equipment, ${model.points.length} points`;
  if (!model.equips.length) {
    const had = model.results.size;
    return had
      ? `model incomplete: 0 equipment resolved from the model layer (${counts}; ${read}) although ${had} published results exist; `
        + 'the model layer was not read completely or its equipment records are gone'
      : `model empty: 0 equipment resolved from the model layer (${counts}; ${read}); model the site's equipment in NF (Haystack) first`;
  }
  if (!model.points.length) {
    return `model incomplete: ${model.equips.length} equipment but 0 points loaded (${counts}; ${read}); `
      + `${model.sites.length ? 'the per-site point query returned nothing' : 'no SITE record was found, so no points were queried'}`;
  }
  return null;
}

/** Always-logged run report: engine and window, input freshness, evaluated / written / skipped / stale with reasons. */
function runReport(s, windowHours) {
  const tally = (items, f) => Object.entries(items.reduce((a, x) => ({ ...a, [f(x)]: (a[f(x)] || 0) + 1 }), {}))
    .map(([k, n]) => `${k} x${n}`).join('; ') || 'none';
  const fr = s.source_freshness;
  const age = (m) => (m == null ? '' : ` (${m} min ago)`);
  const lines = [
    `open-fdd run: engine ${s.engine}, data window ${s.window.from} .. ${s.window.to} (${windowHours} h); `
    + `newest input sample in the ${s.engine} source ${fr.newest_sample || 'not read'}${age(fr.age_minutes)}, `
    + `NF latest value ${fr.nf_latest || 'none'}${age(fr.nf_latest_age_minutes)}`,
    `open-fdd counts: eligible ${s.eligible}, evaluated ${s.equips}, written ${s.written}, skipped ${s.skipped.length}, stale ${s.reported_stale ?? s.status.stale} (equipment ${s.status.stale}, sensor ${s.sensor_results.stale || 0}); `
    + `skipped by reason: ${tally(s.skipped, (x) => x.kind)}; stale by reason: ${Object.entries(s.stale_reasons).map(([k, n]) => `${k} x${n}`).join('; ') || 'none'}`,
  ];
  if (typeof s.fault_hours === 'number' && typeof s.fault_hours_deduped === 'number') {
    lines.push(`open-fdd fault hours: ${s.fault_hours.toFixed(3)} h per-equipment roll-up; `
      + `${s.fault_hours_deduped.toFixed(3)} h with shared OAT-METEO outdoor-air sensors counted once`);
  }
  if (s.assumed_feeders) lines.push(`open-fdd run proof: ${s.assumed_feeders} VAVs use the site's only AHU (no airRef)`);
  if (s.airref_hint) lines.push(`open-fdd run proof: ${s.airref_hint}`);
  for (const x of s.skipped.slice(0, 20)) lines.push(`open-fdd skipped ${x.site ? `${x.site}/` : ''}${x.equip}: ${x.detail}`);
  if (s.skipped.length > 20) lines.push(`open-fdd skipped: ${s.skipped.length - 20} more equips (same format)`);
  if (s.failure) lines.push(`open-fdd FAILED: ${s.failure}`);
  return lines;
}

// ---- optional: fault counts on NF's own BACnet server ----------------------------------
// config.bacnet = { enabled: true, firstInstance: 1000 }  (off unless enabled)
// One analog value per (site, equip), "OFDD <site>/<equip> faults" = how many rules had fault time in the
// last window; PROP_DESCRIPTION lists them. Objects are found by name, so instances stay
// put across runs; new equips take the next free instance ≥ firstInstance. Only creates /
// updates NF's own local objects (CreateLocalObject never gets a point uuid).
// BACnet object names are capped at 64 chars; a longer name keeps its head and ends in a short hash of the full name,
// so two long names that share a prefix stay distinct. Without a site (old results) the name is "OFDD <equip> faults".
const BACNET_NAME = (siteId, equipId) => {
  const full = `OFDD ${siteEquipLabel(siteId, equipId)} faults`;
  return full.length <= 64 ? full : `${full.slice(0, 54)}~${crypto.createHash('sha1').update(full).digest('hex').slice(0, 9)}`;
};

function bacnetPlan(results, existing, firstInstance) {
  const byEquip = new Map();   // "site\0equip" -> { site, equip, rules }
  for (const r of results) {
    if (!r.fault) continue;
    const k = `${r.site || ''}\0${r.equip}`;
    if (!byEquip.has(k)) byEquip.set(k, { site: r.site || '', equip: r.equip, rules: [] });
    if (r.value > 0 && !byEquip.get(k).rules.includes(r.rule)) byEquip.get(k).rules.push(r.rule);
  }
  const used = new Set(existing.map((o) => o.instance));
  const byName = new Map(existing.map((o) => [o.name, o.instance]));
  let next = firstInstance;
  const plan = [];
  for (const { site, equip, rules } of [...byEquip.values()].sort((a, b) => siteEquipLabel(a.site, a.equip).localeCompare(siteEquipLabel(b.site, b.equip)))) {
    const name = BACNET_NAME(site, equip);
    let instance = byName.get(name);
    const create = instance == null;
    if (create) {
      while (used.has(next)) next++;
      instance = next;
      used.add(next);
    }
    const description = rules.length ? `Open-FDD faults: ${rules.sort().join(', ')}` : 'Open-FDD: no faults';
    plan.push({ site, equip, name, instance, create, count: rules.length, description: description.slice(0, 250) });
  }
  return plan;
}

async function exportToBacnet(http, results, cfg, log) {
  const first = Number.isInteger(cfg.firstInstance) && cfg.firstInstance > 0 ? cfg.firstInstance : 1000;
  const { data } = await http.get('/api/v1/bacnet/local');
  const prop = (o, p) => {
    const v = ((o.props || []).find((x) => x.property === p) || {}).value || {};
    return v.characterString;
  };
  const existing = ((data && data.objects) || [])
    .filter((o) => o.objectId && o.objectId.objectType === 'OBJECT_ANALOG_VALUE')
    .map((o) => ({ instance: o.objectId.instance, name: prop(o, 'PROP_OBJECT_NAME') || '' }));
  const plan = bacnetPlan(results, existing, first);
  for (const p of plan) {
    const objectId = { objectType: 'OBJECT_ANALOG_VALUE', instance: p.instance };
    const pv = { property: 'PROP_PRESENT_VALUE', value: { real: p.count } };
    const desc = { property: 'PROP_DESCRIPTION', value: { characterString: p.description } };
    if (p.create) {
      await http.post('/api/v1/bacnet/local', { objectId, props: [
        { property: 'PROP_OBJECT_NAME', value: { characterString: p.name } },
        { property: 'PROP_UNITS', value: { enumerated: 95 } },            // no-units
        desc, pv] });
      log(`created BACnet av.${p.instance} ${p.name}`);
    } else {
      await http.patch('/api/v1/bacnet/local', { objectId, props: [pv, desc] });
    }
  }
  return plan.map((p) => ({ object: `av.${p.instance}`, name: p.name, faults: p.count }));
}

/**
 * NF hook entry point; helpers are exported for tests. Extra arguments (pack, createEngine, now) pass through to
 * runFdd. A rule error does not stop the run (everything else is still written), but it must not look like a
 * success to NF: after the last write the hook throws with the per-status summary.
 */
async function hook({ sdk, config, ...rest }) {
  const summary = await runFdd({ sdk, config: config || {}, ...rest });
  if (summary && summary.ok === false && summary.error) {
    const err = new Error(summary.error);
    /** @type {any} */ (err).summary = summary;
    throw err;
  }
  const st = summary.status;
  if (summary.errors || summary.failure) {
    const fr = summary.source_freshness;
    const why = Object.entries(summary.stale_reasons).map(([k, n]) => `${k} x${n}`).join('; ');
    const skipped = Object.entries(summary.skipped.reduce((a, x) => ({ ...a, [x.kind]: (a[x.kind] || 0) + 1 }), {})).map(([k, n]) => `${k} x${n}`).join('; ');
    const err = new Error((summary.errors ? `open-fdd: ${summary.errors} error${summary.errors === 1 ? '' : 's'} during the run (see the log); ` : 'open-fdd: ')
      + (summary.failure ? `${summary.failure}; ` : '')
      + `ok ${st.ok}, fault ${st.fault}, not-assessed ${st['not-assessed'] + (summary.sensor_results['not-assessed'] || 0)}, stale ${st.stale + (summary.sensor_results.stale || 0)} (equipment ${st.stale}, sensor ${summary.sensor_results.stale || 0}); `
      + `eligible ${summary.eligible}, evaluated ${summary.equips}, written ${summary.written}, skipped ${summary.skipped.length}${skipped ? ` (${skipped})` : ''}`
      + `${why ? `; stale reasons: ${why}` : ''}; engine ${summary.engine}, window ${summary.window.from} .. ${summary.window.to}; `
      + `newest input sample ${fr.newest_sample || 'not read'}, NF latest value ${fr.nf_latest || 'none'}`);
    /** @type {any} */ (err).summary = summary;
    throw err;
  }
  return summary;
}
module.exports = Object.assign(hook, { epochGrid, loadShared, applyOatPolicy, siteOccupancy, siteZoneFraction, siteZoneBandFor, ZONE_FRACTION_ROLE, runFdd, loadRoleLimitOverrides, modelProblemOf, loadModel, pickEngine, duckdbLoadable: engineBuild.duckdbLoadable, nameUuid, resultKey, resultUuid, sensorResultUuid, timelineUuid, timelineSamples, buildInput, buildSensorInput, siPlan, resultValue, equipmentResult, resultRecords, OFDD_RESULT_ATTRS, bacnetPlan, chunkBySize });
