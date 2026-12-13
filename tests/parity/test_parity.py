"""The SI parity suite: pandas oracle == SQL pack, and both SQL engines agree.

Run:  python -m pytest tests/parity -q      (needs node + `npm ci` in nf-app, and pandas/numpy/pyyaml)

Everything is SI. The dataset is nf-app/tests/fixtures/synthetic_dataset.js (deterministic; AHU-1 mostly healthy,
AHU-2 "sick" with injected fault windows), run through Node DuckDB by tests/parity/sql_run.mjs.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import harness as h

ROOT = h.ROOT

# Known differences live in open_fdd/data/parity_known_differences.json (rule, scope, reason), shipped with the package
# so downstream apps and stress.py use the same list. Rules whose pandas twin and SQL rule are *different algorithms or
# gates* on this dataset (none is a unit problem: thresholds were checked in SI). Keep the set exact: a fix removes an
# entry, a regression adds one, and either way this test says so.
# scope "all" is asserted exactly on the 2x3 pytest dataset; "stress_only" (#1582) only shows on the longer stress
# datasets (tests/parity/stress.py), so it is NOT in KNOWN_DIVERGENT.
from open_fdd.parity import known_differences  # noqa: E402

KNOWN_DIVERGENT = known_differences("all")
STRESS_ONLY_DIVERGENT = known_differences("stress_only")


NO_TWIN = {"AVG-ZONE-TEMP", "FAN-RUNTIME-HOURS", "FAULT-ELAPSED-HOURS", "UTIL-INTERVAL", "UTIL-MONTHLY", "ZONE-COMFORT-PCT"}
SWEEP_RULES = ("SV-RATE", "SV-RANGE", "SV-FLATLINE", "SV-SPIKE", "SV-STALE")


@pytest.fixture(scope="session")
def data(tmp_path_factory):
    out = tmp_path_factory.mktemp("parity") / "sql.json"
    d = h.run_sql(equips=2, days=3, out=out)
    assert not d["errors"], d["errors"]
    return d


@pytest.fixture(scope="session")
def report(data):
    return h.compare(data)


def test_dataset_is_si(data):
    # every declared unit is an SI unit (or the two deliberate probes: missing and °F, which the SQL gate masks)
    declared = set(data["units"].values())
    assert declared <= {"°C", "%", "Pa", "°F", None}, declared
    pg = data["results"][h.DEFAULT_ENGINE]
    assert len(pg) == 89


def test_dataset_follows_the_declared_scales(data):
    """Roles 1.1.0: damper, valve and speed columns are PERCENT 0-100; commands and statuses are boolean 0/1."""
    scales = json.loads((ROOT / "sql/fdd/role_scales.json").read_text(encoding="utf-8"))["roles"]
    seen = {"PERCENT": 0, "boolean": 0}
    for equip, cols in data["history"].items():
        for role, vals in cols.items():
            sc = scales.get(role)
            nums = [v for v in vals if isinstance(v, (int, float))] if sc in seen else []
            if not nums:
                continue
            seen[sc] += 1
            lo, hi = min(nums), max(nums)
            if sc == "PERCENT":
                assert 0.0 <= lo and hi <= 100.0, (equip, role, sc, lo, hi)
            else:
                assert 0.0 <= lo and hi <= 1.0, (equip, role, sc, lo, hi)
                assert set(nums) <= {0, 1, 0.0, 1.0}, (equip, role)
    assert seen["PERCENT"] >= 6 and seen["boolean"] >= 10, seen


def test_duckdb_returns_every_rule(data):
    pg = data["results"][h.DEFAULT_ENGINE]
    assert len(pg) == 89
    assert all(isinstance(rows, list) for rows in pg.values())


def test_sweep_rows_retain_series_identity_and_coverage(data):
    for rule in SWEEP_RULES:
        rows = data["results"][h.DEFAULT_ENGINE][rule]
        assert rows, rule
        assert all({"equipment_id", "series_id", "sensor_role", "fault_hours", "covered_hours"} <= set(row) for row in rows), rule
        identities = [h.sql_result_key(row) for row in rows]
        assert len(identities) == len(set(identities)), (rule, "duplicate series identity", identities)


def test_pandas_equals_sql_in_si(report):
    diverged = {r for r, per in report["compared"].items() if not h.rule_matches(per)}
    matched = set(report["compared"]) - diverged
    assert diverged == set(KNOWN_DIVERGENT), (
        f"newly diverging: {sorted(diverged - set(KNOWN_DIVERGENT))}; now matching (drop from KNOWN_DIVERGENT): "
        f"{sorted(set(KNOWN_DIVERGENT) - diverged)}")
    assert len(matched) >= 49, sorted(matched)
    # the matched set must actually trip faults, otherwise equality proves nothing
    tripped = [r for r in matched if any(v["sql"] > 0 for v in report["compared"][r].values())]
    assert len(tripped) >= 20, tripped


def test_rules_without_pandas_twin_are_listed(report):
    # SQL-only rules (no open_fdd.rules twin): listed by stress.py in the report, never silently skipped
    assert set(report["no_twin"]) == NO_TWIN
    assert len(report["twins"]) + len(report["no_twin"]) == 89


# ---- SI-only contract (no imperial anywhere in the pack or the oracle) -------------------------------------------

def test_catalog_units_are_si():
    cat = json.loads((ROOT / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))["rules"]
    allowed = {"DEG_C", "K", "K-PER-HR", "PA", "L-PER-SEC", "KiloW-HR", "MIN", "SEC", "HR", "PERCENT", "PERCENT_RH", "PPM",
               "boolean", "x", "NUM", "unit"}
    for r in cat:
        for k, d in r["parameters"].items():
            assert d["unit"] in allowed, (r["rule_id"], k, d["unit"])
            assert not re.search(r"(_f|_cfm|_gpm|_inwc|_psi)$", k), (r["rule_id"], k)
    dflt = json.loads((ROOT / "sql/fdd/runtime_defaults.json").read_text(encoding="utf-8"))
    assert dflt["FREE_COOL_OAT"] == pytest.approx(18.333333) and dflt["SETBACK_HI"] == 20.0
    assert all(not k.endswith(("_F", "_CFM")) for k in dflt)


def test_no_imperial_literals_in_sql():
    for f in (ROOT / "sql/fdd/postgres/rules").glob("*.sql"):
        text = f.read_text(encoding="utf-8")
        code = "\n".join(line.split("--")[0] for line in text.splitlines())
        assert not re.search(r"\b(68\.0|76\.0|65\.0)\b", code), f.name


def test_unit_gate_rejects_imperial_and_unknown():
    from open_fdd.rules.sensor_sweep_catalog import sweep_assessable_role as ok
    assert ok("zone_air_temperature", "°C") and ok("discharge_air_static_pressure", "Pa") and ok("zone_air_relative_humidity", "%")
    for bad in ("°F", "degF", None, "", "kPa"):
        assert not ok("zone_air_temperature", bad), bad
    for bad in ("inH2O", "inWC", "kPa", None):
        assert not ok("discharge_air_static_pressure", bad), bad


def test_pandas_defaults_equal_sql_catalog(report):
    """Every shared tuning parameter has the same SI default in the pandas oracle and the SQL catalog."""
    bad = []
    for rid, rule in h.RULES_BY_ID.items():
        sql = h.CATALOG.get(rid) or h.CATALOG.get(next((k for k, v in h.PANDAS_ID.items() if v == rid), rid))
        if not sql:
            continue
        for p in rule.params:
            q = sql["parameters"].get(p.key)
            if q and q["unit"] in ("degC", "degC_delta", "L_per_s", "Pa", "DEG_C", "L-PER-SEC", "PA"):
                if abs(float(p.default) - float(q["default"])) > 1e-4 * max(1.0, abs(float(q["default"]))):
                    bad.append((rid, p.key, p.default, q["default"]))
    assert not bad, bad[:10]


def test_sensor_sweep_parity_keeps_per_role_evidence(report):
    """SQL series rows aggregate by original Haystack role for pandas comparison; totals stay worst-role hours."""
    for rule in SWEEP_RULES:
        per = report["compared"][rule]
        assert per, rule
        for equip, result in per.items():
            sql_roles = result.get("sql_sensor_fault_hours")
            pandas_roles = result.get("pandas_sensor_fault_hours")
            silence_hours = result.get("pandas_sensor_silence_hours")
            assert sql_roles is not None and pandas_roles is not None, (rule, equip, result)
            if rule == "SV-RATE" and not pandas_roles:
                # SV-RATE deliberately remains algorithmically divergent and does not expose the same per-role oracle evidence.
                assert rule in KNOWN_DIVERGENT and sql_roles, (rule, equip, result)
                assert result["sql"] == pytest.approx(max(sql_roles.values(), default=0.0))
                continue
            assert set(sql_roles) == set(pandas_roles), (rule, equip, sql_roles, pandas_roles)
            assert silence_hours is not None and set(silence_hours) == set(pandas_roles), (rule, equip, result)
            assert all(value >= 0 for value in silence_hours.values()), (rule, equip, silence_hours)
            assert result["sql"] == pytest.approx(max(sql_roles.values(), default=0.0))
            assert result["pandas"] == pytest.approx(max(pandas_roles.values(), default=0.0))
            if rule not in KNOWN_DIVERGENT:
                assert h.rule_matches({equip: result}), (rule, equip, result)


@pytest.fixture(scope="session")
def duplicate_sensor_data(tmp_path_factory):
    out = tmp_path_factory.mktemp("parity-duplicate-sensor") / "sql.json"
    d = h.run_sql(equips=1, days=1, out=out, rules=",".join(SWEEP_RULES), duplicate_role=True)
    assert not d["errors"], d["errors"]
    return d


def test_duplicate_role_sensor_series_are_distinct(duplicate_sensor_data):
    """Two points with the same SAT role must survive SQL authorization as separate identities."""
    pg = duplicate_sensor_data["results"][h.DEFAULT_ENGINE]
    assert set(pg) == set(SWEEP_RULES)
    for rule in SWEEP_RULES:
        a = sorted(pg[rule], key=h.sql_result_key)
        discharge_air_temperature = [row for row in a if row["equipment_id"] == "AHU-1" and row.get("sensor_role") == "discharge_air_temperature"]
        ids = {row["series_id"] for row in discharge_air_temperature}
        assert len(discharge_air_temperature) == 2 and len(ids) == 2, (rule, discharge_air_temperature)
        assert all(row.get("covered_hours") is not None for row in discharge_air_temperature), (rule, discharge_air_temperature)


def test_stress_verdict_fails_on_unexpected_divergence_or_short_comparison():
    from open_fdd.parity.policy import verdict_from_counts as verdict
    known = {"SV-RATE"}
    assert verdict(70, 70, {"SV-RATE"}, known)["ok"]
    bad = verdict(70, 70, {"SV-RATE", "SOME-RULE"}, known)
    assert not bad["ok"] and bad["unexpected_rules"] == ["SOME-RULE"] and bad["unexpected"] == 1
    assert not verdict(0, 70, set(), known)["ok"]
    assert not verdict(60, 70, set(), known)["ok"]


# --- #1582 regression fixtures: one tiny SI frame per stress-only divergence ---------------------------------------------
STEP_S = 300


def _fixture_frame(n, **cols):
    idx = h.pd.date_range("2026-01-05", periods=n, freq="5min", tz="UTC", name="timestamp_utc")
    df = h.pd.DataFrame({k: h.pd.Series(v, index=idx, dtype=float) for k, v in cols.items()}, index=idx)
    df.attrs["equipment_id"] = "FIXTURE"
    df.attrs["role_units"] = {}
    return df


def test_vav_reheat_sql_matches_pandas_startup_holdoff(monkeypatch):
    """#1910: VAV-REHEAT SQL now carries the 600 s fan startup holdoff; SQL == pandas. Without the pandas delay the
    hours rise by one 5-minute sample (the old SQL-ahead gap)."""
    from dataclasses import replace
    from types import SimpleNamespace

    from adapters import DuckDBAdapter
    from open_fdd.parity import reference
    from open_fdd.rules import operational_gate as og

    pytest.importorskip("duckdb")
    n = 30
    fan = [0] * 4 + [1] * 26
    rise_bad = [0.5] * 22 + [2.5] * 8  # the fault is present from the first fan-on sample, then ends
    values = {
        "operating_status": 1.0,
        "discharge_air_volume_flow_rate": 50.0,
        "terminal_unit_heating_valve_position_command": 70.0,
        "terminal_unit_inlet_air_temperature": 15.0,
    }
    t0 = 1767600000000
    rows = []
    for i, (f, r) in enumerate(zip(fan, rise_bad)):
        rows.append({
            "equipment_id": "E1",
            "ts": t0 + i * STEP_S * 1000,
            **values,
            "supply_fan_operating_status": float(f),
            "supply_fan_command": float(f),
            "terminal_unit_discharge_air_temperature": 15.0 + r,
        })
    ds = SimpleNamespace(
        history=rows,
        history_columns=[{"name": c, "type": "double"} for c in (
            "operating_status", "discharge_air_volume_flow_rate", "terminal_unit_heating_valve_position_command",
            "terminal_unit_inlet_air_temperature", "terminal_unit_discharge_air_temperature",
            "supply_fan_operating_status", "supply_fan_command",
        )],
        weather=[], sensor_history=[], utility_interval=[], utility_monthly=[], units={},
        equipment=[{"equipment_id": "E1"}], step_seconds=STEP_S,
    )
    duck = DuckDBAdapter()
    duck.load(ds)
    try:
        sql_hours = float(duck.run(["VAV-REHEAT"])["VAV-REHEAT"][0]["fault_hours"] or 0.0)
    finally:
        duck.close()
    pandas_hours = float(reference(ds, ["VAV-REHEAT"], params={"require_run_proof": 0})["VAV-REHEAT"]["E1"]["pandas"] or 0.0)
    assert sql_hours == pytest.approx(pandas_hours, abs=1e-9)
    assert pandas_hours > 0.0
    gate = og.RULE_GATES["VAV-REHEAT"]
    assert gate.startup_delay_seconds == 600
    monkeypatch.setitem(og.RULE_GATES, "VAV-REHEAT", replace(gate, startup_delay_seconds=0.0))
    no_delay = float(reference(ds, ["VAV-REHEAT"], params={"require_run_proof": 0})["VAV-REHEAT"]["E1"]["pandas"] or 0.0)
    assert no_delay - pandas_hours == pytest.approx(STEP_S / 3600)


def test_trim3_is_aligned_with_the_sql_contract():
    """#1588: pandas TRIM-3 reads the contract role, faults at request sum <= request_lo like SQL, and skips when the
    request sum is absent (SQL has no rows then). The startup holdoff that was left is in the SQL since #1758
    (test_sql_startup_holdoff_matches_pandas)."""
    n = 24
    common = {"supply_hot_water_temperature": [75.0] * n, "pump_operating_status": [1] * n}
    df = _fixture_frame(n, **common, **{"hot_water_reset_request_count": [1.0] * n})     # exactly at request_lo
    pandas_hours, status = h.pandas_fault_hours("TRIM-3", df, None)
    assert not str(status).startswith("SKIPPED") and pandas_hours > 0.0
    df = _fixture_frame(n, **common, **{"hot_water_reset_request_count": [2.0] * n})     # above request_lo: no fault
    assert h.pandas_fault_hours("TRIM-3", df, None)[0] == 0.0
    df = _fixture_frame(n, **common)                                                    # absent: not assessed
    assert str(h.pandas_fault_hours("TRIM-3", df, None)[1]).startswith("SKIPPED")


# #1758: the rules whose SQL carries the pandas operational-gate startup holdoff (STARTUP_DELAY_MIN internal constant).
# FC3, FC8, FC9 and ECON-7 carry it too; their fixtures need economizer or weather inputs and the stress runs cover them.
# CW-APR-1, CW-FAN-1 and VAV-REHEAT (#1910) are covered by tests/parity/test_startup_holdoff.py with directed fault frames.
STARTUP_HOLDOFF_RULES = ("AHU-SATDEV", "CHW-1", "ECON-4", "FC5", "HP-1", "OA-1", "TRIM-3", "TRIM-4", "VAV-AHU-LEAVE")


def test_sql_startup_holdoff_matches_pandas():
    """#1758: a fault present from the moment the proof turns on is held off for the rule's startup delay in both engines,
    at the first sample of the series (already running) and after a restart; without the pandas delay the hours differ,
    so the fixture exercises the holdoff. Runs the shipped pack SQL in DuckDB."""
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    from adapters import DuckDBAdapter
    from open_fdd.parity import reference
    from open_fdd.rules.operational_gate import RULE_GATES

    on = [1] * 16 + [0] * 6 + [1] * 20 + [0] * 6           # starts running, stops, restarts, stops
    values = {
        "supply_chilled_water_temperature": 7.0,
        "return_chilled_water_temperature": 8.0,
        "supply_hot_water_temperature": 75.0,
        "hot_water_reset_request_count": 0.0,
        "chilled_water_reset_request_count": 0.0,
        "mixed_air_temperature": 22.0,
        "return_air_temperature": 22.0,
        "outdoor_air_intake_temperature": 5.0,
        "discharge_air_temperature": 12.0,
        "discharge_air_temperature_setpoint": 18.0,
        "zone_air_temperature": 18.0,
        "heating_valve_position_command": 0.6,
        "terminal_unit_discharge_air_temperature": 30.0,
        "air_handling_unit_discharge_air_temperature": 13.0,
        "discharge_air_volume_flow_rate": 200.0,
    }
    status = (
        "operating_status",
        "supply_fan_operating_status",
        "supply_fan_command",
        "pump_operating_status",
        "compressor_operating_status",
    )
    t0 = 1767600000000                                         # 2026-01-05T08:00:00Z, epoch ms
    rows = [{"equipment_id": "E1", "ts": t0 + i * STEP_S * 1000, **values, **{c: float(s) for c in status}}
            for i, s in enumerate(on)]
    ds = SimpleNamespace(history=rows, history_columns=[{"name": c, "type": "double"} for c in (*values, *status)],
                         weather=[], sensor_history=[], utility_interval=[], utility_monthly=[], units={},
                         equipment=[{"equipment_id": "E1"}], step_seconds=STEP_S)
    duck = DuckDBAdapter()
    duck.load(ds)
    try:
        sql = duck.run(list(STARTUP_HOLDOFF_RULES))
    finally:
        duck.close()
    ref = reference(ds, rules=STARTUP_HOLDOFF_RULES)
    no_delay = reference(ds, rules=STARTUP_HOLDOFF_RULES, params={"startup_delay_min": 0})
    for rule in STARTUP_HOLDOFF_RULES:
        assert RULE_GATES[rule].startup_delay_seconds / 60 == h.CATALOG[rule]["internal_constants"]["STARTUP_DELAY_MIN"]
        sql_hours = sql[rule][0]["fault_hours"]
        pandas_hours = ref[rule]["E1"]["pandas"]
        assert sql_hours == pytest.approx(pandas_hours, abs=1e-9), (rule, sql_hours, pandas_hours)
        if pandas_hours:
            assert no_delay[rule]["E1"]["pandas"] > pandas_hours, rule


def test_pinned_delta_band_catches_a_widened_known_difference():
    """#1590: a known difference carries an expected delta on canonical datasets; widening it (e.g. an edit to the rule's
    SQL that faults more) fails the verdict even though the rule is still on the known list."""
    from open_fdd.parity.policy import Policy, compare, expected_deltas
    ref = {"RULE-X": {"E1": {"pandas": 1.0}, "E2": {"pandas": 0.0}}}
    pinned = Policy(known={"RULE-X": "test"}, pins={"RULE-X": {"hours": 0.5, "tol": 0.01}})
    as_pinned = compare({"RULE-X": [{"equipment_id": "E1", "fault_hours": 1.5}, {"equipment_id": "E2", "fault_hours": 0.0}]}, ref, pinned)
    assert as_pinned.ok and as_pinned.pin_violations == [] and as_pinned.deltas == {"RULE-X": 0.5}
    widened = compare({"RULE-X": [{"equipment_id": "E1", "fault_hours": 1.5}, {"equipment_id": "E2", "fault_hours": 0.25}]}, ref, pinned)
    assert not widened.ok and widened.unexpected == 0
    assert widened.pin_violations == ["RULE-X: delta 0.7500 h, pinned 0.5000 +/- 0.0100 h"]
    tightened = compare({"RULE-X": [{"equipment_id": "E1", "fault_hours": 1.25}, {"equipment_id": "E2", "fault_hours": 0.0}]}, ref, pinned)
    assert not tightened.ok and tightened.unexpected == 0
    assert tightened.pin_violations == ["RULE-X: delta 0.2500 h, pinned 0.5000 +/- 0.0100 h"]
    matching = compare({"RULE-X": [{"equipment_id": "E1", "fault_hours": 1.0}, {"equipment_id": "E2", "fault_hours": 0.0}]}, ref, pinned)
    assert not matching.ok and matching.unexpected == 0
    assert matching.pin_violations == ["RULE-X: delta 0.0000 h, pinned 0.5000 +/- 0.0100 h"]
    unpinned = Policy(known={"RULE-X": "test"}, pins={"OTHER": {"hours": 0.0, "tol": 0.01}})
    assert compare({"RULE-X": [{"equipment_id": "E1", "fault_hours": 1.5}]}, ref, unpinned).pin_violations == [
        "RULE-X: no expected delta pinned for this dataset"]
    # every known difference of the stress scopes is pinned on the canonical stress datasets of both profiles
    for key in ("basic/0/8/7", "basic/0/4/3", "edge/0/8/7", "edge/0/4/3"):
        profile = key.split("/")[0]
        assert set(expected_deltas(key)) == set(Policy.default(profile, stress=True).known), key
