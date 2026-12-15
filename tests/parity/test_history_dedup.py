"""Shared scratch history de-duplication at load (#1904)."""
from __future__ import annotations

from open_fdd.parity import generate
from open_fdd.parity.duckdb_adapter import DuckDBAdapter
from open_fdd.parity.history_dedup import dedup_select_sql
from open_fdd.parity.pandas_ref import equip_frame, pandas_rule_result, weather_frame
from tests.parity.adapters import PACK_PG_PATH
import json


def test_dedup_select_collapses_exact_duplicate_rows():
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))
    cols = pack["contract"]["history"]
    sql = dedup_select_sql(cols)
    assert "GROUP BY" in sql and 'MAX("zone_air_temperature")' in sql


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
