"""#1998: RESET-1 does not accumulate fault hours when the SAT setpoint is constant (no reset).

A constant SAT SP while OAT varies is "no reset implemented", not a tracking fault. Once the SP has
moved by more than ``reset_err``, a later stuck SP that leaves the OA reset curve still faults.
SQL (DuckDB pack) == pandas on both cases. PostgreSQL runs the same pack when
``POSTGRES_TEST_URL`` and ``OPENFDD_PG_TEST_DISPOSABLE=1`` are set.
"""
from __future__ import annotations

import dataclasses
import math

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter, PostgresAdapter, postgres_configured  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

RULE = "RESET-1"
HOURS = 6
ERR = 1.666667
INTERCEPT = 11.111111
SLOPE = 0.25
OAT_REF = 18.333333
FAN = {
    "supply_fan_operating_status": 1.0,
    "supply_fan_command": 1.0,
    "operating_status": 1.0,
}


def _expected(oat: float) -> float:
    return INTERCEPT + SLOPE * (oat - OAT_REF)


def _frame(sp_values, oat_values):
    """One AHU, fan on, confirm well past 15 min; ``sp_values`` / ``oat_values`` are per sample."""
    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    step = ds.step_seconds
    n = HOURS * 3600 // step
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][:n]
    assert len(rows) == n and len(sp_values) == n and len(oat_values) == n
    for r, sp, oat in zip(rows, sp_values, oat_values):
        r.update(FAN, discharge_air_temperature_setpoint=sp, outdoor_air_intake_temperature=oat)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1]), eq


def _hours(ds, *, engine="duckdb"):
    if engine == "postgres":
        ad = PostgresAdapter()
    else:
        ad = DuckDBAdapter()
    ad.load(ds)
    try:
        out = ad.run([RULE])
    finally:
        ad.close()
    assert ad.stats.get("errors", {}) == {}, ad.stats.get("errors")
    sql = float(out[RULE][0]["fault_hours"] or 0.0)
    eq = ds.equipment[0]["equipment_id"]
    pandas_h = float(reference(ds, [RULE])[RULE][eq]["pandas"] or 0.0)
    return sql, pandas_h


def _oat_ramp(n: int, lo: float = 0.0, hi: float = 30.0):
    if n == 1:
        return [lo]
    return [lo + (hi - lo) * i / (n - 1) for i in range(n)]


def test_constant_sat_setpoint_is_not_a_tracking_fault():
    """LBNL-style: fixed SAT SP, OAT swings through the reset range → 0 h, SQL == pandas."""
    ds0 = generate(0, 1, 1, "basic")
    n = HOURS * 3600 // ds0.step_seconds
    oat = _oat_ramp(n, lo=-5.0, hi=35.0)
    # constant SP well off the OA curve at both ends (as on a fixed-SP AHU)
    sp = [12.9] * n
    assert abs(sp[0] - _expected(oat[0])) > ERR
    assert abs(sp[-1] - _expected(oat[-1])) > ERR
    ds, _ = _frame(sp, oat)
    sql, pandas_h = _hours(ds)
    assert sql == 0.0 and pandas_h == 0.0


def test_active_reset_that_sticks_still_faults():
    """SP tracks the OA curve for the first half, then sticks while OAT keeps moving → fault hours."""
    ds0 = generate(0, 1, 1, "basic")
    n = HOURS * 3600 // ds0.step_seconds
    oat = _oat_ramp(n, lo=-5.0, hi=35.0)
    mid = n // 2
    sp = [_expected(t) for t in oat[:mid]] + [_expected(oat[mid - 1])] * (n - mid)
    # after the stick, the end of the ramp is well off the curve
    assert abs(sp[-1] - _expected(oat[-1])) > ERR
    # expanding span exceeds reset_err once the tracking half has moved
    assert max(sp[:mid]) - min(sp[:mid]) > ERR
    ds, _ = _frame(sp, oat)
    sql, pandas_h = _hours(ds)
    assert sql > 0.0 and pandas_h > 0.0
    assert sql == pytest.approx(pandas_h, abs=0.02)
    # second half is 3 h; OAT must move by reset_err/slope before the stick is off-curve, then 15 min confirm
    assert sql >= 1.0


def test_tracking_reset_does_not_fault():
    """SP follows the OA curve for the whole window → 0 h (control for the stuck case)."""
    ds0 = generate(0, 1, 1, "basic")
    n = HOURS * 3600 // ds0.step_seconds
    oat = _oat_ramp(n, lo=-5.0, hi=35.0)
    sp = [_expected(t) for t in oat]
    assert max(sp) - min(sp) > ERR
    ds, _ = _frame(sp, oat)
    sql, pandas_h = _hours(ds)
    assert sql == 0.0 and pandas_h == 0.0


@pytest.mark.skipif(not postgres_configured(), reason="needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
def test_postgres_matches_duckdb_on_constant_and_stuck():
    ds0 = generate(0, 1, 1, "basic")
    n = HOURS * 3600 // ds0.step_seconds
    oat = _oat_ramp(n, lo=-5.0, hi=35.0)
    constant, _ = _frame([12.9] * n, oat)
    mid = n // 2
    stuck_sp = [_expected(t) for t in oat[:mid]] + [_expected(oat[mid - 1])] * (n - mid)
    stuck, _ = _frame(stuck_sp, oat)
    for ds, want_fault in ((constant, False), (stuck, True)):
        duck, pandas_h = _hours(ds, engine="duckdb")
        pg, _ = _hours(ds, engine="postgres")
        assert duck == pytest.approx(pandas_h, abs=0.02)
        assert pg == pytest.approx(duck, abs=1e-9)
        assert (duck > 0) is want_fault


def test_registry_description_names_the_constant_sp_gate():
    import yaml
    from pathlib import Path

    reg = yaml.safe_load((Path(__file__).resolve().parents[2] / "sql/fdd/registry.yaml").read_text(encoding="utf-8"))
    rules = reg["rules"] if isinstance(reg, dict) and "rules" in reg else reg
    row = next(r for r in rules if r["rule_id"] == RULE)
    assert "constant sp" in row["description"].lower() and "#1998" in row["description"]
    assert math.isclose(float(row["parameters"]["reset_err"]["default"]), ERR, rel_tol=0, abs_tol=1e-9)
