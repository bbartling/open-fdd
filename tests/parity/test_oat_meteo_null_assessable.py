"""NULL BAS OAT samples stay on the timeline as not-assessable and break confirm streaks (Grok / release behavior)."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4
WEB = 18.0
SPIKE = 40.0


def _alternating_null_dataset():
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    n = HOURS * 3600 // ds.step_seconds
    rows = []
    for i, r in enumerate(dict(x) for x in ds.history if x["equipment_id"] == eid):
        if i >= n:
            break
        row = dict(r)
        row["outdoor_air_intake_temperature"] = SPIKE if i % 4 < 2 else None   # every second sample missing would be a slower poll: carried
        row["weather_service_air_temperature"] = WEB
        rows.append(row)
    weather = [{**w, "weather_service_air_temperature": WEB} for w in ds.weather]
    return dataclasses.replace(ds, history=rows, weather=weather, equipment=ds.equipment[:1])


def test_oat_alternating_null_is_not_assessable_sql_matches_pandas():
    """One unshared AHU: 40 °C with two samples missing after every two must not accumulate confirmed fault hours."""
    ds = _alternating_null_dataset()
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_h = float(ad.run(["OAT-METEO"])["OAT-METEO"][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(reference(ds, ["OAT-METEO"], params={"require_run_proof": 0})["OAT-METEO"][ds.equipment[0]["equipment_id"]]["pandas"] or 0.0)
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == pytest.approx(0.0, abs=0.02)
