"""#1953: the window as-of rewrites (#1929 rules, #1930 zone satisfied fraction) equal the old nested-loop as-of.

Every shipped SQL that uses the window as-of (``asof_kind``) runs on DuckDB next to a copy whose as-of CTE is put back to the
old correlated shape ("the latest weather row at or before the history time"). Both must return identical rows, over six
weather variants: no weather, hourly weather, 15-minute weather, a stale tail beyond WEB_ASOF_BOUND_SECONDS, duplicate
timestamps with different values (the larger value wins), and exact ties between a weather and a history timestamp (a tie
counts: <=). The zone fraction SQL is compared with its pandas twin (``searchsorted``, the same as ``merge_asof`` backward)
on the same kinds of variants.

Rules that read the effective outdoor air also use the window to decide whether the weather table covers an equipment
(``weather_age``). Those run next to the original "any weather row within the bound of any history row" test.
"""
from __future__ import annotations

import dataclasses
import functools
import json
import re

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import PACK_PG_PATH, DuckDBAdapter, PostgresAdapter, postgres_configured  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.rules.runner import WEB_ASOF_BOUND_SECONDS  # noqa: E402

HOURS = 8
STEP_MS = 300_000
# history overrides that let a rule fault on weather alone
BASE = dict(operating_status=1.0, supply_fan_command=1.0, supply_fan_operating_status=1.0, pump_operating_status=1.0,
            supply_hot_water_temperature=60.0, outdoor_air_intake_temperature=20.0,
            outdoor_air_intake_damper_position_command=10, cooling_valve_position_command=50)
# ECON-4 / OA-1: no BAS outdoor air so the weather as-of is the effective OA (pandas oa_t_effective).
LOW_OA = {**BASE, "outdoor_air_intake_temperature": None, "outdoor_air_intake_damper_position_command": 50}
RULES = {
    "ECON-3": BASE,
    "ECON-4": LOW_OA,
    "ECON-6": {**BASE, "outdoor_air_intake_damper_position_command": 60},
    "ECON-7": BASE,
    "HW-OAT-1": BASE,
    "MECH-OAT-1": BASE,
    "OA-1": LOW_OA,
    "OAT-METEO": BASE,
}
# as-of CTE -> (relation it looks up, that relation's time column)
ASOF = {
    "wx_web_oa_t_asof": ("wx_web_oa_t", "ref_ts"),   # HW-OAT-1 still inlines this name
    "wx_oa_asof": ("wx_oa_points", "ref_ts"),
    "web_intervals": ("web_dedup", "timestamp_utc"),
}
# The coverage test in the skip CTE (render_rule._OA_EFFECTIVE_ALL_NULL), and the pair-by-pair test it replaced.
COVERAGE = re.compile(r"\(\s*SELECT COUNT\(\*\) FROM \(\s*SELECT equipment_id, asof_kind,.*?wx\.weather_age <= (\d+)\s*\) = 0", re.S)
PAIRWISE = ("NOT EXISTS (SELECT 1 FROM weather w WHERE w.weather_service_air_temperature IS NOT NULL AND EXISTS ("
            "SELECT 1 FROM history h2 WHERE h2.equipment_id = h.equipment_id AND w.timestamp_utc <= h2.timestamp_utc"
            r" AND EXTRACT(EPOCH FROM (h2.timestamp_utc - w.timestamp_utc)) <= \1))")
COVERAGE_RULES = ["DMP-1", "ECON-1", "ECON-2", "ECON-4", "ECON-5", "FC10", "FC11", "FC2", "FC3", "FC6", "FC9", "OA-1",
                  "RESET-1", "VAV-3", "WX-1", "XS-MIX"]
VALUES = [-10.0, 5.0, 18.0, 30.0, 12.0, 25.0, 2.0, 21.0]   # cycle: some in and some out of every rule's band
BOUND_S = int(WEB_ASOF_BOUND_SECONDS)
COVERAGE_VARIANTS = ["all_too_old", "exactly_at_bound", "only_later", "no_temperature", "out_of_order"]
VARIANTS = ["none", "hourly", "quarter_hourly", "stale_tail", "duplicates", "tie"]


def _wx(ts, t, dp=5.0):
    return {"ts": ts, "weather_service_air_temperature": t, "weather_service_air_dew_point_temperature": dp}


def _variant(name, t0):
    h = 3_600_000
    if name == "none":
        return []
    if name == "hourly":
        return [_wx(t0 + k * h, VALUES[k % 8]) for k in range(HOURS)]
    if name == "quarter_hourly":
        return [_wx(t0 + k * 900_000, VALUES[k % 8]) for k in range(HOURS * 4)]
    if name == "stale_tail":    # 2 h of 15-minute weather, then nothing for 6 h: the tail is beyond the bound
        return [_wx(t0 + k * 900_000, VALUES[(k // 2) % 8]) for k in range(8)]
    if name == "duplicates":    # two rows per instant, different values
        return [_wx(t0 + k * h, v) for k in range(HOURS) for v in (VALUES[k % 8], VALUES[(k + 3) % 8])]
    if name == "tie":           # a row exactly on a history time (every 2 h) and another one history step before it
        rows = []
        for k in range(HOURS // 2):
            rows.append(_wx(t0 + k * 2 * h - STEP_MS, VALUES[(k + 1) % 8]))
            rows.append(_wx(t0 + k * 2 * h, VALUES[(k + 4) % 8]))
        return rows
    if name == "all_too_old":       # the newest row is one second past the bound at the first history row
        return [_wx(t0 - (BOUND_S + 1) * 1000 - k * h, VALUES[k]) for k in range(3)]
    if name == "exactly_at_bound":  # covers the first history row only
        return [_wx(t0 - BOUND_S * 1000, VALUES[2])]
    if name == "only_later":        # weather starts after the last history row
        return [_wx(t0 + (HOURS + 1) * h + k * h, VALUES[k]) for k in range(3)]
    if name == "no_temperature":    # rows arrive, the temperature does not
        return [_wx(t0 + k * h, None) for k in range(HOURS)]
    if name == "out_of_order":
        return _variant("quarter_hourly", t0)[::-1]
    raise ValueError(name)


def _dataset(overrides, variant):
    ds = generate(0, 1, 1, "basic")
    assert ds.step_seconds * 1000 == STEP_MS
    eid = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eid][: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(overrides)
        r["weather_service_air_temperature"] = None      # the sidecar is the only web source
        r["weather_service_air_dew_point_temperature"] = None
    return dataclasses.replace(ds, history=rows, weather=_variant(variant, rows[0]["ts"]), equipment=ds.equipment[:1])


def _old_shape(sql):
    """Put every window as-of CTE back to the correlated 'latest at or before' lookup. Returns (sql, number replaced)."""
    n = 0
    for cte, (src, col) in ASOF.items():
        pat = re.compile(rf"^{cte} AS \(.*?^\)", re.S | re.M)
        body = (f"{cte} AS (\n  SELECT h.timestamp_utc, w.{col} AS ref_ts, w.ref_val FROM (SELECT DISTINCT timestamp_utc FROM history) h\n"
                f"  JOIN {src} w ON w.{col} = (SELECT MAX(w2.{col}) FROM {src} w2 WHERE w2.{col} <= h.timestamp_utc)\n)")
        sql, k = pat.subn(lambda _m, b=body: b, sql)
        n += k
    return sql, n


@functools.lru_cache(maxsize=None)
def _both(rule, variant):
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))["rules"][rule]
    ad = DuckDBAdapter()
    ad.load(_dataset(RULES[rule], variant))
    try:
        out = {}
        for key in ("sql", "timeline_sql"):
            new = pack[key]
            old, n = _old_shape(new)
            assert "asof_kind" in new and n >= 1, f"{rule} {key}: no window as-of CTE found"
            got = ad.run([rule], rule_sql={rule: new})
            ref = ad.run([rule], rule_sql={rule: old})
            assert ad.stats["errors"] == {}, ad.stats["errors"]
            out[key] = (got[rule], ref[rule])
    finally:
        ad.close()
    return out


def _canon(rows):
    def norm(v):
        return round(v, 9) if isinstance(v, float) else v
    return sorted((tuple(sorted((k, norm(v)) for k, v in r.items())) for r in rows), key=repr)


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("rule", sorted(RULES))
def test_window_asof_equals_the_correlated_asof(rule, variant):
    for key, (got, ref) in _both(rule, variant).items():
        assert _canon(got) == _canon(ref), f"{rule} {variant} {key}"


@pytest.mark.parametrize("rule", sorted(RULES))
def test_weather_changes_the_result(rule):
    """The variants are not vacuous: the weather decides the rule, so the shipped rows differ across variants."""
    seen = {repr(_canon(_both(rule, v)["sql"][0])) for v in VARIANTS}
    assert len(seen) > 1, f"{rule}: every weather variant gives the same rows"


def _two_equipment(variant):
    """No outdoor sensor. The second equipment's rows are two days later, so weather that covers the first misses it."""
    ds = _dataset({**LOW_OA, "mixed_air_temperature": 24.0}, variant)
    later = [{**r, "equipment_id": "LATER", "ts": r["ts"] + 2 * 86_400_000} for r in ds.history]
    return dataclasses.replace(ds, history=ds.history + later, equipment=[*ds.equipment, {**ds.equipment[0], "equipment_id": "LATER"}])


@functools.lru_cache(maxsize=None)
def _coverage(variant, engine="duckdb"):
    """{(rule, sql key): (shipped rows, pair-by-pair rows)}"""
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))["rules"]
    ad = DuckDBAdapter() if engine == "duckdb" else PostgresAdapter()
    ad.load(_two_equipment(variant))
    try:
        out = {}
        for rule in COVERAGE_RULES:
            for key in ("sql", "timeline_sql"):
                assert float(COVERAGE.search(pack[rule][key])[1]) == BOUND_S
                old, n = COVERAGE.subn(PAIRWISE, pack[rule][key])
                assert n == 1, f"{rule} {key}: {n} coverage tests found"
                rows = []
                for sql in (pack[rule][key], old):
                    rows.append(ad.run([rule], rule_sql={rule: sql})[rule])
                    assert ad.stats["errors"] == {}, ad.stats["errors"]
                out[rule, key] = tuple(rows)
        return out
    finally:
        ad.close()


@pytest.mark.parametrize("engine", [
    "duckdb", pytest.param("postgres", marks=pytest.mark.skipif(not postgres_configured(), reason="a disposable PostgreSQL is required"))])
@pytest.mark.parametrize("variant", VARIANTS + COVERAGE_VARIANTS)
def test_weather_coverage_equals_the_pairwise_test(variant, engine):
    for (rule, key), (got, ref) in _coverage(variant, engine).items():
        assert _canon(got) == _canon(ref), f"{rule} {variant} {key}"


def test_weather_covers_each_equipment_on_its_own_and_only_within_the_bound():
    def assessed(variant):
        return {r["equipment_id"] for r in _coverage(variant)["OA-1", "sql"][0] if r["fault_hours"] is not None}

    first = {r["equipment_id"] for r in _coverage("hourly")["OA-1", "sql"][0]} - {"LATER"}
    assert len(first) == 1
    for variant in ("hourly", "exactly_at_bound", "out_of_order"):
        assert assessed(variant) == first, variant
    for variant in ("none", "all_too_old", "only_later", "no_temperature"):
        assert assessed(variant) == set(), variant


def test_weather_coverage_decides_the_result():
    """Not vacuous: weather makes the rules that read it assessable. The others compare the unit's own outdoor sensor: without one they are
    not assessed, whatever the weather (they reported a pass over the whole window, never having judged a sample)."""
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))["rules"]
    same = [r for r in COVERAGE_RULES if _canon(_coverage("none")[r, "sql"][0]) == _canon(_coverage("hourly")[r, "sql"][0])]
    own = [r for r in COVERAGE_RULES if "wx_oa_asof" not in pack[r]["sql"]]
    assert set(same) <= set(own) and "XS-MIX" in same and len(own) < len(COVERAGE_RULES)
    assert [(r, row) for r in own for row in _coverage("hourly")[r, "sql"][0] if row["covered_hours"]] == []


def test_every_window_asof_rule_is_covered():
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))["rules"]
    shipped = {rid for rid, r in pack.items() if "asof_kind" in r["sql"] or "asof_kind" in (r.get("timeline_sql") or "")}
    covered = set(RULES) | set(COVERAGE_RULES)
    assert shipped == covered, sorted(shipped ^ covered)


# ---- sql/analytics/zone_satisfied_fraction.sql against its pandas twin -------------------------------------------------

LO, HI = 20.5555556, 23.888888889
T0 = 1_767_225_600_000
MIN = 60_000


def _zone_samples(variant):
    zones = ["z1", "z2", "z3"]
    if variant == "none":
        return []
    if variant == "hourly":
        return [(z, T0 + k * 60 * MIN, 22.0 if (k + i) % 2 else 30.0) for i, z in enumerate(zones) for k in range(6)]
    if variant == "stale_tail":     # z1 reports for 2 h, z2 for 1 h, z3 once; the grid runs 6 h
        return ([("z1", T0 + k * 30 * MIN, 22.0) for k in range(5)] + [("z2", T0 + k * 30 * MIN, 30.0) for k in range(3)]
                + [("z3", T0, 22.0)])
    if variant == "duplicates":     # the same instant twice, averaged (22 and 30 -> 26, outside; 21 and 23 -> 22, inside)
        return [("z1", T0 + k * 60 * MIN, v) for k in range(5) for v in ((22.0, 30.0) if k % 2 else (21.0, 23.0))]
    if variant == "tie":            # samples exactly on grid times, and one 1 ms before
        return ([("z1", T0 + k * 20 * MIN, 22.0 if k % 2 else 30.0) for k in range(5)]
                + [("z2", T0 + 20 * MIN - 1, 30.0), ("z2", T0 + 20 * MIN, 22.0)])
    raise ValueError(variant)


@pytest.mark.parametrize("variant", ["none", "hourly", "stale_tail", "duplicates", "tie"])
def test_zone_satisfied_fraction_window_asof_equals_pandas(variant):
    from open_fdd.analytics.sql_zone_fraction import zone_satisfied_fraction_pandas, zone_satisfied_fraction_sql

    samples = _zone_samples(variant)
    grid = sorted({T0 + k * 10 * MIN for k in range(36)} | {T0 + 60 * MIN - 1, T0 + 120 * MIN + 1})
    grid = grid + [grid[3]]     # a duplicate grid time counts once
    want = zone_satisfied_fraction_pandas(samples, grid, LO, HI, 3600.0, None, 0.0)
    got = zone_satisfied_fraction_sql(samples, grid, LO, HI, 3600.0, engine="duckdb", n_zones=None, min_valid_share=0.0)
    assert got["t_ms"].tolist() == want["t_ms"].tolist()
    assert got["n_valid"].tolist() == want["n_valid"].tolist()
    assert got["n_satisfied"].tolist() == want["n_satisfied"].tolist()
    def clean(s):
        return [None if x is None or x != x else x for x in s]
    assert clean(got["zone_satisfied_fraction"]) == clean(want["zone_satisfied_fraction"])
    assert (sum(got["n_valid"]) > 0) == (variant != "none")
