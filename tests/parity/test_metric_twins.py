"""Pandas metric twins (parity oracle) contract tests (#2124)."""
from __future__ import annotations

import pandas as pd
import pytest

from open_fdd.parity.metric_ids import METRIC_RULE_IDS
from open_fdd.parity.metric_twins import (
    avg_zone_temp_twin,
    fan_runtime_hours_twin,
    fault_elapsed_hours_twin,
    util_interval_twin,
    util_monthly_twin,
    zone_comfort_pct_twin,
)
from open_fdd.parity.pandas_ref import reference, reference_from_frames

ZONE_LO = 20.0
ZONE_HI = 24.444444
MAE = 5.0
PCT_ERR = 10.0


def _idx(n: int, freq: str = "5min") -> pd.DatetimeIndex:
    return pd.date_range("2026-01-01", periods=n, freq=freq, tz="UTC")


def _zone_df(temps) -> pd.DataFrame:
    return pd.DataFrame({"zone_air_temperature": temps}, index=_idx(len(temps)))


def _fan_df(cmds) -> pd.DataFrame:
    return pd.DataFrame({"supply_fan_command": cmds}, index=_idx(len(cmds)))


def test_fan_runtime_all_null_and_invalid_are_not_measured_zero():
    hours, status = fan_runtime_hours_twin(_fan_df([None, None, None]))
    assert status == "NOT_ASSESSED_ALL_NULL" and hours is None
    hours, status = fan_runtime_hours_twin(_fan_df(["bad", "bad", "bad"]))
    assert status == "NOT_ASSESSED_INVALID" and hours is None


def test_util_interval_null_energy_and_no_overlap_are_not_measured_zero():
    hist = [{"ts": 0, "electric_energy": 2.0}]
    hours, status = util_interval_twin(hist, [{"ts": 0, "electric_energy": None}], mae_threshold=1.0)
    assert status == "NOT_ASSESSED_ALL_NULL" and hours is None
    hours, status = util_interval_twin(hist, [{"ts": 300_000, "electric_energy": 2.0}], mae_threshold=1.0)
    assert status == "NOT_ASSESSED_NO_OVERLAP" and hours is None


def test_util_monthly_absent_bas_not_inferred_zero():
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    bill = [{"billing_period": "2026-01", "electric_energy": 100.0}]
    hours, status = util_monthly_twin([], bill, pct_err=PCT_ERR)
    assert status == "NOT_ASSESSED_EMPTY" and hours is None
    hours, status = util_monthly_twin(
        [{"ts": jan, "electric_power": None, "electric_energy": None}], bill, pct_err=PCT_ERR
    )
    assert status == "NOT_ASSESSED_ALL_NULL" and hours is None
    hours, status = util_monthly_twin([{"ts": jan, "electric_energy": 0.0}], bill, pct_err=PCT_ERR)
    assert status == "FAULT" and hours == 720.0


def test_uncovered_power_is_not_measured_zero_kwh():
    """A lone power sample has no hold duration: not 0 kWh BAS vs a bill or interval."""
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    hist = [{"ts": jan, "electric_power": 10.0}]
    interval = [{"ts": jan, "electric_energy": 0.0}]
    bill = [{"billing_period": "2026-01", "electric_energy": 100.0}]
    hours, status = util_interval_twin(hist, interval, mae_threshold=MAE)
    assert hours is None and status == "NOT_ASSESSED_NO_OVERLAP"
    hours, status = util_monthly_twin(hist, bill, pct_err=PCT_ERR)
    assert hours is None and status == "NOT_ASSESSED_NO_OVERLAP"
    hours, status = util_interval_twin(
        [{"ts": jan, "electric_energy": 0.0}], interval, mae_threshold=MAE
    )
    assert status == "PASS" and hours == 0.0
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    ds = SimpleNamespace(
        history=[{**hist[0], "equipment_id": "E1"}],
        history_columns=[{"name": "electric_power", "type": "double"}],
        weather=[],
        sensor_history=[],
        utility_interval=interval,
        utility_monthly=bill,
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    sql = _sql_metric(ds, ["duckdb"])
    for name, rows in sql.items():
        assert rows["UTIL-INTERVAL"][0]["fault_hours"] is None, (name, rows["UTIL-INTERVAL"])
        assert rows["UTIL-MONTHLY"][0]["fault_hours"] is None, (name, rows["UTIL-MONTHLY"])


def test_invalid_utility_values_are_not_assessed_and_do_not_raise():
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    hist = [{"ts": jan, "electric_energy": 2.0}]
    hours, status = util_interval_twin(hist, [{"ts": jan, "electric_energy": "bad"}], mae_threshold=MAE)
    assert hours is None and status == "NOT_ASSESSED_INVALID"
    hours, status = util_monthly_twin(hist, [{"billing_period": "2026-01", "electric_energy": "bad"}], pct_err=PCT_ERR)
    assert hours is None and status == "NOT_ASSESSED_INVALID"
    out = reference_from_frames(
        {},
        None,
        300.0,
        ["UTIL-INTERVAL", "UTIL-MONTHLY"],
        history=hist,
        utility_interval=[{"ts": jan, "electric_energy": "bad"}],
        utility_monthly=[{"billing_period": "2026-01", "electric_energy": "bad"}],
    )
    assert out["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["pandas"] is None
    assert out["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["status"] == "NOT_ASSESSED_INVALID"
    assert out["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["pandas"] is None
    assert out["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["status"] == "NOT_ASSESSED_INVALID"


def test_avg_zone_temp_sql_omits_unassessed_equipment_in_notebook_compare():
    """SQL AVG-ZONE-TEMP drops all-null equipment; pandas still reports NOT_ASSESSED; notebook compare agrees."""
    from open_fdd.notebook.metric_twins import compare_metric_rows
    from open_fdd.parity.metric_twins import reference_metric_rule

    missing = pd.DataFrame({"supply_fan_command": [0.0]}, index=_idx(1))
    present = _zone_df([21.0])
    pan = reference_metric_rule(
        "AVG-ZONE-TEMP",
        frames={"E1": missing, "E2": present},
        history=None,
        utility_interval=None,
        utility_monthly=None,
    )
    assert pan["E1"]["pandas"] is None and pan["E1"]["status"] == "NOT_ASSESSED"
    assert pan["E2"]["pandas"] == pytest.approx(21.0)
    mapped = {
        eid: {k: row.get(k, row.get("pandas")) for k in ("avg_zone_temp", "min_zone_temp", "max_zone_temp")}
        for eid, row in pan.items()
    }
    sql = [{"equipment_id": "E2", "avg_zone_temp": 21.0, "min_zone_temp": 21.0, "max_zone_temp": 21.0}]
    ok, why = compare_metric_rows(sql, mapped, metric_keys=("avg_zone_temp", "min_zone_temp", "max_zone_temp"))
    assert ok, why
    ok, why = compare_metric_rows([], {"E2": mapped["E2"]}, metric_keys=("avg_zone_temp", "min_zone_temp", "max_zone_temp"))
    assert not ok and "missing on one side" in why


def test_codex_omitted_utility_not_assessed_empty_list_not_measured_zero():
    """Omitted kwargs → NOT_ASSESSED; explicitly empty lists → NOT_ASSESSED_EMPTY (must not conflate, not PASS 0)."""
    omitted = reference_from_frames({}, None, 300.0, ["UTIL-INTERVAL", "UTIL-MONTHLY"])
    assert omitted["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["status"] == "NOT_ASSESSED"
    assert omitted["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["pandas"] is None
    assert omitted["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["status"] == "NOT_ASSESSED"
    assert omitted["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["pandas"] is None

    empty = reference_from_frames(
        {},
        None,
        300.0,
        ["UTIL-INTERVAL", "UTIL-MONTHLY"],
        history=[],
        utility_interval=[],
        utility_monthly=[],
    )
    assert empty["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["status"] == "NOT_ASSESSED_EMPTY"
    assert empty["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["pandas"] is None
    assert empty["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["status"] == "NOT_ASSESSED_EMPTY"
    assert empty["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["pandas"] is None

    assert util_interval_twin(None, None, mae_threshold=MAE) == (None, "NOT_ASSESSED")
    assert util_interval_twin([], [], mae_threshold=MAE) == (None, "NOT_ASSESSED_EMPTY")
    assert util_monthly_twin(None, None, pct_err=PCT_ERR) == (None, "NOT_ASSESSED")
    assert util_monthly_twin([], [], pct_err=PCT_ERR) == (None, "NOT_ASSESSED_EMPTY")
    assert util_monthly_twin([{"ts": 0, "electric_energy": 1.0}], [{"billing_period": "2026-01", "electric_energy": None}], pct_err=PCT_ERR) == (None, "NOT_ASSESSED_ALL_NULL")


def test_reference_from_frames_metrics_without_dataset_use_frames_and_explicit_sidecars():
    df = _zone_df([21.0, 22.0, 21.5])
    df.attrs["equipment_id"] = "E1"
    out = reference_from_frames(
        {"E1": df},
        None,
        300.0,
        ["AVG-ZONE-TEMP", "FAULT-ELAPSED-HOURS", "ZONE-COMFORT-PCT", "UTIL-INTERVAL"],
    )
    assert out["AVG-ZONE-TEMP"]["E1"]["status"] == "PASS"
    assert out["AVG-ZONE-TEMP"]["E1"]["pandas"] == pytest.approx(21.5)
    assert out["AVG-ZONE-TEMP"]["E1"]["min_zone_temp"] == 21.0
    assert out["AVG-ZONE-TEMP"]["E1"]["max_zone_temp"] == 22.0
    assert out["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["status"] == "NOT_ASSESSED"
    assert out["FAULT-ELAPSED-HOURS"]["E1"]["status"] == "PASS"
    assert out["ZONE-COMFORT-PCT"]["E1"]["status"] == "PASS"


@pytest.mark.parametrize(
    "temps, expected_status, expected_none",
    [
        (None, "NOT_ASSESSED", True),  # missing column
        ([None, None, None], "NOT_ASSESSED_ALL_NULL", True),  # all-null
        (["x", "y"], "NOT_ASSESSED_INVALID", True),  # invalid
        ([21.0], "PASS", False),  # one sample still has a mean
        ([21.0, 22.0, 21.5], "PASS", False),  # valid
        ([30.0, 30.0, 30.0], "PASS", False),  # valid (measurement, not a fault rule)
    ],
)
def test_avg_zone_temp_matrix(temps, expected_status, expected_none):
    if temps is None:
        df = pd.DataFrame({"supply_fan_command": [0.0, 0.0, 0.0]}, index=_idx(3))
    else:
        df = _zone_df(temps)
    value, status = avg_zone_temp_twin(df)
    assert status == expected_status
    assert (value is None) is expected_none


@pytest.mark.parametrize(
    "temps, expected_status, expected_none",
    [
        (None, "NOT_ASSESSED", True),
        ([None, None, None], "NOT_ASSESSED_ALL_NULL", True),
        (["bad", "bad"], "NOT_ASSESSED_INVALID", True),
        ([21.0], "NOT_ASSESSED", True),  # single sample: no forward hold → not healthy 0 h
        ([21.0, 21.5, 22.0], "PASS", False),  # in band: 0 h with measurable coverage
        ([30.0, 30.0, 30.0], "PASS", False),  # out of band: hours > 0
        ([21.0, 21.0], "NOT_ASSESSED", True),  # 2 h gap: stale hold omitted, 0 covered
    ],
)
def test_fault_elapsed_hours_matrix(temps, expected_status, expected_none):
    if temps is None:
        df = pd.DataFrame({"supply_fan_command": [0.0]}, index=_idx(1))
    elif len(temps) == 2:
        df = pd.DataFrame({"zone_air_temperature": temps}, index=_idx(2, freq="2h"))
    else:
        df = _zone_df(temps)
    value, status = fault_elapsed_hours_twin(df, zone_t_lo=ZONE_LO, zone_t_hi=ZONE_HI)
    assert status == expected_status
    assert (value is None) is expected_none
    if temps == [21.0, 21.5, 22.0]:
        assert value == 0.0
    if temps == [30.0, 30.0, 30.0]:
        assert value is not None and value > 0.0


@pytest.mark.parametrize(
    "temps, expected_status, expected_none",
    [
        (None, "NOT_ASSESSED", True),
        ([None, None, None], "NOT_ASSESSED_ALL_NULL", True),
        (["bad"], "NOT_ASSESSED_INVALID", True),
        ([21.0], "NOT_ASSESSED", True),  # insufficient coverage (held 0)
        ([21.0, 21.0], "NOT_ASSESSED", True),  # stale 2 h gap → held 0
        ([21.0, 21.5, 22.0], "PASS", False),
        ([30.0, 30.0, 30.0], "PASS", False),
    ],
)
def test_zone_comfort_pct_matrix(temps, expected_status, expected_none):
    if temps is None:
        df = pd.DataFrame({"supply_fan_command": [0.0]}, index=_idx(1))
    elif isinstance(temps, list) and len(temps) == 2 and temps[0] == 21.0 and temps[1] == 21.0:
        df = pd.DataFrame({"zone_air_temperature": temps}, index=_idx(2, freq="2h"))
    else:
        df = _zone_df(temps)
    value, status = zone_comfort_pct_twin(df, zone_t_lo=ZONE_LO, zone_t_hi=ZONE_HI)
    assert status == expected_status
    assert (value is None) is expected_none
    if temps == [21.0, 21.5, 22.0]:
        assert value == pytest.approx(100.0)
    if temps == [30.0, 30.0, 30.0]:
        assert value == pytest.approx(0.0)


def test_fan_runtime_missing_and_valid():
    missing = pd.DataFrame({"zone_air_temperature": [21.0, 22.0]}, index=_idx(2))
    hours, status = fan_runtime_hours_twin(missing)
    assert status == "NOT_ASSESSED" and hours is None
    hours, status = fan_runtime_hours_twin(_fan_df([0.0, 0.0, 0.0]))
    assert status == "PASS" and hours == 0.0
    hours, status = fan_runtime_hours_twin(_fan_df([0.2, 0.2, 0.0]))
    assert status == "PASS" and hours > 0.0
    hours, status = fan_runtime_hours_twin(_fan_df([0.0]))
    assert status == "NOT_ASSESSED" and hours is None
    stale = pd.DataFrame({"supply_fan_command": [0.0, 0.0]}, index=_idx(2, freq="2h"))
    hours, status = fan_runtime_hours_twin(stale)
    assert status == "NOT_ASSESSED" and hours is None


def test_fan_runtime_order_invariance_and_duplicate_max():
    """Unsorted timestamps must match SQL ORDER BY; duplicates collapse with max_per_column."""
    idx_sorted = pd.to_datetime([0, 300, 600], unit="s", utc=True)
    idx_shuffled = pd.to_datetime([600, 0, 300], unit="s", utc=True)
    sorted_df = pd.DataFrame({"supply_fan_command": [1.0, 1.0, 1.0]}, index=idx_sorted)
    shuffled = pd.DataFrame({"supply_fan_command": [1.0, 1.0, 1.0]}, index=idx_shuffled)
    h1, s1 = fan_runtime_hours_twin(sorted_df)
    h2, s2 = fan_runtime_hours_twin(shuffled)
    assert s1 == s2 == "PASS"
    assert h1 == pytest.approx(600.0 / 3600.0)
    assert h2 == pytest.approx(h1)
    frames = {"E1": shuffled}
    out = reference_from_frames(frames, None, 300.0, ["FAN-RUNTIME-HOURS"])
    assert out["FAN-RUNTIME-HOURS"]["E1"]["pandas"] == pytest.approx(600.0 / 3600.0)
    dup = pd.DataFrame(
        {"supply_fan_command": [0.0, 1.0, 1.0, 1.0]},
        index=pd.to_datetime([0, 0, 300, 600], unit="s", utc=True),
    )
    h3, s3 = fan_runtime_hours_twin(dup)
    assert s3 == "PASS"
    assert h3 == pytest.approx(600.0 / 3600.0)


def test_fan_runtime_sql_matches_sorted_ten_minute_hold():
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    rows = [
        {"equipment_id": "E1", "ts": 600_000, "supply_fan_command": 1.0},
        {"equipment_id": "E1", "ts": 0, "supply_fan_command": 1.0},
        {"equipment_id": "E1", "ts": 300_000, "supply_fan_command": 1.0},
    ]
    ds = SimpleNamespace(
        history=rows,
        history_columns=[{"name": "supply_fan_command", "type": "double"}],
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=[],
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    duck = DuckDBAdapter()
    duck.load(ds)
    try:
        sql = duck.run(["FAN-RUNTIME-HOURS"])["FAN-RUNTIME-HOURS"]
    finally:
        duck.close()
    assert duck.stats.get("errors") == {}
    assert sql and float(sql[0]["fan_runtime_hours"]) == pytest.approx(600.0 / 3600.0)


def test_util_interval_sql_null_when_no_usable_pair():
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    hist = [{"equipment_id": "E1", "ts": 0, "electric_energy": 2.0, "electric_power": None}]
    util_null = [{"ts": 0, "electric_energy": None}]
    util_shift = [{"ts": 300_000, "electric_energy": 2.0}]
    for util in (util_null, util_shift):
        ds = SimpleNamespace(
            history=hist,
            history_columns=[{"name": "electric_energy", "type": "double"}, {"name": "electric_power", "type": "double"}],
            weather=[],
            sensor_history=[],
            utility_interval=util,
            utility_monthly=[],
            units={},
            equipment=[{"equipment_id": "E1"}],
            step_seconds=300,
            input_point=[],
            sweep_series=[],
        )
        duck = DuckDBAdapter()
        duck.load(ds)
        try:
            rows = duck.run(["UTIL-INTERVAL"])
        finally:
            duck.close()
        assert duck.stats.get("errors") == {}
        assert rows["UTIL-INTERVAL"][0]["fault_hours"] is None
        ref = reference(ds, rules=["UTIL-INTERVAL"])
        item = ref["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]
        assert item["pandas"] is None
        assert item["status"].startswith("NOT_ASSESSED")


def test_util_interval_matrix_valid_zero_and_fault():
    hist = [{"ts": 0, "electric_energy": 1.0}, {"ts": 900_000, "electric_energy": 1.0}]
    matched = [{"ts": 0, "electric_energy": 1.0}, {"ts": 900_000, "electric_energy": 1.0}]
    hours, status = util_interval_twin(hist, matched, mae_threshold=MAE)
    assert status == "PASS" and hours == 0.0
    skewed = [{"ts": 0, "electric_energy": 50.0}, {"ts": 900_000, "electric_energy": 50.0}]
    hours, status = util_interval_twin(hist, skewed, mae_threshold=MAE)
    assert status == "FAULT" and hours == 720.0


def test_util_monthly_matrix_valid_zero_and_fault():
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    hist = [{"ts": jan, "electric_energy": 100.0}]
    matched = [{"billing_period": "2026-01", "electric_energy": 100.0}]
    hours, status = util_monthly_twin(hist, matched, pct_err=PCT_ERR)
    assert status == "PASS" and hours == 0.0
    hours, status = util_monthly_twin([{"ts": jan, "electric_energy": 1.0}], matched, pct_err=PCT_ERR)
    assert status == "FAULT" and hours == 720.0


def _metric_engine_names() -> list[str]:
    names = ["duckdb"]
    if _has_datafusion():
        names.append("datafusion")
    try:
        from tests.parity.adapters import postgres_configured
    except ImportError:
        from adapters import postgres_configured  # type: ignore[no-redef]
    if postgres_configured():
        names.append("postgres")
    return names


def _sql_metric(ds, engines: list[str]) -> dict[str, dict[str, list[dict]]]:
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    out: dict[str, dict[str, list[dict]]] = {}
    adapters: list[tuple[str, type]] = [("duckdb", DuckDBAdapter)]
    if "datafusion" in engines:
        from open_fdd.parity.datafusion_adapter import DataFusionAdapter

        adapters.append(("datafusion", DataFusionAdapter))
    if "postgres" in engines:
        try:
            from tests.parity.adapters import PostgresAdapter
        except ImportError:
            from adapters import PostgresAdapter  # type: ignore[no-redef]
        adapters.append(("postgres", PostgresAdapter))
    wanted = sorted(METRIC_RULE_IDS)
    for name, cls in adapters:
        ad = cls()
        ad.load(ds)
        try:
            rows = ad.run(wanted)
        finally:
            ad.close()
        assert ad.stats.get("errors") == {}, (name, ad.stats.get("errors"))
        out[name] = rows
    return out


def test_metric_rules_three_engine_parity_basic_and_empty_utility():
    pytest.importorskip("duckdb")
    engines = ["duckdb"]
    try:
        import datafusion  # noqa: F401
    except ImportError:
        pass
    else:
        engines.append("datafusion")

    from open_fdd.parity import Policy, compare, generate

    ds = generate(0, 2, 1, "basic")
    wanted = sorted(METRIC_RULE_IDS)
    ref = reference(ds, rules=wanted)
    sql = _sql_metric(ds, engines)
    for name, rows in sql.items():
        v = compare(rows, ref, Policy(require_all_twins=True))
        assert v.ok, (name, v.summary(), v.proof_mismatches, v.unexpected_rules)

    ds.utility_interval.clear()
    ds.utility_monthly.clear()
    empty_ref = reference(ds, rules=["UTIL-INTERVAL", "UTIL-MONTHLY"])
    assert empty_ref["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["pandas"] is None
    assert empty_ref["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["status"] == "NOT_ASSESSED_EMPTY"
    assert empty_ref["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["pandas"] is None
    assert empty_ref["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["status"] == "NOT_ASSESSED_EMPTY"
    empty_sql = _sql_metric(ds, engines)
    for name, rows in empty_sql.items():
        util_i = rows["UTIL-INTERVAL"]
        util_m = rows["UTIL-MONTHLY"]
        assert util_i and util_i[0]["fault_hours"] is None, (name, util_i)
        assert util_m and util_m[0]["fault_hours"] is None, (name, util_m)
        v = compare(
            {"UTIL-INTERVAL": util_i, "UTIL-MONTHLY": util_m},
            empty_ref,
            Policy(require_all_twins=True),
        )
        assert v.ok, (name, v.summary(), v.proof_mismatches)
        assert v.proof_mismatches == [], (name, v.proof_mismatches)
        assert v.unexpected_rules == [], (name, v.unexpected_rules)


def test_util_monthly_cleared_history_sql_null_not_720():
    """Owner repro: generate + empty history + one monthly bill must not infer 0 kWh BAS."""
    pytest.importorskip("duckdb")
    from open_fdd.parity import generate

    engines = ["duckdb"]
    try:
        import datafusion  # noqa: F401
    except ImportError:
        pass
    else:
        engines.append("datafusion")
    ds = generate(0, 2, 1, "basic")
    ds.history.clear()
    ds.utility_monthly[:] = [dict(billing_period="2026-01", electric_energy=100.0)]
    ref = reference(ds, rules=["UTIL-MONTHLY"])
    item = ref["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]
    assert item["pandas"] is None and item["status"] == "NOT_ASSESSED_EMPTY"
    sql = _sql_metric(ds, engines)
    for name, rows in sql.items():
        util_m = rows["UTIL-MONTHLY"]
        assert util_m and util_m[0]["fault_hours"] is None, (name, util_m)


def test_util_monthly_mixed_month_excludes_bill_without_bas():
    """One billing month overlaps BAS; another bill has no BAS month — assess only overlap, never invent 0 kWh."""
    jan_ms = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    hist = [{"ts": jan_ms, "electric_energy": 100.0}]
    bills = [
        {"billing_period": "2026-01", "electric_energy": 100.0},
        {"billing_period": "2026-02", "electric_energy": 200.0},
    ]
    hours, status = util_monthly_twin(hist, bills, pct_err=PCT_ERR)
    assert status == "PASS" and hours == 0.0
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    ds = SimpleNamespace(
        history=[{"equipment_id": "E1", "ts": jan_ms, "electric_energy": 100.0}],
        history_columns=[{"name": "electric_energy", "type": "double"}],
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=bills,
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    from open_fdd.parity import Policy, compare

    ref = reference(ds, rules=["UTIL-MONTHLY"])
    assert ref["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["status"] == "PASS"
    for name, rows in _sql_metric(ds, ["duckdb", "datafusion"] if _has_datafusion() else ["duckdb"]).items():
        util_m = rows["UTIL-MONTHLY"]
        assert util_m and float(util_m[0]["fault_hours"]) == 0.0, (name, util_m)
        v = compare({"UTIL-MONTHLY": util_m}, ref, Policy(require_all_twins=True))
        assert v.ok, (name, v.summary(), v.proof_mismatches)


def test_util_monthly_mixed_month_fault_only_on_overlapping_month():
    """Two bills: January matches, February BAS disagrees — one assessed fault month (720 h), not double-count missing BAS."""
    jan_ms = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    feb_ms = int(pd.Timestamp("2026-02-15", tz="UTC").timestamp() * 1000)
    hist = [
        {"ts": jan_ms, "electric_energy": 100.0},
        {"ts": feb_ms, "electric_energy": 50.0},
    ]
    bills = [
        {"billing_period": "2026-01", "electric_energy": 100.0},
        {"billing_period": "2026-02", "electric_energy": 200.0},
    ]
    hours, status = util_monthly_twin(hist, bills, pct_err=PCT_ERR)
    assert status == "FAULT" and hours == 720.0
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    ds = SimpleNamespace(
        history=[
            {"equipment_id": "E1", "ts": jan_ms, "electric_energy": 100.0},
            {"equipment_id": "E1", "ts": feb_ms, "electric_energy": 50.0},
        ],
        history_columns=[{"name": "electric_energy", "type": "double"}],
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=bills,
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    from open_fdd.parity import Policy, compare

    ref = reference(ds, rules=["UTIL-MONTHLY"])
    engines = ["duckdb", "datafusion"] if _has_datafusion() else ["duckdb"]
    for name, rows in _sql_metric(ds, engines).items():
        util_m = rows["UTIL-MONTHLY"]
        assert util_m and float(util_m[0]["fault_hours"]) == pytest.approx(720.0), (name, util_m)
        v = compare({"UTIL-MONTHLY": util_m}, ref, Policy(require_all_twins=True))
        assert v.ok, (name, v.summary(), v.proof_mismatches)


def _has_datafusion() -> bool:
    try:
        import datafusion  # noqa: F401
    except ImportError:
        return False
    return True


def test_util_monthly_measured_zero_bas_faults_on_sql():
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    jan_ms = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    bill = [{"billing_period": "2026-01", "electric_energy": 100.0}]
    ds = SimpleNamespace(
        history=[{"equipment_id": "E1", "ts": jan_ms, "electric_energy": 0.0}],
        history_columns=[{"name": "electric_energy", "type": "double"}],
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=bill,
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    engines = ["duckdb"]
    try:
        import datafusion  # noqa: F401
    except ImportError:
        pass
    else:
        engines.append("datafusion")
    sql = _sql_metric(ds, engines)
    for name, rows in sql.items():
        util_m = rows["UTIL-MONTHLY"]
        assert util_m and float(util_m[0]["fault_hours"]) == pytest.approx(720.0), (name, util_m)
    hours, status = util_monthly_twin(
        [{"ts": jan_ms, "electric_energy": 0.0}], bill, pct_err=PCT_ERR
    )
    assert status == "FAULT" and hours == 720.0


def test_util_monthly_zero_and_negative_bills_overlap_are_assessed():
    """Zero and net-export bills with BAS in the same month are not NOT_ASSESSED_NO_OVERLAP (#2124)."""
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    hist = [{"ts": jan, "electric_energy": 100.0}]
    cases = [
        (0.0, "FAULT", 720.0),
        (-50.0, "FAULT", 720.0),
        (100.0, "PASS", 0.0),
    ]
    for util_kwh, status, fh in cases:
        bill = [{"billing_period": "2026-01", "electric_energy": util_kwh}]
        hours, st = util_monthly_twin(hist, bill, pct_err=PCT_ERR)
        assert st == status and hours == fh, (util_kwh, st, hours)


def test_util_monthly_both_zero_consumption_pass():
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    hist = [{"ts": jan, "electric_energy": 0.0}]
    bill = [{"billing_period": "2026-01", "electric_energy": 0.0}]
    hours, status = util_monthly_twin(hist, bill, pct_err=PCT_ERR)
    assert status == "PASS" and hours == 0.0


def test_util_monthly_nonfinite_bill_skips_invalid_month_assesses_overlap():
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    feb = int(pd.Timestamp("2026-02-15", tz="UTC").timestamp() * 1000)
    hist = [
        {"ts": jan, "electric_energy": 100.0},
        {"ts": feb, "electric_energy": 100.0},
    ]
    bills = [
        {"billing_period": "2026-01", "electric_energy": float("nan")},
        {"billing_period": "2026-02", "electric_energy": 100.0},
    ]
    hours, status = util_monthly_twin(hist, bills, pct_err=PCT_ERR)
    assert status == "PASS" and hours == 0.0


def _util_monthly_ds(history, utility_monthly):
    from types import SimpleNamespace

    cols = [{"name": "electric_energy", "type": "double"}]
    if any("electric_power" in r for r in history):
        cols.append({"name": "electric_power", "type": "double"})
    return SimpleNamespace(
        history=[{**r, "equipment_id": "E1"} for r in history],
        history_columns=cols,
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=utility_monthly,
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )


@pytest.mark.parametrize(
    "bas_energy,util_kwh,expect_status,expect_hours",
    [
        (80.0, 0.0, "FAULT", 720.0),
        (80.0, -40.0, "FAULT", 720.0),
        (0.0, 0.0, "PASS", 0.0),
        (float("inf"), 0.0, "NOT_ASSESSED_INVALID", None),
        (float("-inf"), 0.0, "NOT_ASSESSED_INVALID", None),
        (float("nan"), 0.0, "NOT_ASSESSED_INVALID", None),
    ],
)
def test_util_monthly_consumption_only_three_engine_parity(
    bas_energy, util_kwh, expect_status, expect_hours,
):
    pytest.importorskip("duckdb")
    from open_fdd.parity import Policy, compare

    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    engines = _metric_engine_names()
    ds = _util_monthly_ds(
        [{"ts": jan, "electric_energy": bas_energy}],
        [{"billing_period": "2026-01", "electric_energy": util_kwh}],
    )
    ref = reference(ds, rules=["UTIL-MONTHLY"])
    item = ref["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]
    assert item["status"] == expect_status and item["pandas"] == expect_hours, (bas_energy, util_kwh, item)
    for name, rows in _sql_metric(ds, engines).items():
        util_m = rows["UTIL-MONTHLY"]
        assert util_m, (bas_energy, util_kwh, name)
        fh = util_m[0]["fault_hours"]
        if expect_hours is None:
            assert fh is None, (bas_energy, util_kwh, name, fh)
        else:
            assert float(fh) == pytest.approx(expect_hours), (bas_energy, util_kwh, name, fh)
        v = compare({"UTIL-MONTHLY": util_m}, ref, Policy(require_all_twins=True))
        assert v.ok, (bas_energy, util_kwh, name, v.summary(), v.proof_mismatches)


@pytest.mark.parametrize(
    "history,expect_status,expect_hours",
    [
        (
            [{"ts": int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000),
              "electric_energy": float("nan"), "electric_power": 10.0}],
            "NOT_ASSESSED_INVALID",
            None,
        ),
        (
            [{"ts": int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000),
              "electric_energy": 100.0, "electric_power": float("inf")}],
            "PASS",
            0.0,
        ),
    ],
)
def test_util_monthly_energy_first_bas_three_engine(history, expect_status, expect_hours):
    pytest.importorskip("duckdb")
    from open_fdd.parity import Policy, compare

    bills = [{"billing_period": "2026-01", "electric_energy": 100.0}]
    ds = _util_monthly_ds(history, bills)
    ref = reference(ds, rules=["UTIL-MONTHLY"])
    item = ref["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]
    assert item["status"] == expect_status and item["pandas"] == expect_hours
    engines = ["duckdb", "datafusion"] if _has_datafusion() else ["duckdb"]
    for name, rows in _sql_metric(ds, engines).items():
        fh = rows["UTIL-MONTHLY"][0]["fault_hours"]
        if expect_hours is None:
            assert fh is None, (name, fh)
        else:
            assert float(fh) == pytest.approx(expect_hours), (name, fh)
        v = compare({"UTIL-MONTHLY": rows["UTIL-MONTHLY"]}, ref, Policy(require_all_twins=True))
        assert v.ok, (name, v.summary(), v.proof_mismatches)


def test_datafusion_inf_energy_preserves_zone_temp_for_avg_zone_temp():
    """history_strip_invalid_utility_fields must not drop non-utility columns (#2147)."""
    pytest.importorskip("duckdb")
    if not _has_datafusion():
        pytest.skip("datafusion extra not installed")
    from types import SimpleNamespace

    from open_fdd.parity import Policy, compare
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter

    t0 = int(pd.Timestamp("2026-01-01", tz="UTC").timestamp() * 1000)
    t1 = int(pd.Timestamp("2026-01-01 00:05", tz="UTC").timestamp() * 1000)
    ds = SimpleNamespace(
        history=[
            {"equipment_id": "E1", "ts": t0, "zone_air_temperature": 20.0, "electric_energy": float("inf")},
            {"equipment_id": "E1", "ts": t1, "zone_air_temperature": 30.0},
        ],
        history_columns=[
            {"name": "zone_air_temperature", "type": "double"},
            {"name": "electric_energy", "type": "double"},
        ],
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=[],
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    ref = reference(ds, rules=["AVG-ZONE-TEMP"])
    for cls in (DuckDBAdapter, DataFusionAdapter):
        ad = cls()
        ad.load(ds)
        try:
            out = ad.run(["AVG-ZONE-TEMP"])["AVG-ZONE-TEMP"]
        finally:
            ad.close()
        v = compare({"AVG-ZONE-TEMP": out}, ref, Policy(require_all_twins=True))
        assert v.ok, (cls.name, v.summary())


@pytest.mark.parametrize("bad_first", [True, False])
@pytest.mark.parametrize("bad_energy", [float("inf"), float("nan")])
@pytest.mark.parametrize(
    "util_kwh,expect_status,expect_hours",
    [(0.0, "FAULT", 720.0), (10.0, "PASS", 0.0)],
)
def test_util_monthly_dedup_max_preserves_finite_energy_three_engine(
    bad_first, bad_energy, util_kwh, expect_status, expect_hours,
):
    """DuckDB MAX dedup must not let +inf/NaN win over finite electric_energy (#2124)."""
    pytest.importorskip("duckdb")
    from open_fdd.parity import Policy, compare

    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    good = {"ts": jan, "electric_energy": 10.0}
    bad = {"ts": jan, "electric_energy": bad_energy}
    hist = [bad, good] if bad_first else [good, bad]
    bills = [{"billing_period": "2026-01", "electric_energy": util_kwh}]
    hours, status = util_monthly_twin(hist, bills, pct_err=PCT_ERR)
    assert status == expect_status and hours == expect_hours
    ds = _util_monthly_ds(hist, bills)
    ref = reference(ds, rules=["UTIL-MONTHLY"])
    for name, rows in _sql_metric(ds, _metric_engine_names()).items():
        fh = rows["UTIL-MONTHLY"][0]["fault_hours"]
        assert float(fh) == pytest.approx(expect_hours), (name, bad_first, bad_energy, util_kwh, fh)
        v = compare({"UTIL-MONTHLY": rows["UTIL-MONTHLY"]}, ref, Policy(require_all_twins=True))
        assert v.ok, (name, v.summary(), v.proof_mismatches)


@pytest.mark.parametrize("bad_first", [True, False])
@pytest.mark.parametrize("bad_energy", [float("inf"), float("nan")])
def test_util_monthly_dedup_all_invalid_energy_remains_null(bad_first, bad_energy):
    pytest.importorskip("duckdb")
    from open_fdd.parity import Policy, compare

    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    rows = [
        {"ts": jan, "electric_energy": bad_energy},
        {"ts": jan, "electric_energy": bad_energy},
    ]
    hist = list(reversed(rows)) if bad_first else rows
    bills = [{"billing_period": "2026-01", "electric_energy": 0.0}]
    hours, status = util_monthly_twin(hist, bills, pct_err=PCT_ERR)
    assert status == "NOT_ASSESSED_INVALID" and hours is None
    ds = _util_monthly_ds(hist, bills)
    ref = reference(ds, rules=["UTIL-MONTHLY"])
    for name, out in _sql_metric(ds, _metric_engine_names()).items():
        assert out["UTIL-MONTHLY"][0]["fault_hours"] is None, name
        v = compare({"UTIL-MONTHLY": out["UTIL-MONTHLY"]}, ref, Policy(require_all_twins=True))
        assert v.ok, (name, v.summary())


def test_util_monthly_nonfinite_bas_skipped_valid_month_still_assessed():
    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    feb = int(pd.Timestamp("2026-02-15", tz="UTC").timestamp() * 1000)
    hist = [
        {"ts": jan, "electric_energy": float("inf"), "electric_power": 10.0},
        {"ts": feb, "electric_energy": 100.0},
    ]
    bills = [
        {"billing_period": "2026-01", "electric_energy": 0.0},
        {"billing_period": "2026-02", "electric_energy": 100.0},
    ]
    hours, status = util_monthly_twin(hist, bills, pct_err=PCT_ERR)
    assert status == "PASS" and hours == 0.0
    pytest.importorskip("duckdb")
    from open_fdd.parity import Policy, compare

    ds = _util_monthly_ds(hist, bills)
    ref = reference(ds, rules=["UTIL-MONTHLY"])
    engines = ["duckdb", "datafusion"] if _has_datafusion() else ["duckdb"]
    for name, rows in _sql_metric(ds, engines).items():
        v = compare({"UTIL-MONTHLY": rows["UTIL-MONTHLY"]}, ref, Policy(require_all_twins=True))
        assert v.ok, (name, v.summary(), v.proof_mismatches)


def test_fan_runtime_sql_null_when_duration_uncovered():
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    def _ds(rows):
        return SimpleNamespace(
            history=rows,
            history_columns=[{"name": "supply_fan_command", "type": "double"}],
            weather=[],
            sensor_history=[],
            utility_interval=[],
            utility_monthly=[],
            units={},
            equipment=[{"equipment_id": "E1"}],
            step_seconds=300,
            input_point=[],
            sweep_series=[],
        )

    engines = ["duckdb"]
    try:
        import datafusion  # noqa: F401
    except ImportError:
        pass
    else:
        engines.append("datafusion")
    one = _sql_metric(_ds([{"equipment_id": "E1", "ts": 0, "supply_fan_command": 0.0}]), engines)
    for name, rows in one.items():
        assert rows["FAN-RUNTIME-HOURS"][0]["fan_runtime_hours"] is None, (name, rows["FAN-RUNTIME-HOURS"])
    pair = _sql_metric(
        _ds(
            [
                {"equipment_id": "E1", "ts": 0, "supply_fan_command": 0.0},
                {"equipment_id": "E1", "ts": 7_200_000, "supply_fan_command": 0.0},
            ]
        ),
        engines,
    )
    for name, rows in pair.items():
        assert rows["FAN-RUNTIME-HOURS"][0]["fan_runtime_hours"] is None, (name, rows["FAN-RUNTIME-HOURS"])


def test_fault_elapsed_zero_covered_hours_sql_null_not_healthy():
    """Single-sample / stale-gap frames: no elapsed coverage → NOT_ASSESSED, SQL NULL hours (#2124)."""
    pytest.importorskip("duckdb")
    from types import SimpleNamespace

    from open_fdd.parity.duckdb_adapter import DuckDBAdapter
    from open_fdd.parity.policy import Policy, compare

    hist = [{"equipment_id": "E1", "ts": 0, "zone_air_temperature": 21.0}]
    ds = SimpleNamespace(
        history=hist,
        history_columns=[{"name": "zone_air_temperature", "type": "double"}],
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=[],
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    duck = DuckDBAdapter()
    duck.load(ds)
    try:
        sql_rows = duck.run(["FAULT-ELAPSED-HOURS"])
    finally:
        duck.close()
    row = sql_rows["FAULT-ELAPSED-HOURS"][0]
    assert float(row["covered_hours"]) == 0.0
    assert row["fault_hours"] is None
    ref = reference_from_frames(
        {"E1": pd.DataFrame({"zone_air_temperature": [21.0]}, index=_idx(1))},
        None,
        300.0,
        ["FAULT-ELAPSED-HOURS"],
    )
    assert ref["FAULT-ELAPSED-HOURS"]["E1"]["status"] == "NOT_ASSESSED"
    assert ref["FAULT-ELAPSED-HOURS"]["E1"]["pandas"] is None
    v = compare(sql_rows, ref, Policy())
    assert v.ok, v.to_dict()


def test_fault_elapsed_false_healthy_zero_hours_fails_compare():
    """Synthetic SQL row with 0 h / 0 covered must not pass against pandas NOT_ASSESSED."""
    from open_fdd.parity.policy import Policy, compare

    sql = {"FAULT-ELAPSED-HOURS": [
        {"equipment_id": "E1", "fault_hours": 0.0, "covered_hours": 0.0, "fault_pct": 0.0},
    ]}
    ref = {"FAULT-ELAPSED-HOURS": {"E1": {"pandas": None, "status": "NOT_ASSESSED"}}}
    v = compare(sql, ref, Policy())
    assert not v.ok
    assert any("NOT_ASSESSED" in line and "SQL assessed" in line for line in v.proof_mismatches)
