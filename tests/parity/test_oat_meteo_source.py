"""#1936: OAT-METEO compares the BAS outdoor-air temperature with one web OAT per sample: the equipment's own
weather_service_air_temperature, else the site weather as-of value, in SQL and in pandas.

Two failures before the fix: the SQL pooled every equipment's web column into one value per timestamp (so a unit with no web
column of its own was compared with another unit's), and pandas used the site weather alone whenever it had any, ignoring
the equipment's own column.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4          # well past the 15 min confirm time
SITE = 10.0        # site weather (C); the BAS reads 10.5, so it agrees with the site weather
OWN = 20.0         # the second unit's own web column (C): 9.5 K from the BAS, a fault against it


def _dataset(own_a, own_b, site=SITE):
    """Two units, BAS 10.5 C everywhere, site weather 10 C. ``own_a`` / ``own_b``: each unit's own web column (None = absent)."""
    ds = generate(0, 2, 1, "basic")
    ids = [e["equipment_id"] for e in ds.equipment[:2]]
    n = HOURS * 3600 // ds.step_seconds
    rows = []
    for eid, own in zip(ids, (own_a, own_b)):
        for r in [dict(r) for r in ds.history if r["equipment_id"] == eid][:n]:
            r.update(outdoor_air_intake_temperature=10.5, weather_service_air_temperature=own)
            rows.append(r)
    weather = [{**w, "weather_service_air_temperature": site} for w in ds.weather]
    cols = list(ds.history_columns)
    if "weather_service_air_temperature" not in {c["name"] for c in cols}:
        cols.append({"name": "weather_service_air_temperature", "type": "double precision", "unit": "DEG_C"})
    return dataclasses.replace(ds, history=rows, weather=weather, equipment=ds.equipment[:2], history_columns=cols), ids


def _hours(own_a, own_b, site=SITE):
    ds, ids = _dataset(own_a, own_b, site)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["OAT-METEO"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = {r["equipment_id"]: float(r["fault_hours"] or 0.0) for r in rows["OAT-METEO"]}
    pandas = reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"]
    return [(sql[e], float(pandas[e]["pandas"] or 0.0)) for e in ids]


def test_a_units_missing_web_column_is_not_filled_from_another_unit():
    # A has no web column: it compares with the site weather (agrees, no fault). B's own 20 C column must not reach A.
    (sql_a, pandas_a), (sql_b, pandas_b) = _hours(None, OWN)
    assert sql_a == 0.0 and pandas_a == 0.0
    assert sql_b > 3.0 and pandas_b == pytest.approx(sql_b, abs=0.02)


def test_the_equipment_web_column_wins_over_the_site_weather():
    # B's own column (20 C) disagrees with the BAS although the site weather agrees: B faults in both engines.
    (_, _), (sql_b, pandas_b) = _hours(None, OWN)
    assert sql_b > 3.0 and pandas_b == pytest.approx(sql_b, abs=0.02)


def test_an_own_column_that_agrees_keeps_the_unit_clear_whatever_the_site_weather_says():
    # site weather 20 C faults a unit that has no web column (A); B's own 10.5 C column agrees with the BAS: B is clear.
    (sql_a, pandas_a), (sql_b, pandas_b) = _hours(None, 10.5, site=OWN)
    assert sql_a > 3.0 and pandas_a == pytest.approx(sql_a, abs=0.02)
    assert sql_b == 0.0 and pandas_b == 0.0
