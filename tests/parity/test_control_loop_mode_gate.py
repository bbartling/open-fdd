"""#1922: the control-loop gate reads operating_mode_status in SQL as in pandas (FC4, PID-HUNT-1, VAV-4).

pandas gates these three rules on the fan running AND the operating mode being on (``operational_gate`` kind ``control_loop``).
A missing mode sample is UNKNOWN, never off and never on: the last known mode is carried forward for MODE_HOLD_SECONDS
(3600 s, the run-proof ``MAX_GAP_HOURS`` bound); past it the sample is not assessable (no fault, not covered time).
A mode column with no value at all is a role that is not bound: the gate is the fan alone, in both engines.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter, PostgresAdapter, postgres_configured  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
HOURS = 8   # well past every confirm / sustain time
HOLD_S = 3600.0
STEP_S = 300
FULL_H = float(HOURS)

# rule -> per-sample control columns that hold the fault condition for the whole run
FAULT = {
    "FC4": lambda k: {"outdoor_air_intake_damper_position_command": 0.0, "cooling_valve_position_command": 0.0,
                      "heating_valve_position_command": 50.0 if k % 2 else 0.0},
    "PID-HUNT-1": lambda k: {"cooling_valve_position_command": 20.0 if k % 2 == 0 else 80.0},
    "VAV-4": lambda k: {"damper_position": 100.0, "discharge_air_volume_flow_rate": 120.0},
}


def _dataset(rule, mode, days=1, hours=HOURS):
    ds = generate(0, 1, days, "basic")
    assert ds.step_seconds == STEP_S
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: hours * 3600 // ds.step_seconds]
    for k, r in enumerate(rows):
        r.update(operating_status=1.0, supply_fan_operating_status=1.0, supply_fan_command=100.0, operating_mode_status=mode(k),
                 outdoor_air_intake_damper_position_command=None, cooling_valve_position_command=None,
                 heating_valve_position_command=None, damper_position=None, discharge_air_volume_flow_rate=None)
        r.update(FAULT[rule](k))
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _run(rule, mode, days=1, hours=HOURS):
    """(sql fault h, sql covered h, pandas fault h, pandas assessed h) of one equipment; ``mode(k)`` is the
    operating_mode_status of sample k (None = missing)."""
    ds = _dataset(rule, mode, days, hours)
    eq = ds.equipment[0]["equipment_id"]
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        out = ad.run([rule])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    row = out[rule][0]
    item = reference(ds, [rule], params={"require_run_proof": 0})[rule][eq]
    return (float(row["fault_hours"] or 0.0), float(row["covered_hours"] or 0.0),
            float(item["pandas"] or 0.0), item.get("active_samples", 0) * ds.step_seconds / 3600.0)


def _agree(rule, mode, **kw):
    sql, covered, pandas, assessed = _run(rule, mode, **kw)
    assert sql == pytest.approx(pandas, abs=0.02), (sql, pandas)
    return sql, covered, pandas, assessed


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_on_faults_in_sql_and_pandas(rule):
    sql, covered, pandas, _ = _agree(rule, lambda k: 1.0)
    assert pandas > 0 and sql > 0


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_off_is_clear_in_sql_and_pandas(rule):
    sql, covered, pandas, _ = _agree(rule, lambda k: 0.0)
    assert pandas == 0.0 and sql == 0.0
    assert covered == pytest.approx(FULL_H, abs=0.1)   # off is known: covered, not unknown


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_not_bound_is_ungated(rule):
    # also the whole-column-null case: an all-NULL operating_mode_status column is not a bound role in either engine,
    # so the fan alone gates (#1946; equip_frame keeps declared all-NULL roles, sched1/zone rules read them as unknown)
    sql, covered, pandas, _ = _agree(rule, lambda k: None)
    assert pandas > 0 and sql > 0


@pytest.mark.parametrize("rule", sorted(FAULT))
@pytest.mark.parametrize("missing", [lambda k: k % 12 == 5, lambda k: k % 3 == 2], ids=["one_in_12", "every_3rd"])
def test_short_mode_gaps_carry_the_last_known_mode(rule, missing):
    # a missing sample inside the hold bound is neither off (it would clear the fault) nor a break: the last mode carries
    full = _agree(rule, lambda k: 1.0)
    sql, covered, pandas, assessed = _agree(rule, lambda k: None if missing(k) else 1.0)
    assert sql == pytest.approx(full[0], abs=0.02) and pandas == pytest.approx(full[2], abs=0.02)
    assert covered == pytest.approx(FULL_H, abs=0.1) and assessed == pytest.approx(FULL_H, abs=0.2)


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_short_mode_gaps_after_off_stay_off(rule):
    sql, covered, pandas, _ = _agree(rule, lambda k: None if k % 3 == 2 else 0.0)
    assert sql == 0.0 and pandas == 0.0 and covered == pytest.approx(FULL_H, abs=0.1)


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_bound_for_the_first_sample_only(rule):
    # carried for HOLD_S (13 samples at 5 min), then unknown: not faulted, not clear, not covered
    sql, covered, pandas, assessed = _agree(rule, lambda k: 1.0 if k == 0 else None)
    n = int(HOLD_S // STEP_S) + 1
    assert covered == pytest.approx(n * STEP_S / 3600.0, abs=0.01)
    assert assessed == pytest.approx(n * STEP_S / 3600.0, abs=0.01)
    assert sql < FULL_H / 2 and pandas < FULL_H / 2


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_hold_expiry_after_mode_on(rule):
    on_k = 4 * 3600 // STEP_S   # mode reported for the first 4 h, then missing for the other 4 h
    sql, covered, pandas, assessed = _agree(rule, lambda k: 1.0 if k < on_k else None)
    expect = 4.0 + HOLD_S / 3600.0                       # the last mode carries for one hold, then unknown
    assert covered == pytest.approx(expect, abs=0.1)
    assert assessed == pytest.approx(expect, abs=0.1)
    assert 0 < sql < expect and 0 < pandas < expect       # faulted while assessable, never in the unknown tail


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_hold_expiry_after_mode_off_is_not_on(rule):
    # off, then missing: held off for the bound, then unknown. Unknown is never read as on, so no fault at any point
    off_k = 2 * 3600 // STEP_S
    sql, covered, pandas, assessed = _agree(rule, lambda k: 0.0 if k < off_k else None)
    assert sql == 0.0 and pandas == 0.0
    assert covered == pytest.approx(2.0 + HOLD_S / 3600.0, abs=0.1)


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_off_then_on_again(rule):
    # mode on 3 h, off 1 h, repeating: a known off clears the fault and the mode returns
    sql, covered, pandas, assessed = _run(rule, lambda k: 0.0 if (k // 12) % 4 == 3 else 1.0)
    assert sql == pytest.approx(pandas, abs=0.02), (sql, pandas)
    assert sql > 0
    assert covered == pytest.approx(FULL_H, abs=0.1)


def test_fc4_active_coverage_floor_counts_the_mode():
    # 72 h window: the floor is 5 % of active time. Mode on 3 h (4.2 %) is below it, 5 h (6.9 %) is above
    def fh(on_h):
        k_on = on_h * 3600 // STEP_S
        sql, _, pandas, _ = _run("FC4", lambda k: 1.0 if k < k_on else 0.0, days=3, hours=72)
        return sql, pandas

    sql, pandas = fh(3)
    assert sql == 0.0 and pandas == 0.0
    sql, pandas = fh(5)
    assert sql > 0 and sql == pytest.approx(pandas, abs=0.02), (sql, pandas)


@pytest.mark.skipif(not postgres_configured(), reason="standalone PostgreSQL is not configured")
@pytest.mark.parametrize("rule", sorted(FAULT))
@pytest.mark.parametrize("name,mode", [
    ("one_in_12", lambda k: None if k % 12 == 5 else 1.0),
    ("every_3rd", lambda k: None if k % 3 == 2 else 1.0),
    ("first_only", lambda k: 1.0 if k == 0 else None),
    ("on_4h_then_missing", lambda k: 1.0 if k < 4 * 3600 // STEP_S else None),
    ("on_2h_missing_3h_on_3h", lambda k: None if 2 * 3600 // STEP_S <= k < 5 * 3600 // STEP_S else 1.0),
], ids=lambda v: v if isinstance(v, str) else "")
def test_postgres_matches_duckdb_on_mode_gaps(rule, name, mode):
    def sql_row(adapter):
        ds = _dataset(rule, mode)
        ad = adapter()
        ad.load(ds)
        try:
            out = ad.run([rule])
        finally:
            ad.close()
        assert ad.stats["errors"] == {}, ad.stats["errors"]
        return out[rule][0]

    duck, pg = sql_row(DuckDBAdapter), sql_row(PostgresAdapter)
    for key in ("fault_hours", "covered_hours", "active_hours", "fault_pct"):
        assert float(pg[key] or 0.0) == pytest.approx(float(duck[key] or 0.0), abs=1e-6), (key, duck, pg)


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_returns_after_an_expired_gap(rule):
    # on 2 h, missing 3 h (the last mode carries 1 h, then 2 h unknown), on again 3 h
    a, b = 2 * 3600 // STEP_S, 5 * 3600 // STEP_S
    sql, covered, pandas, assessed = _run(rule, lambda k: None if a <= k < b else 1.0)
    assert sql == pytest.approx(pandas, abs=0.02), (sql, pandas)
    assert covered == pytest.approx(FULL_H - 2.0, abs=0.1) and assessed == pytest.approx(FULL_H - 2.0, abs=0.2)
    assert sql > 0 and pandas > 0


def test_vav4_sustain_restarts_after_a_gate_break():
    # #1959: the 1.5 h sustain counts continuous assessed time. A gate break (fan off, mode off) restarts it in SQL and pandas.
    # 8 h of fault condition cut by one break sample at 2 h: each half faults only after its own 1.5 h of assessed time.
    def faults(break_col):
        ds = _dataset("VAV-4", lambda k: 1.0)
        rows = [dict(r) for r in ds.history]
        k_break = 2 * 3600 // STEP_S
        for k, r in enumerate(rows):
            if k == k_break:
                r.update(break_col)
        ds = dataclasses.replace(ds, history=rows)
        eq = ds.equipment[0]["equipment_id"]
        ad = DuckDBAdapter()
        ad.load(ds)
        try:
            out = ad.run(["VAV-4"])
        finally:
            ad.close()
        assert ad.stats["errors"] == {}, ad.stats["errors"]
        item = reference(ds, ["VAV-4"], params={"require_run_proof": 0})["VAV-4"][eq]
        return float(out["VAV-4"][0]["fault_hours"] or 0.0), float(item["pandas"] or 0.0)

    for name, brk in (("fan_off", {"supply_fan_operating_status": 0.0}), ("mode_off", {"operating_mode_status": 0.0})):
        sql, pandas = faults(brk)
        assert sql == pytest.approx(pandas, abs=0.02), (name, sql, pandas)
        # unbroken: 8 h - 1.5 h sustain = 6.5 h (confirm 15 min aside); one break restarts the window: a further 1.5 h is lost
        assert sql < 6.0 and sql > 0, (name, sql)


def test_vav4_no_fan_point_gates_on_the_airflow_proof():
    # #1922: with no fan point, VAV-4's SQL ended ELSE 1 (always running); pandas runs only above 23.59735 L/s
    def fh(flow):
        ds = generate(0, 1, 1, "basic")
        eq = ds.equipment[0]
        rows = [dict(r) for r in ds.history if r["equipment_id"] == eq["equipment_id"]][: HOURS * 3600 // ds.step_seconds]
        for r in rows:
            r.update(operating_status=1.0, supply_fan_operating_status=None, supply_fan_command=None, operating_mode_status=None,
                     damper_position=100.0, discharge_air_volume_flow_rate=flow)
        ds = dataclasses.replace(ds, history=rows, equipment=[eq])
        ad = DuckDBAdapter()
        ad.load(ds)
        try:
            out = ad.run(["VAV-4"])
        finally:
            ad.close()
        assert ad.stats["errors"] == {}, ad.stats["errors"]
        pandas = reference(ds, ["VAV-4"], params={"require_run_proof": 0})["VAV-4"][eq["equipment_id"]]["pandas"]
        return float(out["VAV-4"][0]["fault_hours"] or 0.0), float(pandas or 0.0)

    for flow, faults in ((2.0, False), (20.0, False), (30.0, True)):
        sql, pandas = fh(flow)
        assert (sql > 0) == faults and (pandas > 0) == faults, (flow, sql, pandas)
        assert sql == pytest.approx(pandas, abs=0.02)


def test_pandas_constants_match_the_sql_defaults():
    from open_fdd.rules import operational_gate as og

    dflt = json.loads((ROOT / "sql/fdd/runtime_defaults.json").read_text(encoding="utf-8"))
    assert og.VAV_AIRFLOW_PROOF_LPS == dflt["VAV_AIRFLOW_PROOF_LPS"]
    assert og.MODE_HOLD_SECONDS == dflt["MODE_HOLD_SECONDS"] == dflt["MAX_GAP_HOURS"] * 3600.0
