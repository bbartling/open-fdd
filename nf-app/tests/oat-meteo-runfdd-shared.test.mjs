// #1949: real runFdd must bind one outdoor-air uuid to every sharing AHU (pager merge + equipRefs).
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const hook = require("../hooks/fdd.js");
const engines = require("../hooks/lib/engines.js");
const { createEngine, releaseDuckDb } = engines;

const pgPack = JSON.parse(readFileSync(new URL("../rules/pack-postgres.json", import.meta.url), "utf8"));

const STEP = pgPack.poll_seconds;
const NOW = Date.parse("2026-11-09T15:02:00Z");
const SHARED = "00000000-0000-4000-8000-0000000a0101";
const WX = "00000000-0000-4000-8000-0000000a0102";

let unavailable = "";
try { await import("@duckdb/node-api"); } catch (e) { unavailable = `@duckdb/node-api not loadable here: ${e.message}`; }
const duckOpts = { skip: unavailable || false };

const MODEL = [
  { uuid: "s1", name: "site-a", pointType: "SITE", attrs: { id: "site-a", markers: "site" } },
  ...["AHU-1", "AHU-2", "AHU-3"].map((id, i) => ({
    uuid: `e${i}`, name: id, pointType: "EQUIPMENT", attrs: { id, siteRef: "site-a", markers: "equip,ahu" },
  })),
];

const oatRec = (equipRef) => ({
  uuid: SHARED, name: "OAT", layer: "default", pointType: "POINT",
  attrs: { siteRef: "site-a", equipRef, markers: "point,his,sensor,outside,air,temp", class: "outside-air-temp-sensor", unit: "°C", dis: `OAT ${equipRef}` },
});
const WX_REC = {
  uuid: WX, name: "web-oat", layer: "default", pointType: "POINT",
  attrs: { siteRef: "site-a", weatherStationRef: "wx-1", markers: "point,his,weather,outside,air,temp,sensor", unit: "°C", dis: "Web OAT" },
};
const DEFAULT_POINTS = [oatRec("AHU-1"), oatRec("AHU-2"), WX_REC];

/** Fake NF: model layer, default points (duplicate uuid rows), resampled history. */
function fakeHttp() {
  return {
    writes: { points: [], data: [] },
    async post(p, body) {
      if (p !== "/api/v1/point/query") throw new Error("unexpected POST " + p);
      if (body.layer === "model") return { data: { points: MODEL, totalCount: String(MODEL.length) } };
      return { data: { points: DEFAULT_POINTS, totalCount: String(DEFAULT_POINTS.length) } };
    },
    async get(p) {
      if (!p.startsWith("/api/v1/point/data?")) throw new Error("unexpected GET " + p);
      const uuids = [...p.matchAll(/uuids=([^&]+)/g)].map((m) => decodeURIComponent(m[1]));
      const series = (uuid) => {
        const values = [];
        const bas = uuid === SHARED ? 25 : uuid === WX ? 18 : 1;
        for (let t = NOW - 24 * 3600e3; t < NOW; t += STEP * 1e3) values.push({ ts: new Date(t).toISOString(), double: bas });
        return { uuid, values };
      };
      return { data: { data: uuids.map(series) } };
    },
  };
}

after(async () => { await releaseDuckDb(); });

test("runFdd duckdb: two AHUs sharing one outdoor-air uuid both run OAT-METEO with shared_point", duckOpts, async () => {
  const http = fakeHttp();
  const s = await hook.runFdd({
    sdk: { http, logEvent() {} },
    config: { engine: "duckdb", dryRun: true, windowHours: 24 },
    pack: pgPack,
    createEngine,
    now: NOW,
    hasDuckdb: () => true,
  });
  assert.equal(s.failure, null, JSON.stringify(s));
  const oat = s.results.filter((r) => r.rule === "OAT-METEO");
  const byEquip = Object.fromEntries(oat.map((r) => [r.equip, r]));
  assert.ok(byEquip["AHU-1"], "AHU-1 OAT-METEO result");
  assert.ok(byEquip["AHU-2"], "AHU-2 OAT-METEO result (second equip binding)");
  assert.equal(byEquip["AHU-1"].subject_point_id, SHARED);
  assert.equal(byEquip["AHU-2"].subject_point_id, SHARED);
  assert.equal(byEquip["AHU-1"].shared_point, true);
  assert.equal(byEquip["AHU-2"].shared_point, true);
  assert.ok(typeof s.fault_hours_deduped === "number");
});
