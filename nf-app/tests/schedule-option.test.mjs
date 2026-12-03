// The app option `schedule` (the occupancy calendar as JSON; the DuckDB home of OCC-CALENDAR): parsing in lib/settings.js
// and its place in siteOccupancy's precedence: saved Timescale calendar > app option > NF ScheduleManager > default.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const settings = require("../hooks/lib/settings.js");
const O = require("../static/occupancy.js");
const fdd = require("../hooks/fdd.js");

const doc = { timezone: "America/Chicago", days: { sat: { occupied: false } }, zone_band: { lo_c: 20, hi_c: 24 } };
const parse = (v) => settings.parseSchedule(v, O.normalizeCalendar);

test("settings: the schedule option is a JSON option; a string, an object and a typed value all parse to the canonical calendar", () => {
  const fromString = parse(JSON.stringify(doc));
  assert.deepEqual(parse(doc), fromString);
  assert.deepEqual(parse({ string: JSON.stringify(doc) }), fromString);
  assert.equal(fromString.days.mon.start, "07:00", "missing fields take the defaults");
  assert.equal(fromString.days.sat.occupied, false);
  assert.deepEqual(fromString.zone_band, { lo_c: 20, hi_c: 24 });
  assert.deepEqual(settings.normalizeConfig({ schedule: JSON.stringify(doc) }).schedule, doc, "normalizeConfig parses the JSON string");
  assert.equal(settings.normalizeConfig({ schedule: "" }).schedule, undefined, "a blank option is not set");
  for (const blank of [undefined, null, "", "   "]) assert.equal(parse(blank), null);
});

test("settings: an invalid schedule option is refused with a clear message, never silently half used", () => {
  assert.throws(() => parse("{nope"), /app option "schedule" is not valid JSON/);
  assert.throws(() => parse("[]"), /must be a JSON object/);
  assert.throws(() => parse("7"), /must be a JSON object/);
  assert.throws(() => parse({ days: { mon: { start: "24:00" } } }), /app option "schedule" is invalid: mon\.start must be HH:MM/);
  assert.throws(() => parse({ timezone: "Mars/Olympus" }), /unknown timezone/);
  assert.throws(() => parse({ days: { funday: {} } }), /unknown day funday/);
  assert.throws(() => parse({ zone_band: { lo_c: 25, hi_c: 20 } }), /inverted/, "a bad zone band is a save-grade error");
});

test("defaults: Mon-Fri 07-17, Sat/Sun 09-13 = 58 h/week, comfort band 69-75 F (20.5556-23.8889 C)", () => {
  const d = O.defaultCalendar("America/Chicago");
  assert.equal(O.occupiedHoursPerWeek(d), 58);
  assert.deepEqual(d.days.mon, { occupied: true, start: "07:00", end: "17:00" });
  assert.deepEqual(d.days.sat, { occupied: true, start: "09:00", end: "13:00" });
  assert.deepEqual(d.days.sun, { occupied: true, start: "09:00", end: "13:00" });
  const b = O.zoneBandOf(d);
  assert.equal(b.source, "default");
  assert.ok(Math.abs(b.lo_c - 20.5556) < 1e-4 && Math.abs(b.hi_c - 23.8889) < 1e-4);
});

const shared = { idOf: (r) => r.attrs.id || r.name };
const model = { sites: [{ name: "s", attrs: { id: "s", tz: "America/Chicago" } }], points: [] };
const noSchedules = { get: async () => ({ data: { schedules: [], totalCount: "0" } }) };

test("siteOccupancy precedence: saved calendar > schedule option > NF schedule / default", async () => {
  const optionCal = O.normalizeCalendar({ timezone: "America/Chicago", days: { mon: { start: "05:00", end: "06:00" } } }, { strict: true });
  const savedCal = { revision: 4, calendar: { timezone: "America/Chicago", days: { mon: { start: "10:00", end: "11:00" } } } };
  const base = { http: noSchedules, model, shared, siteId: "s", config: {} };
  const monAt = (occ, h) => occ.at(Date.UTC(2026, 10, 2, h + 6, 0));          // Mon 2026-11-02, CST = UTC-6
  const saved = await fdd.siteOccupancy({ ...base, cache: {}, calendar: savedCal, scheduleOption: optionCal });
  assert.equal(saved.source, "calendar"); assert.equal(monAt(saved, 10), true); assert.equal(monAt(saved, 5), false);
  const opt = await fdd.siteOccupancy({ ...base, cache: {}, calendar: null, scheduleOption: optionCal });
  assert.equal(opt.source, "option"); assert.equal(opt.revision, null); assert.equal(opt.tz, "America/Chicago");
  assert.match(opt.label, /\(app option schedule\)$/);
  assert.equal(monAt(opt, 5), true); assert.equal(monAt(opt, 10), false);
  const none = await fdd.siteOccupancy({ ...base, cache: {}, calendar: null, scheduleOption: null });
  assert.equal(none.source, "default"); assert.match(none.label, /schedule 58 h\/week \(default\)/);
  assert.equal(monAt(none, 7), true); assert.equal(monAt(none, 6), false);
  const sat = (occ, h) => occ.at(Date.UTC(2026, 10, 7, h + 6, 0));            // Sat 2026-11-07
  assert.equal(sat(none, 9), true, "Saturday 09:00 is occupied by default"); assert.equal(sat(none, 13), false);
});

test("the schedule option is declared (blank default) for the Full install", () => {
  const text = readFileSync(new URL("../../scripts/nf/build_app_dist.py", import.meta.url), "utf8");
  assert.match(text, /_opt\("schedule", [^\n]*Sat\/Sun 09-13'\)/);
});
