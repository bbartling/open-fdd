// GENERATED COPY of shared/hooks/settings.js by scripts/nf/sync_shared.py: edit the source, then re-run the script.
'use strict';
/**
 * Hook settings, the way NF 3.10.x actually stores them (5.0.6, #1550).
 *
 * NF does NOT persist a hook-definition `config` (UpdateHook has no such field: the stored hook shows
 * `config: null`), and a hook process gets no app environment. What persists is the app's OPTIONS (Settings of the
 * app in the NF console, or PATCH /api/v1/apps/<id> with updateMask ["options"] + ["configuration"]). The hook
 * runtime hands the option values to the hook as `ctx.config`, one flat map of scalars:
 *
 *   engine       string  "auto" | "duckdb" | "timescale"
 *                        auto: Timescale on the Timescale build or when that option is set, otherwise Node DuckDB.
 *                        sqlite and pglite were removed. Naming either fails the run. A DuckDB load failure is an error.
 *   windowHours  number  (a string such as "24" is accepted)
 *   timescale    string  (secret) the connection as JSON {"host","port","database","user","password"} or a postgres:// URL
 *   latitude     number  weather: site latitude when neither NF Sites nor the model has one
 *   longitude    number
 *   site         string  weather: which NF site when several have coordinates
 *   weather      bool    weather: false = OFF: no outbound HTTP at all, the hook returns {skipped, reason: "weather disabled"}
 *                        (alias weatherEnabled; default on; see weatherEnabled() below)
 *   exporters    string  weather: where the values go besides the hook variables: "bacnet-av" (default when NF's BACnet
 *                        server is present), a comma list or a JSON array, "none" = variables only
 *   timezone     string  IANA zone for the site when the model site has none (fdd occupancy schedule, charts; #1587)
 *   schedule     string  the site's weekly occupancy calendar as JSON, the same document the Overview editor saves on
 *                        Timescale (OCC-CALENDAR): {"timezone","days":{"mon":{"occupied","start","end"},...},"zone_band":{"lo_c","hi_c"}}.
 *                        The only place a DuckDB site stores it. Blank = not set (the NF schedule, then the default). See parseSchedule().
 *   assumeSingleFeeder  bool  default on: a VAV with no airRef uses the site's only AHU as run proof (same as RCx).
 *                        false: that VAV is no_run_proof until it has airRef
 *   zoneMinValidShare   number 0..1, default 0.5: SCHED-MOTOR-OFFHRS decides a time step only when at least this share of the
 *                        zones the scope serves report a fresh temperature (ceil(share * zones), at least 1); fewer = unknown.
 *                        0 = any one reporting zone decides. Outside 0..1 the run fails and names the option.
 *
 * Options cannot hold nested objects, so `timescale` arrives as a STRING; this module turns the scalar form into
 * the object form the code wants. An object (a test, or a future NF that does store hook config) passes through.
 * Nothing here logs or returns a secret: errors name the option and never echo its value.
 */

/** Options whose value is an object/array in the code but arrives as a JSON string in NF options. */
const JSON_OPTIONS = ['timescale', 'history', 'bacnet', 'equips', 'schedule'];
const NUMBER_OPTIONS = ['windowHours', 'latitude', 'longitude', 'writeRetryMs', 'parquetRetentionDays', 'duckdbThreads', 'zoneMinValidShare'];
const BOOLEAN_OPTIONS = ['dryRun', 'bacnetMirror', 'bacnet_mirror', 'weather', 'weatherEnabled', 'assumeSingleFeeder'];

/** NF typed values, e.g. { string: "x" } / { signed: 24 } / { boolean: true } (as GetApplications shows an option). */
const TYPED_KEYS = ['string', 'signed', 'unsigned', 'double', 'real', 'boolean'];

/** @param {any} v */
function unwrapTyped(v) {
  if (v && typeof v === 'object' && !Array.isArray(v)) {
    const keys = Object.keys(v);
    if (keys.length === 1 && TYPED_KEYS.includes(keys[0])) return v[keys[0]];
  }
  return v;
}

/** @param {any} v */
const blank = (v) => v === undefined || v === null || (typeof v === 'string' && v.trim() === '');

/**
 * Where the missing-settings messages point to. Kept in one place so fdd, history and doctor say the same thing.
 */
const TIMESCALE_WHERE = 'set the app option "timescale" (NF console > app settings: a JSON string '
  + '{"host","port","database","user","password"} or a postgres:// URL; docs/install.md) '
  + 'or the hook config "timescale" (an object) on a NF that stores hook config';

/**
 * The Timescale connection as an object, from a string option or an object. Returns null when absent/blank.
 * Throws a clear Error (naming the option, never its value) when it is present but unusable.
 * @param {any} value
 * @returns {Record<string, any> | null}
 */
function parseTimescale(value) {
  const v = unwrapTyped(value);
  if (blank(v)) return null;
  if (typeof v === 'object') return v;
  const text = String(v).trim();
  if (/^postgres(ql)?:\/\//i.test(text)) return { connectionString: text };
  if (text.startsWith('{')) {
    try {
      const o = JSON.parse(text);
      if (o && typeof o === 'object' && !Array.isArray(o)) return o;
    } catch (_) { /* fall through: the parse error text can quote the secret, so it is not shown */ }
  }
  throw new Error('app option "timescale" is set but is not valid JSON (an object with host or connectionString) '
    + 'or a postgres:// URL; its value is not shown because it holds a password. Fix it: ' + TIMESCALE_WHERE);
}

/**
 * Same as parseTimescale, but the engine "timescale" needs one: throws the single clear "not found" message.
 * @param {any} value
 * @returns {Record<string, any>}
 */
function requireTimescale(value) {
  const o = parseTimescale(value);
  if (!o || !(o.connectionString || o.host)) {
    throw new Error('Timescale connection settings not found' + (o ? ' (the setting has no host or connectionString)' : '')
      + ': ' + TIMESCALE_WHERE);
  }
  return o;
}

/** @param {any} v @returns {any} */
function toBool(v) {
  if (typeof v === 'boolean') return v;
  const s = String(v).trim().toLowerCase();
  if (['true', '1', 'yes', 'on'].includes(s)) return true;
  if (['false', '0', 'no', 'off'].includes(s)) return false;
  return v;
}

/**
 * ctx.config as the code wants it: typed values unwrapped, blank options dropped (an empty option is "not set",
 * it must not beat a default), numbers / booleans / JSON options converted from their string form. A JSON option
 * that does not parse is kept as is (the consumer reports it; `timescale` is reported by requireTimescale).
 * Returns a copy; the input is untouched.
 * @param {any} raw
 * @returns {Record<string, any>}
 */
function normalizeConfig(raw) {
  /** @type {Record<string, any>} */
  const out = {};
  for (const [k, v0] of Object.entries(raw && typeof raw === 'object' ? raw : {})) {
    const v = unwrapTyped(v0);
    if (blank(v)) continue;
    if (NUMBER_OPTIONS.includes(k) && typeof v === 'string' && Number.isFinite(Number(v))) out[k] = Number(v);
    else if (BOOLEAN_OPTIONS.includes(k)) out[k] = toBool(v);
    else if (JSON_OPTIONS.includes(k) && typeof v === 'string') {
      if (k === 'timescale') {
        try { out[k] = parseTimescale(v); } catch (_) { out[k] = v; }   // bad value: kept, requireTimescale explains
      } else {
        try { out[k] = JSON.parse(v); } catch (_) { out[k] = v; }
      }
    } else out[k] = v;
  }
  return out;
}

/**
 * The app option `schedule` as a validated calendar document, or null when it is not set. A string is parsed as JSON; an
 * object (normalizeConfig already parsed it) passes through. `normalizeCalendar` is occupancy.js `normalizeCalendar`
 * (injected, so this module needs no static code). Validation is strict, so a bad time,
 * zone or zone band is refused with a plain message instead of being half used. Never logs more than the reason.
 * @param {any} value the option value
 * @param {(raw: any, opts?: any) => any} normalizeCalendar
 * @returns {any | null}
 */
function parseSchedule(value, normalizeCalendar) {
  const v = unwrapTyped(value);
  if (blank(v)) return null;
  let doc = v;
  if (typeof v === 'string') {
    try { doc = JSON.parse(v); } catch (e) {
      throw new Error('app option "schedule" is not valid JSON: ' + /** @type {Error} */ (e).message);
    }
  }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
    throw new Error('app option "schedule" must be a JSON object {"timezone","days":{"mon":{"occupied","start","end"},...}}');
  }
  try { return normalizeCalendar(doc, { strict: true }); } catch (e) {
    throw new Error('app option "schedule" is invalid: ' + /** @type {Error} */ (e).message);
  }
}

/**
 * Is the web weather fetch ON? Default yes. The app option `weather` (alias `weatherEnabled`) set to false turns it off
 * (a normalized config: booleans already converted). Either one saying false wins. Used by the weather hook (no HTTP
 * when off), the fdd hook (stale weather points are not bound; local OAT fallback) and kept in step with `doctor`
 * (scripts/nf/hooks/nf_app_sync.py weather_enabled).
 * @param {any} config
 * @returns {boolean}
 */
function weatherEnabled(config) {
  const c = config || {};
  return !(toBool(c.weather) === false || toBool(c.weatherEnabled) === false);
}

/**
 * Assume the site's only AHU feeds VAVs that have no airRef? Default yes, so FDD and RCx agree.
 * Set the app option assumeSingleFeeder to false to require an explicit airRef.
 * @param {any} config
 * @returns {boolean}
 */
function assumeSingleFeeder(config) {
  const c = config || {};
  if (!Object.prototype.hasOwnProperty.call(c, 'assumeSingleFeeder')) return true;
  return toBool(c.assumeSingleFeeder) !== false;
}

/**
 * App option zoneMinValidShare: the share (0-1) of a scope's zones that must report for a zone-fraction time step to count.
 * Default 0.5; 0 keeps any valid zone. Throws an Error naming the option when it is set but not a number in 0..1.
 * @param {any} config
 * @returns {number}
 */
function zoneMinValidShare(config) {
  const c = config || {};
  if (!Object.prototype.hasOwnProperty.call(c, 'zoneMinValidShare') || blank(c.zoneMinValidShare)) return 0.5;
  const v = unwrapTyped(c.zoneMinValidShare);
  const n = typeof v === 'number' ? v : (typeof v === 'string' && v.trim() !== '' ? Number(v) : NaN);
  if (!Number.isFinite(n) || n < 0 || n > 1) throw new Error('app option "zoneMinValidShare" must be a number from 0 to 1 (default 0.5; 0 = any reporting zone)');
  return n;
}

/**
 * `text` with the connection's secrets removed (password, password inside a URL), for logs and error messages.
 * @param {any} text
 * @param {any} [conn] the timescale settings object, when known
 * @returns {string}
 */
function redact(text, conn) {
  let s = String(text);
  // Replace the known connection string BEFORE userinfo masking, otherwise masking
  // changes the string and leaves query credentials such as ?password=secret exposed.
  if (conn && typeof conn === 'object' && conn.connectionString) {
    s = s.split(String(conn.connectionString)).join('postgres://***');
  }
  s = s.replace(/(postgres(?:ql)?:\/\/[^:/@\s]*:)[^@\s]*@/gi, '$1***@');
  // Query passwords independently of a full connectionString match (partial URL fragments
  // in error text can still carry ?password=secret after userinfo masking).
  s = s.replace(/([?&]password=)[^&\s]*/gi, '$1***');
  const pw = conn && typeof conn === 'object' ? conn.password : null;
  if (pw != null && String(pw).length > 0) {
    const secret = String(pw);
    // A short bare secret cannot be reliably distinguished from ordinary text.
    // Omit the driver diagnostic when the redacted message still contains it.
    if (secret.length < 3 && s.includes(secret)) return 'Timescale connection failed (driver detail redacted)';
    s = s.split(secret).join('***');
  }
  return s;
}

module.exports = { parseSchedule, weatherEnabled, assumeSingleFeeder, zoneMinValidShare, normalizeConfig, parseTimescale, requireTimescale, redact, unwrapTyped, TIMESCALE_WHERE };
