// The Overview occupancy editor must render without throwing, and its day-row
// controls must use the calendar field names (occupied / start / end).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const dir = new URL("../static/", import.meta.url);

function el(tag) {
  const e = {
    tagName: String(tag).toUpperCase(),
    children: [],
    textContent: "",
    hidden: false,
    isConnected: true,
    className: "",
    type: "",
    value: "",
    checked: false,
    disabled: false,
    id: "",
    classList: { add() {}, remove() {} },
    setAttribute() {},
    addEventListener() {},
    append(...nodes) {
      for (const n of nodes) {
        if (!n) continue;
        this.children.push(n);
        n.isConnected = true;
      }
    },
    replaceChildren(...nodes) {
      this.children = [];
      this.append(...nodes);
    },
  };
  return e;
}

function walk(node, acc = []) {
  acc.push(node);
  for (const c of node.children || []) walk(c, acc);
  return acc;
}

/** Load the editor into a fake DOM. engine: the #engineBuild badge ("duckdb" | "timescale" | none); apps: the GET /api/v1/apps answer. */
function setup({ engine = "", apps = null } = {}) {
  const host = el("section");
  host.id = "overviewOccupancy";
  const byId = new Map([["overviewOccupancy", host]]);
  if (engine) { const b = el("span"); b.dataset = { ofddEngine: engine }; byId.set("engineBuild", b); }
  const calls = { api: [], hook: 0 };
  const ctx = vm.createContext({
    console,
    Date,
    Math,
    JSON,
    Intl,
    location: { pathname: "/api/v1/apps/static/open-fdd/" },
    api: async (path) => { calls.api.push(path); return apps; },
    setTimeout,
    clearTimeout,
    document: {
      getElementById: (id) => byId.get(id) || null,
      createElementNS: (_ns, tag) => el(tag),
      createElement: (tag) => {
        const e = el(tag);
        const desc = Object.getOwnPropertyDescriptor(e, "id");
        Object.defineProperty(e, "id", {
          get: () => desc.get ? desc.get.call(e) : e._id || "",
          set(v) { e._id = v; if (v) byId.set(v, e); },
          configurable: true,
          enumerable: true,
        });
        return e;
      },
    },
  });
  for (const f of ["zone-band.js", "occupancy.js", "occupancy-editor.js"]) {
    vm.runInContext(readFileSync(new URL(f, dir), "utf8"), ctx, { filename: f });
  }
  ctx.ofddTuning = { callHook: async () => { calls.hook++; return { ok: true, source: "default", calendar: null, active: {} }; } };
  return { host, ctx, calls };
}

test("Overview occupancy editor draws a calendar without throwing on .disabled", async () => {
  const { host, ctx } = setup();
  await assert.doesNotReject(() => ctx.ofddOccupancyEditor.render({
    site: "site-a",
    timezone: "America/Chicago",
    onChange: () => {},
  }));
  const nodes = walk(host);
  const occupied = nodes.filter((n) => n.type === "checkbox");
  const times = nodes.filter((n) => n.type === "time");
  assert.equal(occupied.length, 7, "one Occupied checkbox per day");
  assert.equal(times.length, 14, "start and end time inputs per day");
  assert.equal(occupied.filter((n) => n.checked).length, 7, "Mon-Sun occupied by default (weekends 09:00-13:00)");
  assert.ok(nodes.some((n) => /58/.test(String(n.textContent))), "default calendar is 58 h/week");
  assert.ok(occupied.every((n) => n.disabled === false), "inputs stay enabled after the first draw");
  const src = readFileSync(new URL("occupancy-editor.js", dir), "utf8");
  assert.match(src, /\["occupied", "checkbox"\]/);
  assert.doesNotMatch(src, /\["occupancy_status", "checkbox"\]/);
});

const appsWith = (opts) => ({ applications: [{ id: "open-fdd", options: Object.entries(opts).map(([name, v]) => ({ name, value: { string: v } })) }] });
const draw = async (env) => {
  await env.ctx.ofddOccupancyEditor.render({ site: "site-a", timezone: "America/Chicago", onChange: () => {} });
  return walk(env.host);
};
const jsonOf = (nodes) => nodes.find((n) => n.id === "occOptionJson");
const statusOf = (nodes) => nodes.find((n) => n.id === "occStatus");

test("DuckDB build without Timescale: the calendar is the schedule app option, read only, no tuning hook call", async () => {
  const doc = { timezone: "America/New_York", days: { sat: { occupied: false } }, zone_band: { lo_c: 20, hi_c: 24 } };
  const env = setup({ engine: "duckdb", apps: appsWith({ schedule: JSON.stringify(doc) }) });
  const nodes = await draw(env);
  assert.equal(env.calls.hook, 0, "the tuning hook needs Timescale: not called");
  assert.deepEqual(env.calls.api, ["/api/v1/apps"]);
  const shown = JSON.parse(jsonOf(nodes).value);
  assert.equal(shown.timezone, "America/New_York");
  assert.equal(shown.days.sat.occupied, false);
  assert.equal(shown.days.mon.start, "07:00", "missing fields take the defaults");
  assert.deepEqual(shown.zone_band, { lo_c: 20, hi_c: 24 });
  assert.ok(nodes.find((n) => n.id === "occSave").hidden && nodes.find((n) => n.id === "zbSave").hidden, "no Save: read only");
  assert.match(statusOf(nodes).textContent, /Using the `schedule` app option/);
  assert.deepEqual(env.ctx.ofddOccCalendars["site-a"].days.sat.occupied, false, "the charts follow the option");
});

test("DuckDB build, schedule option blank: the default shows with a note to set the option; charts keep the NF schedule", async () => {
  const env = setup({ engine: "duckdb", apps: appsWith({ schedule: "" }) });
  const nodes = await draw(env);
  assert.match(statusOf(nodes).textContent, /No `schedule` app option set.*58 h\/week/);
  assert.equal(env.ctx.ofddOccCalendars["site-a"], undefined);
  assert.equal(JSON.parse(jsonOf(nodes).value).days.mon.end, "17:00");
});

test("DuckDB build, schedule option invalid: the reason is shown and the default applies", async () => {
  const env = setup({ engine: "duckdb", apps: appsWith({ schedule: '{"days":{"mon":{"start":"25:00"}}}' }) });
  const nodes = await draw(env);
  assert.match(statusOf(nodes).textContent, /not usable.*mon\.start/);
  assert.equal(env.ctx.ofddOccCalendars["site-a"], undefined);
});

test("DuckDB build with a Timescale option set: the tuning hook path is kept", async () => {
  const env = setup({ engine: "duckdb", apps: appsWith({ timescale: "postgres://x@h/db", schedule: "" }) });
  const nodes = await draw(env);
  assert.equal(env.calls.hook, 1);
  assert.equal(jsonOf(nodes), undefined);
});

test("Timescale build never reads the app options", async () => {
  const env = setup({ engine: "timescale", apps: appsWith({}) });
  await draw(env);
  assert.equal(env.calls.hook, 1);
  assert.deepEqual(env.calls.api, []);
});
