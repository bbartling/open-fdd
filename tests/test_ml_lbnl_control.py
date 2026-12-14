"""LBNL benchmark control scoring (#1993): onset, fault-type mapping, fault-free control, same-window deltas.

Small synthetic masks only; no LBNL data.
"""

from __future__ import annotations

import pandas as pd
import pytest

from pathlib import Path

from open_fdd.ml import lbnl, lbnl_control as ctl, lbnl_parity
from open_fdd.ml.baseline import ahu_rule_ids

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "lbnl_sdahu"
NORMAL_CSV = FIXTURE / "AHU_annual_2018-07-03_10.csv"

STEP_H = 5 / 60
IDX = pd.date_range("2018-01-01 00:00", periods=288 * 4, freq="5min", tz="UTC")  # 4 days


def _mask(*spans):
    s = pd.Series(False, index=IDX)
    for a, b in spans:
        s.loc[a:b] = True
    return s


def _on(first_hour):
    """Unit off until ``first_hour`` of day 1, then on every day 06:00-22:00."""
    s = pd.Series(False, index=IDX)
    for d in range(4):
        day = IDX[0] + pd.Timedelta(days=d)
        start = max(day + pd.Timedelta(hours=6), IDX[0] + pd.Timedelta(hours=first_hour))
        s.loc[start:day + pd.Timedelta(hours=22)] = True
    return s


def test_run_starts_and_min_samples():
    m = _mask(("2018-01-01 06:00", "2018-01-01 06:10"), ("2018-01-01 09:00", "2018-01-01 11:00"))
    assert [t.hour for t in ctl.run_starts(m)] == [6, 9]
    assert [t.hour for t in ctl.run_starts(m, min_samples=12)] == [9]
    assert ctl.run_starts(pd.Series(False, index=IDX)) == []


def test_effective_onset_is_first_running_sample_not_first_row():
    on = _on(first_hour=0)
    assert ctl.effective_onset(on) == pd.Timestamp("2018-01-01 06:00", tz="UTC")  # first row is 00:00, unit off
    assert ctl.effective_onset(pd.Series(False, index=IDX)) is None
    frame = pd.DataFrame({"supply_fan_operating_status": [0.0, 0.0, 1.0], "supply_fan_command": [0.0, 0.7, 0.0]},
                         index=IDX[:3])
    assert ctl.running(frame).tolist() == [False, True, True]  # status or command


def _runs(fault_rule_hours, baseline_rule_hours):
    """Per file masks: ``{rule: ((start, end), ...)}``."""
    f = {r: _mask(*spans) for r, spans in fault_rule_hours.items()}
    b = {r: _mask(*spans) for r, spans in baseline_rule_hours.items()}
    return f, b


FAULT_RULES = {"TYPE-A": (("R-EXP", "R-EXP2"), "reason")}


def _analyze(f_runs, b_runs, **kw):
    return ctl.analyze({"base.csv": b_runs, "f.csv": f_runs}, {"base.csv": _on(0), "f.csv": _on(0)},
                       {"f.csv": "TYPE-A"}, FAULT_RULES, baseline="base.csv", step_hours=STEP_H, **kw)


def test_credit_needs_an_expected_rule_with_a_delta_over_the_baseline():
    # R-EXP: 30 h in the faulted file from day 2 08:00, none in the baseline; R-OTHER (not expected) fires too.
    f, b = _runs({"R-EXP": [("2018-01-02 08:00", "2018-01-03 14:00")], "R-OTHER": [("2018-01-02 08:00", "2018-01-03 14:00")]}, {})
    res = _analyze(f, b, min_delta_hours=20.0)  # 22 h fall in the running window
    fr = res["files"][0]
    assert fr["detected_expected"] and fr["credited_rules"] == ["R-EXP"]
    assert fr["detected_any_rule"]
    rows = {r["rule"]: r for r in fr["rules"]}
    assert rows["R-EXP"]["delta_hours"] == pytest.approx(rows["R-EXP"]["hours"]) and rows["R-EXP"]["credited"]
    assert not rows["R-OTHER"]["credited"]  # not mapped to this fault
    # proxy precision: credited hours / all alert hours = half (the other rule alerts the same hours)
    assert fr["proxy_precision"] == pytest.approx(0.5, abs=0.01)
    assert fr["proxy_far"] == pytest.approx(0.5, abs=0.01)


def test_baseline_firing_at_the_same_rate_is_not_credited():
    span = [("2018-01-02 08:00", "2018-01-03 14:00")]
    res = _analyze(*_runs({"R-EXP": span}, {"R-EXP": span}))
    fr = res["files"][0]
    assert not fr["detected_expected"] and fr["ttd_h"] is None
    row = fr["rules"][0]
    assert row["delta_hours"] == 0.0 and row["attributable_hours"] == 0.0
    assert fr["detected_any_rule"]  # the weak number still says yes
    assert fr["proxy_precision"] == 0.0


def test_delta_below_the_minimum_is_not_credited():
    res = _analyze(*_runs({"R-EXP": [("2018-01-02 08:00", "2018-01-02 18:00")]}, {}), min_delta_hours=24.0)
    assert not res["files"][0]["detected_expected"]
    res = _analyze(*_runs({"R-EXP": [("2018-01-02 08:00", "2018-01-02 18:00")]}, {}), min_delta_hours=5.0)
    assert res["files"][0]["detected_expected"]


def test_ttd_counts_from_the_first_running_sample_not_the_first_row():
    # first row 00:00 on day 1; the unit starts 06:00 day 1; the rule alarms 09:00 day 1, 3 h after the onset
    f, b = _runs({"R-EXP": [("2018-01-01 09:00", "2018-01-01 21:00"), ("2018-01-02 07:00", "2018-01-02 21:00")]}, {})
    fr = _analyze(f, b, min_delta_hours=1.0)["files"][0]
    assert fr["onset_raw"].startswith("2018-01-01T00:00") and fr["onset"].startswith("2018-01-01T06:00")
    assert fr["ttd_h"] == pytest.approx(3.0)  # not 9 h from the first row


def test_baseline_alarm_samples_are_not_attributable_so_ttd_skips_them():
    # the baseline alarms day 1 09:00-12:00; the faulted file alarms 09:00-12:00 (same) and again day 2 07:00-21:00
    f, b = _runs({"R-EXP": [("2018-01-01 09:00", "2018-01-01 12:00"), ("2018-01-02 07:00", "2018-01-02 21:00")]},
                 {"R-EXP": [("2018-01-01 09:00", "2018-01-01 12:00")]})
    fr = _analyze(f, b, min_delta_hours=5.0)["files"][0]
    assert fr["ttd_h"] == pytest.approx(25.0)  # day 2 07:00 minus day 1 06:00


def test_only_samples_where_both_units_run_are_compared():
    on_f, on_b = _on(0), _on(0).copy()
    on_b.loc["2018-01-02 08:00":"2018-01-02 18:00"] = False  # the baseline unit is off then
    f = {"R-EXP": _mask(("2018-01-02 08:00", "2018-01-02 18:00"))}
    res = ctl.analyze({"base.csv": {}, "f.csv": f}, {"base.csv": on_b, "f.csv": on_f}, {"f.csv": "TYPE-A"}, FAULT_RULES,
                      baseline="base.csv", step_hours=STEP_H, min_delta_hours=1.0)
    fr = res["files"][0]
    assert fr["rules"][0]["hours"] == 0.0 and not fr["detected_expected"]


def test_pooled_proxy_far_per_rule():
    span = [("2018-01-02 08:00", "2018-01-03 14:00")]
    res = _analyze(*_runs({"R-EXP": span, "R-OTHER": span}, {}), min_delta_hours=20.0)
    far = {r["rule"]: r["proxy_far"] for r in res["by_rule"]}
    assert far["R-EXP"] == 0.0 and far["R-OTHER"] == 1.0


def test_baseline_table_hours_episodes_and_off_schedule():
    m = _mask(("2018-01-01 08:00", "2018-01-01 10:55"), ("2018-01-02 02:00", "2018-01-02 03:55"))
    occupied = _on(0)
    rows = ctl.baseline_table({"R-A": m}, {"R-A": "FAULT", "R-B": "PASS", "R-C": "SKIPPED_MISSING_ROLES"}, _on(0), STEP_H, occupied)
    by = {r["rule"]: r for r in rows}
    assert by["R-A"]["hours"] == pytest.approx(5.0) and by["R-A"]["episodes"] == 2
    assert by["R-A"]["off_schedule_hours"] == pytest.approx(2.0)  # the second run is at night
    assert by["R-B"]["hours"] == 0 and by["R-C"]["status"].startswith("SKIPPED")
    assert rows[0]["rule"] == "R-A"
    md = ctl.baseline_markdown(rows)
    assert "R-A" in md and "skipped for missing roles" in md


def test_fault_table_markdown():
    f, b = _runs({"R-EXP": [("2018-01-02 08:00", "2018-01-03 14:00")]}, {})
    md = ctl.fault_table_markdown(_analyze(f, b, min_delta_hours=20.0))
    assert "| f.csv | TYPE-A | yes | yes |" in md and "R-EXP" in md


# ------------------------------------------------------------------------------------------------ fault-type map
def test_every_lbnl_fault_type_has_expected_rules_that_exist():
    ahu = set(ahu_rule_ids())
    types = {f.fault for f in lbnl.SDAHU_SUBSET if f.fault != "none"}
    assert types == set(lbnl.FAULT_RULES)
    for fault, (rules, reason) in lbnl.FAULT_RULES.items():
        assert rules and len(set(rules)) == len(rules), fault
        assert set(rules) <= ahu, (fault, set(rules) - ahu)
        assert len(reason) > 40


# ------------------------------------------------------------------------------------------------ role profiles
def _raw():
    idx = pd.date_range("2018-01-02 06:00", periods=4, freq="5min")
    return pd.DataFrame({"SA_TEMP": [64.4] * 4, "MA_TEMP": [68.0] * 4, "SF_CS": [0.5, 0.6, 0.7, 0.8], "SF_SPD_DM": [1.0] * 4,
                         "OA_DMPR": [0.1] * 4, "OA_DMPR_DM": [0.2] * 4, "CHWC_VLV": [0.5] * 4, "CHWC_VLV_DM": [0.0] * 4,
                         "SYS_CTL": [1.0] * 4}, index=idx)


def test_basic_profile_is_unchanged():
    out = lbnl.to_roles(_raw())
    assert out["supply_fan_speed_command"].tolist() == [100.0] * 4  # the 0/1 demand, as published
    assert "cooling_coil_inlet_air_temperature" not in out and "cooling_valve_position" not in out


def test_rules_profile_fan_speed_coil_temperatures_and_feedback():
    out = lbnl.to_roles(_raw(), profile="rules")
    assert out["supply_fan_speed_command"].tolist() == pytest.approx([50.0, 60.0, 70.0, 80.0])
    assert out["cooling_coil_inlet_air_temperature"].tolist() == out["mixed_air_temperature"].tolist()
    assert out["cooling_coil_outlet_air_temperature"].tolist() == out["discharge_air_temperature"].tolist()
    assert out["outdoor_air_intake_damper_position"].tolist() == pytest.approx([10.0] * 4)  # feedback, percent
    assert out["outdoor_air_intake_damper_position_command"].tolist() == pytest.approx([20.0] * 4)  # command column
    assert out["cooling_valve_position"].tolist() == pytest.approx([50.0] * 4)
    assert out["discharge_air_temperature"].iloc[0] == pytest.approx(18.0)  # 64.4 F
    assert out.attrs["role_units"]["mixed_air_temperature"] == "°C"  # the pandas sweeps need declared units
    assert lbnl.to_roles(_raw()).attrs["role_units"] == {}
    with pytest.raises(ValueError):
        lbnl.to_roles(_raw(), profile="nope")


# ------------------------------------------------------------------------------------------------ benchmark guards
def test_benchmark_needs_the_fault_free_file_and_the_cache(tmp_path):
    from open_fdd.ml.scorecard import lbnl_benchmark

    only_faults = [f for f in lbnl.SDAHU_SUBSET if f.fault != "none"]
    with pytest.raises(ValueError, match="fault-free"):
        lbnl_benchmark(tmp_path, files=only_faults)
    with pytest.raises(FileNotFoundError):
        lbnl_benchmark(tmp_path)


# ------------------------------------------------------------------------------------------------ parity helpers
def test_with_run_proof_prefers_status_then_command():
    idx = IDX[:3]
    frame = pd.DataFrame({"supply_fan_operating_status": [1.0, None, 0.0], "supply_fan_command": [0.0, 0.8, 0.0]}, index=idx)
    out = lbnl_parity.with_run_proof(frame)
    assert out["operating_status"].tolist() == [1.0, 0.8, 0.0]
    assert "operating_status" not in lbnl_parity.with_run_proof(pd.DataFrame({"x": [1.0]}, index=idx[:1]))


def test_dataset_from_frames_rows_and_series():
    frame = pd.DataFrame({"discharge_air_temperature": [12.0, None], "supply_fan_command": [1.0, 1.0]}, index=IDX[:2])
    ds = lbnl_parity.dataset_from_frames({"AHU-X": lbnl_parity.with_run_proof(frame)})
    assert len(ds.history) == 2 and ds.history[0]["equipment_id"] == "AHU-X"
    assert ds.history[1].get("discharge_air_temperature") is None
    assert {s["role"] for s in ds.series} == {"discharge_air_temperature"}
    assert ds.history[1]["ts"] - ds.history[0]["ts"] == 300_000


def test_dataset_from_frames_local_oat_weather_labeled():
    frame = pd.DataFrame({"outdoor_air_intake_temperature": [5.0, 6.0], "supply_fan_command": [1.0, 1.0]}, index=IDX[:2])
    ds = lbnl_parity.dataset_from_frames({"AHU-X": lbnl_parity.with_run_proof(frame)})
    assert len(ds.weather) == 2
    assert ds.meta.get("lbnl", {}).get("weather") == lbnl.LOCAL_OAT_AS_WEATHER_LABEL
    assert "weather_service_air_temperature" in ds.weather[0]


def test_local_oat_weather_enables_web_weather_rules_on_fixture():
    from open_fdd.ml.baseline import run_rule_pack

    frame = lbnl.load_sdahu_csv(NORMAL_CSV, profile="rules")
    wx = lbnl.local_oat_weather_frame(frame)
    assert wx is not None and wx.attrs["source"] == lbnl.LOCAL_OAT_AS_WEATHER_LABEL
    without = run_rule_pack(frame)
    with_wx = run_rule_pack(frame, weather=wx)
    assert without.status.get("MECH-OAT-1", "").startswith("SKIPPED")
    assert with_wx.status.get("MECH-OAT-1") in {"PASS", "FAULT"}
    assert "web-outside-air-temp" not in with_wx.status.get("OAT-METEO", "")


def test_cli_skip_sweeps_drops_the_four_slow_sweeps(monkeypatch, tmp_path, capsys):
    import argparse

    from open_fdd.ml import scorecard

    seen = {}

    def fake(cache, rules=None, **kw):
        seen["rules"] = rules
        raise FileNotFoundError("no cache in this test")

    monkeypatch.setattr(scorecard, "lbnl_benchmark", fake)
    p = argparse.ArgumentParser()
    scorecard.add_arguments(p)
    for flag in ([], ["--skip-sweeps"]):
        assert scorecard.run_cli(p.parse_args(["--benchmark", "lbnl", *flag])) == 0
        if flag:
            assert not {"SV-RANGE", "SV-FLATLINE", "SV-SPIKE", "SV-STALE"} & set(seen["rules"]) and "SV-RATE" in seen["rules"]
        else:
            assert seen["rules"] is None


# ------------------------------------------------------------------------------------------------ #2009 follow-ups
def test_running_uses_the_shared_fan_on_threshold():
    assert ctl.FAN_ON_MIN == 0.05
    frame = pd.DataFrame({"supply_fan_operating_status": [0.04, 0.06, 0.0, 0.0],
                          "supply_fan_command": [0.0, 0.0, 0.04, 0.3]}, index=IDX[:4])
    assert ctl.running(frame).tolist() == [False, True, False, True]   # 0.3 would not have run at the old 0.5


SPAN2 = [("2018-01-02 08:00", "2018-01-03 14:00")]


def test_strong_tier_sits_beside_the_floor_and_both_are_reported():
    res = _analyze(*_runs({"R-EXP": SPAN2}, {}), min_delta_hours=20.0)
    fr, s = res["files"][0], res["summary"]
    assert fr["detected_expected"] and fr["detected_strong"] and fr["strong_rules"] == ["R-EXP"]
    assert (s["floor"], s["strong"], s["faults"]) == (1, 1, 1)
    assert res["params"]["ttd_budget_hours"] == 72.0 and res["params"]["min_ratio"] == 2.0
    # a TTD budget the first attributable run misses: floor yes, strong no (first run is ~26 h after the onset)
    late = _analyze(*_runs({"R-EXP": SPAN2}, {}), min_delta_hours=20.0, ttd_budget_hours=10.0)["files"][0]
    assert late["detected_expected"] and not late["detected_strong"]
    assert next(r for r in late["rules"] if r["rule"] == "R-EXP")["strong"] is False


def test_strong_needs_a_delta_share_or_a_ratio():
    # faulted 30 h, fault-free 20 h on the same days: delta 10 h (share ~0.16 of 64 common h), ratio 1.5
    f = {"R-EXP": [("2018-01-02 08:00", "2018-01-02 22:00"), ("2018-01-03 06:00", "2018-01-03 22:00")]}
    b = {"R-EXP": [("2018-01-02 08:00", "2018-01-02 17:55"), ("2018-01-03 08:00", "2018-01-03 17:55")]}
    base = dict(min_delta_hours=5.0, ttd_budget_hours=100.0)
    weak = _analyze(*_runs(f, b), min_delta_share=0.5, min_ratio=2.0, **base)["files"][0]
    assert weak["detected_expected"] and not weak["detected_strong"]
    by_share = _analyze(*_runs(f, b), min_delta_share=0.1, min_ratio=2.0, **base)["files"][0]
    assert by_share["detected_strong"]
    by_ratio = _analyze(*_runs(f, b), min_delta_share=0.5, min_ratio=1.4, **base)["files"][0]
    assert by_ratio["detected_strong"]
    # not credited (a rule not mapped to the fault) is never strong
    other = _analyze(*_runs({"R-OTHER": SPAN2}, {}), min_delta_hours=20.0)["files"][0]
    assert not other["detected_strong"] and not other["detected_expected"]


def test_episode_weighted_proxy_precision_next_to_the_hour_weighted_one():
    # R-EXP: a run on each of two days (the unit is off at night; credited). R-OTHER: three 1 h runs (below the delta floor, so no collateral either)
    other = [("2018-01-02 07:00", "2018-01-02 07:55"), ("2018-01-02 10:00", "2018-01-02 10:55"),
             ("2018-01-02 13:00", "2018-01-02 13:55")]
    res = _analyze(*_runs({"R-EXP": [("2018-01-02 08:00", "2018-01-03 14:00")], "R-OTHER": other}, {}), min_delta_hours=20.0)
    fr = res["files"][0]
    assert fr["alert_episodes"] == 5 and fr["credited_episodes"] == 2 and fr["proxy_precision_episodes"] == 0.4
    assert fr["proxy_precision"] > 0.8                      # by hours the same file reads high
    assert res["summary"]["proxy_precision_episodes"] == 0.4
    assert fr["collateral_rules"] == []
    md = ctl.fault_table_markdown(res)
    assert "Proxy precision (episodes)" in md and "40.0 %" in md and "Detected: floor 1/1" in md


def test_secondary_effects_are_collateral_not_credit():
    res = _analyze(*_runs({"R-EXP": SPAN2, "R-OTHER": SPAN2}, {}), min_delta_hours=20.0)
    fr = res["files"][0]
    rows = {r["rule"]: r for r in fr["rules"]}
    assert fr["credited_rules"] == ["R-EXP"] and fr["collateral_rules"] == ["R-OTHER"]
    assert rows["R-OTHER"]["collateral"] and not rows["R-OTHER"]["credited"] and not rows["R-OTHER"]["strong"]
    assert not rows["R-EXP"]["collateral"]
    assert fr["collateral_hours"] == rows["R-OTHER"]["attributable_hours"] > 0
    assert fr["proxy_precision"] == pytest.approx(0.5, abs=0.01)    # collateral hours earn no credit
    assert res["summary"]["collateral_files"] == 1
    assert "R-OTHER" in ctl.fault_table_markdown(res).splitlines()[2]
    # an unexpected rule below the delta floor is neither
    low = _analyze(*_runs({"R-EXP": SPAN2, "R-OTHER": [("2018-01-02 08:00", "2018-01-02 10:00")]}, {}), min_delta_hours=20.0)
    assert low["files"][0]["collateral_rules"] == []


# ------------------------------------------------------------------------------------------------ declared static units
def test_static_units_are_declared_per_file():
    assert lbnl.static_units("AHU_annual.csv") == {"SA_SP": "Pa", "SA_SPSPT": "inH2O"}
    assert lbnl.static_units("C:/x/coi_stuck_050_annual.csv") == {"SA_SP": "inH2O", "SA_SPSPT": "Pa"}
    assert lbnl.static_units("something_else.csv") == {} and lbnl.static_units(None) == {}
    s = pd.Series([60.0, 62.0])   # a magnitude guess would say Pa; the declaration says inches of water
    assert lbnl.static_to_pa(s, unit="inH2O").round(0).tolist() == [14945.0, 15444.0]
    assert lbnl.static_to_pa(s).tolist() == [60.0, 62.0]
    assert lbnl.static_to_pa(pd.Series([-1.6]), setpoint=True, unit="inH2O").round(1).tolist() == [398.5]
    with pytest.raises(ValueError, match="unit"):
        lbnl.static_to_pa(s, unit="psi")


def _static_raw():
    idx = pd.date_range("2018-01-02 06:00", periods=3, freq="5min")
    return pd.DataFrame({"SA_SP": [60.0, 60.0, 60.0], "SA_SPSPT": [-400.25] * 3, "SA_TEMP": [64.4] * 3}, index=idx)


def test_rules_profile_uses_declared_static_units_and_basic_keeps_the_guess():
    raw = _static_raw()
    faulted = lbnl.to_roles(raw, profile="rules", source="coi_stuck_050_annual.csv")   # SA_SP declared in inH2O
    assert faulted["discharge_air_static_pressure"].iloc[0] == pytest.approx(60.0 * lbnl.INH2O_TO_PA)
    assert faulted["discharge_air_static_pressure_setpoint"].iloc[0] == pytest.approx(400.25)
    free = lbnl.to_roles(pd.DataFrame({"SA_SP": [10.0] * 3, "SA_SPSPT": [1.607] * 3}, index=raw.index), profile="rules",
                         source="AHU_annual.csv")   # SA_SP declared in Pa
    assert free["discharge_air_static_pressure"].iloc[0] == 10.0
    assert free["discharge_air_static_pressure_setpoint"].iloc[0] == pytest.approx(1.607 * lbnl.INH2O_TO_PA)
    # unknown source in "rules", and the "basic" profile whatever the source: the magnitude guess (the published table)
    assert lbnl.to_roles(raw, profile="rules")["discharge_air_static_pressure"].iloc[0] == 60.0
    assert lbnl.to_roles(raw, profile="basic", source="coi_stuck_050_annual.csv")["discharge_air_static_pressure"].iloc[0] == 60.0


def test_load_sdahu_csv_passes_the_file_name(tmp_path):
    raw = _static_raw()
    raw.index.name = "Datetime"
    path = tmp_path / "coi_stuck_050_annual.csv"
    raw.reset_index().to_csv(path, index=False)
    out = lbnl.load_sdahu_csv(path, profile="rules")
    assert out["discharge_air_static_pressure"].iloc[0] == pytest.approx(60.0 * lbnl.INH2O_TO_PA)
    assert lbnl.load_sdahu_csv(path)["discharge_air_static_pressure"].iloc[0] == 60.0
