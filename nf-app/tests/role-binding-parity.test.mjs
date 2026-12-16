// The same AHU/VAV fixture as tests/test_role_binding_parity.py. fdd.js bindRoles and plot-spec.js bindRoles
// must return the fixture's expect lists, and neither a discharge temperature nor a heating valve command
// fills both the air-handler role and the terminal-unit role.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const fixture = JSON.parse(fs.readFileSync(join(root, "tests/fixtures/ahu_vav_role_binding.json"), "utf8"));
const catalog = JSON.parse(fs.readFileSync(join(root, "sql/fdd/generated/fdd-catalog.json"), "utf8"));

const ctx = vm.createContext({ console });
vm.runInContext(fs.readFileSync(join(root, "nf-app/static/model.js"), "utf8"), ctx, { filename: "model.js" });
vm.runInContext(fs.readFileSync(join(root, "nf-app/static/fdd.js"), "utf8"), ctx, { filename: "fdd.js" });
const bindRoles = vm.runInContext("bindRoles", ctx);

const specSrc = fs.readFileSync(join(root, "nf-app/static/plot-spec.js"), "utf8").replace("const api = {", "const api = { bindRoles,");
const sandbox = { module: { exports: {} }, console };
vm.runInNewContext(specSrc, sandbox, { filename: "plot-spec.js" });
const specBind = sandbox.module.exports.bindRoles;

const pairs = [
  ["discharge_air_temperature", "terminal_unit_discharge_air_temperature"],
  ["heating_valve_position_command", "terminal_unit_heating_valve_position_command"],
];

function equip(row) {
  return { name: row.id, attrs: { id: row.id, markers: row.markers, siteRef: fixture.site } };
}

function points(row) {
  return row.points.map((p) => ({ uuid: p.id, name: p.id, tags: p.markers, cls: p.cls, equipRef: row.id, siteRef: fixture.site }));
}

function ids(bound) {
  return Object.fromEntries(fixture.roles.map((role) => [role, (bound[role] || []).map((p) => p.uuid)]));
}

test("fdd.js and plot-spec.js match the shared AHU/VAV fixture", () => {
  assert.deepEqual(catalog.equip_marker_implies.vav, ["airTerminalUnit"]);
  for (const row of fixture.equipment) {
    const rec = equip(row), pool = points(row);
    const got = ids(bindRoles(fixture.roles, pool, catalog, rec));
    assert.deepEqual(got, row.expect, row.id);
    assert.deepEqual(ids(specBind(fixture.roles, pool, catalog, rec)), row.expect, `${row.id} plot-spec`);
    for (const [left, right] of pairs) {
      const overlap = got[left].filter((id) => got[right].includes(id));
      assert.deepEqual(overlap, [], `${row.id} ${left}`);
    }
  }
});
