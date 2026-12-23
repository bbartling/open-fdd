"""Sensor-sweep aggregation: unassessed / missing run proof stay None, not 0 h (#2124)."""
from __future__ import annotations

from open_fdd.parity import generate
from open_fdd.parity.pandas_ref import equip_frame, pandas_rule_result, reference, weather_frame

GATED_SWEEPS = ("SV-RANGE", "SV-FLATLINE", "SV-SPIKE", "SV-RATE")


def test_gated_sweep_missing_run_proof_is_none_not_zero():
    ds = generate(0, 4, 1, "basic")
    no_proof = ds.equipment[3]["equipment_id"]
    ref = reference(ds, rules=GATED_SWEEPS)
    for rule in GATED_SWEEPS:
        item = ref[rule][no_proof]
        assert item["status"] == "SKIPPED_NO_RUN_PROOF", (rule, item)
        assert item["pandas"] is None, (rule, item)
        assert "pandas_sensor_fault_hours" not in item


def test_sv_stale_without_run_proof_is_still_assessed():
    ds = generate(0, 4, 1, "basic")
    no_proof = ds.equipment[3]["equipment_id"]
    item = reference(ds, rules=["SV-STALE"])["SV-STALE"][no_proof]
    assert item["status"] in ("PASS", "FAULT")
    assert item["pandas"] is not None


def test_pandas_rule_result_skip_hours_stay_none_after_aggregation():
    ds = generate(0, 4, 1, "basic")
    no_proof = ds.equipment[3]["equipment_id"]
    df = equip_frame(ds, no_proof)
    wx = weather_frame(ds)
    hours, status, res = pandas_rule_result("SV-RANGE", df, wx, float(ds.step_seconds))
    assert status == "SKIPPED_NO_RUN_PROOF"
    assert hours is None
    assert res is not None and res.fault_hours is None
