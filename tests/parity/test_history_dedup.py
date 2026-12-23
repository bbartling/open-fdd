"""Shared scratch history de-duplication at load (#1904)."""
from __future__ import annotations

import pytest

from open_fdd.parity import generate
from open_fdd.parity.duckdb_adapter import DuckDBAdapter
from open_fdd.parity.history_dedup import dedup_select_sql, history_strip_invalid_utility_fields
from open_fdd.parity.pandas_ref import equip_frame, pandas_rule_result, weather_frame
from tests.parity.adapters import PACK_PG_PATH
import json


def test_strip_invalid_utility_fields_energy_first():
    rows = history_strip_invalid_utility_fields([
        {
            "equipment_id": "E1",
            "ts": 0,
            "zone_air_temperature": 21.0,
            "electric_energy": 100.0,
            "electric_power": float("inf"),
        },
        {
            "equipment_id": "E1",
            "ts": 1,
            "zone_air_temperature": 22.0,
            "electric_energy": float("nan"),
            "electric_power": 10.0,
        },
        {
            "equipment_id": "E1",
            "ts": 2,
            "zone_air_temperature": 23.0,
            "electric_power": float("inf"),
        },
    ])
    assert rows[0]["zone_air_temperature"] == 21.0
    assert rows[0]["electric_energy"] == 100.0
    assert rows[0]["electric_power"] == float("inf")
    assert rows[1]["zone_air_temperature"] == 22.0
    assert rows[1]["electric_energy"] is None and rows[1]["electric_power"] is None
    assert rows[2]["zone_air_temperature"] == 23.0
    assert rows[2].get("electric_energy") is None and rows[2]["electric_power"] is None


def test_dedup_select_collapses_exact_duplicate_rows():
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))
    cols = pack["contract"]["history"]
    sql = dedup_select_sql(cols)
    assert "GROUP BY" in sql and 'MAX("zone_air_temperature")' in sql


def test_duckdb_dedup_finite_energy_wins_over_inf_on_duplicate_timestamp():
    """MAX dedup after utility strip must match pandas keeping finite samples (#2124)."""
    from types import SimpleNamespace

    import pandas as pd

    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    ds = SimpleNamespace(
        history=[
            {"equipment_id": "E1", "ts": jan, "electric_energy": float("inf")},
            {"equipment_id": "E1", "ts": jan, "electric_energy": 10.0},
        ],
        history_columns=[{"name": "electric_energy", "type": "double"}],
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=[{"billing_period": "2026-01", "electric_energy": 0.0}],
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    from open_fdd.parity import Policy, compare
    from open_fdd.parity.metric_twins import util_monthly_twin
    from open_fdd.parity.pandas_ref import reference

    hist = [{"ts": jan, "electric_energy": float("inf")}, {"ts": jan, "electric_energy": 10.0}]
    hours, status = util_monthly_twin(hist, ds.utility_monthly, pct_err=10.0)
    assert status == "FAULT" and hours == 720.0
    duck = DuckDBAdapter(pack_path=PACK_PG_PATH)
    duck.load(ds)
    try:
        out = duck.run(["UTIL-MONTHLY"])["UTIL-MONTHLY"]
    finally:
        duck.close()
    ref = reference(ds, rules=["UTIL-MONTHLY"])
    v = compare({"UTIL-MONTHLY": out}, ref, Policy(require_all_twins=True))
    assert v.ok and float(out[0]["fault_hours"]) == 720.0


@pytest.mark.parametrize("bad_first", [True, False])
@pytest.mark.parametrize("util_kwh", [0.0, 10.0])
def test_postgres_dedup_finite_energy_wins_over_inf_on_duplicate_timestamp(bad_first, util_kwh):
    from tests.parity.adapters import PostgresAdapter, postgres_configured

    if not postgres_configured():
        pytest.skip("POSTGRES_TEST_URL + OPENFDD_PG_TEST_DISPOSABLE=1 required")
    import pandas as pd
    from open_fdd.parity import Policy, compare
    from open_fdd.parity.pandas_ref import reference
    from types import SimpleNamespace

    jan = int(pd.Timestamp("2026-01-15", tz="UTC").timestamp() * 1000)
    rows = [
        {"ts": jan, "electric_energy": float("inf")},
        {"ts": jan, "electric_energy": 10.0},
    ]
    hist = list(reversed(rows)) if bad_first else rows
    bill_kwh = util_kwh
    expect = 720.0 if util_kwh == 0.0 else 0.0
    ds = SimpleNamespace(
        history=[{**r, "equipment_id": "E1"} for r in hist],
        history_columns=[{"name": "electric_energy", "type": "double"}],
        weather=[],
        sensor_history=[],
        utility_interval=[],
        utility_monthly=[{"billing_period": "2026-01", "electric_energy": bill_kwh}],
        units={},
        equipment=[{"equipment_id": "E1"}],
        step_seconds=300,
        input_point=[],
        sweep_series=[],
    )
    pg = PostgresAdapter()
    pg.load(ds)
    try:
        out = pg.run(["UTIL-MONTHLY"])["UTIL-MONTHLY"]
    finally:
        pg.close()
    ref = reference(ds, rules=["UTIL-MONTHLY"])
    v = compare({"UTIL-MONTHLY": out}, ref, Policy(require_all_twins=True))
    assert v.ok and float(out[0]["fault_hours"]) == expect


def test_edge_duplicate_timestamps_match_pandas_vav7():
    ds = generate(0, 2, 3, "edge")
    assert len(ds.history) > len({(r["equipment_id"], r["ts"]) for r in ds.history})
    pandas_rows = sum(len(equip_frame(ds, e["equipment_id"])) for e in ds.equipment)

    duck = DuckDBAdapter(pack_path=PACK_PG_PATH)
    duck.load(ds)
    assert duck.sql("SELECT count(*) AS n FROM history")[0]["n"] == pandas_rows

    equip = ds.equipment[0]["equipment_id"]
    sql_hours, _, _ = pandas_rule_result(
        "VAV-7", equip_frame(ds, equip), weather_frame(ds), poll_seconds=float(ds.step_seconds)
    )
    out = duck.run(["VAV-7"])["VAV-7"]
    duck.close()
    sql_h = next(r["fault_hours"] for r in out if r["equipment_id"] == equip)
    assert abs((sql_h or 0) - (sql_hours or 0)) < 0.01
