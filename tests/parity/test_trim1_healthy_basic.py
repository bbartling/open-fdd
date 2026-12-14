"""#1989: the healthy basic duct-static loop trims with the request sum, so TRIM-1 stays quiet."""
from __future__ import annotations

import pytest

pytest.importorskip("duckdb")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402


@pytest.mark.parametrize("equips,days", [(8, 7), (4, 3)])
def test_trim1_is_quiet_on_healthy_basic(equips, days):
    ds = generate(0, equips, days, "basic")
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["TRIM-1"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    ref = reference(ds, ["TRIM-1"])
    for equip in ds.equipment:
        eid = equip["equipment_id"]
        if equip.get("kind") != "ahu":
            continue
        sql_h = float(next(r["fault_hours"] or 0.0 for r in rows["TRIM-1"] if r["equipment_id"] == eid))
        pandas_h = float(ref["TRIM-1"][eid]["pandas"] or 0.0)
        assert sql_h == pytest.approx(pandas_h, abs=0.02)
        assert sql_h == pytest.approx(0.0, abs=0.02), f"{eid}: {sql_h} h TRIM-1 on healthy basic"
