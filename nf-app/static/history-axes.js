// Multi-point history (Overview > History): pick up to MAX_POINTS points, one y-axis per display unit.
// Pure helpers, no DOM and no math beyond grouping: values arrive already converted for display (units.js).
// Classic script (browser global `ofddHistAxes`) and CommonJS (tests).
(function (root) {
  const MAX_POINTS = 8;
  const AXIS_WIDTH = 70;          // px per extra right-hand axis
  const BINARY_KEY = "\u0000binary";
  const BINARY_LABEL = "on / off";
  const NO_UNIT_LABEL = "unitless";

  /** Add a point uuid to the picked list. Returns { list, error }: a duplicate is ignored, the cap is refused with a message. */
  function addPoint(list, uuid, max = MAX_POINTS) {
    if (list.includes(uuid)) return { list, error: "" };
    if (list.length >= max) return { list, error: `At most ${max} points per chart. Remove one first.` };
    return { list: [...list, uuid], error: "" };
  }
  const removePoint = (list, uuid) => list.filter((u) => u !== uuid);

  /**
   * Group entries { uuid, name, unit, binary } into axes [{ key, unit, label, binary, entries }].
   * One axis per distinct display unit, first-seen order. Binary (Bool) points share one 0-1 axis, placed last.
   */
  function groupAxes(entries) {
    const by = new Map();
    let binary = null;
    for (const e of entries) {
      if (e.binary) {
        binary = binary || { key: BINARY_KEY, unit: "", label: BINARY_LABEL, binary: true, entries: [] };
        binary.entries.push(e);
        continue;
      }
      const unit = e.unit || "";
      if (!by.has(unit)) by.set(unit, { key: unit, unit, label: unit || NO_UNIT_LABEL, binary: false, entries: [] });
      by.get(unit).entries.push(e);
    }
    return [...by.values(), ...(binary ? [binary] : [])];
  }

  /** yAxis entries: first left, second right, further ones offset on the right. */
  function yAxes(axes) {
    return axes.map((ax, i) => ({
      type: "value", name: ax.label, position: i === 0 ? "left" : "right",
      offset: i >= 2 ? AXIS_WIDTH * (i - 1) : 0,
      ...(ax.binary ? { min: 0, max: 1, interval: 1 } : { scale: true }),
      splitLine: { show: i === 0 },
    }));
  }

  /** Grid margins that leave room for every axis. */
  function gridFor(axes) {
    const rightAxes = Math.max(0, axes.length - 1);
    return { left: 50, right: 20 + AXIS_WIDTH * rightAxes, top: 30, bottom: 50 };
  }

  /** Series of one chart: `dataOf(uuid)` -> [[ms, value]]. Binary points are step lines on the 0-1 axis. */
  function seriesFor(axes, dataOf) {
    const out = [];
    axes.forEach((ax, i) => ax.entries.forEach((e) => out.push({
      name: e.name, type: "line", yAxisIndex: i, showSymbol: false, step: ax.binary ? "end" : false,
      lineStyle: { width: 1.6 }, emphasis: { focus: "series" }, data: dataOf(e.uuid),
    })));
    return out;
  }

  /** Unit suffix for a tooltip value: " <unit>" or "". */
  const unitSuffix = (ax) => (ax.binary || !ax.unit ? "" : ` ${ax.unit}`);

  /**
   * Make display names unique (ECharts merges series by name): a name used twice gets " · <equip>" appended
   * (the same point name on two VAVs); a name still duplicated after that gets " (2)", " (3)", ...
   */
  function uniqueNames(entries) {
    const count = (list) => list.reduce((m, e) => m.set(e.name, (m.get(e.name) || 0) + 1), new Map());
    const dup = count(entries);
    const withEquip = entries.map((e) => (dup.get(e.name) > 1 && e.equip ? { ...e, name: `${e.name} · ${e.equip}` } : e));
    const seen = new Map(), total = count(withEquip);
    return withEquip.map((e) => {
      if (total.get(e.name) < 2) return e;
      const n = (seen.get(e.name) || 0) + 1;
      seen.set(e.name, n);
      return n === 1 ? e : { ...e, name: `${e.name} (${n})` };
    });
  }

  /** Option fragment: axes, grid, yAxis, series, suffixes (the caller adds the x axis, legend and tooltip). `suffixes[i]` is the tooltip unit of series i. */
  function buildOption(entries, dataOf) {
    const axes = groupAxes(uniqueNames(entries));
    const suffixes = [];
    axes.forEach((ax) => ax.entries.forEach(() => suffixes.push(unitSuffix(ax))));
    return { axes, grid: gridFor(axes), yAxis: yAxes(axes), series: seriesFor(axes, dataOf), suffixes };
  }

  const api = { MAX_POINTS, AXIS_WIDTH, addPoint, removePoint, groupAxes, yAxes, gridFor, seriesFor, unitSuffix, uniqueNames, buildOption };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.ofddHistAxes = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
