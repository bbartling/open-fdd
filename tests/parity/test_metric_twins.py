"""Pandas metric twins (parity oracle) contract tests."""
from __future__ import annotations

import pandas as pd

from open_fdd.parity.metric_twins import fan_runtime_hours_twin, util_interval_twin, util_monthly_twin


def test_fan_runtime_all_null_commands_match_sql_zero():
    idx = pd.date_range("2026-01-01", periods=3, freq="5min", tz="UTC")
    df = pd.DataFrame({"supply_fan_command": [None, None, None]}, index=idx)
    hours, status = fan_runtime_hours_twin(df)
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
