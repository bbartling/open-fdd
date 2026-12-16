// node --test nf-app/tests/fault-upstream-cause.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const upstream = require("../hooks/lib/fault-upstream-cause.js");

const model = {
  equips: [
    { name: "ahu-1", uuid: "u1", attrs: { siteRef: "site-1", dis: "ahu-1", ahu: true } },
    { name: "vav-1", uuid: "u2", attrs: { siteRef: "site-1", dis: "vav-1", airRef: "ahu-1", vav: true } },
  ],
};
const shared = {
  catalog: { equipment_kinds: { ahu: ["ahu"], vav: ["vav"] } },
  equipKinds: (rec) => (rec.attrs.ahu ? ["ahu"] : rec.attrs.vav ? ["vav"] : []),
  idOf: (rec) => rec.name,
};

test("layer 2 links overlapping VAV fault to upstream AHU fault", () => {
  const intervals = [
    { equipment_id: "ahu-1", rule_id: "FC6", series_id: "", sensor_role: "", ts_start: 1000, ts_end: 2000 },
    { equipment_id: "vav-1", rule_id: "ZONE-TEMP-SP", series_id: "", sensor_role: "", ts_start: 1500, ts_end: 2500 },
  ];
  const links = upstream.linkFromModel(model, shared, intervals, {});
  assert.equal(links.length, 1);
  assert.equal(links[0].upstream_equipment_id, "ahu-1");
  assert.equal(links[0].downstream_equipment_id, "vav-1");

  const records = [
    { layer: "model", attrs: { equipRef: "vav-1", ruleRef: "ZONE-TEMP-SP", sensorRef: "" } },
    { layer: "model", attrs: { equipRef: "ahu-1", ruleRef: "FC6", sensorRef: "" } },
  ];
  upstream.applyLinks(records, [], links);
  const payload = JSON.parse(records[0].attrs.fddUpstreamCause);
  assert.equal(payload.kind, "mechanical_upstream");
  assert.equal(payload.causes[0].equipment_id, "ahu-1");
  assert.equal(records[1].attrs.fddUpstreamCause, undefined);
});