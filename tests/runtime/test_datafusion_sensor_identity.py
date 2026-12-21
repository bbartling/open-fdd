"""Sensor and equipment identities on synthetic data without NF (#1835 Track B)."""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"


def test_sv_range_one_row_per_sensor_role():
    pytest.importorskip("datafusion")
    from open_fdd.parity import generate
    from open_fdd.runtime.datafusion.engine import DataFusionFddRuntime

    ds = generate(0, 2, 3, "basic")
    rt = DataFusionFddRuntime(pack_path=PACK)
    try:
        rt.load_dataset(ds)
        rows = rt.run_fdd(["SV-RANGE"])
    finally:
        rt.close()
    out = rows["SV-RANGE"]
    keys = {(r.get("equipment_id"), r.get("series_id"), r.get("sensor_role")) for r in out}
    assert len(keys) == len(out), "duplicate sensor identity rows"
    for r in out:
        assert r.get("equipment_id")
        assert r.get("sensor_role")
        assert r.get("series_id") is not None


def test_no_nf_dependency_synthetic_only():
    pytest.importorskip("datafusion")
    from open_fdd.parity import generate
    from open_fdd.runtime.datafusion.engine import DataFusionFddRuntime

    ds = generate(42, 2, 1, "basic")
    equip_ids = {r["equipment_id"] for r in ds.history}
    assert equip_ids and not any("@" in e or "." in e for e in equip_ids)
    rt = DataFusionFddRuntime(pack_path=PACK)
    try:
        rt.load_dataset(ds)
        rows = rt.run_fdd(["FC1"])
    finally:
        rt.close()
    assert rows["FC1"]
    assert {r["equipment_id"] for r in rows["FC1"]}.issubset({r["equipment_id"] for r in ds.history})
