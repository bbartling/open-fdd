// Multi-point history: one y-axis per display unit, binary points on a shared 0-1 axis, cap of picked points.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const H = createRequire(import.meta.url)("../static/history-axes.js");
const e = (uuid, unit, binary = false) => ({ uuid, name: `n-${uuid}`, unit, binary });

test("one axis per distinct unit, in first-seen order", () => {
  const axes = H.groupAxes([e("a", "°F"), e("b", "%"), e("c", "°F"), e("d", "psi")]);
  assert.deepEqual(axes.map((a) => a.unit), ["°F", "%", "psi"]);
  assert.deepEqual(axes[0].entries.map((x) => x.uuid), ["a", "c"]);
  assert.equal(axes.length, 3);
});

test("unitless numeric points share one labelled axis", () => {
  const axes = H.groupAxes([e("a", ""), e("b", undefined), e("c", "kW")]);
  assert.deepEqual(axes.map((a) => a.label), ["unitless", "kW"]);
  assert.equal(axes[0].entries.length, 2);
});

test("binary points share one 0-1 axis, placed last, drawn as step lines", () => {
  const axes = H.groupAxes([e("s", "", true), e("t", "°C"), e("u", "%", true)]);
  assert.deepEqual(axes.map((a) => a.label), ["°C", "on / off"]);
  assert.equal(axes[1].binary, true);
  const y = H.yAxes(axes);
  assert.equal(y[1].min, 0);
  assert.equal(y[1].max, 1);
  const series = H.seriesFor(axes, (u) => [[0, u]]);
  assert.deepEqual(series.map((s) => [s.name, s.yAxisIndex, s.step]), [["n-t", 0, false], ["n-s", 1, "end"], ["n-u", 1, "end"]]);
});

test("axis placement: first left, second right, further ones offset on the right", () => {
  const axes = H.groupAxes([e("a", "a"), e("b", "b"), e("c", "c"), e("d", "d")]);
  const y = H.yAxes(axes);
  assert.deepEqual(y.map((a) => a.position), ["left", "right", "right", "right"]);
  assert.deepEqual(y.map((a) => a.offset), [0, 0, H.AXIS_WIDTH, 2 * H.AXIS_WIDTH]);
  assert.deepEqual(y.map((a) => a.name), ["a", "b", "c", "d"]);
  assert.equal(H.gridFor(axes).right, 20 + 3 * H.AXIS_WIDTH);
  assert.equal(H.gridFor(H.groupAxes([e("a", "a")])).right, 20);
});

test("series point at their axis and the tooltip suffix carries the unit", () => {
  const built = H.buildOption([e("a", "°C"), e("b", "%"), e("c", "°C")], (u) => [[1, u]]);
  assert.deepEqual(built.series.map((s) => s.yAxisIndex), [0, 0, 1]);
  assert.equal(built.yAxis.length, 2);
  assert.equal(H.unitSuffix(built.axes[0]), " °C");
  assert.equal(H.unitSuffix(H.groupAxes([e("x", "")])[0]), "");
  assert.equal(H.unitSuffix(H.groupAxes([e("x", "", true)])[0]), "");
});

test("the picked list is capped and duplicates are ignored", () => {
  let list = [];
  for (let i = 0; i < H.MAX_POINTS; i++) list = H.addPoint(list, `p${i}`).list;
  assert.equal(list.length, 8);
  const over = H.addPoint(list, "extra");
  assert.equal(over.list.length, 8);
  assert.match(over.error, /At most 8 points/);
  assert.deepEqual(H.addPoint(list, "p0"), { list, error: "" });
  assert.equal(H.removePoint(list, "p3").length, 7);
  assert.equal(H.addPoint(H.removePoint(list, "p3"), "extra").error, "");
});

test("same-named points get the equipment label, then (n); suffixes are per series index", () => {
  const ent = (uuid, equip, unit) => ({ uuid, name: "Zone temp", equip, unit, binary: false });
  const named = H.uniqueNames([ent("a", "VAV-3", "°F"), ent("b", "VAV-4", "°F"), { uuid: "c", name: "Other", equip: "VAV-3", unit: "%" }]);
  assert.deepEqual(named.map((x) => x.name), ["Zone temp · VAV-3", "Zone temp · VAV-4", "Other"]);
  const same = H.uniqueNames([ent("a", "VAV-3", "°F"), ent("b", "VAV-3", "°F")]);
  assert.deepEqual(same.map((x) => x.name), ["Zone temp · VAV-3", "Zone temp · VAV-3 (2)"]);
  const noEquip = H.uniqueNames([ent("a", "", "°F"), ent("b", "", "°F")]);
  assert.deepEqual(noEquip.map((x) => x.name), ["Zone temp", "Zone temp (2)"]);
  const built = H.buildOption([ent("a", "V3", "°F"), ent("b", "V4", "%"), ent("c", "V5", "°F")], () => []);
  assert.deepEqual(built.series.map((s) => s.name), ["Zone temp · V3", "Zone temp · V5", "Zone temp · V4"].map((n) => n));
  assert.deepEqual(built.suffixes, [" °F", " °F", " %"]);
  assert.equal(new Set(built.series.map((s) => s.name)).size, 3);
});
