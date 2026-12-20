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


def test_fan_runtime_all_null_commands_match_sql_zero():
    hours, status = fan_runtime_hours_twin(_fan_df([None, None, None]))
    assert status == "PASS"
    assert hours == 0.0


def test_util_interval_skips_null_utility_energy():
    hist = [{"ts": 0, "electric_power": 10.0, "electric_energy": 1.0}]
    util = [{"ts": 0, "electric_energy": None}]
    hours, status = util_interval_twin(hist, util, mae_threshold=1.0)
    assert status == "PASS" and hours == 0.0


def test_util_monthly_faults_when_bas_missing_but_bill_positive():
    hist = [{"ts": 0, "electric_power": None, "electric_energy": None}]
    util = [{"billing_period": "2026-01", "electric_energy": 100.0}]
    hours, status = util_monthly_twin(hist, util, pct_err=5.0)
    assert status == "FAULT" and hours == 720.0


def test_codex_omitted_utility_not_assessed_empty_list_pass_zero():
    """Omitted kwargs → NOT_ASSESSED; explicitly empty lists → PASS 0 h (must not conflate)."""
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
    assert empty["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["status"] == "PASS"
    assert empty["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["pandas"] == 0.0
    assert empty["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["status"] == "PASS"
    assert empty["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["pandas"] == 0.0

    assert util_interval_twin(None, None, mae_threshold=MAE) == (None, "NOT_ASSESSED")
    assert util_interval_twin([], [], mae_threshold=MAE) == (0.0, "PASS")
    assert util_monthly_twin(None, None, pct_err=PCT_ERR) == (None, "NOT_ASSESSED")
    assert util_monthly_twin([], [], pct_err=PCT_ERR) == (0.0, "PASS")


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
        ([None, None, None], "NOT_ASSESSED", True),  # all-null
        (["x", "y"], "NOT_ASSESSED", True),  # invalid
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
        ([None, None, None], "NOT_ASSESSED", True),
        (["bad", "bad"], "NOT_ASSESSED", True),
        ([21.0], "PASS", False),  # single sample: held 0 → SQL 0 h
        ([21.0, 21.5, 22.0], "PASS", False),  # in band: 0 h
        ([30.0, 30.0, 30.0], "PASS", False),  # out of band: hours > 0
        ([21.0, 21.0], "PASS", False),  # 2 h gap: stale hold omitted, 0 h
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
        ([None, None, None], "NOT_ASSESSED", True),
        (["bad"], "NOT_ASSESSED", True),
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
    assert status == "PASS" and hours == 0.0  # SQL GROUP BY still emits 0 h
    hours, status = fan_runtime_hours_twin(_fan_df([0.0, 0.0, 0.0]))
    assert status == "PASS" and hours == 0.0
    hours, status = fan_runtime_hours_twin(_fan_df([0.2, 0.2, 0.0]))
    assert status == "PASS" and hours > 0.0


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


def _sql_metric(ds, engines: list[str]) -> dict[str, dict[str, list[dict]]]:
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    out: dict[str, dict[str, list[dict]]] = {}
    adapters = [("duckdb", DuckDBAdapter)]
    if "datafusion" in engines:
        from open_fdd.parity.datafusion_adapter import DataFusionAdapter

        adapters.append(("datafusion", DataFusionAdapter))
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
    assert empty_ref["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["pandas"] == 0.0
    assert empty_ref["UTIL-INTERVAL"]["__UTIL_INTERVAL__"]["status"] == "PASS"
    assert empty_ref["UTIL-MONTHLY"]["__UTIL_MONTHLY__"]["pandas"] == 0.0
    empty_sql = _sql_metric(ds, engines)
    for name, rows in empty_sql.items():
        util_i = rows["UTIL-INTERVAL"]
        util_m = rows["UTIL-MONTHLY"]
        assert util_i and float(util_i[0]["fault_hours"] or 0.0) == 0.0, (name, util_i)
        assert util_m and float(util_m[0]["fault_hours"] or 0.0) == 0.0, (name, util_m)
        v = compare(
            {"UTIL-INTERVAL": util_i, "UTIL-MONTHLY": util_m},
            empty_ref,
            Policy(require_all_twins=True),
        )
        assert v.ok, (name, v.summary(), v.proof_mismatches)
