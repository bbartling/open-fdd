"""Qualification tests for pandas SV-RATE (open_fdd.rules.sensor_rate) and retained divergence policy."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from open_fdd.parity.policy import expected_deltas, known_differences
from open_fdd.rules.sensor_rate import (
    detect_operating_state,
    evaluate_point,
    sv_rate_compute,
)
from open_fdd.rules.sensor_rate_profiles import resolve_profile


def _series_df(minutes: list[int], values: list[float], *, role: str = "discharge_air_temperature",
               fan: list[int] | None = None) -> pd.DataFrame:
    idx = pd.Timestamp("2026-01-05T00:00:00Z") + pd.to_timedelta(minutes, unit="m")
    data = {role: values}
    if fan is not None:
        data["supply_fan_operating_status"] = fan
    df = pd.DataFrame(data, index=idx)
    df.attrs["equipment_id"] = "AHU-QUAL"
    df.attrs["role_units"] = {role: "°C"}
    return df


def test_sv_rate_irregular_cadence_scales_deadband_and_ignores_normal_drift():
    # Mixed 2-min, 7-min, 15-min steps with gentle 0.1 C/step drift (< steady limit 8.8889 C/h).
    minutes = [0, 2, 9, 16, 31, 33, 40, 55, 70]
    values = [20.0 + 0.1 * i for i in range(len(minutes))]
    df = _series_df(minutes, values, fan=[1] * len(minutes))
    p: dict = {"metrics_out": {}}
    mask = sv_rate_compute(df, p, 300.0)
    assert not bool(mask.any())
    assert p["metrics_out"]["sv_rate_evidence"][0]["fault_hours_raw"] == 0.0


def test_sv_rate_gap_resets_rate_calculation_across_outage():
    # Value shifts by 15 C across a 180-minute (> runtime MAX_GAP_HOURS=1.0) gap; gap intervals must not fault.
    minutes = [0, 5, 10, 15, 195, 200, 205, 210]
    values = [20.0, 20.0, 20.0, 20.0, 35.0, 35.0, 35.0, 35.0]
    df = _series_df(minutes, values, fan=[1] * len(minutes))
    p: dict = {"metrics_out": {}}
    mask = sv_rate_compute(df, p, 300.0)
    assert not bool(mask.any())
    assert p["metrics_out"]["sv_rate_evidence"][0]["fault_hours_raw"] == 0.0


def test_sv_rate_sql_screening_faults_sustained_ramp():
    # 0.5 C per 5 min = 6.0 C/h on the SQL screening threshold (~3.333 C/h with default span).
    minutes = [m for m in range(0, 120, 5)]
    values = [21.0 + (0.5 * (i - 5) if i >= 6 else 0.0) for i in range(len(minutes))]
    df = _series_df(minutes, values, role="zone_air_temperature", fan=[1] * len(minutes))
    p: dict = {"metrics_out": {}}
    mask = sv_rate_compute(df, p, 300.0)
    assert p["metrics_out"]["sv_rate_evidence"][0]["fault_hours_raw"] > 0.0
    assert bool(mask.any())
    from open_fdd.rules.cookbook_catalog import RULES_BY_ID
    from open_fdd.rules.runner import run_cookbook_rule

    res = run_cookbook_rule(RULES_BY_ID["SV-RATE"], df, equipment_id="AHU-QUAL", equipment_kind="ahu", poll_seconds=300.0)
    assert res.status == "FAULT"
    assert (res.fault_hours or 0) > 0


def test_sv_rate_persistence_rejects_single_isolated_jump_when_below_confirm_window():
    # Single step jump of +1.5 C (below extreme_interval_change) that returns right back stays unconfirmed.
    minutes = [m for m in range(0, 90, 5)]
    values = [20.0] * len(minutes)
    values[8] = 21.5
    df = _series_df(minutes, values, role="zone_air_temperature", fan=[1] * len(minutes))
    mask = sv_rate_compute(df, {"persistence_min": 20.0}, 300.0)
    assert not bool(mask.any())


def test_sv_rate_same_role_peers_evaluate_independently_without_contamination():
    minutes = [m for m in range(0, 90, 5)]
    healthy_vals = [21.0 + 0.05 * (i % 2) for i in range(len(minutes))]
    fault_vals = [21.0 + (2.0 * (i - 5) if 6 <= i <= 11 else 0.0) for i in range(len(minutes))]
    df_h = _series_df(minutes, healthy_vals, fan=[1] * len(minutes))
    df_f = _series_df(minutes, fault_vals, fan=[1] * len(minutes))
    prof, _ = resolve_profile(role="discharge_air_temperature")
    assert prof is not None
    state_h, _ = detect_operating_state(df_h)
    state_f, _ = detect_operating_state(df_f)
    ev_h = evaluate_point(df_h["discharge_air_temperature"], state_h, prof)
    ev_f = evaluate_point(df_f["discharge_air_temperature"], state_f, prof)
    assert not bool(ev_h["fault_mask"].any())
    assert bool(ev_f["fault_mask"].any())

    nan_df = df_h.copy()
    nan_df["discharge_air_temperature"] = np.nan
    assert not bool(sv_rate_compute(nan_df, {}, 300.0).any())


def test_sv_rate_not_listed_as_known_divergence():
    assert "SV-RATE" not in known_differences("all")


def test_sv_rate_sql_screening_uses_runtime_max_gap_not_cookbook_default():
    """90-minute gap is inside cookbook default (2 h) but outside shipped SQL MAX_GAP_HOURS (1 h): must not fault."""
    minutes = [0, 5, 10, 15, 105, 110, 115, 120]
    values = [20.0, 20.0, 20.0, 20.0, 35.0, 35.0, 35.0, 35.0]
    df = _series_df(minutes, values, fan=[1] * len(minutes))
    p: dict = {"metrics_out": {}}
    mask = sv_rate_compute(df, p, 300.0)
    assert not bool(mask.any())
    assert p["metrics_out"]["sv_rate_evidence"][0]["fault_hours_raw"] == 0.0


def test_sv_rate_sql_screening_honors_explicit_empty_sweep_units():
    minutes = [m for m in range(0, 60, 5)]
    values = [20.0 + 0.5 * i for i in range(len(minutes))]
    df = _series_df(minutes, values, fan=[1] * len(minutes))
    from open_fdd.rules.sv_rate_sql_screening import sv_rate_sql_screening

    mask, meta = sv_rate_sql_screening(df, {"sweep_units": {}}, 300.0)
    assert not bool(mask.any())
    assert meta["sv_rate_evidence"] == []


def test_sv_rate_confirmed_mask_requires_positive_hold_seconds():
    minutes = [m for m in range(0, 120, 5)]
    values = [21.0 + (0.5 * (i - 5) if i >= 6 else 0.0) for i in range(len(minutes))]
    df = _series_df(minutes, values, role="zone_air_temperature", fan=[1] * len(minutes))
    from open_fdd.rules.sv_rate_sql_screening import sv_rate_sql_screening

    mask, _meta = sv_rate_sql_screening(df, {}, 300.0)
    assert bool(mask.any())
    assert not bool(mask.iloc[-1])


def test_sv_rate_runner_fault_pct_uses_union_mask_hours():
    from open_fdd.rules.cookbook_catalog import RULES_BY_ID
    from open_fdd.rules.runner import run_cookbook_rule

    minutes = [m for m in range(0, 120, 5)]
    values = [21.0 + (0.5 * (i - 5) if i >= 6 else 0.0) for i in range(len(minutes))]
    df = _series_df(minutes, values, role="zone_air_temperature", fan=[1] * len(minutes))
    res = run_cookbook_rule(RULES_BY_ID["SV-RATE"], df, equipment_id="AHU-QUAL", equipment_kind="ahu", poll_seconds=300.0)
    assert res.status == "FAULT"
    assert res.fault_pct is not None
    active_h = float(res.metrics.get("active_hours") or 0.0)
    if active_h:
        from open_fdd.rules.base import hours_true

        union_h = hours_true(res.confirmed_fault, 300.0)
        assert res.fault_pct == pytest.approx(100.0 * union_h / active_h, rel=1e-3)
