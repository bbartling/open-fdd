"""Outdoor air from the weather table: when is it recent enough to assess an equipment without its own sensor?"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from adapters import DuckDBAdapter, PostgresAdapter, postgres_configured
from open_fdd.parity import generate
from open_fdd.parity.datafusion_adapter import DataFusionAdapter

PACK = json.loads((Path(__file__).resolve().parents[2] / "open_fdd/data/pack-postgres.json").read_text(encoding="utf-8"))
BOUND_S = 1500
ENGINES = {"duckdb": DuckDBAdapter, "postgres": PostgresAdapter, "datafusion": DataFusionAdapter}


@pytest.fixture(params=sorted(ENGINES))
def engine(request):
    if request.param == "postgres" and not postgres_configured():
        pytest.skip("needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
    if request.param == "datafusion":
        pytest.importorskip("datafusion")
    adapter = ENGINES[request.param]()
    yield adapter
    adapter.close()


@pytest.mark.parametrize(
    ("age_s", "value", "assessed"),
    [
        (60, 5.0, True),
        (0, 5.0, True),
        (BOUND_S, 5.0, True),
        (BOUND_S + 1, 5.0, False),
        (-60, 5.0, False),
        (60, None, False),
    ],
)
def test_one_weather_row_against_one_history_row(engine, age_s, value, assessed):
    """``age_s`` is how much older the weather row is than the only history row. AHU-2 has its own outdoor sensor."""
    ds = generate(0, 2, 1, "basic")
    first = ds.history[0]["ts"]
    ds.history[:] = [r for r in ds.history if r["ts"] == first]
    for row in ds.history:
        own = 5.0 if row["equipment_id"] == "AHU-2" else None
        row.update(outdoor_air_intake_temperature=own, weather_service_air_temperature=None)
    ds.weather[:] = [
        {
            "ts": first - age_s * 1000,
            "weather_service_air_temperature": value,
            "outdoor_air_intake_temperature": None,
            "weather_service_air_dew_point_temperature": None,
        }
    ]
    engine.load(ds)
    rows = {r["equipment_id"]: r for r in engine.run(["WX-1"])["WX-1"]}
    assert (rows["AHU-1"]["fault_hours"] is not None) is assessed
    assert rows["AHU-2"]["fault_hours"] is not None


def test_no_rule_compares_every_weather_row_with_every_history_row():
    """That shape took DuckDB two minutes on a week of data for 16 rules."""
    for rule_id, rule in PACK["rules"].items():
        assert not re.search(r"EXISTS\s*\(\s*SELECT 1 FROM (weather|history)", rule["sql"]), rule_id
