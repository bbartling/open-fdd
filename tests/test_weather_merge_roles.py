"""#1950 / #1952: the pandas weather merge.

#1950: OAT-METEO read the unfilled own web OAT and the site weather from ``DataFrame.attrs``, which a copy / concat / merge drops.
Without them pandas fell back to the column already filled with the fixed 1500 s bound and ignored a tuned
``web_cadence_seconds`` / ``web_asof_margin_seconds``. They are explicit columns now.

#1952: ``merge_weather`` filled every column whose name starts with ``weather_service_``. The weather roles come from the roles
contract (``haystack.binding_scope == "weather"``) now. Dry-bulb picks the source per sample; every other weather role on that
sample comes from the same equipment or site row (no mixed own dry-bulb with site dew point).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from open_fdd.rules import runner
from open_fdd.rules.cookbook_catalog import oat_vs_meteo
from open_fdd.rules.runner import merge_weather

ROOT = Path(__file__).resolve().parents[1]
T0 = pd.Timestamp("2026-05-04", tz="UTC")
TEMP = "weather_service_air_temperature"
DEW = "weather_service_air_dew_point_temperature"


def _equipment(n=36, own=None):
    idx = pd.date_range(T0, periods=n, freq="5min")
    df = pd.DataFrame({"outdoor_air_intake_temperature": 10.0}, index=idx)
    if own is not None:
        df[TEMP] = own
    return df


def _site_hourly(n_hours=4, value=20.0):
    return pd.DataFrame({TEMP: value}, index=pd.date_range(T0, periods=n_hours, freq="1h"))


def _lose_attrs(df):
    """What a concat of two halves (and any merge) does to ``DataFrame.attrs``."""
    half = len(df) // 2
    out = pd.concat([df.iloc[:half], df.iloc[half:]])
    out.attrs = {}
    return out


def test_tuned_cadence_survives_a_frame_that_lost_its_attrs():
    merged = merge_weather(_equipment(), _site_hourly())
    d = _lose_attrs(merged)
    default = oat_vs_meteo(d, {}, 300.0)
    tuned = oat_vs_meteo(d, {"web_cadence_seconds": 3600.0, "web_asof_margin_seconds": 300.0}, 300.0)
    # hourly site readings, 25 min default bound: the default leaves the samples 25..60 min after a reading unassessed; a 1 h cadence
    # + 5 min margin assesses every sample, and the site reading (20 C) is 10 K from the BAS (10 C)
    assert tuned.all()
    assert default.sum() < tuned.sum()
    # a tighter bound than the default assesses fewer samples
    assert oat_vs_meteo(d, {"web_cadence_seconds": 300.0, "web_asof_margin_seconds": 0.0}, 300.0).sum() < default.sum()


def test_the_inputs_are_columns_not_attrs():
    merged = merge_weather(_equipment(), _site_hourly())
    assert not any(k.startswith("web_oat") for k in merged.attrs)
    assert {runner.WEB_OAT_OWN_COL, runner.WEB_OAT_SITE_COL, runner.WEB_OAT_SITE_AGE_COL} <= set(merged.columns)


def test_the_own_web_oat_stays_unfilled_and_wins_after_a_copy():
    own = [10.0] + [np.nan] * 35   # the unit's own web OAT agrees with the BAS at the first sample only
    d = _lose_attrs(merge_weather(_equipment(own=own), _site_hourly()))
    got = oat_vs_meteo(d, {"web_cadence_seconds": 3600.0, "web_asof_margin_seconds": 300.0}, 300.0)
    assert not got.iloc[0]          # own 10 C against BAS 10 C, though the site reads 20 C
    assert got.iloc[1:].all()       # no own reading: the site reading, within the tuned bound


def test_weather_roles_come_from_the_roles_contract():
    doc = json.loads((ROOT / "roles" / "openfdd-roles.json").read_text(encoding="utf-8"))
    expected = {r["role"] for r in doc["roles"] if (r.get("haystack") or {}).get("binding_scope") == "weather"}
    assert expected and runner._weather_role_names() == expected


def test_a_non_weather_column_with_the_prefix_is_not_filled():
    eq = _equipment()
    eq["weather_service_not_a_role"] = [1.0] + [np.nan] * (len(eq) - 1)
    wx = _site_hourly()
    wx["weather_service_not_a_role"] = 99.0
    out = merge_weather(eq, wx)
    assert out["weather_service_not_a_role"].iloc[1:].isna().all()


def test_a_weather_role_without_the_prefix_is_filled(monkeypatch):
    monkeypatch.setattr(runner, "_weather_role_names", lambda: frozenset({TEMP, "outside_temp_sensor_x"}))
    eq = _equipment()
    eq["outside_temp_sensor_x"] = [1.0] + [np.nan] * (len(eq) - 1)
    wx = pd.DataFrame({TEMP: 20.0, "outside_temp_sensor_x": 99.0}, index=eq.index)
    out = merge_weather(eq, wx)
    assert out["outside_temp_sensor_x"].iloc[1:].eq(99.0).all()


def test_dew_point_follows_the_same_weather_source_as_dry_bulb():
    # The unit's own web reading has a temperature but no dew point. The site has both. #1952: the sample keeps the equipment row only;
    # dew point is not back-filled from the site while dry-bulb came from the unit.
    eq = _equipment(own=25.0)
    wx = _site_hourly()
    wx[DEW] = 5.0
    out = merge_weather(eq, wx)
    assert out[TEMP].eq(25.0).all()
    assert out[DEW].isna().all()


def test_site_weather_fills_every_role_on_samples_without_own_dry_bulb():
    eq = _equipment(own=[25.0] + [float("nan")] * 35)
    wx = _site_hourly()
    wx[DEW] = 5.0
    out = merge_weather(eq, wx)
    assert out[TEMP].iloc[0] == 25.0
    assert pd.isna(out[DEW].iloc[0])
    # sample 1 has no own dry-bulb: both roles come from the site row as-of
    assert out[TEMP].iloc[1] == 20.0
    assert out[DEW].iloc[1] == 5.0
